from django.contrib.auth import get_user_model
from django.contrib.auth.backends import ModelBackend

from . import throttle


class EmailBackend(ModelBackend):
    """Authenticate with a case-insensitive e-mail address."""

    def authenticate(self, request, username=None, password=None, **kwargs):
        email = username or kwargs.get("email")
        if not email or not password:
            return None
        # Locked-out IPs can't log in anywhere, /admin/ included.
        if request is not None and throttle.is_locked(request):
            return None
        User = get_user_model()
        try:
            user = User.objects.get(email__iexact=email.strip())
        except User.DoesNotExist:
            User().set_password(password)  # timing equalisation
            return None
        if user.check_password(password) and self.user_can_authenticate(user):
            return user
        return None

    def user_can_authenticate(self, user):
        # Also used by get_user(), so a ban or a closed account ends sessions
        # that are already open on the next request.
        return super().user_can_authenticate(user) and not getattr(user, "is_banned", False)
