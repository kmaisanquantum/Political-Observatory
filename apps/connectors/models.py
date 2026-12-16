"""Universal Data Connector (UDC) models.

The connector layer is deliberately split from the domain models in
``politics`` / ``accountability`` / ``intelligence``:

* ``Connector``            — a reusable, configuration-driven recipe bound to a
                             :class:`apps.core.models.Source`.
* ``SyncCursor``           — incremental-sync state (ETag, Last-Modified, page,
                             last published date) per connector and stream.
* ``SyncRun``              — one synchronisation attempt, with counters, error
                             text and retry state (the sync-history / failed-job
                             record).
* ``FetchedRecord``        — the landing zone: one raw item per source item,
                             with content hashing for duplicate and change
                             detection.
* ``ExtractedEntity``      — a structured candidate produced by AI/rule-based
                             extraction, awaiting review and mapping into a
                             domain model.
* ``MappingProfile``       — a reusable target-model field mapping for one
                             connector.
* ``EconomicIndicator``    — an open-data time series point. There is no
                             equivalent domain model, so this is the one new
                             typed table; it still carries full provenance via
                             ``ProvenanceModel``.

Nothing here publishes automatically: every imported item stays in the landing
zone until an analyst reviews it, matching the platform's evidence rules.
"""
from django.conf import settings
from django.contrib.contenttypes.fields import GenericForeignKey
from django.contrib.contenttypes.models import ContentType
from django.db import models

from apps.core.models import ClaimBasis, ConfidenceLevel, EvidenceType, ProvenanceModel


class ConnectorType(models.TextChoices):
    REST_API = "rest_api", "REST API"
    OPEN_DATA = "open_data", "Open-data repository"
    RSS_ATOM = "rss_atom", "RSS / Atom feed"
    JSON = "json", "JSON document"
    XML = "xml", "XML document"
    CSV = "csv", "CSV dataset"
    EXCEL = "excel", "Excel dataset"
    PDF = "pdf", "Public PDF publication"
    SITEMAP = "sitemap", "Sitemap / publication index"
    WEBSITE = "website", "Public website extraction"


class ScheduleFrequency(models.TextChoices):
    MANUAL = "manual", "Manual only"
    HOURLY = "hourly", "Hourly"
    DAILY = "daily", "Daily"
    WEEKLY = "weekly", "Weekly"
    MONTHLY = "monthly", "Monthly"


class RunTrigger(models.TextChoices):
    MANUAL = "manual", "Manual"
    SCHEDULE = "schedule", "Scheduled"
    CLI = "cli", "Command line"
    BACKFILL = "backfill", "Historical import"


class RunStatus(models.TextChoices):
    PENDING = "pending", "Pending"
    RUNNING = "running", "Running"
    COMPLETED = "completed", "Completed"
    PARTIAL = "partial", "Completed with errors"
    FAILED = "failed", "Failed"
    BLOCKED = "blocked", "Blocked by source"


class ChangeStatus(models.TextChoices):
    NEW = "new", "New"
    UNCHANGED = "unchanged", "Unchanged"
    CHANGED = "changed", "Changed"


class ProcessingStatus(models.TextChoices):
    PENDING = "pending", "Pending extraction"
    EXTRACTED = "extracted", "Extracted"
    MAPPED = "mapped", "Mapped to records"
    SKIPPED = "skipped", "Skipped"
    FAILED = "failed", "Failed"


class EntityType(models.TextChoices):
    POLITICIAN = "politician", "Politician / MP"
    PARTY = "party", "Political party"
    CONSTITUENCY = "constituency", "Constituency / electorate"
    INSTITUTION = "institution", "Government institution"
    EVENT = "event", "Political event"
    DECISION = "decision", "Parliamentary decision"
    FINANCIAL = "financial", "Financial information"
    PROJECT = "project", "Government project"
    MOVEMENT = "movement", "Party movement"
    RELATIONSHIP = "relationship", "Political relationship"
    MEDIA = "media", "Media reference"
    INDICATOR = "indicator", "Economic indicator"


class MatchStatus(models.TextChoices):
    UNMATCHED = "unmatched", "Unmatched"
    AUTO_MATCHED = "auto_matched", "Auto-matched"
    NEEDS_REVIEW = "needs_review", "Needs review"
    MAPPED = "mapped", "Mapped into a record"
    REJECTED = "rejected", "Rejected"


