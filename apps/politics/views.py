from django.conf import settings
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.db.models import Count, Q
from django.shortcuts import redirect
from django.http import JsonResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.urls import reverse
from django.views import View
from django.views.generic import DetailView, FormView, ListView, TemplateView, UpdateView

from apps.accounts.models import ANALYST_ROLES, EDITOR_ROLES, VERIFIER_ROLES
from apps.accounts.permissions import RoleRequiredMixin

from .forms import ElectionImportForm, ScenarioForm
from .models import (
    Coalition,
    ElectionImportBatch,
    GovernmentFormationScenario,
    InfluenceAssessment,
    Election,
    ElectionResult,
    Electorate,
    ParliamentaryMembership,
    ParliamentaryTerm,
    PoliticalParty,
    Politician,
    PoliticalRelationship,
)
from .services.history import (
    coalition_seat_breakdown,
    electoral_popularity,
    electorate_service_history,
    party_seat_breakdown,
    party_seat_history,
)

PUBLIC = {"verification_status": settings.PUBLIC_VERIFICATION_STATUS}


class LandscapeView(TemplateView):
    """Political landscape overview: seats by party for the current term."""

    template_name = "politics/landscape.html"

    def get_context_data(self, **kw):
        ctx = super().get_context_data(**kw)
        term = ParliamentaryTerm.objects.filter(is_current=True).first() or \
            ParliamentaryTerm.objects.order_by("-start_date").first()
        breakdown = party_seat_breakdown(term)
        ctx["term"] = term
        ctx["breakdown"] = breakdown
        ctx["coalitions"] = Coalition.objects.filter(**PUBLIC).select_related("term")
        ctx["electorate_count"] = Electorate.objects.filter(**PUBLIC).count()
        ctx["party_count"] = PoliticalParty.objects.filter(**PUBLIC).count()
        ctx["politician_count"] = Politician.objects.filter(**PUBLIC).count()
        ctx["terms"] = ParliamentaryTerm.objects.filter(**PUBLIC)
        return ctx


class PartyListView(ListView):
    template_name = "politics/party_list.html"
    context_object_name = "parties"
    paginate_by = 50

    def get_queryset(self):
        qs = PoliticalParty.objects.filter(**PUBLIC).annotate(
            membership_count=Count("memberships", filter=Q(memberships__verification_status="verified"))
        )
        q = self.request.GET.get("q", "").strip()
        return qs.filter(Q(name__icontains=q) | Q(abbreviation__icontains=q)) if q else qs


class PartyDetailView(DetailView):
    template_name = "politics/party_detail.html"
    context_object_name = "party"

    def get_queryset(self):
        return PoliticalParty.objects.filter(**PUBLIC)

    def get_context_data(self, **kw):
        ctx = super().get_context_data(**kw)
        party = self.object
        ctx["seat_history"] = party_seat_history(party)
        ctx["coalition_memberships"] = party.coalition_memberships.filter(**PUBLIC).select_related("coalition")
        ctx["current_members"] = (
            ParliamentaryMembership.objects.filter(**PUBLIC)
            .filter(politician__party_memberships__party=party)
            .select_related("politician", "term", "electorate")
            .distinct()
        )
        ctx["popularity"] = electoral_popularity(party)
        ctx["results"] = (
            ElectionResult.objects.filter(party=party, **PUBLIC)
            .select_related("election", "electorate")
            .order_by("-election__polling_start")[:20]
        )
        return ctx


class PoliticianListView(ListView):
    template_name = "politics/politician_list.html"
    context_object_name = "politicians"
    paginate_by = 50

    def get_queryset(self):
        qs = Politician.objects.filter(**PUBLIC)
        q = self.request.GET.get("q", "").strip()
        return qs.filter(full_name__icontains=q) if q else qs


class PoliticianDetailView(DetailView):
    template_name = "politics/politician_detail.html"
    context_object_name = "politician"

    def get_queryset(self):
        return Politician.objects.filter(**PUBLIC).prefetch_related(
            "party_memberships__party",
            "parliamentary_memberships__electorate",
            "parliamentary_memberships__term",
        )

    def get_context_data(self, **kw):
        ctx = super().get_context_data(**kw)
        politician = self.object
        ctx["relationships"] = (
            PoliticalRelationship.objects.filter(**PUBLIC)
            .filter(Q(from_politician=politician) | Q(to_politician=politician))
            .select_related("from_politician", "to_politician", "source")
        )
        ctx["election_results"] = (
            ElectionResult.objects.filter(politician=politician, **PUBLIC)
            .select_related("election", "electorate", "party")
            .order_by("-election__polling_start")
        )
        return ctx


