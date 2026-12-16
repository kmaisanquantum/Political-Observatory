from django.conf import settings
from django.contrib.contenttypes.fields import GenericForeignKey
from django.contrib.contenttypes.models import ContentType
from django.db import models

from .storage import PrivateMediaStorage


class VerificationStatus(models.TextChoices):
    DRAFT = "draft", "Draft"
    PENDING = "pending", "Pending review"
    VERIFIED = "verified", "Verified"
    REJECTED = "rejected", "Rejected"
    ARCHIVED = "archived", "Archived"


class SourceCategory(models.TextChoices):
    PARLIAMENT = "parliament", "PNG Parliament"
    ELECTORAL = "electoral", "Electoral Commission"
    PARTY = "party", "Political party publication"
    ACCOUNTABILITY = "accountability", "ICAC / Ombudsman / Auditor-General"
    GOVERNMENT = "government", "Government / departmental"
    TREASURY = "treasury", "Treasury / budget"
    STATISTICS = "statistics", "National statistical office"
    COURT = "court", "Court / legal"
    PROCUREMENT = "procurement", "Procurement / budget"
    RESEARCH = "research", "Research / NGO"
    OPEN_DATA = "open_data", "Open-data repository"
    MEDIA = "media", "Media"
    MANUAL = "manual", "Manual upload"


class ClaimBasis(models.TextChoices):
    """How strongly a claim is supported.

    Deliberately separate from VerificationStatus: a record can be verified as
    *accurately recorded* while the claim it records is only reported or an
    analytical inference.
    """

    VERIFIED = "verified", "Verified"
    REPORTED = "reported", "Reported"
    ANALYTICAL_INFERENCE = "analytical_inference", "Analytical inference"
    UNVERIFIED_CLAIM = "unverified_claim", "Unverified claim"


class EvidenceType(models.TextChoices):
    OFFICIAL_DOCUMENT = "official_document", "Official document"
    PARLIAMENTARY_RECORD = "parliamentary_record", "Parliamentary record"
    COURT_RECORD = "court_record", "Court record"
    FINANCIAL_RECORD = "financial_record", "Financial / procurement record"
    MEDIA_REPORT = "media_report", "Media report"
    INTERVIEW = "interview", "Interview / testimony"
    OBSERVATION = "observation", "Direct observation"
    ANALYTICAL = "analytical", "Analytical inference"
    OTHER = "other", "Other"


class ConfidenceLevel(models.TextChoices):
    HIGH = "high", "High"
    MEDIUM = "medium", "Medium"
    LOW = "low", "Low"


