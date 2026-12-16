from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Q

from apps.core.models import EvidenceMixin, ProvenanceModel
from apps.core.storage import PrivateMediaStorage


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


class ElectionResult(ProvenanceModel):
    """One candidate's result in one electorate at one election.

    Vote counts and ranks are imported from a cited source; nothing is inferred.
    A result can exist without a linked Politician record (candidates are often
    not yet in the observatory), in which case the name is stored as reported.
    """

    election = models.ForeignKey(Election, on_delete=models.CASCADE, related_name="results")
    electorate = models.ForeignKey(Electorate, on_delete=models.PROTECT, related_name="results")
    politician = models.ForeignKey(Politician, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="election_results")
    candidate_name = models.CharField(max_length=200, blank=True,
                                      help_text="As reported in the source when no politician record exists.")
    party = models.ForeignKey(PoliticalParty, null=True, blank=True, on_delete=models.PROTECT,
                              related_name="election_results")
    votes = models.PositiveIntegerField(null=True, blank=True)
    vote_share = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True,
                                     help_text="Percent, as reported.")
    rank = models.PositiveSmallIntegerField(null=True, blank=True)
    is_declared_winner = models.BooleanField(default=False)
    declared_at = models.DateField(null=True, blank=True)

    class Meta:
        ordering = ["election", "electorate", "rank", "-votes"]
        constraints = [
            models.UniqueConstraint(fields=["election", "electorate", "candidate_name"],
                                    name="uniq_result_candidate"),
            models.UniqueConstraint(fields=["election", "electorate"], condition=Q(is_declared_winner=True),
                                    name="uniq_winner_per_electorate"),
        ]

    def __str__(self):
        name = self.candidate_display_name
        return f"{name} ({self.electorate}, {self.election})"

    @property
    def candidate_display_name(self):
        return self.politician.full_name if self.politician_id else (self.candidate_name or "Unnamed candidate")

    def clean(self):
        super().clean()
        errors = {}
        if not self.politician_id and not self.candidate_name.strip():
            errors["candidate_name"] = "Provide a politician record or the candidate name as reported."
        if self.votes is not None and self.votes < 0:
            errors["votes"] = "Votes cannot be negative."
        if self.vote_share is not None and not (0 <= float(self.vote_share) <= 100):
            errors["vote_share"] = "Vote share must be between 0 and 100 percent."
        if self.rank is not None and self.rank < 1:
            errors["rank"] = "Rank starts at 1."
        if errors:
            raise ValidationError(errors)


