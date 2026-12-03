from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxLengthValidator, MinLengthValidator
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

MIN_CHOICES = 2
MAX_CHOICES = 5


class Poll(models.Model):
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="polls",
        verbose_name=_("yazan"),
    )
    question = models.CharField(
        _("soru"), max_length=200,
        validators=[MinLengthValidator(5, "Soru en az 5 karakter olmalı.")],
    )
    description = models.TextField(
        _("açıklama"), blank=True, validators=[MaxLengthValidator(500)]
    )
    created_at = models.DateTimeField(_("oluşturulma"), auto_now_add=True, db_index=True)
    # Voting closes at this moment; NULL means the poll never closes.
    ends_at = models.DateTimeField(_("bitiş zamanı"), null=True, blank=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = _("anket")
        verbose_name_plural = _("anketler")

    def __str__(self):
        return self.question

    @property
    def is_closed(self):
        return self.ends_at is not None and self.ends_at <= timezone.now()


class Choice(models.Model):
    poll = models.ForeignKey(Poll, on_delete=models.CASCADE, related_name="choices")
    text = models.CharField(_("seçenek"), max_length=100)
    order = models.PositiveSmallIntegerField(_("sıra"), default=0)

    class Meta:
        ordering = ["order", "id"]
        verbose_name = _("seçenek")
        verbose_name_plural = _("seçenekler")

    def __str__(self):
        return self.text


class Vote(models.Model):
    """A vote cast either by a logged-in user or by a guest.

    Guests are identified by a random token kept in a signed cookie, so exactly
    one of `user` / `voter_token` is set. Both identities are limited to one
    vote per poll by database constraints.
    """

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="votes",
        null=True, blank=True, verbose_name=_("kullanıcı"),
    )
    voter_token = models.CharField(_("misafir kimliği"), max_length=64, null=True, blank=True)
    poll = models.ForeignKey(
        Poll, on_delete=models.CASCADE, related_name="votes", verbose_name=_("anket")
    )
    choice = models.ForeignKey(
        Choice, on_delete=models.CASCADE, related_name="votes", verbose_name=_("seçenek")
    )
    created_at = models.DateTimeField(_("tarih"), auto_now_add=True)

    class Meta:
        verbose_name = _("oy")
        verbose_name_plural = _("oylar")
        constraints = [
            models.UniqueConstraint(
                fields=["user", "poll"], name="one_vote_per_user_per_poll",
                condition=models.Q(user__isnull=False),
            ),
            models.UniqueConstraint(
                fields=["voter_token", "poll"], name="one_vote_per_guest_per_poll",
                condition=models.Q(voter_token__isnull=False),
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(user__isnull=False, voter_token__isnull=True)
                    | models.Q(user__isnull=True, voter_token__isnull=False)
                ),
                name="vote_has_exactly_one_voter",
            ),
        ]

    def clean(self):
        if self.choice_id and self.poll_id and self.choice.poll_id != self.poll_id:
            raise ValidationError("Seçenek bu ankete ait değil.")

    def save(self, *args, **kwargs):
        self.clean()
        super().save(*args, **kwargs)


# Enforced by CommentForm (user's decision: 300). The column is a TextField,
# so changing the limit needs no migration.
COMMENT_MAX_LENGTH = 300


class Comment(models.Model):
    """A plain-text comment under a poll (flat list, oldest first).

    Who may read and write is decided in polls.views._prepare: readers must be
    allowed to see the results, writers must also have voted (or own the poll).
    """

    poll = models.ForeignKey(
        Poll, on_delete=models.CASCADE, related_name="comments", verbose_name=_("anket")
    )
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="comments",
        verbose_name=_("yazan"),
    )
    text = models.TextField(_("yorum"))
    created_at = models.DateTimeField(_("tarih"), auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["created_at", "id"]
        verbose_name = _("yorum")
        verbose_name_plural = _("yorumlar")

    def __str__(self):
        return self.text[:60]


class Report(models.Model):
    """A user's complaint about a poll or a comment, reviewed in the admin.

    Nothing is hidden automatically (user's decision); the admin deletes what
    breaks the rules. Each account can report a given item once.
    """

    REASONS = [
        ("spam", _("Spam / reklam")),
        ("hakaret", _("Hakaret / taciz")),
        ("uygunsuz", _("Uygunsuz içerik")),
        ("diger", _("Diğer")),
    ]

    reporter = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="reports",
        verbose_name=_("bildiren"),
    )
    poll = models.ForeignKey(
        Poll, on_delete=models.CASCADE, related_name="reports", null=True, blank=True,
        verbose_name=_("anket"),
    )
    comment = models.ForeignKey(
        Comment, on_delete=models.CASCADE, related_name="reports", null=True, blank=True,
        verbose_name=_("yorum"),
    )
    reason = models.CharField(_("sebep"), max_length=20, choices=REASONS)
    created_at = models.DateTimeField(_("tarih"), auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = _("şikâyet")
        verbose_name_plural = _("şikâyetler")
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(poll__isnull=False, comment__isnull=True)
                    | models.Q(poll__isnull=True, comment__isnull=False)
                ),
                name="report_has_exactly_one_target",
            ),
            models.UniqueConstraint(
                fields=["reporter", "poll"], name="one_report_per_user_per_poll",
                condition=models.Q(poll__isnull=False),
            ),
            models.UniqueConstraint(
                fields=["reporter", "comment"], name="one_report_per_user_per_comment",
                condition=models.Q(comment__isnull=False),
            ),
        ]

    def __str__(self):
        target = f"yorum #{self.comment_id}" if self.comment_id else f"anket #{self.poll_id}"
        return f"{target} · {self.get_reason_display()}"


class Notification(models.Model):
    """Tells a poll's author that someone commented on their poll.

    One row per comment (never for the author's own comments). It is tied to
    the comment, so deleting the comment (or its poll or either account)
    removes the notification and the comment text with it.
    """

    recipient = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="notifications"
    )
    comment = models.ForeignKey(
        Comment, on_delete=models.CASCADE, related_name="notifications"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    # NULL until the recipient opens the notifications page.
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        verbose_name = _("bildirim")
        verbose_name_plural = _("bildirimler")
        indexes = [
            models.Index(fields=["recipient", "-created_at"], name="notif_recipient_recent"),
            models.Index(fields=["recipient"], name="notif_recipient_unread",
                         condition=models.Q(read_at__isnull=True)),
        ]

    def __str__(self):
        return f"{self.recipient} · yorum #{self.comment_id}"
