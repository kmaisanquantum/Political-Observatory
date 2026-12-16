"""Government-formation forecast model (methodology 1.0).

Design rules:
* Seat counts come from verified ParliamentaryMembership rows only.
* Blocs are analyst assumptions (party ids), never hardcoded parties.
* If verified seat coverage is below the configured minimum, or no bloc can be
  resolved, the model returns "insufficient data" with a reason instead of a
  number.
* The probability is a logistic function of the bloc's seat share against the
  configured majority threshold. It is a stated model output, not a measurement.
"""
import math

from django.conf import settings
from django.utils import timezone

from apps.politics.models import Coalition, Forecast, GovernmentFormationScenario
from apps.politics.services.history import party_seat_breakdown


def default_assumptions():
    return dict(settings.FORECAST_DEFAULT_ASSUMPTIONS)


def describe_model():
    assumptions = default_assumptions()
    return {
        "version": settings.FORECAST_METHODOLOGY_VERSION,
        "majority_threshold": assumptions.get("majority_threshold", 0.5),
        "logistic_slope": assumptions.get("logistic_slope", 12.0),
        "minimum_seat_coverage": assumptions.get("minimum_seat_coverage", 0.5),
        "effective_seats_factor": assumptions.get("effective_seats_factor", 1.0),
        "default_assumptions": assumptions,
    }


def _sigmoid(value):
    value = max(-60.0, min(60.0, value))
    return 1.0 / (1.0 + math.exp(-value))


def _scenario_term(scenario):
    if scenario.term_id:
        return scenario.term
    if scenario.election_id and scenario.election.term_id:
        return scenario.election.term
    return None


def _default_bloc_parties(scenario):
    """Derive the bloc from the recorded governing/opposition coalition, if any."""
    term = _scenario_term(scenario)
    kind = {
        GovernmentFormationScenario.Kind.INCUMBENT: Coalition.Kind.GOVERNMENT,
        GovernmentFormationScenario.Kind.OPPOSITION: Coalition.Kind.OPPOSITION,
    }.get(scenario.kind)
    if kind is None or term is None:
        return []
    coalition = Coalition.objects.filter(term=term, kind=kind, verification_status="verified").first()
    if coalition is None:
        return []
    return list(coalition.memberships.filter(verification_status="verified").values_list("party_id", flat=True))


def _assumption_ints(values):
    result = {}
    for key, value in (values or {}).items():
        try:
            result[int(key)] = int(value)
        except (TypeError, ValueError):
            continue
    return result


def compute_scenario(scenario):
    """Return a dict describing the calculation and, when possible, a probability."""
    assumptions = default_assumptions()
    assumptions.update(scenario.assumptions or {})
    threshold = float(assumptions["majority_threshold"])
    slope = float(assumptions["logistic_slope"])
    minimum_coverage = float(assumptions["minimum_seat_coverage"])
    effective_factor = float(assumptions["effective_seats_factor"])
    transfers = _assumption_ints(assumptions.get("seat_transfers"))

    result = {
        "model_version": settings.FORECAST_METHODOLOGY_VERSION,
        "assumptions": assumptions,
        "probability": None,
        "insufficient_reason": "",
        "bloc_seats": 0,
        "total_seats": 0,
        "threshold_seats": None,
        "bloc_share": None,
        "coverage": None,
        "by_party": [],
        "unassigned": 0,
        "components": {},
    }

    term = _scenario_term(scenario)
    breakdown = party_seat_breakdown(term)
    if not breakdown.has_data:
        result["insufficient_reason"] = "No verified parliamentary seat data for this term."
        return result

    result["total_seats"] = breakdown.total_seats
    result["by_party"] = [{"party": row["party"].name if row["party"] else "Independent",
                           "party_id": row["party"].pk if row["party"] else None,
                           "seats": row["seats"]} for row in breakdown.by_party]
    result["unassigned"] = breakdown.unassigned

    if term and term.total_seats:
        coverage = breakdown.total_seats / term.total_seats
        result["coverage"] = round(coverage, 3)
        if coverage < minimum_coverage:
            result["insufficient_reason"] = (
                f"Verified seats cover {coverage:.0%} of the {term.total_seats}-seat term, "
                f"below the {minimum_coverage:.0%} minimum set in the assumptions."
            )
            return result

    bloc_ids = [int(pk) for pk in (assumptions.get("bloc_parties") or []) if str(pk).isdigit()]
    if not bloc_ids:
        bloc_ids = _default_bloc_parties(scenario)
        result["assumptions"]["bloc_parties"] = bloc_ids
        result["assumptions"]["bloc_source"] = "recorded coalition" if bloc_ids else "unset"
    if not bloc_ids:
        result["insufficient_reason"] = (
            "No bloc is configured for this scenario and no verified coalition of the matching kind exists. "
            "Set bloc_parties in the assumptions."
        )
        return result

    seats_by_party = {row["party_id"]: row["seats"] for row in result["by_party"] if row["party_id"]}
    bloc_seats = sum(seats_by_party.get(party_id, 0) for party_id in bloc_ids)
    bloc_seats += sum(transfers.get(party_id, 0) for party_id in bloc_ids)
    bloc_seats = max(0, bloc_seats)

    effective_total = breakdown.total_seats * effective_factor
    threshold_seats = effective_total * threshold
    bloc_share = bloc_seats / effective_total if effective_total else 0.0
    result.update({
        "bloc_seats": bloc_seats,
        "threshold_seats": round(threshold_seats, 1),
        "bloc_share": round(bloc_share, 4),
        "components": {"logistic_exponent": round(slope * (bloc_share - threshold), 3)},
    })

    if scenario.kind == GovernmentFormationScenario.Kind.KINGMAKER:
        rival_share = 0.0
        for row in result["by_party"]:
            if row["party_id"] and row["party_id"] in bloc_ids:
                continue
            rival_share = max(rival_share, (row["seats"] or 0) / effective_total)
        p_bloc_under = 1.0 - _sigmoid(slope * (bloc_share - threshold))
        p_rival_under = 1.0 - _sigmoid(slope * (rival_share - threshold))
        probability = p_bloc_under * p_rival_under
        result["components"].update({
            "p_bloc_below_threshold": round(p_bloc_under, 4),
            "p_largest_rival_below_threshold": round(p_rival_under, 4),
            "largest_rival_share": round(rival_share, 4),
        })
    else:
        probability = _sigmoid(slope * (bloc_share - threshold))

    result["probability"] = round(probability, 4)
    return result


def save_forecast(scenario, user=None):
    """Persist an immutable snapshot of the current calculation."""
    computed = compute_scenario(scenario)
    return Forecast.objects.create(
        scenario=scenario,
        probability=computed["probability"],
        insufficient_reason=computed["insufficient_reason"][:300],
        model_version=computed["model_version"],
        seat_basis={"total_seats": computed["total_seats"], "bloc_seats": computed["bloc_seats"],
                    "by_party": computed["by_party"], "coverage": computed["coverage"]},
        inputs=computed["assumptions"],
        computed_by=user if getattr(user, "is_authenticated", False) else None,
    )


def latest_forecast(scenario):
    return scenario.forecasts.order_by("-computed_at").first()


def comparison_rows(scenarios):
    rows = []
    for scenario in scenarios:
        computed = compute_scenario(scenario)
        rows.append({"scenario": scenario, "computed": computed, "forecast": latest_forecast(scenario),
                     "updated": scenario.updated_at or timezone.now()})
    return rows