class ElectorateListView(ListView):
    template_name = "politics/electorate_list.html"
    context_object_name = "electorates"
    paginate_by = 60

    def get_queryset(self):
        qs = Electorate.objects.filter(**PUBLIC).select_related("province")
        q = self.request.GET.get("q", "").strip()
        province = self.request.GET.get("province", "").strip()
        if q:
            qs = qs.filter(Q(name__icontains=q) | Q(province__name__icontains=q))
        if province:
            qs = qs.filter(province__name__iexact=province)
        return qs

    def get_context_data(self, **kw):
        ctx = super().get_context_data(**kw)
        ctx["provinces"] = (
            Electorate.objects.filter(**PUBLIC).values_list("province__name", flat=True).distinct().order_by("province__name")
        )
        ctx["selected_province"] = self.request.GET.get("province", "")
        current = {}
        memberships = (
            ParliamentaryMembership.objects.filter(**PUBLIC)
            .select_related("politician", "term")
            .order_by("-term__start_date")
        )
        for membership in memberships:
            current.setdefault(membership.electorate_id, membership)
        ctx["current_members"] = current
        return ctx


class ElectorateDetailView(DetailView):
    template_name = "politics/electorate_detail.html"
    context_object_name = "electorate"

    def get_queryset(self):
        return Electorate.objects.filter(**PUBLIC).select_related("province")

    def get_context_data(self, **kw):
        ctx = super().get_context_data(**kw)
        history = electorate_service_history(self.object)
        ctx["memberships"] = history["memberships"]
        ctx["results"] = history["results"]
        return ctx


class ElectionListView(ListView):
    template_name = "politics/election_list.html"
    context_object_name = "elections"

    def get_queryset(self):
        return Election.objects.filter(**PUBLIC).select_related("term").order_by("-polling_start")


class ElectionDetailView(DetailView):
    template_name = "politics/election_detail.html"
    context_object_name = "election"

    def get_queryset(self):
        return Election.objects.filter(**PUBLIC).select_related("term")

    def get_context_data(self, **kw):
        ctx = super().get_context_data(**kw)
        results = (
            ElectionResult.objects.filter(election=self.object, **PUBLIC)
            .select_related("electorate", "politician", "party")
            .order_by("electorate__name", "rank", "-votes")
        )
        by_electorate = {}
        for result in results:
            by_electorate.setdefault(result.electorate, []).append(result)
        ctx["results_by_electorate"] = by_electorate
        ctx["result_count"] = results.count()
        ctx["winner_count"] = results.filter(is_declared_winner=True).count()
        ctx["show_imports"] = self.request.user.is_authenticated and self.request.user.can_edit_records
        if ctx["show_imports"]:
            ctx["import_batches"] = self.object.import_batches.select_related("created_by").order_by("-created_at")[:10]
        return ctx


class CoalitionListView(ListView):
    template_name = "politics/coalition_list.html"
    context_object_name = "coalitions"

    def get_queryset(self):
        return Coalition.objects.filter(**PUBLIC).select_related("term").prefetch_related("memberships__party")


class CoalitionDetailView(DetailView):
    template_name = "politics/coalition_detail.html"
    context_object_name = "coalition"

    def get_queryset(self):
        return Coalition.objects.filter(**PUBLIC).select_related("term")

    def get_context_data(self, **kw):
        ctx = super().get_context_data(**kw)
        ctx["memberships"] = self.object.memberships.filter(**PUBLIC).select_related("party")
        ctx["seats"] = coalition_seat_breakdown(self.object)
        return ctx


