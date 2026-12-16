import datetime as dt
import json

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse

from apps.core.models import ClaimBasis, EvidenceType, VerificationStatus
from apps.politics.models import (
    Coalition,
    Election,
    ElectionResult,
    ElectionWorkspace,
    Electorate,
    ElectorateBoundary,
    ParliamentaryMembership,
    ParliamentaryTerm,
    PartyMembership,
    PartyMovement,
    PoliticalParty,
    Politician,
    Province,
)
from apps.politics.services.analytics import party_performance
from apps.politics.services.boundaries import import_boundaries
from apps.politics.services.workspace import workspace_readiness

VERIFIED = VerificationStatus.VERIFIED

SQUARE = {"type": "Polygon", "coordinates": [[[145.0, -6.0], [145.1, -6.0], [145.1, -6.1], [145.0, -6.1], [145.0, -6.0]]]}


def electorate(name):
    province, _ = Province.objects.get_or_create(name="Test Province")
    return Electorate.objects.create(name=name, province=province, verification_status=VERIFIED)


class PartyPerformanceTests(TestCase):
    def setUp(self):
        self.term = ParliamentaryTerm.objects.create(label="Term", start_date=dt.date(2022, 8, 1), total_seats=2,
                                                     is_current=True, verification_status=VERIFIED)
        self.party_a = PoliticalParty.objects.create(name="Alpha", verification_status=VERIFIED)
        self.party_b = PoliticalParty.objects.create(name="Beta", verification_status=VERIFIED)
        self.e2022 = Election.objects.create(name="E2022", polling_start=dt.date(2022, 7, 4), term=self.term,
                                             verification_status=VERIFIED)
        self.e2017 = Election.objects.create(name="E2017", polling_start=dt.date(2017, 6, 24),
                                             verification_status=VERIFIED)
        seat = electorate("Alpha Seat")
        ElectionResult.objects.create(election=self.e2022, electorate=seat, party=self.party_a,
                                      candidate_name="Alpha Candidate", votes=600, rank=1, is_declared_winner=True,
                                      verification_status=VERIFIED)
        ElectionResult.objects.create(election=self.e2022, electorate=seat, party=self.party_b,
                                      candidate_name="Beta Candidate", votes=400, rank=2,
                                      verification_status=VERIFIED)
        ElectionResult.objects.create(election=self.e2017, electorate=seat, party=self.party_a,
                                      candidate_name="Alpha Candidate", votes=300, rank=1, is_declared_winner=True,
                                      verification_status=VERIFIED)
        # Pending result must not influence analytics.
        ElectionResult.objects.create(election=self.e2022, electorate=seat, party=self.party_b,
                                      candidate_name="Pending Candidate", votes=9999, rank=3,
                                      verification_status=VerificationStatus.PENDING)
        person = Politician.objects.create(full_name="Seat Holder", verification_status=VERIFIED)
        ParliamentaryMembership.objects.create(politician=person, term=self.term, electorate=seat,
                                               start_date=dt.date(2022, 8, 1), verification_status=VERIFIED)
        PartyMembership.objects.create(politician=person, party=self.party_a, start_date=dt.date(2022, 7, 1),
                                       verification_status=VERIFIED)

    def test_verified_votes_only(self):
        result = party_performance(self.e2022, self.term)
        self.assertEqual(result["total_votes"], 1000)
        alpha = next(row for row in result["rows"] if row["party_name"] == "Alpha")
        self.assertEqual(alpha["votes"], 600)
        self.assertEqual(alpha["wins"], 1)
        self.assertAlmostEqual(float(alpha["vote_share"]), 0.6, places=3)

    def test_seat_change_compares_previous_verified_election(self):
        result = party_performance(self.e2022, self.term)
        alpha = next(row for row in result["rows"] if row["party_name"] == "Alpha")
        self.assertEqual(result["previous_election"], self.e2017)
        self.assertEqual(alpha["previous_wins"], 1)
        self.assertEqual(alpha["seat_change"], 0)

    def test_parliamentary_seats_are_separate_from_electoral_popularity(self):
        result = party_performance(self.e2022, self.term)
        beta = next(row for row in result["rows"] if row["party_name"] == "Beta")
        self.assertEqual(beta["wins"], 0)
        self.assertEqual(beta["parliamentary_seats"], 0)
        alpha = next(row for row in result["rows"] if row["party_name"] == "Alpha")
        self.assertEqual(alpha["wins"], 1)
        self.assertEqual(alpha["parliamentary_seats"], 1)

    def test_performance_page_renders(self):
        response = self.client.get(reverse("party_performance"))
        self.assertContains(response, "Electoral popularity")
        self.assertContains(response, "Parliamentary seats")
        self.assertContains(response, "Alpha")