class Connector(models.Model):
    """A configuration-driven ingestion recipe for one source."""

    source = models.ForeignKey("core.Source", on_delete=models.CASCADE, related_name="connectors")
    name = models.CharField(max_length=200)
    connector_type = models.CharField(max_length=20, choices=ConnectorType.choices)
    config = models.JSONField(
        default=dict, blank=True,
        help_text="Endpoint URL, query params, parser and field mappings. Never stores a secret.",
    )
    auth_env_var = models.CharField(
        max_length=80, blank=True,
        help_text="Name of the environment variable that holds the credential. The secret itself is never stored.",
    )
    schedule_frequency = models.CharField(
        max_length=12, choices=ScheduleFrequency.choices, default=ScheduleFrequency.MANUAL,
    )
    is_active = models.BooleanField(default=True)
    respect_robots = models.BooleanField(default=True, help_text="Enforce robots.txt before any fetch.")
    max_records_per_run = models.PositiveIntegerField(default=200)
    last_run_at = models.DateTimeField(null=True, blank=True)
    last_status = models.CharField(max_length=12, choices=RunStatus.choices, blank=True)
    last_error = models.TextField(blank=True)
    consecutive_failures = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["source__name", "name"]
        constraints = [models.UniqueConstraint(fields=["source", "name"], name="uniq_connector_per_source_name")]

    def __str__(self):
        return f"{self.name} ({self.get_connector_type_display()})"

    @property
    def endpoint(self):
        return (self.config or {}).get("url", "")

    @property
    def is_healthy(self):
        return self.is_active and self.consecutive_failures < 3


class SyncCursor(models.Model):
    """Incremental state for a connector stream (one per connector by default)."""

    connector = models.ForeignKey(Connector, on_delete=models.CASCADE, related_name="cursors")
    stream = models.CharField(max_length=80, default="default")
    value = models.JSONField(default=dict, blank=True,
                             help_text="ETag, Last-Modified, page number or last published date.")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["connector", "stream"], name="uniq_cursor_per_stream")]

    def __str__(self):
        return f"Cursor {self.connector_id}/{self.stream}"


class SyncRun(models.Model):
    """One synchronisation attempt: the sync-history and failed-job record."""

    connector = models.ForeignKey(Connector, on_delete=models.CASCADE, related_name="runs")
    trigger = models.CharField(max_length=10, choices=RunTrigger.choices, default=RunTrigger.MANUAL)
    status = models.CharField(max_length=10, choices=RunStatus.choices, default=RunStatus.PENDING)
    is_dry_run = models.BooleanField(default=False)
    attempt = models.PositiveSmallIntegerField(default=1)
    started_at = models.DateTimeField()
    finished_at = models.DateTimeField(null=True, blank=True)
    records_fetched = models.PositiveIntegerField(default=0)
    records_created = models.PositiveIntegerField(default=0)
    records_updated = models.PositiveIntegerField(default=0)
    records_unchanged = models.PositiveIntegerField(default=0)
    records_failed = models.PositiveIntegerField(default=0)
    bytes_fetched = models.PositiveBigIntegerField(default=0)
    cursor_before = models.JSONField(default=dict, blank=True)
    cursor_after = models.JSONField(default=dict, blank=True)
    summary = models.TextField(blank=True)
    error = models.TextField(blank=True)
    next_retry_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
    )

    class Meta:
        ordering = ["-started_at"]
        indexes = [models.Index(fields=["connector", "status"])]

    def __str__(self):
        return f"Run {self.pk} {self.connector_id} {self.status}"

    @property
    def duration_seconds(self):
        if self.finished_at and self.started_at:
            return (self.finished_at - self.started_at).total_seconds()
        return None

    @property
    def can_retry(self):
        return self.status in {RunStatus.FAILED, RunStatus.PARTIAL}


