from django.contrib import admin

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

    def get_fields(self, request, obj=None):
        fields = super().get_fields(request, obj)
        return fields if request.user.can_view_analyst_notes else [f for f in fields if f != "analyst_notes"]


@admin.register(m.Politician)
class PoliticianAdmin(ProvenanceAdmin):
    list_display = ("full_name", "verification_status", "updated_at")
    search_fields = ("full_name",)
    inlines = [PartyMembershipInline, ParliamentaryMembershipInline]


@admin.register(m.PartyMembership, m.ParliamentaryMembership)
class MembershipAdmin(ProvenanceAdmin):
    list_display = ("__str__", "start_date", "end_date", "verification_status")


@admin.register(m.ParliamentaryTerm, m.Election)
class TermElectionAdmin(ProvenanceAdmin):
    pass
