import re
import tempfile
from pathlib import Path

from django.core.management import call_command
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from apps.accounts.models import Role, User
from apps.core.models import AuditLog, Document, Source, VerificationStatus
from apps.core.services import backup
from apps.politics.models import Politician

ANALYST_ONLY_URLS = [
    "document_review_queue",
    "document_upload",
    "report_generate",
    "source_create",
    "alert_list",
]

PUBLIC_URLS = [
    "dashboard",
    "landscape",
    "party_list",
    "politician_list",
    "electorate_list",
    "election_list",
    "coalition_list",
    "graph",
    "influence_list",
    "scenario_list",
    "accountability_list",
    "public_money",
    "performance_list",
    "risk_list",
    "news_list",
    "report_list",
    "source_list",
    "document_search",
    "assistant",
    "methodology",
    "search",
]


def make_user(username, role):
    return User.objects.create_user(username, password="Str0ng-pass-123", role=role)


class CsrfTests(TestCase):
    def setUp(self):
        self.client = Client(enforce_csrf_checks=True)

    def test_login_post_requires_csrf_token(self):
        response = self.client.post(reverse("login"), {"username": "x", "password": "y"})
        self.assertEqual(response.status_code, 403)

    def test_signup_post_requires_csrf_token(self):
        response = self.client.post(reverse("signup"), {"username": "x", "password1": "a", "password2": "a"})
        self.assertEqual(response.status_code, 403)

    def test_report_publish_requires_csrf_token(self):
        analyst = make_user("csrf-analyst", Role.ANALYST)
        self.client.force_login(analyst)
        from apps.reporting.models import Report

        report = Report.objects.create(kind=Report.Kind.WEEKLY_SITUATION, title="CSRF check")
        response = self.client.post(reverse("report_publish", args=[report.pk]))
        self.assertEqual(response.status_code, 403)

    def test_document_review_requires_csrf_token(self):
        analyst = make_user("csrf-reviewer", Role.ANALYST)
        self.client.force_login(analyst)
        document = Document.objects.create(title="Doc", original_filename="a.txt", size_bytes=1)
        response = self.client.post(reverse("document_review", args=[document.pk]), {"decision": "approve"})
        self.assertEqual(response.status_code, 403)


class PermissionCoverageTests(TestCase):
    """Every analyst-only route must refuse anonymous users and public accounts."""

    def setUp(self):
        self.public = make_user("perm-public", Role.PUBLIC)

    def test_analyst_routes_refuse_anonymous(self):
        for name in ANALYST_ONLY_URLS:
            with self.subTest(name=name):
                response = self.client.get(reverse(name))
                self.assertIn(response.status_code, (302, 403), f"{name} was reachable anonymously")

    def test_analyst_routes_refuse_public_role(self):
        self.client.force_login(self.public)
        for name in ANALYST_ONLY_URLS:
            with self.subTest(name=name):
                response = self.client.get(reverse(name))
                self.assertIn(response.status_code, (403, 404), f"{name} was reachable by a public account")

    def test_public_routes_render_for_anonymous(self):
        for name in PUBLIC_URLS:
            with self.subTest(name=name):
                response = self.client.get(reverse(name))
                self.assertEqual(response.status_code, 200, f"{name} did not render")


