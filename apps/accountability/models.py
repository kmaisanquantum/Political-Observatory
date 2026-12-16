"""Accountability and public-money models.

Two rules shape this module:
1. The eight-stage classification is never collapsed. An allegation is a stage,
   not a finding; a conviction is a different stage from a court proceeding.
2. A link in the money chain (office -> department -> project -> procurement ->
   contractor -> audit record) only exists when a documentary reference is
   recorded for it.
"""
from django.core.exceptions import ValidationError
from django.db import models
from django.urls import reverse

from apps.core.models import EvidenceMixin, ProvenanceModel


class Stage(models.TextChoices):
    """The eight-stage accountability classification."""

    ALLEGATION = "allegation", "Allegation"
    REPORTED_CONCERN = "reported_concern", "Reported concern"
    INVESTIGATION_COMMENCED = "investigation_commenced", "Investigation commenced"
    OFFICIAL_FINDINGS = "official_findings", "Official findings"
    COURT_PROCEEDINGS = "court_proceedings", "Court proceedings"
    CONVICTION = "conviction", "Conviction"
    ACQUITTAL = "acquittal", "Acquittal"
    DISMISSED = "dismissed_withdrawn", "Dismissed / withdrawn"

    @classmethod
    def is_finding(cls, stage):
        return stage in {cls.OFFICIAL_FINDINGS, cls.CONVICTION, cls.ACQUITTAL, cls.DISMISSED}


