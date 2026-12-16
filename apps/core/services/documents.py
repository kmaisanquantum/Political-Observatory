"""Document storage, duplicate detection, extraction and chunking."""
import hashlib
from pathlib import Path

from django.conf import settings
from django.db import transaction

from apps.core.models import Document, DocumentChunk, VerificationStatus

from .extraction import ExtractionError, extract_text

CHUNK_SIZE = 1200
CHUNK_OVERLAP = 150


class UploadRejected(Exception):
    pass


def sha256_of(data):
    return hashlib.sha256(data).hexdigest()


def find_duplicate(digest, exclude_pk=None):
    qs = Document.objects.filter(sha256=digest)
    if exclude_pk:
        qs = qs.exclude(pk=exclude_pk)
    return qs.order_by("created_at").first()


def validate_upload(filename, size):
    suffix = Path(filename).suffix.lower().lstrip(".")
    if suffix not in settings.DOCUMENT_ALLOWED_EXTENSIONS:
        raise UploadRejected(f".{suffix or 'unknown'} files are not accepted.")
    if size > settings.DOCUMENT_MAX_BYTES:
        raise UploadRejected(f"File is larger than the {settings.DOCUMENT_MAX_BYTES // (1024 * 1024)} MB limit.")
    if size == 0:
        raise UploadRejected("File is empty.")


def chunk_text(text, size=CHUNK_SIZE, overlap=CHUNK_OVERLAP):
    text = (text or "").strip()
    if not text:
        return []
    chunks = []
    start = 0
    while start < len(text):
        end = min(len(text), start + size)
        if end < len(text):
            boundary = text.rfind("\n", start + size // 2, end)
            if boundary != -1:
                end = boundary
        chunks.append((start, end, text[start:end].strip()))
        if end >= len(text):
            break
        start = max(end - overlap, start + 1)
    return [chunk for chunk in chunks if chunk[2]]


def store_document(*, uploaded_file, title, source=None, user=None, published_date=None, source_reference="",
                   is_public_evidence=False, extract=True):
    """Persist an uploaded file with duplicate detection. Returns (document, duplicate)."""
    data = uploaded_file.read()
    if hasattr(uploaded_file, "seek"):
        uploaded_file.seek(0)
    validate_upload(uploaded_file.name, len(data))
    digest = sha256_of(data)
    duplicate = find_duplicate(digest)
    document = Document(
        title=title or uploaded_file.name,
        original_filename=uploaded_file.name,
        mime_type=getattr(uploaded_file, "content_type", "") or "",
        size_bytes=len(data),
        sha256=digest,
        source=source,
        source_reference=source_reference,
        published_date=published_date,
        created_by=user if getattr(user, "is_authenticated", False) else None,
        duplicate_of=duplicate,
        is_public_evidence=is_public_evidence,
    )
    document.file.save(uploaded_file.name, uploaded_file, save=False)
    document.save()
    if extract:
        process_document(document)
    return document, duplicate


@transaction.atomic
def process_document(document):
    """Extract text and rebuild retrieval chunks. Records failures on the document."""
    try:
        with document.file.open("rb") as handle:
            data = handle.read()
        text, page_count = extract_text(data, document.original_filename or document.file.name)
    except ExtractionError as exc:
        document.extraction_status = Document.ExtractionStatus.FAILED
        document.extraction_error = str(exc)
        document.save(update_fields=["extraction_status", "extraction_error", "updated_at"])
        return document
    except Exception as exc:  # a corrupt file must not break the upload
        document.extraction_status = Document.ExtractionStatus.FAILED
        document.extraction_error = f"{type(exc).__name__}: {exc}"
        document.save(update_fields=["extraction_status", "extraction_error", "updated_at"])
        return document

    document.extracted_text = text
    document.page_count = page_count
    document.extraction_error = ""
    document.extraction_status = (Document.ExtractionStatus.EXTRACTED if text
                                  else Document.ExtractionStatus.EMPTY)
    document.save(update_fields=["extracted_text", "page_count", "extraction_error", "extraction_status",
                                 "updated_at"])
    rebuild_chunks(document)
    return document


def rebuild_chunks(document):
    document.chunks.all().delete()
    DocumentChunk.objects.bulk_create([
        DocumentChunk(document=document, index=index, text=text, char_start=start, char_end=end)
        for index, (start, end, text) in enumerate(chunk_text(document.extracted_text))
    ])


def approve_document(document, user, note=""):
    from django.utils import timezone

    document.review_status = Document.ReviewStatus.APPROVED
    document.reviewed_by = user
    document.reviewed_at = timezone.now()
    document.review_note = note
    if document.verification_status in (VerificationStatus.DRAFT, VerificationStatus.PENDING):
        document.verification_status = VerificationStatus.VERIFIED
        document.verified_by = user
        document.verified_at = document.reviewed_at
    document.save(update_fields=["review_status", "reviewed_by", "reviewed_at", "review_note",
                                 "verification_status", "verified_by", "verified_at", "updated_at"])
    return document


def reject_document(document, user, note=""):
    from django.utils import timezone

    document.review_status = Document.ReviewStatus.REJECTED
    document.reviewed_by = user
    document.reviewed_at = timezone.now()
    document.review_note = note
    document.save(update_fields=["review_status", "reviewed_by", "reviewed_at", "review_note", "updated_at"])
    return document
