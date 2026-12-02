"""Comment notifications for poll authors: creation, privacy, read state, header badge."""
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from .models import Comment, Notification
from .tests import make_poll, make_user
from .tests_phase4 import vote_for


class NotificationTests(TestCase):
    def setUp(self):
        self.author = make_user("yazar")
        self.poll = make_poll(self.author, question="Sinema mı restoran mı?")
        self.voter = make_user("oycu")
        vote_for(self.voter, self.poll)
        self.comment_url = reverse("comment_create", args=[self.poll.pk])
        self.url = reverse("notifications")

    def comment_as(self, user, text="Bence sinema"):
        self.client.force_login(user)
        return self.client.post(self.comment_url, {"text": text})

    # creation

    def test_comment_notifies_poll_author(self):
        self.assertEqual(self.comment_as(self.voter).status_code, 302)
        n = Notification.objects.get()
        self.assertEqual(n.recipient, self.author)
        self.assertEqual(n.comment.author, self.voter)
        self.assertIsNone(n.read_at)

    def test_own_comment_does_not_notify(self):
        self.comment_as(self.author)
        self.assertEqual(Comment.objects.count(), 1)
        self.assertFalse(Notification.objects.exists())

    def test_refused_comment_does_not_notify(self):
        # A non-voter may not comment (403), an empty text is invalid (400).
        self.assertEqual(self.comment_as(make_user("izleyen")).status_code, 403)
        self.assertEqual(self.comment_as(self.voter, text="   ").status_code, 400)
        self.assertFalse(Notification.objects.exists())

    def test_deleting_comment_removes_notification(self):
        self.comment_as(self.voter)
        comment = Comment.objects.get()
        self.client.post(reverse("comment_delete", args=[comment.pk]))
        self.assertFalse(Notification.objects.exists())

    def test_deleting_poll_removes_notification(self):
        self.comment_as(self.voter)
        self.poll.delete()
        self.assertFalse(Notification.objects.exists())

    # page

    def test_page_requires_login(self):
        resp = self.client.get(self.url)
        self.assertEqual(resp.status_code, 302)
        self.assertIn(reverse("login"), resp["Location"])

    def test_page_lists_own_notifications_with_link(self):
        self.comment_as(self.voter, "Kesinlikle sinema")
        comment = Comment.objects.get()
        self.client.force_login(self.author)
        resp = self.client.get(self.url)
        self.assertContains(resp, "@oycu")
        self.assertContains(resp, "Kesinlikle sinema")
        self.assertContains(resp, "Sinema mı restoran mı?")
        self.assertContains(resp, f'{reverse("poll_detail", args=[self.poll.pk])}#yorum-{comment.pk}')
        self.assertContains(resp, "is-unread")

    def test_others_never_see_someone_elses_notifications(self):
        self.comment_as(self.voter, "Gizli kalmalı bu yorum")
        for user in (self.voter, make_user("baska")):
            self.client.force_login(user)
            resp = self.client.get(self.url)
            self.assertNotContains(resp, "Gizli kalmalı bu yorum")
            self.assertContains(resp, "Henüz bildirimin yok")
        # Nobody but the recipient marked it read.
        self.assertIsNone(Notification.objects.get().read_at)

    def test_comment_text_is_escaped(self):
        self.comment_as(self.voter, '<script>alert("x")</script>')
        self.client.force_login(self.author)
        resp = self.client.get(self.url)
        self.assertNotContains(resp, '<script>alert("x")</script>')
        self.assertContains(resp, "&lt;script&gt;")

    def test_email_never_shown(self):
        self.comment_as(self.voter)
        self.client.force_login(self.author)
        resp = self.client.get(self.url)
        self.assertNotContains(resp, "@example.com")

    def test_opening_page_marks_read(self):
        self.comment_as(self.voter)
        self.client.force_login(self.author)
        self.client.get(self.url)
        self.assertIsNotNone(Notification.objects.get().read_at)
        # Second visit: still listed, no longer highlighted.
        resp = self.client.get(self.url)
        self.assertContains(resp, "Bence sinema")
        self.assertNotContains(resp, "is-unread")

    def test_empty_page(self):
        self.client.force_login(self.author)
        self.assertContains(self.client.get(self.url), "Henüz bildirimin yok")

    def test_page_query_count_flat(self):
        self.client.force_login(self.author)

        def count():
            with CaptureQueriesContext(connection) as ctx:
                self.assertEqual(self.client.get(self.url).status_code, 200)
            return len(ctx.captured_queries)

        Notification.objects.create(
            recipient=self.author,
            comment=Comment.objects.create(poll=self.poll, author=self.voter, text="bir"),
        )
        few = count()
        for i in range(6):
            Notification.objects.create(
                recipient=self.author,
                comment=Comment.objects.create(poll=self.poll, author=make_user(f"y{i}"), text=f"{i}"),
            )
        Notification.objects.update(read_at=None)
        self.assertEqual(count(), few)

    # header badge

    def test_header_badge_and_menu_count(self):
        self.comment_as(self.voter)
        self.comment_as(make_user_voter(self.poll, "ikinci"))
        self.client.force_login(self.author)
        resp = self.client.get(reverse("feed"))
        self.assertContains(resp, 'class="notif-badge"')
        self.assertContains(resp, "2 yeni bildirim")
        self.assertContains(resp, 'class="notif-count">2')
        self.assertContains(resp, reverse("notifications"))
        # After opening the page the badge is gone.
        self.client.get(self.url)
        resp = self.client.get(reverse("feed"))
        self.assertNotContains(resp, 'class="notif-badge"')
        self.assertContains(resp, "Bildirimler")

    def test_badge_caps_at_nine_plus(self):
        for i in range(12):
            Notification.objects.create(
                recipient=self.author,
                comment=Comment.objects.create(poll=self.poll, author=self.voter, text=f"{i}"),
            )
        self.client.force_login(self.author)
        self.assertContains(self.client.get(reverse("feed")), ">9+<")

    def test_live_update_response_carries_badge(self):
        # live-update.js refreshes the badge from these two ids.
        self.client.force_login(self.author)
        resp = self.client.get(reverse("feed"), HTTP_X_LIVE_UPDATE="1")
        self.assertContains(resp, 'id="user-menu-toggle"')
        self.assertContains(resp, 'id="notif-link"')
        self.assertNotContains(resp, 'class="notif-badge"')
        self.comment_as(self.voter)
        self.client.force_login(self.author)
        resp = self.client.get(reverse("feed"), HTTP_X_LIVE_UPDATE="1")
        self.assertContains(resp, 'class="notif-badge"')
        self.assertContains(resp, "1 yeni bildirim")

    def test_live_update_script_refreshes_badge(self):
        from django.conf import settings
        js = (settings.BASE_DIR / "static/js/live-update.js").read_text(encoding="utf-8")
        self.assertIn('getElementById("user-menu-toggle")', js)
        self.assertIn('getElementById("notif-link")', js)

    def test_guest_pays_no_notification_query(self):
        with CaptureQueriesContext(connection) as ctx:
            self.client.get(reverse("feed"))
        self.assertFalse(any("polls_notification" in q["sql"] for q in ctx.captured_queries))


def make_user_voter(poll, name):
    user = make_user(name)
    vote_for(user, poll)
    return user
