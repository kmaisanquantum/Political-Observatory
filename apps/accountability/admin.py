from django.contrib import admin

from apps.core.admin import ProvenanceAdmin

from . import models as m


@admin.register(m.GovernmentDepartment)
class GovernmentDepartmentAdmin(ProvenanceAdmin):
    list_display = ("name", "acronym", "parent", "verification_status")
    search_fields = ("name", "acronym")
    autocomplete_fields = ()


@admin.register(m.BudgetAllocation)
class BudgetAllocationAdmin(ProvenanceAdmin):
    list_display = ("department", "fiscal_year", "amount", "currency", "verification_status")
    list_filter = ProvenanceAdmin.list_filter + ("fiscal_year",)
    search_fields = ("department__name", "category", "evidence_reference")
    autocomplete_fields = ("department",)


@admin.register(m.PublicProject)
class PublicProjectAdmin(ProvenanceAdmin):
    list_display = ("name", "department", "status", "stated_value", "verification_status")
    list_filter = ProvenanceAdmin.list_filter + ("status",)
    search_fields = ("name", "description")
    autocomplete_fields = ("department", "electorate", "budget_allocation")


@admin.register(m.Contractor)
class ContractorAdmin(ProvenanceAdmin):
    list_display = ("name", "registration_number", "country", "verification_status")
    search_fields = ("name", "registration_number")


@admin.register(m.ProcurementContract)
class ProcurementContractAdmin(ProvenanceAdmin):
    list_display = ("reference", "contractor", "project", "value", "awarded_date", "verification_status")
    list_filter = ProvenanceAdmin.list_filter + ("method",)
    search_fields = ("reference", "contractor__name", "evidence_reference")
    autocomplete_fields = ("project", "department", "contractor")


class AuditContractLinkInline(admin.TabularInline):
    model = m.AuditContractLink
    extra = 0
    autocomplete_fields = ("contract",)


@admin.register(m.AuditReport)
class AuditReportAdmin(ProvenanceAdmin):
    list_display = ("title", "report_number", "auditor", "department", "published_date", "verification_status")
    list_filter = ProvenanceAdmin.list_filter + ("stage",)
    search_fields = ("title", "report_number", "auditor", "evidence_reference")
    autocomplete_fields = ("department",)
    inlines = [AuditContractLinkInline]


@admin.register(m.Investigation)
class InvestigationAdmin(ProvenanceAdmin):
    list_display = ("title", "stage", "lead_body", "opened_date", "verification_status")
    list_filter = ProvenanceAdmin.list_filter + ("stage",)
    search_fields = ("title", "reference", "lead_body")
    autocomplete_fields = ("subject_politician", "subject_department")
    date_hierarchy = "opened_date"


@admin.register(m.CourtCase)
class CourtCaseAdmin(ProvenanceAdmin):
    list_display = ("case_number", "court", "stage", "filed_date", "decision_date", "verification_status")
    list_filter = ProvenanceAdmin.list_filter + ("stage",)
    search_fields = ("case_number", "court", "parties", "evidence_reference")
    autocomplete_fields = ("subject_politician",)


@admin.register(m.AccountabilityRecord)
class AccountabilityRecordAdmin(ProvenanceAdmin):
    list_display = ("title", "stage", "subject_politician", "subject_department", "amount_involved",
                    "verification_status")
    list_filter = ProvenanceAdmin.list_filter + ("stage",)
    search_fields = ("title", "allegation_text", "finding_text", "evidence_reference")
    autocomplete_fields = ("investigation", "subject_politician", "subject_department", "court_case", "audit_report")
    fieldsets = (
        (None, {"fields": ("title", "stage", "investigation")}),
        ("Subject", {"fields": ("subject_politician", "subject_department", "subject_text")}),
        ("Substance", {"fields": ("allegation_text", "finding_text", "outcome_text")}),
        ("Amount and period", {"fields": ("amount_involved", "currency", "period_start", "period_end")}),
        ("Linked records", {"fields": ("court_case", "audit_report")}),
        ("Evidence", {"fields": ("claim_basis", "evidence_type", "evidence_reference", "source_url",
                                 "evidence_document", "confidence", "source", "source_reference")}),
        ("Verification", {"fields": ("verification_status", "verified_by", "verified_at", "created_by")}),
    )


@admin.register(m.PolicyCommitment)
class PolicyCommitmentAdmin(ProvenanceAdmin):
    list_display = ("title", "party", "politician", "department", "made_date", "due_date", "verification_status")
    search_fields = ("title", "commitment_text", "evidence_reference")
    autocomplete_fields = ("party", "politician", "department")


class PerformanceAssessmentInline(admin.TabularInline):
    model = m.PerformanceAssessment
    extra = 0
    fields = ("status", "assessment_date", "review_date", "evidence_reference", "verification_status")


@admin.register(m.PerformanceAssessment)
class PerformanceAssessmentAdmin(ProvenanceAdmin):
    list_display = ("commitment", "status", "assessment_date", "review_date", "verification_status")
    list_filter = ProvenanceAdmin.list_filter + ("status",)
    search_fields = ("commitment__title", "evidence_reference", "evidence_note")
    autocomplete_fields = ("commitment",)
