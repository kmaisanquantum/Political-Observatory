"""Media, risk and alerting models.

Media records store a link, a date and a short summary written by an analyst.
Full article text is never stored. Risk scores are weighted means of analyst
readings against configurable thresholds, and every alert keeps the readings
that triggered it.
"""
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.urls import reverse

from apps.core.models import EvidenceMixin, ProvenanceModel


class PublicStatement(ProvenanceModel, EvidenceMixin):
    speaker = models.ForeignKey("politics.Politician", null=True, blank=True, on_delete=models.SET_NULL,
                                related_name="public_statements")
    speaker_text = models.CharField(max_length=200, blank=True, help_text="Speaker when not a tracked politician.")
    date = models.DateField()
    venue = models.CharField(max_length=200, blank=True)
    topic = models.CharField(max_length=200, blank=True)
    paraphrase = models.TextField(help_text="Our own summary of what was said.")
    verbatim_quote = models.TextField(blank=True, max_length=600,
                                      help_text="A short quote only (max 600 characters), never a full transcript.")
    source_document = models.ForeignKey("core.Document", null=True, blank=True, on_delete=models.SET_NULL,
                                        related_name="statements")

    class Meta:
        ordering = ["-date"]

    def __str__(self):
        return f"{self.date}: {self.speaker or self.speaker_text or 'Statement'}"

    def clean(self):
        super().clean()
        if len(self.verbatim_quote or "") > 600:
            raise ValidationError({"verbatim_quote": "Keep quotes short; full transcripts are not stored."})


class NewsArticle(ProvenanceModel):
    """A media reference: headline, publication, link, date and a short note.

    Deliberately has no body field. The platform links to reporting; it does not
    republish it.
    """

    title = models.CharField(max_length=300)
    publication = models.CharField(max_length=200)
    url = models.URLField(unique=True)
    published_date = models.DateField(null=True, blank=True)
    summary = models.TextField(blank=True, help_text="A short note in our own words (max 500 characters).")
    topic = models.CharField(max_length=120, blank=True)
    related_politician = models.ForeignKey("politics.Politician", null=True, blank=True, on_delete=models.SET_NULL,
                                           related_name="news_articles")
    related_party = models.ForeignKey("politics.PoliticalParty", null=True, blank=True, on_delete=models.SET_NULL,
                                      related_name="news_articles")

    class Meta:
        ordering = ["-published_date", "-created_at"]

    def __str__(self):
        return f"{self.title} ({self.publication})"

    def clean(self):
        super().clean()
        if len(self.summary or "") > 500:
            raise ValidationError({"summary": "Summaries are capped at 500 characters; article text is not stored."})


class RiskIndicator(models.Model):
    """An analyst-configurable indicator used in a risk score."""

    key = models.SlugField(max_length=50, unique=True)
    label = models.CharField(max_length=120)
    description = models.TextField(blank=True)
    weight = models.PositiveSmallIntegerField(default=20, help_text="Relative weight (0-100).")
    is_active = models.BooleanField(default=True)
    sort_order = models.PositiveSmallIntegerField(default=0)
    higher_is_riskier = models.BooleanField(default=True, help_text="Uncheck if a high reading lowers risk.")

    class Meta:
        ordering = ["sort_order", "label"]

    def __str__(self):
        return f"{self.label} ({self.weight})"

    def clean(self):
        if not 0 <= self.weight <= 100:
            raise ValidationError("Weight must be between 0 and 100.")


class PoliticalRisk(ProvenanceModel, EvidenceMixin):
    class Category(models.TextChoices):
        POLITICAL = "political", "Political"
        ECONOMIC = "economic", "Economic"
        SOCIAL = "social", "Social"
        SECURITY = "security", "Security"
        INSTITUTIONAL = "institutional", "Institutional"
        OTHER = "other", "Other"

    name = models.CharField(max_length=200)
    category = models.CharField(max_length=20, choices=Category.choices, default=Category.POLITICAL)
    description = models.TextField(blank=True)
    term = models.ForeignKey("politics.ParliamentaryTerm", null=True, blank=True, on_delete=models.SET_NULL,
                             related_name="risks")
    thresholds = models.JSONField(default=dict, blank=True,
                                  help_text='Level thresholds, e.g. {"low": 0, "moderate": 40, "high": 65, "critical": 85}.')
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]
        verbose_name_plural = "political risks"

    def __str__(self):
        return self.name

    def get_absolute_url(self):
        return reverse("risk_detail", args=[self.pk])

    def effective_thresholds(self):
        merged = dict(settings.RISK_THRESHOLDS)
        merged.update({key: value for key, value in (self.thresholds or {}).items() if key in merged})
        return merged


class RiskIndicatorReading(models.Model):
    risk = models.ForeignKey(PoliticalRisk, on_delete=models.CASCADE, related_name="readings")
    indicator = models.ForeignKey(RiskIndicator, on_delete=models.PROTECT, related_name="readings")
    value = models.DecimalField(max_digits=5, decimal_places=2, help_text="0-100 analyst reading.")
    observed_date = models.DateField()
    evidence_reference = models.CharField(max_length=300, blank=True)
    source_url = models.URLField(blank=True)
    note = models.TextField(blank=True)

    class Meta:
        ordering = ["-observed_date"]
        constraints = [
            models.UniqueConstraint(fields=["risk", "indicator", "observed_date"],
                                    name="uniq_reading_per_risk_indicator_date"),
            models.CheckConstraint(condition=models.Q(value__gte=0) & models.Q(value__lte=100),
                                   name="risk_reading_0_100"),
        ]

    def __str__(self):
        return f"{self.risk} · {self.indicator} = {self.value}"


class IntelligenceAlert(ProvenanceModel):
    class Level(models.TextChoices):
        LOW = "low", "Low"
        MODERATE = "moderate", "Moderate"
        HIGH = "high", "High"
        CRITICAL = "critical", "Critical"
        INSUFFICIENT = "insufficient_data", "Insufficient data"

    risk = models.ForeignKey(PoliticalRisk, on_delete=models.CASCADE, related_name="alerts")
    level = models.CharField(max_length=20, choices=Level.choices)
    score = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    previous_level = models.CharField(max_length=20, blank=True)
    message = models.CharField(max_length=300)
    readings = models.JSONField(default=dict, blank=True)
    acknowledged_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                        related_name="acknowledged_alerts")
    acknowledged_at = models.DateTimeField(null=True, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.risk} · {self.get_level_display()}"