class AuditCoverageTests(TestCase):
    def setUp(self):
        self.analyst = make_user("audit-analyst", Role.ANALYST)
        self.editor = make_user("audit-editor", Role.DATA_EDITOR)

    def test_provenance_models_write_audit_entries(self):
        from apps.accountability.models import AccountabilityRecord, Stage
        from apps.reporting.models import Report

        politician = Politician.objects.create(full_name="Audited Person", verification_status=VerificationStatus.DRAFT)
        politician.full_name = "Audited Person Renamed"
        politician.save()
        record = AccountabilityRecord.objects.create(title="Audited record", stage=Stage.ALLEGATION)
        Report.objects.create(kind=Report.Kind.WEEKLY_SITUATION, title="Audited report")
        labels = set(AuditLog.objects.values_list("model_label", flat=True))
        self.assertIn("politics.Politician", labels)
        self.assertIn("accountability.AccountabilityRecord", labels)
        self.assertIn("reporting.Report", labels)
        self.assertTrue(AuditLog.objects.filter(model_label="politics.Politician", action="update").exists())
        record.delete()
        self.assertTrue(AuditLog.objects.filter(model_label="accountability.AccountabilityRecord",
                                                action="delete").exists())

    def test_source_and_document_are_audited(self):
        source = Source.objects.create(name="Audited source", category="manual")
        source.name = "Audited source renamed"
        source.save()
        Document.objects.create(title="Audited doc", original_filename="a.txt", size_bytes=1)
        self.assertTrue(AuditLog.objects.filter(model_label="core.Source", action="update").exists())
        self.assertTrue(AuditLog.objects.filter(model_label="core.Document", action="create").exists())

    def test_download_and_publish_events_are_recorded(self):
        from apps.reporting.models import Report

        report = Report.objects.create(kind=Report.Kind.WEEKLY_SITUATION, title="Logged report",
                                       executive_summary="x", findings=[], sources=[])
        self.client.force_login(self.analyst)
        self.client.post(reverse("report_publish", args=[report.pk]))
        self.client.get(reverse("report_download", args=[report.pk, "csv"]))
        actions = set(AuditLog.objects.filter(model_label="reporting.Report").values_list("action", flat=True))
        self.assertIn("publish", actions)
        self.assertIn("download", actions)

    def test_audit_entries_capture_user_and_ip(self):
        self.client.force_login(self.editor)
        self.client.post(reverse("source_create"), {
            "name": "Attributed source", "category": "manual", "is_active": "on"})
        entry = AuditLog.objects.filter(model_label="core.Source", action="create").first()
        self.assertIsNotNone(entry)
        self.assertEqual(entry.user, self.editor)
        self.assertEqual(entry.ip_address, "127.0.0.1")

    def test_influence_review_requires_analyst(self):
        from apps.politics.models import InfluenceAssessment

        person = Politician.objects.create(full_name="Influence subject", verification_status=VerificationStatus.DRAFT)
        assessment = InfluenceAssessment.objects.create(politician=person,
                                                         verification_status=VerificationStatus.DRAFT)
        url = reverse("influence_review", args=[assessment.pk])
        self.assertEqual(self.client.get(url).status_code, 302)
        self.client.force_login(make_user("influence-public", Role.PUBLIC))
        self.assertEqual(self.client.get(url).status_code, 403)


class DependencyPinningTests(TestCase):
    def test_requirements_are_pinned(self):
        requirements = Path("requirements.txt").read_text().splitlines()
        pinned = [line for line in requirements if line.strip() and not line.strip().startswith("#")]
        self.assertTrue(pinned)
        for line in pinned:
            with self.subTest(line=line):
                self.assertRegex(line, r"^[A-Za-z0-9_.\-]+(\[[A-Za-z0-9_,\-]+\])?==[0-9][^;\s]*$")


class RateLimitCoverageTests(TestCase):
    def setUp(self):
        from django.core.cache import cache

        cache.clear()

    @override_settings(RATELIMIT_ENABLED=True,
                       RATELIMIT_RULES={"login": 0, "signup": 0, "api": 0, "assistant": 1, "download": 0,
                                        "default": 0})
    def test_assistant_is_rate_limited(self):
        url = reverse("assistant")
        self.assertEqual(self.client.post(url, {"question": "first question"}).status_code, 200)
        self.assertEqual(self.client.post(url, {"question": "second question"}).status_code, 429)

    @override_settings(RATELIMIT_ENABLED=True,
                       RATELIMIT_RULES={"login": 0, "signup": 0, "api": 0, "assistant": 0, "download": 1,
                                        "default": 0})
    def test_report_download_is_rate_limited(self):
        from apps.reporting.models import Report

        report = Report.objects.create(kind=Report.Kind.WEEKLY_SITUATION, title="Limited", executive_summary="x",
                                       findings=[], sources=[])
        analyst = make_user("limit-analyst", Role.ANALYST)
        self.client.force_login(analyst)
        url = reverse("report_download", args=[report.pk, "csv"])
        self.assertEqual(self.client.get(url).status_code, 200)
        self.assertEqual(self.client.get(url).status_code, 429)


