"""Build report content from verified records.

Every builder returns the same shape:
    {"title", "executive_summary", "findings", "sources", "confidence",
     "confidence_note", "period_start", "period_end", "parameters"}

Rules: only verified records are counted; counts are described as counts of
records, not as facts about the world; anything missing is stated as missing;
no builder invents a number, an outcome or a name.
"""
import datetime as dt

from django.conf import settings
from django.db.models import Sum
from django.urls import reverse

from apps.accountability.models import (
    AccountabilityRecord,
    AuditReport,
    BudgetAllocation,
    CourtCase,
    Investigation,
    ProcurementContract,
    PublicProject,
    Stage,
)
from apps.core.models import ConfidenceLevel, Document
from apps.intelligence.models import PoliticalRisk
from apps.intelligence.services.risk import compute_risk
from apps.politics.models import (
    Election,
    ElectionResult,
    GovernmentFormationScenario,
    InfluenceAssessment,
    PartyMovement,
    PoliticalParty,
    Politician,
)
from apps.politics.services.analytics import party_performance

VERIFIED = settings.PUBLIC_VERIFICATION_STATUS


def _finding(heading, body, records=None):
    return {"heading": heading, "body": body, "records": records or []}


def _count(model, **filters):
    return model.objects.filter(verification_status=VERIFIED, **filters).count()


def _source(title, url="", date=None):
    return {"title": title, "url": url, "date": date.isoformat() if date else ""}


def _default_period(period_end=None, days=7):
    period_end = period_end or dt.date.today()
    return period_end - dt.timedelta(days=days), period_end


def _confidence(coverage_ratio, note):
    if coverage_ratio >= 0.75:
        return ConfidenceLevel.HIGH, note
    if coverage_ratio >= 0.35:
        return ConfidenceLevel.MEDIUM, note
    return ConfidenceLevel.LOW, note


def weekly_situation(period_end=None, **kw):
    start, end = _default_period(period_end)
    updated = {
        "politicians": Politician.objects.filter(verification_status=VERIFIED, updated_at__date__gte=start).count(),
        "parties": PoliticalParty.objects.filter(verification_status=VERIFIED, updated_at__date__gte=start).count(),
        "accountability_records": AccountabilityRecord.objects.filter(
            verification_status=VERIFIED, updated_at__date__gte=start).count(),
        "documents": Document.objects.filter(verification_status=VERIFIED,
                                             review_status=Document.ReviewStatus.APPROVED,
                                             updated_at__date__gte=start).count(),
        "movements": PartyMovement.objects.filter(verification_status=VERIFIED,
                                                  date__gte=start).count(),
    }
    pending_documents = Document.objects.filter(review_status=Document.ReviewStatus.PENDING).count()
    total_updated = sum(updated.values())
    confidence, note = _confidence(1.0 if total_updated else 0.0,
                                   "Based on record update timestamps in the period.")
    findings = [
        _finding("Verified records updated in the period",
                 " · ".join(f"{label.replace('_', ' ')}: {count}" for label, count in updated.items())),
        _finding("Awaiting analyst review",
                 f"{pending_documents} uploaded document(s) are pending review and are not included in any public "
                 "figure."),
    ]
    if not total_updated:
        findings.append(_finding("Insufficient data",
                                 "No verified records were updated in this period. This is a statement about the "
                                 "observatory's holdings, not about political activity."))
    return {
        "title": f"Weekly situation report · week ending {end.isoformat()}",
        "executive_summary": (
            f"This report counts verified records updated between {start.isoformat()} and {end.isoformat()}. "
            "It describes the observatory's holdings, not the full political situation."),
        "findings": findings,
        "sources": [_source("PNGPO verified records", reverse("dashboard"))],
        "confidence": confidence,
        "confidence_note": note,
        "period_start": start,
        "period_end": end,
        "parameters": {"days": 7},
    }


def power_influence(period_end=None, **kw):
    assessments = (InfluenceAssessment.objects.filter(verification_status=VERIFIED,
                                                      status=InfluenceAssessment.Status.APPROVED)
                   .select_related("politician").prefetch_related("scores__dimension")[:25])
    records = []
    for assessment in assessments:
        scores = list(assessment.scores.all())
        total = sum(score.score * score.dimension.weight for score in scores)
        weight = sum(score.dimension.weight for score in scores)
        value = round(total / weight, 1) if weight else None
        records.append({
            "label": f"{assessment.politician} — {'insufficient data' if value is None else f'{value}/100'}",
            "url": reverse("influence_detail", args=[assessment.pk]),
        })
    findings = []
    if assessments:
        findings.append(_finding(
            "Approved influence assessments",
            "Scores are analyst estimates produced by a weighted, published model. They are not measurements and "
            "must be read with the methodology's limitations.", records))
    else:
        findings.append(_finding("Insufficient data",
                                 "No approved influence assessments exist. No ranking is produced."))
    findings.append(_finding(
        "Methodology",
        "Dimensions, weights and the approval trail are published on the methodology page. Scores without an "
        "approver are excluded from this report.",
        [{"label": "Influence methodology", "url": reverse("methodology")}]))
    confidence, note = _confidence(min(len(assessments) / 10, 1.0),
                                   f"{len(assessments)} approved assessment(s) available.")
    return {
        "title": "Power and influence report",
        "executive_summary": "Approved, verified influence assessments only. Influence is an analytical estimate, "
                             "not an objective measurement.",
        "findings": findings,
        "sources": [_source("Influence methodology", reverse("methodology"))],
        "confidence": confidence,
        "confidence_note": note,
        "period_start": None,
        "period_end": period_end or dt.date.today(),
        "parameters": {},
    }


