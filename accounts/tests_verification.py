"""E-mail verification and the sign-up rate limit (Phase 4)."""
import re
from unittest import mock

from django.contrib.auth import get_user_model
from django.core import mail, signing
from django.test import TestCase, override_settings
from django.urls import reverse

from polls.models import Poll

from .models import RateEvent
from .views import make_verification_token

User = get_user_model()
PASSWORD = "Guclu-Parola-91"


def signup(client, n, ip="10.0.0.1"):
    return client.post(reverse("register"), {
        "username": f"yeni_{n}", "email": f"yeni{n}@example.com",
        "password1": PASSWORD, "password2": PASSWORD, "age": "on", "terms": "on",
    }, REMOTE_ADDR=ip)


def link_from(message):
    return re.search(r"https?://\S+", message.body).group(0)


@override_settings(EMAIL_VERIFICATION_ENABLED=True)
class VerificationTests(TestCase):
    def test_new_account_is_unverified_and_gets_a_link(self):
        resp = signup(self.client, 1)
        self.assertRedirects(resp, reverse("feed"))
        user = User.objects.get()
        self.assertFalse(user.email_verified)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["yeni1@example.com"])
        self.assertIn("/eposta-dogrula/", link_from(mail.outbox[0]))

    def test_unverified_cannot_open_polls(self):
        signup(self.client, 1)
        for resp in (self.client.get(reverse("poll_create")),
                     self.client.post(reverse("poll_create"),
                                      {"question": "Doğrulamasız anket?", "choices": ["a", "b"]})):
            self.assertRedirects(resp, reverse("feed"), fetch_redirect_response=False)
        self.assertEqual(Poll.objects.count(), 0)

    def test_banner_shown_without_revealing_the_address(self):
        signup(self.client, 1)
        resp = self.client.get(reverse("feed"))
        self.assertContains(resp, "E-posta adresini henüz doğrulamadın")
        self.assertNotContains(resp, "yeni1@example.com")

    def test_link_verifies_and_unlocks_poll_creation(self):
        signup(self.client, 1)
        link = link_from(mail.outbox[0])
        resp = self.client.get(link)
        self.assertRedirects(resp, reverse("feed"), fetch_redirect_response=False)
        self.assertTrue(User.objects.get().email_verified)
        self.assertEqual(self.client.get(reverse("poll_create")).status_code, 200)
        self.assertNotContains(self.client.get(reverse("feed")), "henüz doğrulamadın")
        # Clicking again is harmless.
        self.assertEqual(self.client.get(link).status_code, 302)

    def test_link_works_without_being_logged_in(self):
        signup(self.client, 1)
        link = link_from(mail.outbox[0])
        self.client.post(reverse("logout"))
        self.client.get(link)
        self.assertTrue(User.objects.get().email_verified)
        self.assertNotIn("_auth_user_id", self.client.session)  # verifying never logs in

    def test_tampered_link_rejected(self):
        signup(self.client, 1)
        link = link_from(mail.outbox[0])
        resp = self.client.get(link[:-3] + "xyz/")
        self.assertEqual(resp.status_code, 400)
        self.assertContains(resp, "Link geçersiz", status_code=400)
        self.assertFalse(User.objects.get().email_verified)

    def test_token_for_other_salt_or_address_rejected(self):
        user = User.objects.create_user("ayse", "ayse@example.com", PASSWORD)
        forged = signing.dumps({"u": user.pk, "e": user.email}, salt="baska.salt")
        other = signing.dumps({"u": user.pk, "e": "baska@example.com"}, salt="accounts.email-verify")
        for token in (forged, other):
            self.assertEqual(self.client.get(reverse("verify_email", args=[token])).status_code, 400)
        self.assertFalse(User.objects.get().email_verified)

    def test_expired_link_rejected(self):
        user = User.objects.create_user("ayse", "ayse@example.com", PASSWORD)
        token = make_verification_token(user)
        with mock.patch("django.core.signing.time.time", return_value=4102444800):  # year 2100
            resp = self.client.get(reverse("verify_email", args=[token]))
        self.assertContains(resp, "süresi dolmuş", status_code=400)
        self.assertFalse(User.objects.get().email_verified)

    def test_resend_sends_a_new_link_and_is_limited(self):
        signup(self.client, 1)
        mail.outbox.clear()
        url = reverse("resend_verification")
        for _ in range(3):
            resp = self.client.post(url, {"next": "/"})
            self.assertRedirects(resp, "/", fetch_redirect_response=False)
        self.assertEqual(len(mail.outbox), 3)
        resp = self.client.post(url, follow=True)
        self.assertContains(resp, "Çok fazla doğrulama maili")
        self.assertEqual(len(mail.outbox), 3)

    def test_resend_ignores_offsite_next(self):
        signup(self.client, 1)
        resp = self.client.post(reverse("resend_verification"), {"next": "https://evil.example/"})
        self.assertRedirects(resp, reverse("feed"), fetch_redirect_response=False)

    def test_resend_requires_login_and_post(self):
        url = reverse("resend_verification")
        self.assertEqual(self.client.post(url).status_code, 302)
        self.assertEqual(len(mail.outbox), 0)
        signup(self.client, 1)
        self.assertEqual(self.client.get(url).status_code, 405)

    def test_resend_when_already_verified(self):
        user = User.objects.create_user("ayse", "ayse@example.com", PASSWORD, email_verified=True)
        self.client.force_login(user)
        resp = self.client.post(reverse("resend_verification"), follow=True)
        self.assertContains(resp, "zaten doğrulanmış")
        self.assertEqual(len(mail.outbox), 0)

    def test_mail_failure_does_not_break_signup(self):
        with mock.patch("accounts.views.send_mail", side_effect=OSError("smtp down")):
            with self.assertLogs("accounts.views", "ERROR"):
                resp = signup(self.client, 1)
        self.assertRedirects(resp, reverse("feed"))
        self.assertEqual(User.objects.count(), 1)

    def test_superuser_counts_as_verified(self):
        admin = User.objects.create_superuser("yonetici", "admin@example.com", PASSWORD)
        self.assertTrue(admin.email_verified)


