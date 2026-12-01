import re

from django.contrib.auth.models import AbstractUser, UserManager
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models.functions import Lower

USERNAME_RE = re.compile(r"^[A-Za-z0-9_.]{3,30}$")
# Profile text limit enforced by the forms. The column itself stays at 300
# (BIO_COLUMN_LENGTH) so lowering the limit needed no migration and texts
# saved under the old 300 limit are never cut.
BIO_MAX_LENGTH = 150
BIO_COLUMN_LENGTH = 300


def validate_username(value):
    if not USERNAME_RE.match(value):
        raise ValidationError(
            "Kullanıcı adı 3-30 karakter olmalı; yalnızca harf, rakam, _ ve . içerebilir."
        )


class CustomUserManager(UserManager):
    def create_user(self, username=None, email=None, password=None, **extra):
        if email:
            email = email.strip().lower()
        return super().create_user(username, email, password, **extra)

    def create_superuser(self, username=None, email=None, password=None, **extra):
        if email:
            email = email.strip().lower()
        return super().create_superuser(username, email, password, **extra)

    def get_by_natural_key(self, email):
        return self.get(email__iexact=email)


class User(AbstractUser):
    username = models.CharField(
        "kullanıcı adı", max_length=30, validators=[validate_username],
        error_messages={"unique": "Bu kullanıcı adı zaten alınmış."},
    )
    email = models.EmailField(
        "e-posta", unique=True,
        error_messages={"unique": "Bu e-posta ile zaten bir hesap var."},
    )
    # Optional public "about me" text shown on the profile page (plain text).
    bio = models.CharField("profil yazısı", max_length=BIO_COLUMN_LENGTH, blank=True, default="")

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = ["username"]

    objects = CustomUserManager()

    class Meta:
        constraints = [
            models.UniqueConstraint(Lower("username"), name="unique_username_ci"),
        ]

    def save(self, *args, **kwargs):
        if self.email:
            self.email = self.email.strip().lower()
        super().save(*args, **kwargs)

    @property
    def avatar_slot(self):
        """Avatar colour 1-5, the same formula as the feed and profile pages."""
        return (self.pk % 5) + 1 if self.pk else 1

    def validate_unique(self, exclude=None):
        super().validate_unique(exclude)
        if exclude and "username" in exclude:
            return
        qs = User.objects.filter(username__iexact=self.username).exclude(pk=self.pk)
        if qs.exists():
            raise ValidationError({"username": "Bu kullanıcı adı zaten alınmış."})


class LoginAttempt(models.Model):
    """Failed-login counter per client IP (IPv6: per /64), see accounts.throttle."""

    key = models.CharField(max_length=50, unique=True)
    failures = models.PositiveSmallIntegerField(default=0)
    last_failure_at = models.DateTimeField(db_index=True)
    locked_until = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return self.key
