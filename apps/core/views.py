import logging
import mimetypes
from pathlib import Path

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied, SuspiciousFileOperation
from django.db import connection
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils._os import safe_join
from django.views import View
from django.views.decorators.cache import cache_control
from django.views.decorators.http import require_GET
from django.views.generic import CreateView, DetailView, ListView, TemplateView
from django.views.generic.edit import FormView

from apps.accounts.models import EDITOR_ROLES, VERIFIER_ROLES
from apps.accounts.permissions import RoleRequiredMixin

from .forms import CorrectionForm, DocumentUploadForm, RightOfReplyForm, SourceForm
from .models import Document, Source
from .navigation import NAV

logger = logging.getLogger("pngpo")


@require_GET
def healthz(request):
    """Liveness + readiness probe used by Docker and Coolify."""
    database_ok = True
    detail = "ok"
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
    except Exception as exc:  # pragma: no cover - depends on infrastructure
        database_ok = False
        detail = exc.__class__.__name__
        logger.warning("healthz database check failed: %s", exc)
    payload = {
        "status": "ok" if database_ok else "error",
        "database": "ok" if database_ok else "unavailable",
        "detail": detail,
        "time": timezone.now().isoformat(),
    }
    return JsonResponse(payload, status=200 if database_ok else 503)


def csrf_failure(request, reason=""):
    return render(
        request,
        "core/403.html",
        {"reason": "CSRF verification failed. Reload the form and try again."},
        status=403,
    )


@cache_control(public=True, max_age=86400)
def public_media(request, path):
    """Serve only public media (politician photographs) from MEDIA_ROOT.

    Everything else lives outside MEDIA_ROOT and is served by the protected
    document download view instead.
    """
    if not path.startswith("politicians/"):
        raise Http404("Not found")
    try:
        full_path = safe_join(settings.MEDIA_ROOT, path)
    except (ValueError, SuspiciousFileOperation):
        raise Http404("Not found")
    if not Path(full_path).is_file():
        raise Http404("Not found")
    content_type, _ = mimetypes.guess_type(full_path)
    return FileResponse(open(full_path, "rb"), content_type=content_type or "application/octet-stream")


class DashboardView(TemplateView):
    template_name = "core/dashboard.html"

    def get_context_data(self, **kw):
        from apps.politics.models import Election, ParliamentaryMembership, ParliamentaryTerm, PoliticalParty, Politician

        ctx = super().get_context_data(**kw)
        public = {"verification_status": settings.PUBLIC_VERIFICATION_STATUS}
        ctx["party_count"] = PoliticalParty.objects.filter(**public).count()
        ctx["politician_count"] = Politician.objects.filter(**public).count()
        ctx["seat_count"] = ParliamentaryMembership.objects.filter(**public).count()
        ctx["current_term"] = ParliamentaryTerm.objects.filter(is_current=True).first()
        ctx["elections"] = Election.objects.filter(**public).order_by("-polling_start")[:5]
        ctx["has_verified_data"] = bool(ctx["politician_count"] or ctx["party_count"])
        return ctx


class SectionPlaceholderView(TemplateView):
    template_name = "core/section.html"

    def get_context_data(self, slug, **kw):
        ctx = super().get_context_data(**kw)
        match = next((n for n in NAV if n[0] == slug), None)
        if not match:
            raise Http404
        ctx["label"], ctx["phase"] = match[1], match[3]
        return ctx


class CorrectionCreateView(FormView):
    """Public correction request against a published record."""

    template_name = "core/correction_form.html"
    form_class = CorrectionForm

    def get_initial(self):
        initial = super().get_initial()
        initial["ct"] = self.request.GET.get("ct", "")
        initial["object_id"] = self.request.GET.get("id", "")
        return initial

    def get_context_data(self, **kw):
        ctx = super().get_context_data(**kw)
        ctx["target"] = self._target()
        return ctx

    def _target(self):
        ct_label, oid = self.request.GET.get("ct"), self.request.GET.get("id")
        if not ct_label or not oid:
            return None
        from django.contrib.contenttypes.models import ContentType

        ct = ContentType.objects.filter(app_label=ct_label.split(".")[0], model=ct_label.split(".")[-1]).first()
        return ct.model_class()._default_manager.filter(pk=oid).first() if ct else None

    def form_valid(self, form):
        form.save()
        messages.success(
            self.request,
            "Thank you. Your correction request has been logged for analyst review; it is not published until reviewed.",
        )
        return redirect("dashboard")


