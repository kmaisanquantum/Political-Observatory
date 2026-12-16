"""Risk scoring and alerting.

A risk score is the weighted mean of the latest analyst reading per active
indicator. It is an analytical estimate with stated coverage, never a
measurement. When fewer than the configured share of indicators has a reading,
the score is withheld and reported as insufficient data.

Alerts are created when a risk's level changes (including a first score), and
each alert stores the readings that produced it so the trigger can be audited.
"""
from django.conf import settings

from apps.intelligence.models import IntelligenceAlert, PoliticalRisk, RiskIndicator


def latest_readings(risk):
    """Latest reading per active indicator, in indicator order."""
    indicators = list(RiskIndicator.objects.filter(is_active=True).order_by("sort_order", "label"))
    rows = []
    for indicator in indicators:
        reading = risk.readings.filter(indicator=indicator).order_by("-observed_date", "-id").first()
        rows.append({"indicator": indicator, "reading": reading})
    return rows


def _level_for(score, thresholds):
    level = "low"
    for name, floor in sorted(thresholds.items(), key=lambda item: item[1]):
        if score >= floor:
            level = name
    return level


def compute_risk(risk):
    thresholds = risk.effective_thresholds()
    rows = latest_readings(risk)
    total_weight = 0
    weighted = 0.0
    for row in rows:
        reading = row["reading"]
        if reading is None or not row["indicator"].weight:
            continue
        value = float(reading.value)
        if not row["indicator"].higher_is_riskier:
            value = 100 - value
        weighted += value * row["indicator"].weight
        total_weight += row["indicator"].weight
    coverage = (sum(1 for row in rows if row["reading"] is not None) / len(rows)) if rows else 0.0
    result = {"rows": rows, "coverage": coverage, "score": None,
              "level": IntelligenceAlert.Level.INSUFFICIENT, "insufficient_reason": "",
              "thresholds": thresholds, "total_weight": total_weight}
    if not rows:
        result["insufficient_reason"] = "No risk indicators are configured."
        return result
    if coverage < settings.RISK_MINIMUM_COVERAGE:
        result["insufficient_reason"] = (
            f"Only {coverage:.0%} of active indicators have a reading; "
            f"the minimum is {settings.RISK_MINIMUM_COVERAGE:.0%}."
        )
        return result
    score = round(weighted / total_weight, 2) if total_weight else None
    result["score"] = score
    result["level"] = _level_for(score, thresholds) if score is not None else IntelligenceAlert.Level.INSUFFICIENT
    return result


def _readings_snapshot(rows):
    return {row["indicator"].key: (float(row["reading"].value) if row["reading"] else None) for row in rows}


def evaluate_alert(risk, *, actor=None):
    """Create an alert when the level changed since the last alert. Returns the alert or None."""
    computed = compute_risk(risk)
    last = risk.alerts.order_by("-created_at").first()
    previous_level = last.level if last else ""
    if computed["level"] == previous_level and last is not None:
        return None
    if computed["level"] == IntelligenceAlert.Level.INSUFFICIENT and last is None:
        return None
    label = dict(IntelligenceAlert.Level.choices).get(computed["level"], computed["level"])
    score_text = f"{computed['score']:.0f}/100" if computed["score"] is not None else "no score"
    message = f"{risk.name}: level {label} ({score_text}, coverage {computed['coverage']:.0%})"
    return IntelligenceAlert.objects.create(
        risk=risk,
        level=computed["level"],
        score=computed["score"],
        previous_level=previous_level,
        message=message[:300],
        readings=_readings_snapshot(computed["rows"]),
        created_by=actor if getattr(actor, "is_authenticated", False) else None,
    )


def evaluate_all_alerts(actor=None):
    created = []
    for risk in PoliticalRisk.objects.filter(is_active=True):
        alert = evaluate_alert(risk, actor=actor)
        if alert is not None:
            created.append(alert)
    return created
