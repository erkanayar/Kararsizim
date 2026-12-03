"""Comments, reports, the vote rate limit and query counts (Phase 4)."""
from datetime import timedelta

from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from accounts.models import RateEvent

from .models import Comment, Poll, Report, Vote
from .tests import close_poll, make_poll, make_user


def vote_for(user_or_none, poll, choice=None):
    choice = choice or poll.choices.first()
    if user_or_none is None:
        return Vote.objects.create(voter_token="misafir", poll=poll, choice=choice)
    return Vote.objects.create(user=user_or_none, poll=poll, choice=choice)


class CommentVisibilityTests(TestCase):
    def setUp(self):
        self.author = make_user("yazar")
        self.poll = make_poll(self.author)
        self.voter = make_user("oycu")
        vote_for(self.voter, self.poll)
        Comment.objects.create(poll=self.poll, author=self.voter, text="Sinema bence çok önde")
        self.url = reverse("poll_detail", args=[self.poll.pk])

    def test_logged_in_non_voter_sees_no_comment_text(self):
        self.client.force_login(make_user("izleyici"))
        resp = self.client.get(self.url)
        self.assertContains(resp, "oy verdikten sonra görünür")
        self.assertContains(resp, "Oy ver, 1 yorumu gör")
        self.assertContains(resp, 'class="locked-preview" aria-hidden="true"')
        self.assertNotContains(resp, "Sinema bence çok önde")
        self.assertNotContains(resp, 'class="comment-form"')

    def test_guest_non_voter_sees_no_comment_text(self):
        resp = self.client.get(self.url)
        self.assertNotContains(resp, "Sinema bence çok önde")
        self.assertContains(resp, "data-locked")

    def test_voter_sees_comments_and_form(self):
        self.client.force_login(self.voter)
        resp = self.client.get(self.url)
        self.assertContains(resp, "Sinema bence çok önde")
        self.assertContains(resp, 'class="comment-form"')
        self.assertNotContains(resp, "data-locked")

    def test_owner_sees_comments_and_may_write_without_voting(self):
        self.client.force_login(self.author)
        resp = self.client.get(self.url)
        self.assertContains(resp, "Sinema bence çok önde")
        self.assertContains(resp, 'class="comment-form"')

    def test_guest_voter_reads_but_is_asked_to_log_in(self):
        self.client.post(reverse("vote", args=[self.poll.pk]),
                         {"choice": self.poll.choices.last().pk})
        resp = self.client.get(self.url)
        self.assertContains(resp, "Sinema bence çok önde")
        self.assertContains(resp, "Yorum yazmak için")
        self.assertNotContains(resp, 'class="comment-form"')

    def test_closed_poll_shows_comments_to_everyone_but_only_voters_write(self):
        close_poll(self.poll)
        self.client.force_login(make_user("gec_kalan"))
        resp = self.client.get(self.url)
        self.assertContains(resp, "Sinema bence çok önde")
        self.assertContains(resp, "yalnızca ankete oy verenler yazabilir")
        self.assertNotContains(resp, 'class="comment-form"')

    def test_comment_text_is_escaped_and_email_never_shown(self):
        Comment.objects.create(poll=self.poll, author=self.voter,
                               text="<script>alert(1)</script>\nikinci satır")
        self.client.force_login(self.voter)
        resp = self.client.get(self.url)
        self.assertContains(resp, "&lt;script&gt;alert(1)&lt;/script&gt;<br>ikinci satır")
        self.assertNotContains(resp, "<script>alert(1)")
        self.assertNotContains(resp, "oycu@example.com")
        self.assertNotContains(resp, "yazar@example.com")

    def test_owner_badge(self):
        Comment.objects.create(poll=self.poll, author=self.author, text="Ben sahibiyim")
        self.client.force_login(self.voter)
        resp = self.client.get(self.url)
        self.assertContains(resp, "Anketin sahibi")
        self.assertContains(resp, 'class="comment is-owner"', count=1)
        self.assertContains(resp, 'class="count-pill" aria-label="2 yorum">2<')

    def test_locked_without_comments_has_no_fake_rows(self):
        Comment.objects.all().delete()
        resp = self.client.get(self.url)
        self.assertContains(resp, "Henüz yorum yok")
        self.assertNotContains(resp, "locked-preview")

    def test_empty_state_invites_first_comment(self):
        Comment.objects.all().delete()
        self.client.force_login(self.voter)
        self.assertContains(self.client.get(self.url), "İlk yorumu sen yaz")

    def test_feed_card_shows_comment_count(self):
        self.assertContains(self.client.get(reverse("feed")), "💬 1")


