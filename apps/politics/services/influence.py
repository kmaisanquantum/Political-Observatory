"""Influence scoring: weighted, configurable, and always an estimate.

The score is a weighted mean of analyst-entered dimension scores (0-100). It is
never presented as a measurement: the UI shows coverage (how many active
dimensions were scored), the author, the approver and the methodology version.
"""
from django.utils import timezone

from apps.politics.models import InfluenceAssessment, InfluenceDimension

DEFAULT_METHODOLOGY_VERSION = "1.0"


def active_dimensions():
    return InfluenceDimension.objects.filter(is_active=True).order_by("sort_order", "label")


def score_breakdown(assessment):
    """Return per-dimension rows plus the weighted score and coverage."""
    dimensions = list(active_dimensions())
    scores = {score.dimension_id: score for score in assessment.scores.select_related("dimension")}
    rows = []
    weighted_total = 0.0
    weight_sum = 0
    for dimension in dimensions:
        score = scores.get(dimension.pk)
        rows.append({"dimension": dimension, "score": score})
        if score is not None and dimension.weight:
            weighted_total += score.score * dimension.weight
            weight_sum += dimension.weight
    coverage = (len([r for r in rows if r["score"] is not None]) / len(dimensions)) if dimensions else 0.0
    weighted_score = round(weighted_total / weight_sum, 1) if weight_sum else None
    return {"rows": rows, "weighted_score": weighted_score, "coverage": coverage,
            "scored_dimensions": len([r for r in rows if r["score"] is not None]),
            "active_dimensions": len(dimensions)}


def can_approve(user, assessment):
    if not getattr(user, "can_verify", False):
        return False
    return assessment.author_id != getattr(user, "pk", None)


def approve(assessment, user, note=""):
    if not can_approve(user, assessment):
        raise PermissionError("This user cannot approve this assessment.")
    assessment.status = InfluenceAssessment.Status.APPROVED
    assessment.approver = user
    assessment.reviewed_at = timezone.now()
    assessment.review_note = note
    assessment.save(update_fields=["status", "approver", "reviewed_at", "review_note", "updated_at"])
    return assessment


def reject(assessment, user, note=""):
    if not can_approve(user, assessment):
        raise PermissionError("This user cannot review this assessment.")
    assessment.status = InfluenceAssessment.Status.REJECTED
    assessment.reviewed_at = timezone.now()
    assessment.review_note = note
    assessment.save(update_fields=["status", "reviewed_at", "review_note", "updated_at"])
    return assessment


def submit(assessment):
    assessment.status = InfluenceAssessment.Status.SUBMITTED
    assessment.submitted_at = timezone.now()
    assessment.save(update_fields=["status", "submitted_at", "updated_at"])
    return assessment