class RelationshipListView(ListView):
    """Table view of documented relationships, filterable by evidence type."""

    template_name = "politics/relationship_list.html"
    context_object_name = "relationships"
    paginate_by = 50

    def get_queryset(self):
        qs = PoliticalRelationship.objects.filter(**PUBLIC).select_related(
            "from_politician", "to_politician", "source")
        evidence = self.request.GET.get("evidence", "").strip()
        rel_type = self.request.GET.get("type", "").strip()
        if evidence:
            qs = qs.filter(claim_basis=evidence)
        if rel_type:
            qs = qs.filter(relationship_type=rel_type)
        return qs

    def get_context_data(self, **kw):
        from apps.core.models import ClaimBasis

        ctx = super().get_context_data(**kw)
        ctx["claim_basis_choices"] = ClaimBasis.choices
        ctx["relationship_types"] = PoliticalRelationship.Type.choices
        ctx["selected_evidence"] = self.request.GET.get("evidence", "")
        ctx["selected_type"] = self.request.GET.get("type", "")
        return ctx


class ElectionImportView(LoginRequiredMixin, RoleRequiredMixin, FormView):
    """Upload election results (CSV/XLSX). Imported rows are pending review."""

    template_name = "politics/election_import.html"
    form_class = ElectionImportForm
    allowed_roles = EDITOR_ROLES

    def get_context_data(self, **kw):
        ctx = super().get_context_data(**kw)
        ctx["recent_batches"] = ElectionImportBatch.objects.select_related("election", "created_by")[:10]
        return ctx

    def form_valid(self, form):
        from .services.election_import import ImportFormatError, import_results, read_rows, record_outcome

        upload = form.cleaned_data["file"]
        payload = upload.read()
        upload.seek(0)
        batch = form.save(commit=False)
        batch.created_by = self.request.user
        batch.original_filename = upload.name
        batch.save()
        try:
            rows = read_rows(payload, batch.original_filename)
        except ImportFormatError as exc:
            batch.status = ElectionImportBatch.Status.FAILED
            batch.summary = str(exc)
            batch.save()
            form.add_error("file", str(exc))
            return self.form_invalid(form)
        outcome = import_results(
            batch.election, rows, dry_run=form.cleaned_data["dry_run"],
            source_reference=form.cleaned_data["source_reference"], created_by=self.request.user,
        )
        record_outcome(batch, outcome)
        messages.success(
            self.request,
            f"{outcome.rows_imported} of {outcome.rows_total} rows imported; {outcome.rows_failed} failed. "
            "Imported results are pending review and are not public until verified.",
        )
        return redirect("election_import_batch", pk=batch.pk)


class ElectionImportBatchDetailView(LoginRequiredMixin, RoleRequiredMixin, DetailView):
    template_name = "politics/election_import_batch.html"
    context_object_name = "batch"
    allowed_roles = EDITOR_ROLES

    def get_queryset(self):
        return ElectionImportBatch.objects.select_related("election", "created_by")

    def get_context_data(self, **kw):
        ctx = super().get_context_data(**kw)
        ctx["errors"] = self.object.errors.all()
        return ctx


class GraphView(TemplateView):
    """Relationship graph, filterable by claim basis and relationship type."""

    template_name = "politics/graph.html"

    def get_context_data(self, **kw):
        from apps.core.models import ClaimBasis

        ctx = super().get_context_data(**kw)
        ctx["claim_basis_choices"] = ClaimBasis.choices
        ctx["relationship_types"] = PoliticalRelationship.Type.choices
        ctx["selected_evidence"] = self.request.GET.get("evidence", "")
        ctx["selected_type"] = self.request.GET.get("type", "")
        ctx["graph_url"] = reverse("graph_data")
        ctx["person_count"] = Politician.objects.filter(**PUBLIC).count()
        ctx["edge_count"] = PoliticalRelationship.objects.filter(**PUBLIC).count()
        return ctx


