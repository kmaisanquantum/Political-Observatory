from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Q

from apps.core.models import ProvenanceModel


class Province(models.Model):
    name = models.CharField(max_length=100, unique=True)
    code = models.CharField(max_length=10, blank=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class Electorate(ProvenanceModel):
    class Type(models.TextChoices):
        OPEN = "open", "Open"
        PROVINCIAL = "provincial", "Provincial"

    name = models.CharField(max_length=150)
    province = models.ForeignKey(Province, on_delete=models.PROTECT, related_name="electorates")
    electorate_type = models.CharField(max_length=12, choices=Type.choices, default=Type.OPEN)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["province__name", "name"]
        constraints = [models.UniqueConstraint(fields=["name", "province"], name="uniq_electorate_name_province")]

    def __str__(self):
        return f"{self.name} ({self.province})"


class PoliticalParty(ProvenanceModel):
    class Registration(models.TextChoices):
        REGISTERED = "registered", "Registered"
        DEREGISTERED = "deregistered", "Deregistered"
        MERGED = "merged", "Merged"
        UNKNOWN = "unknown", "Unknown"

    name = models.CharField(max_length=200, unique=True)
    abbreviation = models.CharField(max_length=20, blank=True)
    registration_status = models.CharField(max_length=14, choices=Registration.choices, default=Registration.UNKNOWN)
    registered_on = models.DateField(null=True, blank=True)
    description = models.TextField(blank=True)
    analyst_notes = models.TextField(blank=True, help_text="Internal. Never shown to public users.")

    class Meta:
        ordering = ["name"]
        verbose_name_plural = "political parties"

    def __str__(self):
        return self.name


class Politician(ProvenanceModel):
    full_name = models.CharField(max_length=200, db_index=True)
    photo = models.ImageField(upload_to="politicians/", blank=True)
    biography = models.TextField(blank=True)
    analyst_notes = models.TextField(blank=True, help_text="Internal. Never shown to public users.")

    class Meta:
        ordering = ["full_name"]

    def __str__(self):
        return self.full_name


class _DatedMixin(models.Model):
    start_date = models.DateField(null=True, blank=True)
    end_date = models.DateField(null=True, blank=True)

    class Meta:
        abstract = True

    def clean(self):
        if self.start_date and self.end_date and self.end_date < self.start_date:
            raise ValidationError("End date cannot be before start date.")


class PartyMembership(ProvenanceModel, _DatedMixin):
    """Historical party affiliation. Never overwritten: a switch ends one row and starts another.
    party=None means an independent period."""
    politician = models.ForeignKey(Politician, on_delete=models.CASCADE, related_name="party_memberships")
    party = models.ForeignKey(PoliticalParty, null=True, blank=True, on_delete=models.PROTECT,
                              related_name="memberships")

    class Meta:
        ordering = ["politician", "-start_date"]
        constraints = [models.CheckConstraint(
            condition=Q(end_date__isnull=True) | Q(start_date__isnull=True) | Q(end_date__gte=F("start_date")),
            name="partymembership_end_after_start")]

    def __str__(self):
        return f"{self.politician} - {self.party or 'Independent'}"


class ParliamentaryTerm(ProvenanceModel, _DatedMixin):
    label = models.CharField(max_length=100, unique=True, help_text="e.g. 11th Parliament")
    total_seats = models.PositiveIntegerField(null=True, blank=True, help_text="Configurable; from verified data")
    is_current = models.BooleanField(default=False)

    class Meta:
        ordering = ["-start_date"]
        constraints = [models.CheckConstraint(
            condition=Q(end_date__isnull=True) | Q(start_date__isnull=True) | Q(end_date__gte=F("start_date")),
            name="term_end_after_start")]

    def __str__(self):
        return self.label


class ParliamentaryMembership(ProvenanceModel, _DatedMixin):
    politician = models.ForeignKey(Politician, on_delete=models.CASCADE, related_name="parliamentary_memberships")
    term = models.ForeignKey(ParliamentaryTerm, on_delete=models.PROTECT, related_name="memberships")
    electorate = models.ForeignKey(Electorate, on_delete=models.PROTECT, related_name="memberships")

    class Meta:
        ordering = ["term", "electorate"]
        constraints = [
            models.CheckConstraint(
                condition=Q(end_date__isnull=True) | Q(start_date__isnull=True) | Q(end_date__gte=F("start_date")),
                name="parlmembership_end_after_start"),
        ]

    def __str__(self):
        return f"{self.politician} - {self.electorate} ({self.term})"


class Election(ProvenanceModel):
    class Type(models.TextChoices):
        GENERAL = "general", "National general election"
        BY = "by", "By-election"

    name = models.CharField(max_length=150, unique=True)
    election_type = models.CharField(max_length=10, choices=Type.choices, default=Type.GENERAL)
    polling_start = models.DateField(null=True, blank=True)
    polling_end = models.DateField(null=True, blank=True)
    term = models.ForeignKey(ParliamentaryTerm, null=True, blank=True, on_delete=models.SET_NULL,
                             related_name="elections")
    is_upcoming = models.BooleanField(default=False)

    class Meta:
        ordering = ["-polling_start"]

    def __str__(self):
        return self.name
