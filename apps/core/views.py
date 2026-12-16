from django.http import Http404
from django.views.generic import TemplateView

from .navigation import NAV


class DashboardView(TemplateView):
    template_name = "core/dashboard.html"

    def get_context_data(self, **kw):
        from apps.politics.models import ParliamentaryTerm, PoliticalParty, Politician
        ctx = super().get_context_data(**kw)
        ctx["party_count"] = PoliticalParty.objects.filter(verification_status="verified").count()
        ctx["politician_count"] = Politician.objects.filter(verification_status="verified").count()
        ctx["current_term"] = ParliamentaryTerm.objects.filter(is_current=True).first()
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
