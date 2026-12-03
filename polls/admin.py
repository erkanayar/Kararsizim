from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied
from django.db.models import Count, IntegerField, Max, OuterRef, Q, Subquery, Value
from django.db.models.functions import Coalesce
from django.http import Http404, HttpResponseBadRequest, HttpResponseRedirect
from django.shortcuts import get_object_or_404
from django.template.response import TemplateResponse
from django.urls import path, reverse
from django.utils import timezone
from django.utils.formats import date_format
from django.utils.html import format_html
from django.utils.translation import gettext as _g
from django.utils.translation import gettext_lazy as _
from django.utils.translation import ngettext

from accounts import moderation
from config.admin_site import VotesFollowOnDeleteMixin

from .models import Choice, Comment, Poll, Report, Vote


def _site_link(url):
    return format_html('<a href="{}" target="_blank" rel="noopener">{}</a>', url, _g("aç"))


def _open_q(now):
    return Q(ends_at__isnull=True) | Q(ends_at__gt=now)


class ChoiceInline(admin.TabularInline):
    """Options with their vote counts, read only: changing an option's text
    would change what earlier voters chose, and adding or removing one would
    change a running vote (deleting one deletes its votes)."""

    model = Choice
    extra = 0
    fields = ("text", "order", "vote_count")
    readonly_fields = fields
    can_delete = False

    def has_add_permission(self, request, obj=None):
        return False

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(_vote_count=Count("votes"))

    @admin.display(description=_("oy"))
    def vote_count(self, obj):
        return obj._vote_count


class PollStatusFilter(admin.SimpleListFilter):
    title = _("durum")
    parameter_name = "durum"

    def lookups(self, request, model_admin):
        return [("acik", _("Açık")), ("kapali", _("Kapalı"))]

    def queryset(self, request, queryset):
        now = timezone.now()
        if self.value() == "acik":
            return queryset.filter(_open_q(now))
        if self.value() == "kapali":
            return queryset.exclude(_open_q(now))
        return queryset


@admin.register(Poll)
class PollAdmin(VotesFollowOnDeleteMixin, admin.ModelAdmin):
    list_display = (
        "question", "author", "status", "vote_count", "comment_count", "report_count",
        "created_at", "ends_at", "site_link",
    )
    list_filter = (PollStatusFilter, "created_at")
    search_fields = ("question", "author__username")
    list_select_related = ("author",)
    date_hierarchy = "created_at"
    # The author's words are never rewritten here (they would still appear
    # under the author's name, and a changed question changes what earlier
    # votes meant): a poll that breaks the rules is closed or deleted instead.
    # Only the end time can be changed.
    readonly_fields = ("question", "description", "author", "created_at")
    fields = ("question", "description", "author", "created_at", "ends_at")
    inlines = [ChoiceInline]
    actions = ["close_now", "reopen"]

    def has_add_permission(self, request):
        # Polls are opened on the site, where the 2-5 option rules apply.
        return False

    def get_queryset(self, request):
        # Counts as subqueries, so the three never multiply each other.
        def count_of(model):
            return Coalesce(Subquery(
                model.objects.filter(poll=OuterRef("pk")).order_by()
                .values("poll").annotate(c=Count("id")).values("c"),
                output_field=IntegerField(),
            ), Value(0))

        return super().get_queryset(request).annotate(
            _vote_count=count_of(Vote),
            _comment_count=count_of(Comment),
            _report_count=count_of(Report),
        )

    @admin.display(description=_("durum"), ordering="ends_at")
    def status(self, obj):
        return _g("Kapalı") if obj.is_closed else _g("Açık")

    @admin.display(description=_("oy"), ordering="_vote_count")
    def vote_count(self, obj):
        return obj._vote_count

    @admin.display(description=_("yorumlar"), ordering="_comment_count")
    def comment_count(self, obj):
        return obj._comment_count

    @admin.display(description=_("şikâyetler"), ordering="_report_count")
    def report_count(self, obj):
        return obj._report_count

    @admin.display(description=_("sitede"))
    def site_link(self, obj):
        return _site_link(reverse("poll_detail", args=[obj.pk]))

    @admin.action(description=_("Seçili anketleri şimdi kapat"), permissions=["change"])
    def close_now(self, request, queryset):
        now = timezone.now()
        count = queryset.filter(_open_q(now)).update(ends_at=now)
        self.message_user(request, ngettext(
            "%(count)d anket kapatıldı.", "%(count)d anket kapatıldı.", count,
        ) % {"count": count}, messages.SUCCESS)

    @admin.action(description=_("Seçili kapalı anketleri yeniden aç (süresiz)"), permissions=["change"])
    def reopen(self, request, queryset):
        count = queryset.exclude(_open_q(timezone.now())).update(ends_at=None)
        self.message_user(request, ngettext(
            "%(count)d anket yeniden açıldı.", "%(count)d anket yeniden açıldı.", count,
        ) % {"count": count}, messages.SUCCESS)