class ElectionImportBatch(models.Model):
    """Audit record for one election-results import, including its error report."""

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        COMPLETED = "completed", "Completed"
        PARTIAL = "partial", "Completed with errors"
        FAILED = "failed", "Failed"

    election = models.ForeignKey(Election, on_delete=models.CASCADE, related_name="import_batches")
    file = models.FileField(upload_to="imports/%Y/%m/", storage=PrivateMediaStorage(), max_length=500)
    original_filename = models.CharField(max_length=300, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    rows_total = models.PositiveIntegerField(default=0)
    rows_imported = models.PositiveIntegerField(default=0)
    rows_failed = models.PositiveIntegerField(default=0)
    dry_run = models.BooleanField(default=False)
    summary = models.TextField(blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    created_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"Import {self.original_filename or self.pk} -> {self.election}"


class ElectionImportError(models.Model):
    batch = models.ForeignKey(ElectionImportBatch, on_delete=models.CASCADE, related_name="errors")
    row_number = models.PositiveIntegerField()
    column = models.CharField(max_length=100, blank=True)
    message = models.TextField()
    raw_data = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["row_number"]

    def __str__(self):
        return f"Row {self.row_number}: {self.message}"


class Coalition(ProvenanceModel):
    """A governing or opposition grouping. Membership is historical, never overwritten."""

    class Kind(models.TextChoices):
        GOVERNMENT = "government", "Government"
        OPPOSITION = "opposition", "Opposition"
        CARETAKER = "caretaker", "Caretaker"
        OTHER = "other", "Other"

    name = models.CharField(max_length=200, unique=True)
    abbreviation = models.CharField(max_length=20, blank=True)
    kind = models.CharField(max_length=12, choices=Kind.choices, default=Kind.GOVERNMENT)
    term = models.ForeignKey(ParliamentaryTerm, null=True, blank=True, on_delete=models.SET_NULL,
                             related_name="coalitions")
    formed_date = models.DateField(null=True, blank=True)
    dissolved_date = models.DateField(null=True, blank=True)
    description = models.TextField(blank=True)
    analyst_notes = models.TextField(blank=True, help_text="Internal. Never shown to public users.")

    class Meta:
        ordering = ["-formed_date", "name"]

    def __str__(self):
        return self.name

    def clean(self):
        if self.formed_date and self.dissolved_date and self.dissolved_date < self.formed_date:
            raise ValidationError("Dissolved date cannot be before formed date.")


class CoalitionMembership(ProvenanceModel, _DatedMixin):
    """A party's membership of a coalition, with its role and dates."""

    class Role(models.TextChoices):
        LEAD = "lead", "Lead party"
        PARTNER = "partner", "Partner"
        SUPPORT = "support", "Confidence and supply / support"

    coalition = models.ForeignKey(Coalition, on_delete=models.CASCADE, related_name="memberships")
    party = models.ForeignKey(PoliticalParty, on_delete=models.PROTECT, related_name="coalition_memberships")
    role = models.CharField(max_length=10, choices=Role.choices, default=Role.PARTNER)

    class Meta:
        ordering = ["coalition", "-start_date"]
        constraints = [models.CheckConstraint(
            condition=Q(end_date__isnull=True) | Q(start_date__isnull=True) | Q(end_date__gte=F("start_date")),
            name="coalitionmembership_end_after_start")]

    def __str__(self):
        return f"{self.party} in {self.coalition} ({self.get_role_display()})"


class PoliticalRelationship(ProvenanceModel, EvidenceMixin):
    """A documented relationship between two people. Never a finding on its own.

    `claim_basis` states whether the link is verified, reported, an analytical
    inference or an unverified claim; `evidence_type` and the source fields make
    the basis auditable.
    """

    class Type(models.TextChoices):
        PATRONAGE = "patronage", "Patronage / clientelist"
        FAMILY = "family", "Family"
        BUSINESS = "business", "Business / commercial"
        PARTY_FACTION = "party_faction", "Party faction"
        MENTOR = "mentor", "Mentor / protege"
        ELECTORAL = "electoral", "Electoral alliance"
        EMPLOYMENT = "employment", "Employment / appointment"
        OTHER = "other", "Other"

    from_politician = models.ForeignKey(Politician, on_delete=models.CASCADE, related_name="relationships_from")
    to_politician = models.ForeignKey(Politician, on_delete=models.CASCADE, related_name="relationships_to")
    relationship_type = models.CharField(max_length=16, choices=Type.choices, default=Type.OTHER)
    strength = models.PositiveSmallIntegerField(default=3, help_text="Analyst estimate 1 (weak) to 5 (strong).")
    description = models.TextField(blank=True)
    valid_from = models.DateField(null=True, blank=True)
    valid_to = models.DateField(null=True, blank=True)
    is_directional = models.BooleanField(default=True, help_text="Untick for symmetric links (e.g. family).")

    class Meta:
        ordering = ["from_politician", "to_politician"]
        constraints = [
            models.CheckConstraint(condition=Q(strength__gte=1) & Q(strength__lte=5),
                                   name="relationship_strength_1_5"),
            models.CheckConstraint(condition=~Q(from_politician=F("to_politician")),
                                   name="relationship_not_self"),
        ]

    def __str__(self):
        return f"{self.from_politician} → {self.to_politician} ({self.get_relationship_type_display()})"

    def clean(self):
        super().clean()
        if self.from_politician_id and self.from_politician_id == self.to_politician_id:
            raise ValidationError("A person cannot have a relationship with themselves.")
        if self.valid_from and self.valid_to and self.valid_to < self.valid_from:
            raise ValidationError("End date cannot be before start date.")


class InfluenceDimension(models.Model):
    """A configurable dimension of influence. Weights are set by analysts, not the code."""

    key = models.SlugField(max_length=40, unique=True)
    label = models.CharField(max_length=100)
    description = models.TextField(blank=True)
    weight = models.PositiveSmallIntegerField(default=20, help_text="Relative weight (0-100).")
    is_active = models.BooleanField(default=True)
    sort_order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["sort_order", "label"]

    def __str__(self):
        return f"{self.label} ({self.weight})"

    def clean(self):
        if not 0 <= self.weight <= 100:
            raise ValidationError("Weight must be between 0 and 100.")


class InfluenceAssessment(ProvenanceModel):
    """An analyst's structured estimate of one person's influence.

    Never a measurement: it is an estimate with stated dimensions, weights,
    sources, an author and an approver. Only approved assessments are public.
    """

    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        SUBMITTED = "submitted", "Submitted for approval"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"
        SUPERSEDED = "superseded", "Superseded"

    class Confidence(models.TextChoices):
        LOW = "low", "Low"
        MEDIUM = "medium", "Medium"
        HIGH = "high", "High"

    politician = models.ForeignKey(Politician, on_delete=models.CASCADE, related_name="influence_assessments")
    term = models.ForeignKey(ParliamentaryTerm, null=True, blank=True, on_delete=models.SET_NULL,
                             related_name="influence_assessments")
    methodology_version = models.CharField(max_length=20, default="1.0")
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.DRAFT)
    confidence = models.CharField(max_length=6, choices=Confidence.choices, default=Confidence.LOW)
    summary = models.TextField(blank=True, help_text="Short public rationale.")
    limitations = models.TextField(blank=True, help_text="What this estimate cannot tell you.")
    author = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                               related_name="influence_assessments_authored")
    approver = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                 related_name="influence_assessments_approved")
    submitted_at = models.DateTimeField(null=True, blank=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)
    review_note = models.TextField(blank=True)
    analyst_notes = models.TextField(blank=True)

    class Meta:
        ordering = ["-updated_at"]
        constraints = [models.CheckConstraint(condition=~Q(status="approved") | Q(approver__isnull=False),
                                              name="influence_approved_needs_approver")]

    def __str__(self):
        return f"Influence: {self.politician} ({self.get_status_display()})"

    def clean(self):
        super().clean()
        if self.status == self.Status.APPROVED and self.approver_id is None:
            raise ValidationError({"approver": "An approved assessment must record its approver."})
        if self.author_id and self.approver_id and self.author_id == self.approver_id:
            raise ValidationError({"approver": "The approver must be someone other than the author."})