class CommentCreateTests(TestCase):
    def setUp(self):
        self.author = make_user("yazar")
        self.poll = make_poll(self.author)
        self.voter = make_user("oycu")
        vote_for(self.voter, self.poll)
        self.url = reverse("comment_create", args=[self.poll.pk])

    def post(self, text):
        return self.client.post(self.url, {"text": text})

    def test_voter_can_comment(self):
        self.client.force_login(self.voter)
        resp = self.post("  Bence sinema  ")
        comment = Comment.objects.get()
        self.assertRedirects(resp, reverse("poll_detail", args=[self.poll.pk]) + f"#yorum-{comment.pk}",
                             fetch_redirect_response=False)
        self.assertEqual(comment.text, "Bence sinema")
        self.assertEqual(comment.author, self.voter)

    def test_owner_can_comment_without_voting(self):
        self.client.force_login(self.author)
        self.assertEqual(self.post("Teşekkürler!").status_code, 302)
        self.assertEqual(Comment.objects.count(), 1)

    def test_non_voter_forbidden(self):
        self.client.force_login(make_user("izleyici"))
        self.assertEqual(self.post("Oy vermeden yorum").status_code, 403)
        close_poll(self.poll)
        self.assertEqual(self.post("Kapandıktan sonra").status_code, 403)
        self.assertEqual(Comment.objects.count(), 0)

    def test_guest_redirected_to_login(self):
        vote_for(None, self.poll, self.poll.choices.last())
        resp = self.post("Misafir yorumu")
        self.assertEqual(resp.status_code, 302)
        self.assertIn(reverse("login"), resp["Location"])
        self.assertEqual(Comment.objects.count(), 0)

    def test_get_not_allowed(self):
        self.client.force_login(self.voter)
        self.assertEqual(self.client.get(self.url).status_code, 405)

    def test_missing_poll_404(self):
        self.client.force_login(self.voter)
        self.assertEqual(self.client.post(reverse("comment_create", args=[9999]),
                                          {"text": "x"}).status_code, 404)

    @override_settings(EMAIL_VERIFICATION_ENABLED=True)
    def test_unverified_voter_forbidden(self):
        unverified = make_user("dogrulanmamis", verified=False)
        vote_for(unverified, self.poll)
        self.client.force_login(unverified)
        page = self.client.get(reverse("poll_detail", args=[self.poll.pk]))
        self.assertContains(page, "önce e-posta adresini doğrula")
        self.assertNotContains(page, 'class="comment-form"')
        self.assertEqual(self.post("Doğrulamadan").status_code, 403)
        self.assertEqual(Comment.objects.count(), 0)

    def test_empty_and_too_long_rejected(self):
        self.client.force_login(self.voter)
        for text in ("", "   \n  "):
            self.assertContains(self.post(text), "Yorum boş olamaz", status_code=400)
        resp = self.post("x" * 301)
        self.assertContains(resp, "en fazla 300 karakter olabilir (şu an 301)", status_code=400)
        self.assertContains(resp, "x" * 301, status_code=400)  # what was typed is kept
        self.assertEqual(Comment.objects.count(), 0)

    def test_exactly_300_allowed_and_textarea_says_300(self):
        self.client.force_login(self.voter)
        page = self.client.get(reverse("poll_detail", args=[self.poll.pk]))
        self.assertContains(page, 'maxlength="300"')
        self.assertContains(page, 'data-counter="300"')
        self.assertEqual(self.post("y" * 300).status_code, 302)
        self.assertEqual(len(Comment.objects.get().text), 300)

    def test_crlf_counts_as_one_character_and_blank_lines_collapse(self):
        self.client.force_login(self.voter)
        text = ("a" * 149) + "\r\n" + ("b" * 150)  # 300 after normalising, 301 raw
        self.assertEqual(self.post(text).status_code, 302)
        self.post_clear_rate()
        self.post("bir\r\n\r\n\r\n\r\niki")
        self.assertEqual(Comment.objects.order_by("-id").first().text, "bir\n\niki")

    def post_clear_rate(self):
        Comment.objects.update(created_at=timezone.now() - timedelta(minutes=5))

    def test_nul_rejected(self):
        self.client.force_login(self.voter)
        self.assertEqual(self.post("kötü\x00karakter").status_code, 400)
        self.assertEqual(Comment.objects.count(), 0)

    def test_fourth_comment_within_a_minute_blocked(self):
        self.client.force_login(self.voter)
        for i in range(3):
            self.assertEqual(self.post(f"yorum {i}").status_code, 302)
        resp = self.post("dördüncü yorum")
        self.assertContains(resp, "Çok hızlı yorum yazıyorsun", status_code=429)
        self.assertContains(resp, "dördüncü yorum", status_code=429)
        self.assertEqual(Comment.objects.count(), 3)
        self.post_clear_rate()
        self.assertEqual(self.post("bir dakika sonra").status_code, 302)


