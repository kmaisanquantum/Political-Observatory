from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import Role, User
from apps.core.models import AuditLog, VerificationStatus
from apps.politics.models import PartyMembership, PoliticalParty, Politician


class RoleTests(TestCase):
    def test_signup_always_public(self):
        self.client.post(reverse("signup"), {"username": "x", "email": "x@e.com",
                                             "password1": "Str0ng-pass-123", "password2": "Str0ng-pass-123", "role": "super_admin"})
        self.assertEqual(User.objects.get(username="x").role, Role.PUBLIC)

    def test_capabilities(self):
        pub = User.objects.create_user("p", password="x")
        ana = User.objects.create_user("a", password="x", role=Role.ANALYST)
        self.assertFalse(pub.can_view_analyst_notes)
        self.assertTrue(ana.can_view_analyst_notes and ana.can_verify)
        self.assertFalse(User.objects.create_user("d", password="x", role=Role.DATA_EDITOR).can_verify)


class DataTests(TestCase):
    def test_only_verified_public(self):
        PoliticalParty.objects.create(name="Draft Party")
        PoliticalParty.objects.create(name="Real Party", verification_status=VerificationStatus.VERIFIED)
        r = self.client.get(reverse("party_list"))
        self.assertContains(r, "Real Party")
        self.assertNotContains(r, "Draft Party")

    def test_membership_date_constraint(self):
        p = Politician.objects.create(full_name="Test Person")
        with self.assertRaises(IntegrityError), transaction.atomic():
            PartyMembership.objects.create(politician=p, start_date="2020-01-02", end_date="2020-01-01")

    def test_audit_log_records_changes(self):
        party = PoliticalParty.objects.create(name="Audit Party")
        party.abbreviation = "AP"
        party.save()
        logs = AuditLog.objects.filter(model_label="politics.PoliticalParty")
        self.assertEqual(set(logs.values_list("action", flat=True)), {"create", "update"})

    def test_analyst_notes_hidden_from_public(self):
        p = Politician.objects.create(full_name="N", analyst_notes="SECRET",
                                      verification_status=VerificationStatus.VERIFIED)
        self.assertNotContains(self.client.get(reverse("politician_detail", args=[p.pk])), "SECRET")
        self.client.force_login(User.objects.create_user("an", password="x", role=Role.ANALYST))
        self.assertContains(self.client.get(reverse("politician_detail", args=[p.pk])), "SECRET")