class CoolifyHostTests(TestCase):
    def test_hosts_are_extracted_from_coolify_variables(self):
        from apps.core.deploy import coolify_hosts, coolify_origins

        environ = {
            "COOLIFY_FQDN": "obs.example.org",
            "COOLIFY_URL": "https://obs.example.org/",
            "SERVICE_FQDN_WEB": "obs.example.org,www.example.org:8000",
        }
        self.assertEqual(coolify_hosts(environ),
                         ["obs.example.org", "www.example.org:8000"])
        self.assertEqual(coolify_origins(["obs.example.org"]), ["https://obs.example.org"])

    def test_missing_variables_yield_no_hosts(self):
        from apps.core.deploy import coolify_hosts

        self.assertEqual(coolify_hosts({}), [])

    @override_settings(DEBUG=False, SECRET_KEY="x" * 60,
                       ALLOWED_HOSTS=["obs.example.org"], CSRF_TRUSTED_ORIGINS=["https://obs.example.org"],
                       SECURE_PROXY_SSL_HEADER=("HTTP_X_PROTO", "https"))
    def test_deploy_check_reports_proxy_misconfiguration(self):
        from django.core.management.base import CommandError

        with self.assertRaises(CommandError) as caught:
            call_command("deploy_check", quiet=True)
        self.assertIn("SECURE_PROXY_SSL_HEADER", str(caught.exception))

    @override_settings(DEBUG=False, SECRET_KEY="x" * 60,
                       ALLOWED_HOSTS=["obs.example.org"], CSRF_TRUSTED_ORIGINS=[],
                       SECURE_PROXY_SSL_HEADER=("HTTP_X_FORWARDED_PROTO", "https"))
    def test_deploy_check_reports_missing_csrf_origins(self):
        from django.core.management.base import CommandError

        with self.assertRaises(CommandError) as caught:
            call_command("deploy_check", quiet=True)
        self.assertIn("CSRF_TRUSTED_ORIGINS", str(caught.exception))

    @override_settings(DEBUG=False, SECRET_KEY="x" * 60, ALLOWED_HOSTS=["*"], CSRF_TRUSTED_ORIGINS=["https://x.org"],
                       SECURE_PROXY_SSL_HEADER=("HTTP_X_FORWARDED_PROTO", "https"))
    def test_deploy_check_rejects_wildcard_hosts(self):
        from django.core.management.base import CommandError

        with self.assertRaises(CommandError) as caught:
            call_command("deploy_check", quiet=True)
        self.assertIn("'*'", str(caught.exception))


class BackupRestoreTests(TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dest = Path(self.tmp.name) / "backup"

    def test_backup_then_restore_round_trip(self):
        politician = Politician.objects.create(full_name="Backup Person", verification_status=VerificationStatus.VERIFIED)
        manifest = backup.create_backup(self.dest)
        self.assertGreaterEqual(manifest["record_counts"]["politics.Politician"], 1)
        self.assertTrue((self.dest / "db.json").is_file())
        self.assertTrue((self.dest / "manifest.json").is_file())

        politician.delete()
        self.assertFalse(Politician.objects.filter(full_name="Backup Person").exists())

        backup.restore_backup(self.dest)
        self.assertTrue(Politician.objects.filter(full_name="Backup Person").exists())

    def test_verify_detects_tampering(self):
        Politician.objects.create(full_name="Tamper Person", verification_status=VerificationStatus.DRAFT)
        backup.create_backup(self.dest)
        dump = self.dest / "db.json"
        dump.write_text(dump.read_text() + "\n")
        with self.assertRaises(backup.BackupError):
            backup.verify_backup(self.dest)

    def test_verify_detects_missing_manifest(self):
        self.dest.mkdir(parents=True)
        with self.assertRaises(backup.BackupError):
            backup.verify_backup(self.dest)

    def test_management_commands_round_trip(self):
        Politician.objects.create(full_name="Command Person", verification_status=VerificationStatus.VERIFIED)
        call_command("backup_database", "--dest", str(self.dest), verbosity=0)
        call_command("verify_backup", "--path", str(self.dest), verbosity=0)
        Politician.objects.all().delete()
        call_command("restore_database", "--path", str(self.dest), verbosity=0)
        self.assertTrue(Politician.objects.filter(full_name="Command Person").exists())

    def test_dry_run_changes_nothing(self):
        Politician.objects.create(full_name="Dry Person", verification_status=VerificationStatus.VERIFIED)
        backup.create_backup(self.dest)
        Politician.objects.all().delete()
        backup.restore_backup(self.dest, dry_run=True)
        self.assertFalse(Politician.objects.exists())
