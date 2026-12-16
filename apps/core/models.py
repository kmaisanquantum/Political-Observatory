from django.conf import settings
from django.db import models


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
    COURT = "court", "Court / legal"
    PROCUREMENT = "procurement", "Procurement / budget"
    RESEARCH = "research", "Research / NGO"
    MEDIA = "media", "Media"
    MANUAL = "manual", "Manual upload"


class Source(models.Model):
    """Registry of where intelligence comes from. Collection is manual/import-first."""
    name = models.CharField(max_length=200)
    url = models.URLField(blank=True)
    category = models.CharField(max_length=20, choices=SourceCategory.choices)
    collection_frequency = models.CharField(max_length=50, blank=True, help_text="e.g. daily, weekly, manual")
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
    verification_status = models.CharField(max_length=10, choices=VerificationStatus.choices,
                                           default=VerificationStatus.DRAFT, db_index=True)
    verified_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                    on_delete=models.SET_NULL, related_name="+")
    verified_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                   on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class AuditLog(models.Model):
    timestamp = models.DateTimeField(auto_now_add=True, db_index=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    action = models.CharField(max_length=10)  # create / update / delete
    model_label = models.CharField(max_length=100, db_index=True)
    object_id = models.CharField(max_length=64)
    object_repr = models.CharField(max_length=300)
    changes = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-timestamp"]
        indexes = [models.Index(fields=["model_label", "object_id"])]

    def __str__(self):
        return f"{self.timestamp:%Y-%m-%d %H:%M} {self.action} {self.model_label}#{self.object_id}"