class GovernmentDepartment(ProvenanceModel):
    name = models.CharField(max_length=200, unique=True)
    acronym = models.CharField(max_length=20, blank=True)
    parent = models.ForeignKey("self", null=True, blank=True, on_delete=models.SET_NULL, related_name="children")
    description = models.TextField(blank=True)
    website = models.URLField(blank=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return f"{self.name}{f' ({self.acronym})' if self.acronym else ''}"

    def get_absolute_url(self):
        return reverse("department_detail", args=[self.pk])


class BudgetAllocation(ProvenanceModel, EvidenceMixin):
    department = models.ForeignKey(GovernmentDepartment, on_delete=models.CASCADE, related_name="allocations")
    fiscal_year = models.CharField(max_length=12, help_text="e.g. 2024 or 2024-25, exactly as published.")
    amount = models.DecimalField(max_digits=18, decimal_places=2)
    currency = models.CharField(max_length=3, default="PGK")
    category = models.CharField(max_length=120, blank=True)
    note = models.TextField(blank=True)

    class Meta:
        ordering = ["-fiscal_year", "department__name"]

    def __str__(self):
        return f"{self.department} {self.fiscal_year}: {self.amount} {self.currency}"

    def clean(self):
        super().clean()
        if self.amount is not None and self.amount < 0:
            raise ValidationError({"amount": "A budget allocation cannot be negative."})
        if not (self.evidence_reference or "").strip():
            raise ValidationError({"evidence_reference": "A budget figure must cite its source document."})


class PublicProject(ProvenanceModel, EvidenceMixin):
    class Status(models.TextChoices):
        PLANNED = "planned", "Planned"
        UNDERWAY = "underway", "Underway"
        COMPLETED = "completed", "Completed"
        SUSPENDED = "suspended", "Suspended"
        CANCELLED = "cancelled", "Cancelled"
        UNKNOWN = "unknown", "Status not verified"

    name = models.CharField(max_length=250)
    department = models.ForeignKey(GovernmentDepartment, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="projects")
    electorate = models.ForeignKey("politics.Electorate", null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="projects")
    budget_allocation = models.ForeignKey(BudgetAllocation, null=True, blank=True, on_delete=models.SET_NULL,
                                          related_name="projects")
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.UNKNOWN)
    start_date = models.DateField(null=True, blank=True)
    end_date = models.DateField(null=True, blank=True)
    stated_value = models.DecimalField(max_digits=18, decimal_places=2, null=True, blank=True)
    currency = models.CharField(max_length=3, default="PGK")
    location_note = models.CharField(max_length=200, blank=True)
    description = models.TextField(blank=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name

    def get_absolute_url(self):
        return reverse("project_detail", args=[self.pk])


class Contractor(ProvenanceModel):
    name = models.CharField(max_length=250, unique=True)
    registration_number = models.CharField(max_length=80, blank=True)
    country = models.CharField(max_length=80, blank=True)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class ProcurementContract(ProvenanceModel, EvidenceMixin):
    class Method(models.TextChoices):
        OPEN_TENDER = "open_tender", "Open tender"
        RESTRICTED_TENDER = "restricted_tender", "Restricted tender"
        DIRECT = "direct", "Direct award"
        UNKNOWN = "unknown", "Not recorded"

    reference = models.CharField(max_length=120, unique=True)
    project = models.ForeignKey(PublicProject, null=True, blank=True, on_delete=models.SET_NULL,
                                related_name="contracts")
    department = models.ForeignKey(GovernmentDepartment, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="contracts")
    contractor = models.ForeignKey(Contractor, on_delete=models.PROTECT, related_name="contracts")
    value = models.DecimalField(max_digits=18, decimal_places=2, null=True, blank=True)
    currency = models.CharField(max_length=3, default="PGK")
    awarded_date = models.DateField(null=True, blank=True)
    method = models.CharField(max_length=20, choices=Method.choices, default=Method.UNKNOWN)
    description = models.TextField(blank=True)

    class Meta:
        ordering = ["-awarded_date", "reference"]

    def __str__(self):
        return f"{self.reference} · {self.contractor}"

    def clean(self):
        super().clean()
        if not (self.evidence_reference or "").strip():
            raise ValidationError({
                "evidence_reference": "A procurement record must cite the contract or gazette that documents it."})


class AuditReport(ProvenanceModel, EvidenceMixin):
    title = models.CharField(max_length=250)
    report_number = models.CharField(max_length=80, blank=True)
    auditor = models.CharField(max_length=200, help_text="The auditing body, e.g. Auditor-General's Office.")
    department = models.ForeignKey(GovernmentDepartment, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="audit_reports")
    period = models.CharField(max_length=80, blank=True)
    published_date = models.DateField(null=True, blank=True)
    findings_summary = models.TextField(blank=True)
    stage = models.CharField(max_length=28, choices=Stage.choices, default=Stage.OFFICIAL_FINDINGS)
    contracts = models.ManyToManyField(ProcurementContract, through="AuditContractLink", blank=True,
                                       related_name="audit_reports")

    class Meta:
        ordering = ["-published_date", "title"]

    def __str__(self):
        return f"{self.title}{f' ({self.report_number})' if self.report_number else ''}"

    def clean(self):
        super().clean()
        if not (self.evidence_reference or "").strip():
            raise ValidationError({"evidence_reference": "An audit report must cite the published report."})
        if self.stage == Stage.ALLEGATION:
            raise ValidationError({"stage": "An audit report cannot be recorded at the allegation stage."})


class AuditContractLink(models.Model):
    """A documentary link between an audit report and a procurement contract."""

    audit_report = models.ForeignKey(AuditReport, on_delete=models.CASCADE, related_name="contract_links")
    contract = models.ForeignKey(ProcurementContract, on_delete=models.CASCADE, related_name="audit_links")
    evidence_reference = models.CharField(max_length=500,
                                          help_text="Page or paragraph in the audit report that names the contract.")
    note = models.CharField(max_length=300, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["audit_report", "contract"], name="uniq_audit_contract_link")]

    def __str__(self):
        return f"{self.audit_report} ↔ {self.contract}"

    def clean(self):
        if not (self.evidence_reference or "").strip():
            raise ValidationError({"evidence_reference": "A chain link needs a documentary reference."})


