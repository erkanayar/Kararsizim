from django.contrib import admin, messages
from django.contrib.auth.admin import UserAdmin
from django.db.models import Count, Q
from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html
from django.utils.translation import gettext as _g
from django.utils.translation import gettext_lazy as _
from django.utils.translation import ngettext

from config.admin_site import VotesFollowOnDeleteMixin

from .models import LoginAttempt, User


@admin.register(User)
class CustomUserAdmin(VotesFollowOnDeleteMixin, UserAdmin):
    # No e-mail column: addresses are found with the search box (e.g. for a
    # KVKK request) and shown only on the account's own page.
    list_display = (
        "username", "email_verified", "is_active", "is_staff",
        "poll_count", "comment_count", "last_login", "date_joined", "site_link",
    )
    list_filter = ("is_active", "email_verified", "is_staff", "date_joined")
    search_fields = ("username", "email")
    ordering = ("-date_joined",)
    readonly_fields = ("last_login", "date_joined")
    fieldsets = (
        (None, {"fields": ("email", "email_verified", "username", "bio", "avatar", "password")}),
        (_("Yetkiler"), {"fields": ("is_active", "is_staff", "is_superuser", "groups", "user_permissions")}),
        (_("Tarihler"), {"fields": ("last_login", "date_joined")}),
    )
    add_fieldsets = (
        (None, {"classes": ("wide",), "fields": ("email", "username", "password1", "password2")}),
    )
    actions = ["suspend", "reactivate", "mark_email_verified"]

    def get_queryset(self, request):
        # Subquery-free counts: distinct keeps the two joins from multiplying each other.
        return super().get_queryset(request).annotate(
            _poll_count=Count("polls", distinct=True),
            _comment_count=Count("comments", distinct=True),
        )

    @admin.display(description=_("anketler"), ordering="_poll_count")
    def poll_count(self, obj):
        return obj._poll_count

    @admin.display(description=_("yorumlar"), ordering="_comment_count")
    def comment_count(self, obj):
        return obj._comment_count

    @admin.display(description=_("sitede"))
    def site_link(self, obj):
        url = reverse("user_polls", args=[obj.username])
        return format_html('<a href="{}" target="_blank" rel="noopener">{}</a>', url, _g("profil"))

    @admin.action(description=_("Seçili hesapları askıya al (giriş yapamazlar)"))
    def suspend(self, request, queryset):
        """Deactivate accounts. Their open sessions stop working at once, since the
        backend no longer returns inactive users. Never one's own account or a
        superuser (that would lock the site's owners out)."""
        skipped = queryset.filter(Q(pk=request.user.pk) | Q(is_superuser=True)).count()
        count = queryset.exclude(pk=request.user.pk).exclude(is_superuser=True).update(is_active=False)
        self.message_user(request, ngettext(
            "%(count)d hesap askıya alındı.", "%(count)d hesap askıya alındı.", count,
        ) % {"count": count}, messages.SUCCESS)
        if skipped:
            self.message_user(request, _g(
                "Kendi hesabın ve süper kullanıcılar askıya alınamaz; %(count)d hesap atlandı."
            ) % {"count": skipped}, messages.WARNING)

    @admin.action(description=_("Seçili hesapların askısını kaldır"))
    def reactivate(self, request, queryset):
        count = queryset.update(is_active=True)
        self.message_user(request, ngettext(
            "%(count)d hesap yeniden açıldı.", "%(count)d hesap yeniden açıldı.", count,
        ) % {"count": count}, messages.SUCCESS)

    @admin.action(description=_("Seçili hesapların e-postasını doğrulanmış say"))
    def mark_email_verified(self, request, queryset):
        count = queryset.update(email_verified=True)
        self.message_user(request, ngettext(
            "%(count)d hesabın e-postası doğrulanmış sayıldı.",
            "%(count)d hesabın e-postası doğrulanmış sayıldı.", count,
        ) % {"count": count}, messages.SUCCESS)


class LockedFilter(admin.SimpleListFilter):
    title = _("durum")
    parameter_name = "kilit"

    def lookups(self, request, model_admin):
        return [("var", _("Şu an kilitli")), ("yok", _("Kilitli değil"))]

    def queryset(self, request, queryset):
        now = timezone.now()
        if self.value() == "var":
            return queryset.filter(locked_until__gt=now)
        if self.value() == "yok":
            return queryset.exclude(locked_until__gt=now)
        return queryset


@admin.register(LoginAttempt)
class LoginAttemptAdmin(admin.ModelAdmin):
    # Deleting a row unlocks that IP at once (the "unlock" action does just that).
    list_display = ("key", "failures", "last_failure_at", "locked_until", "is_locked")
    list_filter = (LockedFilter,)
    search_fields = ("key",)
    ordering = ("-last_failure_at",)
    actions = ["unlock"]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    @admin.display(description=_("kilitli"), boolean=True)
    def is_locked(self, obj):
        return bool(obj.locked_until and obj.locked_until > timezone.now())

    @admin.action(description=_("Seçili IP'lerin kilidini kaldır"), permissions=["delete"])
    def unlock(self, request, queryset):
        count, _detail = queryset.delete()
        self.message_user(request, ngettext(
            "%(count)d IP'nin kilidi kaldırıldı.", "%(count)d IP'nin kilidi kaldırıldı.", count,
        ) % {"count": count}, messages.SUCCESS)
