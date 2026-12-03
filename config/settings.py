"""Django settings for Kararsizim."""
import base64
import hashlib
import os
import re
from email.utils import parseaddr
import sys
from pathlib import Path

import dj_database_url
from django.utils.csp import CSP
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent

# .env is only used locally.
load_dotenv(BASE_DIR / ".env")


def env_list(name, default=""):
    return [v.strip() for v in os.environ.get(name, default).split(",") if v.strip()]


DEBUG = os.environ.get("DJANGO_DEBUG", "False").lower() in ("1", "true", "yes")

SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "")
if not SECRET_KEY and DEBUG:
    SECRET_KEY = "dev-only-insecure-key"
# With DEBUG off and no key, SECRET_KEY stays empty: settings still import
# (Vercel reads them at build time, possibly without env vars), but Django
# raises ImproperlyConfigured as soon as anything uses the key. Never fall
# back to a fixed key in production.

ALLOWED_HOSTS = env_list("ALLOWED_HOSTS", "localhost,127.0.0.1,.vercel.app")
CSRF_TRUSTED_ORIGINS = env_list("CSRF_TRUSTED_ORIGINS", "https://*.vercel.app")

INSTALLED_APPS = [
    # Django's admin with our site class (Turkish/English, summary page).
    "config.admin_site.KararsizimAdminConfig",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.humanize",
    "accounts",
    "polls",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    # Before MessageMiddleware, so admin messages are stored in the admin's language.
    "config.admin_site.AdminLanguageMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "django.middleware.csp.ContentSecurityPolicyMiddleware",
    "config.middleware.PermissionsPolicyMiddleware",
    # Last, so request.user and messages are available to the 405 page.
    "config.middleware.FriendlyMethodNotAllowedMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "polls.context_processors.notifications",
            ],
            # {% asset %}: static URLs with a cache-busting version (config/assets.py)
            "builtins": ["config.assets"],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

# Database: Supabase Postgres (transaction pooler) if DATABASE_URL is set,
# otherwise SQLite for local development.
# `manage.py test` always uses SQLite so tests never touch the remote database.
if os.environ.get("DATABASE_URL") and "test" not in sys.argv[1:2]:
    DATABASES = {"default": dj_database_url.config(conn_max_age=0, ssl_require=not DEBUG)}
    # Transaction pooler (port 6543) does not support server-side cursors.
    DATABASES["default"]["DISABLE_SERVER_SIDE_CURSORS"] = True
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": BASE_DIR / "db.sqlite3",
        }
    }

AUTH_USER_MODEL = "accounts.User"
AUTHENTICATION_BACKENDS = ["accounts.backends.EmailBackend"]

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# Password reset links stay valid for 5 minutes (user's decision).
PASSWORD_RESET_TIMEOUT = 5 * 60

# E-mail: real SMTP when EMAIL_HOST is set (e.g. a Gmail account with an app
# password); otherwise messages are printed to the console (local only).
EMAIL_HOST = os.environ.get("EMAIL_HOST", "")
if EMAIL_HOST:
    EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
    EMAIL_PORT = int(os.environ.get("EMAIL_PORT", "587"))
    EMAIL_HOST_USER = os.environ.get("EMAIL_HOST_USER", "")
    EMAIL_HOST_PASSWORD = os.environ.get("EMAIL_HOST_PASSWORD", "")
    EMAIL_USE_TLS = True
    EMAIL_TIMEOUT = 10
    DEFAULT_FROM_EMAIL = os.environ.get("DEFAULT_FROM_EMAIL", EMAIL_HOST_USER)
else:
    EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"
# Password reset is offered only where mail can actually be delivered (or
# locally with DEBUG). In production without SMTP the pages return 404, so
# reset links never end up in server logs via the console backend.
PASSWORD_RESET_ENABLED = bool(EMAIL_HOST) or DEBUG

# Legal pages (/gizlilik/, /kullanim-kosullari/, /iletisim/): the data
# controller named in the KVKK notice and the public contact address
# (user's decision: the Gmail account that sends the site's mail).
SITE_OWNER_NAME = os.environ.get("SITE_OWNER_NAME", "Erkan Ayar")
CONTACT_EMAIL = (
    os.environ.get("CONTACT_EMAIL")
    or (parseaddr(DEFAULT_FROM_EMAIL)[1] if EMAIL_HOST else "")
)
# Shown as "Son güncelleme" on the legal pages; change it with the texts.
LEGAL_UPDATED = "3 Aralık 2026"
# New accounts must click a mailed link before opening polls or writing
# comments (user's decision); only required where that mail can be delivered.
EMAIL_VERIFICATION_ENABLED = PASSWORD_RESET_ENABLED
EMAIL_VERIFICATION_MAX_AGE = 3 * 24 * 60 * 60  # the link works for 3 days

