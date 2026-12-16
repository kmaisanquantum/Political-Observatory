from django.conf import settings
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.db.models import Count, Q
from django.shortcuts import redirect
from django.views.generic import DetailView, FormView, ListView, TemplateView

from apps.accounts.models import EDITOR_ROLES
from apps.accounts.permissions import RoleRequiredMixin

from .forms import ElectionImportForm
from .models import (
    Coalition,
    ElectionImportBatch,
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