class CommentDeleteTests(TestCase):
    def setUp(self):
        self.author = make_user("yazar")
        self.poll = make_poll(self.author)
        self.writer = make_user("yazan")
        vote_for(self.writer, self.poll)
        self.comment = Comment.objects.create(poll=self.poll, author=self.writer, text="Silinecek")
        self.url = reverse("comment_delete", args=[self.comment.pk])

    def test_writer_can_delete(self):
        self.client.force_login(self.writer)
        resp = self.client.post(self.url)
        self.assertRedirects(resp, reverse("poll_detail", args=[self.poll.pk]) + "#yorumlar",
                             fetch_redirect_response=False)
        self.assertFalse(Comment.objects.exists())

    def test_poll_owner_can_delete(self):
        self.client.force_login(self.author)
        self.client.post(self.url)
        self.assertFalse(Comment.objects.exists())

    def test_others_cannot_delete(self):
        other = make_user("baskasi")
        vote_for(other, self.poll)
        self.client.force_login(other)
        self.assertEqual(self.client.post(self.url).status_code, 403)
        page = self.client.get(reverse("poll_detail", args=[self.poll.pk]))
        self.assertNotContains(page, reverse("comment_delete", args=[self.comment.pk]))
        self.client.logout()
        self.assertEqual(self.client.post(self.url).status_code, 302)  # to login
        self.assertTrue(Comment.objects.exists())

    def test_get_not_allowed(self):
        self.client.force_login(self.writer)
        self.assertEqual(self.client.get(self.url).status_code, 405)
        self.assertTrue(Comment.objects.exists())

    def test_delete_button_uses_confirm_dialog(self):
        self.client.force_login(self.writer)
        page = self.client.get(reverse("poll_detail", args=[self.poll.pk]))
        self.assertContains(page, 'data-confirm-title="Yorumu sil?"')


