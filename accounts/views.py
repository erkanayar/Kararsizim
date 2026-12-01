import logging

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login, logout, update_session_auth_hash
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
from .forms import BioForm, LoginForm, RegisterForm, ResetRequestForm, UsernameChangeForm

logger = logging.getLogger(__name__)


def register(request):
    if request.user.is_authenticated:
        return redirect("feed")
    form = RegisterForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            # The form checks uniqueness, but two sign-ups can race past that
            # check; the database constraints then decide.
            with transaction.atomic():
                user = form.save()
        except IntegrityError:
            form.add_error(None, "Bu e-posta veya kullanıcı adı az önce alındı. Başka bir tane dene.")
        else:
            login(request, user, backend="accounts.backends.EmailBackend")
            messages.success(request, f"Hoş geldin @{user.username}! 🎉")
            return redirect("feed")
    return render(request, "accounts/register.html", {"form": form})


class GuestLoginView(LoginView):
    template_name = "accounts/login.html"
    authentication_form = LoginForm
    redirect_authenticated_user = True

    def form_valid(self, form):
        messages.success(self.request, "Giriş yaptın. 👋")
        return super().form_valid(form)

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


@login_required
def account_settings(request):
    """Change username or password; each form posts its own `action`."""
    user = request.user
    action = request.POST.get("action") if request.method == "POST" else None
    username_form = UsernameChangeForm(user, request.POST if action == "username" else None)
    password_form = PasswordChangeForm(user, request.POST if action == "password" else None)

    if action == "username" and username_form.is_valid():
        new = username_form.cleaned_data["username"]
        try:
            # Two people can race for the same name; the DB constraint decides.
            with transaction.atomic():
                user.username = new
                user.save(update_fields=["username"])
        except IntegrityError:
            user.refresh_from_db()
            username_form.add_error("username", "Bu kullanıcı adı az önce alındı. Başka bir tane dene.")
        else:
            messages.success(request, f"Kullanıcı adın artık @{new}.")
            return redirect("account_settings")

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
    })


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


@require_POST
def logout_view(request):
    if request.user.is_authenticated:
        logout(request)
        messages.success(request, "Çıkış yaptın. Görüşmek üzere!")
    return redirect("feed")
