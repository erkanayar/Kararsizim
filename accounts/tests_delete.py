"""Deleting one's own account from the settings page."""
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core import mail
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from polls.models import Choice, Comment, Notification, Poll, Report, Vote
from polls.views import ACCOUNT_COOKIE

from .models import LoginAttempt, RateEvent

User = get_user_model()
PASSWORD = "Guclu-Parola-91"


def make_user(name, **extra):
    return User.objects.create_user(name, f"{name}@example.com", PASSWORD, **extra)


def make_poll(author, question="Sinema mı restoran mı?"):
    poll = Poll.objects.create(author=author, question=question)
    for i, text in enumerate(("Sinema", "Restoran")):
        Choice.objects.create(poll=poll, text=text, order=i)
    return poll


class AccountDeleteTests(TestCase):
    def setUp(self):
        self.user = make_user("silinecek")
        self.other = make_user("kalan")
        self.client.login(username="silinecek@example.com", password=PASSWORD)
        self.url = reverse("account_settings")

    def delete(self, password=PASSWORD, confirm=True, ip="203.0.113.9"):
        data = {"action": "delete", "password": password}
        if confirm:
            data["confirm"] = "on"
        return self.client.post(self.url, data, REMOTE_ADDR=ip)

    # page

    def test_settings_page_has_delete_section_at_the_bottom(self):
        html = self.client.get(self.url).content.decode()
        self.assertIn('id="hesabi-sil"', html)
        self.assertIn('name="action" value="delete"', html)
        self.assertIn('data-confirm-tone="danger"', html)
        self.assertIn("confirm-dialog.js", html)
        self.assertGreater(html.index('id="hesabi-sil"'), html.index('id="password-heading"'))

    # refusals

    def test_wrong_password_keeps_account(self):
        resp = self.delete(password="yanlis-parola")
        self.assertEqual(resp.status_code, 400)
        self.assertContains(resp, "Parola yanlış.", status_code=400)
        self.assertTrue(User.objects.filter(pk=self.user.pk).exists())

    def test_missing_confirmation_keeps_account(self):
        resp = self.delete(confirm=False)
        self.assertContains(resp, "Devam etmek için bu kutuyu işaretle.", status_code=400)
        self.assertTrue(User.objects.filter(pk=self.user.pk).exists())

    def test_empty_password_keeps_account(self):
        self.assertEqual(self.delete(password="").status_code, 400)
        self.assertTrue(User.objects.filter(pk=self.user.pk).exists())

    def test_wrong_password_counts_towards_lockout(self):
        for _ in range(5):
            self.delete(password="yanlis-parola")
        # Locked now: even the right password is refused.
        resp = self.delete()
        self.assertEqual(resp.status_code, 400)
        self.assertTrue(User.objects.filter(pk=self.user.pk).exists())
        self.assertTrue(LoginAttempt.objects.exists())

    def test_requires_login_and_post(self):
        self.client.logout()
        resp = self.client.post(self.url, {"action": "delete", "password": PASSWORD, "confirm": "on"})
        self.assertRedirects(resp, f"{reverse('login')}?next={self.url}")
        self.assertEqual(User.objects.count(), 2)

    def test_get_never_deletes(self):
        self.client.get(self.url, {"action": "delete", "password": PASSWORD, "confirm": "on"})
        self.assertTrue(User.objects.filter(pk=self.user.pk).exists())

    def test_only_own_account_can_be_deleted(self):
        # There is no way to name another account; extra fields are ignored.
        self.client.post(self.url, {"action": "delete", "password": PASSWORD, "confirm": "on",
                                    "user": self.other.pk, "pk": self.other.pk})
        self.assertFalse(User.objects.filter(pk=self.user.pk).exists())
        self.assertTrue(User.objects.filter(pk=self.other.pk).exists())

    def test_other_users_password_does_not_work(self):
        other = make_user("baskasi")
        other.set_password("Baska-Parola-55")
        other.save()
        self.assertEqual(self.delete(password="Baska-Parola-55").status_code, 400)
        self.assertTrue(User.objects.filter(pk=self.user.pk).exists())

    def test_admin_accounts_cannot_delete_themselves_here(self):
        admin = make_user("yonetici", is_staff=True, is_superuser=True)
        self.client.force_login(admin)
        self.assertContains(self.client.get(self.url), "Yönetici hesapları buradan silinemez")
        self.assertNotContains(self.client.get(self.url), 'value="delete"')
        resp = self.client.post(self.url, {"action": "delete", "password": PASSWORD, "confirm": "on"})
        self.assertEqual(resp.status_code, 403)
        self.assertTrue(User.objects.filter(pk=admin.pk).exists())

    # success

    def test_deletes_account_logs_out_and_says_so(self):
        resp = self.delete()
        # Don't follow the redirect here: that page view would use up the message.
        self.assertRedirects(resp, reverse("feed"), fetch_redirect_response=False)
        self.assertFalse(User.objects.filter(pk=self.user.pk).exists())
        self.assertNotIn("_auth_user_id", self.client.session)
        page = self.client.get(reverse("feed"))
        self.assertContains(page, "Hesabın ve sana ait tüm içerik silindi.")
        self.assertContains(page, reverse("login"))
        # The old profile URL is gone.
        self.assertEqual(self.client.get("/@silinecek/").status_code, 404)

    def test_everything_belonging_to_the_user_is_deleted(self):
        own_poll = make_poll(self.user, "Benim anketim burada mı?")
        others_poll = make_poll(self.other, "Başkasının anketi kalsın mı?")
        # Others' activity on the user's poll goes with it.
        Vote.objects.create(user=self.other, poll=own_poll, choice=own_poll.choices.first())
        Vote.objects.create(voter_token="misafir", poll=own_poll, choice=own_poll.choices.first())
        others_comment_on_own = Comment.objects.create(poll=own_poll, author=self.other, text="a")
        Notification.objects.create(recipient=self.user, comment=others_comment_on_own)
        Report.objects.create(reporter=self.other, poll=own_poll, reason="spam")
        # The user's activity on others' polls goes too.
        Vote.objects.create(user=self.user, poll=others_poll, choice=others_poll.choices.last())
        own_comment = Comment.objects.create(poll=others_poll, author=self.user, text="benim yorumum")
        Notification.objects.create(recipient=self.other, comment=own_comment)
        Report.objects.create(reporter=self.user, poll=others_poll, reason="diger")
        Report.objects.create(reporter=self.other, comment=own_comment, reason="hakaret")
        RateEvent.objects.create(scope="username", key=str(self.user.pk), created_at=timezone.now())
        RateEvent.objects.create(scope="verify-mail", key=str(self.user.pk), created_at=timezone.now())

        self.delete()

        self.assertFalse(Poll.objects.filter(pk=own_poll.pk).exists())
        self.assertFalse(Choice.objects.filter(poll_id=own_poll.pk).exists())
        self.assertFalse(Vote.objects.filter(poll_id=own_poll.pk).exists())
        self.assertFalse(Vote.objects.filter(user_id=self.user.pk).exists())
        self.assertFalse(Comment.objects.filter(author_id=self.user.pk).exists())
        self.assertFalse(Comment.objects.filter(poll_id=own_poll.pk).exists())
        self.assertFalse(Notification.objects.exists())
        self.assertFalse(Report.objects.exists())
        self.assertFalse(RateEvent.objects.filter(key=str(self.user.pk)).exists())
        # Other people's own things on their own polls stay.
        self.assertTrue(Poll.objects.filter(pk=others_poll.pk).exists())
        self.assertEqual(others_poll.choices.count(), 2)
        self.assertTrue(User.objects.filter(pk=self.other.pk).exists())

    def test_vote_count_on_others_poll_drops(self):
        poll = make_poll(self.other)
        Vote.objects.create(user=self.user, poll=poll, choice=poll.choices.first())
        Vote.objects.create(voter_token="x", poll=poll, choice=poll.choices.first())
        self.delete()
        self.assertEqual(Vote.objects.filter(poll=poll).count(), 1)

    def test_rate_events_of_others_and_ip_scopes_stay(self):
        RateEvent.objects.create(scope="vote", key=str(self.user.pk), created_at=timezone.now())
        RateEvent.objects.create(scope="username", key=str(self.other.pk), created_at=timezone.now())
        self.delete()
        # "vote" is keyed by IP, so a key that happens to equal the id is not the user's.
        self.assertTrue(RateEvent.objects.filter(scope="vote").exists())
        self.assertTrue(RateEvent.objects.filter(scope="username", key=str(self.other.pk)).exists())

    def test_voted_as_cookie_is_cleared(self):
        poll = make_poll(self.other)
        self.client.post(reverse("vote", args=[poll.pk]), {"choice": poll.choices.first().pk})
        self.assertIn(ACCOUNT_COOKIE, self.client.cookies)
        resp = self.delete()
        self.assertEqual(resp.cookies[ACCOUNT_COOKIE].value, "")

    def test_confirmation_mail_without_secrets(self):
        self.delete()
        self.assertEqual(len(mail.outbox), 1)
        msg = mail.outbox[0]
        self.assertEqual(msg.to, ["silinecek@example.com"])
        self.assertIn("hesabın silindi", msg.subject)
        self.assertIn("@silinecek", msg.body)
        self.assertNotIn(PASSWORD, msg.body)

    def test_mail_failure_does_not_block_deletion(self):
        from unittest import mock
        with mock.patch("accounts.views.send_mail", side_effect=OSError("smtp down")), \
                self.assertLogs("accounts.views", level="ERROR"):
            resp = self.delete()
        self.assertRedirects(resp, reverse("feed"))
        self.assertFalse(User.objects.filter(pk=self.user.pk).exists())

    def test_other_sessions_of_the_account_stop_working(self):
        from django.test import Client
        second = Client()
        second.login(username="silinecek@example.com", password=PASSWORD)
        self.delete()
        resp = second.get(self.url)
        self.assertRedirects(resp, f"{reverse('login')}?next={self.url}")

    def test_email_can_register_again(self):
        self.delete()
        self.client.post(reverse("register"), {
            "username": "silinecek", "email": "silinecek@example.com",
            "password1": "Yepyeni-Parola-42", "password2": "Yepyeni-Parola-42", "age": "on", "terms": "on",
        }, REMOTE_ADDR="198.51.100.4")
        self.assertTrue(User.objects.filter(email="silinecek@example.com").exists())

    def test_old_unread_notification_and_cooldown_do_not_follow_new_account(self):
        RateEvent.objects.create(scope="username", key=str(self.user.pk),
                                 created_at=timezone.now() - timedelta(minutes=5))
        self.delete()
        new = make_user("yeniden")
        self.client.force_login(new)
        self.assertNotContains(self.client.get(self.url), "kaldı.")
