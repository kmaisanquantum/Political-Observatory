"""Media, risk and alert views."""
from django.conf import settings
from django.views.generic import DetailView, FormView, ListView, TemplateView

from apps.accounts.models import ANALYST_NOTE_ROLES
from apps.accounts.permissions import RoleRequiredMixin

from .forms import AssistantForm
from .models import IntelligenceAlert, NewsArticle, PoliticalRisk, PublicStatement
from .services import assistant
from .services.risk import compute_risk

PUBLIC = {"verification_status": settings.PUBLIC_VERIFICATION_STATUS}


class MediaView(TemplateView):
    """Statements and media references: links, dates and short notes only."""

    template_name = "intelligence/media.html"

    def get_context_data(self, **kw):
        ctx = super().get_context_data(**kw)
        ctx["statements"] = PublicStatement.objects.filter(**PUBLIC).select_related("speaker")[:25]
        ctx["articles"] = NewsArticle.objects.filter(**PUBLIC)[:25]
        return ctx


class RiskListView(ListView):
    template_name = "intelligence/risk_list.html"
    context_object_name = "risks"

    def get_queryset(self):
        return PoliticalRisk.objects.filter(is_active=True, **PUBLIC).select_related("term")

    def get_context_data(self, **kw):
        ctx = super().get_context_data(**kw)
        ctx["rows"] = [{"risk": risk, "computed": compute_risk(risk)} for risk in ctx["risks"]]
        return ctx


class RiskDetailView(DetailView):
    template_name = "intelligence/risk_detail.html"
    context_object_name = "risk"

    def get_queryset(self):
        return PoliticalRisk.objects.filter(**PUBLIC).select_related("term")

    def get_context_data(self, **kw):
        ctx = super().get_context_data(**kw)
        ctx["computed"] = compute_risk(self.object)
        is_analyst = getattr(self.request.user, "can_view_analyst_notes", False)
        ctx["is_analyst"] = is_analyst
        ctx["alerts"] = self.object.alerts.all()[:20] if is_analyst else []
        return ctx


class AlertListView(RoleRequiredMixin, ListView):
    """Alerts are an internal analyst tool, not public output."""

    template_name = "intelligence/alert_list.html"
    context_object_name = "alerts"
    allowed_roles = ANALYST_NOTE_ROLES

    def get_queryset(self):
        return IntelligenceAlert.objects.select_related("risk", "acknowledged_by")

    def get_context_data(self, **kw):
        ctx = super().get_context_data(**kw)
        ctx["levels"] = IntelligenceAlert.Level.choices
        return ctx


class AssistantView(FormView):
    """RAG assistant over internal documents, with an explicit search fallback."""

    template_name = "intelligence/assistant.html"
    form_class = AssistantForm

    def get_context_data(self, **kw):
        from apps.core.services.search import search_documents

        ctx = super().get_context_data(**kw)
        ctx["result"] = None
        ctx["provider"] = assistant.llm.provider_name()
        ctx["provider_configured"] = assistant.llm.is_configured()
        ctx["suggestions"] = ["What did the audit report find?", "Which commitments are delayed?",
                              "What do the documents say about procurement?"]
        return ctx

    def form_valid(self, form):
        from apps.core.services.search import search_documents, snippet

        question = form.cleaned_data["question"]
        is_analyst = getattr(self.request.user, "can_view_analyst_notes", False)
        result = assistant.answer_question(question, include_unapproved=is_analyst)
        context = self.get_context_data(form=form)
        context["result"] = result
        context["question"] = question
        if result["mode"] == "search" or result["error"]:
            query = question
            context["fallback_results"] = [
                {"document": document, "snippet": snippet(document.extracted_text, query)}
                for document in search_documents(query, include_unapproved=is_analyst, limit=10)
            ]
        return self.render_to_response(context)