class InfluenceScore(models.Model):
    assessment = models.ForeignKey(InfluenceAssessment, on_delete=models.CASCADE, related_name="scores")
    dimension = models.ForeignKey(InfluenceDimension, on_delete=models.PROTECT, related_name="scores")
    score = models.PositiveSmallIntegerField(help_text="0-100 estimate for this dimension.")
    rationale = models.TextField(blank=True)
    evidence_reference = models.CharField(max_length=300, blank=True)
    source = models.ForeignKey("core.Source", null=True, blank=True, on_delete=models.SET_NULL,
                               related_name="influence_scores")
    source_url = models.URLField(blank=True)

    class Meta:
        ordering = ["dimension__sort_order"]
        constraints = [
            models.UniqueConstraint(fields=["assessment", "dimension"], name="uniq_score_per_dimension"),
            models.CheckConstraint(condition=Q(score__lte=100), name="influence_score_0_100"),
        ]

    def __str__(self):
        return f"{self.dimension.label}: {self.score}"


class GovernmentFormationScenario(ProvenanceModel):
    """One scenario for forming a government after an election.

    A: incumbent retains. B: opposition alternative. C: realignment.
    D: new kingmaker bloc. Assumptions are editable JSON; nothing is hardcoded.
    """

    class Kind(models.TextChoices):
        INCUMBENT = "A_incumbent", "A · Incumbent retains"
        OPPOSITION = "B_opposition", "B · Opposition alternative"
        REALIGNMENT = "C_realignment", "C · Realignment"
        KINGMAKER = "D_kingmaker", "D · New kingmaker bloc"

    class Confidence(models.TextChoices):
        LOW = "low", "Low"
        MEDIUM = "medium", "Medium"
        HIGH = "high", "High"

    name = models.CharField(max_length=200)
    kind = models.CharField(max_length=16, choices=Kind.choices)
    election = models.ForeignKey(Election, null=True, blank=True, on_delete=models.SET_NULL,
                                 related_name="scenarios")
    term = models.ForeignKey(ParliamentaryTerm, null=True, blank=True, on_delete=models.SET_NULL,
                             related_name="scenarios")
    description = models.TextField(blank=True)
    assumptions = models.JSONField(default=dict, blank=True,
                                   help_text="majority_threshold, logistic_slope, bloc_parties, seat_transfers, "
                                             "effective_seats_factor, minimum_seat_coverage")
    assumptions_note = models.TextField(blank=True, help_text="Why these assumptions were chosen.")
    supporting_evidence = models.TextField(blank=True)
    contradictory_evidence = models.TextField(blank=True)
    key_actors = models.ManyToManyField(Politician, blank=True, related_name="formation_scenarios")
    key_actors_note = models.CharField(max_length=300, blank=True)
    confidence = models.CharField(max_length=6, choices=Confidence.choices, default=Confidence.LOW)
    analyst_notes = models.TextField(blank=True)

    class Meta:
        ordering = ["kind", "name"]

    def __str__(self):
        return f"{self.get_kind_display()} · {self.name}"


