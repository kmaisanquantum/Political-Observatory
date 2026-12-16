"""Import electorate boundaries from a GeoJSON FeatureCollection.

Boundaries are matched to existing electorates by name (properties.name or
properties.electorate) or by an explicit properties.electorate_id. Nothing is
created silently: unknown electorates and invalid geometries are reported.
Imported boundaries start as pending review.
"""
import json
from dataclasses import dataclass, field

from django.db import transaction

from apps.core.models import VerificationStatus
from apps.politics.models import Electorate, ElectorateBoundary


@dataclass
class BoundaryIssue:
    feature_index: int
    message: str
    properties: dict = field(default_factory=dict)


@dataclass
class BoundaryOutcome:
    features_total: int = 0
    imported: int = 0
    failed: int = 0
    issues: list = field(default_factory=list)

    @property
    def status(self):
        if self.features_total and self.imported == 0:
            return "failed"
        return "partial" if self.issues else "completed"


def _feature_name(properties):
    for key in ("name", "electorate", "ELECTORATE", "Name"):
        value = properties.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _feature_geometry(feature):
    geometry = feature.get("geometry")
    if isinstance(geometry, dict) and geometry.get("type") in ("Polygon", "MultiPolygon"):
        return geometry
    return None


@transaction.atomic
def import_boundaries(payload, *, source_note="", dry_run=False):
    try:
        data = json.loads(payload) if isinstance(payload, (str, bytes)) else payload
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise ValueError(f"Not valid JSON: {exc}") from exc
    if not isinstance(data, dict) or data.get("type") != "FeatureCollection":
        raise ValueError("Expected a GeoJSON FeatureCollection.")
    features = data.get("features") or []
    outcome = BoundaryOutcome(features_total=len(features))
    for index, feature in enumerate(features, start=1):
        properties = feature.get("properties") or {}
        geometry = _feature_geometry(feature)
        if geometry is None:
            outcome.issues.append(BoundaryIssue(index, "Feature has no Polygon or MultiPolygon geometry.", properties))
            outcome.failed += 1
            continue
        electorate = None
        explicit_id = properties.get("electorate_id")
        if explicit_id and str(explicit_id).isdigit():
            electorate = Electorate.objects.filter(pk=int(explicit_id)).first()
        if electorate is None:
            name = _feature_name(properties)
            if not name:
                outcome.issues.append(BoundaryIssue(index, "Feature has no name or electorate_id property.", properties))
                outcome.failed += 1
                continue
            matches = list(Electorate.objects.filter(name__iexact=name)[:2])
            if len(matches) != 1:
                outcome.issues.append(BoundaryIssue(
                    index, f"Electorate '{name}' {'is ambiguous' if matches else 'does not exist'}; "
                           "create it first or pass electorate_id.", properties))
                outcome.failed += 1
                continue
            electorate = matches[0]
        if dry_run:
            outcome.imported += 1
            continue
        boundary, _ = ElectorateBoundary.objects.update_or_create(
            electorate=electorate,
            defaults={"geojson": geometry, "properties": properties, "source_note": source_note[:300],
                      "verification_status": VerificationStatus.PENDING},
        )
        try:
            boundary.full_clean()
        except Exception as exc:  # model validation is reported, never raised
            outcome.issues.append(BoundaryIssue(index, f"Boundary rejected: {exc}", properties))
            outcome.failed += 1
            continue
        outcome.imported += 1
    return outcome