class RightOfReplyCreateView(FormView):
    """Right-of-reply submission. Published only after analyst review."""

    template_name = "core/right_of_reply_form.html"
    form_class = RightOfReplyForm

    def get_initial(self):
        initial = super().get_initial()
        initial["ct"] = self.request.GET.get("ct", "")
        initial["object_id"] = self.request.GET.get("id", "")
        return initial

    def form_valid(self, form):
        form.save()
        messages.success(
            self.request,
            "Your reply has been received. It will be published with the record once an analyst has reviewed it.",
        )
        return redirect("dashboard")


def _active_influence_dimensions():
    """Configured influence dimensions, or none before Phase 3 is migrated."""
    try:
        from apps.politics.models import InfluenceDimension
    except ImportError:
        return []
    return InfluenceDimension.objects.filter(is_active=True)


class MethodologyView(TemplateView):
    """Published methodology and limitations. Numbers are estimates, never measurements."""

    template_name = "core/methodology.html"

    def get_context_data(self, **kw):
        from apps.politics.services.forecasting import describe_model

        ctx = super().get_context_data(**kw)
        ctx["influence_dimensions"] = _active_influence_dimensions()
        ctx["forecast_model"] = describe_model()
        ctx["risk_thresholds"] = " · ".join(f"{level} ≥ {floor}" for level, floor in
                                            sorted(settings.RISK_THRESHOLDS.items(), key=lambda item: item[1]))
        return ctx


class SearchView(TemplateView):
    """Cross-entity search over verified records; document search joins in later."""

    template_name = "core/search.html"

    def get_context_data(self, **kw):
        from django.db.models import Q

        from apps.politics.models import Election, Electorate, PoliticalParty, Politician

        ctx = super().get_context_data(**kw)
        query = self.request.GET.get("q", "").strip()
        ctx["query"] = query
        ctx["results"] = []
        if len(query) >= 2:
            public = {"verification_status": settings.PUBLIC_VERIFICATION_STATUS}
            groups = [
                ("Politicians", Politician.objects.filter(**public).filter(full_name__icontains=query),
                 lambda o: reverse("politician_detail", args=[o.pk])),
                ("Parties", PoliticalParty.objects.filter(**public).filter(
                    Q(name__icontains=query) | Q(abbreviation__icontains=query)),
                 lambda o: reverse("party_detail", args=[o.pk])),
                ("Electorates", Electorate.objects.filter(**public).filter(name__icontains=query),
                 lambda o: reverse("electorate_detail", args=[o.pk])),
                ("Elections", Election.objects.filter(**public).filter(name__icontains=query),
                 lambda o: reverse("election_detail", args=[o.pk])),
            ]
            for label, qs, url_for in groups:
                items = list(qs[:10])
                if items:
                    ctx["results"].append({"label": label, "items": [(obj, url_for(obj)) for obj in items]})

            from apps.core.services.search import search_documents, snippet

            documents = search_documents(query, limit=10)
            ctx["document_results"] = [{"document": document, "snippet": snippet(document.extracted_text, query)}
                                       for document in documents]
        return ctx


class SourceListView(ListView):
    """Source registry. Public users see the registry; only analysts can edit it."""

    template_name = "core/source_list.html"
    context_object_name = "sources"
    paginate_by = 50

    def get_queryset(self):
        return Source.objects.all()

    def get_context_data(self, **kw):
        ctx = super().get_context_data(**kw)
        ctx["can_edit"] = getattr(self.request.user, "can_edit_records", False)
        ctx["document_counts"] = {
            source.pk: source.document_set.count() for source in ctx["sources"]
        } if hasattr(Source, "document_set") else {}
        return ctx


class SourceCreateView(LoginRequiredMixin, RoleRequiredMixin, CreateView):
    form_class = SourceForm
    template_name = "core/source_form.html"
    allowed_roles = EDITOR_ROLES

    def form_valid(self, form):
        messages.success(self.request, "Source added to the registry.")
        return super().form_valid(form)

    def get_success_url(self):
        return reverse("source_list")


