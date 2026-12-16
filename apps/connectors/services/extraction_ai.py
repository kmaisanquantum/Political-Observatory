"""AI information extraction (Phase 5).

Extraction turns a landed :class:`FetchedRecord` into structured
:class:`ExtractedEntity` candidates for the ten requested entity classes. Two
engines are available:

* the configured LLM provider (``apps.intelligence.services.llm``), used only
  when one is configured and the connector opts in with ``config.use_llm``; and
* a deterministic rule-based extractor that always runs as a fallback.

Both preserve source attribution. The ``claim_basis`` field records whether a
candidate is a fact, an allegation, a reported claim or an analytical
interpretation, so nothing downstream can collapse them. Extraction never
creates domain records and never publishes: it only proposes.
"""
import json
import logging
import re

from apps.core.models import ClaimBasis, ConfidenceLevel, EvidenceType

from ..models import EntityType, ExtractedEntity

logger = logging.getLogger("pngpo.udc")

_ALLEGATION_CUES = ("alleged", "allegation", "accused", "accuses", "claims that", "suspected")
_REPORTED_CUES = ("reportedly", "according to", "sources said", "is reported", "media reported")
_ANALYSIS_CUES = ("analysts say", "observers say", "is expected", "likely to", "could signal")
_MONEY_RE = re.compile(r"\b(?:K|PGK|US\$|\$)\s?([\d][\d,\.]*)\s?(million|billion|m|bn)?\b", re.IGNORECASE)
_PERSON_RE = re.compile(r"\b((?:[A-Z][a-zA-Z'\-]+ ){1,3}[A-Z][a-zA-Z'\-]+)\s+(?:said|announced|told|confirmed|warned|urged|revealed)\b")
# A title must be followed by one to three capitalised name tokens; this stops the
# pattern swallowing the rest of a headline ("Minister calling for ...").
_MINISTER_RE = re.compile(
    r"\b((?:Prime Minister|Deputy Prime Minister|Member for|Minister)"
    r"(?:\s+(?:of|for|and|the))?"
    r"(?:\s+[A-Z][a-zA-Z'\-]+){1,3})\b"
)


def claim_basis_for(text):
    """Classify a text snippet's claim basis from explicit cue words."""
    lowered = (text or "").lower()
    if any(cue in lowered for cue in _ALLEGATION_CUES):
        return ClaimBasis.UNVERIFIED_CLAIM
    if any(cue in lowered for cue in _ANALYSIS_CUES):
        return ClaimBasis.ANALYTICAL_INFERENCE
    return ClaimBasis.REPORTED


def rule_based_entities(record, text):
    """Deterministic candidates. Every candidate is low confidence and unreviewed."""
    found = []
    basis = claim_basis_for(text)
    for match in _MONEY_RE.finditer(text or ""):
        amount_text = match.group(1).replace(",", "")
        scale = (match.group(2) or "").lower()
        multiplier = {"million": 10 ** 6, "m": 10 ** 6, "billion": 10 ** 9, "bn": 10 ** 9}.get(scale, 1)
        try:
            amount = str(int(float(amount_text) * multiplier))
        except ValueError:
            amount = amount_text
        found.append({
            "entity_type": EntityType.FINANCIAL,
            "name": match.group(0).strip()[:300],
            "payload": {"amount_text": match.group(0).strip(), "amount": amount, "currency": "PGK"},
            "claim_basis": basis, "confidence": ConfidenceLevel.LOW,
            "evidence_type": EvidenceType.FINANCIAL_RECORD,
        })
    for match in _PERSON_RE.finditer(text or ""):
        found.append({
            "entity_type": EntityType.POLITICIAN,
            "name": match.group(1).strip()[:300],
            "payload": {"mention": match.group(0).strip()},
            "claim_basis": basis, "confidence": ConfidenceLevel.LOW,
            "evidence_type": EvidenceType.MEDIA_REPORT,
        })
    for match in _MINISTER_RE.finditer(text or ""):
        found.append({
            "entity_type": EntityType.INSTITUTION,
            "name": match.group(0).strip()[:300],
            "payload": {"mention": match.group(0).strip()},
            "claim_basis": basis, "confidence": ConfidenceLevel.LOW,
            "evidence_type": EvidenceType.OFFICIAL_DOCUMENT,
        })
    return found


