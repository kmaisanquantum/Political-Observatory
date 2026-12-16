"""Readiness of an election workspace.

Readiness is a statement about the observatory's data, not about the election:
how much of the electorate is verified, how much of the term's seat data exists,
whether results and scenarios are in place.
"""
from apps.core.models import VerificationStatus
from apps.politics.models import (
    ElectionResult,
    Electorate,
    GovernmentFormationScenario,
    ParliamentaryMembership,
    PoliticalRelationship,
)
from apps.politics.services.history import party_seat_breakdown

VERIFIED = VerificationStatus.VERIFIED


def workspace_readiness(workspace):
    term = workspace.term
    total_electorates = Electorate.objects.count()
    verified_electorates = Electorate.objects.filter(verification_status=VERIFIED).count()
    breakdown = party_seat_breakdown(term) if term else None
    coverage = None
    if term and term.total_seats:
        coverage = (breakdown.total_seats / term.total_seats) if breakdown else 0.0

    results = ElectionResult.objects.none()
    if workspace.election_id:
        results = ElectionResult.objects.filter(election=workspace.election)
    pending_results = results.filter(verification_status=VerificationStatus.PENDING).count()
    verified_results = results.filter(verification_status=VERIFIED).count()

    scenarios = GovernmentFormationScenario.objects.filter(verification_status=VERIFIED)
    if term is not None:
        scenarios = scenarios.filter(term=term)

    checks = [
        {"label": "Verified electorates recorded", "done": verified_electorates > 0,
         "detail": f"{verified_electorates} of {total_electorates} electorate records verified"},
        {"label": "Verified seat data for the term", "done": bool(coverage and coverage > 0),
         "detail": (f"{breakdown.total_seats} of {term.total_seats} seats verified" if term and breakdown
                    else "No term linked to this workspace")},
        {"label": "Seat data complete enough to forecast", "done": bool(coverage is not None and coverage >= 0.5),
         "detail": (f"{coverage:.0%} verified coverage (model minimum 50%)" if coverage is not None
                    else "No coverage data")},
        {"label": "Published formation scenarios", "done": scenarios.exists(),
         "detail": f"{scenarios.count()} verified scenario(s) for this term"},
        {"label": "Verified relationships for power mapping", "done": PoliticalRelationship.objects.filter(
            verification_status=VERIFIED).exists(),
         "detail": f"{PoliticalRelationship.objects.filter(verification_status=VERIFIED).count()} verified relationship(s)"},
        {"label": "No results waiting for review", "done": pending_results == 0,
         "detail": f"{pending_results} pending, {verified_results} verified result row(s)"},
    ]
    return {
        "total_electorates": total_electorates,
        "verified_electorates": verified_electorates,
        "coverage": coverage,
        "checks": checks,
        "completed": sum(1 for check in checks if check["done"]),
        "total_checks": len(checks),
        "pending_results": pending_results,
        "verified_results": verified_results,
        "scenario_count": scenarios.count(),
        "seat_breakdown": breakdown,
        "verified_memberships": (ParliamentaryMembership.objects.filter(term=term, verification_status=VERIFIED).count()
                                 if term else 0),
    }
