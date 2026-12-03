import re

from django.conf import settings
from django.contrib.auth.models import AbstractUser, UserManager
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models.functions import Lower
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

USERNAME_RE = re.compile(r"^[A-Za-z0-9_.]{3,30}$")
# Profile text limit enforced by the forms. The column itself stays at 300
# (BIO_COLUMN_LENGTH) so lowering the limit needed no migration and texts
# saved under the old 300 limit are never cut.
BIO_MAX_LENGTH = 150
BIO_COLUMN_LENGTH = 300

# Preset avatars a user may pick (user's decision: no uploads). Each key is a
# file in static/img/avatars/<key>.svg, drawn for this project. Keys are
# stored in the database, so never rename one. Adding one needs no migration:
# the column has no choices; AvatarForm and User.avatar_path check the keys.
HUMAN_AVATARS = [
    ("genc", "Kısa saç"),
    ("dalgali", "Dalgalı saç"),
    ("kivircik", "Kıvırcık saç"),
    ("basortulu", "Başörtülü"),
    ("sakalli", "Sakallı"),
    ("biyikli", "Bıyıklı"),
    ("yasli", "Beyaz saçlı"),
    ("kapusonlu", "Kapüşonlu"),
]
ANIMAL_AVATARS = [
    ("kedi", "Kedi"),
    ("kopek", "Köpek"),
    ("tilki", "Tilki"),
    ("baykus", "Baykuş"),
    ("panda", "Panda"),
    ("tavsan", "Tavşan"),
    ("ayi", "Ayı"),
    ("penguen", "Penguen"),
]
# Shown as two groups in the picker on one's own profile.
AVATAR_GROUPS = [("İnsanlar", HUMAN_AVATARS), ("Hayvanlar", ANIMAL_AVATARS)]
AVATARS = HUMAN_AVATARS + ANIMAL_AVATARS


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
        # Made on the command line by the site owner, so no mail round trip.
        extra.setdefault("email_verified", True)
        return super().create_superuser(username, email, password, **extra)

    def get_by_natural_key(self, email):
        return self.get(email__iexact=email)


class User(AbstractUser):
    username = models.CharField(
        _("kullanıcı adı"), max_length=30, validators=[validate_username],
        error_messages={"unique": "Bu kullanıcı adı zaten alınmış."},
    )
    email = models.EmailField(
        _("e-posta"), unique=True,
        error_messages={"unique": "Bu e-posta ile zaten bir hesap var."},
    )
    # Optional public "about me" text shown on the profile page (plain text).
    bio = models.CharField(_("profil yazısı"), max_length=BIO_COLUMN_LENGTH, blank=True, default="")
    # Set by the link mailed at sign-up. Accounts that existed before e-mail
    # verification was introduced were marked verified by the migration.
    # db_default keeps inserts from older code (during a deploy) working.
    email_verified = models.BooleanField(_("e-posta doğrulandı"), default=False, db_default=False)
    # One of AVATARS, or "" for the coloured initial. db_default keeps inserts
    # from older code (during a deploy) working.
    avatar = models.CharField(_("avatar"), max_length=20, blank=True, default="", db_default="")
    # Temporary ban set by a moderator (accounts.moderation): until this moment
    # the account can't log in and open sessions stop working. NULL = not
    # banned; the daily cron clears past values. Nullable, so inserts from
    # older code during a deploy still work.
    banned_until = models.DateTimeField(_("engel bitişi"), null=True, blank=True)
    # Why the account was banned or closed, shown to its owner on the login
    # page (after a correct password). Cleared when the ban ends or is lifted.
    # db_default, so inserts from older code during a deploy still work.
    moderation_reason = models.CharField(
        _("engel sebebi"), max_length=300, blank=True, default="", db_default="",
    )

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = ["username"]

    objects = CustomUserManager()

    class Meta:
        verbose_name = _("kullanıcı")
        verbose_name_plural = _("kullanıcılar")
        constraints = [
            models.UniqueConstraint(Lower("username"), name="unique_username_ci"),
        ]

    def __str__(self):
        # The public name. Django would use the e-mail (USERNAME_FIELD), which
        # would then show up wherever a user is printed, the admin included.
        return f"@{self.username}"

    def save(self, *args, **kwargs):
        if self.email:
            self.email = self.email.strip().lower()
        super().save(*args, **kwargs)

    @property
    def avatar_slot(self):
        """Avatar colour 1-5, the same formula as the feed and profile pages."""
        return (self.pk % 5) + 1 if self.pk else 1

    @property
    def avatar_path(self):
        """Static path of the chosen preset avatar, or "" for the initial.

        Only known keys map to a file, so a stray value can never point
        anywhere else.
        """
        return f"img/avatars/{self.avatar}.svg" if self.avatar in dict(AVATARS) else ""

    @property
    def is_banned(self):
        """True while a temporary ban runs."""
        return self.banned_until is not None and self.banned_until > timezone.now()

    @property
    def needs_email_verification(self):
        """True while this account may not open polls or write comments.

        Only enforced where mail can actually be delivered (see settings).
        """
        return settings.EMAIL_VERIFICATION_ENABLED and not self.email_verified

    def validate_unique(self, exclude=None):
        super().validate_unique(exclude)
        if exclude and "username" in exclude:
            return
        qs = User.objects.filter(username__iexact=self.username).exclude(pk=self.pk)
        if qs.exists():
            raise ValidationError({"username": "Bu kullanıcı adı zaten alınmış."})


class LoginAttempt(models.Model):
    """Failed-login counter per client IP (IPv6: per /64), see accounts.throttle."""

    key = models.CharField(_("IP adresi"), max_length=50, unique=True)
    failures = models.PositiveSmallIntegerField(_("hatalı deneme"), default=0)
    last_failure_at = models.DateTimeField(_("son hatalı deneme"), db_index=True)
    locked_until = models.DateTimeField(_("kilit bitişi"), null=True, blank=True)

    class Meta:
        verbose_name = _("giriş kilidi")
        verbose_name_plural = _("giriş kilitleri")

    def __str__(self):
        return self.key


class RateEvent(models.Model):
    """One counted action (a vote, a sign-up, ...) for the rate limits in accounts.throttle.

    Stored in the database because Vercel instances share no memory.
    `key` is a client IP (IPv6: /64) or a user id, depending on the scope.
    """

    scope = models.CharField(max_length=20)
    key = models.CharField(max_length=64)
    created_at = models.DateTimeField(db_index=True)

    class Meta:
        indexes = [models.Index(fields=["scope", "key", "created_at"], name="rateevent_lookup")]

    def __str__(self):
        return f"{self.scope}:{self.key}"
