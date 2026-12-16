import datetime as dt
import json
import tempfile
from decimal import Decimal
from pathlib import Path

from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.accountability.models import AccountabilityRecord, BudgetAllocation, GovernmentDepartment, Stage
from apps.accounts.models import PREMIUM_ROLES, Role, User
from apps.core.models import AuditLog, ConfidenceLevel
from apps.reporting.models import Report
from apps.reporting.services import builders, exports


def make_user(username, role):
    return User.objects.create_user(username, password="Str0ng-pass-123", role=role)


class BuilderTests(TestCase):
    def test_every_generated_kind_builds(self):
        for kind, _ in Report.Kind.choices:
            if kind == Report.Kind.CUSTOM:
                continue
            content = builders.build(kind)
            self.assertTrue(content["title"])
            self.assertTrue(content["executive_summary"])
            self.assertTrue(content["findings"])
            self.assertIn("confidence", content)
            self.assertIn("sources", content)
            self.assertIn("period_end", content)

    def test_empty_data_says_insufficient(self):
        content = builders.build(Report.Kind.GOVERNMENT_FORMATION)
        headings = [finding["heading"] for finding in content["findings"]]
        self.assertIn("Insufficient data", headings)

    def test_counts_only_verified_records(self):
        GovernmentDepartment.objects.create(name="Verified Dept", verification_status="verified")
        GovernmentDepartment.objects.create(name="Draft Dept", verification_status="draft")
        AccountabilityRecord.objects.create(title="Verified allegation", stage=Stage.ALLEGATION,
                                            verification_status="verified")
        content = builders.build(Report.Kind.CORRUPTION_ACCOUNTABILITY)
        body = " ".join(finding["body"] for finding in content["findings"])
        self.assertIn("Allegation: 1", body)
        self.assertNotIn("Draft Dept", body)
        self.assertIn("An allegation is not a finding", body)

    def test_expenditure_sums_verified_only(self):
        department = GovernmentDepartment.objects.create(name="Works", verification_status="verified")
        BudgetAllocation.objects.create(department=department, fiscal_year="2024", amount=Decimal("1000"),
                                        evidence_reference="Budget paper", verification_status="verified")
        BudgetAllocation.objects.create(department=department, fiscal_year="2024", amount=Decimal("5000"),
                                        evidence_reference="Draft", verification_status="pending")
        content = builders.build(Report.Kind.PUBLIC_EXPENDITURE)
        body = " ".join(finding["body"] for finding in content["findings"])
        self.assertIn("1000", body)
        self.assertNotIn("6000", body)

    def test_risk_report_withholds_uncovered_scores(self):
        from apps.intelligence.models import PoliticalRisk

        PoliticalRisk.objects.create(name="Uncovered risk", verification_status="verified")
        content = builders.build(Report.Kind.RISK_ASSESSMENT)
        labels = [record["label"] for finding in content["findings"] for record in finding["records"]]
        self.assertIn("Uncovered risk: insufficient data", labels)

    def test_unknown_kind_raises(self):
        with self.assertRaises(KeyError):
            builders.build("not_a_kind")


class ReportModelTests(TestCase):
    def test_publish_sets_date_and_verification(self):
        report = Report.objects.create(kind=Report.Kind.WEEKLY_SITUATION, title="Weekly")
        self.assertEqual(report.status, Report.Status.DRAFT)
        user = make_user("publisher", Role.ANALYST)
        report.publish(user)
        self.assertEqual(report.status, Report.Status.PUBLISHED)
        self.assertIsNotNone(report.published_at)
        self.assertEqual(report.verification_status, "verified")

    def test_draft_is_not_public(self):
        report = Report.objects.create(kind=Report.Kind.WEEKLY_SITUATION, title="Draft weekly")
        self.assertFalse(report.is_public)


