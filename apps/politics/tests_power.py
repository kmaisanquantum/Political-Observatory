import datetime as dt

from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import Role, User
from apps.core.models import ClaimBasis, VerificationStatus
from apps.politics.models import (
    Coalition,
    CoalitionMembership,
    Election,
    Electorate,
    Forecast,
    GovernmentFormationScenario,
    InfluenceAssessment,
    InfluenceDimension,
    InfluenceScore,
    ParliamentaryMembership,
    ParliamentaryTerm,
    PartyMembership,
    PoliticalParty,
    Politician,
    PoliticalRelationship,
    Province,
)
from apps.politics.services import influence
from apps.politics.services.forecasting import compute_scenario, save_forecast

VERIFIED = VerificationStatus.VERIFIED


def make_user(username, role):
    return User.objects.create_user(username, password="Str0ng-pass-123", role=role)


def make_term(label="Term", seats=5, start=dt.date(2022, 8, 1)):
    return ParliamentaryTerm.objects.create(label=label, start_date=start, total_seats=seats, is_current=True,
                                            verification_status=VERIFIED)


def make_electorate(name):
    province, _ = Province.objects.get_or_create(name="Test Province")
    return Electorate.objects.create(name=name, province=province, verification_status=VERIFIED)


class SeatFixtureMixin:
    """Five verified MPs: three in Party A, two in Party B."""

    def build_seats(self, term, party_a_seats=3, total=5):
        self.party_a, _ = PoliticalParty.objects.get_or_create(name="Party A",
                                                               defaults={"verification_status": VERIFIED})
        self.party_b, _ = PoliticalParty.objects.get_or_create(name="Party B",
                                                               defaults={"verification_status": VERIFIED})
        self.people = []
        for index in range(total):
            electorate = make_electorate(f"Seat {term.pk}-{index}")
            person = Politician.objects.create(full_name=f"MP {term.pk}-{index}", verification_status=VERIFIED)
            self.people.append(person)
            ParliamentaryMembership.objects.create(politician=person, term=term, electorate=electorate,
                                                   start_date=term.start_date, verification_status=VERIFIED)
            PartyMembership.objects.create(
                politician=person, party=self.party_a if index < party_a_seats else self.party_b,
                start_date=term.start_date - dt.timedelta(days=30), verification_status=VERIFIED)


