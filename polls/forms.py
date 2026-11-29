from django import forms
from django.db import transaction

from .models import MAX_CHOICES, MIN_CHOICES, Choice, Poll


class PollForm(forms.Form):
    """Poll creation form. Choices come in as repeated `choices` inputs."""

    question = forms.CharField(
        label="Sorun ne?", min_length=5, max_length=200,
        widget=forms.TextInput(attrs={"placeholder": "Bugün sinemaya mı gitsem, restorana mı?"}),
        error_messages={"min_length": "Soru en az 5 karakter olmalı."},
    )
    description = forms.CharField(
        label="Açıklama (opsiyonel)", required=False, max_length=500,
        widget=forms.Textarea(attrs={"rows": 3, "maxlength": 500}),
    )

    def __init__(self, data=None, *args, **kwargs):
        super().__init__(data, *args, **kwargs)
        raw = data.getlist("choices") if data is not None else []
        self.submitted_choices = raw
        # Inputs to re-render: at least the minimum, at most the maximum.
        shown = raw[:MAX_CHOICES]
        self.raw_choices = shown + [""] * max(0, MIN_CHOICES - len(shown))
        self.cleaned_choices = []

    def clean(self):
        cleaned = super().clean()
        texts = [t.strip() for t in self.submitted_choices if t.strip()]
        if len(texts) > MAX_CHOICES:
            raise forms.ValidationError(f"En fazla {MAX_CHOICES} seçenek ekleyebilirsin.")
        if len(texts) < MIN_CHOICES:
            raise forms.ValidationError(f"En az {MIN_CHOICES} seçenek girmelisin.")
        if any(len(t) > 100 for t in texts):
            raise forms.ValidationError("Her seçenek en fazla 100 karakter olabilir.")
        lowered = [t.casefold() for t in texts]
        if len(set(lowered)) != len(lowered):
            raise forms.ValidationError("Aynı metne sahip iki seçenek olamaz.")
        self.cleaned_choices = texts
        return cleaned

    @transaction.atomic
    def save(self, author):
        poll = Poll.objects.create(
            author=author,
            question=self.cleaned_data["question"].strip(),
            description=self.cleaned_data.get("description", "").strip(),
        )
        Choice.objects.bulk_create(
            Choice(poll=poll, text=text, order=i)
            for i, text in enumerate(self.cleaned_choices)
        )
        return poll