class ReportViewTests(TestCase):
    def setUp(self):
        self.editor = make_user("report-editor", Role.DATA_EDITOR)
        self.analyst = make_user("report-analyst", Role.ANALYST)
        self.premium = make_user("report-premium", Role.PREMIUM)
        self.public = make_user("report-public", Role.PUBLIC)

    def _generate(self, kind=Report.Kind.WEEKLY_SITUATION, access=Report.Access.PUBLIC, publish=True):
        self.client.force_login(self.editor)
        response = self.client.post(reverse("report_generate"), {"kind": kind, "access_level": access})
        report = Report.objects.latest("pk")
        if publish:
            report.publish(self.analyst)
        return report

    def test_generation_requires_editor_role(self):
        self.client.force_login(self.public)
        self.assertEqual(self.client.get(reverse("report_generate")).status_code, 403)

    def test_generation_creates_draft(self):
        report = self._generate(publish=False)
        self.assertEqual(report.status, Report.Status.DRAFT)
        self.assertEqual(report.created_by, self.editor)
        self.assertTrue(report.findings)

    def test_custom_report_requires_fields(self):
        self.client.force_login(self.editor)
        response = self.client.post(reverse("report_generate"), {"kind": Report.Kind.CUSTOM})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "A custom report needs this field")

    def test_publish_requires_verifier(self):
        report = self._generate(publish=False)
        self.client.force_login(self.editor)
        self.assertEqual(self.client.post(reverse("report_publish", args=[report.pk])).status_code, 403)
        self.client.force_login(self.analyst)
        self.client.post(reverse("report_publish", args=[report.pk]))
        report.refresh_from_db()
        self.assertEqual(report.status, Report.Status.PUBLISHED)

    def test_published_report_is_public(self):
        report = self._generate()
        response = self.client.get(reverse("report_detail", args=[report.pk]))
        self.assertContains(response, report.title)
        self.assertContains(response, "Executive summary")
        self.assertContains(response, "Sources")
        self.assertContains(response, "Confidence")

    def test_draft_is_hidden_from_public(self):
        report = self._generate(publish=False)
        self.assertEqual(self.client.get(reverse("report_detail", args=[report.pk])).status_code, 200)
        self.client.logout()
        response = self.client.get(reverse("report_detail", args=[report.pk]))
        self.assertEqual(response.status_code, 302)
        self.client.force_login(self.public)
        self.assertEqual(self.client.get(reverse("report_detail", args=[report.pk])).status_code, 403)
        self.client.force_login(self.analyst)
        self.assertEqual(self.client.get(reverse("report_detail", args=[report.pk])).status_code, 200)

    def test_premium_report_requires_premium_role(self):
        report = self._generate(access=Report.Access.PREMIUM)
        self.client.force_login(self.public)
        self.assertEqual(self.client.get(reverse("report_detail", args=[report.pk])).status_code, 403)
        self.client.force_login(self.premium)
        self.assertEqual(self.client.get(reverse("report_detail", args=[report.pk])).status_code, 200)

    def test_journalist_report_requires_journalist_role(self):
        report = self._generate(access=Report.Access.JOURNALIST)
        journalist = make_user("report-journalist", Role.JOURNALIST)
        self.client.force_login(self.public)
        self.assertEqual(self.client.get(reverse("report_detail", args=[report.pk])).status_code, 403)
        self.client.force_login(journalist)
        self.assertEqual(self.client.get(reverse("report_detail", args=[report.pk])).status_code, 200)

    def test_list_hides_restricted_reports(self):
        self._generate(access=Report.Access.PREMIUM)
        self.client.force_login(self.public)
        response = self.client.get(reverse("report_list"))
        self.assertNotContains(response, "Weekly situation report")
        self.client.force_login(self.premium)
        self.assertContains(self.client.get(reverse("report_list")), "Weekly situation report")


class ExportTests(TestCase):
    def setUp(self):
        self.report = Report.objects.create(
            kind=Report.Kind.CORRUPTION_ACCOUNTABILITY, title="Accountability export",
            executive_summary="Summary text", findings=[{"heading": "Stage counts", "body": "Allegation: 1",
                                                         "records": [{"label": "Record", "url": "/x/"}]}],
            sources=[{"title": "Corruption watch", "url": "/accountability/", "date": "2026-01-01"}],
            confidence=ConfidenceLevel.MEDIUM, confidence_note="One verified record.",
            generated_at=dt.datetime(2026, 1, 2, tzinfo=dt.timezone.utc),
        )
        self.analyst = make_user("export-analyst", Role.ANALYST)

    def test_csv_contains_sections(self):
        payload = exports.as_csv(self.report).decode()
        self.assertIn("Executive summary", payload)
        self.assertIn("Stage counts", payload)
        self.assertIn("Corruption watch", payload)
        self.assertIn("Confidence", payload)

    def test_xlsx_is_a_workbook(self):
        from openpyxl import load_workbook
        import io

        workbook = load_workbook(io.BytesIO(exports.as_xlsx(self.report)))
        self.assertIn("Summary", workbook.sheetnames)
        self.assertIn("Findings", workbook.sheetnames)
        self.assertIn("Sources", workbook.sheetnames)

    def test_pdf_starts_with_pdf_header(self):
        self.assertTrue(exports.as_pdf(self.report).startswith(b"%PDF"))

    def test_download_requires_login_and_logs_event(self):
        url = reverse("report_download", args=[self.report.pk, "csv"])
        self.assertEqual(self.client.get(url).status_code, 302)
        self.client.force_login(self.analyst)
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertIn("attachment", response["Content-Disposition"])
        self.assertTrue(AuditLog.objects.filter(action="download", model_label="reporting.Report").exists())

    def test_download_rejects_unknown_format(self):
        self.client.force_login(self.analyst)
        self.assertEqual(self.client.get(reverse("report_download",
                                                 args=[self.report.pk, "exe"])).status_code, 403)

    def test_generate_reports_command_makes_drafts(self):
        from io import StringIO

        out = StringIO()
        call_command("generate_reports", "--kind", "weekly_situation", stdout=out)
        self.assertIn("Drafts only", out.getvalue())
        report = Report.objects.filter(kind=Report.Kind.WEEKLY_SITUATION).latest("pk")
        self.assertEqual(report.status, Report.Status.DRAFT)
