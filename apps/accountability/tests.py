import datetime as dt
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse

from apps.accountability.models import (
    AccountabilityRecord,
    AuditContractLink,
    AuditReport,
    BudgetAllocation,
    Contractor,
    CourtCase,
    GovernmentDepartment,
    Investigation,
    PerformanceAssessment,
    PolicyCommitment,
    ProcurementContract,
    PublicProject,
    Stage,
)
from apps.accounts.models import Role, User
from apps.core.models import ClaimBasis, VerificationStatus
from apps.intelligence.models import (
    IntelligenceAlert,
    NewsArticle,
    PoliticalRisk,
    PublicStatement,
    RiskIndicator,
    RiskIndicatorReading,
)
from apps.intelligence.services.risk import compute_risk, evaluate_alert
from apps.politics.models import Politician

VERIFIED = VerificationStatus.VERIFIED


class StageRuleTests(TestCase):
    def test_allegation_cannot_carry_a_finding(self):
        record = AccountabilityRecord(title="Alleged matter", stage=Stage.ALLEGATION,
                                      finding_text="Guilty as alleged", verification_status=VERIFIED)
        with self.assertRaises(ValidationError):
            record.full_clean()

    def test_database_blocks_allegation_with_finding(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            AccountabilityRecord.objects.create(title="Alleged matter", stage=Stage.ALLEGATION,
                                                finding_text="Guilty as alleged", verification_status=VERIFIED)

    def test_finding_stage_requires_finding_text(self):
        record = AccountabilityRecord(title="Finding", stage=Stage.OFFICIAL_FINDINGS, verification_status=VERIFIED)
        with self.assertRaises(ValidationError):
            record.full_clean()

    def test_conviction_requires_court_case(self):
        record = AccountabilityRecord(title="Conviction", stage=Stage.CONVICTION,
                                      finding_text="Convicted on two counts", verification_status=VERIFIED)
        with self.assertRaises(ValidationError) as ctx:
            record.full_clean()
        self.assertIn("court_case", ctx.exception.message_dict)

    def test_investigation_cannot_record_a_conviction(self):
        investigation = Investigation(title="Matter", stage=Stage.CONVICTION)
        with self.assertRaises(ValidationError):
            investigation.full_clean()

    def test_court_case_decision_needs_a_date(self):
        case = CourtCase(case_number="CR-1", court="National Court", stage=Stage.CONVICTION,
                         evidence_reference="Judgment", verification_status=VERIFIED)
        with self.assertRaises(ValidationError):
            case.full_clean()

    def test_court_case_requires_evidence(self):
        case = CourtCase(case_number="CR-2", court="National Court", stage=Stage.COURT_PROCEEDINGS,
                         verification_status=VERIFIED)
        with self.assertRaises(ValidationError):
            case.full_clean()

    def test_stage_list_is_exactly_eight(self):
        self.assertEqual(len(Stage.choices), 8)

    def test_accountability_page_shows_stage_labels(self):
        AccountabilityRecord.objects.create(title="Recorded allegation", stage=Stage.ALLEGATION,
                                            allegation_text="It is alleged that...", verification_status=VERIFIED)
        response = self.client.get(reverse("accountability_list"))
        self.assertContains(response, "Recorded allegation")
        self.assertContains(response, "Allegation")
        self.assertContains(response, "not a finding")

    def test_unverified_record_is_not_public(self):
        AccountabilityRecord.objects.create(title="Draft allegation", stage=Stage.ALLEGATION)
        self.assertNotContains(self.client.get(reverse("accountability_list")), "Draft allegation")


class MoneyChainTests(TestCase):
    def setUp(self):
        self.department = GovernmentDepartment.objects.create(name="Department of Works", verification_status=VERIFIED)
        self.project = PublicProject.objects.create(name="Highlands Road", department=self.department,
                                                    verification_status=VERIFIED)
        self.contractor = Contractor.objects.create(name="Example Construction Ltd", verification_status=VERIFIED)

    def test_procurement_requires_a_documentary_reference(self):
        contract = ProcurementContract(reference="C-1", contractor=self.contractor, project=self.project,
                                       verification_status=VERIFIED)
        with self.assertRaises(ValidationError) as ctx:
            contract.full_clean()
        self.assertIn("evidence_reference", ctx.exception.message_dict)

    def test_audit_report_requires_a_reference(self):
        report = AuditReport(title="Audit", auditor="Auditor-General", verification_status=VERIFIED)
        with self.assertRaises(ValidationError):
            report.full_clean()

    def test_audit_report_cannot_be_an_allegation(self):
        report = AuditReport(title="Audit", auditor="Auditor-General", stage=Stage.ALLEGATION,
                             evidence_reference="Report p.1", verification_status=VERIFIED)
        with self.assertRaises(ValidationError):
            report.full_clean()

    def test_chain_link_requires_evidence(self):
        contract = ProcurementContract.objects.create(
            reference="C-2", contractor=self.contractor, project=self.project,
            evidence_reference="Gazette 12/2024", verification_status=VERIFIED)
        report = AuditReport.objects.create(title="Audit 2024", auditor="Auditor-General",
                                            evidence_reference="Report 2024", verification_status=VERIFIED)
        link = AuditContractLink(audit_report=report, contract=contract)
        with self.assertRaises(ValidationError):
            link.full_clean()

    def test_chain_view_links_office_to_audit(self):
        contract = ProcurementContract.objects.create(
            reference="C-3", contractor=self.contractor, project=self.project, value=Decimal("1000000"),
            evidence_reference="Gazette 12/2024", verification_status=VERIFIED)
        report = AuditReport.objects.create(title="Audit 2024", auditor="Auditor-General",
                                            evidence_reference="Report 2024", verification_status=VERIFIED)
        AuditContractLink.objects.create(audit_report=report, contract=contract,
                                         evidence_reference="Report 2024, para 4.2")
        response = self.client.get(reverse("project_detail", args=[self.project.pk]))
        self.assertContains(response, "Department of Works")
        self.assertContains(response, "Example Construction Ltd")
        self.assertContains(response, "Audit 2024")
        self.assertContains(response, "Report 2024, para 4.2")

    def test_chain_view_states_when_no_audit_link_exists(self):
        ProcurementContract.objects.create(reference="C-4", contractor=self.contractor, project=self.project,
                                           evidence_reference="Gazette 13/2024", verification_status=VERIFIED)
        response = self.client.get(reverse("project_detail", args=[self.project.pk]))
        self.assertContains(response, "No audit record links to this contract")

    def test_budget_allocation_requires_evidence(self):
        allocation = BudgetAllocation(department=self.department, fiscal_year="2024", amount=Decimal("100"),
                                      verification_status=VERIFIED)
        with self.assertRaises(ValidationError):
            allocation.full_clean()

    def test_money_overview_sums_verified_allocations_only(self):
        BudgetAllocation.objects.create(department=self.department, fiscal_year="2024", amount=Decimal("1500"),
                                        evidence_reference="Budget paper", verification_status=VERIFIED)
        BudgetAllocation.objects.create(department=self.department, fiscal_year="2024", amount=Decimal("999999"),
                                        evidence_reference="Draft", verification_status=VerificationStatus.PENDING)
        response = self.client.get(reverse("public_money"))
        self.assertContains(response, "1,500")
        self.assertNotContains(response, "999,999")

    def test_department_page_renders(self):
        BudgetAllocation.objects.create(department=self.department, fiscal_year="2024", amount=Decimal("1500"),
                                        evidence_reference="Budget paper", verification_status=VERIFIED)
        response = self.client.get(reverse("department_detail", args=[self.department.pk]))
        self.assertContains(response, "Department of Works")
        self.assertContains(response, "2024")


class PerformanceTests(TestCase):
    def setUp(self):
        self.person = Politician.objects.create(full_name="Minister Example", verification_status=VERIFIED)
        self.commitment = PolicyCommitment.objects.create(
            title="Free education pledge", politician=self.person, commitment_text="We will fund school fees.",
            evidence_reference="Policy speech", verification_status=VERIFIED)

    def test_commitment_requires_evidence(self):
        commitment = PolicyCommitment(title="Pledge", commitment_text="Something")
        with self.assertRaises(ValidationError):
            commitment.full_clean()

    def test_progress_status_requires_evidence(self):
        assessment = PerformanceAssessment(commitment=self.commitment, status=PerformanceAssessment.Status.IN_PROGRESS,
                                           assessment_date=dt.date(2024, 3, 1), verification_status=VERIFIED)
        with self.assertRaises(ValidationError):
            assessment.full_clean()

    def test_unable_to_verify_needs_no_evidence(self):
        assessment = PerformanceAssessment(commitment=self.commitment,
                                           status=PerformanceAssessment.Status.UNABLE_TO_VERIFY,
                                           assessment_date=dt.date(2024, 3, 1), verification_status=VERIFIED)
        assessment.full_clean()

    def test_commitment_page_shows_status_and_review_date(self):
        PerformanceAssessment.objects.create(commitment=self.commitment, status=PerformanceAssessment.Status.DELAYED,
                                             assessment_date=dt.date(2024, 3, 1), review_date=dt.date(2024, 9, 1),
                                             evidence_reference="Progress report", verification_status=VERIFIED)
        response = self.client.get(reverse("commitment_detail", args=[self.commitment.pk]))
        self.assertContains(response, "Delayed")
        self.assertContains(response, "review")


class MediaTests(TestCase):
    def test_news_article_has_no_body_field(self):
        field_names = {field.name for field in NewsArticle._meta.get_fields()}
        self.assertNotIn("body", field_names)
        self.assertNotIn("content", field_names)
        self.assertIn("url", field_names)

    def test_article_summary_is_capped(self):
        article = NewsArticle(title="Headline", publication="Paper", url="https://example.com/a",
                              summary="x" * 501, verification_status=VERIFIED)
        with self.assertRaises(ValidationError):
            article.full_clean()

    def test_quote_is_capped(self):
        statement = PublicStatement(date=dt.date(2024, 1, 1), paraphrase="Summary",
                                    verbatim_quote="x" * 601, verification_status=VERIFIED)
        with self.assertRaises(ValidationError):
            statement.full_clean()

    def test_media_page_renders_links(self):
        NewsArticle.objects.create(title="Verified headline", publication="Paper", url="https://example.com/b",
                                   published_date=dt.date(2024, 2, 1), verification_status=VERIFIED)
        response = self.client.get(reverse("news_list"))
        self.assertContains(response, "Verified headline")
        self.assertContains(response, "https://example.com/b")


class RiskTests(TestCase):
    def setUp(self):
        self.indicator_a = RiskIndicator.objects.create(key="stability", label="Stability", weight=60, sort_order=1)
        self.indicator_b = RiskIndicator.objects.create(key="coalition", label="Coalition cohesion", weight=40,
                                                        sort_order=2)
        self.risk = PoliticalRisk.objects.create(name="Government stability", verification_status=VERIFIED)

    def _read(self, indicator, value, day=1):
        return RiskIndicatorReading.objects.create(risk=self.risk, indicator=indicator, value=Decimal(str(value)),
                                                   observed_date=dt.date(2024, 1, day))

    def test_weighted_score_and_level(self):
        self._read(self.indicator_a, 90)
        self._read(self.indicator_b, 40)
        computed = compute_risk(self.risk)
        self.assertAlmostEqual(computed["score"], 70.0, places=2)
        self.assertEqual(computed["level"], "high")

    def test_insufficient_coverage_withholds_score(self):
        RiskIndicator.objects.create(key="third", label="Third", weight=10, sort_order=3)
        self._read(self.indicator_a, 90)
        computed = compute_risk(self.risk)
        self.assertIsNone(computed["score"])
        self.assertEqual(computed["level"], IntelligenceAlert.Level.INSUFFICIENT)
        self.assertIn("minimum", computed["insufficient_reason"])

    def test_exactly_half_coverage_produces_a_score(self):
        self._read(self.indicator_a, 90)
        computed = compute_risk(self.risk)
        self.assertEqual(computed["score"], 90.0)

    def test_no_indicators_means_insufficient_data(self):
        RiskIndicator.objects.all().update(is_active=False)
        computed = compute_risk(self.risk)
        self.assertIsNone(computed["score"])
        self.assertIn("No risk indicators", computed["insufficient_reason"])

    def test_thresholds_are_configurable(self):
        self.risk.thresholds = {"high": 95}
        self.risk.save()
        self._read(self.indicator_a, 90)
        self._read(self.indicator_b, 40)
        self.assertEqual(compute_risk(self.risk)["level"], "moderate")

    def test_inverted_indicator_lowers_risk(self):
        self.indicator_a.higher_is_riskier = False
        self.indicator_a.save()
        self._read(self.indicator_a, 90)
        self._read(self.indicator_b, 40)
        computed = compute_risk(self.risk)
        self.assertAlmostEqual(computed["score"], 22.0, places=2)

    def test_alert_raised_on_level_change_only_once(self):
        self._read(self.indicator_a, 90)
        self._read(self.indicator_b, 90)
        alert = evaluate_alert(self.risk)
        self.assertIsNotNone(alert)
        self.assertEqual(alert.level, "critical")
        self.assertIsNone(evaluate_alert(self.risk))
        self._read(self.indicator_a, 10, day=2)
        self._read(self.indicator_b, 10, day=2)
        second = evaluate_alert(self.risk)
        self.assertIsNotNone(second)
        self.assertEqual(second.previous_level, "critical")
        self.assertEqual(second.level, "low")

    def test_alert_records_readings_snapshot(self):
        self._read(self.indicator_a, 90)
        self._read(self.indicator_b, 90)
        alert = evaluate_alert(self.risk)
        self.assertEqual(alert.readings["stability"], 90.0)

    def test_risk_page_shows_insufficient_data(self):
        response = self.client.get(reverse("risk_detail", args=[self.risk.pk]))
        self.assertContains(response, "Insufficient data")
        self.assertNotContains(response, "Level:")

    def test_risk_page_shows_score_when_covered(self):
        self._read(self.indicator_a, 90)
        self._read(self.indicator_b, 90)
        response = self.client.get(reverse("risk_detail", args=[self.risk.pk]))
        self.assertContains(response, "90.0")
        self.assertContains(response, "Critical")

    def test_alert_list_is_internal(self):
        self._read(self.indicator_a, 90)
        self._read(self.indicator_b, 90)
        evaluate_alert(self.risk)
        self.assertEqual(self.client.get(reverse("alert_list")).status_code, 302)
        analyst = User.objects.create_user("risk-analyst", password="Str0ng-pass-123", role=Role.ANALYST)
        self.client.force_login(analyst)
        response = self.client.get(reverse("alert_list"))
        self.assertContains(response, "Government stability")

    def test_alerts_are_not_shown_on_the_public_risk_page(self):
        self._read(self.indicator_a, 90)
        self._read(self.indicator_b, 90)
        evaluate_alert(self.risk)
        self.assertNotContains(self.client.get(reverse("risk_detail", args=[self.risk.pk])), "level Critical")

    def test_command_raises_alerts(self):
        from django.core.management import call_command
        from io import StringIO

        self._read(self.indicator_a, 90)
        self._read(self.indicator_b, 90)
        out = StringIO()
        call_command("evaluate_risk_alerts", stdout=out)
        self.assertIn("alert(s) raised", out.getvalue())
        self.assertEqual(IntelligenceAlert.objects.count(), 1)
