from io import StringIO

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase
from django.urls import reverse

from .forms import SignupForm
from .models import Role, User


class RolePropertyTests(TestCase):
    def test_public_user_has_no_privileges(self):
        user = User.objects.create_user("pub", password="Str0ng-pass-123")
        self.assertEqual(user.role, Role.PUBLIC)
        self.assertFalse(user.can_edit_records)
        self.assertFalse(user.can_verify)
        self.assertFalse(user.can_administer)
        self.assertFalse(user.can_view_analyst_notes)

    def test_analyst_can_edit_verify_and_see_notes_but_not_administer(self):
        user = User.objects.create_user("ana", password="Str0ng-pass-123", role=Role.ANALYST)
        self.assertTrue(user.can_edit_records)
        self.assertTrue(user.can_verify)
        self.assertTrue(user.can_view_analyst_notes)
        self.assertFalse(user.can_administer)
        self.assertTrue(user.is_staff)

    def test_data_editor_cannot_verify_or_read_analyst_notes(self):
        user = User.objects.create_user("ed", password="Str0ng-pass-123", role=Role.DATA_EDITOR)
        self.assertTrue(user.can_edit_records)
        self.assertFalse(user.can_verify)
        self.assertFalse(user.can_view_analyst_notes)

    def test_admin_can_administer(self):
        user = User.objects.create_user("adm", password="Str0ng-pass-123", role=Role.ADMIN)
        self.assertTrue(user.can_administer)
        self.assertTrue(user.can_verify)
        self.assertTrue(user.is_staff)

    def test_super_admin_role_grants_superuser(self):
        user = User.objects.create_user("root", password="Str0ng-pass-123", role=Role.SUPER_ADMIN)
        self.assertTrue(user.is_superuser)
        self.assertTrue(user.can_administer)

    def test_demoting_a_user_drops_staff_access(self):
        user = User.objects.create_user("demote", password="Str0ng-pass-123", role=Role.ANALYST)
        user.role = Role.PUBLIC
        user.save()
        self.assertFalse(user.is_staff)


class SignupTests(TestCase):
    def test_signup_creates_a_public_account_and_logs_in(self):
        response = self.client.post(reverse("signup"), {
            "username": "newcomer",
            "email": "newcomer@example.org",
            "password1": "Str0ng-pass-123",
            "password2": "Str0ng-pass-123",
        })
        self.assertEqual(response.status_code, 302)
        user = User.objects.get(username="newcomer")
        self.assertEqual(user.role, Role.PUBLIC)
        self.assertEqual(int(self.client.session["_auth_user_id"]), user.pk)

    def test_signup_cannot_choose_a_privileged_role(self):
        form = SignupForm()
        self.assertNotIn("role", form.fields)

    def test_signup_rejects_weak_password(self):
        response = self.client.post(reverse("signup"), {
            "username": "weak", "email": "weak@example.org", "password1": "123", "password2": "123"})
        self.assertEqual(response.status_code, 200)
        self.assertFalse(User.objects.filter(username="weak").exists())


class LoginTests(TestCase):
    def test_login_required_routes_redirect_with_next(self):
        response = self.client.get(reverse("document_upload"))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("login"), response["Location"])

    def test_login_and_logout_round_trip(self):
        User.objects.create_user("member", password="Str0ng-pass-123")
        self.assertTrue(self.client.login(username="member", password="Str0ng-pass-123"))
        self.assertEqual(self.client.get(reverse("dashboard")).status_code, 200)
        self.client.post(reverse("logout"))
        self.assertEqual(self.client.get(reverse("document_upload")).status_code, 302)

    def test_login_page_renders_for_anonymous_users(self):
        self.assertContains(self.client.get(reverse("login")), "Log in")


class CreateUserCommandTests(TestCase):
    def test_creates_a_user_with_the_given_role(self):
        call_command("create_user", username="owner@example.org", email="owner@example.org",
                     password="Str0ng-pass-123", role="super_admin", stdout=StringIO())
        user = User.objects.get(username="owner@example.org")
        self.assertEqual(user.role, Role.SUPER_ADMIN)
        self.assertTrue(user.is_superuser and user.is_staff)
        self.assertTrue(user.check_password("Str0ng-pass-123"))

    def test_existing_user_keeps_password_unless_reset_is_requested(self):
        User.objects.create_user("editor", password="Str0ng-pass-123", role=Role.PUBLIC)
        call_command("create_user", username="editor", password="Other-pass-456", role="analyst", stdout=StringIO())
        user = User.objects.get(username="editor")
        self.assertEqual(user.role, Role.ANALYST)
        self.assertTrue(user.check_password("Str0ng-pass-123"))
        self.assertTrue(user.is_staff)

    def test_reset_password_flag_replaces_the_password(self):
        User.objects.create_user("editor", password="Str0ng-pass-123", role=Role.PUBLIC)
        call_command("create_user", username="editor", password="Other-pass-456",
                     role="analyst", reset_password=True, stdout=StringIO())
        self.assertTrue(User.objects.get(username="editor").check_password("Other-pass-456"))

    def test_creating_without_a_password_fails(self):
        with self.assertRaises(CommandError):
            call_command("create_user", username="nobody", role="public", stdout=StringIO())
        self.assertFalse(User.objects.filter(username="nobody").exists())

    def test_dry_run_writes_nothing(self):
        call_command("create_user", username="ghost", password="Str0ng-pass-123",
                     role="public", dry_run=True, stdout=StringIO())
        self.assertFalse(User.objects.filter(username="ghost").exists())
