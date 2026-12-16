from django.contrib import admin, messages

from apps.core.admin import ProvenanceAdmin, RoleAdmin
from . import models as m


class PartyMembershipInline(admin.TabularInline):
    model = m.PartyMembership
    extra = 0
    fields = ("party", "start_date", "end_date", "source", "source_reference", "verification_status")


class ParliamentaryMembershipInline(admin.TabularInline):
    model = m.ParliamentaryMembership
    extra = 0
    fields = ("term", "electorate", "start_date", "end_date", "source", "verification_status")


class CoalitionMembershipInline(admin.TabularInline):
    model = m.CoalitionMembership
    extra = 0
    fields = ("party", "role", "start_date", "end_date", "source_reference", "verification_status")


@admin.register(m.Province)
class ProvinceAdmin(RoleAdmin):
    search_fields = ("name",)


@admin.register(m.Electorate)
class ElectorateAdmin(ProvenanceAdmin):
    list_display = ("name", "province", "electorate_type", "is_active", "verification_status")
    list_filter = ProvenanceAdmin.list_filter + ("province", "electorate_type")
    search_fields = ("name",)


@admin.register(m.PoliticalParty)
class PoliticalPartyAdmin(ProvenanceAdmin):
    list_display = ("name", "abbreviation", "registration_status", "verification_status")
    list_filter = ProvenanceAdmin.list_filter + ("registration_status",)
    search_fields = ("name", "abbreviation")
    autocomplete_fields = ()

    def get_fields(self, request, obj=None):
        fields = super().get_fields(request, obj)
        return fields if request.user.can_view_analyst_notes else [f for f in fields if f != "analyst_notes"]


@admin.register(m.Politician)
class PoliticianAdmin(ProvenanceAdmin):
    list_display = ("full_name", "verification_status", "updated_at")
    search_fields = ("full_name",)
    inlines = [PartyMembershipInline, ParliamentaryMembershipInline]

    def get_fields(self, request, obj=None):
        fields = super().get_fields(request, obj)
        return fields if request.user.can_view_analyst_notes else [f for f in fields if f != "analyst_notes"]


@admin.register(m.PartyMembership, m.ParliamentaryMembership)
class MembershipAdmin(ProvenanceAdmin):
    list_display = ("__str__", "start_date", "end_date", "verification_status")


@admin.register(m.ParliamentaryTerm)
class TermAdmin(ProvenanceAdmin):
    list_display = ("label", "start_date", "end_date", "total_seats", "is_current", "verification_status")


@admin.register(m.Election)
class ElectionAdmin(ProvenanceAdmin):
    list_display = ("name", "election_type", "polling_start", "term", "is_upcoming", "verification_status")
    list_filter = ProvenanceAdmin.list_filter + ("election_type", "is_upcoming")


@admin.register(m.ElectionResult)
class ElectionResultAdmin(ProvenanceAdmin):
    list_display = ("__str__", "party", "votes", "rank", "is_declared_winner", "verification_status")
    list_filter = ProvenanceAdmin.list_filter + ("is_declared_winner", "election")
    search_fields = ("candidate_name", "politician__full_name", "electorate__name")
    autocomplete_fields = ("electorate", "politician", "party")
    list_select_related = ("election", "electorate", "politician", "party")


class ElectionImportErrorInline(admin.TabularInline):
    model = m.ElectionImportError
    extra = 0
    readonly_fields = ("row_number", "column", "message", "raw_data")
    can_delete = False


@admin.register(m.ElectionImportBatch)
class ElectionImportBatchAdmin(RoleAdmin):
    list_display = ("__str__", "election", "status", "rows_total", "rows_imported", "rows_failed", "created_at")
    list_filter = ("status", "dry_run")
    readonly_fields = ("rows_total", "rows_imported", "rows_failed", "summary", "finished_at")
    inlines = [ElectionImportErrorInline]

    def has_add_permission(self, request):
        return False


@admin.register(m.Coalition)
class CoalitionAdmin(ProvenanceAdmin):
    list_display = ("name", "kind", "term", "formed_date", "dissolved_date", "verification_status")
    list_filter = ProvenanceAdmin.list_filter + ("kind",)
    search_fields = ("name",)
    autocomplete_fields = ()
    inlines = [CoalitionMembershipInline]

    def get_fields(self, request, obj=None):
        fields = super().get_fields(request, obj)
        return fields if request.user.can_view_analyst_notes else [f for f in fields if f != "analyst_notes"]


@admin.register(m.CoalitionMembership)
class CoalitionMembershipAdmin(ProvenanceAdmin):
    list_display = ("__str__", "role", "start_date", "end_date", "verification_status")
    list_filter = ProvenanceAdmin.list_filter + ("role",)


@admin.register(m.PoliticalRelationship)
class PoliticalRelationshipAdmin(ProvenanceAdmin):
    list_display = ("__str__", "claim_basis", "evidence_type", "strength", "verification_status")
    list_filter = ProvenanceAdmin.list_filter + ("claim_basis", "evidence_type", "relationship_type")
    search_fields = ("from_politician__full_name", "to_politician__full_name", "description")
    autocomplete_fields = ("from_politician", "to_politician")
    fieldsets = (
        (None, {"fields": ("from_politician", "to_politician", "relationship_type", "is_directional", "strength")}),
        ("Evidence", {"fields": ("claim_basis", "evidence_type", "evidence_reference", "source_url",
                                 "evidence_document", "confidence", "source", "source_reference")}),
        ("Details", {"fields": ("description", "valid_from", "valid_to")}),
        ("Verification", {"fields": ("verification_status", "verified_by", "verified_at", "created_by")}),
    )