class ReportTests(TestCase):
    def setUp(self):
        self.author = make_user("yazar")
        self.poll = make_poll(self.author)
        self.writer = make_user("yazan")
        vote_for(self.writer, self.poll)
        self.comment = Comment.objects.create(poll=self.poll, author=self.writer, text="Kötü yorum")
        self.reporter = make_user("bildiren")
        self.poll_url = reverse("report_poll", args=[self.poll.pk])
        self.comment_url = reverse("report_comment", args=[self.comment.pk])

    def test_report_poll_once(self):
        self.client.force_login(self.reporter)
        resp = self.client.post(self.poll_url, {"reason": "spam"}, follow=True)
        self.assertContains(resp, "Bildirimin alındı")
        resp = self.client.post(self.poll_url, {"reason": "hakaret"}, follow=True)
        self.assertContains(resp, "zaten bildirdin")
        report = Report.objects.get()
        self.assertEqual((report.poll, report.comment, report.reason), (self.poll, None, "spam"))

    def test_invalid_reason_rejected(self):
        self.client.force_login(self.reporter)
        for data in ({}, {"reason": "uydurma"}):
            resp = self.client.post(self.poll_url, data, follow=True)
            self.assertContains(resp, "Bir bildirim sebebi seç")
        self.assertFalse(Report.objects.exists())

    def test_cannot_report_own_poll_or_comment(self):
        self.client.force_login(self.author)
        self.assertEqual(self.client.post(self.poll_url, {"reason": "spam"}).status_code, 403)
        self.client.force_login(self.writer)
        self.assertEqual(self.client.post(self.comment_url, {"reason": "spam"}).status_code, 403)
        self.assertFalse(Report.objects.exists())

    def test_comment_report_needs_visible_comments(self):
        self.client.force_login(self.reporter)  # has not voted: comments hidden
        self.assertEqual(self.client.post(self.comment_url, {"reason": "spam"}).status_code, 403)
        vote_for(self.reporter, self.poll)
        resp = self.client.post(self.comment_url, {"reason": "hakaret"})
        self.assertEqual(resp.status_code, 302)
        report = Report.objects.get()
        self.assertEqual((report.comment, report.poll), (self.comment, None))

    def test_guest_cannot_report(self):
        for url in (self.poll_url, self.comment_url):
            resp = self.client.post(url, {"reason": "spam"})
            self.assertIn(reverse("login"), resp["Location"])
        self.assertFalse(Report.objects.exists())

    def test_report_box_shown_only_where_allowed(self):
        detail = reverse("poll_detail", args=[self.poll.pk])
        self.assertNotContains(self.client.get(detail), "Bildir")  # guest
        self.client.force_login(self.author)
        page = self.client.get(detail)
        self.assertNotContains(page, self.poll_url)  # own poll
        self.assertContains(page, self.comment_url)  # someone else's comment
        self.client.force_login(self.writer)
        page = self.client.get(detail)
        self.assertContains(page, self.poll_url)
        self.assertNotContains(page, self.comment_url)  # own comment

    def test_reported_item_shows_bildirildi_and_can_be_withdrawn(self):
        vote_for(self.reporter, self.poll)
        self.client.force_login(self.reporter)
        detail = reverse("poll_detail", args=[self.poll.pk])
        withdraw_poll = reverse("withdraw_poll_report", args=[self.poll.pk])
        withdraw_comment = reverse("withdraw_comment_report", args=[self.comment.pk])
        page = self.client.get(detail)
        self.assertNotContains(page, "Bildirildi")
        self.assertNotContains(page, withdraw_poll)

        self.client.post(self.poll_url, {"reason": "spam"})
        page = self.client.get(detail)
        self.assertContains(page, "✓ Bildirildi", count=1)  # the poll only, not the comment
        self.assertContains(page, withdraw_poll)
        self.assertNotContains(page, withdraw_comment)
        self.assertContains(page, self.comment_url)  # comment can still be reported

        resp = self.client.post(withdraw_poll, follow=True)
        self.assertContains(resp, "Bildirimini geri çektin")
        self.assertFalse(Report.objects.exists())
        self.assertNotContains(self.client.get(detail), "Bildirildi")

        self.client.post(self.comment_url, {"reason": "hakaret"})
        self.assertContains(self.client.get(detail), withdraw_comment)
        self.client.post(withdraw_comment)
        self.assertFalse(Report.objects.exists())
        # Reporting again after withdrawing works.
        self.client.post(self.comment_url, {"reason": "spam"})
        self.assertEqual(Report.objects.get().reason, "spam")

    def test_withdraw_touches_only_own_report(self):
        other = make_user("baska")
        theirs = Report.objects.create(reporter=other, poll=self.poll, reason="spam")
        Report.objects.create(reporter=other, comment=self.comment, reason="spam")
        mine = Report.objects.create(reporter=self.reporter, poll=self.poll, reason="hakaret")
        self.client.force_login(self.reporter)
        self.client.post(reverse("withdraw_poll_report", args=[self.poll.pk]))
        self.assertFalse(Report.objects.filter(pk=mine.pk).exists())
        self.assertTrue(Report.objects.filter(pk=theirs.pk).exists())
        resp = self.client.post(reverse("withdraw_comment_report", args=[self.comment.pk]), follow=True)
        self.assertContains(resp, "bir bildirimin yok")
        self.assertEqual(Report.objects.filter(reporter=other).count(), 2)

    def test_withdraw_needs_login_post_and_existing_target(self):
        Report.objects.create(reporter=self.reporter, poll=self.poll, reason="spam")
        url = reverse("withdraw_poll_report", args=[self.poll.pk])
        self.assertIn(reverse("login"), self.client.post(url)["Location"])
        self.client.force_login(self.reporter)
        self.assertEqual(self.client.get(url).status_code, 405)
        self.assertEqual(self.client.post(reverse("withdraw_poll_report", args=[999])).status_code, 404)
        self.assertEqual(self.client.post(reverse("withdraw_comment_report", args=[999])).status_code, 404)
        self.assertEqual(Report.objects.count(), 1)

    def test_deleting_target_removes_reports(self):
        Report.objects.create(reporter=self.reporter, comment=self.comment, reason="spam")
        Report.objects.create(reporter=self.reporter, poll=self.poll, reason="spam")
        self.poll.delete()
        self.assertFalse(Report.objects.exists())

    def test_admin_lists_reports(self):
        from django.contrib.auth import get_user_model
        Report.objects.create(reporter=self.reporter, comment=self.comment, reason="hakaret")
        Report.objects.create(reporter=self.reporter, poll=self.poll, reason="spam")
        admin = get_user_model().objects.create_superuser("yonetici", "admin@example.com", "Guclu-Parola-91")
        self.client.force_login(admin)
        resp = self.client.get(reverse("admin:polls_report_changelist"))
        self.assertContains(resp, "Kötü yorum")
        self.assertContains(resp, reverse("admin:polls_report_review", args=["yorum", self.comment.pk]))
        self.assertEqual(self.client.get(reverse("admin:polls_comment_changelist")).status_code, 200)