class DocumentUploadView(LoginRequiredMixin, RoleRequiredMixin, FormView):
    form_class = DocumentUploadForm
    template_name = "core/document_upload.html"
    allowed_roles = EDITOR_ROLES

    def form_valid(self, form):
        from apps.core.services.documents import UploadRejected, store_document

        try:
            document, duplicate = store_document(
                uploaded_file=form.cleaned_data["file"],
                title=form.cleaned_data["title"],
                source=form.cleaned_data["source"],
                user=self.request.user,
                published_date=form.cleaned_data["published_date"],
                source_reference=form.cleaned_data["source_reference"],
                is_public_evidence=form.cleaned_data["is_public_evidence"],
            )
        except UploadRejected as exc:
            form.add_error("file", str(exc))
            return self.form_invalid(form)
        if duplicate:
            messages.warning(
                self.request,
                f"Identical file already stored as “{duplicate.title}”. This upload is flagged as a duplicate "
                "and still needs review.")
        else:
            messages.success(self.request, "Document stored, text extracted and queued for review.")
        return redirect("document_detail", pk=document.pk)


class DocumentReviewQueueView(LoginRequiredMixin, RoleRequiredMixin, ListView):
    template_name = "core/document_queue.html"
    context_object_name = "documents"
    allowed_roles = EDITOR_ROLES
    paginate_by = 25

    def get_queryset(self):
        return Document.objects.filter(
            review_status=Document.ReviewStatus.PENDING).select_related("source", "duplicate_of")

    def get_context_data(self, **kw):
        ctx = super().get_context_data(**kw)
        ctx["approved_count"] = Document.objects.filter(review_status=Document.ReviewStatus.APPROVED).count()
        ctx["rejected_count"] = Document.objects.filter(review_status=Document.ReviewStatus.REJECTED).count()
        return ctx


class DocumentReviewActionView(LoginRequiredMixin, RoleRequiredMixin, View):
    allowed_roles = VERIFIER_ROLES

    def post(self, request, pk):
        from apps.core.services.documents import approve_document, reject_document

        document = get_object_or_404(Document, pk=pk)
        decision = request.POST.get("decision")
        note = request.POST.get("note", "").strip()
        if decision == "approve":
            approve_document(document, request.user, note)
            messages.success(request, "Document approved and published as verified evidence.")
        elif decision == "reject":
            reject_document(document, request.user, note)
            messages.warning(request, "Document rejected.")
        else:
            messages.error(request, "Unknown decision.")
        return redirect("document_review_queue")


class DocumentDetailView(LoginRequiredMixin, DetailView):
    """Metadata and extracted text. Evidence documents are never public pages."""

    template_name = "core/document_detail.html"
    context_object_name = "document"

    def get_queryset(self):
        return Document.objects.select_related("source", "duplicate_of", "reviewed_by")

    def get_context_data(self, **kw):
        ctx = super().get_context_data(**kw)
        user = self.request.user
        ctx["can_review"] = user.can_verify
        ctx["can_download"] = user.can_view_analyst_notes or self.object.is_public_evidence
        ctx["chunks"] = self.object.chunks.all()[:5] if user.can_view_analyst_notes else []
        return ctx


class DocumentDownloadView(LoginRequiredMixin, View):
    """Protected download: analysts, or any signed-in user for public evidence."""

    def get(self, request, pk):
        document = get_object_or_404(Document, pk=pk)
        if not (request.user.can_view_analyst_notes or document.is_public_evidence):
            raise PermissionDenied("This document is restricted to analysts.")
        if not document.file:
            raise Http404("No file stored.")
        filename = document.original_filename or Path(document.file.name).name
        try:
            handle = document.file.open("rb")
        except (FileNotFoundError, OSError):
            raise Http404("File is missing from storage.")
        response = FileResponse(handle, as_attachment=True, filename=filename)
        response["X-Content-Type-Options"] = "nosniff"
        return response


class DocumentSearchView(TemplateView):
    """Search approved, verified evidence documents."""

    template_name = "core/document_search.html"

    def get_context_data(self, **kw):
        from apps.core.services.search import search_documents, snippet

        ctx = super().get_context_data(**kw)
        query = self.request.GET.get("q", "").strip()
        ctx["query"] = query
        ctx["results"] = []
        if len(query) >= settings.SEARCH_MIN_QUERY_LENGTH:
            documents = search_documents(query)
            ctx["results"] = [{"document": document, "snippet": snippet(document.extracted_text, query)}
                              for document in documents]
        ctx["total_approved"] = Document.objects.filter(
            review_status=Document.ReviewStatus.APPROVED,
            verification_status=settings.PUBLIC_VERIFICATION_STATUS).count()
        return ctx
