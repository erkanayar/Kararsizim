from django.contrib import admin, messages
from django.contrib.auth.admin import UserAdmin
from django.contrib.auth.models import Group
from django.core.exceptions import PermissionDenied
from django.db.models import Count, Q
from django.http import HttpResponseBadRequest, HttpResponseRedirect
from django.shortcuts import get_object_or_404
from django.urls import path, reverse
from django.utils import timezone
from django.utils.formats import date_format
from django.utils.html import format_html
from django.utils.translation import gettext as _g
from django.utils.translation import gettext_lazy as _
from django.utils.translation import ngettext

from config.admin_site import VotesFollowOnDeleteMixin
from polls.models import Report

from . import moderation
from .models import LoginAttempt, User

# Groups are not used (one owner, a few staff at most); hiding them keeps the menu short.
admin.site.unregister(Group)


class AccountStatusFilter(admin.SimpleListFilter):
    title = _("hesap durumu")
    parameter_name = "hesap"

    def lookups(self, request, model_admin):
        return [("aktif", _("Aktif")), ("engelli", _("Geçici engelli")), ("kapali", _("Kapalı"))]

    def queryset(self, request, queryset):
        now = timezone.now()
        if self.value() == "aktif":
            return queryset.filter(is_active=True).exclude(banned_until__gt=now)
        if self.value() == "engelli":
            return queryset.filter(is_active=True, banned_until__gt=now)
        if self.value() == "kapali":
            return queryset.filter(is_active=False)
        return queryset