class FetchedRecord(models.Model):
    """The landing zone: one raw source item, hashed for dedup and change detection."""

    connector = models.ForeignKey(Connector, on_delete=models.CASCADE, related_name="records")
    sync_run = models.ForeignKey(SyncRun, null=True, blank=True, on_delete=models.SET_NULL, related_name="records")
    external_id = models.CharField(max_length=300, blank=True)
    content_hash = models.CharField(max_length=64, db_index=True)
    source_url = models.URLField(max_length=1000, blank=True)
    published_date = models.DateField(null=True, blank=True)
    title = models.CharField(max_length=400, blank=True)
    raw = models.JSONField(default=dict, blank=True)
    change_status = models.CharField(max_length=10, choices=ChangeStatus.choices, default=ChangeStatus.NEW)
    processing_status = models.CharField(
        max_length=10, choices=ProcessingStatus.choices, default=ProcessingStatus.PENDING)
    extraction_error = models.TextField(blank=True)
    first_seen_at = models.DateTimeField(auto_now_add=True)
    last_seen_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-first_seen_at"]
        constraints = [
            models.UniqueConstraint(fields=["connector", "external_id"], condition=~models.Q(external_id=""),
                                    name="uniq_external_id_per_connector"),
        ]
        indexes = [models.Index(fields=["connector", "content_hash"])]

    def __str__(self):
        return self.title or self.external_id or f"record {self.pk}"


class ExtractedEntity(models.Model):
    """A structured candidate produced by extraction, pending review + mapping.

    ``claim_basis`` preserves the platform's fact / allegation / reported /
    interpretation separation; ``confidence`` records extraction certainty.
    """

    fetched_record = models.ForeignKey(FetchedRecord, on_delete=models.CASCADE, related_name="entities")
    entity_type = models.CharField(max_length=16, choices=EntityType.choices)
    name = models.CharField(max_length=300)
    payload = models.JSONField(default=dict, blank=True)
    claim_basis = models.CharField(max_length=24, choices=ClaimBasis.choices, default=ClaimBasis.REPORTED)
    evidence_type = models.CharField(max_length=24, choices=EvidenceType.choices, default=EvidenceType.OTHER)
    confidence = models.CharField(max_length=10, choices=ConfidenceLevel.choices, default=ConfidenceLevel.LOW)
    match_status = models.CharField(max_length=12, choices=MatchStatus.choices, default=MatchStatus.UNMATCHED)
    matched_content_type = models.ForeignKey(ContentType, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    matched_object_id = models.PositiveBigIntegerField(null=True, blank=True)
    matched_object = GenericForeignKey("matched_content_type", "matched_object_id")
    matched_url = models.URLField(max_length=1000, blank=True)
    review_note = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["entity_type", "match_status"])]

    def __str__(self):
        return f"{self.get_entity_type_display()}: {self.name}"

    @property
    def provenance(self):
        record = self.fetched_record
        return {
            "source": record.connector.source if record.connector_id else None,
            "source_url": record.source_url,
            "published_date": record.published_date,
            "collected_at": record.first_seen_at,
        }


class MappingProfile(models.Model):
    """A reusable target-model mapping for one connector's extracted entities."""

    connector = models.ForeignKey(Connector, on_delete=models.CASCADE, related_name="mappings")
    entity_type = models.CharField(max_length=16, choices=EntityType.choices)
    target_model = models.CharField(max_length=80, help_text="e.g. intelligence.NewsArticle")
    field_map = models.JSONField(default=dict, blank=True, help_text="target_field -> source path in the entity payload.")
    match_keys = models.JSONField(default=list, blank=True, help_text="Fields used to detect an existing record.")
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["connector", "entity_type"]
        constraints = [models.UniqueConstraint(fields=["connector", "entity_type"], name="uniq_mapping_per_type")]

    def __str__(self):
        return f"{self.connector} → {self.target_model}"


class EconomicIndicator(ProvenanceModel):
    """An open-data time series point (World Bank / IMF / UN).

    Kept separate from political entities because it is a different kind of
    fact, but it still carries ``ProvenanceModel`` so the source URL, collection
    date and verification state travel with every point.
    """

    provider = models.CharField(max_length=80)
    indicator_code = models.CharField(max_length=80)
    indicator_name = models.CharField(max_length=300)
    country_code = models.CharField(max_length=8, default="PNG")
    country_name = models.CharField(max_length=120, blank=True)
    period = models.CharField(max_length=20, help_text="Year or period exactly as published.")
    value = models.DecimalField(max_digits=30, decimal_places=6, null=True, blank=True)
    unit = models.CharField(max_length=80, blank=True)

    class Meta:
        ordering = ["provider", "indicator_code", "-period"]
        verbose_name_plural = "economic indicators"
        constraints = [models.UniqueConstraint(
            fields=["provider", "indicator_code", "country_code", "period"],
            name="uniq_indicator_point",
        )]

    def __str__(self):
        return f"{self.indicator_code} {self.country_code} {self.period}: {self.value}"
