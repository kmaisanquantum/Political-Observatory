from django import forms

from .models import ElectionImportBatch, GovernmentFormationScenario


class ElectionImportForm(forms.ModelForm):
    source_reference = forms.CharField(
        required=False, max_length=500,
        widget=forms.TextInput(attrs={"class": "input",
                                      "placeholder": "e.g. PNGEC declaration of results, page 4"}),
        help_text="Used for rows that do not carry their own source reference.",
    )

    class Meta:
        model = ElectionImportBatch
        fields = ("election", "file", "dry_run")
        widgets = {
            "election": forms.Select(attrs={"class": "input"}),
            "file": forms.ClearableFileInput(attrs={"class": "input", "accept": ".csv,.xlsx"}),
            "dry_run": forms.CheckboxInput(attrs={"class": "h-4 w-4 rounded border-ink-300"}),
        }
        help_texts = {
            "file": "CSV or XLSX. Required columns: electorate, candidate. Optional: province, party, politician, "
                    "votes, vote_share, rank, winner, declared_at, source_reference.",
            "dry_run": "Validate only; write nothing to the database.",
        }


class ScenarioForm(forms.ModelForm):
    """Analyst editing of a formation scenario: assumptions, evidence and actors."""

    majority_threshold = forms.DecimalField(min_value=0.1, max_value=1.0, max_digits=4, decimal_places=2,
                                            label="Majority threshold (share of seats)",
                                            widget=forms.NumberInput(attrs={"class": "input", "step": "0.01"}))
    logistic_slope = forms.DecimalField(min_value=0.1, max_value=100, max_digits=5, decimal_places=2,
                                        widget=forms.NumberInput(attrs={"class": "input", "step": "0.5"}))
    minimum_seat_coverage = forms.DecimalField(min_value=0.0, max_value=1.0, max_digits=4, decimal_places=2,
                                               label="Minimum verified seat coverage",
                                               widget=forms.NumberInput(attrs={"class": "input", "step": "0.05"}))
    effective_seats_factor = forms.DecimalField(min_value=0.5, max_value=1.5, max_digits=4, decimal_places=2,
                                                label="Effective seats factor",
                                                widget=forms.NumberInput(attrs={"class": "input", "step": "0.05"}))
    bloc_parties = forms.ModelMultipleChoiceField(
        queryset=None, required=False, label="Bloc parties",
        help_text="Parties assumed to form this scenario's bloc. Leave empty for A/B to use the recorded coalition.",
        widget=forms.SelectMultiple(attrs={"class": "input", "size": 8}),
    )
    seat_transfers = forms.CharField(
        required=False, label="Seat transfers (JSON)",
        help_text='Seats moved in or out per party id, e.g. {"3": 2, "4": -2}. Applied to the bloc total.',
        widget=forms.Textarea(attrs={"class": "input font-mono text-xs", "rows": 3}),
    )

    class Meta:
        model = GovernmentFormationScenario
        fields = ("name", "kind", "election", "term", "description", "assumptions_note",
                  "supporting_evidence", "contradictory_evidence", "key_actors", "key_actors_note",
                  "confidence")
        widgets = {
            "name": forms.TextInput(attrs={"class": "input"}),
            "kind": forms.Select(attrs={"class": "input"}),
            "election": forms.Select(attrs={"class": "input"}),
            "term": forms.Select(attrs={"class": "input"}),
            "description": forms.Textarea(attrs={"class": "input", "rows": 3}),
            "assumptions_note": forms.Textarea(attrs={"class": "input", "rows": 3}),
            "supporting_evidence": forms.Textarea(attrs={"class": "input", "rows": 4}),
            "contradictory_evidence": forms.Textarea(attrs={"class": "input", "rows": 4}),
            "key_actors": forms.SelectMultiple(attrs={"class": "input", "size": 8}),
            "key_actors_note": forms.TextInput(attrs={"class": "input"}),
            "confidence": forms.Select(attrs={"class": "input"}),
        }

    def __init__(self, *args, **kwargs):
        import json

        from apps.core.models import VerificationStatus
        from apps.politics.models import PoliticalParty

        super().__init__(*args, **kwargs)
        self.fields["bloc_parties"].queryset = PoliticalParty.objects.filter(
            verification_status=VerificationStatus.VERIFIED).order_by("name")
        self.fields["key_actors"].queryset = self.fields["key_actors"].queryset.filter(
            verification_status=VerificationStatus.VERIFIED).order_by("full_name")
        assumptions = (self.instance.assumptions if self.instance and self.instance.pk else {}) or {}
        if not self.is_bound:
            self.fields["majority_threshold"].initial = assumptions.get("majority_threshold", 0.5)
            self.fields["logistic_slope"].initial = assumptions.get("logistic_slope", 12.0)
            self.fields["minimum_seat_coverage"].initial = assumptions.get("minimum_seat_coverage", 0.5)
            self.fields["effective_seats_factor"].initial = assumptions.get("effective_seats_factor", 1.0)
            bloc = assumptions.get("bloc_parties") or []
            self.fields["bloc_parties"].initial = list(
                self.fields["bloc_parties"].queryset.filter(pk__in=[pk for pk in bloc if str(pk).isdigit()])
            )
            self.fields["seat_transfers"].initial = json.dumps(assumptions.get("seat_transfers") or {})

    def clean_seat_transfers(self):
        import json

        raw = (self.cleaned_data.get("seat_transfers") or "").strip()
        if not raw:
            return {}
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise forms.ValidationError(f"Invalid JSON: {exc.msg}")
        if not isinstance(data, dict):
            raise forms.ValidationError("Expected an object of party id to seat change.")
        cleaned = {}
        for key, value in data.items():
            try:
                cleaned[str(int(key))] = int(value)
            except (TypeError, ValueError):
                raise forms.ValidationError(f"'{key}: {value}' is not a party id and a whole number.")
        return cleaned

    def save(self, commit=True):
        scenario = super().save(commit=False)
        scenario.assumptions = {
            "majority_threshold": float(self.cleaned_data["majority_threshold"]),
            "logistic_slope": float(self.cleaned_data["logistic_slope"]),
            "minimum_seat_coverage": float(self.cleaned_data["minimum_seat_coverage"]),
            "effective_seats_factor": float(self.cleaned_data["effective_seats_factor"]),
            "bloc_parties": [party.pk for party in self.cleaned_data["bloc_parties"]],
            "seat_transfers": self.cleaned_data["seat_transfers"],
        }
        if commit:
            scenario.save()
            self.save_m2m()
        return scenario
