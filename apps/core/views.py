import logging
import mimetypes
from pathlib import Path

from django.conf import settings
from django.contrib import messages
from django.core.exceptions import SuspiciousFileOperation
from django.db import connection
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils._os import safe_join
from django.views.decorators.cache import cache_control
from django.views.decorators.http import require_GET
from django.views.generic import TemplateView
from django.views.generic.edit import FormView

from .forms import CorrectionForm, RightOfReplyForm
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
        initial["content_type"] = self.request.GET.get("ct", "")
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
        initial["content_type"] = self.request.GET.get("ct", "")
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
        return ctx
