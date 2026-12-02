from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from .models import LoginAttempt, User


@admin.register(User)
class CustomUserAdmin(UserAdmin):
    list_display = ("username", "email", "email_verified", "is_staff", "date_joined")
    list_filter = ("email_verified", "is_staff", "is_active")
    search_fields = ("username", "email")
    ordering = ("-date_joined",)
    fieldsets = (
        (None, {"fields": ("email", "email_verified", "username", "avatar", "password")}),
        ("Yetkiler", {"fields": ("is_active", "is_staff", "is_superuser", "groups", "user_permissions")}),
        ("Tarihler", {"fields": ("last_login", "date_joined")}),
    )
    add_fieldsets = (
        (None, {"classes": ("wide",), "fields": ("email", "username", "password1", "password2")}),
    )


@admin.register(LoginAttempt)
class LoginAttemptAdmin(admin.ModelAdmin):
    # Delete a row here to unlock an IP early.
    list_display = ("key", "failures", "last_failure_at", "locked_until")
    search_fields = ("key",)
