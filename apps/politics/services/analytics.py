"""Party performance analytics.

Two different questions are kept apart on purpose:
* electoral popularity: votes won at elections (ElectionResult),
* parliamentary weight: seats held in the term (verified ParliamentaryMembership).
A party can win votes without seats and hold seats without winning votes.
"""
from django.db.models import Count, Q, Sum

from apps.core.models import VerificationStatus
from apps.politics.models import Election, ElectionResult, PoliticalParty
from apps.politics.services.history import party_seat_breakdown

VERIFIED = VerificationStatus.VERIFIED


def _result_rows(election):
    return (
        ElectionResult.objects.filter(election=election, verification_status=VERIFIED)
        .values("party_id")
        .annotate(
            votes=Sum("votes"),
            contests=Count("id"),
            wins=Count("id", filter=Q(is_declared_winner=True)),
        )
    )


def party_performance(election=None, term=None):
    """Per-party electoral record, optionally compared with the previous verified election."""
    elections = list(Election.objects.filter(verification_status=VERIFIED).order_by("-polling_start"))
    if election is None and elections:
        election = elections[0]
    if election is None:
        return {"election": None, "rows": [], "previous_election": None, "total_votes": 0}

    rows = {row["party_id"]: row for row in _result_rows(election)}
    total_votes = sum(row["votes"] or 0 for row in rows.values())

    previous = None
    earlier = [e for e in elections if e.polling_start and election.polling_start and e.polling_start < election.polling_start]
    if earlier:
        previous = earlier[0]
    previous_rows = {row["party_id"]: row for row in _result_rows(previous)} if previous else {}

    parties = {party.pk: party for party in PoliticalParty.objects.filter(verification_status=VERIFIED)}
    output = []
    for party_id, row in rows.items():
        party = parties.get(party_id)
        prior = previous_rows.get(party_id)
        output.append({
            "party": party,
            "party_name": party.name if party else "Unrecorded party",
            "contests": row["contests"],
            "wins": row["wins"],
            "votes": row["votes"] or 0,
            "vote_share": (row["votes"] or 0) / total_votes if total_votes else None,
            "previous_wins": prior["wins"] if prior else None,
            "previous_votes": prior["votes"] if prior else None,
            "seat_change": (row["wins"] - prior["wins"]) if prior else None,
        })
    output.sort(key=lambda item: (-item["wins"], -item["votes"]))

    parliamentary = None
    if term is not None:
        breakdown = party_seat_breakdown(term)
        if breakdown.total_seats:
            parliamentary = {row["party"].pk: row["seats"] for row in breakdown.by_party if row["party"]}
    for row in output:
        row["parliamentary_seats"] = parliamentary.get(row["party"].pk, 0) if parliamentary is not None else None
    return {"election": election, "rows": output, "previous_election": previous, "total_votes": total_votes,
            "term": term}
