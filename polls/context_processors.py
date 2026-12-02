from django.utils.functional import SimpleLazyObject

from .models import Notification


def notifications(request):
    """`unread_notifications`: the logged-in visitor's unread count for the header.

    Lazy, so the query only runs when a template actually shows the badge
    (pages that do not extend base.html, and guests, pay nothing).
    """
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return {}
    return {
        "unread_notifications": SimpleLazyObject(
            lambda: Notification.objects.filter(recipient=user, read_at__isnull=True).count()
        )
    }
