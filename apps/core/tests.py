import json

from django.core.cache import cache
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.accounts.models import Role, User


class HealthzTests(TestCase):
    def test_healthz_reports_database_ok(self):
        response = self.client.get(reverse("healthz"))
        self.assertEqual(response.status_code, 200)
        payload = json.loads(response.content)
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["database"], "ok")


class ProxyHeaderTests(TestCase):
    def test_x_forwarded_proto_marks_request_secure(self):
        response = self.client.get(reverse("login"), HTTP_X_FORWARDED_PROTO="https")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.wsgi_request.is_secure())


class EnsureSuperuserCommandTests(TestCase):
    @override_settings()
    def test_creates_then_skips_existing_user(self):
        call_command("ensure_superuser", username="root", email="root@example.org", password="Str0ng-pass-123")
        user = User.objects.get(username="root")
        self.assertEqual(user.role, Role.SUPER_ADMIN)
        self.assertTrue(user.is_superuser and user.is_staff)
        call_command("ensure_superuser", username="root", email="other@example.org", password="Different-pass-1")
        self.assertEqual(User.objects.filter(username="root").count(), 1)
        self.assertEqual(User.objects.get(username="root").email, "root@example.org")


class RateLimitTests(TestCase):
    def setUp(self):
        cache.clear()

    @override_settings(RATELIMIT_ENABLED=True, RATELIMIT_RULES={"login": 2, "signup": 2, "api": 0, "assistant": 0,
                                                               "download": 0, "default": 0})
    def test_login_is_rate_limited(self):
        url = reverse("login")
        for _ in range(2):
            self.assertEqual(self.client.post(url, {"username": "nobody", "password": "x"}).status_code, 200)
        blocked = self.client.post(url, {"username": "nobody", "password": "x"})
        self.assertEqual(blocked.status_code, 429)
        self.assertEqual(blocked["Retry-After"], "60")

    @override_settings(RATELIMIT_ENABLED=False)
    def test_limiter_can_be_disabled(self):
        url = reverse("login")
        for _ in range(5):
            self.assertEqual(self.client.post(url, {"username": "nobody", "password": "x"}).status_code, 200)


class PublicMediaTests(TestCase):
    def test_evidence_documents_are_not_served_as_public_media(self):
        self.assertEqual(self.client.get("/media/documents/2026/01/secret.pdf").status_code, 404)