class InfluenceScoreInline(admin.TabularInline):
    model = m.InfluenceScore
    extra = 0
    fields = ("dimension", "score", "rationale", "evidence_reference", "source", "source_url")


@admin.register(m.InfluenceDimension)
class InfluenceDimensionAdmin(RoleAdmin):
    list_display = ("label", "key", "weight", "is_active", "sort_order")
    list_editable = ("weight", "is_active", "sort_order")
    search_fields = ("label", "key")


@admin.register(m.InfluenceAssessment)
class InfluenceAssessmentAdmin(ProvenanceAdmin):
    list_display = ("politician", "status", "confidence", "author", "approver", "updated_at")
    list_filter = ProvenanceAdmin.list_filter + ("status", "confidence")
    search_fields = ("politician__full_name", "summary")
    autocomplete_fields = ("politician",)
    inlines = [InfluenceScoreInline]
    actions = ["submit_for_approval", "approve_selected"]
    fieldsets = (
        (None, {"fields": ("politician", "term", "methodology_version", "status", "confidence")}),
        ("Rationale", {"fields": ("summary", "limitations", "analyst_notes")}),
        ("Workflow", {"fields": ("author", "approver", "submitted_at", "reviewed_at", "review_note")}),
        ("Provenance", {"fields": ("verification_status", "verified_by", "verified_at", "created_by")}),
    )

    def get_fields(self, request, obj=None):
        fields = super().get_fields(request, obj)
        if request.user.can_view_analyst_notes:
            return fields
        return [f for f in fields if f != "analyst_notes"]

    @admin.action(description="Submit for approval")
    def submit_for_approval(self, request, queryset):
        from apps.politics.services.influence import submit

        count = 0
        for assessment in queryset:
            if assessment.status in (m.InfluenceAssessment.Status.DRAFT, m.InfluenceAssessment.Status.REJECTED):
                submit(assessment)
                count += 1
        self.message_user(request, f"{count} assessment(s) submitted for approval.")

    @admin.action(description="Approve selected (records you as approver)")
    def approve_selected(self, request, queryset):
        from apps.politics.services.influence import approve

        approved = 0
        for assessment in queryset:
            if assessment.author_id == request.user.pk:
                self.message_user(request, f"Skipped {assessment}: you are the author.",
                                  level=messages.WARNING)
                continue
            approve(assessment, request.user, "Approved via admin action.")
            approved += 1
        self.message_user(request, f"{approved} assessment(s) approved.")


@admin.register(m.InfluenceScore)
class InfluenceScoreAdmin(RoleAdmin):
    list_display = ("assessment", "dimension", "score")
    list_filter = ("dimension",)


@admin.register(m.GovernmentFormationScenario)
class GovernmentFormationScenarioAdmin(ProvenanceAdmin):
    list_display = ("name", "kind", "term", "confidence", "verification_status", "updated_at")
    list_filter = ProvenanceAdmin.list_filter + ("kind", "confidence")
    search_fields = ("name", "description")
    filter_horizontal = ("key_actors",)
    actions = ["recompute_forecast"]

    def get_fields(self, request, obj=None):
        fields = super().get_fields(request, obj)
        if request.user.can_view_analyst_notes:
            return fields
        return [f for f in fields if f != "analyst_notes"]

    @admin.action(description="Recompute and store a forecast snapshot")
    def recompute_forecast(self, request, queryset):
        from apps.politics.services.forecasting import save_forecast

        for scenario in queryset:
            forecast = save_forecast(scenario, request.user)
            value = "insufficient data" if forecast.probability is None else f"{float(forecast.probability):.1%}"
            self.message_user(request, f"{scenario}: {value}")


@admin.register(m.Forecast)
class ForecastAdmin(RoleAdmin):
    list_display = ("scenario", "probability", "insufficient_reason", "model_version", "computed_at")
    readonly_fields = ("scenario", "probability", "insufficient_reason", "model_version", "seat_basis", "inputs",
                       "computed_by", "computed_at")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(m.ElectorateBoundary)
class ElectorateBoundaryAdmin(ProvenanceAdmin):
    list_display = ("electorate", "source_note", "verification_status", "updated_at")
    search_fields = ("electorate__name", "source_note")
    autocomplete_fields = ("electorate",)


@admin.register(m.PartyMovement)
class PartyMovementAdmin(ProvenanceAdmin):
    list_display = ("date", "kind", "politician", "from_party", "to_party", "verification_status")
    list_filter = ProvenanceAdmin.list_filter + ("kind",)
    date_hierarchy = "date"
    autocomplete_fields = ("politician", "from_party", "to_party", "new_leader", "previous_leader")
    fieldsets = (
        (None, {"fields": ("date", "kind", "description")}),
        ("Subject", {"fields": ("politician", "from_party", "to_party", "coalition", "previous_leader", "new_leader")}),
        ("Evidence", {"fields": ("claim_basis", "evidence_type", "evidence_reference", "source_url",
                                 "evidence_document", "confidence", "source", "source_reference")}),
        ("Verification", {"fields": ("verification_status", "verified_by", "verified_at", "created_by")}),
    )


@admin.register(m.ElectionWorkspace)
class ElectionWorkspaceAdmin(ProvenanceAdmin):
    list_display = ("name", "slug", "polling_start", "term", "verification_status")
    search_fields = ("name", "slug", "brief")
    prepopulated_fields = {"slug": ("name",)}
    filter_horizontal = ("focus_electorates",)

    def get_fields(self, request, obj=None):
        fields = super().get_fields(request, obj)
        if request.user.can_view_analyst_notes:
            return fields
        return [f for f in fields if f != "analyst_notes"]