class Source(models.Model):
    """Registry of where intelligence comes from. Collection is manual/import-first."""

    name = models.CharField(max_length=200)
    url = models.URLField(blank=True)
    category = models.CharField(max_length=20, choices=SourceCategory.choices)
    collection_frequency = models.CharField(max_length=50, blank=True, help_text="e.g. daily, weekly, manual")
    robots_policy = models.TextField(
        blank=True,
        help_text="Robots/copyright note recorded by the analyst before automated collection.",
    )
    is_active = models.BooleanField(default=True)
    last_success_at = models.DateTimeField(null=True, blank=True)
    last_error = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class ProvenanceModel(models.Model):
    """Abstract base: every important record carries provenance and verification state."""

    source = models.ForeignKey(Source, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    source_reference = models.CharField(max_length=500, blank=True, help_text="Page, document, case no., URL")
    verification_status = models.CharField(
        max_length=10, choices=VerificationStatus.choices, default=VerificationStatus.DRAFT, db_index=True
    )
    verified_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    verified_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True

    @property
    def is_public(self):
        return self.verification_status == VerificationStatus.VERIFIED


class EvidenceMixin(models.Model):
    """Abstract base for links and claims that must cite documentary evidence."""

    claim_basis = models.CharField(max_length=24, choices=ClaimBasis.choices, default=ClaimBasis.UNVERIFIED_CLAIM)
    evidence_type = models.CharField(max_length=24, choices=EvidenceType.choices, default=EvidenceType.OTHER)
    evidence_reference = models.CharField(
        max_length=500, blank=True,
        help_text="Document title, page, case or contract number that supports this record.",
    )
    source_url = models.URLField(blank=True)
    evidence_document = models.ForeignKey(
        "core.Document", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    confidence = models.CharField(max_length=10, choices=ConfidenceLevel.choices, default=ConfidenceLevel.LOW)

    class Meta:
        abstract = True

    @property
    def has_evidence(self):
        return bool((self.evidence_reference or "").strip() or self.evidence_document_id or (self.source_url or "").strip())


class Document(ProvenanceModel):
    """A stored evidence document. The file is private and never served directly."""

    class ExtractionStatus(models.TextChoices):
        PENDING = "pending", "Pending extraction"
        EXTRACTED = "extracted", "Text extracted"
        FAILED = "failed", "Extraction failed"
        EMPTY = "empty", "No extractable text"

    class ReviewStatus(models.TextChoices):
        PENDING = "pending", "Pending analyst review"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"

    title = models.CharField(max_length=300)
    file = models.FileField(upload_to="documents/%Y/%m/", storage=PrivateMediaStorage(), max_length=500)
    original_filename = models.CharField(max_length=300, blank=True)
    mime_type = models.CharField(max_length=120, blank=True)
    size_bytes = models.PositiveBigIntegerField(default=0)
    sha256 = models.CharField(max_length=64, blank=True, db_index=True)
    published_date = models.DateField(null=True, blank=True)
    document_date_note = models.CharField(max_length=200, blank=True)
    extracted_text = models.TextField(blank=True)
    extraction_status = models.CharField(
        max_length=10, choices=ExtractionStatus.choices, default=ExtractionStatus.PENDING
    )
    extraction_error = models.TextField(blank=True)
    page_count = models.PositiveIntegerField(null=True, blank=True)
    review_status = models.CharField(max_length=10, choices=ReviewStatus.choices, default=ReviewStatus.PENDING)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    review_note = models.TextField(blank=True)
    duplicate_of = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.SET_NULL, related_name="duplicates"
    )
    is_public_evidence = models.BooleanField(
        default=False, help_text="Allow any signed-in user to download. Otherwise analysts only."
    )

    audit_skip_fields = {"extracted_text"}

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.title


class DocumentChunk(models.Model):
    """Retrieval unit for search and RAG. Embeddings are optional (JSON, DB-agnostic)."""

    document = models.ForeignKey(Document, on_delete=models.CASCADE, related_name="chunks")
    index = models.PositiveIntegerField(default=0)
    text = models.TextField()
    char_start = models.PositiveIntegerField(default=0)
    char_end = models.PositiveIntegerField(default=0)
    embedding = models.JSONField(null=True, blank=True)
    embedding_model = models.CharField(max_length=120, blank=True)

    class Meta:
        ordering = ["document", "index"]
        constraints = [models.UniqueConstraint(fields=["document", "index"], name="uniq_chunk_doc_index")]

    def __str__(self):
        return f"{self.document_id}#{self.index}"


class Correction(ProvenanceModel):
    """A correction request or applied correction against any published record."""

    class Status(models.TextChoices):
        OPEN = "open", "Open"
        ACCEPTED = "accepted", "Accepted and applied"
        REJECTED = "rejected", "Rejected"
        WITHDRAWN = "withdrawn", "Withdrawn"

    content_type = models.ForeignKey(ContentType, on_delete=models.CASCADE, related_name="+")
    object_id = models.PositiveBigIntegerField()
    record = GenericForeignKey("content_type", "object_id")
    summary = models.CharField(max_length=300)
    detail = models.TextField(help_text="What is wrong and what the correct position is.")
    requested_by_name = models.CharField(max_length=200, blank=True)
    requested_by_email = models.EmailField(blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.OPEN)
    resolution_note = models.TextField(blank=True)
    resolved_at = models.DateTimeField(null=True, blank=True)
    is_published = models.BooleanField(default=False, help_text="Show the accepted correction on the public record.")

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.summary


class RightOfReply(ProvenanceModel):
    """A right-of-reply submission attached to a record, with its publication state."""

    class Status(models.TextChoices):
        RECEIVED = "received", "Received"
        PUBLISHED = "published", "Published"
        DECLINED = "declined", "Declined"

    content_type = models.ForeignKey(ContentType, on_delete=models.CASCADE, related_name="+")
    object_id = models.PositiveBigIntegerField()
    record = GenericForeignKey("content_type", "object_id")
    respondent_name = models.CharField(max_length=200)
    respondent_role = models.CharField(max_length=200, blank=True)
    contact_email = models.EmailField(blank=True)
    response_text = models.TextField()
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.RECEIVED)
    published_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name_plural = "rights of reply"

    def __str__(self):
        return f"Reply from {self.respondent_name}"


class AnalystNote(models.Model):
    """Internal note. Never exposed to public users or public APIs."""

    content_type = models.ForeignKey(ContentType, on_delete=models.CASCADE, related_name="+")
    object_id = models.PositiveBigIntegerField()
    record = GenericForeignKey("content_type", "object_id")
    body = models.TextField()
    author = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    pinned = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-pinned", "-created_at"]

    def __str__(self):
        return f"Note on {self.content_type.model}#{self.object_id}"


class AuditLog(models.Model):
    timestamp = models.DateTimeField(auto_now_add=True, db_index=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    action = models.CharField(max_length=10)  # create / update / delete / view / download
    model_label = models.CharField(max_length=100, db_index=True)
    object_id = models.CharField(max_length=64)
    object_repr = models.CharField(max_length=300)
    changes = models.JSONField(default=dict, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)

    class Meta:
        ordering = ["-timestamp"]
        indexes = [models.Index(fields=["model_label", "object_id"])]

    def __str__(self):
        return f"{self.timestamp:%Y-%m-%d %H:%M} {self.action} {self.model_label}#{self.object_id}"


def record_event(action, obj, *, user=None, changes=None, ip_address=None):
    """Write a non-model-change audit event (views, downloads, exports)."""
    return AuditLog.objects.create(
        user=user if getattr(user, "is_authenticated", False) else None,
        action=action,
        model_label=obj._meta.label,
        object_id=str(obj.pk),
        object_repr=str(obj)[:300],
        changes=changes or {},
        ip_address=ip_address,
    )