def _graph_payload(request, person=None, depth=2):
    """Build Cytoscape elements from verified relationships (analysts may include drafts)."""
    include_pending = (
        request.user.is_authenticated and request.user.can_view_analyst_notes
        and request.GET.get("include_pending") == "1"
    )
    relationships = PoliticalRelationship.objects.select_related(
        "from_politician", "to_politician", "source")
    if not include_pending:
        relationships = relationships.filter(**PUBLIC)
    evidence = request.GET.get("evidence", "").strip()
    rel_type = request.GET.get("type", "").strip()
    if evidence:
        relationships = relationships.filter(claim_basis=evidence)
    if rel_type:
        relationships = relationships.filter(relationship_type=rel_type)

    if person is not None:
        allowed = {person.pk}
        frontier = {person.pk}
        for _ in range(max(1, depth)):
            neighbours = set()
            for rel in relationships:
                if rel.from_politician_id in frontier or rel.to_politician_id in frontier:
                    neighbours.update({rel.from_politician_id, rel.to_politician_id})
            frontier = neighbours - allowed
            allowed |= neighbours
        relationships = relationships.filter(from_politician_id__in=allowed, to_politician_id__in=allowed)

    people = {}
    edges = []
    for rel in relationships:
        people[rel.from_politician_id] = rel.from_politician
        people[rel.to_politician_id] = rel.to_politician
        edges.append({"data": {
            "id": f"rel-{rel.pk}",
            "source": f"person-{rel.from_politician_id}",
            "target": f"person-{rel.to_politician_id}",
            "label": rel.get_relationship_type_display(),
            "claim_basis": rel.claim_basis,
            "claim_basis_label": rel.get_claim_basis_display(),
            "evidence_type": rel.get_evidence_type_display(),
            "evidence_reference": rel.evidence_reference,
            "strength": rel.strength,
            "directional": rel.is_directional,
            "url": reverse("politician_detail", args=[rel.from_politician_id]),
        }})
    if person is not None:
        people.setdefault(person.pk, person)
    nodes = [{"data": {"id": f"person-{p.pk}", "label": p.full_name, "url": reverse("politician_detail", args=[p.pk])}}
             for p in people.values()]
    return {
        "nodes": nodes,
        "edges": edges,
        "meta": {"node_count": len(nodes), "edge_count": len(edges), "include_pending": include_pending,
                 "evidence": evidence, "type": rel_type},
    }


class GraphDataView(View):
    def get(self, request, *args, **kwargs):
        person = None
        person_id = request.GET.get("person")
        if person_id:
            person = get_object_or_404(Politician.objects.filter(**PUBLIC), pk=person_id)
        depth = min(3, max(1, int(request.GET.get("depth", 2) or 2)))
        return JsonResponse(_graph_payload(request, person=person, depth=depth))


class PersonGraphView(DetailView):
    template_name = "politics/person_graph.html"
    context_object_name = "politician"

    def get_queryset(self):
        return Politician.objects.filter(**PUBLIC)

    def get_context_data(self, **kw):
        from apps.core.models import ClaimBasis

        ctx = super().get_context_data(**kw)
        depth = min(3, max(1, int(self.request.GET.get("depth", 2) or 2)))
        ctx["depth"] = depth
        ctx["payload"] = _graph_payload(self.request, person=self.object, depth=depth)
        ctx["claim_basis_choices"] = ClaimBasis.choices
        return ctx


class InfluenceListView(ListView):
    template_name = "politics/influence_list.html"
    context_object_name = "assessments"

    def get_queryset(self):
        qs = InfluenceAssessment.objects.select_related("politician", "term", "approver", "author")
        if not (self.request.user.is_authenticated and self.request.user.can_view_analyst_notes):
            qs = qs.filter(status=InfluenceAssessment.Status.APPROVED, **PUBLIC)
        return qs

    def get_context_data(self, **kw):
        from apps.politics.services.influence import score_breakdown

        ctx = super().get_context_data(**kw)
        rows = []
        for assessment in ctx["assessments"]:
            rows.append({"assessment": assessment, **score_breakdown(assessment)})
        rows.sort(key=lambda row: (row["weighted_score"] is None, -(row["weighted_score"] or 0)))
        ctx["rows"] = rows
        ctx["can_edit"] = self.request.user.is_authenticated and self.request.user.can_edit_records
        return ctx


class InfluenceDetailView(DetailView):
    template_name = "politics/influence_detail.html"
    context_object_name = "assessment"

    def get_queryset(self):
        qs = InfluenceAssessment.objects.select_related("politician", "term", "approver", "author")
        if not (self.request.user.is_authenticated and self.request.user.can_view_analyst_notes):
            qs = qs.filter(status=InfluenceAssessment.Status.APPROVED, **PUBLIC)
        return qs

    def get_context_data(self, **kw):
        from apps.politics.services.influence import can_approve, score_breakdown

        ctx = super().get_context_data(**kw)
        ctx["breakdown"] = score_breakdown(self.object)
        ctx["can_approve"] = can_approve(self.request.user, self.object)
        ctx["is_analyst"] = getattr(self.request.user, "can_view_analyst_notes", False)
        return ctx


