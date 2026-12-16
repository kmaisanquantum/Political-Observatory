"""Historical and seat arithmetic over verified records.

Seat totals are always derived from verified ParliamentaryMembership rows. No
seat count, party affiliation or bloc size is hardcoded anywhere in the app.
"""
from dataclasses import dataclass
from datetime import date

from django.db.models import Count, Prefetch, Q, Sum

from apps.core.models import VerificationStatus
from apps.politics.models import (
    Coalition,
    ElectionResult,
    ParliamentaryMembership,
    ParliamentaryTerm,
    PartyMembership,
    PoliticalParty,
)

VERIFIED = VerificationStatus.VERIFIED


@dataclass
class SeatBreakdown:
    term: ParliamentaryTerm | None
    as_of: date | None
    total_seats: int
    by_party: list  # [{"party": PoliticalParty|None, "seats": int}]
    unassigned: int

    @property
    def assigned_seats(self):
        return sum(row["seats"] for row in self.by_party)

    @property
    def has_data(self):
        return self.total_seats > 0


def _membership_party(membership, as_of):
    for affiliation in membership.politician.party_memberships.all():
        if affiliation.start_date and affiliation.start_date > as_of:
            continue
        if affiliation.end_date and affiliation.end_date < as_of:
            continue
        return affiliation.party
    return None


def party_seat_breakdown(term, as_of=None, verified_only=True) -> SeatBreakdown:
    """Seats per party for a term, using the party affiliation in force on `as_of`."""
    if term is None:
        return SeatBreakdown(term=None, as_of=None, total_seats=0, by_party=[], unassigned=0)
    as_of = as_of or term.start_date or date.today()
    memberships = ParliamentaryMembership.objects.filter(term=term).select_related("politician")
    if verified_only:
        memberships = memberships.filter(verification_status=VERIFIED)
    affiliations = PartyMembership.objects.select_related("party")
    if verified_only:
        affiliations = affiliations.filter(verification_status=VERIFIED)
    memberships = memberships.prefetch_related(
        Prefetch("politician__party_memberships", queryset=affiliations)
    )
    counts = {}
    unassigned = 0
    total = 0
    for membership in memberships:
        total += 1
        party = _membership_party(membership, as_of)
        if party is None:
            unassigned += 1
            continue
        counts[party] = counts.get(party, 0) + 1
    by_party = [{"party": party, "seats": seats}
                for party, seats in sorted(counts.items(), key=lambda item: (-item[1], item[0].name))]
    return SeatBreakdown(term=term, as_of=as_of, total_seats=total, by_party=by_party, unassigned=unassigned)


def coalition_seat_breakdown(coalition: Coalition, as_of=None) -> SeatBreakdown:
    """Seats held by the parties in a coalition, from the same verified seat data."""
    term = coalition.term
    base = party_seat_breakdown(term, as_of=as_of)
    member_ids = set(
        coalition.memberships.filter(verification_status=VERIFIED).values_list("party_id", flat=True)
    )
    rows = [row for row in base.by_party if row["party"] and row["party"].pk in member_ids]
    return SeatBreakdown(term=term, as_of=base.as_of, total_seats=base.total_seats, by_party=rows,
                         unassigned=base.unassigned)


def party_seat_history(party, verified_only=True) -> list:
    """Seats held by a party in every term that has verified membership data."""
    history = []
    for term in ParliamentaryTerm.objects.all().order_by("start_date"):
        breakdown = party_seat_breakdown(term, verified_only=verified_only)
        seats = next((row["seats"] for row in breakdown.by_party if row["party"] == party), 0)
        if breakdown.total_seats:
            history.append({"term": term, "seats": seats, "term_seats": breakdown.total_seats})
    return history


def electorate_service_history(electorate, verified_only=True):
    memberships = ParliamentaryMembership.objects.filter(electorate=electorate).select_related(
        "politician", "term").order_by("-term__start_date")
    results = ElectionResult.objects.filter(electorate=electorate).select_related(
        "election", "politician", "party").order_by("-election__polling_start", "rank")
    if verified_only:
        memberships = memberships.filter(verification_status=VERIFIED)
        results = results.filter(verification_status=VERIFIED)
    return {"memberships": memberships, "results": results}


def electoral_popularity(party, election=None, verified_only=True):
    """Votes and vote share won by a party — distinct from parliamentary influence."""
    results = ElectionResult.objects.filter(party=party)
    if election is not None:
        results = results.filter(election=election)
    if verified_only:
        results = results.filter(verification_status=VERIFIED)
    totals = results.aggregate(votes=Sum("votes"), seats=Count("id", filter=Q(is_declared_winner=True)))
    all_votes = ElectionResult.objects.all()
    if election is not None:
        all_votes = all_votes.filter(election=election)
    if verified_only:
        all_votes = all_votes.filter(verification_status=VERIFIED)
    contest_total = all_votes.aggregate(total=Sum("votes"))["total"] or 0
    votes = totals["votes"] or 0
    return {
        "votes": votes,
        "seats_won": totals["seats"] or 0,
        "contest_votes": contest_total,
        "vote_share": (votes / contest_total * 100) if contest_total else None,
    }