class Forecast(models.Model):
    """An immutable snapshot of a scenario calculation, for audit and comparison."""

    scenario = models.ForeignKey(GovernmentFormationScenario, on_delete=models.CASCADE, related_name="forecasts")
    probability = models.DecimalField(max_digits=5, decimal_places=4, null=True, blank=True)
    insufficient_reason = models.CharField(max_length=300, blank=True)
    model_version = models.CharField(max_length=20)
    seat_basis = models.JSONField(default=dict)
    inputs = models.JSONField(default=dict)
    computed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    computed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-computed_at"]
        get_latest_by = "computed_at"

    def __str__(self):
        value = f"{float(self.probability):.1%}" if self.probability is not None else "insufficient data"
        return f"{self.scenario} · {value}"


class ElectorateBoundary(ProvenanceModel):
    """Imported boundary geometry for one electorate, stored as GeoJSON.

    Boundaries are never drawn by the platform: they are imported from a cited
    source file and only appear on the public map once verified.
    """

    electorate = models.OneToOneField(Electorate, on_delete=models.CASCADE, related_name="boundary")
    geojson = models.JSONField(help_text="A GeoJSON geometry object (Polygon or MultiPolygon).")
    properties = models.JSONField(default=dict, blank=True)
    source_note = models.CharField(max_length=300, blank=True)

    class Meta:
        verbose_name_plural = "electorate boundaries"

    def __str__(self):
        return f"Boundary: {self.electorate}"

    def clean(self):
        super().clean()
        geometry = self.geojson or {}
        if not isinstance(geometry, dict) or geometry.get("type") not in ("Polygon", "MultiPolygon"):
            raise ValidationError({"geojson": "Expected a GeoJSON Polygon or MultiPolygon geometry."})
        if not geometry.get("coordinates"):
            raise ValidationError({"geojson": "Geometry has no coordinates."})