class VoteRateLimitTests(TestCase):
    def setUp(self):
        author = make_user("yazar")
        self.polls = [make_poll(author, question=f"Anket numara {i}") for i in range(32)]

    def vote(self, poll, ip="10.1.1.1", **headers):
        # A fresh client per vote: a new guest each time, like someone clearing cookies.
        from django.test import Client
        return Client().post(reverse("vote", args=[poll.pk]), {"choice": poll.choices.first().pk},
                             REMOTE_ADDR=ip, HTTP_ACCEPT="application/json", **headers)

    def test_31st_vote_from_one_ip_blocked(self):
        for poll in self.polls[:30]:
            self.assertEqual(self.vote(poll).status_code, 200)
        resp = self.vote(self.polls[30])
        self.assertEqual(resp.status_code, 429)
        self.assertIn("Çok hızlı oy veriyorsun", resp.json()["error"])
        self.assertEqual(Vote.objects.count(), 30)
        # Another IP is unaffected; old events stop counting.
        self.assertEqual(self.vote(self.polls[30], ip="10.1.1.2").status_code, 200)
        RateEvent.objects.update(created_at=timezone.now() - timedelta(minutes=11))
        self.assertEqual(self.vote(self.polls[31]).status_code, 200)

    def test_ipv6_counts_per_64(self):
        for i, poll in enumerate(self.polls[:30]):
            self.vote(poll, ip=f"2001:db8:1:2::{i + 1:x}")
        self.assertEqual(self.vote(self.polls[30], ip="2001:db8:1:2::ff").status_code, 429)

    def test_rejected_votes_not_counted(self):
        poll = self.polls[0]
        from django.test import Client
        client = Client()
        data = {"choice": poll.choices.first().pk}
        client.post(reverse("vote", args=[poll.pk]), data, REMOTE_ADDR="10.1.1.1")
        for _ in range(40):  # all 409: already voted
            client.post(reverse("vote", args=[poll.pk]), data, REMOTE_ADDR="10.1.1.1")
        self.assertEqual(RateEvent.objects.filter(scope="vote").count(), 1)

    def test_form_post_gets_a_message(self):
        RateEvent.objects.bulk_create(
            RateEvent(scope="vote", key="10.1.1.1", created_at=timezone.now()) for _ in range(30))
        from django.test import Client
        client = Client()
        resp = client.post(reverse("vote", args=[self.polls[0].pk]),
                           {"choice": self.polls[0].choices.first().pk}, REMOTE_ADDR="10.1.1.1",
                           follow=True)
        self.assertContains(resp, "Çok hızlı oy veriyorsun")
        self.assertFalse(Vote.objects.exists())