def government_formation(period_end=None, **kw):
    scenarios = (GovernmentFormationScenario.objects.filter(verification_status=VERIFIED)
                 .select_related("election").prefetch_related("forecasts")[:12])
    records = []
    probabilities = []
    for scenario in scenarios:
        forecast = scenario.forecasts.first()
        if forecast and forecast.probability is not None:
            probabilities.append(float(forecast.probability))
            label = f"{scenario.name}: {float(forecast.probability):.0%}"
        else:
            label = f"{scenario.name}: insufficient data"
        records.append({"label": label, "url": reverse("scenario_detail", args=[scenario.pk])})
    if scenarios:
        findings = [
            _finding("Scenarios",
                     "Probabilities come from the published forecasting model and the assumptions recorded on each "
                     "scenario. They are conditional estimates, not predictions.", records),
            _finding("Data basis",
                     "Seat totals are read from verified parliamentary membership records. Where seat coverage is "
                     "insufficient, the model returns 'insufficient data' rather than a number."),
        ]
    else:
        findings = [_finding("Insufficient data",
                             "No verified scenarios exist. No government outcome is forecast.")]
    confidence, note = _confidence(min(len(probabilities) / 4, 1.0),
                                   f"{len(probabilities)} scenario(s) with a calculated probability.")
    return {
        "title": "Government formation forecast",
        "executive_summary": "Scenario probabilities from the configurable formation model, with the assumptions "
                             "and evidence recorded against each scenario.",
        "findings": findings,
        "sources": [_source("Government formation methodology", reverse("methodology"))],
        "confidence": confidence,
        "confidence_note": note,
        "period_start": None,
        "period_end": period_end or dt.date.today(),
        "parameters": {},
    }


def party_performance_report(period_end=None, **kw):
    data = party_performance()
    election = data["election"]
    rows = data["rows"]
    records = [{"label": f"{row['party_name']}: {row['seats'] or 0} seat(s), {row['votes'] or 0} vote(s)",
                "url": reverse("party_performance")} for row in rows]
    findings = []
    if election:
        findings.append(_finding(
            f"Declared results · {election.name}",
            "Seats won and votes are taken from verified results. Parliamentary seats are shown separately from "
            "electoral popularity; the two are never combined.", records))
        findings.append(_finding(
            "Comparison",
            "Seat change is shown only where a previous verified election exists; otherwise the comparison is "
            "blank."))
    else:
        findings.append(_finding("Insufficient data", "No verified election results exist."))
    confidence, note = _confidence(1.0 if rows else 0.0, f"{len(rows)} part(ies) with verified results.")
    return {
        "title": "Party performance report",
        "executive_summary": "Verified electoral results by party, with parliamentary seats kept separate from "
                             "electoral popularity.",
        "findings": findings,
        "sources": [_source("Party performance", reverse("party_performance"))],
        "confidence": confidence,
        "confidence_note": note,
        "period_start": None,
        "period_end": period_end or dt.date.today(),
        "parameters": {"election_id": election.pk if election else None},
    }


def election_intelligence(period_end=None, **kw):
    elections = Election.objects.filter(verification_status=VERIFIED).order_by("-polling_start")
    results = ElectionResult.objects.filter(verification_status=VERIFIED)
    findings = [
        _finding("Verified elections", f"{elections.count()} election(s) verified; "
                                       f"{results.count()} verified result record(s)."),
        _finding("Import queue", "Imported result rows stay pending until an analyst verifies them, and pending "
                                 "rows never appear in this report."),
    ]
    if not elections.exists():
        findings.append(_finding("Insufficient data", "No verified elections are recorded."))
    confidence, note = _confidence(1.0 if elections.exists() else 0.0,
                                   "Coverage describes verified records only.")
    return {
        "title": "Election intelligence report",
        "executive_summary": "Verified elections, results and import coverage. No result is reported before "
                             "verification.",
        "findings": findings,
        "sources": [_source("Elections", reverse("election_list"))],
        "confidence": confidence,
        "confidence_note": note,
        "period_start": None,
        "period_end": period_end or dt.date.today(),
        "parameters": {},
    }


