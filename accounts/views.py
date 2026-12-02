import hashlib
import logging

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model, login, logout, update_session_auth_hash
from django.core import signing
from django.core.exceptions import PermissionDenied
from django.utils.http import url_has_allowed_host_and_scheme
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import PasswordChangeForm
from django.contrib.auth import views as auth_views
from django.contrib.auth.views import LoginView
from django.db import IntegrityError, transaction
from django.http import Http404
from django.shortcuts import redirect, render
from django.core.mail import send_mail
from django.template.loader import render_to_string
from django.urls import reverse, reverse_lazy
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import throttle
from .forms import (AccountDeleteForm, AvatarForm, BioForm, LoginForm, RegisterForm,
                    ResetRequestForm, UsernameChangeForm)
from .models import RateEvent

logger = logging.getLogger(__name__)
User = get_user_model()


def register(request):
    if request.user.is_authenticated:
        return redirect("feed")
    form = RegisterForm(request.POST or None)
    ip_key = throttle.client_key(request)
    if request.method == "POST" and throttle.over_limit("signup", ip_key, settings.SIGNUP_RATE_LIMIT):
        form.is_valid()  # bind, then show only the limit message
        form.errors.clear()
        form.add_error(None, "Bu bağlantıdan çok fazla hesap açıldı. Lütfen daha sonra tekrar dene.")
        return render(request, "accounts/register.html", {"form": form}, status=429)
    if request.method == "POST" and throttle.over_limit(
            "signup-check", ip_key, settings.SIGNUP_CHECK_RATE_LIMIT):
        # Too many "address already has an account" answers: stop telling.
        form.is_valid()
        form.errors.clear()
        form.add_error(None, "Bu bağlantıdan çok fazla deneme yapıldı. Lütfen daha sonra tekrar dene.")
        return render(request, "accounts/register.html", {"form": form}, status=429)
    if request.method == "POST" and not form.is_valid() and form.has_error("email", "taken"):
        throttle.record("signup-check", ip_key)
    if request.method == "POST" and form.is_valid():
        try:
            # The form checks uniqueness, but two sign-ups can race past that
            # check; the database constraints then decide.
            with transaction.atomic():
                user = form.save()
        except IntegrityError:
            form.add_error(None, "Bu e-posta veya kullanıcı adı az önce alındı. Başka bir tane dene.")
        else:
            throttle.record("signup", ip_key)
            login(request, user, backend="accounts.backends.EmailBackend")
            if user.needs_email_verification:
                send_verification_email(request, user)
                messages.success(
                    request,
                    f"Hoş geldin @{user.username}! 🎉 E-posta adresine bir doğrulama linki "
                    "gönderdik. Anket açmak ve yorum yazmak için o linke tıkla.",
                )
            else:
                messages.success(request, f"Hoş geldin @{user.username}! 🎉")
            return redirect("feed")
    return render(request, "accounts/register.html", {"form": form})


class GuestLoginView(LoginView):
    template_name = "accounts/login.html"
    authentication_form = LoginForm
    redirect_authenticated_user = True

    def form_valid(self, form):
        messages.success(self.request, "Giriş yaptın. 👋")
        # Covers votes this account made elsewhere (or before the cookie existed).
        from polls.views import remember_account

        return remember_account(super().form_valid(form), form.get_user())

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["password_reset_enabled"] = settings.PASSWORD_RESET_ENABLED
        return context


class ResetEnabledMixin:
    """Password reset pages exist only where e-mail can be delivered."""

    def dispatch(self, request, *args, **kwargs):
        if not settings.PASSWORD_RESET_ENABLED:
            raise Http404
        return super().dispatch(request, *args, **kwargs)


