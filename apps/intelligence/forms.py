from django import forms


class AssistantForm(forms.Form):
    question = forms.CharField(
        max_length=500, label="Question",
        widget=forms.Textarea(attrs={"class": "input", "rows": 3,
                                     "placeholder": "Ask about the internal documents…"}),
    )

    def clean_question(self):
        question = (self.cleaned_data["question"] or "").strip()
        if len(question) < 3:
            raise forms.ValidationError("Please ask a longer question.")
        return question
