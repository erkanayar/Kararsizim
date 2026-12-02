from django.contrib import admin
from django.urls import reverse
from django.utils.html import format_html

from .models import Choice, Comment, Poll, Report, Vote


class ChoiceInline(admin.TabularInline):
    model = Choice
    extra = 0


@admin.register(Poll)
class PollAdmin(admin.ModelAdmin):
    list_display = ("question", "author", "created_at", "ends_at")
    search_fields = ("question", "author__username")
    inlines = [ChoiceInline]


@admin.register(Vote)
class VoteAdmin(admin.ModelAdmin):
    list_display = ("poll", "choice", "user", "created_at")


@admin.register(Comment)
class CommentAdmin(admin.ModelAdmin):
    list_display = ("short_text", "author", "poll", "created_at")
    search_fields = ("text", "author__username", "poll__question")
    list_select_related = ("author", "poll")
    raw_id_fields = ("poll", "author")

    @admin.display(description="yorum")
    def short_text(self, obj):
        return obj.text[:80]


@admin.register(Report)
class ReportAdmin(admin.ModelAdmin):
    """Complaints from users. Open the target and delete it if it breaks the rules;
    deleting a poll or comment also removes its reports."""

    list_display = ("created_at", "reason", "target_text", "target_author", "reporter", "site_link")
    list_filter = ("reason",)
    list_select_related = ("reporter", "poll__author", "comment__author", "comment__poll")
    raw_id_fields = ("reporter", "poll", "comment")

    def _target(self, obj):
        return obj.comment if obj.comment_id else obj.poll

    @admin.display(description="bildirilen")
    def target_text(self, obj):
        prefix = "Yorum" if obj.comment_id else "Anket"
        return f"{prefix}: {str(self._target(obj))[:80]}"

    @admin.display(description="yazan")
    def target_author(self, obj):
        return self._target(obj).author

    @admin.display(description="sitede")
    def site_link(self, obj):
        poll_id = obj.comment.poll_id if obj.comment_id else obj.poll_id
        url = reverse("poll_detail", args=[poll_id])
        if obj.comment_id:
            url += f"#yorum-{obj.comment_id}"
        return format_html('<a href="{}" target="_blank" rel="noopener">aç</a>', url)
