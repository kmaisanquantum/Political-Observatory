"""Mapping landed + extracted data into the platform's existing modules (Phase 6).

Nothing here invents a parallel schema. Open-data indicator points and downloaded
publications are the only new typed stores; everything else lands in the modules
that already exist:

* news items → :class:`apps.intelligence.models.NewsArticle`
* publication links → :class:`apps.core.models.Document` (private, pending review)
* economic points → :class:`apps.connectors.models.EconomicIndicator`
* people / parties / electorates / institutions → matched against existing
  records; an unmatched candidate is flagged for analyst review, never created
  automatically (that would fabricate a record).

Every created record keeps its source URL, publication date and collection date,
and starts as a draft so it is invisible on the public site until verified.
"""
import logging
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path
from urllib.parse import urlparse

from django.utils import timezone

from apps.core.models import ClaimBasis, Document, SourceCategory, VerificationStatus
from apps.core.services.documents import UploadRejected, store_document

from .extraction_ai import extract_record
from .http import FetchError, HttpClient
from ..models import EconomicIndicator, ExtractedEntity, FetchedRecord, MatchStatus, ProcessingStatus

logger = logging.getLogger("pngpo.udc")

SUMMARY_LIMIT = 500
ALLOWED_DOC_EXTENSIONS = {"pdf", "docx", "txt", "md", "csv", "xlsx", "html", "htm", "json"}


def _decimal(value):
    if value in (None, ""):
        return None
    try:
        return Decimal(str(value)).quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)
    except (InvalidOperation, ValueError, TypeError):
        return None


def _link(entity, obj, status=MatchStatus.MAPPED):
    from django.contrib.contenttypes.models import ContentType

    entity.matched_content_type = ContentType.objects.get_for_model(obj)
    entity.matched_object_id = obj.pk
    entity.match_status = status
    entity.save(update_fields=["matched_content_type", "matched_object_id", "match_status", "updated_at"])


def map_indicator(entity):
    payload = entity.payload or {}
    point, created = EconomicIndicator.objects.update_or_create(
        provider=payload.get("provider", ""), indicator_code=payload.get("indicator_code", ""),
        country_code=payload.get("country_code", "PNG"), period=payload.get("period", ""),
        defaults={
            "indicator_name": payload.get("indicator_name", "")[:300],
            "country_name": payload.get("country_name", "")[:120],
            "value": _decimal(payload.get("value")),
            "unit": payload.get("unit", "")[:80],
            "source": entity.fetched_record.connector.source,
            "source_reference": entity.fetched_record.source_url,
            "verification_status": VerificationStatus.DRAFT,
        },
    )
    _link(entity, point)
    return point, created


def map_media(entity):
    """A news reference → NewsArticle; a publication link → a private Document."""
    payload = entity.payload or {}
    record = entity.fetched_record
    if payload.get("kind") == "document":
        return _map_document(entity, payload, record)
    url = (payload.get("url") or record.source_url or "").strip()
    title = (payload.get("title") or entity.name or "").strip()
    if not url or not title:
        entity.match_status = MatchStatus.NEEDS_REVIEW
        entity.save(update_fields=["match_status", "updated_at"])
        return None, False
    from apps.intelligence.models import NewsArticle

    summary = (payload.get("summary") or "")[:SUMMARY_LIMIT]
    article, created = NewsArticle.objects.get_or_create(
        url=url, defaults={
            "title": title[:300], "publication": (payload.get("publication") or "")[:200] or "Unknown",
            "published_date": record.published_date, "summary": summary,
            "source": record.connector.source, "source_reference": url,
            "verification_status": VerificationStatus.DRAFT,
        },
    )
    _link(entity, article)
    return article, created