class BoundaryImportTests(TestCase):
    def setUp(self):
        self.electorate = electorate("Boundary Seat")

    def _feature(self, name, geometry=None):
        return {"type": "Feature", "properties": {"name": name}, "geometry": geometry or SQUARE}

    def test_import_matches_by_name_and_stays_pending(self):
        payload = json.dumps({"type": "FeatureCollection", "features": [self._feature("Boundary Seat")]})
        outcome = import_boundaries(payload, source_note="Test source")
        self.assertEqual(outcome.imported, 1)
        boundary = ElectorateBoundary.objects.get()
        self.assertEqual(boundary.verification_status, VerificationStatus.PENDING)
        self.assertEqual(boundary.electorate, self.electorate)
        self.assertEqual(self.client.get(reverse("electorate_geojson")).json()["features"], [])

    def test_verified_boundary_is_served(self):
        payload = json.dumps({"type": "FeatureCollection", "features": [self._feature("Boundary Seat")]})
        import_boundaries(payload)
        ElectorateBoundary.objects.update(verification_status=VERIFIED)
        collection = self.client.get(reverse("electorate_geojson")).json()
        self.assertEqual(len(collection["features"]), 1)
        self.assertEqual(collection["features"][0]["properties"]["name"], "Boundary Seat")

    def test_unknown_electorate_is_reported(self):
        payload = json.dumps({"type": "FeatureCollection", "features": [self._feature("Missing Seat")]})
        outcome = import_boundaries(payload)
        self.assertEqual(outcome.imported, 0)
        self.assertEqual(outcome.failed, 1)
        self.assertIn("does not exist", outcome.issues[0].message)

    def test_invalid_geometry_is_reported(self):
        payload = json.dumps({"type": "FeatureCollection", "features": [
            {"type": "Feature", "properties": {"name": "Boundary Seat"},
             "geometry": {"type": "Point", "coordinates": [145, -6]}}]})
        outcome = import_boundaries(payload)
        self.assertEqual(outcome.failed, 1)
        self.assertIn("Polygon", outcome.issues[0].message)

    def test_dry_run_writes_nothing(self):
        payload = json.dumps({"type": "FeatureCollection", "features": [self._feature("Boundary Seat")]})
        outcome = import_boundaries(payload, dry_run=True)
        self.assertEqual(outcome.imported, 1)
        self.assertEqual(ElectorateBoundary.objects.count(), 0)

    def test_not_a_feature_collection_is_rejected(self):
        with self.assertRaises(ValueError):
            import_boundaries('{"type": "Feature"}')

    def test_map_page_renders_leaflet(self):
        response = self.client.get(reverse("electorate_map"))
        self.assertContains(response, "leaflet-1.9.4")
        self.assertContains(response, "/api/electorates/geojson/")


