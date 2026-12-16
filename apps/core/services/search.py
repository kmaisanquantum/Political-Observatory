"""Document search: PostgreSQL full-text first, portable fallback second.

Public search only returns documents an analyst has approved. Analysts may
search everything. Vector search is optional and only used when embeddings
exist; it is never required for the platform to work.
"""
import re

from django.conf import settings
from django.db import connection
from django.db.models import Q

from apps.core.models import Document, DocumentChunk, VerificationStatus

STOPWORDS = {
    "the", "and", "for", "what", "which", "who", "whom", "was", "were", "are", "did", "does", "about", "with",
    "that", "this", "from", "have", "has", "had", "into", "over", "under", "there", "their", "they", "them",
    "document", "documents", "say", "said", "tell", "please", "would", "could", "should", "any", "all",
}


def query_terms(query):
    """Split a natural-language question into searchable terms."""
    words = re.findall(r"[a-z0-9][a-z0-9'-]{2,}", (query or "").lower())
    terms = [word for word in words if word not in STOPWORDS]
    return terms or words


def _public_documents():
    return Document.objects.filter(
        review_status=Document.ReviewStatus.APPROVED,
        verification_status=VerificationStatus.VERIFIED,
    )


def _document_queryset(include_unapproved):
    return Document.objects.all() if include_unapproved else _public_documents()


def _postgres_search(queryset, query):
    from django.contrib.postgres.search import SearchQuery, SearchRank, SearchVector

    vector = SearchVector("title", weight="A") + SearchVector("extracted_text", weight="B")
    search_query = SearchQuery(query, search_type="websearch")
    return (queryset.annotate(rank=SearchRank(vector, search_query), search=vector)
            .filter(search=search_query).order_by("-rank"))


def _fallback_search(queryset, query):
    return queryset.filter(Q(title__icontains=query) | Q(extracted_text__icontains=query)).order_by("-created_at")


def search_documents(query, *, include_unapproved=False, limit=None):
    """Return documents matching the query, best first."""
    limit = limit or settings.SEARCH_MAX_RESULTS
    queryset = _document_queryset(include_unapproved)
    if connection.vendor == "postgresql":
        try:
            return list(_postgres_search(queryset, query)[:limit])
        except Exception:
            pass
    return list(_fallback_search(queryset, query)[:limit])


def search_chunks(query, *, include_unapproved=False, limit=8):
    """Return (chunk, document) pairs for retrieval, best first."""
    queryset = DocumentChunk.objects.select_related("document")
    if not include_unapproved:
        queryset = queryset.filter(document__in=_public_documents())
    if connection.vendor == "postgresql":
        try:
            from django.contrib.postgres.search import SearchQuery, SearchRank, SearchVector

            vector = SearchVector("text")
            search_query = SearchQuery(query, search_type="websearch")
            ranked = (queryset.annotate(rank=SearchRank(vector, search_query), search=vector)
                      .filter(search=search_query).order_by("-rank")[:limit])
            results = [(chunk, chunk.document) for chunk in ranked]
            if results:
                return results
        except Exception:
            pass
    terms = query_terms(query)
    if not terms:
        return []
    match = Q()
    for term in terms:
        match |= Q(text__icontains=term)
    chunks = list(queryset.filter(match))
    if not chunks:
        return []
    terms_lower = [term.lower() for term in terms]

    def score(chunk):
        text = chunk.text.lower()
        return sum(1 for term in terms_lower if term in text)

    chunks.sort(key=lambda chunk: (-score(chunk), chunk.document_id, chunk.index))
    return [(chunk, chunk.document) for chunk in chunks[:limit]]


def snippet(text, query, width=260):
    text = " ".join((text or "").split())
    if not text:
        return ""
    lowered = text.lower()
    needle = query.lower().strip()
    position = lowered.find(needle) if needle else -1
    if position == -1:
        return text[:width] + ("…" if len(text) > width else "")
    start = max(0, position - width // 3)
    end = min(len(text), start + width)
    return ("…" if start else "") + text[start:end] + ("…" if end < len(text) else "")
