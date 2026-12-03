from django.apps import AppConfig
from django.utils.translation import gettext_lazy as _


class AccountsConfig(AppConfig):
    name = 'accounts'
    verbose_name = _("Hesaplar")

    def ready(self):
        from django.contrib.auth.signals import user_login_failed

        from .throttle import on_login_failed

        # Covers every login form that calls authenticate(), including /admin/.
        user_login_failed.connect(on_login_failed, dispatch_uid="accounts.login_throttle")
