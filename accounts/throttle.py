"""Lock an IP out of logging in after too many wrong passwords.

The counter lives in the database (`LoginAttempt`): on Vercel each request may
run on a different serverless instance, so an in-memory counter would not work.

A successful login deliberately does NOT reset the counter, otherwise an
attacker could reset it by logging into (or registering) an account of their
own between guesses. The count is forgotten after FAILURE_WINDOW without a
new failure.
"""
import ipaddress
import math
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

# Failures further apart than this start a new count.
FAILURE_WINDOW = timedelta(minutes=15)
# Rows untouched for this long are deleted.
RETENTION = timedelta(days=1)


def locked_message():
    minutes = settings.LOGIN_LOCKOUT_SECONDS // 60
    return f"Çok fazla hatalı giriş denemesi. {minutes} dakika sonra tekrar dene."


def client_key(request):
    """The caller's IP (IPv6: its /64 network), or None if it can't be determined."""
    raw = ""
    if settings.TRUST_X_FORWARDED_FOR:  # see config/settings.py
        raw = request.META.get("HTTP_X_FORWARDED_FOR", "").split(",")[0].strip()
    raw = raw or request.META.get("REMOTE_ADDR", "")
    try:
        ip = ipaddress.ip_address(raw)
    except ValueError:
        return None
    if ip.version == 6:
        # A single IPv6 user usually controls a whole /64.
        return str(ipaddress.ip_network(f"{ip}/64", strict=False))
    return str(ip)


def is_locked(request):
    from .models import LoginAttempt

    key = client_key(request)
    if key is None:
        return False
    return LoginAttempt.objects.filter(key=key, locked_until__gt=timezone.now()).exists()


def record_failure(request):
    from .models import LoginAttempt

    key = client_key(request) if request is not None else None
    if key is None:
        return
    now = timezone.now()
    with transaction.atomic():
        attempt, _ = LoginAttempt.objects.select_for_update().get_or_create(
            key=key, defaults={"last_failure_at": now}
        )
        if attempt.locked_until and attempt.locked_until > now:
            return
        if now - attempt.last_failure_at > FAILURE_WINDOW:
            attempt.failures = 0
        attempt.failures += 1
        attempt.last_failure_at = now
        if attempt.failures >= settings.LOGIN_MAX_FAILURES:
            attempt.failures = 0
            attempt.locked_until = now + timedelta(seconds=settings.LOGIN_LOCKOUT_SECONDS)
        attempt.save()
    LoginAttempt.objects.filter(last_failure_at__lt=now - RETENTION).delete()


def prune_old():
    """Delete counters older than RETENTION, whatever their scope.

    Writes prune as they go, but a scope or IP that goes quiet would keep its
    last rows; the daily /saglik/ cron calls this so the privacy page's
    retention promise holds even then.
    """
    from .models import LoginAttempt, RateEvent

    cutoff = timezone.now() - RETENTION
    LoginAttempt.objects.filter(last_failure_at__lt=cutoff).delete()
    RateEvent.objects.filter(created_at__lt=cutoff).delete()


def on_login_failed(sender, credentials, request=None, **kwargs):
    record_failure(request)


# --- Sliding-window rate limits (votes, sign-ups, verification mails) -------
#
# The check and the record are two steps, so a burst of parallel requests can
# overshoot a limit by a few. That is acceptable here: the goal is to stop
# repeated cookie-clearing and bulk sign-ups, not to count exactly.

def over_limit(scope, key, limit):
    """True if `key` already did `scope` `limit[0]` times within the last `limit[1]` seconds."""
    from .models import RateEvent

    if key is None:
        return False
    count, seconds = limit
    since = timezone.now() - timedelta(seconds=seconds)
    return RateEvent.objects.filter(scope=scope, key=key, created_at__gt=since).count() >= count


def record(scope, key):
    from .models import RateEvent

    if key is None:
        return
    now = timezone.now()
    RateEvent.objects.create(scope=scope, key=key, created_at=now)
    # Every window is at most an hour; a day of history is plenty.
    RateEvent.objects.filter(scope=scope, created_at__lt=now - RETENTION).delete()


def seconds_until_free(scope, key, window):
    """Seconds until `key`'s latest `scope` event is older than `window` seconds (0 if it is)."""
    from .models import RateEvent

    if key is None:
        return 0
    latest = (RateEvent.objects.filter(scope=scope, key=key)
              .order_by("-created_at").values_list("created_at", flat=True).first())
    if latest is None:
        return 0
    left = (latest + timedelta(seconds=window) - timezone.now()).total_seconds()
    return max(0, math.ceil(left))


def wait_text(seconds):
    """'11 saat 5 dakika', '3 saat', '20 dakika' (minutes rounded up)."""
    minutes = max(1, math.ceil(seconds / 60))
    hours, minutes = divmod(minutes, 60)
    if not hours:
        return f"{minutes} dakika"
    return f"{hours} saat {minutes} dakika" if minutes else f"{hours} saat"


def minutes_text(seconds):
    minutes = max(1, seconds // 60)
    return f"{minutes} dakika"