class ResetRequestView(ResetEnabledMixin, auth_views.PasswordResetView):
    # The same "sent" page is shown whether or not the address has an account.
    form_class = ResetRequestForm
    template_name = "accounts/password_reset.html"
    email_template_name = "accounts/emails/password_reset.txt"
    subject_template_name = "accounts/emails/password_reset_subject.txt"
    success_url = reverse_lazy("password_reset_done")

    @property
    def extra_email_context(self):
        return {"minutes": settings.PASSWORD_RESET_TIMEOUT // 60}

    def form_valid(self, form):
        # Without limits anyone could flood an inbox with reset mails and use up
        # the SMTP account's daily quota (then verification mails stop too).
        ip_key = throttle.client_key(self.request)
        if throttle.over_limit("reset-ip", ip_key, settings.RESET_IP_RATE_LIMIT):
            form.add_error(None, "Bu bağlantıdan çok fazla sıfırlama isteği geldi. "
                                 "Lütfen daha sonra tekrar dene.")
            return self.render_to_response(self.get_context_data(form=form), status=429)
        throttle.record("reset-ip", ip_key)
        # Per address (hashed: the key column is 64 chars and holds no e-mail).
        # Over the limit the usual "sent" page appears, so nothing reveals
        # whether the address has an account; just no further mail goes out.
        email = form.cleaned_data["email"].strip().lower()
        mail_key = hashlib.sha256(email.encode()).hexdigest()
        if throttle.over_limit("reset-mail", mail_key, settings.RESET_MAIL_RATE_LIMIT):
            return redirect(self.get_success_url())
        throttle.record("reset-mail", mail_key)
        return super().form_valid(form)


class ResetSentView(ResetEnabledMixin, auth_views.PasswordResetDoneView):
    template_name = "accounts/password_reset_done.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["minutes"] = settings.PASSWORD_RESET_TIMEOUT // 60
        return context


class ResetConfirmView(ResetEnabledMixin, auth_views.PasswordResetConfirmView):
    template_name = "accounts/password_reset_confirm.html"
    success_url = reverse_lazy("password_reset_complete")

    def form_valid(self, form):
        response = super().form_valid(form)
        notify_password_changed(self.request, form.user)
        return response


def notify_password_changed(request, user):
    """Tell the account owner their password changed (no secrets in the mail).

    A delivery failure is logged and never undoes or blocks the change.
    """
    context = {
        "user": user,
        "changed_at": timezone.localtime(),
        "reset_url": request.build_absolute_uri(reverse("password_reset")),
    }
    subject = render_to_string("accounts/emails/password_changed_subject.txt", context)
    body = render_to_string("accounts/emails/password_changed.txt", context)
    try:
        send_mail(" ".join(subject.split()), body, None, [user.email])
    except Exception:
        logger.exception("Password-changed notification could not be sent")


class ResetCompleteView(ResetEnabledMixin, auth_views.PasswordResetCompleteView):
    template_name = "accounts/password_reset_complete.html"


USERNAME_SCOPE = "username"
# RateEvent scopes keyed by a user id; their rows go with the account.
USER_KEYED_SCOPES = (USERNAME_SCOPE, "verify-mail")


class _UsernameCooldown(Exception):
    pass


def _username_wait(user):
    """Seconds until this account may change its username again (0 = now)."""
    return throttle.seconds_until_free(
        USERNAME_SCOPE, str(user.pk), settings.USERNAME_CHANGE_COOLDOWN_SECONDS
    )


def _username_wait_message(seconds):
    return (f"Kullanıcı adını 12 saatte bir değiştirebilirsin. "
            f"Tekrar değiştirmek için {throttle.wait_text(seconds)} beklemelisin.")


def _delete_account(request, form):
    """Delete request.user and everything tied to it, then log out.

    Returns the redirect on success, None when the form shows errors instead.
    Every model pointing at the user (polls with their choices, votes and
    comments, the user's votes, comments, reports and notifications) is
    removed by ON DELETE CASCADE in the same transaction.
    """
    user = request.user
    if user.is_staff or user.is_superuser:
        # Admin accounts are removed in the admin, never by a stray form post.
        raise PermissionDenied
    # Guessing the password here counts towards the login lockout too.
    if throttle.is_locked(request):
        form.is_valid()  # bind, then replace any errors
        form.errors.clear()
        form.add_error(None, throttle.locked_message())
        return None
    if not form.is_valid():
        if form.has_error("password", "password_incorrect"):
            throttle.record_failure(request)
        return None

    email, username, pk = user.email, user.username, user.pk
    with transaction.atomic():
        RateEvent.objects.filter(key=str(pk), scope__in=USER_KEYED_SCOPES).delete()
        user.delete()
    logout(request)
    notify_account_deleted(email, username)
    messages.success(request, "Hesabın ve sana ait tüm içerik silindi. Görüşmek üzere!")
    response = redirect("feed")
    # The browser no longer belongs to an account (see polls.views.remember_account).
    from polls.views import ACCOUNT_COOKIE  # polls.views imports accounts, so import lazily

    response.delete_cookie(ACCOUNT_COOKIE)
    return response


def notify_account_deleted(email, username):
    """Tell the former owner their account is gone; a failure is only logged."""
    context = {"username": username, "deleted_at": timezone.localtime()}
    subject = render_to_string("accounts/emails/account_deleted_subject.txt", context)
    body = render_to_string("accounts/emails/account_deleted.txt", context)
    try:
        send_mail(" ".join(subject.split()), body, None, [email])
    except Exception:
        logger.exception("Account-deleted notification could not be sent")


@login_required
def account_settings(request):
    """Change username or password; each form posts its own `action`."""
    user = request.user
    action = request.POST.get("action") if request.method == "POST" else None

    username_form = UsernameChangeForm(user, request.POST if action == "username" else None)
    password_form = PasswordChangeForm(user, request.POST if action == "password" else None)

    username_wait = _username_wait(user)
    status = 200
    if action == "username" and username_form.is_valid():
        new = username_form.cleaned_data["username"]
        try:
            # Two people can race for the same name; the DB constraint decides.
            # Locking the user row makes a double submit wait for the first
            # one, which then counts towards the cooldown.
            with transaction.atomic():
                User.objects.select_for_update().filter(pk=user.pk).first()
                username_wait = _username_wait(user)
                if username_wait:
                    raise _UsernameCooldown
                user.username = new
                user.save(update_fields=["username"])
                throttle.record(USERNAME_SCOPE, str(user.pk))
        except _UsernameCooldown:
            user.refresh_from_db()
            status = 429
            username_form.add_error(None, _username_wait_message(username_wait))
        except IntegrityError:
            user.refresh_from_db()
            username_form.add_error("username", "Bu kullanıcı adı az önce alındı. Başka bir tane dene.")
        else:
            messages.success(request, f"Kullanıcı adın artık @{new}.")
            return redirect("account_settings")

    delete_form = AccountDeleteForm(user, request.POST if action == "delete" else None)
    if action == "delete":
        response = _delete_account(request, delete_form)
        if response:
            return response
        if delete_form.errors:
            status = 400

    if action == "password":
        # Guessing the current password counts towards the login lockout.
        if throttle.is_locked(request):
            password_form.is_valid()  # bind, then replace any errors
            password_form.errors.clear()
            password_form.add_error(None, throttle.locked_message())
        elif password_form.is_valid():
            password_form.save()
            # Keep this session; other sessions are logged out by the new hash.
            update_session_auth_hash(request, user)
            notify_password_changed(request, user)
            messages.success(request, "Parolan değişti. Diğer cihazlardaki oturumların kapatıldı.")
            return redirect("account_settings")
        elif password_form.has_error("old_password", "password_incorrect"):
            throttle.record_failure(request)

    return render(request, "accounts/settings.html", {
        "username_form": username_form,
        "password_form": password_form,
        "delete_form": delete_form,
        "can_delete_account": not (user.is_staff or user.is_superuser),
        "username_wait": throttle.wait_text(username_wait) if username_wait else "",
    }, status=status)


@require_POST
@login_required
def avatar_update(request):
    """Save the avatar picked on one's own profile page.

    Always edits request.user, so there is no way to target someone else.
    """
    form = AvatarForm(request.POST)
    if form.is_valid():
        request.user.avatar = form.cleaned_data["avatar"]
        request.user.save(update_fields=["avatar"])
        messages.success(request, "Avatarın güncellendi.")
    else:
        messages.error(request, "Listeden bir avatar seç.")
    return redirect("user_polls", username=request.user.username)


@require_POST
@login_required
def bio_update(request):
    """Save the profile text from the inline form on one's own profile page.

    Always edits request.user, so there is no way to target someone else.
    """
    form = BioForm(request.POST)
    if form.is_valid():
        request.user.bio = form.cleaned_data["bio"]
        request.user.save(update_fields=["bio"])
        messages.success(
            request, "Profil yazın kaydedildi." if request.user.bio else "Profil yazın kaldırıldı."
        )
    else:
        messages.error(request, " ".join(form.errors["bio"]))
    return redirect("user_polls", username=request.user.username)


VERIFY_SALT = "accounts.email-verify"


def make_verification_token(user):
    # Bound to the address, so a link only ever verifies the address it was sent to.
    return signing.dumps({"u": user.pk, "e": user.email}, salt=VERIFY_SALT)


def send_verification_email(request, user):
    """Mail the verification link. A delivery failure is logged, never raised."""
    link = request.build_absolute_uri(
        reverse("verify_email", args=[make_verification_token(user)])
    )
    context = {"user": user, "link": link,
               "days": settings.EMAIL_VERIFICATION_MAX_AGE // (24 * 60 * 60)}
    subject = render_to_string("accounts/emails/verify_email_subject.txt", context)
    body = render_to_string("accounts/emails/verify_email.txt", context)
    try:
        send_mail(" ".join(subject.split()), body, None, [user.email])
    except Exception:
        logger.exception("Verification mail could not be sent")
        return False
    return True


def verify_email(request, token):
    """Open the mailed link: marks the address as verified (repeat clicks are harmless)."""
    try:
        data = signing.loads(token, salt=VERIFY_SALT, max_age=settings.EMAIL_VERIFICATION_MAX_AGE)
    except signing.SignatureExpired:
        return render(request, "accounts/verify_failed.html", {"expired": True}, status=400)
    except signing.BadSignature:
        return render(request, "accounts/verify_failed.html", {"expired": False}, status=400)
    user = User.objects.filter(pk=data.get("u"), email__iexact=data.get("e", ""), is_active=True).first()
    if user is None:
        return render(request, "accounts/verify_failed.html", {"expired": False}, status=400)
    if not user.email_verified:
        user.email_verified = True
        user.save(update_fields=["email_verified"])
    messages.success(request, "E-posta adresin doğrulandı. ✅ Artık anket açıp yorum yazabilirsin.")
    return redirect("feed")


@require_POST
@login_required
def resend_verification(request):
    user = request.user
    back = request.POST.get("next", "")
    if not url_has_allowed_host_and_scheme(back, allowed_hosts={request.get_host()},
                                           require_https=request.is_secure()):
        back = reverse("feed")
    if not user.needs_email_verification:
        messages.info(request, "E-posta adresin zaten doğrulanmış.")
    elif throttle.over_limit("verify-mail", str(user.pk), settings.VERIFY_MAIL_RATE_LIMIT):
        messages.error(request, "Çok fazla doğrulama maili istedin. Lütfen daha sonra tekrar dene.")
    else:
        throttle.record("verify-mail", str(user.pk))
        if send_verification_email(request, user):
            # Never show the address itself (e-mail privacy rule).
            messages.success(request, "Doğrulama linkini e-posta adresine tekrar gönderdik.")
        else:
            messages.error(request, "Mail şu an gönderilemedi. Lütfen biraz sonra tekrar dene.")
    return redirect(back)


@require_POST
def logout_view(request):
    if request.user.is_authenticated:
        logout(request)
        messages.success(request, "Çıkış yaptın. Görüşmek üzere!")
    return redirect("feed")
