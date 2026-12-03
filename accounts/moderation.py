"""Moderator actions on accounts, shared by the report review page and the user admin.

A temporary ban (User.banned_until) and a closed account (is_active=False)
both stop logins and end open sessions at once (EmailBackend.user_can_authenticate).
Staff and superusers are never banned or closed here, nor is the moderator's
own account: that could lock the site's owners out.
"""
from datetime import timedelta

from django.utils import timezone

BAN_DAYS = (1, 3, 7, 30)  # user's decision


def can_moderate(actor, target):
    return target.pk != actor.pk and not (target.is_staff or target.is_superuser)


def ban(target, days, now=None):
    """Ban for `days` days from now (replaces a running ban)."""
    if days not in BAN_DAYS:
        raise ValueError(f"unsupported ban length: {days}")
    target.banned_until = (now or timezone.now()) + timedelta(days=days)
    target.save(update_fields=["banned_until"])


def close(target):
    """Close the account until a moderator reopens it."""
    target.is_active = False
    target.save(update_fields=["is_active"])


def lift(target):
    """End a ban and reopen a closed account."""
    target.is_active = True
    target.banned_until = None
    target.save(update_fields=["is_active", "banned_until"])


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

    User.objects.filter(banned_until__lte=now or timezone.now()).update(banned_until=None)