class Investigation(ProvenanceModel, EvidenceMixin):
    title = models.CharField(max_length=250)
    subject_politician = models.ForeignKey("politics.Politician", null=True, blank=True, on_delete=models.SET_NULL,
                                           related_name="investigations")
    subject_department = models.ForeignKey(GovernmentDepartment, null=True, blank=True, on_delete=models.SET_NULL,
                                           related_name="investigations")
    subject_text = models.CharField(max_length=250, blank=True, help_text="Subject when it is an entity, not a person.")
    stage = models.CharField(max_length=28, choices=Stage.choices, default=Stage.REPORTED_CONCERN)
    lead_body = models.CharField(max_length=200, blank=True)
    reference = models.CharField(max_length=120, blank=True)
    opened_date = models.DateField(null=True, blank=True)
    closed_date = models.DateField(null=True, blank=True)
    summary = models.TextField(blank=True)
    outcome_text = models.TextField(blank=True)

    class Meta:
        ordering = ["-opened_date", "title"]

    def __str__(self):
        return self.title

    def clean(self):
        super().clean()
        if self.stage in {Stage.CONVICTION, Stage.ACQUITTAL}:
            raise ValidationError({"stage": "Convictions and acquittals belong on a court case, not an investigation."})
        if self.opened_date and self.closed_date and self.closed_date < self.opened_date:
            raise ValidationError({"closed_date": "A matter cannot close before it opened."})


class CourtCase(ProvenanceModel, EvidenceMixin):
    class Stage(models.TextChoices):
        COURT_PROCEEDINGS = Stage.COURT_PROCEEDINGS, "Court proceedings"
        CONVICTION = Stage.CONVICTION, "Conviction"
        ACQUITTAL = Stage.ACQUITTAL, "Acquittal"
        DISMISSED = Stage.DISMISSED, "Dismissed / withdrawn"

    case_number = models.CharField(max_length=120)
    court = models.CharField(max_length=200)
    parties = models.CharField(max_length=300, blank=True)
    subject_politician = models.ForeignKey("politics.Politician", null=True, blank=True, on_delete=models.SET_NULL,
                                           related_name="court_cases")
    stage = models.CharField(max_length=28, choices=Stage.choices, default=Stage.COURT_PROCEEDINGS)
    filed_date = models.DateField(null=True, blank=True)
    decision_date = models.DateField(null=True, blank=True)
    summary = models.TextField(blank=True)
    outcome_text = models.TextField(blank=True)

    class Meta:
        ordering = ["-filed_date", "case_number"]
        constraints = [models.UniqueConstraint(fields=["case_number", "court"], name="uniq_case_number_per_court")]

    def __str__(self):
        return f"{self.case_number} ({self.court})"

    def clean(self):
        super().clean()
        if self.stage in {Stage.CONVICTION, Stage.ACQUITTAL, Stage.DISMISSED} and not self.decision_date:
            raise ValidationError({"decision_date": "A decided case needs its decision date."})
        if not (self.evidence_reference or "").strip():
            raise ValidationError({"evidence_reference": "A court record must cite the judgment or court file."})