class VoterTypeFilter(admin.SimpleListFilter):
    title = _("oy veren")
    parameter_name = "veren"

    def lookups(self, request, model_admin):
        return [("uye", _("Üye")), ("misafir", _("Misafir"))]

    def queryset(self, request, queryset):
        if self.value() == "uye":
            return queryset.filter(user__isnull=False)
        if self.value() == "misafir":
            return queryset.filter(user__isnull=True)
        return queryset


@admin.register(Vote)
class VoteAdmin(admin.ModelAdmin):
    """Read only, and anonymous: results must never be edited by hand, and who
    chose what is shown to nobody, the admin included (privacy page, section 4).
    Only "member" or "guest" is shown; filtering or searching by voter is refused."""

    list_display = ("poll", "choice", "voter", "created_at")
    list_filter = (VoterTypeFilter, "created_at")
    search_fields = ("poll__question",)
    list_select_related = ("poll", "choice")
    date_hierarchy = "created_at"
    fields = ("poll", "choice", "voter", "created_at")
    readonly_fields = fields

    def lookup_allowed(self, lookup, value, request=None):
        # Hand-written URLs such as ?user=5 or ?voter_token=... would list one
        # person's choices; Django then answers 400 (DisallowedModelAdminLookup).
        if lookup.split("__")[0] in ("user", "voter_token"):
            return False
        return super().lookup_allowed(lookup, value, request)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    @admin.display(description=_("oy veren"))
    def voter(self, obj):
        return _g("Üye") if obj.user_id else _g("Misafir")


@admin.register(Comment)
class CommentAdmin(admin.ModelAdmin):
    list_display = ("short_text", "author", "poll", "report_count", "created_at", "site_link")
    list_filter = ("created_at",)
    search_fields = ("text", "author__username", "poll__question")
    list_select_related = ("author", "poll")
    readonly_fields = ("poll", "author", "created_at", "text")
    fields = readonly_fields
    date_hierarchy = "created_at"

    # View and delete only: an edited comment would still appear under its
    # author's name, so one that breaks the rules is deleted, not rewritten.
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(_report_count=Count("reports"))

    @admin.display(description=_("yorum"))
    def short_text(self, obj):
        return obj.text[:80]

    @admin.display(description=_("şikâyetler"), ordering="_report_count")
    def report_count(self, obj):
        return obj._report_count

    @admin.display(description=_("sitede"))
    def site_link(self, obj):
        return _site_link(reverse("poll_detail", args=[obj.poll_id]) + f"#yorum-{obj.pk}")


REVIEW_KINDS = {"anket": Poll, "yorum": Comment}
INBOX_SIZE = 200


def review_url(report_or_target):
    """Admin review page of a report's target (or of a poll/comment itself)."""
    obj = report_or_target
    if isinstance(obj, Report):
        kind, pk = ("yorum", obj.comment_id) if obj.comment_id else ("anket", obj.poll_id)
    else:
        kind, pk = ("yorum" if isinstance(obj, Comment) else "anket"), obj.pk
    return reverse("admin:polls_report_review", args=[kind, pk])