class MovementTests(TestCase):
    def setUp(self):
        self.party_a = PoliticalParty.objects.create(name="Alpha", verification_status=VERIFIED)
        self.party_b = PoliticalParty.objects.create(name="Beta", verification_status=VERIFIED)
        self.person = Politician.objects.create(full_name="Mover", verification_status=VERIFIED)
        self.coalition = Coalition.objects.create(name="Gov", verification_status=VERIFIED)

    def test_defection_requires_person_and_destination(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            PartyMovement.objects.create(date=dt.date(2023, 1, 1), kind=PartyMovement.Kind.DEFECTION,
                                         from_party=self.party_a)

    def test_coalition_event_requires_coalition(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            PartyMovement.objects.create(date=dt.date(2023, 1, 1), kind=PartyMovement.Kind.COALITION_JOIN,
                                         from_party=self.party_a)

    def test_headlines_are_descriptive(self):
        defection = PartyMovement.objects.create(
            date=dt.date(2023, 5, 1), kind=PartyMovement.Kind.DEFECTION, politician=self.person,
            from_party=self.party_a, to_party=self.party_b, verification_status=VERIFIED)
        self.assertIn("moved from Alpha to Beta", defection.headline)
        leadership = PartyMovement.objects.create(
            date=dt.date(2023, 6, 1), kind=PartyMovement.Kind.LEADERSHIP_CHANGE, new_leader=self.person,
            to_party=self.party_a, verification_status=VERIFIED)
        self.assertIn("leadership", leadership.headline)

    def test_timeline_shows_only_verified_events(self):
        PartyMovement.objects.create(date=dt.date(2023, 5, 1), kind=PartyMovement.Kind.DEFECTION,
                                     politician=self.person, from_party=self.party_a, to_party=self.party_b,
                                     verification_status=VERIFIED)
        PartyMovement.objects.create(date=dt.date(2024, 5, 1), kind=PartyMovement.Kind.MERGER,
                                     from_party=self.party_a, to_party=self.party_b,
                                     claim_basis=ClaimBasis.UNVERIFIED_CLAIM)
        response = self.client.get(reverse("movement_timeline"))
        self.assertContains(response, "moved from Alpha to Beta")
        self.assertNotContains(response, "merged into")

    def test_timeline_filters_by_kind(self):
        PartyMovement.objects.create(date=dt.date(2023, 5, 1), kind=PartyMovement.Kind.DEFECTION,
                                     politician=self.person, from_party=self.party_a, to_party=self.party_b,
                                     verification_status=VERIFIED)
        PartyMovement.objects.create(date=dt.date(2023, 7, 1), kind=PartyMovement.Kind.COALITION_JOIN,
                                     from_party=self.party_a, coalition=self.coalition,
                                     verification_status=VERIFIED)
        response = self.client.get(reverse("movement_timeline"), {"kind": "coalition_join"})
        self.assertContains(response, "joined")
        self.assertNotContains(response, "moved from Alpha")


class WorkspaceTests(TestCase):
    def setUp(self):
        self.term = ParliamentaryTerm.objects.create(label="Term", start_date=dt.date(2022, 8, 1), total_seats=4,
                                                     is_current=True, verification_status=VERIFIED)
        self.party = PoliticalParty.objects.create(name="Alpha", verification_status=VERIFIED)
        for index in range(2):
            seat = electorate(f"Workspace Seat {index}")
            person = Politician.objects.create(full_name=f"WS MP {index}", verification_status=VERIFIED)
            ParliamentaryMembership.objects.create(politician=person, term=self.term, electorate=seat,
                                                   start_date=dt.date(2022, 8, 1), verification_status=VERIFIED)
            PartyMembership.objects.create(politician=person, party=self.party, start_date=dt.date(2022, 7, 1),
                                           verification_status=VERIFIED)
        self.workspace = ElectionWorkspace.objects.create(
            slug="2027-general-election", name="2027 General Election", term=self.term,
            polling_start=dt.date(2027, 7, 3), nominations_open=dt.date(2027, 5, 1),
            nominations_close=dt.date(2027, 5, 15), verification_status=VERIFIED,
        )

    def test_readiness_reports_gaps_not_estimates(self):
        readiness = workspace_readiness(self.workspace)
        self.assertEqual(readiness["total_electorates"], 2)
        self.assertEqual(readiness["verified_electorates"], 2)
        self.assertAlmostEqual(readiness["coverage"], 0.5, places=3)
        coverage_check = next(c for c in readiness["checks"] if "complete enough" in c["label"])
        self.assertTrue(coverage_check["done"])

    def test_readiness_flags_missing_scenarios(self):
        readiness = workspace_readiness(self.workspace)
        scenario_check = next(c for c in readiness["checks"] if "scenarios" in c["label"])
        self.assertFalse(scenario_check["done"])

    def test_workspace_dates_must_be_in_order(self):
        self.workspace.polling_start = dt.date(2027, 4, 1)
        with self.assertRaises(ValidationError):
            self.workspace.full_clean()

    def test_workspace_page_renders_dates_and_readiness(self):
        response = self.client.get(reverse("workspace_detail", args=["2027-general-election"]))
        self.assertContains(response, "2027 General Election")
        self.assertContains(response, "Data readiness")
        self.assertContains(response, "day")

    def test_unverified_workspace_is_hidden(self):
        ElectionWorkspace.objects.create(slug="hidden", name="Hidden Workspace")
        self.assertNotContains(self.client.get(reverse("workspace_list")), "Hidden Workspace")

    def test_workspace_list_renders(self):
        response = self.client.get(reverse("workspace_list"))
        self.assertContains(response, "2027 General Election")
