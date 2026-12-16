from django import forms
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError

from .models import Correction, RightOfReply

# Models that members of the public may attach a correction or reply to.
PUBLIC_RECORD_LABELS = {
    "politics.politician",
    "politics.politicalparty",
    "politics.electorate",
    "politics.parliamentaryterm",
    "politics.election",
    "politics.coalition",
    "politics.electionresult",
    "accountability.accountabilityrecord",
    "accountability.courtcase",
    "accountability.publicproject",
    "accountability.procurementcontract",
    "accountability.publicstatement",
    "accountability.newsarticle",
    "accountability.performanceassessment",
}


class RecordTargetMixin(forms.Form):
    content_type = forms.ModelChoiceField(queryset=ContentType.objects.all(), widget=forms.HiddenInput)
    object_id = forms.IntegerField(widget=forms.HiddenInput)

    def clean(self):
        cleaned = super().clean()
        ct, oid = cleaned.get("content_type"), cleaned.get("object_id")
        if not ct or not oid:
            return cleaned
        if ct.model_class() is None or ct.label_lower not in PUBLIC_RECORD_LABELS:
            raise ValidationError("Corrections can only be filed against public records.")
        model = ct.model_class()
        record = model._default_manager.filter(pk=oid).first()
        if record is None:
            raise ValidationError("That record does not exist.")
        if getattr(record, "verification_status", None) != "verified":
            raise ValidationError("Corrections can only be filed against published, verified records.")
        cleaned["record"] = record
        return cleaned


class CorrectionForm(RecordTargetMixin, forms.ModelForm):
    class Meta:
        model = Correction
        fields = ("content_type", "object_id", "summary", "detail", "requested_by_name", "requested_by_email")
        widgets = {
            "summary": forms.TextInput(attrs={"class": "input", "placeholder": "Short description of the error"}),
            "detail": forms.Textarea(attrs={"class": "input", "rows": 6,
                                            "placeholder": "What is wrong, and what is the correct position?"}),
            "requested_by_name": forms.TextInput(attrs={"class": "input"}),
            "requested_by_email": forms.EmailInput(attrs={"class": "input"}),
        }

    def save(self, commit=True):
        obj = super().save(commit=False)
        obj.record = self.cleaned_data["record"]
        if commit:
            obj.save()
        return obj


class RightOfReplyForm(RecordTargetMixin, forms.ModelForm):
    class Meta:
        model = RightOfReply
        fields = ("content_type", "object_id", "respondent_name", "respondent_role", "contact_email", "response_text")
        widgets = {
            "respondent_name": forms.TextInput(attrs={"class": "input"}),
            "respondent_role": forms.TextInput(attrs={"class": "input"}),
            "contact_email": forms.EmailInput(attrs={"class": "input"}),
            "response_text": forms.Textarea(attrs={"class": "input", "rows": 8}),
        }

    def save(self, commit=True):
        obj = super().save(commit=False)
        obj.record = self.cleaned_data["record"]
        if commit:
            obj.save()
        return obj