@admin.register(Report)
class ReportAdmin(admin.ModelAdmin):
    """The report inbox and the review page (user's decision: nothing is hidden
    automatically; a moderator looks at each reported item once).

    The list shows one row per reported item, not per report. "İncele" opens a
    page with the content, its author (no e-mail) and every report on it, with
    the actions: delete the content, dismiss the reports, ban the author for
    1/3/7/30 days or close the account (accounts.moderation)."""

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def get_urls(self):
        view = self.admin_site.admin_view(self.review_view)
        return [
            path("incele/<str:kind>/<int:pk>/", view, name="polls_report_review"),
        ] + super().get_urls()

    # ---- inbox -------------------------------------------------------------
    def changelist_view(self, request, extra_context=None):
        if not self.has_view_or_change_permission(request):
            raise PermissionDenied
        groups = list(
            Report.objects.values("poll_id", "comment_id")
            .annotate(n=Count("id"), last=Max("created_at"))
            .order_by("-last")[:INBOX_SIZE]
        )
        polls = Poll.objects.select_related("author").in_bulk(
            [g["poll_id"] for g in groups if g["poll_id"]])
        comments = Comment.objects.select_related("author", "poll").in_bulk(
            [g["comment_id"] for g in groups if g["comment_id"]])
        reasons = {}
        for r in Report.objects.filter(
            Q(poll_id__in=polls) | Q(comment_id__in=comments)
        ).values("poll_id", "comment_id", "reason"):
            key = (r["poll_id"], r["comment_id"])
            reasons.setdefault(key, set()).add(dict(Report.REASONS)[r["reason"]])
        items = []
        for g in groups:
            target = comments.get(g["comment_id"]) if g["comment_id"] else polls.get(g["poll_id"])
            if target is None:
                continue
            items.append({
                "kind": "yorum" if g["comment_id"] else "anket",
                "target": target,
                "text": target.text if g["comment_id"] else target.question,
                "author": target.author,
                "count": g["n"],
                "last": g["last"],
                "reasons": sorted(str(x) for x in reasons.get((g["poll_id"], g["comment_id"]), ())),
                "url": review_url(target),
            })
        context = {
            **self.admin_site.each_context(request),
            "opts": self.model._meta,
            "title": _g("Şikâyet kutusu"),
            "items": items,
            **(extra_context or {}),
        }
        return TemplateResponse(request, "admin/polls/report/inbox.html", context)

    # ---- review page -------------------------------------------------------
    def review_view(self, request, kind, pk):
        if kind not in REVIEW_KINDS or not self.has_view_or_change_permission(request):
            raise Http404 if kind not in REVIEW_KINDS else PermissionDenied
        model = REVIEW_KINDS[kind]
        qs = model.objects.select_related("author", *(["poll"] if model is Comment else []))
        target = get_object_or_404(qs, pk=pk)
        author = target.author
        reports = list(
            Report.objects.filter(**{"comment" if kind == "yorum" else "poll": target})
            .select_related("reporter").order_by("-created_at")
        )
        if request.method == "POST":
            return self._review_action(request, kind, target, author, reports)

        poll = target.poll if kind == "yorum" else target
        choices = poll.choices.annotate(vote_count=Count("votes")) if kind == "anket" else None
        state, banned_until = moderation.status(author)
        context = {
            **self.admin_site.each_context(request),
            "opts": self.model._meta,
            "title": _g("Şikâyeti incele"),
            "kind": kind,
            "target": target,
            "poll": poll,
            "choices": choices,
            "reports": reports,
            "author": author,
            "author_state": state,
            "author_banned_until": banned_until,
            "author_polls": author.polls.count(),
            "author_comments": author.comments.count(),
            "author_reported": Report.objects.filter(
                Q(poll__author=author) | Q(comment__author=author)).count(),
            "can_moderate": moderation.can_moderate(request.user, author)
                and request.user.has_perm("accounts.change_user"),
            "can_delete": request.user.has_perm(f"polls.delete_{model._meta.model_name}"),
            "can_delete_account": moderation.can_moderate(request.user, author)
                and request.user.has_perm("accounts.delete_user"),
            "ban_days": moderation.BAN_DAYS,
            "reason_max": moderation.REASON_MAX_LENGTH,
            # The reason box starts with a text matching the reports; the
            # moderator may keep it, edit it or write their own.
            "suggested_reason": moderation.suggested_reason((r.reason for r in reports), kind),
            "site_url_target": reverse("poll_detail", args=[poll.pk])
                + (f"#yorum-{target.pk}" if kind == "yorum" else ""),
            "user_admin_url": reverse("admin:accounts_user_change", args=[author.pk]),
            "profile_url": reverse("user_polls", args=[author.username]),
        }
        return TemplateResponse(request, "admin/polls/report/review.html", context)

    def _review_action(self, request, kind, target, author, reports):
        action = request.POST.get("action")
        inbox = reverse("admin:polls_report_changelist")
        here = request.path
        label = _g("Yorum") if kind == "yorum" else _g("Anket")
        delete_too = request.POST.get("delete_content") == "1"
        reason = request.POST.get("reason", "")

        def delete_target():
            if not request.user.has_perm(f"polls.delete_{target._meta.model_name}"):
                raise PermissionDenied
            target.delete()

        if action == "dismiss":
            if not self.has_delete_permission(request):
                raise PermissionDenied
            Report.objects.filter(pk__in=[r.pk for r in reports]).delete()
            self.message_user(request, _g(
                "Şikâyetler kapatıldı; %(what)s yerinde duruyor.") % {"what": label.lower()},
                messages.SUCCESS)
            return HttpResponseRedirect(inbox)
        if action == "delete":
            delete_target()
            self.message_user(request, _g("%(what)s silindi.") % {"what": label}, messages.SUCCESS)
            return HttpResponseRedirect(inbox)
        if action == "delete_account":
            if not (moderation.can_moderate(request.user, author)
                    and request.user.has_perm("accounts.delete_user")):
                raise PermissionDenied
            from accounts.models import User
            name = author.username
            self.admin_site.get_model_admin(User).log_deletions(request, User.objects.filter(pk=author.pk))
            moderation.delete_account(author)  # takes the reported content with it
            self.message_user(request, _g("@%(user)s hesabı ve ona ait her şey silindi.") % {"user": name},
                              messages.SUCCESS)
            return HttpResponseRedirect(inbox)
        if action in ("ban", "close", "lift"):
            if not (moderation.can_moderate(request.user, author)
                    and request.user.has_perm("accounts.change_user")):
                raise PermissionDenied
            # Checked before anything changes, so a refused delete never
            # leaves a ban behind without the deletion that was asked for.
            if delete_too and action != "lift" and not request.user.has_perm(
                    f"polls.delete_{target._meta.model_name}"):
                raise PermissionDenied
            if action == "ban":
                try:
                    days = int(request.POST.get("days", ""))
                    moderation.ban(author, days, reason)
                except ValueError:
                    return HttpResponseBadRequest()
                self.message_user(request, _g(
                    "@%(user)s %(days)d gün engellendi (%(until)s tarihine kadar)."
                ) % {"user": author.username, "days": days,
                     "until": date_format(timezone.localtime(author.banned_until), "j F Y H:i")},
                    messages.SUCCESS)
            elif action == "close":
                moderation.close(author, reason)
                self.message_user(request, _g("@%(user)s hesabı kapatıldı.") % {"user": author.username},
                                  messages.SUCCESS)
            else:
                moderation.lift(author)
                self.message_user(request, _g("@%(user)s hesabı yeniden açıldı.") % {"user": author.username},
                                  messages.SUCCESS)
            if delete_too and action != "lift":
                delete_target()
                self.message_user(request, _g("Şikâyet edilen içerik de silindi."), messages.SUCCESS)
                return HttpResponseRedirect(inbox)
            return HttpResponseRedirect(here)
        return HttpResponseBadRequest()
