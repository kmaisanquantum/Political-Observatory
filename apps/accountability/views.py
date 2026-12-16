"""Public and analyst views for accountability and public money."""
from django.conf import settings
from django.db.models import Sum
from django.views.generic import DetailView, ListView, TemplateView

from .models import (
    AccountabilityRecord,
    AuditReport,
    CourtCase,
    GovernmentDepartment,
    Investigation,
    PolicyCommitment,
    ProcurementContract,
    PublicProject,
    Stage,
)

PUBLIC = {"verification_status": settings.PUBLIC_VERIFICATION_STATUS}


def _public_queryset(model):
    return model.objects.filter(**PUBLIC)


class AccountabilityListView(ListView):
    template_name = "accountability/accountability_list.html"
    context_object_name = "records"
    paginate_by = 25

    def get_queryset(self):
        qs = _public_queryset(AccountabilityRecord).select_related(
            "subject_politician", "subject_department", "investigation", "court_case")
        stage = self.request.GET.get("stage", "").strip()
        if stage:
            qs = qs.filter(stage=stage)
        return qs

    def get_context_data(self, **kw):
        ctx = super().get_context_data(**kw)
        ctx["stages"] = Stage.choices
        ctx["selected_stage"] = self.request.GET.get("stage", "")
        ctx["stage_counts"] = {
            stage: _public_queryset(AccountabilityRecord).filter(stage=stage).count()
            for stage, _ in Stage.choices
        }
        return ctx


class AccountabilityDetailView(DetailView):
    template_name = "accountability/accountability_detail.html"
    context_object_name = "record"

    def get_queryset(self):
        return _public_queryset(AccountabilityRecord).select_related(
            "subject_politician", "subject_department", "investigation", "court_case", "audit_report",
            "evidence_document")


class InvestigationListView(ListView):
    template_name = "accountability/investigation_list.html"
    context_object_name = "investigations"
    paginate_by = 25

    def get_queryset(self):
        return _public_queryset(Investigation).select_related("subject_politician", "subject_department")


class CourtCaseListView(ListView):
    template_name = "accountability/courtcase_list.html"
    context_object_name = "cases"
    paginate_by = 25

    def get_queryset(self):
        return _public_queryset(CourtCase).select_related("subject_politician")


class AuditReportListView(ListView):
    template_name = "accountability/audit_list.html"
    context_object_name = "reports"
    paginate_by = 25

    def get_queryset(self):
        return _public_queryset(AuditReport).select_related("department")


class DepartmentListView(ListView):
    template_name = "accountability/department_list.html"
    context_object_name = "departments"

    def get_queryset(self):
        return _public_queryset(GovernmentDepartment).prefetch_related("allocations", "projects")

    def get_context_data(self, **kw):
        ctx = super().get_context_data(**kw)
        ctx["totals"] = (_public_queryset(GovernmentDepartment)
                         .filter(allocations__verification_status=settings.PUBLIC_VERIFICATION_STATUS)
                         .aggregate(total=Sum("allocations__amount"))["total"])
        return ctx


class DepartmentDetailView(DetailView):
    template_name = "accountability/department_detail.html"
    context_object_name = "department"

    def get_queryset(self):
        return _public_queryset(GovernmentDepartment)

    def get_context_data(self, **kw):
        ctx = super().get_context_data(**kw)
        ctx["allocations"] = self.object.allocations.filter(**PUBLIC).order_by("-fiscal_year")
        ctx["projects"] = self.object.projects.filter(**PUBLIC)
        ctx["contracts"] = self.object.contracts.filter(**PUBLIC).select_related("contractor", "project")
        ctx["audit_reports"] = self.object.audit_reports.filter(**PUBLIC)
        ctx["records"] = self.object.accountability_records.filter(**PUBLIC)
        return ctx


class ProjectDetailView(DetailView):
    """Office -> department -> project -> procurement -> contractor -> audit record."""

    template_name = "accountability/project_detail.html"
    context_object_name = "project"

    def get_queryset(self):
        return _public_queryset(PublicProject).select_related("department", "electorate", "budget_allocation")

    def get_context_data(self, **kw):
        ctx = super().get_context_data(**kw)
        contracts = self.object.contracts.filter(**PUBLIC).select_related("contractor", "department")
        chain = []
        for contract in contracts:
            links = contract.audit_links.select_related("audit_report").filter(
                audit_report__verification_status=settings.PUBLIC_VERIFICATION_STATUS,
                audit_report__evidence_reference__isnull=False,
            ).exclude(audit_report__evidence_reference="")
            chain.append({"contract": contract, "audit_links": [link for link in links if link.evidence_reference]})
        ctx["chain"] = chain
        ctx["audit_reports"] = _public_queryset(AuditReport).filter(
            contract_links__contract__project=self.object).distinct()
        ctx["records"] = _public_queryset(AccountabilityRecord).filter(audit_report__in=ctx["audit_reports"])
        return ctx


class MoneyOverviewView(TemplateView):
    template_name = "accountability/money_overview.html"

    def get_context_data(self, **kw):
        from django.db.models import Q

        from .models import BudgetAllocation

        ctx = super().get_context_data(**kw)
        public_allocation = Q(allocations__verification_status=settings.PUBLIC_VERIFICATION_STATUS)
        ctx["department_count"] = _public_queryset(GovernmentDepartment).count()
        ctx["project_count"] = _public_queryset(PublicProject).count()
        ctx["contract_count"] = _public_queryset(ProcurementContract).count()
        ctx["audit_count"] = _public_queryset(AuditReport).count()
        ctx["total_budget"] = _public_queryset(BudgetAllocation).aggregate(total=Sum("amount"))["total"]
        ctx["by_department"] = (_public_queryset(GovernmentDepartment)
                                .annotate(allocated=Sum("allocations__amount", filter=public_allocation))
                                .order_by("-allocated")[:15])
        ctx["recent_projects"] = _public_queryset(PublicProject).select_related("department").order_by("-updated_at")[:10]
        ctx["recent_audits"] = _public_queryset(AuditReport).select_related("department")[:10]
        return ctx


class CommitmentListView(ListView):
    template_name = "accountability/commitment_list.html"
    context_object_name = "commitments"
    paginate_by = 25

    def get_queryset(self):
        return _public_queryset(PolicyCommitment).select_related("party", "politician", "department").prefetch_related(
            "assessments")

    def get_context_data(self, **kw):
        ctx = super().get_context_data(**kw)
        rows = []
        for commitment in ctx["commitments"]:
            latest = commitment.assessments.filter(**PUBLIC).order_by("-assessment_date").first()
            rows.append({"commitment": commitment, "latest": latest})
        ctx["rows"] = rows
        return ctx


class CommitmentDetailView(DetailView):
    template_name = "accountability/commitment_detail.html"
    context_object_name = "commitment"

    def get_queryset(self):
        return _public_queryset(PolicyCommitment).select_related("party", "politician", "department")

    def get_context_data(self, **kw):
        ctx = super().get_context_data(**kw)
        ctx["assessments"] = self.object.assessments.filter(**PUBLIC).order_by("-assessment_date")
        ctx["latest"] = ctx["assessments"].first()
        return ctx
