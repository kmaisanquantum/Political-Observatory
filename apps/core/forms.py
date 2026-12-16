from django import forms
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError

from .models import Correction, RightOfReply, Source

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
    ct = forms.CharField(widget=forms.HiddenInput, max_length=100)
    object_id = forms.IntegerField(widget=forms.HiddenInput)

    def clean(self):
        cleaned = super().clean()
        label, oid = cleaned.get("ct"), cleaned.get("object_id")
        if not label or not oid:
            return cleaned
        if "." not in label:
            raise ValidationError("Corrections can only be filed against public records.")
        app_label, model_name = label.split(".", 1)
        ct = ContentType.objects.filter(app_label=app_label, model=model_name.lower()).first()
        if ct is None or f"{ct.app_label}.{ct.model}" not in PUBLIC_RECORD_LABELS:
            raise ValidationError("Corrections can only be filed against public records.")
        model = ct.model_class()
        record = model._default_manager.filter(pk=oid).first()
        if record is None:
            raise ValidationError("That record does not exist.")
        if getattr(record, "verification_status", None) != "verified":
            raise ValidationError("Corrections can only be filed against published, verified records.")
        cleaned["record"] = record
        cleaned["content_type"] = ct
        return cleaned


class CorrectionForm(RecordTargetMixin, forms.ModelForm):
    class Meta:
        model = Correction
        fields = ("ct", "object_id", "summary", "detail", "requested_by_name", "requested_by_email")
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
        obj.content_type = self.cleaned_data["content_type"]
        obj.object_id = self.cleaned_data["record"].pk
        if commit:
            obj.save()
        return obj


class RightOfReplyForm(RecordTargetMixin, forms.ModelForm):
    class Meta:
        model = RightOfReply
        fields = ("ct", "object_id", "respondent_name", "respondent_role", "contact_email", "response_text")
        widgets = {
            "respondent_name": forms.TextInput(attrs={"class": "input"}),
            "respondent_role": forms.TextInput(attrs={"class": "input"}),
            "contact_email": forms.EmailInput(attrs={"class": "input"}),
            "response_text": forms.Textarea(attrs={"class": "input", "rows": 8}),
        }

    def save(self, commit=True):
        obj = super().save(commit=False)
        obj.record = self.cleaned_data["record"]
        obj.content_type = self.cleaned_data["content_type"]
        obj.object_id = self.cleaned_data["record"].pk
        if commit:
            obj.save()
        return obj


class SourceForm(forms.ModelForm):
    class Meta:
        model = Source
        fields = ("name", "url", "category", "collection_frequency", "robots_policy", "is_active")
        widgets = {
            "name": forms.TextInput(attrs={"class": "input"}),
            "url": forms.URLInput(attrs={"class": "input"}),
            "category": forms.Select(attrs={"class": "input"}),
            "collection_frequency": forms.TextInput(attrs={"class": "input", "placeholder": "daily, weekly, manual"}),
            "robots_policy": forms.Textarea(attrs={"class": "input", "rows": 3}),
        }

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("url") and not (cleaned.get("robots_policy") or "").strip():
            raise forms.ValidationError({
                "robots_policy": "Record the robots.txt / copyright position before automated collection."})
        return cleaned


class DocumentUploadForm(forms.Form):
    title = forms.CharField(max_length=300, widget=forms.TextInput(attrs={"class": "input"}))
    source = forms.ModelChoiceField(queryset=Source.objects.all(), required=False,
                                    widget=forms.Select(attrs={"class": "input"}))
    published_date = forms.DateField(required=False, widget=forms.DateInput(attrs={"class": "input", "type": "date"}))
    source_reference = forms.CharField(max_length=500, required=False,
                                       widget=forms.TextInput(attrs={"class": "input"}))
    is_public_evidence = forms.BooleanField(
        required=False, help_text="Allow any signed-in user to download this document. Analysts can always download.")
    file = forms.FileField(widget=forms.ClearableFileInput(attrs={"class": "input"}))
