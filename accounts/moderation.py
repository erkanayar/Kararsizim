"""Moderator actions on accounts, shared by the report review page and the user admin.

A temporary ban (User.banned_until) and a closed account (is_active=False)
both stop logins and end open sessions at once (EmailBackend.user_can_authenticate).
Staff and superusers are never banned or closed here, nor is the moderator's
own account: that could lock the site's owners out.
"""
from collections import Counter
from datetime import timedelta

from django.db import transaction
from django.db.models import Case, F, Value, When
from django.utils import timezone

BAN_DAYS = (1, 3, 7, 30)  # user's decision
REASON_MAX_LENGTH = 300  # User.moderation_reason

# Suggested reason per report reason (polls.Report.REASONS), filled into the
# reason box so the moderator can send it as is (user's decision). Shown to
# the banned person on the login page, so it is addressed to them.
# Pre-filled reason texts by report reason and by what was reported:
# "yorum" (only comments), "anket" (only polls), None (both, or unknown).
SUGGESTED_REASONS = {
    "spam": {
        "yorum": "Spam veya reklam içerikli yorum yaptın.",
        "anket": "Spam veya reklam içerikli anket açtın.",
        None: "Spam veya reklam içerikli paylaşım yaptın.",
    },
    "hakaret": {
        "yorum": "Başka kullanıcılara hakaret veya taciz içeren yorum yaptın.",
        "anket": "Hakaret veya taciz içeren anket açtın.",
        None: "Başka kullanıcılara hakaret veya taciz içeren paylaşım yaptın.",
    },
    "uygunsuz": {
        "yorum": "Uygunsuz yorum yaptın.",
        "anket": "Uygunsuz içerikli anket açtın.",
        None: "Uygunsuz içerik paylaştın.",
    },
}
GENERIC_REASON = "Kullanım koşullarına aykırı davrandın."
GENERIC_REASONS = {
    "yorum": "Kullanım koşullarına aykırı yorum yaptın.",
    "anket": "Kullanım koşullarına aykırı anket açtın.",
    None: GENERIC_REASON,
}


def can_moderate(actor, target):
    return target.pk != actor.pk and not (target.is_staff or target.is_superuser)


def suggested_reason(report_reasons, kind=None):
    """Default text for the reason box: from the most common report reason,
    worded for what was reported (`kind`: "yorum", "anket" or None for both)."""
    kind = kind if kind in ("yorum", "anket") else None
    counts = Counter(r for r in report_reasons if r in SUGGESTED_REASONS)
    if not counts:
        return GENERIC_REASONS[kind]
    return SUGGESTED_REASONS[counts.most_common(1)[0][0]][kind]


def kind_of(reports):
    """"yorum" / "anket" when all (poll_id, comment_id) pairs are of one kind, else None."""
    kinds = {"yorum" if comment_id else "anket" for _, comment_id in reports}
    return kinds.pop() if len(kinds) == 1 else None


def clean_reason(text):
    """Trimmed, single-spaced, at most REASON_MAX_LENGTH; empty → the generic text."""
    text = " ".join((text or "").split())[:REASON_MAX_LENGTH]
    return text or GENERIC_REASON


def ban(target, days, reason="", now=None):
    """Ban for `days` days from now (replaces a running ban)."""
    if days not in BAN_DAYS:
        raise ValueError(f"unsupported ban length: {days}")
    target.banned_until = (now or timezone.now()) + timedelta(days=days)
    target.moderation_reason = clean_reason(reason)
    target.save(update_fields=["banned_until", "moderation_reason"])


def close(target, reason=""):
    """Close the account until a moderator reopens it."""
    target.is_active = False
    target.moderation_reason = clean_reason(reason)
    target.save(update_fields=["is_active", "moderation_reason"])


def lift(target):
    """End a ban and reopen a closed account."""
    target.is_active = True
    target.banned_until = None
    target.moderation_reason = ""
    target.save(update_fields=["is_active", "banned_until", "moderation_reason"])


def status(user, now=None):
    """("active" | "banned" | "closed", banned_until or None) for display."""
    now = now or timezone.now()
    if not user.is_active:
        return "closed", None
    if user.banned_until and user.banned_until > now:
        return "banned", user.banned_until
    return "active", None


def clear_expired_bans(now=None):
    """Forget ban end times that have passed (daily cron, privacy page retention)."""
    from .models import User

    # A closed account keeps its reason (it is still shown at login).
    User.objects.filter(banned_until__lte=now or timezone.now()).update(
        banned_until=None,
        moderation_reason=Case(When(is_active=False, then=F("moderation_reason")), default=Value("")),
    )


def delete_account(user):
    """Delete an account and everything that belongs to it, in one transaction.

    Used by the user's own deletion (accounts.views) and by the admin. Every
    model pointing at the user goes by ON DELETE CASCADE: their polls (with
    choices, all votes and comments on them and their reports), their votes,
    comments, reports and notifications. Rate-limit rows keyed by the user id
    have no foreign key, so they are removed here explicitly.
    """
    from .models import RateEvent
    from .views import USER_KEYED_SCOPES

    with transaction.atomic():
        RateEvent.objects.filter(key=str(user.pk), scope__in=USER_KEYED_SCOPES).delete()
        user.delete()