class PartyMovement(ProvenanceModel, EvidenceMixin):
    """A dated party-system event: defection, merger, split, coalition or leadership change."""

    class Kind(models.TextChoices):
        DEFECTION = "defection", "Defection"
        MERGER = "merger", "Merger"
        SPLIT = "split", "Split"
        COALITION_JOIN = "coalition_join", "Coalition join"
        COALITION_LEAVE = "coalition_leave", "Coalition leave"
        LEADERSHIP_CHANGE = "leadership_change", "Leadership change"
        PARTY_FORMED = "party_formed", "Party formed"
        PARTY_DISSOLVED = "party_dissolved", "Party dissolved"
        OTHER = "other", "Other"

    date = models.DateField()
    kind = models.CharField(max_length=20, choices=Kind.choices)
    politician = models.ForeignKey(Politician, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="party_movements")
    from_party = models.ForeignKey(PoliticalParty, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="movements_from")
    to_party = models.ForeignKey(PoliticalParty, null=True, blank=True, on_delete=models.SET_NULL,
                                 related_name="movements_to")
    coalition = models.ForeignKey(Coalition, null=True, blank=True, on_delete=models.SET_NULL,
                                  related_name="movements")
    previous_leader = models.ForeignKey(Politician, null=True, blank=True, on_delete=models.SET_NULL,
                                        related_name="leadership_ended")
    new_leader = models.ForeignKey(Politician, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="leadership_began")
    description = models.TextField(blank=True)

    class Meta:
        ordering = ["-date"]
        constraints = [
            models.CheckConstraint(
                condition=~Q(kind="defection") | (Q(politician__isnull=False) & Q(to_party__isnull=False)),
                name="defection_needs_person_and_destination"),
            models.CheckConstraint(
                condition=~Q(kind="merger") | (Q(from_party__isnull=False) & Q(to_party__isnull=False)),
                name="merger_needs_both_parties"),
            models.CheckConstraint(
                condition=~Q(kind__in=["coalition_join", "coalition_leave"]) | Q(coalition__isnull=False),
                name="coalition_movement_needs_coalition"),
            models.CheckConstraint(
                condition=~Q(kind="leadership_change") | Q(new_leader__isnull=False),
                name="leadership_change_needs_new_leader"),
        ]

    def __str__(self):
        return f"{self.date}: {self.get_kind_display()}"

    @property
    def headline(self):
        if self.kind == self.Kind.DEFECTION and self.politician:
            destination = self.to_party.name if self.to_party else "an unrecorded destination"
            origin = self.from_party.name if self.from_party else "an unrecorded party"
            return f"{self.politician.full_name} moved from {origin} to {destination}"
        if self.kind == self.Kind.MERGER:
            return f"{self.from_party} merged into {self.to_party}"
        if self.kind == self.Kind.SPLIT:
            return f"Split from {self.from_party} to {self.to_party}"
        if self.kind == self.Kind.LEADERSHIP_CHANGE:
            party = self.to_party or self.from_party
            return f"{party or 'Party'} leadership: {self.new_leader.full_name if self.new_leader else 'new leader'}"
        if self.kind in (self.Kind.COALITION_JOIN, self.Kind.COALITION_LEAVE):
            verb = "joined" if self.kind == self.Kind.COALITION_JOIN else "left"
            party = self.from_party or self.to_party
            return f"{party or 'Party'} {verb} {self.coalition}"
        if self.kind == self.Kind.PARTY_FORMED:
            return f"{self.to_party} formed"
        if self.kind == self.Kind.PARTY_DISSOLVED:
            return f"{self.from_party} dissolved"
        return self.description[:120] or self.get_kind_display()


class ElectionWorkspace(ProvenanceModel):
    """An analyst workspace for an upcoming election, driven by configurable data.

    The page shows data readiness (verified electorates, seats, results, scenarios)
    and the configured dates. It never predicts a result.
    """

    slug = models.SlugField(max_length=60, unique=True)
    name = models.CharField(max_length=200)
    election = models.ForeignKey(Election, null=True, blank=True, on_delete=models.SET_NULL,
                                 related_name="workspaces")
    term = models.ForeignKey(ParliamentaryTerm, null=True, blank=True, on_delete=models.SET_NULL,
                             related_name="workspaces")
    writ_issued = models.DateField(null=True, blank=True)
    nominations_open = models.DateField(null=True, blank=True)
    nominations_close = models.DateField(null=True, blank=True)
    polling_start = models.DateField(null=True, blank=True)
    polling_end = models.DateField(null=True, blank=True)
    focus_electorates = models.ManyToManyField(Electorate, blank=True, related_name="workspaces")
    brief = models.TextField(blank=True, help_text="Analyst brief for this workspace.")
    settings = models.JSONField(default=dict, blank=True,
                                help_text='Configurable values, e.g. {"seat_target_note": "..."}')
    analyst_notes = models.TextField(blank=True)

    class Meta:
        ordering = ["-polling_start", "name"]

    def __str__(self):
        return self.name

    def clean(self):
        super().clean()
        pairs = [("writ_issued", "nominations_open"), ("nominations_open", "nominations_close"),
                 ("nominations_close", "polling_start"), ("polling_start", "polling_end")]
        for first, second in pairs:
            a, b = getattr(self, first), getattr(self, second)
            if a and b and b < a:
                raise ValidationError({second: f"{second.replace('_', ' ').title()} cannot be before {first.replace('_', ' ')}."})
