import logging

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login, logout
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

from .forms import LoginForm, RegisterForm, ResetRequestForm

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


@require_POST
def logout_view(request):
    if request.user.is_authenticated:
        logout(request)
        messages.success(request, "Çıkış yaptın. Görüşmek üzere!")
    return redirect("feed")