class QueryCountTests(TestCase):
    """No query per poll or per comment: page cost stays flat as content grows."""

    def setUp(self):
        self.author = make_user("yazar")
        self.viewer = make_user("izleyen")
        self.client.force_login(self.viewer)

    def count(self, url):
        with CaptureQueriesContext(connection) as ctx:
            self.assertEqual(self.client.get(url).status_code, 200)
        return len(ctx.captured_queries)

    def add_polls(self, n):
        for i in range(n):
            poll = make_poll(self.author, question=f"Soru numarası {Poll.objects.count()}",
                             texts=("a", "b", "c"))
            vote_for(self.viewer, poll)
            Comment.objects.create(poll=poll, author=self.author, text="yorum")

    def test_feed_and_tabs_flat(self):
        for params in ("", "?sekme=populer", "?sekme=oy-vermediklerim", "?q=Soru"):
            Poll.objects.all().delete()
            self.add_polls(2)
            few = self.count(reverse("feed") + params)
            self.add_polls(6)
            self.assertEqual(self.count(reverse("feed") + params), few, params)

    def test_profile_flat(self):
        self.add_polls(2)
        few = self.count("/@yazar/")
        self.add_polls(6)
        self.assertEqual(self.count("/@yazar/"), few)

    def test_detail_flat_in_comments(self):
        poll = make_poll(self.author)
        vote_for(self.viewer, poll)
        url = reverse("poll_detail", args=[poll.pk])
        Comment.objects.create(poll=poll, author=self.author, text="bir")
        few = self.count(url)
        for i in range(8):
            Comment.objects.create(poll=poll, author=make_user(f"yorumcu{i}"), text=f"yorum {i}")
        self.assertEqual(self.count(url), few)

    def test_popular_totals_not_inflated_by_comments(self):
        quiet = make_poll(self.author, question="Az oylu ama çok yorumlu")
        busy = make_poll(self.author, question="Çok oylu anket")
        for i in range(3):
            vote_for(make_user(f"o{i}"), busy)
        vote_for(make_user("tek"), quiet)
        for i in range(10):
            Comment.objects.create(poll=quiet, author=self.author, text=f"y{i}")
        resp = self.client.get(reverse("feed") + "?sekme=populer")
        polls = list(resp.context["page"].object_list)
        self.assertEqual([p.question for p in polls][:2], ["Çok oylu anket", "Az oylu ama çok yorumlu"])
        self.assertEqual({p.question: p.comment_count for p in polls}["Az oylu ama çok yorumlu"], 10)
