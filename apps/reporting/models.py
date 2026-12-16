"""Reports generated from verified records.

A report stores its own executive summary, findings, sources, confidence and
publication date, so a reader can always see what a report rested on and when it
was produced. Reports are generated from data, never hand-written outcomes; a
kind with no data produces an explicit "insufficient data" finding.
"""
from django.conf import settings
from django.db import models
from django.urls import reverse

from apps.core.models import ConfidenceLevel, ProvenanceModel


class Report(ProvenanceModel):
    class Kind(models.TextChoices):
        WEEKLY_SITUATION = "weekly_situation", "Weekly Situation"
        POWER_INFLUENCE = "power_influence", "Power and Influence"
        GOVERNMENT_FORMATION = "government_formation", "Government Formation Forecast"
        PARTY_PERFORMANCE = "party_performance", "Party Performance"
        ELECTION_INTELLIGENCE = "election_intelligence", "Election Intelligence"
        CORRUPTION_ACCOUNTABILITY = "corruption_accountability", "Corruption and Accountability"
        PUBLIC_EXPENDITURE = "public_expenditure", "Public Expenditure"
        RISK_ASSESSMENT = "risk_assessment", "Risk Assessment"
        CUSTOM = "custom", "Custom Report"

    class Access(models.TextChoices):
        PUBLIC = "public", "Public"
        PREMIUM = "premium", "Premium subscribers"
        JOURNALIST = "journalist", "Journalists and analysts"

    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        PUBLISHED = "published", "Published"

    kind = models.CharField(max_length=40, choices=Kind.choices, default=Kind.WEEKLY_SITUATION)
    title = models.CharField(max_length=300)
    period_start = models.DateField(null=True, blank=True)
    period_end = models.DateField(null=True, blank=True)
    executive_summary = models.TextField(blank=True)
    findings = models.JSONField(default=list, blank=True,
                                help_text='List of {"heading", "body", "records": [{"label", "url"}]}.')
    sources = models.JSONField(default=list, blank=True, help_text='List of {"title", "url", "date"}.')
    confidence = models.CharField(max_length=10, choices=ConfidenceLevel.choices, default=ConfidenceLevel.LOW)
    confidence_note = models.CharField(max_length=300, blank=True)
    access_level = models.CharField(max_length=12, choices=Access.choices, default=Access.PUBLIC)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT)
    generated_at = models.DateTimeField(null=True, blank=True)
    published_at = models.DateTimeField(null=True, blank=True)
    parameters = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-published_at", "-generated_at", "-created_at"]

    def __str__(self):
        return f"{self.title} ({self.get_kind_display()})"

    def get_absolute_url(self):
        return reverse("report_detail", args=[self.pk])

    @property
    def is_public(self):
        return self.status == self.Status.PUBLISHED and self.access_level == self.Access.PUBLIC

    @property
    def publication_date(self):
        return self.published_at or self.generated_at or self.created_at

    def publish(self, user=None):
        from django.utils import timezone

        self.status = self.Status.PUBLISHED
        self.published_at = timezone.now()
        self.verification_status = settings.PUBLIC_VERIFICATION_STATUS
        self.verified_by = user if getattr(user, "is_authenticated", False) else None
        self.verified_at = self.published_at
        self.save(update_fields=["status", "published_at", "verification_status", "verified_by", "verified_at",
                                 "updated_at"])
        return self