@admin.register(User)
class CustomUserAdmin(VotesFollowOnDeleteMixin, UserAdmin):
    # No e-mail column: addresses are found with the search box (e.g. for a
    # KVKK request) and shown only on the account's own page.
    list_display = (
        "username", "account_status", "email_verified", "is_staff",
        "poll_count", "comment_count", "last_login", "date_joined", "site_link",
    )
    list_filter = (AccountStatusFilter, "email_verified", "is_staff", "date_joined")
    search_fields = ("username", "email")
    ordering = ("-date_joined",)
    readonly_fields = ("last_login", "date_joined")
    fieldsets = (
        (None, {"fields": ("email", "email_verified", "username", "bio", "avatar", "password")}),
        (_("Yetkiler"), {"fields": ("is_active", "banned_until", "moderation_reason", "is_staff", "is_superuser", "user_permissions")}),
        (_("Tarihler"), {"fields": ("last_login", "date_joined")}),
    )
    add_fieldsets = (
        (None, {"classes": ("wide",), "fields": ("email", "username", "password1", "password2")}),
    )
    actions = ["suspend", "reactivate", "mark_email_verified"]
    change_form_template = "admin/accounts/user/change_form.html"

    def delete_model(self, request, obj):
        moderation.delete_account(obj)

    def delete_queryset(self, request, queryset):
        for user in queryset:
            moderation.delete_account(user)

    def get_urls(self):
        view = self.admin_site.admin_view(self.moderate_view)
        return [
            path("<int:pk>/moderasyon/", view, name="accounts_user_moderate"),
        ] + super().get_urls()

    def change_view(self, request, object_id, form_url="", extra_context=None):
        target = self.get_object(request, object_id)
        extra = {}
        if target is not None:
            state, until = moderation.status(target)
            reports = list(
                Report.objects.filter(Q(poll__author=target) | Q(comment__author=target))
                .values_list("reason", "poll_id", "comment_id"))
            extra = {
                "mod_state": state,
                "mod_until": until,
                "mod_allowed": moderation.can_moderate(request.user, target)
                    and self.has_change_permission(request, target),
                "mod_url": reverse("admin:accounts_user_moderate", args=[target.pk]),
                "ban_days": moderation.BAN_DAYS,
                "reason_max": moderation.REASON_MAX_LENGTH,
                "mod_reason": target.moderation_reason,
                "can_delete_account": moderation.can_moderate(request.user, target)
                    and self.has_delete_permission(request, target),
                "del_polls": target.polls.count(),
                "del_comments": target.comments.count(),
                "suggested_reason": moderation.suggested_reason(
                    [r for r, _p, _c in reports], moderation.kind_of((p, c) for _r, p, c in reports)),
            }
        return super().change_view(request, object_id, form_url, {**extra, **(extra_context or {})})

    def moderate_view(self, request, pk):
        """POST only: ban (days), close or lift, from the box on the change page."""
        target = get_object_or_404(User, pk=pk)
        if request.method != "POST":
            return HttpResponseRedirect(reverse("admin:accounts_user_change", args=[pk]))
        if not (self.has_change_permission(request, target)
                and moderation.can_moderate(request.user, target)):
            raise PermissionDenied
        action = request.POST.get("action")
        if action == "delete_account":
            if not self.has_delete_permission(request, target):
                raise PermissionDenied
            name = target.username
            self.log_deletions(request, User.objects.filter(pk=target.pk))  # before the row goes
            moderation.delete_account(target)
            self.message_user(request, _g("@%(user)s hesabı ve ona ait her şey silindi.") % {"user": name},
                              messages.SUCCESS)
            return HttpResponseRedirect(reverse("admin:accounts_user_changelist"))
        if action == "ban":
            try:
                days = int(request.POST.get("days", ""))
                moderation.ban(target, days, request.POST.get("reason", ""))
            except ValueError:
                return HttpResponseBadRequest()
            self.message_user(request, _g(
                "@%(user)s %(days)d gün engellendi (%(until)s tarihine kadar)."
            ) % {"user": target.username, "days": days,
                 "until": date_format(timezone.localtime(target.banned_until), "j F Y H:i")},
                messages.SUCCESS)
        elif action == "close":
            moderation.close(target, request.POST.get("reason", ""))
            self.message_user(request, _g("@%(user)s hesabı kapatıldı.") % {"user": target.username},
                              messages.SUCCESS)
        elif action == "lift":
            moderation.lift(target)
            self.message_user(request, _g("@%(user)s hesabı yeniden açıldı.") % {"user": target.username},
                              messages.SUCCESS)
        else:
            return HttpResponseBadRequest()
        return HttpResponseRedirect(reverse("admin:accounts_user_change", args=[pk]))

    @admin.display(description=_("hesap durumu"), ordering="is_active")
    def account_status(self, obj):
        state, until = moderation.status(obj)
        if state == "closed":
            return _g("Kapalı")
        if state == "banned":
            return _g("%(until)s tarihine kadar engelli") % {
                "until": date_format(timezone.localtime(until), "j F Y H:i")}
        return _g("Aktif")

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

    @admin.action(description=_("Seçili hesapları kapat (giriş yapamazlar)"))
    def suspend(self, request, queryset):
        """Close accounts. Their open sessions stop working at once, since the
        backend no longer returns inactive users. Never one's own account, staff
        or a superuser (accounts.moderation.can_moderate)."""
        protected = Q(pk=request.user.pk) | Q(is_staff=True) | Q(is_superuser=True)
        skipped = queryset.filter(protected).count()
        count = queryset.exclude(protected).update(
            is_active=False, moderation_reason=moderation.GENERIC_REASON)
        self.message_user(request, ngettext(
            "%(count)d hesap kapatıldı.", "%(count)d hesap kapatıldı.", count,
        ) % {"count": count}, messages.SUCCESS)
        if skipped:
            self.message_user(request, _g(
                "Kendi hesabın ve yönetici hesapları kapatılamaz; %(count)d hesap atlandı."
            ) % {"count": skipped}, messages.WARNING)

    @admin.action(description=_("Seçili hesapları yeniden aç (engel de kalkar)"))
    def reactivate(self, request, queryset):
        count = queryset.filter(Q(is_active=False) | Q(banned_until__isnull=False)).update(
            is_active=True, banned_until=None, moderation_reason="")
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
