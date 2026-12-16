import datetime as dt
import io

from django.contrib.contenttypes.models import ContentType
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import Role, User
from apps.core.models import AnalystNote, AuditLog, ClaimBasis, Correction, RightOfReply, VerificationStatus
from apps.politics.models import (
    Coalition,
    CoalitionMembership,
    Election,
    ElectionImportBatch,
    ElectionResult,
    Electorate,
    ParliamentaryMembership,
    ParliamentaryTerm,
    PartyMembership,
    PoliticalParty,
    Politician,
    PoliticalRelationship,
    Province,
)
from apps.politics.services.history import coalition_seat_breakdown, party_seat_breakdown, party_seat_history

VERIFIED = VerificationStatus.VERIFIED


def make_analyst(username="analyst"):
    return User.objects.create_user(username, password="Str0ng-pass-123", role=Role.ANALYST)


def make_term(label="11th Parliament", seats=118):
    return ParliamentaryTerm.objects.create(
        label=label, start_date=dt.date(2022, 8, 1), total_seats=seats, is_current=True,
        verification_status=VERIFIED,
    )


def make_electorate(name="Test Open", province="Test Province"):
    prov, _ = Province.objects.get_or_create(name=province)
    return Electorate.objects.create(name=name, province=prov, verification_status=VERIFIED)


class RoleTests(TestCase):
    def test_signup_always_public(self):
        self.client.post(reverse("signup"), {"username": "x", "email": "x@e.com",
                                             "password1": "Str0ng-pass-123", "password2": "Str0ng-pass-123",
                                             "role": "super_admin"})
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
        PoliticalParty.objects.create(name="Real Party", verification_status=VERIFIED)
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
        p = Politician.objects.create(full_name="N", analyst_notes="SECRET", verification_status=VERIFIED)
        self.assertNotContains(self.client.get(reverse("politician_detail", args=[p.pk])), "SECRET")
        self.client.force_login(make_analyst())
        self.assertContains(self.client.get(reverse("politician_detail", args=[p.pk])), "SECRET")

    def test_unverified_electorate_and_election_are_hidden(self):
        electorate = make_electorate()
        Electorate.objects.create(name="Hidden", province=electorate.province)
        Election.objects.create(name="Draft election")
        self.assertContains(self.client.get(reverse("electorate_list")), "Test Open")
        self.assertNotContains(self.client.get(reverse("electorate_list")), "Hidden")
        self.assertNotContains(self.client.get(reverse("election_list")), "Draft election")


class SeatArithmeticTests(TestCase):
    def setUp(self):
        self.term = make_term()
        self.party_a = PoliticalParty.objects.create(name="Party A", verification_status=VERIFIED)
        self.party_b = PoliticalParty.objects.create(name="Party B", verification_status=VERIFIED)
        self.electorates = [make_electorate(f"Seat {i}") for i in range(5)]
        self.people = [Politician.objects.create(full_name=f"MP {i}", verification_status=VERIFIED)
                       for i in range(5)]
        for i, (person, electorate) in enumerate(zip(self.people, self.electorates)):
            ParliamentaryMembership.objects.create(
                politician=person, term=self.term, electorate=electorate, start_date=dt.date(2022, 8, 1),
                verification_status=VERIFIED,
            )
            PartyMembership.objects.create(
                politician=person, party=self.party_a if i < 3 else self.party_b,
                start_date=dt.date(2022, 7, 1), verification_status=VERIFIED,
            )

    def test_seats_come_from_verified_memberships(self):
        breakdown = party_seat_breakdown(self.term)
        self.assertEqual(breakdown.total_seats, 5)
        counts = {row["party"].name: row["seats"] for row in breakdown.by_party}
        self.assertEqual(counts, {"Party A": 3, "Party B": 2})

    def test_unverified_memberships_are_excluded(self):
        extra = Politician.objects.create(full_name="Draft MP")
        ParliamentaryMembership.objects.create(politician=extra, term=self.term, electorate=self.electorates[0])
        self.assertEqual(party_seat_breakdown(self.term).total_seats, 5)
        self.assertEqual(party_seat_breakdown(self.term, verified_only=False).total_seats, 6)

    def test_affiliation_as_of_date_is_respected(self):
        PartyMembership.objects.filter(politician=self.people[0]).update(end_date=dt.date(2023, 12, 31))
        PartyMembership.objects.create(
            politician=self.people[0], party=self.party_b, start_date=dt.date(2024, 1, 1),
            verification_status=VERIFIED,
        )
        early = party_seat_breakdown(self.term, as_of=dt.date(2023, 1, 1))
        late = party_seat_breakdown(self.term, as_of=dt.date(2025, 1, 1))
        self.assertEqual({r["party"].name: r["seats"] for r in early.by_party}, {"Party A": 3, "Party B": 2})
        self.assertEqual({r["party"].name: r["seats"] for r in late.by_party}, {"Party A": 2, "Party B": 3})

    def test_coalition_breakdown_uses_member_parties(self):
        coalition = Coalition.objects.create(name="Test Coalition", kind=Coalition.Kind.GOVERNMENT,
                                             term=self.term, verification_status=VERIFIED)
        CoalitionMembership.objects.create(coalition=coalition, party=self.party_a,
                                           role=CoalitionMembership.Role.LEAD,
                                           start_date=dt.date(2022, 8, 1), verification_status=VERIFIED)
        breakdown = coalition_seat_breakdown(coalition)
        self.assertEqual([row["seats"] for row in breakdown.by_party], [3])

    def test_party_seat_history_covers_terms(self):
        history = party_seat_history(self.party_a)
        self.assertEqual(history[0]["seats"], 3)
        self.assertEqual(history[0]["term_seats"], 5)

    def test_landscape_page_shows_verified_seats(self):
        response = self.client.get(reverse("landscape"))
        self.assertContains(response, "Party A")
        self.assertContains(response, "Recorded seats")