# Failed logins: 5 wrong passwords from one IP lock that IP out for 5 minutes.
LOGIN_MAX_FAILURES = 5
LOGIN_LOCKOUT_SECONDS = 5 * 60
# Vercel's edge overwrites X-Forwarded-For with the real client IP, so it is
# trusted there (detected via its runtime variables); elsewhere it could be
# spoofed and REMOTE_ADDR is used instead.
TRUST_X_FORWARDED_FOR = any(
    os.environ.get(name) for name in ("VERCEL", "VERCEL_ENV", "VERCEL_REGION")
)

# Optional: when set (also in Vercel), the daily /saglik/ cron call must carry
# it as "Authorization: Bearer <secret>", which Vercel adds by itself.
CRON_SECRET = os.environ.get("CRON_SECRET", "")

# Where the admin lives. "admin/" is the first address bots try, so production
# sets DJANGO_ADMIN_PATH to something hard to guess (letters, digits, - and _).
# The login lockout protects it either way.
_admin_path = os.environ.get("DJANGO_ADMIN_PATH", "").strip().strip("/")
ADMIN_URL_PATH = (
    f"{_admin_path}/" if re.fullmatch(r"[A-Za-z0-9_-]{1,64}", _admin_path) else "admin/"
)

# A user may open a new poll only this long after their previous one (5 minutes).
POLL_COOLDOWN_SECONDS = 5 * 60

# Rate limits as (max actions, window in seconds), user's decision. Votes and
# sign-ups count per client IP (IPv6: /64), comments and verification mails
# per account. See accounts/throttle.py.
VOTE_RATE_LIMIT = (30, 10 * 60)
SIGNUP_RATE_LIMIT = (3, 60 * 60)
# Sign-up attempts answered with "this e-mail already has an account", per IP,
# so the form can't be used to test address lists for accounts.
SIGNUP_CHECK_RATE_LIMIT = (10, 60 * 60)
COMMENT_RATE_LIMIT = (3, 60)
VERIFY_MAIL_RATE_LIMIT = (3, 60 * 60)
# Password-reset requests: per client IP, and per target address (hashed), so
# nobody can flood an inbox or use up the SMTP account's daily sending quota.
RESET_IP_RATE_LIMIT = (5, 60 * 60)
RESET_MAIL_RATE_LIMIT = (3, 60 * 60)
# One username change per account per 12 hours (user's decision), so names
# can't be swapped around quickly to impersonate someone. Counted in RateEvent,
# whose rows live a day (accounts.throttle.RETENTION), so keep this <= 24 h.
USERNAME_CHANGE_COOLDOWN_SECONDS = 12 * 60 * 60

LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "feed"
LOGOUT_REDIRECT_URL = "feed"

LANGUAGE_CODE = "tr"
# The public site is Turkish only; English exists for the admin
# (config.admin_site), whose own texts are translated in locale/en.
LANGUAGES = [("tr", "Türkçe"), ("en", "English")]
LOCALE_PATHS = [BASE_DIR / "locale"]
TIME_ZONE = "Europe/Istanbul"
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"



def _inline_script_hash(template):
    """CSP hash of the one inline <script> in `template` (the pre-paint theme pick).

    Computed from the file itself, so editing the script never leaves a stale
    hash behind. It works on the standalone error pages too, which render
    without a request (so a nonce would not be available there).
    """
    text = (BASE_DIR / "templates" / template).read_text(encoding="utf-8")
    body = text[text.index("<script>") + len("<script>"):text.index("</script>")]
    digest = base64.b64encode(hashlib.sha256(body.encode()).digest()).decode()
    return f"'sha256-{digest}'"


# Content Security Policy (Django's built-in middleware). Report-only for now:
# browsers log what the policy would block but block nothing, so it can be
# switched to SECURE_CSP once no violations show up. Every script and font is
# served from this site; style attributes on the result bars need 'unsafe-inline'.
SECURE_CSP_REPORT_ONLY = {
    "default-src": [CSP.SELF],
    "script-src": [CSP.SELF, _inline_script_hash("partials/_theme_init.html")],
    "style-src": [CSP.SELF, CSP.UNSAFE_INLINE],
    "object-src": [CSP.NONE],
    "base-uri": [CSP.NONE],
    "form-action": [CSP.SELF],
    "frame-ancestors": [CSP.NONE],
}

if not DEBUG:
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    # HTTPS only for a year. No includeSubDomains/preload: a future custom
    # domain's other subdomains shouldn't be forced onto HTTPS by this app.
    # (*.vercel.app is already HTTPS-only: the whole .app TLD is preloaded.)
    SECURE_HSTS_SECONDS = 365 * 24 * 60 * 60