class AccountabilityRecord(ProvenanceModel, EvidenceMixin):
    """A single accountability matter at exactly one stage of the classification."""

    title = models.CharField(max_length=250)
    investigation = models.ForeignKey(Investigation, null=True, blank=True, on_delete=models.SET_NULL,
                                      related_name="records")
    stage = models.CharField(max_length=28, choices=Stage.choices, default=Stage.ALLEGATION)
    subject_politician = models.ForeignKey("politics.Politician", null=True, blank=True, on_delete=models.SET_NULL,
                                           related_name="accountability_records")
    subject_department = models.ForeignKey(GovernmentDepartment, null=True, blank=True, on_delete=models.SET_NULL,
                                           related_name="accountability_records")
    subject_text = models.CharField(max_length=250, blank=True)
    allegation_text = models.TextField(blank=True, help_text="What is alleged, attributed and dated.")
    finding_text = models.TextField(blank=True, help_text="Only for official findings or court outcomes.")
    outcome_text = models.TextField(blank=True)
    amount_involved = models.DecimalField(max_digits=18, decimal_places=2, null=True, blank=True)
    currency = models.CharField(max_length=3, default="PGK")
    period_start = models.DateField(null=True, blank=True)
    period_end = models.DateField(null=True, blank=True)
    court_case = models.ForeignKey(CourtCase, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="records")
    audit_report = models.ForeignKey(AuditReport, null=True, blank=True, on_delete=models.SET_NULL,
                                     related_name="records")

    class Meta:
        ordering = ["-updated_at"]
        constraints = [
            models.CheckConstraint(
                condition=~models.Q(stage="allegation") | models.Q(finding_text=""),
                name="allegation_cannot_carry_a_finding"),
            models.CheckConstraint(
                condition=~models.Q(stage__in=["official_findings", "conviction"]) | ~models.Q(finding_text=""),
                name="finding_stages_need_finding_text"),
        ]

    def __str__(self):
        return f"{self.title} ({self.get_stage_display()})"

    def get_absolute_url(self):
        return reverse("accountability_detail", args=[self.pk])

    def clean(self):
        super().clean()
        if self.stage == Stage.ALLEGATION and (self.finding_text or "").strip():
            raise ValidationError({"finding_text": "An allegation is not a finding; remove the finding text."})
        if self.stage in {Stage.OFFICIAL_FINDINGS, Stage.CONVICTION} and not (self.finding_text or "").strip():
            raise ValidationError({"finding_text": "This stage requires the finding or verdict text."})
        if self.stage == Stage.CONVICTION and not self.court_case_id:
            raise ValidationError({"court_case": "A conviction must link to the court case that produced it."})


class PolicyCommitment(ProvenanceModel, EvidenceMixin):
    title = models.CharField(max_length=250)
    party = models.ForeignKey("politics.PoliticalParty", null=True, blank=True, on_delete=models.SET_NULL,
                              related_name="commitments")
    politician = models.ForeignKey("politics.Politician", null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="commitments")
    department = models.ForeignKey(GovernmentDepartment, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="commitments")
    commitment_text = models.TextField(help_text="What was promised, in the promisor's terms.")
    made_date = models.DateField(null=True, blank=True)
    due_date = models.DateField(null=True, blank=True)

    class Meta:
        ordering = ["-made_date", "title"]

    def __str__(self):
        return self.title

    def get_absolute_url(self):
        return reverse("commitment_detail", args=[self.pk])

    def clean(self):
        super().clean()
        if not (self.evidence_reference or "").strip():
            raise ValidationError({"evidence_reference": "A commitment must cite where it was made."})


class PerformanceAssessment(ProvenanceModel, EvidenceMixin):
    class Status(models.TextChoices):
        NOT_STARTED = "not_started", "Not started"
        IN_PROGRESS = "in_progress", "In progress"
        DELAYED = "delayed", "Delayed"
        COMPLETED = "completed", "Completed"
        CANCELLED = "cancelled", "Cancelled"
        UNABLE_TO_VERIFY = "unable_to_verify", "Unable to verify"

    commitment = models.ForeignKey(PolicyCommitment, on_delete=models.CASCADE, related_name="assessments")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.UNABLE_TO_VERIFY)
    assessment_date = models.DateField()
    review_date = models.DateField(null=True, blank=True)
    evidence_note = models.TextField(blank=True)
    progress_note = models.TextField(blank=True)

    class Meta:
        ordering = ["-assessment_date"]
        constraints = [models.UniqueConstraint(fields=["commitment", "assessment_date"],
                                               name="uniq_assessment_per_commitment_date")]

    def __str__(self):
        return f"{self.commitment} · {self.get_status_display()} ({self.assessment_date})"

    def clean(self):
        super().clean()
        if self.status in {self.Status.IN_PROGRESS, self.Status.DELAYED, self.Status.COMPLETED} \
                and not self.has_evidence:
            raise ValidationError({"evidence_reference": f"A '{self.get_status_display()}' assessment needs evidence."})