class InfluenceTests(TestCase):
    def setUp(self):
        self.author = make_user("author", Role.ANALYST)
        self.reviewer = make_user("reviewer", Role.ANALYST)
        self.person = Politician.objects.create(full_name="Influence Person", verification_status=VERIFIED)
        self.d1 = InfluenceDimension.objects.create(key="institutional", label="Institutional", weight=60, sort_order=1)
        self.d2 = InfluenceDimension.objects.create(key="patronage", label="Patronage", weight=40, sort_order=2)
        self.assessment = InfluenceAssessment.objects.create(
            politician=self.person, author=self.author, status=InfluenceAssessment.Status.SUBMITTED,
            verification_status=VERIFIED,
        )
        InfluenceScore.objects.create(assessment=self.assessment, dimension=self.d1, score=80,
                                      rationale="Holds a senior office", evidence_reference="Gazette 2023")
        InfluenceScore.objects.create(assessment=self.assessment, dimension=self.d2, score=20,
                                      rationale="Limited patronage reach")

    def test_weighted_score_uses_configured_weights(self):
        breakdown = influence.score_breakdown(self.assessment)
        self.assertEqual(breakdown["weighted_score"], 56.0)
        self.assertEqual(breakdown["coverage"], 1.0)

    def test_coverage_reflects_unscored_dimensions(self):
        InfluenceDimension.objects.create(key="media", label="Media", weight=50, sort_order=3)
        breakdown = influence.score_breakdown(self.assessment)
        self.assertAlmostEqual(breakdown["coverage"], 2 / 3, places=3)
        self.assertEqual(breakdown["weighted_score"], 56.0)

    def test_weights_change_the_score(self):
        self.d2.weight = 60
        self.d2.save()
        self.assertEqual(influence.score_breakdown(self.assessment)["weighted_score"], 50.0)

    def test_author_cannot_approve_own_assessment(self):
        self.assertFalse(influence.can_approve(self.author, self.assessment))
        with self.assertRaises(PermissionError):
            influence.approve(self.assessment, self.author, "self")

    def test_reviewer_approves_and_record_is_public(self):
        self.assertNotContains(self.client.get(reverse("influence_list")), "Influence Person")
        influence.approve(self.assessment, self.reviewer, "Sources checked")
        self.assessment.refresh_from_db()
        self.assertEqual(self.assessment.status, InfluenceAssessment.Status.APPROVED)
        self.assertEqual(self.assessment.approver, self.reviewer)
        response = self.client.get(reverse("influence_list"))
        self.assertContains(response, "Influence Person")
        self.assertContains(response, "56.0")

    def test_approved_requires_an_approver(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            InfluenceAssessment.objects.filter(pk=self.assessment.pk).update(
                status=InfluenceAssessment.Status.APPROVED)

    def test_review_view_requires_verifier_role(self):
        public = make_user("public", Role.PUBLIC)
        self.client.force_login(public)
        response = self.client.post(reverse("influence_review", args=[self.assessment.pk]),
                                    {"decision": "approve"})
        self.assertEqual(response.status_code, 403)

    def test_review_view_rejects_author(self):
        self.client.force_login(self.author)
        response = self.client.post(reverse("influence_review", args=[self.assessment.pk]),
                                    {"decision": "approve", "note": "self"}, follow=True)
        self.assessment.refresh_from_db()
        self.assertEqual(self.assessment.status, InfluenceAssessment.Status.SUBMITTED)
        self.assertContains(response, "cannot review")

    def test_review_view_approves(self):
        self.client.force_login(self.reviewer)
        self.client.post(reverse("influence_review", args=[self.assessment.pk]),
                         {"decision": "approve", "note": "ok"})
        self.assessment.refresh_from_db()
        self.assertEqual(self.assessment.approver, self.reviewer)

    def test_draft_assessments_are_not_public(self):
        draft_person = Politician.objects.create(full_name="Draft Influence", verification_status=VERIFIED)
        InfluenceAssessment.objects.create(politician=draft_person, status=InfluenceAssessment.Status.DRAFT)
        self.assertNotContains(self.client.get(reverse("influence_list")), "Draft Influence")

    def test_methodology_page_lists_dimensions_and_limitations(self):
        response = self.client.get(reverse("methodology"))
        self.assertContains(response, "Institutional")
        self.assertContains(response, "not a measurement")
        self.assertContains(response, "limitations")


class GraphTests(TestCase):
    def setUp(self):
        self.a = Politician.objects.create(full_name="Graph A", verification_status=VERIFIED)
        self.b = Politician.objects.create(full_name="Graph B", verification_status=VERIFIED)
        self.c = Politician.objects.create(full_name="Graph C", verification_status=VERIFIED)
        PoliticalRelationship.objects.create(from_politician=self.a, to_politician=self.b,
                                             claim_basis=ClaimBasis.VERIFIED, verification_status=VERIFIED)
        PoliticalRelationship.objects.create(from_politician=self.b, to_politician=self.c,
                                             claim_basis=ClaimBasis.REPORTED, verification_status=VERIFIED)
        PoliticalRelationship.objects.create(from_politician=self.a, to_politician=self.c,
                                             claim_basis=ClaimBasis.VERIFIED,
                                             verification_status=VerificationStatus.PENDING)

    def test_api_returns_only_verified_edges(self):
        payload = self.client.get(reverse("graph_data")).json()
        self.assertEqual(payload["meta"]["edge_count"], 2)
        self.assertEqual(payload["meta"]["node_count"], 3)

    def test_api_filters_by_claim_basis(self):
        payload = self.client.get(reverse("graph_data"), {"evidence": ClaimBasis.REPORTED}).json()
        self.assertEqual(payload["meta"]["edge_count"], 1)
        self.assertEqual(payload["edges"][0]["data"]["claim_basis"], ClaimBasis.REPORTED)

    def test_ego_network_depth_one(self):
        payload = self.client.get(reverse("graph_data"), {"person": self.a.pk, "depth": 1}).json()
        labels = {node["data"]["label"] for node in payload["nodes"]}
        self.assertEqual(labels, {"Graph A", "Graph B"})
        payload2 = self.client.get(reverse("graph_data"), {"person": self.a.pk, "depth": 2}).json()
        self.assertEqual({node["data"]["label"] for node in payload2["nodes"]}, {"Graph A", "Graph B", "Graph C"})

    def test_analysts_can_include_pending_records(self):
        self.client.force_login(make_user("graph-analyst", Role.ANALYST))
        payload = self.client.get(reverse("graph_data"), {"include_pending": "1"}).json()
        self.assertEqual(payload["meta"]["edge_count"], 3)

    def test_person_page_renders_inline_payload(self):
        response = self.client.get(reverse("person_graph", args=[self.a.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Graph A")
        self.assertContains(response, "data-person")

    def test_graph_page_renders(self):
        response = self.client.get(reverse("graph"))
        self.assertContains(response, "cytoscape-3.30.2")


class ScenarioTests(TestCase, SeatFixtureMixin):
    def setUp(self):
        self.term = make_term(seats=5)
        self.build_seats(self.term, party_a_seats=3, total=5)
        self.election = Election.objects.create(name="Test Election", polling_start=dt.date(2022, 7, 4), term=self.term,
                                                verification_status=VERIFIED)
        self.scenario = GovernmentFormationScenario.objects.create(
            name="Incumbent retains", kind=GovernmentFormationScenario.Kind.INCUMBENT, term=self.term,
            election=self.election, assumptions={"bloc_parties": [self.party_a.pk]},
            verification_status=VERIFIED,
        )

    def test_probability_comes_from_verified_seats(self):
        computed = compute_scenario(self.scenario)
        self.assertEqual(computed["total_seats"], 5)
        self.assertEqual(computed["bloc_seats"], 3)
        self.assertAlmostEqual(computed["bloc_share"], 0.6, places=4)
        self.assertGreater(computed["probability"], 0.5)

    def test_changing_assumptions_changes_the_probability(self):
        before = compute_scenario(self.scenario)["probability"]
        self.scenario.assumptions = {"bloc_parties": [self.party_a.pk], "majority_threshold": 0.75}
        after = compute_scenario(self.scenario)["probability"]
        self.assertLess(after, before)

    def test_seat_transfers_change_the_bloc_total(self):
        self.scenario.assumptions = {"bloc_parties": [self.party_a.pk], "seat_transfers": {str(self.party_b.pk): 0}}
        baseline = compute_scenario(self.scenario)["bloc_seats"]
        self.scenario.assumptions = {"bloc_parties": [self.party_a.pk], "seat_transfers": {str(self.party_a.pk): 1}}
        self.assertEqual(compute_scenario(self.scenario)["bloc_seats"], baseline + 1)

    def test_insufficient_data_when_no_verified_seats(self):
        empty_term = ParliamentaryTerm.objects.create(label="Empty", start_date=dt.date(2017, 1, 1), total_seats=5,
                                                      verification_status=VERIFIED)
        scenario = GovernmentFormationScenario.objects.create(
            name="Empty scenario", kind=GovernmentFormationScenario.Kind.INCUMBENT, term=empty_term,
            verification_status=VERIFIED)
        computed = compute_scenario(scenario)
        self.assertIsNone(computed["probability"])
        self.assertIn("No verified parliamentary seat data", computed["insufficient_reason"])

    def test_insufficient_data_when_coverage_too_low(self):
        big_term = ParliamentaryTerm.objects.create(label="Big", start_date=dt.date(2022, 8, 1), total_seats=118,
                                                    verification_status=VERIFIED)
        self.build_seats(big_term, party_a_seats=3, total=5)
        scenario = GovernmentFormationScenario.objects.create(
            name="Big scenario", kind=GovernmentFormationScenario.Kind.INCUMBENT, term=big_term,
            assumptions={"bloc_parties": [self.party_a.pk]}, verification_status=VERIFIED)
        computed = compute_scenario(scenario)
        self.assertIsNone(computed["probability"])
        self.assertIn("below the", computed["insufficient_reason"])

    def test_bloc_defaults_to_recorded_coalition(self):
        coalition = Coalition.objects.create(name="Gov", kind=Coalition.Kind.GOVERNMENT, term=self.term,
                                             verification_status=VERIFIED)
        CoalitionMembership.objects.create(coalition=coalition, party=self.party_a,
                                           role=CoalitionMembership.Role.LEAD, start_date=dt.date(2022, 8, 1),
                                           verification_status=VERIFIED)
        scenario = GovernmentFormationScenario.objects.create(
            name="Coalition default", kind=GovernmentFormationScenario.Kind.INCUMBENT, term=self.term,
            verification_status=VERIFIED)
        computed = compute_scenario(scenario)
        self.assertEqual(computed["bloc_seats"], 3)
        self.assertEqual(computed["assumptions"]["bloc_source"], "recorded coalition")

    def test_kingmaker_probability_is_a_product_of_documented_components(self):
        scenario = GovernmentFormationScenario.objects.create(
            name="Kingmaker", kind=GovernmentFormationScenario.Kind.KINGMAKER, term=self.term,
            assumptions={"bloc_parties": [self.party_b.pk]}, verification_status=VERIFIED)
        computed = compute_scenario(scenario)
        components = computed["components"]
        expected = components["p_bloc_below_threshold"] * components["p_largest_rival_below_threshold"]
        self.assertAlmostEqual(computed["probability"], round(expected, 4), places=3)

    def test_save_forecast_snapshots_the_calculation(self):
        forecast = save_forecast(self.scenario)
        self.assertIsNotNone(forecast.probability)
        self.assertEqual(forecast.model_version, "1.0")
        self.assertEqual(forecast.seat_basis["bloc_seats"], 3)
        self.assertEqual(Forecast.objects.filter(scenario=self.scenario).count(), 1)

    def test_scenario_page_shows_insufficient_data_instead_of_a_number(self):
        empty_term = ParliamentaryTerm.objects.create(label="None", start_date=dt.date(1990, 1, 1), total_seats=5,
                                                      verification_status=VERIFIED)
        scenario = GovernmentFormationScenario.objects.create(
            name="No data", kind=GovernmentFormationScenario.Kind.OPPOSITION, term=empty_term,
            verification_status=VERIFIED)
        response = self.client.get(reverse("scenario_detail", args=[scenario.pk]))
        self.assertContains(response, "insufficient data")
        self.assertNotContains(response, "%</div>")

    def test_edit_requires_analyst_role(self):
        self.client.force_login(make_user("plain", Role.PUBLIC))
        self.assertEqual(self.client.get(reverse("scenario_edit", args=[self.scenario.pk])).status_code, 403)
        self.client.force_login(make_user("analyst-edit", Role.ANALYST))
        self.assertEqual(self.client.get(reverse("scenario_edit", args=[self.scenario.pk])).status_code, 200)

    def test_editing_assumptions_stores_a_new_snapshot(self):
        analyst = make_user("analyst-save", Role.ANALYST)
        self.client.force_login(analyst)
        response = self.client.post(reverse("scenario_edit", args=[self.scenario.pk]), {
            "name": self.scenario.name,
            "kind": self.scenario.kind,
            "election": self.election.pk,
            "term": self.term.pk,
            "description": "",
            "confidence": "medium",
            "majority_threshold": "0.75",
            "logistic_slope": "12",
            "minimum_seat_coverage": "0.5",
            "effective_seats_factor": "1.0",
            "bloc_parties": [self.party_a.pk],
            "seat_transfers": "{}",
            "supporting_evidence": "Coalition agreement",
            "contradictory_evidence": "",
            "assumptions_note": "",
            "key_actors": [],
            "key_actors_note": "",
        })
        self.assertEqual(response.status_code, 302)
        self.scenario.refresh_from_db()
        self.assertEqual(self.scenario.assumptions["majority_threshold"], 0.75)
        self.assertEqual(Forecast.objects.filter(scenario=self.scenario).count(), 1)
        self.assertLess(compute_scenario(self.scenario)["probability"], 0.5)

    def test_compare_view_lists_all_scenarios(self):
        GovernmentFormationScenario.objects.create(
            name="Opposition alternative", kind=GovernmentFormationScenario.Kind.OPPOSITION, term=self.term,
            assumptions={"bloc_parties": [self.party_b.pk]}, verification_status=VERIFIED)
        response = self.client.get(reverse("scenario_compare"))
        self.assertContains(response, "Incumbent retains")
        self.assertContains(response, "Opposition alternative")

    def test_unverified_scenario_is_not_public(self):
        GovernmentFormationScenario.objects.create(name="Hidden scenario", kind=GovernmentFormationScenario.Kind.REALIGNMENT,
                                                   term=self.term)
        self.assertNotContains(self.client.get(reverse("scenario_list")), "Hidden scenario")
