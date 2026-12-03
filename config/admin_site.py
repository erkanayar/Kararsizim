"""The site's admin: Turkish by default, English on request, with a summary home page.

Only the admin can switch language (the public site stays Turkish): the choice
is kept in the session under ADMIN_LANGUAGE_SESSION_KEY, so no new cookie, and
`AdminLanguageMiddleware` activates it for /admin/ requests only.
"""
from datetime import timedelta

from django.conf import settings
from django.contrib import admin
from django.contrib.admin.apps import AdminConfig
from django.db.models import Count, Q
from django.http import HttpResponseRedirect
from django.urls import path, reverse
from django.utils import timezone, translation
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.translation import gettext_lazy as _
from django.views.decorators.http import require_POST

ADMIN_LANGUAGE_SESSION_KEY = "admin_language"
ADMIN_LANGUAGES = [("tr", "Türkçe"), ("en", "English")]
DASHBOARD_LIST_SIZE = 5


def admin_language(request):
    """The language the admin should be shown in for this request."""
    lang = request.session.get(ADMIN_LANGUAGE_SESSION_KEY) if hasattr(request, "session") else None
    return lang if lang in dict(ADMIN_LANGUAGES) else settings.LANGUAGE_CODE


class AdminLanguageMiddleware:
    """Show /admin/ in the language its user picked; never touch other pages.

    `translation.override` restores the previous language afterwards, so a
    worker thread that served an English admin page serves the next site page
    in Turkish again.
    """

    def __init__(self, get_response):
        self.get_response = get_response
        self.prefix = None

    def __call__(self, request):
        if self.prefix is None:
            self.prefix = reverse("admin:index")
        if not request.path.startswith(self.prefix):
            return self.get_response(request)
        lang = admin_language(request)
        with translation.override(lang):
            request.LANGUAGE_CODE = lang
            response = self.get_response(request)
        response.headers.setdefault("Content-Language", lang)
        return response


def dashboard_stats(now=None):
    """Numbers and short lists for the admin home page (a fixed number of queries)."""
    from accounts.models import LoginAttempt, User
    from polls.models import Comment, Poll, Report, Vote

    now = now or timezone.now()
    day_ago = now - timedelta(days=1)
    week_ago = now - timedelta(days=7)
    open_q = Q(ends_at__isnull=True) | Q(ends_at__gt=now)

    users = User.objects.aggregate(
        total=Count("id"),
        week=Count("id", filter=Q(date_joined__gte=week_ago)),
        unverified=Count("id", filter=Q(email_verified=False)),
        suspended=Count("id", filter=Q(is_active=False)),
    )
    polls = Poll.objects.aggregate(
        total=Count("id"),
        open=Count("id", filter=open_q),
        week=Count("id", filter=Q(created_at__gte=week_ago)),
    )
    votes = Vote.objects.aggregate(
        total=Count("id"),
        day=Count("id", filter=Q(created_at__gte=day_ago)),
        week=Count("id", filter=Q(created_at__gte=week_ago)),
        guest=Count("id", filter=Q(user__isnull=True)),
    )
    comments = Comment.objects.aggregate(
        total=Count("id"),
        week=Count("id", filter=Q(created_at__gte=week_ago)),
    )
    reports = Report.objects.aggregate(
        total=Count("id"),
        week=Count("id", filter=Q(created_at__gte=week_ago)),
    )
    locked = LoginAttempt.objects.filter(locked_until__gt=now).count()

    return {
        "users": users,
        "polls": {**polls, "closed": polls["total"] - polls["open"]},
        "votes": votes,
        "comments": comments,
        "reports": reports,
        "locked": locked,
        "latest_reports": list(
            Report.objects.select_related("reporter", "poll", "comment", "comment__poll")
            .order_by("-created_at")[:DASHBOARD_LIST_SIZE]
        ),
        "latest_users": list(User.objects.order_by("-date_joined")[:DASHBOARD_LIST_SIZE]),
        "latest_polls": list(
            Poll.objects.select_related("author").annotate(vote_count=Count("votes"))
            .order_by("-created_at")[:DASHBOARD_LIST_SIZE]
        ),
    }


class KararsizimAdminSite(admin.AdminSite):
    site_header = _("Kararsızım yönetimi")
    site_title = _("Kararsızım yönetimi")
    index_title = _("Genel bakış")
    index_template = "admin/kararsizim_index.html"

    def get_urls(self):
        urls = [
            path("dil/", self.admin_view(require_POST(self.set_language)), name="set_language"),
        ]
        return urls + super().get_urls()

    def each_context(self, request):
        context = super().each_context(request)
        context["admin_languages"] = ADMIN_LANGUAGES
        context["admin_language"] = admin_language(request)
        return context

    def index(self, request, extra_context=None):
        extra_context = {**(extra_context or {}), "stats": dashboard_stats()}
        return super().index(request, extra_context)

    def set_language(self, request):
        """Remember the admin language in the session and go back where the user was."""
        lang = request.POST.get("language")
        if lang in dict(ADMIN_LANGUAGES):
            request.session[ADMIN_LANGUAGE_SESSION_KEY] = lang
        target = request.POST.get("next", "")
        if not url_has_allowed_host_and_scheme(
            target, allowed_hosts={request.get_host()}, require_https=request.is_secure()
        ) or not target.startswith(reverse("admin:index")):
            target = reverse("admin:index")
        return HttpResponseRedirect(target)


class KararsizimAdminConfig(AdminConfig):
    """Makes `admin.site` (and every @admin.register) use KararsizimAdminSite."""

    default_site = "config.admin_site.KararsizimAdminSite"