class InfluenceReviewView(LoginRequiredMixin, RoleRequiredMixin, View):
    allowed_roles = VERIFIER_ROLES

    def post(self, request, pk):
        from apps.politics.services.influence import approve, reject

        assessment = get_object_or_404(InfluenceAssessment, pk=pk)
        decision = request.POST.get("decision")
        note = request.POST.get("note", "").strip()
        try:
            if decision == "approve":
                approve(assessment, request.user, note)
                messages.success(request, "Assessment approved and published.")
            elif decision == "reject":
                reject(assessment, request.user, note)
                messages.warning(request, "Assessment rejected and returned to the author.")
            else:
                messages.error(request, "Unknown decision.")
        except PermissionError:
            messages.error(request, "You cannot review this assessment (authors cannot approve their own work).")
            return redirect("influence_detail", pk=pk)
        return redirect("influence_detail", pk=pk)


class ScenarioListView(ListView):
    template_name = "politics/scenario_list.html"
    context_object_name = "scenarios"

    def get_queryset(self):
        qs = GovernmentFormationScenario.objects.filter(**PUBLIC).select_related("election", "term")
        if not (self.request.user.is_authenticated and self.request.user.can_view_analyst_notes):
            qs = qs.filter(verification_status=settings.PUBLIC_VERIFICATION_STATUS)
        return qs

    def get_context_data(self, **kw):
        from apps.politics.services.forecasting import describe_model, latest_forecast

        ctx = super().get_context_data(**kw)
        rows = []
        for scenario in ctx["scenarios"]:
            rows.append({"scenario": scenario, "forecast": latest_forecast(scenario)})
        ctx["rows"] = rows
        ctx["model"] = describe_model()
        ctx["is_analyst"] = getattr(self.request.user, "can_view_analyst_notes", False)
        return ctx


class ScenarioDetailView(DetailView):
    template_name = "politics/scenario_detail.html"
    context_object_name = "scenario"

    def get_queryset(self):
        qs = GovernmentFormationScenario.objects.select_related("election", "term").prefetch_related("key_actors")
        if not (self.request.user.is_authenticated and self.request.user.can_view_analyst_notes):
            qs = qs.filter(**PUBLIC)
        return qs

    def get_context_data(self, **kw):
        from apps.politics.services.forecasting import compute_scenario, describe_model, latest_forecast

        ctx = super().get_context_data(**kw)
        ctx["computed"] = compute_scenario(self.object)
        ctx["forecast"] = latest_forecast(self.object)
        ctx["model"] = describe_model()
        ctx["is_analyst"] = getattr(self.request.user, "can_view_analyst_notes", False)
        ctx["history"] = self.object.forecasts.all()[:10]
        return ctx


class ScenarioEditView(LoginRequiredMixin, RoleRequiredMixin, UpdateView):
    template_name = "politics/scenario_form.html"
    form_class = ScenarioForm
    allowed_roles = ANALYST_ROLES

    def get_queryset(self):
        return GovernmentFormationScenario.objects.all()

    def form_valid(self, form):
        from apps.politics.services.forecasting import save_forecast

        response = super().form_valid(form)
        forecast = save_forecast(self.object, self.request.user)
        if forecast.probability is None:
            messages.warning(self.request, f"Assumptions saved. Model output: insufficient data — "
                                           f"{forecast.insufficient_reason}")
        else:
            messages.success(self.request, f"Assumptions saved. New forecast snapshot: "
                                            f"{float(forecast.probability):.1%}.")
        return response

    def get_success_url(self):
        return reverse("scenario_detail", args=[self.object.pk])


class ScenarioCompareView(TemplateView):
    template_name = "politics/scenario_compare.html"

    def get_context_data(self, **kw):
        from apps.politics.services.forecasting import comparison_rows, describe_model

        ctx = super().get_context_data(**kw)
        scenarios = list(GovernmentFormationScenario.objects.filter(**PUBLIC).select_related("election", "term"))
        ctx["rows"] = comparison_rows(scenarios)
        ctx["model"] = describe_model()
        ctx["is_analyst"] = getattr(self.request.user, "can_view_analyst_notes", False)
        return ctx


