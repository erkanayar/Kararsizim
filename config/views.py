import hmac
import logging

from django.conf import settings
from django.http import JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from django.shortcuts import render

from accounts import moderation, throttle
from polls.models import Poll

from .admin_site import prune_admin_log

logger = logging.getLogger(__name__)


@never_cache
@require_GET
def health(request):
    """Daily keep-alive, called by the Vercel cron job in vercel.json.

    The free Supabase plan pauses a project after a week without database
    requests, which would take the site down; one tiny query a day prevents
    that. It returns nothing about the data.

    If CRON_SECRET is set (Vercel then sends it as a bearer token), only
    callers that know it are served.
    """
    secret = settings.CRON_SECRET
    if secret:
        sent = request.headers.get("Authorization", "")
        if not hmac.compare_digest(sent, f"Bearer {secret}"):
            return JsonResponse({"ok": False}, status=401)
    try:
        Poll.objects.exists()
        # Also the daily clean-up of security counters (IPs, hashed addresses),
        # see the retention section of the privacy page.
        throttle.prune_old()
        # And of the admin's change history (kept 90 days, privacy page).
        prune_admin_log()
        # And ban end times that have passed (privacy page).
        moderation.clear_expired_bans()
    except Exception:
        logger.exception("Health check could not reach the database")
        return JsonResponse({"ok": False}, status=503)
    return JsonResponse({"ok": True})


LEGAL_PAGES = {
    "privacy": "legal/privacy.html",
    "terms": "legal/terms.html",
    "contact": "legal/contact.html",
}


def legal_page(request, page):
    """Privacy / KVKK notice, terms of use and contact page (static texts)."""
    return render(request, LEGAL_PAGES[page], {
        "owner_name": settings.SITE_OWNER_NAME,
        "contact_email": settings.CONTACT_EMAIL,
        "updated": settings.LEGAL_UPDATED,
    })
