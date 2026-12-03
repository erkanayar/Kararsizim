from django.contrib import admin, messages
from django.db.models import Count, IntegerField, OuterRef, Q, Subquery, Value
from django.db.models.functions import Coalesce
from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html
from django.utils.translation import gettext as _g
from django.utils.translation import gettext_lazy as _
from django.utils.translation import ngettext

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


class ReportTargetFilter(admin.SimpleListFilter):
    title = _("bildirilen")
    parameter_name = "tur"

    def lookups(self, request, model_admin):
        return [("anket", _("Anket")), ("yorum", _("Yorum"))]

    def queryset(self, request, queryset):
        if self.value() == "anket":
            return queryset.filter(poll__isnull=False)
        if self.value() == "yorum":
            return queryset.filter(comment__isnull=False)
        return queryset


@admin.register(Report)
class ReportAdmin(admin.ModelAdmin):
    """Complaints from users. Nothing is hidden automatically (user's decision):
    "delete the reported content" removes it (and with it every report on it),
    "dismiss" removes only the selected reports."""

    list_display = (
        "created_at", "reason", "target_text", "target_author", "same_target", "reporter", "site_link",
    )
    list_filter = (ReportTargetFilter, "reason", "created_at")
    list_select_related = ("reporter", "poll__author", "comment__author", "comment__poll")
    raw_id_fields = ("reporter", "poll", "comment")
    readonly_fields = ("reporter", "poll", "comment", "reason", "created_at")
    actions = ["delete_targets", "dismiss"]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def get_queryset(self, request):
        def same(field):
            return Subquery(
                Report.objects.filter(**{field: OuterRef(field)}).order_by()
                .values(field).annotate(c=Count("id")).values("c"),
                output_field=IntegerField(),
            )

        return super().get_queryset(request).annotate(
            _same_target=Coalesce(same("poll"), same("comment"), Value(0)),
        )

    def _target(self, obj):
        return obj.comment if obj.comment_id else obj.poll

    @admin.display(description=_("bildirilen"))
    def target_text(self, obj):
        prefix = _g("Yorum") if obj.comment_id else _g("Anket")
        return f"{prefix}: {str(self._target(obj))[:80]}"

    @admin.display(description=_("yazan"))
    def target_author(self, obj):
        return self._target(obj).author

    @admin.display(description=_("toplam şikâyet"), ordering="_same_target")
    def same_target(self, obj):
        return obj._same_target

    @admin.display(description=_("sitede"))
    def site_link(self, obj):
        poll_id = obj.comment.poll_id if obj.comment_id else obj.poll_id
        url = reverse("poll_detail", args=[poll_id])
        if obj.comment_id:
            url += f"#yorum-{obj.comment_id}"
        return _site_link(url)

    @admin.action(description=_("Bildirilen içeriği sil (şikâyetleriyle birlikte)"), permissions=["delete"])
    def delete_targets(self, request, queryset):
        poll_ids = {r.poll_id for r in queryset if r.poll_id}
        comment_ids = {r.comment_id for r in queryset if r.comment_id}
        Poll.objects.filter(pk__in=poll_ids).delete()
        # Comments of a poll deleted above are already gone with it.
        Comment.objects.filter(pk__in=comment_ids).delete()
        self.message_user(request, _g(
            "%(polls)d anket ve %(comments)d yorum silindi."
        ) % {"polls": len(poll_ids), "comments": len(comment_ids)}, messages.SUCCESS)

    @admin.action(description=_("Şikâyeti yok say (içerik kalır)"), permissions=["delete"])
    def dismiss(self, request, queryset):
        count, _detail = queryset.delete()
        self.message_user(request, ngettext(
            "%(count)d şikâyet kaldırıldı; içerik yerinde duruyor.",
            "%(count)d şikâyet kaldırıldı; içerik yerinde duruyor.", count,
        ) % {"count": count}, messages.SUCCESS)
