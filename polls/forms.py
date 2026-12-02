from datetime import timedelta

from django import forms
from django.db import transaction
from django.utils import timezone

from accounts.forms import normalise_text

from .models import COMMENT_MAX_LENGTH, MAX_CHOICES, MIN_CHOICES, Choice, Poll

# key -> (label, how long the poll stays open)
DURATIONS = {
    "1h": ("1 saat", timedelta(hours=1)),
    "1d": ("1 gün", timedelta(days=1)),
    "1w": ("1 hafta", timedelta(weeks=1)),
}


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
    duration = forms.ChoiceField(
        label="Anket ne kadar açık kalsın?", required=False,
        choices=[("", "Süresiz")] + [(key, label) for key, (label, _) in DURATIONS.items()],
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
        # Raw inputs skip CharField's null-character validator; PostgreSQL
        # rejects NUL in text columns, which would otherwise be a 500.
        if any("\x00" in t for t in texts):
            raise forms.ValidationError("Seçeneklerde geçersiz karakter var.")
        lowered = [t.casefold() for t in texts]
        if len(set(lowered)) != len(lowered):
            raise forms.ValidationError("Aynı metne sahip iki seçenek olamaz.")
        self.cleaned_choices = texts
        return cleaned

    @transaction.atomic
    def save(self, author):
        duration = DURATIONS.get(self.cleaned_data.get("duration", ""))
        poll = Poll.objects.create(
            author=author,
            question=self.cleaned_data["question"].strip(),
            description=self.cleaned_data.get("description", "").strip(),
            ends_at=timezone.now() + duration[1] if duration else None,
        )
        Choice.objects.bulk_create(
            Choice(poll=poll, text=text, order=i)
            for i, text in enumerate(self.cleaned_choices)
        )
        return poll


class CommentForm(forms.Form):
    # No max_length on the field: line breaks arrive as CR+LF, so the limit is
    # checked after normalising them (same as the profile text).
    text = forms.CharField(
        label="Yorumun", strip=False,
        widget=forms.Textarea(attrs={
            "rows": 3, "maxlength": COMMENT_MAX_LENGTH, "data-counter": COMMENT_MAX_LENGTH,
            "placeholder": "Ne düşünüyorsun?",
        }),
        error_messages={"required": "Yorum boş olamaz."},
    )

    def clean_text(self):
        text = normalise_text(self.cleaned_data["text"])
        if not text:
            raise forms.ValidationError("Yorum boş olamaz.")
        if len(text) > COMMENT_MAX_LENGTH:
            raise forms.ValidationError(
                f"Yorum en fazla {COMMENT_MAX_LENGTH} karakter olabilir (şu an {len(text)})."
            )
        return text