class ElectionImportTests(TestCase):
    def setUp(self):
        self.analyst = make_analyst()
        self.term = make_term()
        self.election = Election.objects.create(name="Test General Election", polling_start=dt.date(2022, 7, 4),
                                                term=self.term, verification_status=VERIFIED)
        self.electorate = make_electorate("Import Seat")
        self.party = PoliticalParty.objects.create(name="Import Party", abbreviation="IP",
                                                   verification_status=VERIFIED)

    def _csv(self, rows):
        header = "electorate,province,candidate,party,votes,rank,winner,source_reference\n"
        return header + "\n".join(rows) + "\n"

    def _upload(self, content, dry_run=False):
        upload = SimpleUploadedFile("results.csv", content.encode(), content_type="text/csv")
        return self.client.post(reverse("election_import"), {
            "election": self.election.pk, "file": upload, "source_reference": "PNGEC declaration",
            "dry_run": dry_run,
        })

    def test_csv_import_creates_pending_results_and_report(self):
        self.client.force_login(self.analyst)
        response = self._upload(self._csv([
            "Import Seat,Test Province,Alice Example,Import Party,5000,1,yes,PNGEC p.1",
            "Import Seat,Test Province,Bob Example,Import Party,3000,2,no,PNGEC p.1",
        ]))
        self.assertEqual(response.status_code, 302)
        batch = ElectionImportBatch.objects.get()
        self.assertEqual(batch.rows_total, 2)
        self.assertEqual(batch.rows_imported, 2)
        self.assertEqual(batch.rows_failed, 0)
        self.assertEqual(batch.status, "completed")
        results = ElectionResult.objects.filter(election=self.election)
        self.assertEqual(results.count(), 2)
        self.assertTrue(all(r.verification_status == VerificationStatus.PENDING for r in results))
        winner = results.get(is_declared_winner=True)
        self.assertEqual(winner.candidate_name, "Alice Example")
        self.assertEqual(winner.votes, 5000)

    def test_import_reports_bad_rows_without_writing_them(self):
        self.client.force_login(self.analyst)
        self._upload(self._csv([
            "Unknown Seat,Test Province,Alice Example,Import Party,5000,1,yes,",
            "Import Seat,Test Province,Bob Example,Import Party,not-a-number,2,no,",
            "Import Seat,Test Province,Carol Example,Unknown Party,1000,3,no,",
            "Import Seat,Test Province,Dave Example,Import Party,900,4,no,",
        ]))
        batch = ElectionImportBatch.objects.get()
        self.assertEqual(batch.rows_failed, 3)
        self.assertEqual(batch.rows_imported, 1)
        self.assertEqual(batch.status, "partial")
        messages = " ".join(batch.errors.values_list("message", flat=True))
        self.assertIn("Unknown electorate", messages)
        self.assertIn("not a whole number", messages)
        self.assertIn("Unknown party", messages)
        self.assertEqual(ElectionResult.objects.count(), 1)

    def test_dry_run_writes_nothing(self):
        self.client.force_login(self.analyst)
        self._upload(self._csv(["Import Seat,Test Province,Alice Example,Import Party,5000,1,yes,"]), dry_run=True)
        batch = ElectionImportBatch.objects.get()
        self.assertEqual(batch.rows_imported, 1)
        self.assertEqual(ElectionResult.objects.count(), 0)

    def test_two_winners_in_one_electorate_are_rejected(self):
        self.client.force_login(self.analyst)
        self._upload(self._csv([
            "Import Seat,Test Province,Alice Example,Import Party,5000,1,yes,",
            "Import Seat,Test Province,Bob Example,Import Party,3000,2,yes,",
        ]))
        batch = ElectionImportBatch.objects.get()
        self.assertEqual(batch.rows_imported, 1)
        self.assertEqual(batch.rows_failed, 1)
        self.assertIn("already declared", batch.errors.first().message)

    def test_xlsx_import(self):
        from openpyxl import Workbook

        workbook = Workbook()
        sheet = workbook.active
        sheet.append(["electorate", "candidate", "party", "votes", "rank", "winner"])
        sheet.append(["Import Seat", "Alice Example", "IP", 5000, 1, "yes"])
        buffer = io.BytesIO()
        workbook.save(buffer)
        self.client.force_login(self.analyst)
        upload = SimpleUploadedFile(
            "results.xlsx", buffer.getvalue(),
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        self.client.post(reverse("election_import"), {"election": self.election.pk, "file": upload})
        self.assertEqual(ElectionResult.objects.count(), 1)
        self.assertEqual(ElectionResult.objects.get().votes, 5000)

    def test_missing_required_column_is_reported(self):
        self.client.force_login(self.analyst)
        upload = SimpleUploadedFile("bad.csv", b"province,votes\nTest Province,10\n", content_type="text/csv")
        response = self.client.post(reverse("election_import"), {"election": self.election.pk, "file": upload})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Missing required column")
        self.assertEqual(ElectionResult.objects.count(), 0)

    def test_import_requires_editor_role(self):
        public = User.objects.create_user("voter", password="Str0ng-pass-123")
        self.client.force_login(public)
        self.assertEqual(self.client.get(reverse("election_import")).status_code, 403)

    def test_import_is_audited(self):
        self.client.force_login(self.analyst)
        self._upload(self._csv(["Import Seat,Test Province,Alice Example,Import Party,5000,1,yes,"]))
        self.assertTrue(AuditLog.objects.filter(model_label="politics.ElectionResult", action="create").exists())


class RelationshipAndAnnotationTests(TestCase):
    def setUp(self):
        self.a = Politician.objects.create(full_name="Alpha Person", verification_status=VERIFIED)
        self.b = Politician.objects.create(full_name="Beta Person", verification_status=VERIFIED)

    def test_relationship_claim_basis_and_evidence(self):
        rel = PoliticalRelationship.objects.create(
            from_politician=self.a, to_politician=self.b,
            relationship_type=PoliticalRelationship.Type.BUSINESS,
            claim_basis=ClaimBasis.REPORTED, evidence_reference="Company registry extract 2024",
            verification_status=VERIFIED,
        )
        response = self.client.get(reverse("relationship_list"))
        self.assertContains(response, "Alpha Person")
        self.assertContains(response, "Reported")
        self.assertContains(response, "Company registry extract 2024")
        filtered = self.client.get(reverse("relationship_list"), {"evidence": ClaimBasis.VERIFIED})
        self.assertNotContains(filtered, "Alpha Person")
        self.assertTrue(rel.has_evidence)

    def test_self_relationship_is_rejected_by_database(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            PoliticalRelationship.objects.create(from_politician=self.a, to_politician=self.a)

    def test_public_correction_is_not_published_until_accepted(self):
        response = self.client.post(reverse("correction_new"), {
            "ct": "politics.politician", "object_id": self.a.pk,
            "summary": "Name misspelled", "detail": "The name is Alpha A. Person",
            "requested_by_name": "A Person", "requested_by_email": "a@example.org",
        })
        self.assertEqual(response.status_code, 302)
        correction = Correction.objects.get()
        self.assertEqual(correction.status, Correction.Status.OPEN)
        self.assertFalse(correction.is_published)
        self.assertNotContains(self.client.get(reverse("politician_detail", args=[self.a.pk])), "Name misspelled")

        correction.status = Correction.Status.ACCEPTED
        correction.is_published = True
        correction.resolution_note = "Corrected."
        correction.save()
        self.assertContains(self.client.get(reverse("politician_detail", args=[self.a.pk])), "Name misspelled")

    def test_right_of_reply_only_published_after_review(self):
        ct = ContentType.objects.get_for_model(Politician)
        reply = RightOfReply.objects.create(content_type=ct, object_id=self.a.pk, respondent_name="Alpha Person",
                                            response_text="I dispute this characterisation.")
        url = reverse("politician_detail", args=[self.a.pk])
        self.assertNotContains(self.client.get(url), "I dispute")
        reply.status = RightOfReply.Status.PUBLISHED
        reply.published_at = timezone.now()
        reply.save()
        self.assertContains(self.client.get(url), "I dispute")

    def test_analyst_note_never_rendered_for_public_users(self):
        ct = ContentType.objects.get_for_model(Politician)
        AnalystNote.objects.create(content_type=ct, object_id=self.a.pk, body="INTERNAL-ONLY-NOTE")
        url = reverse("politician_detail", args=[self.a.pk])
        self.assertNotContains(self.client.get(url), "INTERNAL-ONLY-NOTE")
        self.client.force_login(make_analyst())
        self.assertContains(self.client.get(url), "INTERNAL-ONLY-NOTE")

    def test_correction_cannot_target_unverified_record(self):
        draft = Politician.objects.create(full_name="Draft Person")
        self.client.post(reverse("correction_new"), {
            "ct": "politics.politician", "object_id": draft.pk,
            "summary": "x", "detail": "y",
        })
        self.assertEqual(Correction.objects.count(), 0)