@override_settings(EMAIL_VERIFICATION_ENABLED=False)
class VerificationDisabledTests(TestCase):
    def test_no_mail_no_banner_and_polls_allowed(self):
        signup(self.client, 1)
        self.assertEqual(len(mail.outbox), 0)
        self.assertNotContains(self.client.get(reverse("feed")), "henüz doğrulamadın")
        self.assertEqual(self.client.get(reverse("poll_create")).status_code, 200)


@override_settings(EMAIL_VERIFICATION_ENABLED=False)
class SignupRateLimitTests(TestCase):
    def test_fourth_signup_from_one_ip_blocked(self):
        for n in range(3):
            self.assertEqual(signup(self.client, n).status_code, 302)
            self.client.post(reverse("logout"))
        resp = signup(self.client, 3)
        self.assertContains(resp, "çok fazla hesap açıldı", status_code=429)
        self.assertEqual(User.objects.count(), 3)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_other_ip_and_failed_signups_not_counted(self):
        for n in range(3):
            signup(self.client, n)
            self.client.post(reverse("logout"))
        self.assertEqual(signup(self.client, 3, ip="10.0.0.2").status_code, 302)
        self.client.post(reverse("logout"))
        # Invalid forms (here: mismatched passwords) do not use up the limit.
        RateEvent.objects.all().delete()
        for _ in range(5):
            self.client.post(reverse("register"), {
                "username": "hatali", "email": "h@example.com",
                "password1": PASSWORD, "password2": "farkli"}, REMOTE_ADDR="10.0.0.9")
        self.assertEqual(signup(self.client, 9, ip="10.0.0.9").status_code, 302)

    def test_old_signups_expire(self):
        from datetime import timedelta
        from django.utils import timezone
        for n in range(3):
            signup(self.client, n)
            self.client.post(reverse("logout"))
        RateEvent.objects.update(created_at=timezone.now() - timedelta(hours=2))
        self.assertEqual(signup(self.client, 3).status_code, 302)
