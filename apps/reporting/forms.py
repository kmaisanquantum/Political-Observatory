from django import forms

from apps.core.models import ConfidenceLevel

from .models import Report


class ReportGenerateForm(forms.Form):
    kind = forms.ChoiceField(choices=Report.Kind.choices, widget=forms.Select(attrs={"class": "input"}))
    period_end = forms.DateField(required=False, widget=forms.DateInput(attrs={"class": "input", "type": "date"}))
    access_level = forms.ChoiceField(choices=Report.Access.choices, initial=Report.Access.PUBLIC,
                                     widget=forms.Select(attrs={"class": "input"}))
    title = forms.CharField(max_length=300, required=False, widget=forms.TextInput(attrs={"class": "input"}),
                            help_text="Required for custom reports.")
    executive_summary = forms.CharField(required=False, widget=forms.Textarea(attrs={"class": "input", "rows": 5}),
                                        help_text="Required for custom reports.")
    sources = forms.CharField(required=False, widget=forms.Textarea(attrs={"class": "input", "rows": 3}),
                              help_text="One source per line, required for custom reports.")
    confidence = forms.ChoiceField(choices=ConfidenceLevel.choices, required=False, initial=ConfidenceLevel.LOW,
                                   widget=forms.Select(attrs={"class": "input"}))

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("kind") == Report.Kind.CUSTOM:
            for field in ("title", "executive_summary", "sources"):
                if not (cleaned.get(field) or "").strip():
                    self.add_error(field, "A custom report needs this field.")
        return cleaned
