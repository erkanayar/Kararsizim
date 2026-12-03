"""Moderator actions on accounts, shared by the report review page and the user admin.

A temporary ban (User.banned_until) and a closed account (is_active=False)
both stop logins and end open sessions at once (EmailBackend.user_can_authenticate).
Staff and superusers are never banned or closed here, nor is the moderator's
own account: that could lock the site's owners out.
"""
from collections import Counter
from datetime import timedelta

from django.db.models import Case, F, Value, When
from django.utils import timezone

BAN_DAYS = (1, 3, 7, 30)  # user's decision
REASON_MAX_LENGTH = 300  # User.moderation_reason

# Suggested reason per report reason (polls.Report.REASONS), filled into the
# reason box so the moderator can send it as is (user's decision). Shown to
# the banned person on the login page, so it is addressed to them.
SUGGESTED_REASONS = {
    "spam": "Spam veya reklam içerikli paylaşım yaptın.",
    "hakaret": "Başka kullanıcılara hakaret veya taciz içeren paylaşım yaptın.",
    "uygunsuz": "Uygunsuz içerik paylaştın.",
}
GENERIC_REASON = "Kullanım koşullarına aykırı davrandın."


def can_moderate(actor, target):
    return target.pk != actor.pk and not (target.is_staff or target.is_superuser)


def suggested_reason(report_reasons):
    """Default text for the reason box: from the most common report reason."""
    counts = Counter(r for r in report_reasons if r in SUGGESTED_REASONS)
    if not counts:
        return GENERIC_REASON
    return SUGGESTED_REASONS[counts.most_common(1)[0][0]]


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
