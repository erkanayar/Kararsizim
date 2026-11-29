from django.contrib import messages
from django.contrib.auth import login, logout
from django.contrib.auth.views import LoginView
from django.db import IntegrityError, transaction
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from .forms import LoginForm, RegisterForm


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


@require_POST
def logout_view(request):
    if request.user.is_authenticated:
        logout(request)
        messages.success(request, "Çıkış yaptın. Görüşmek üzere!")
    return redirect("feed")