class PartyPerformanceView(TemplateView):
    """Party win/loss analytics: electoral popularity next to parliamentary seats."""

    template_name = "politics/party_performance.html"

    def get_context_data(self, **kw):
        from apps.politics.services.analytics import party_performance

        ctx = super().get_context_data(**kw)
        elections = Election.objects.filter(**PUBLIC).order_by("-polling_start")
        election = elections.filter(pk=self.request.GET.get("election")).first() if self.request.GET.get("election") \
            else elections.first()
        term = ParliamentaryTerm.objects.filter(is_current=True).first() or \
            ParliamentaryTerm.objects.order_by("-start_date").first()
        ctx["performance"] = party_performance(election, term)
        ctx["elections"] = elections
        ctx["selected_election"] = election
        ctx["term"] = term
        return ctx


class ElectorateMapView(TemplateView):
    template_name = "politics/electorate_map.html"

    def get_context_data(self, **kw):
        from apps.politics.models import ElectorateBoundary

        ctx = super().get_context_data(**kw)
        boundaries = ElectorateBoundary.objects.filter(**PUBLIC)
        ctx["boundary_count"] = boundaries.count()
        ctx["electorate_count"] = Electorate.objects.filter(**PUBLIC).count()
        ctx["geojson_url"] = reverse("electorate_geojson")
        return ctx


class ElectorateGeoJSONView(View):
    """FeatureCollection of verified electorate boundaries."""

    def get(self, request, *args, **kwargs):
        from apps.politics.models import ElectorateBoundary

        features = []
        for boundary in ElectorateBoundary.objects.filter(**PUBLIC).select_related("electorate", "electorate__province"):
            electorate = boundary.electorate
            features.append({
                "type": "Feature",
                "geometry": boundary.geojson,
                "properties": {
                    "name": electorate.name,
                    "province": electorate.province.name if electorate.province else "",
                    "url": reverse("electorate_detail", args=[electorate.pk]),
                },
            })
        return JsonResponse({"type": "FeatureCollection", "features": features})


class MovementTimelineView(ListView):
    """Dated party-system events, newest first."""

    template_name = "politics/movement_timeline.html"
    context_object_name = "movements"
    paginate_by = 50

    def get_queryset(self):
        from apps.politics.models import PartyMovement

        qs = PartyMovement.objects.filter(**PUBLIC).select_related(
            "politician", "from_party", "to_party", "coalition", "new_leader", "previous_leader")
        kind = self.request.GET.get("kind", "").strip()
        if kind:
            qs = qs.filter(kind=kind)
        return qs

    def get_context_data(self, **kw):
        from apps.politics.models import PartyMovement

        ctx = super().get_context_data(**kw)
        ctx["kinds"] = PartyMovement.Kind.choices
        ctx["selected_kind"] = self.request.GET.get("kind", "")
        grouped = {}
        for movement in ctx["movements"]:
            grouped.setdefault(movement.date.year, []).append(movement)
        ctx["grouped"] = grouped
        return ctx


class WorkspaceListView(ListView):
    template_name = "politics/workspace_list.html"
    context_object_name = "workspaces"

    def get_queryset(self):
        from apps.politics.models import ElectionWorkspace

        return ElectionWorkspace.objects.filter(**PUBLIC).select_related("election", "term")


class WorkspaceDetailView(DetailView):
    template_name = "politics/workspace_detail.html"
    context_object_name = "workspace"
    slug_field = "slug"
    slug_url_kwarg = "slug"

    def get_queryset(self):
        from apps.politics.models import ElectionWorkspace

        return ElectionWorkspace.objects.filter(**PUBLIC).select_related("election", "term").prefetch_related(
            "focus_electorates")

    def get_context_data(self, **kw):
        from apps.politics.services.workspace import workspace_readiness

        ctx = super().get_context_data(**kw)
        ctx["readiness"] = workspace_readiness(self.object)
        ctx["is_analyst"] = getattr(self.request.user, "can_view_analyst_notes", False)
        ctx["days_to_polling"] = None
        if self.object.polling_start:
            delta = (self.object.polling_start - timezone.localdate()).days
            ctx["days_to_polling"] = delta
        return ctx
