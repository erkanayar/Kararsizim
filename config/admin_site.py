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
# Django keeps a row per admin change, with the object's name (a comment's
# start, a poll question, @username), forever. The daily /saglik/ cron deletes
# older rows; the privacy page states this period.
ADMIN_LOG_RETENTION = timedelta(days=90)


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


def prune_admin_log(now=None):
    """Delete admin history rows older than ADMIN_LOG_RETENTION."""
    from django.contrib.admin.models import LogEntry

    cutoff = (now or timezone.now()) - ADMIN_LOG_RETENTION
    LogEntry.objects.filter(action_time__lt=cutoff).delete()


def restricted_users(now, limit=DASHBOARD_LIST_SIZE * 2):
    """Accounts that cannot log in now (banned or closed), with `.state` / `.until` set."""
    from accounts.models import User

    rows = list(
        User.objects.filter(Q(is_active=False) | Q(banned_until__gt=now))
        .order_by("-is_active", "banned_until", "-date_joined")[:limit]
    )
    return with_status(rows, now)


def with_status(users, now):
    """Set `.state` ("active" | "banned" | "closed") and `.until` on each user."""
    from accounts import moderation

    for u in users:
        u.state, u.until = moderation.status(u, now)
    return users


# The home page groups the models into a few plain sections (icon, short help).
# Only models the admin may see are listed (from AdminSite.get_app_list).
DASHBOARD_SECTIONS = [
    (_("Moderasyon"), _("Şikâyetleri incele, kural dışı içeriği kaldır."), [
        ("polls", "report", "🚩", _("Bildirilen anket ve yorumlar; incele, sil ya da yazanı engelle.")),
        ("polls", "comment", "💬", _("Tüm yorumlar; yalnızca görüntülenir ve silinir.")),
    ]),
    (_("İçerik"), _("Anketler ve verilen oylar."), [
        ("polls", "poll", "📊", _("Anketleri kapat, yeniden aç ya da sil. Metinler değiştirilemez.")),
        ("polls", "vote", "🗳️", _("Oy kayıtları; kimin neyi seçtiği hiçbir yerde gösterilmez.")),
    ]),
    (_("Hesaplar ve güvenlik"), _("Kullanıcılar, engeller ve giriş kilitleri."), [
        ("accounts", "user", "👤", _("Hesapları gör, engelle, kapat ya da yeniden aç.")),
        ("accounts", "loginattempt", "🔒", _("Hatalı parola yüzünden kilitlenen IP'ler; erken aç.")),
    ]),
]


def dashboard_sections(app_list):
    """DASHBOARD_SECTIONS filled with the visible models' names and URLs."""
    models = {
        (app["app_label"], m["object_name"].lower()): m
        for app in app_list for m in app["models"]
    }
    sections, used = [], set()
    for title, help_text, entries in DASHBOARD_SECTIONS:
        items = []
        for app_label, model, icon, desc in entries:
            m = models.get((app_label, model))
            if m:
                used.add((app_label, model))
                items.append({"name": m["name"], "url": m.get("admin_url"), "add_url": m.get("add_url"),
                              "icon": icon, "desc": desc})
        if items:
            sections.append({"title": title, "help": help_text, "items": items})
    rest = [
        {"name": m["name"], "url": m.get("admin_url"), "add_url": m.get("add_url"), "icon": "📁", "desc": ""}
        for key, m in models.items() if key not in used
    ]
    if rest:
        sections.append({"title": _("Diğer"), "help": "", "items": rest})
    return sections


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
        banned=Count("id", filter=Q(is_active=True, banned_until__gt=now)),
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
        "latest_users": with_status(list(User.objects.order_by("-date_joined")[:DASHBOARD_LIST_SIZE]), now),
        # Banned first (soonest end first), then closed accounts: who is kept out right now.
        "restricted_users": restricted_users(now),
        "latest_polls": list(
            Poll.objects.select_related("author").annotate(vote_count=Count("votes"))
            .order_by("-created_at")[:DASHBOARD_LIST_SIZE]
        ),
    }


class VotesFollowOnDeleteMixin:
    """For admins whose objects own votes (users, polls).

    Votes have no delete permission of their own (they are read only), which
    would block deleting their poll or account: Django lists every cascaded
    object and refuses when one type is not deletable. Votes always go with
    their poll or account, so that check is dropped for them. The confirmation
    page also lists them only as a count ("Oylar: 12"), never one by one with a
    link, so it can't reveal who chose what.
    """

    def get_deleted_objects(self, objs, request):
        from polls.models import Vote

        deleted, counts, perms_needed, protected = super().get_deleted_objects(objs, request)
        vote_label = str(Vote._meta.verbose_name)
        prefix = f"{vote_label[:1].upper()}{vote_label[1:]}: "

        def without_votes(items):
            kept = []
            for item in items:
                if isinstance(item, list):
                    kept.append(without_votes(item))
                elif not str(item).startswith(prefix):
                    kept.append(item)
            return [i for i in kept if i != []]

        perms_needed = {p for p in perms_needed if str(p) != vote_label}
        return without_votes(deleted), counts, perms_needed, protected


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
        extra_context = {
            **(extra_context or {}),
            "stats": dashboard_stats(),
            "sections": dashboard_sections(self.get_app_list(request)),
        }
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