def corruption_accountability(period_end=None, **kw):
    counts = {stage: _count(AccountabilityRecord, stage=stage) for stage, _ in Stage.choices}
    investigations = _count(Investigation)
    cases = _count(CourtCase)
    audits = _count(AuditReport)
    findings = [
        _finding("Records by stage",
                 " · ".join(f"{dict(Stage.choices)[stage]}: {count}" for stage, count in counts.items())),
        _finding("Investigations, cases and audits",
                 f"{investigations} investigation(s), {cases} court case(s), {audits} audit report(s), all "
                 "verified."),
        _finding("Reading this report",
                 "An allegation is not a finding. Counts by stage are counts of records, not conclusions about "
                 "any person."),
    ]
    total = sum(counts.values())
    if not total:
        findings.append(_finding("Insufficient data", "No verified accountability records exist."))
    confidence, note = _confidence(1.0 if total else 0.0, f"{total} verified accountability record(s).")
    return {
        "title": "Corruption and accountability report",
        "executive_summary": "Verified accountability records by the eight-stage classification. Stages are never "
                             "merged and an allegation is never presented as a finding.",
        "findings": findings,
        "sources": [_source("Corruption watch", reverse("accountability_list"))],
        "confidence": confidence,
        "confidence_note": note,
        "period_start": None,
        "period_end": period_end or dt.date.today(),
        "parameters": {},
    }


def public_expenditure(period_end=None, **kw):
    allocations = BudgetAllocation.objects.filter(verification_status=VERIFIED)
    total = allocations.aggregate(total=Sum("amount"))["total"]
    contracts = ProcurementContract.objects.filter(verification_status=VERIFIED)
    contract_total = contracts.aggregate(total=Sum("value"))["total"]
    projects = PublicProject.objects.filter(verification_status=VERIFIED)
    findings = [
        _finding("Verified allocations",
                 f"{allocations.count()} verified allocation(s) totalling "
                 f"{total if total is not None else 'no recorded amount'}. This is a sum of recorded allocations, "
                 "not a national budget total."),
        _finding("Procurement",
                 f"{contracts.count()} verified contract(s) totalling "
                 f"{contract_total if contract_total is not None else 'no recorded value'}."),
        _finding("Projects", f"{projects.count()} verified project(s) recorded."),
    ]
    if total is None and not contracts.exists():
        findings.append(_finding("Insufficient data", "No verified budget or procurement records exist."))
    confidence, note = _confidence(1.0 if total is not None or contracts.exists() else 0.0,
                                   "Only verified figures are summed; unverified amounts are excluded.")
    return {
        "title": "Public expenditure report",
        "executive_summary": "Verified budget allocations, procurement and projects. Unverified figures are excluded "
                             "and no amount is estimated.",
        "findings": findings,
        "sources": [_source("Public money", reverse("public_money"))],
        "confidence": confidence,
        "confidence_note": note,
        "period_start": None,
        "period_end": period_end or dt.date.today(),
        "parameters": {},
    }


def risk_assessment(period_end=None, **kw):
    risks = list(PoliticalRisk.objects.filter(is_active=True, verification_status=VERIFIED))
    rows = []
    scored = 0
    for risk in risks:
        computed = compute_risk(risk)
        if computed["score"] is not None:
            scored += 1
            label = (f"{risk.name}: {computed['score']:.1f}/100 ({computed['level']}), "
                     f"coverage {computed['coverage']:.0%}")
        else:
            label = f"{risk.name}: insufficient data"
        rows.append({"label": label, "url": reverse("risk_detail", args=[risk.pk])})
    findings = [_finding("Risk levels",
                         "Scores are weighted analyst readings against configured thresholds, with coverage shown. "
                         "They are estimates, not measurements.", rows)]
    if not risks:
        findings.append(_finding("Insufficient data", "No verified risks are recorded."))
    confidence, note = _confidence(min(scored / len(risks), 1.0) if risks else 0.0,
                                   f"{scored} of {len(risks)} risk(s) have sufficient indicator coverage.")
    return {
        "title": "Risk assessment report",
        "executive_summary": "Political risks with configurable indicators, thresholds and stated coverage. Scores "
                             "are withheld where coverage is insufficient.",
        "findings": findings,
        "sources": [_source("Political risk", reverse("risk_list"))],
        "confidence": confidence,
        "confidence_note": note,
        "period_start": None,
        "period_end": period_end or dt.date.today(),
        "parameters": {},
    }


BUILDERS = {
    "weekly_situation": weekly_situation,
    "power_influence": power_influence,
    "government_formation": government_formation,
    "party_performance": party_performance_report,
    "election_intelligence": election_intelligence,
    "corruption_accountability": corruption_accountability,
    "public_expenditure": public_expenditure,
    "risk_assessment": risk_assessment,
}


def build(kind, period_end=None, **kwargs):
    """Build report content for a kind. Custom reports need analyst input instead."""
    builder = BUILDERS.get(kind)
    if builder is None:
        raise KeyError(f"No builder for report kind '{kind}'.")
    return builder(period_end=period_end, **kwargs)


def build_custom(*, title, executive_summary, findings, sources, confidence, confidence_note=""):
    return {
        "title": title,
        "executive_summary": executive_summary,
        "findings": findings,
        "sources": sources,
        "confidence": confidence,
        "confidence_note": confidence_note,
        "period_start": None,
        "period_end": dt.date.today(),
        "parameters": {},
    }
