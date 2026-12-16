"""Report generation, viewing and export, with access levels.

Rate limiting for /reports/ downloads is applied by RateLimitMiddleware.
"""
import datetime as dt

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect
from django.utils import timezone
from django.views import View
from django.views.generic import DetailView, FormView, ListView

from apps.accounts.models import ANALYST_NOTE_ROLES, EDITOR_ROLES, PREMIUM_ROLES, VERIFIER_ROLES, Role
from apps.accounts.permissions import RoleRequiredMixin
from apps.core.models import record_event

from .forms import ReportGenerateForm
from .models import Report
from .services import builders, exports

JOURNALIST_ROLES = PREMIUM_ROLES | {Role.JOURNALIST}


def can_view(report, user):
    """Drafts are working documents: their authors and analysts only."""
    if report.status != Report.Status.PUBLISHED and not (
            user.is_authenticated and (user.can_view_analyst_notes or user.can_edit_records)):
        return False
    if report.access_level == Report.Access.PUBLIC:
        return True
    if not user.is_authenticated:
        return False
    if user.can_view_analyst_notes:
        return True
    if report.access_level == Report.Access.PREMIUM:
        return user.role in PREMIUM_ROLES
    return user.role in JOURNALIST_ROLES


class ReportListView(ListView):
    template_name = "reporting/report_list.html"
    context_object_name = "reports"
    paginate_by = 25

    def get_queryset(self):
        qs = Report.objects.filter(status=Report.Status.PUBLISHED)
        user = self.request.user
        if user.is_authenticated and user.can_view_analyst_notes:
            qs = Report.objects.all()
        elif user.is_authenticated and user.role in PREMIUM_ROLES:
            qs = qs.filter(access_level__in=[Report.Access.PUBLIC, Report.Access.PREMIUM])
        elif user.is_authenticated and user.role == Role.JOURNALIST:
            qs = qs.filter(access_level__in=[Report.Access.PUBLIC, Report.Access.JOURNALIST])
        else:
            qs = qs.filter(access_level=Report.Access.PUBLIC)
        kind = self.request.GET.get("kind", "").strip()
        if kind:
            qs = qs.filter(kind=kind)
        return qs

    def get_context_data(self, **kw):
        ctx = super().get_context_data(**kw)
        ctx["kinds"] = Report.Kind.choices
        ctx["selected_kind"] = self.request.GET.get("kind", "")
        ctx["can_generate"] = self.request.user.is_authenticated and self.request.user.can_edit_records
        return ctx


class ReportDetailView(DetailView):
    template_name = "reporting/report_detail.html"
    context_object_name = "report"

    def get_queryset(self):
        return Report.objects.select_related("verified_by")

    def get(self, request, *args, **kwargs):
        self.object = self.get_object()
        if not can_view(self.object, request.user):
            if not request.user.is_authenticated:
                return redirect(f"{settings.LOGIN_URL}?next={request.path}")
            raise PermissionDenied("This report is restricted.")
        context = self.get_context_data(object=self.object)
        return self.render_to_response(context)

    def get_context_data(self, **kw):
        ctx = super().get_context_data(**kw)
        ctx["can_publish"] = (self.request.user.is_authenticated and self.request.user.can_verify
                              and self.object.status == Report.Status.DRAFT)
        ctx["formats"] = ["pdf", "xlsx", "csv"]
        return ctx


class ReportGenerateView(LoginRequiredMixin, RoleRequiredMixin, FormView):
    form_class = ReportGenerateForm
    template_name = "reporting/report_form.html"
    allowed_roles = EDITOR_ROLES

    def form_valid(self, form):
        kind = form.cleaned_data["kind"]
        period_end = form.cleaned_data.get("period_end") or dt.date.today()
        access_level = form.cleaned_data["access_level"]
        if kind == Report.Kind.CUSTOM:
            content = builders.build_custom(
                title=form.cleaned_data["title"],
                executive_summary=form.cleaned_data["executive_summary"],
                findings=[{"heading": "Analyst findings",
                           "body": form.cleaned_data["executive_summary"], "records": []}],
                sources=[{"title": s.strip(), "url": "", "date": ""}
                         for s in (form.cleaned_data["sources"] or "").splitlines() if s.strip()],
                confidence=form.cleaned_data["confidence"],
                confidence_note="Analyst-authored custom report.",
            )
        else:
            try:
                content = builders.build(kind, period_end=period_end)
            except KeyError:
                form.add_error("kind", "That report type cannot be generated yet.")
                return self.form_invalid(form)
        report = Report.objects.create(
            kind=kind,
            title=content["title"][:300],
            period_start=content["period_start"],
            period_end=content["period_end"],
            executive_summary=content["executive_summary"],
            findings=content["findings"],
            sources=content["sources"],
            confidence=content["confidence"],
            confidence_note=content["confidence_note"][:300],
            access_level=access_level,
            generated_at=timezone.now(),
            parameters=content["parameters"],
            created_by=self.request.user,
        )
        messages.success(self.request, "Report generated as a draft. Publish it once reviewed.")
        return redirect("report_detail", pk=report.pk)


class ReportPublishView(LoginRequiredMixin, RoleRequiredMixin, View):
    allowed_roles = VERIFIER_ROLES

    def post(self, request, pk):
        report = get_object_or_404(Report, pk=pk)
        if report.status == Report.Status.PUBLISHED:
            messages.info(request, "That report is already published.")
        else:
            report.publish(request.user)
            record_event("publish", report, user=request.user)
            messages.success(request, "Report published with its sources and publication date.")
        return redirect("report_detail", pk=report.pk)


class ReportDownloadView(LoginRequiredMixin, View):
    """Exports are rate limited and logged; access follows the report's level."""

    def get(self, request, pk, fmt):
        report = get_object_or_404(Report, pk=pk)
        if not can_view(report, request.user):
            raise PermissionDenied("This report is restricted.")
        exporter = exports.EXPORTERS.get(fmt)
        if exporter is None:
            raise PermissionDenied("Unknown format.")
        payload = exporter(report)
        record_event("download", report, user=request.user, changes={"format": fmt})
        filename = f"pngpo-{report.kind}-{report.pk}.{fmt}"
        response = HttpResponse(payload, content_type=exports.CONTENT_TYPES[fmt])
        response["Content-Disposition"] = f'attachment; filename="{filename}"'
        response["X-Content-Type-Options"] = "nosniff"
        return response