_LLM_PROMPT = (
    "You extract structured intelligence from a short public document. "
    "Return ONLY a JSON array. Each element: {\"entity_type\": one of "
    "[\"politician\",\"party\",\"constituency\",\"institution\",\"event\",\"decision\","
    "\"financial\",\"project\",\"movement\",\"relationship\"], \"name\": string, "
    "\"claim_basis\": one of [\"verified\",\"reported\",\"analytical_inference\",\"unverified_claim\"], "
    "\"confidence\": one of [\"high\",\"medium\",\"low\"], \"payload\": object}. "
    "Never assert guilt. If nothing is extractable, return []."
)


def llm_entities(text):
    """Ask the configured LLM for candidates. Returns [] when unavailable."""
    from apps.intelligence.services import llm

    if not llm.is_configured():
        return []
    try:
        reply = llm.chat([
            {"role": "system", "content": _LLM_PROMPT},
            {"role": "user", "content": (text or "")[:6000]},
        ], max_tokens=900)
        raw = reply.strip()
        if raw.startswith("```"):
            raw = raw.strip("`").split("\n", 1)[-1]
        data = json.loads(raw)
    except Exception as exc:  # never let the optional provider break extraction
        logger.info("LLM extraction unavailable or malformed: %s", exc)
        return []
    valid_types = set(EntityType.values)
    valid_basis = set(ClaimBasis.values)
    valid_conf = set(ConfidenceLevel.values)
    out = []
    for item in data if isinstance(data, list) else []:
        if not isinstance(item, dict) or item.get("entity_type") not in valid_types:
            continue
        out.append({
            "entity_type": item["entity_type"],
            "name": str(item.get("name", ""))[:300],
            "payload": item.get("payload") if isinstance(item.get("payload"), dict) else {},
            "claim_basis": item.get("claim_basis") if item.get("claim_basis") in valid_basis else ClaimBasis.REPORTED,
            "confidence": item.get("confidence") if item.get("confidence") in valid_conf else ConfidenceLevel.LOW,
            "evidence_type": EvidenceType.MEDIA_REPORT,
        })
    return out


def _persist(record, candidate):
    if not candidate.get("name"):
        return None
    entity, _ = ExtractedEntity.objects.get_or_create(
        fetched_record=record,
        entity_type=candidate["entity_type"],
        name=candidate["name"],
        defaults={
            "payload": candidate.get("payload") or {},
            "claim_basis": candidate.get("claim_basis", ClaimBasis.REPORTED),
            "evidence_type": candidate.get("evidence_type", EvidenceType.OTHER),
            "confidence": candidate.get("confidence", ConfidenceLevel.LOW),
        },
    )
    return entity


def extract_record(record):
    """Extract entities from one landed record. Idempotent. Returns the entities."""
    payload = record.raw or {}
    kind = payload.get("kind", "")
    text = " ".join(str(payload.get(key, "")) for key in ("title", "summary"))
    candidates = []
    if kind == "indicator":
        candidates.append({
            "entity_type": EntityType.INDICATOR,
            "name": payload.get("indicator_name") or payload.get("indicator_code", ""),
            "payload": payload,
            "claim_basis": ClaimBasis.VERIFIED, "confidence": ConfidenceLevel.HIGH,
            "evidence_type": EvidenceType.FINANCIAL_RECORD,
        })
    elif kind == "media":
        candidates.append({
            "entity_type": EntityType.MEDIA, "name": payload.get("title", "")[:300] or record.source_url,
            "payload": payload, "claim_basis": ClaimBasis.REPORTED, "confidence": ConfidenceLevel.MEDIUM,
            "evidence_type": EvidenceType.MEDIA_REPORT,
        })
        candidates.extend(rule_based_entities(record, text))
    elif kind == "document":
        candidates.append({
            "entity_type": EntityType.MEDIA, "name": payload.get("title", "")[:300] or payload.get("url", "")[:300],
            "payload": payload, "claim_basis": ClaimBasis.REPORTED, "confidence": ConfidenceLevel.LOW,
            "evidence_type": EvidenceType.OFFICIAL_DOCUMENT,
        })

    use_llm = bool((record.connector.config or {}).get("use_llm"))
    if use_llm and text.strip():
        candidates.extend(llm_entities(text))

    entities = [entity for entity in (_persist(record, candidate) for candidate in candidates) if entity]
    return entities
