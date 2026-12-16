from django import forms

from .models import ElectionImportBatch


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