def _map_document(entity, payload, record):
    url = (payload.get("url") or record.source_url or "").strip()
    if not url.startswith("http"):
        entity.match_status = MatchStatus.NEEDS_REVIEW
        entity.save(update_fields=["match_status", "updated_at"])
        return None, False
    existing = Document.objects.filter(source_reference=url).first()
    if existing is not None:
        _link(entity, existing)
        return existing, False
    connector = record.connector
    suffix = Path(urlparse(url).path).suffix.lower().lstrip(".") or "html"
    if suffix not in ALLOWED_DOC_EXTENSIONS:
        entity.match_status = MatchStatus.NEEDS_REVIEW
        entity.review_note = f"Unsupported document type '.{suffix}'; needs analyst handling."
        entity.save(update_fields=["match_status", "review_note", "updated_at"])
        return None, False
    client = HttpClient(respect_robots=connector.respect_robots, auth_env_var=connector.auth_env_var)
    try:
        response = client.fetch(url)
    except FetchError as exc:
        entity.match_status = MatchStatus.UNMATCHED
        entity.review_note = f"Download failed: {exc}"
        entity.save(update_fields=["match_status", "review_note", "updated_at"])
        return None, False
    from django.core.files.base import ContentFile

    name = Path(urlparse(url).path).name or "publication"
    if not Path(name).suffix:
        name = f"{name}.{suffix}"
    upload = ContentFile(response.content, name=name)
    try:
        document, _duplicate = store_document(
            uploaded_file=upload, title=(payload.get("title") or name)[:300],
            source=connector.source, published_date=record.published_date, source_reference=url,
        )
    except UploadRejected as exc:
        entity.match_status = MatchStatus.NEEDS_REVIEW
        entity.review_note = f"Rejected: {exc}"
        entity.save(update_fields=["match_status", "review_note", "updated_at"])
        return None, False
    _link(entity, document)
    return document, True


def _match_existing(entity):
    """Match a person/party/electorate/institution against existing records by name."""
    from apps.accountability.models import GovernmentDepartment
    from apps.politics.models import Electorate, PoliticalParty, Politician

    model = {
        "politician": Politician, "party": PoliticalParty,
        "constituency": Electorate, "institution": GovernmentDepartment,
    }.get(entity.entity_type)
    if model is None:
        entity.match_status = MatchStatus.NEEDS_REVIEW
        entity.save(update_fields=["match_status", "updated_at"])
        return None
    field = "full_name" if entity.entity_type == "politician" else "name"
    matches = list(model.objects.filter(**{f"{field}__iexact": entity.name.strip()}))
    if len(matches) == 1:
        _link(entity, matches[0])
        return matches[0]
    entity.match_status = MatchStatus.NEEDS_REVIEW
    entity.review_note = (f"{len(matches)} candidate match(es) found; confirm before linking."
                          if matches else "No existing record; create it manually if the source supports it.")
    entity.save(update_fields=["match_status", "review_note", "updated_at"])
    return None


def map_entity(entity):
    if entity.match_status == MatchStatus.MAPPED:
        return entity.matched_object
    if entity.entity_type == "indicator":
        obj, _ = map_indicator(entity)
        return obj
    if entity.entity_type == "media":
        obj, _ = map_media(entity)
        return obj
    return _match_existing(entity)


def process_record(record):
    """Extract and map one landed record. Returns a small result dict."""
    entities = extract_record(record)
    mapped = 0
    for entity in entities:
        try:
            if map_entity(entity) is not None:
                entity.refresh_from_db(fields=["match_status"])
                if entity.match_status == MatchStatus.MAPPED:
                    mapped += 1
        except Exception as exc:  # one entity must not break the batch
            logger.warning("Mapping failed for entity %s: %s", entity.pk, exc)
            entity.match_status = MatchStatus.UNMATCHED
            entity.review_note = f"Mapping error: {exc}"
            entity.save(update_fields=["match_status", "review_note", "updated_at"])
    if mapped:
        record.processing_status = ProcessingStatus.MAPPED
    elif entities:
        record.processing_status = ProcessingStatus.EXTRACTED
    else:
        record.processing_status = ProcessingStatus.SKIPPED
    record.extraction_error = ""
    record.save(update_fields=["processing_status", "extraction_error", "last_seen_at"])
    return {"record": record, "entities": len(entities), "mapped": mapped}


def process_pending(connector=None, limit=100):
    """Process landed records that still need extraction/mapping."""
    records = FetchedRecord.objects.filter(
        processing_status__in=[ProcessingStatus.PENDING, ProcessingStatus.EXTRACTED, ProcessingStatus.FAILED],
    ).select_related("connector", "connector__source")
    if connector is not None:
        records = records.filter(connector=connector)
    total = {"records": 0, "entities": 0, "mapped": 0}
    for record in records.order_by("first_seen_at")[:limit]:
        try:
            result = process_record(record)
        except Exception as exc:
            record.processing_status = ProcessingStatus.FAILED
            record.extraction_error = f"{type(exc).__name__}: {exc}"
            record.save(update_fields=["processing_status", "extraction_error"])
            continue
        total["records"] += 1
        total["entities"] += result["entities"]
        total["mapped"] += result["mapped"]
    return total
