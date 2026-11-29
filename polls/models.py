from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxLengthValidator, MinLengthValidator
from django.db import models
from django.utils import timezone

MIN_CHOICES = 2
MAX_CHOICES = 5


class Poll(models.Model):
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="polls"
    )
    question = models.CharField(
        "soru", max_length=200,
        validators=[MinLengthValidator(5, "Soru en az 5 karakter olmalı.")],
    )
    description = models.TextField(
        "açıklama", blank=True, validators=[MaxLengthValidator(500)]
    )
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    # Voting closes at this moment; NULL means the poll never closes.
    ends_at = models.DateTimeField("bitiş zamanı", null=True, blank=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.question

    @property
    def is_closed(self):
        return self.ends_at is not None and self.ends_at <= timezone.now()


class Choice(models.Model):
    poll = models.ForeignKey(Poll, on_delete=models.CASCADE, related_name="choices")
    text = models.CharField("seçenek", max_length=100)
    order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["order", "id"]

    def __str__(self):
        return self.text


class Vote(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="votes"
    )
    poll = models.ForeignKey(Poll, on_delete=models.CASCADE, related_name="votes")
    choice = models.ForeignKey(Choice, on_delete=models.CASCADE, related_name="votes")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["user", "poll"], name="one_vote_per_user_per_poll"
            ),
        ]

    def clean(self):
        if self.choice_id and self.poll_id and self.choice.poll_id != self.poll_id:
            raise ValidationError("Seçenek bu ankete ait değil.")

    def save(self, *args, **kwargs):
        self.clean()
        super().save(*args, **kwargs)
