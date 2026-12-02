import re
from datetime import datetime, timedelta
from unittest import mock

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.tokens import PasswordResetTokenGenerator
from django.core import mail
from django.db import IntegrityError
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .forms import RegisterForm
from . import throttle
from .models import LoginAttempt, RateEvent

User = get_user_model()

VALID = {
    "username": "ayse_k",
    "email": "ayse@example.com",
    "password1": "Guclu-Parola-91",
    "password2": "Guclu-Parola-91",
    "age": "on",
    "terms": "on",
}


class RegisterTests(TestCase):
    def test_terms_must_be_ticked(self):
        data = {k: v for k, v in VALID.items() if k != "terms"}
        resp = self.client.post(reverse("register"), data)
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Kayıt olmak için Kullanım Koşulları&#x27;nı kabul etmelisin.")
        self.assertFalse(User.objects.exists())
        resp = self.client.post(reverse("register"), {**data, "terms": ""})
        self.assertFalse(User.objects.exists())

    def test_age_must_be_declared(self):
        # 5651 ek md. 4/7: no accounts for under-15s (user's decision: declaration at sign-up).
        data = {k: v for k, v in VALID.items() if k != "age"}
        resp = self.client.post(reverse("register"), data)
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Kayıt olmak için 15 yaşını doldurmuş olmalısın.")
        self.assertFalse(User.objects.exists())
        html = self.client.get(reverse("register")).content.decode()
        box = re.search(r'<input type="checkbox" name="age"[^>]*>', html).group(0)
        self.assertIn("required", box)
        self.assertNotIn("checked", box)
        self.assertIn("15 yaşını doldurdum.", html)
        self.assertContains(self.client.get(reverse("terms")), "15 yaşını doldurmuş olmalısın")

    def test_terms_checkbox_unticked_with_link_and_kvkk_only_linked(self):
        html = self.client.get(reverse("register")).content.decode()
        box = re.search(r'<input type="checkbox" name="terms"[^>]*>', html).group(0)
        self.assertIn("required", box)
        self.assertNotIn("checked", box)
        self.assertIn('href="/kullanim-kosullari/" target="_blank" rel="noopener">Kullanım Koşulları</a>', html)
        # The KVKK notice is information, never something to tick (KVKK guidance):
        # the only boxes are the age declaration and the terms.
        self.assertEqual(html.count('type="checkbox"'), 2)
        self.assertIn('href="/gizlilik/">Gizlilik ve KVKK Aydınlatma Metni</a>', html)
        self.assertNotIn("kabul etmiş olursun", html)

    def test_register_logs_in_and_redirects_to_feed(self):
        resp = self.client.post(reverse("register"), VALID)
        self.assertRedirects(resp, reverse("feed"))
        self.assertEqual(int(self.client.session["_auth_user_id"]), User.objects.get().pk)

    def test_email_is_lowercased(self):
        self.client.post(reverse("register"), {**VALID, "email": "Ayse@Example.COM"})
        self.assertEqual(User.objects.get().email, "ayse@example.com")

    def test_duplicate_email_rejected(self):
        User.objects.create_user("baska", "ayse@example.com", "Guclu-Parola-91")
        resp = self.client.post(reverse("register"), {**VALID, "email": "AYSE@example.com"})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(User.objects.count(), 1)

    @override_settings(SIGNUP_CHECK_RATE_LIMIT=(3, 3600))
    def test_taken_email_answers_are_limited_per_ip(self):
        User.objects.create_user("baska", "ayse@example.com", "Guclu-Parola-91")
        for _ in range(3):
            resp = self.client.post(reverse("register"), VALID)
            self.assertContains(resp, "zaten bir hesap var")
        resp = self.client.post(reverse("register"), VALID)
        self.assertEqual(resp.status_code, 429)
        self.assertNotContains(resp, "zaten bir hesap var", status_code=429)
        # Even a free address is refused from this IP for now...
        resp = self.client.post(reverse("register"), {**VALID, "email": "yeni@example.com"})
        self.assertEqual(resp.status_code, 429)
        # ...but another client is not affected.
        resp = self.client.post(reverse("register"), {**VALID, "email": "yeni@example.com"},
                                REMOTE_ADDR="10.9.8.7")
        self.assertRedirects(resp, reverse("feed"))

    @override_settings(SIGNUP_CHECK_RATE_LIMIT=(3, 3600))
    def test_other_form_errors_are_not_counted(self):
        for _ in range(5):
            self.client.post(reverse("register"), {**VALID, "password2": "farkli"})
        self.assertRedirects(self.client.post(reverse("register"), VALID), reverse("feed"))

    def test_duplicate_username_rejected_case_insensitive(self):
        User.objects.create_user("Ayse_K", "x@example.com", "Guclu-Parola-91")
        resp = self.client.post(reverse("register"), VALID)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(User.objects.count(), 1)

    def test_invalid_username_rejected(self):
        for bad in ("ab", "a b c", "ayşe", "x" * 31):
            resp = self.client.post(reverse("register"), {**VALID, "username": bad})
            self.assertEqual(resp.status_code, 200, bad)
        self.assertEqual(User.objects.count(), 0)

    def test_signup_race_shows_form_error_instead_of_500(self):
        # Another sign-up took the same e-mail after the form's uniqueness check
        # ran; simulate that by letting the check pass.
        User.objects.create_user("rakip", "ayse@example.com", "Guclu-Parola-91")
        with mock.patch.object(RegisterForm, "clean_email", lambda form: form.cleaned_data["email"]):
            resp = self.client.post(reverse("register"), VALID)
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "az önce alındı")
        self.assertEqual(User.objects.count(), 1)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_password_mismatch_and_weak_rejected(self):
        self.client.post(reverse("register"), {**VALID, "password2": "farkli"})
        self.client.post(reverse("register"), {**VALID, "password1": "123", "password2": "123"})
        self.assertEqual(User.objects.count(), 0)


class LoginTests(TestCase):
    def setUp(self):
        User.objects.create_user("ayse_k", "ayse@example.com", "Guclu-Parola-91")

    def test_login_with_email(self):
        resp = self.client.post(
            reverse("login"), {"username": "Ayse@example.com", "password": "Guclu-Parola-91"}
        )
        self.assertRedirects(resp, reverse("feed"))

    def test_wrong_password(self):
        resp = self.client.post(
            reverse("login"), {"username": "ayse@example.com", "password": "yanlis"}
        )
        self.assertEqual(resp.status_code, 200)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_logout_requires_post(self):
        self.client.login(username="ayse@example.com", password="Guclu-Parola-91")
        self.assertEqual(self.client.get(reverse("logout")).status_code, 405)
        self.client.post(reverse("logout"))
        self.assertNotIn("_auth_user_id", self.client.session)


@override_settings(PASSWORD_RESET_ENABLED=True)
class PasswordResetTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("ayse_k", "ayse@example.com", "Guclu-Parola-91")

    def request_link(self, email="ayse@example.com"):
        return self.client.post(reverse("password_reset"), {"email": email})

    def reset_link(self):
        match = re.search(r"https?://[^/\s]+(/sifre-sifirla/\S+/)", mail.outbox[-1].body)
        return match.group(1)

    def test_login_page_links_to_reset(self):
        self.assertContains(self.client.get(reverse("login")), reverse("password_reset"))

    def test_known_email_gets_link(self):
        resp = self.request_link("Ayse@Example.com")
        self.assertRedirects(resp, reverse("password_reset_done"))
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["ayse@example.com"])
        self.assertIn("@ayse_k", mail.outbox[0].body)
        self.assertIn("5 dakika", mail.outbox[0].body)

    def test_unknown_email_looks_the_same_but_sends_nothing(self):
        resp = self.request_link("yok@example.com")
        self.assertRedirects(resp, reverse("password_reset_done"))
        self.assertEqual(len(mail.outbox), 0)

    def test_link_sets_new_password_once(self):
        self.request_link()
        link = self.reset_link()
        form_url = self.client.get(link).url  # token moves into the session
        resp = self.client.post(form_url, {
            "new_password1": "Yepyeni-Parola-42", "new_password2": "Yepyeni-Parola-42",
        })
        self.assertRedirects(resp, reverse("password_reset_complete"))
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("Yepyeni-Parola-42"))
        # The same link can't be used again.
        self.client.logout()
        resp = self.client.get(link, follow=True)
        self.assertContains(resp, "Link geçersiz")

    def set_new_password(self, p1="Yepyeni-Parola-42", p2=None):
        self.request_link()
        form_url = self.client.get(self.reset_link()).url
        return self.client.post(form_url, {"new_password1": p1, "new_password2": p2 or p1})

    def test_owner_is_notified_after_change(self):
        self.set_new_password()
        self.assertEqual(len(mail.outbox), 2)  # reset link + notification
        note = mail.outbox[1]
        self.assertEqual(note.to, ["ayse@example.com"])
        self.assertEqual(note.subject, "Kararsızım parolan değiştirildi")
        self.assertIn("@ayse_k", note.body)
        self.assertIn("http://testserver/sifremi-unuttum/", note.body)
        self.assertNotIn("Yepyeni-Parola-42", note.body)
        self.assertNotIn("/sifre-sifirla/", note.body)

    def test_no_notification_when_form_is_invalid(self):
        resp = self.set_new_password("Yepyeni-Parola-42", "Baska-Parola-42")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(len(mail.outbox), 1)

    def test_mail_failure_does_not_block_the_change(self):
        with mock.patch("accounts.views.send_mail", side_effect=OSError("smtp down")),                 self.assertLogs("accounts.views", level="ERROR"):
            resp = self.set_new_password()
        self.assertRedirects(resp, reverse("password_reset_complete"))
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("Yepyeni-Parola-42"))

    def test_link_expires_after_five_minutes(self):
        self.assertEqual(settings.PASSWORD_RESET_TIMEOUT, 300)
        self.request_link()
        link = self.reset_link()
        later = datetime.now() + timedelta(minutes=5, seconds=1)
        with mock.patch.object(PasswordResetTokenGenerator, "_now", return_value=later):
            resp = self.client.get(link, follow=True)
        self.assertContains(resp, "Link geçersiz")

    @override_settings(RESET_MAIL_RATE_LIMIT=(3, 3600), RESET_IP_RATE_LIMIT=(50, 3600))
    def test_mails_per_address_are_limited_without_revealing_it(self):
        for _ in range(3):
            self.request_link()
        resp = self.request_link("AYSE@example.com")  # same address, other casing
        self.assertRedirects(resp, reverse("password_reset_done"))  # looks the same
        self.assertEqual(len(mail.outbox), 3)  # but no fourth mail
        # Other addresses are not affected.
        User.objects.create_user("can_x", "can@example.com", "Guclu-Parola-91")
        self.request_link("can@example.com")
        self.assertEqual(len(mail.outbox), 4)

    @override_settings(RESET_IP_RATE_LIMIT=(5, 3600), RESET_MAIL_RATE_LIMIT=(50, 3600))
    def test_requests_per_ip_are_limited(self):
        for i in range(5):
            self.request_link(f"yok{i}@example.com")
        resp = self.request_link()
        self.assertEqual(resp.status_code, 429)
        self.assertContains(resp, "çok fazla sıfırlama isteği", status_code=429)
        self.assertEqual(len(mail.outbox), 0)
        # Another client is not blocked.
        resp = self.client.post(reverse("password_reset"), {"email": "ayse@example.com"},
                                REMOTE_ADDR="10.9.8.7")
        self.assertRedirects(resp, reverse("password_reset_done"))
        self.assertEqual(len(mail.outbox), 1)

    def test_invalid_form_is_not_counted(self):
        for _ in range(10):
            self.client.post(reverse("password_reset"), {"email": "not-an-address"})
        self.request_link()
        self.assertEqual(len(mail.outbox), 1)

    @override_settings(PASSWORD_RESET_ENABLED=False)
    def test_disabled_without_mail_server(self):
        self.assertNotContains(self.client.get(reverse("login")), reverse("password_reset"))
        self.assertEqual(self.client.get(reverse("password_reset")).status_code, 404)
        self.assertEqual(self.request_link().status_code, 404)
        self.assertEqual(len(mail.outbox), 0)


class LoginLockoutTests(TestCase):
    def setUp(self):
        User.objects.create_user("ayse_k", "ayse@example.com", "Guclu-Parola-91")

    def attempt(self, password="yanlis", ip="203.0.113.7"):
        return self.client.post(
            reverse("login"), {"username": "ayse@example.com", "password": password},
            REMOTE_ADDR=ip,
        )

    def test_five_failures_lock_the_ip(self):
        for _ in range(4):
            self.assertContains(self.attempt(), "E-posta veya parola hatalı.")
        self.attempt()  # 5th failure locks
        resp = self.attempt("Guclu-Parola-91")  # even the right password
        self.assertContains(resp, "Çok fazla hatalı giriş denemesi. 5 dakika")
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_other_ips_are_not_affected(self):
        for _ in range(5):
            self.attempt()
        self.assertRedirects(self.attempt("Guclu-Parola-91", ip="198.51.100.9"),
                             reverse("feed"))

    def test_lock_ends_after_five_minutes(self):
        for _ in range(5):
            self.attempt()
        LoginAttempt.objects.update(locked_until=timezone.now() - timedelta(seconds=1))
        self.assertRedirects(self.attempt("Guclu-Parola-91"), reverse("feed"))

    def test_failures_far_apart_do_not_add_up(self):
        for _ in range(4):
            self.attempt()
        LoginAttempt.objects.update(last_failure_at=timezone.now() - timedelta(minutes=16))
        self.attempt()
        self.assertEqual(LoginAttempt.objects.get().failures, 1)

    def test_admin_login_is_locked_too(self):
        User.objects.create_superuser("admin_k", "admin@example.com", "Guclu-Parola-91")
        for _ in range(5):
            self.attempt()
        self.client.post(
            reverse("admin:login"),
            {"username": "admin@example.com", "password": "Guclu-Parola-91"},
            REMOTE_ADDR="203.0.113.7",
        )
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_ipv6_counts_per_64_network(self):
        for i in range(5):
            self.attempt(ip=f"2001:db8:1:2::{i + 1}")
        resp = self.attempt("Guclu-Parola-91", ip="2001:db8:1:2::abcd")
        self.assertContains(resp, "Çok fazla hatalı giriş denemesi.")

    def test_forwarded_header_ignored_outside_vercel(self):
        for _ in range(5):
            self.attempt()
        resp = self.client.post(
            reverse("login"), {"username": "ayse@example.com", "password": "Guclu-Parola-91"},
            REMOTE_ADDR="203.0.113.7", HTTP_X_FORWARDED_FOR="198.51.100.9",
        )
        self.assertContains(resp, "Çok fazla hatalı giriş denemesi.")

    @override_settings(TRUST_X_FORWARDED_FOR=True)
    def test_forwarded_header_used_on_vercel(self):
        for _ in range(5):
            self.client.post(
                reverse("login"), {"username": "ayse@example.com", "password": "yanlis"},
                REMOTE_ADDR="10.0.0.1", HTTP_X_FORWARDED_FOR="203.0.113.7",
            )
        self.assertEqual(LoginAttempt.objects.get().key, "203.0.113.7")
        # Same proxy address, different client: not locked.
        resp = self.client.post(
            reverse("login"), {"username": "ayse@example.com", "password": "Guclu-Parola-91"},
            REMOTE_ADDR="10.0.0.1", HTTP_X_FORWARDED_FOR="198.51.100.9",
        )
        self.assertRedirects(resp, reverse("feed"))


class SettingsTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("ayse_k", "ayse@example.com", "Guclu-Parola-91")
        self.client.login(username="ayse@example.com", password="Guclu-Parola-91")
        self.url = reverse("account_settings")

    def change_username(self, name):
        return self.client.post(self.url, {"action": "username", "username": name})

    def change_password(self, old="Guclu-Parola-91", new="Yepyeni-Parola-42", ip="203.0.113.7"):
        return self.client.post(self.url, {
            "action": "password", "old_password": old,
            "new_password1": new, "new_password2": new,
        }, REMOTE_ADDR=ip)

    def test_requires_login(self):
        self.client.logout()
        self.assertRedirects(self.client.get(self.url), f"{reverse('login')}?next={self.url}")

    def test_header_has_avatar_menu_with_profile_settings_and_logout(self):
        html = self.client.get(reverse("feed")).content.decode()
        menu = html[html.index('<details class="user-menu">'):html.index("</details>")]
        # Avatar sits right of the theme toggle and the create button.
        self.assertLess(html.index('id="theme-toggle"'), html.index(reverse("poll_create")))
        self.assertLess(html.index(reverse("poll_create")), html.index('class="user-menu"'))
        self.assertIn(f'avatar-{self.user.avatar_slot}" aria-hidden="true">A<', menu)
        self.assertIn('href="/@ayse_k/"', menu)
        self.assertIn(f'href="{self.url}"', menu)
        self.assertIn(f'action="{reverse("logout")}"', menu)
        self.assertIn("Çıkış yap", menu)
        self.assertIn("user-menu.js", html)

    def test_guest_header_has_no_menu(self):
        self.client.logout()
        html = self.client.get(reverse("feed")).content.decode()
        self.assertNotIn("user-menu", html)
        self.assertIn(reverse("login"), html)

    def test_page_never_shows_email(self):
        self.assertNotContains(self.client.get(self.url), "ayse@example.com")

    def test_change_username(self):
        resp = self.change_username("ayse.yeni")
        self.assertRedirects(resp, self.url)
        self.user.refresh_from_db()
        self.assertEqual(self.user.username, "ayse.yeni")
        self.assertEqual(self.client.get("/@ayse.yeni/").status_code, 200)
        self.assertEqual(self.client.get("/@ayse_k/").status_code, 404)

    def test_case_only_change_allowed(self):
        self.assertRedirects(self.change_username("Ayse_K"), self.url)
        self.user.refresh_from_db()
        self.assertEqual(self.user.username, "Ayse_K")

    def test_taken_same_or_invalid_username_rejected(self):
        User.objects.create_user("mehmet", "mehmet@example.com", "Guclu-Parola-91")
        self.assertContains(self.change_username("MEHMET"), "Bu kullanıcı adı zaten alınmış.")
        self.assertContains(self.change_username("ayse_k"), "Bu zaten senin kullanıcı adın.")
        self.assertEqual(self.change_username("a b").status_code, 200)
        self.user.refresh_from_db()
        self.assertEqual(self.user.username, "ayse_k")

    def test_username_race_shows_error_instead_of_500(self):
        with mock.patch.object(User, "save", side_effect=IntegrityError):
            resp = self.change_username("ayse.yeni")
        self.assertContains(resp, "az önce alındı")

    # 12-hour username cooldown

    def age_username_change(self, hours):
        RateEvent.objects.filter(scope="username").update(
            created_at=timezone.now() - timedelta(hours=hours))

    def test_second_username_change_within_12_hours_refused(self):
        self.assertRedirects(self.change_username("ayse.yeni"), self.url)
        resp = self.change_username("ayse.ucuncu")
        self.assertEqual(resp.status_code, 429)
        self.assertContains(resp, "12 saatte bir", status_code=429)
        self.assertContains(resp, "12 saat", status_code=429)
        self.user.refresh_from_db()
        self.assertEqual(self.user.username, "ayse.yeni")
        self.assertEqual(self.client.get("/@ayse.ucuncu/").status_code, 404)

    def test_settings_page_shows_remaining_wait(self):
        self.change_username("ayse.yeni")
        self.age_username_change(hours=10.5)
        resp = self.client.get(self.url)
        self.assertContains(resp, "1 saat 30 dakika kaldı")

    def test_username_change_allowed_again_after_12_hours(self):
        self.change_username("ayse.yeni")
        self.age_username_change(hours=12)
        self.assertRedirects(self.change_username("ayse.ucuncu"), self.url)
        self.user.refresh_from_db()
        self.assertEqual(self.user.username, "ayse.ucuncu")
        # ...and that change starts a fresh 12-hour wait.
        self.assertContains(self.client.get(self.url), "12 saat kaldı")

    def test_case_only_change_also_counts(self):
        self.change_username("Ayse_K")
        self.assertEqual(self.change_username("ayse.yeni").status_code, 429)

    def test_refused_change_does_not_count(self):
        User.objects.create_user("mehmet", "mehmet@example.com", "Guclu-Parola-91")
        self.change_username("mehmet")           # taken
        self.change_username("a b")              # invalid
        with mock.patch.object(User, "save", side_effect=IntegrityError):
            self.change_username("ayse.yeni")    # lost a race
        self.assertFalse(RateEvent.objects.filter(scope="username").exists())
        self.assertRedirects(self.change_username("ayse.yeni"), self.url)

    def test_cooldown_is_per_account(self):
        self.change_username("ayse.yeni")
        User.objects.create_user("mehmet", "mehmet@example.com", "Guclu-Parola-91")
        self.client.login(username="mehmet@example.com", password="Guclu-Parola-91")
        self.assertRedirects(self.change_username("mehmet.yeni"), self.url)

    def test_password_change_not_blocked_by_username_cooldown(self):
        self.change_username("ayse.yeni")
        self.assertRedirects(self.change_password(), self.url)

    def test_wait_text(self):
        self.assertEqual(throttle.wait_text(30), "1 dakika")
        self.assertEqual(throttle.wait_text(20 * 60), "20 dakika")
        self.assertEqual(throttle.wait_text(3 * 3600), "3 saat")
        self.assertEqual(throttle.wait_text(11 * 3600 + 4 * 60 + 1), "11 saat 5 dakika")
        self.assertEqual(throttle.wait_text(12 * 3600), "12 saat")

    def test_cooldown_fits_rate_event_retention(self):
        self.assertLessEqual(settings.USERNAME_CHANGE_COOLDOWN_SECONDS,
                             throttle.RETENTION.total_seconds())

    def test_change_password_keeps_this_session_and_notifies(self):
        other = self.client_class()
        other.login(username="ayse@example.com", password="Guclu-Parola-91")
        resp = self.change_password()
        self.assertRedirects(resp, self.url)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("Yepyeni-Parola-42"))
        self.assertEqual(self.client.get(self.url).status_code, 200)  # still logged in
        self.assertEqual(other.get(self.url).status_code, 302)  # other device logged out
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].subject, "Kararsızım parolan değiştirildi")
        self.assertNotIn("Yepyeni-Parola-42", mail.outbox[0].body)

    def test_wrong_current_password(self):
        resp = self.change_password(old="yanlis")
        self.assertEqual(resp.status_code, 200)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("Guclu-Parola-91"))
        self.assertEqual(len(mail.outbox), 0)
        self.assertEqual(LoginAttempt.objects.get().failures, 1)

    def test_wrong_current_password_counts_towards_lockout(self):
        for _ in range(5):
            self.change_password(old="yanlis")
        resp = self.change_password()  # right password, but locked
        self.assertContains(resp, "Çok fazla hatalı giriş denemesi.")
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("Guclu-Parola-91"))

    def test_weak_new_password_rejected_without_counting(self):
        resp = self.change_password(new="123")
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(LoginAttempt.objects.exists())


class BioTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("ayse_k", "ayse@example.com", "Guclu-Parola-91")
        self.client.login(username="ayse@example.com", password="Guclu-Parola-91")
        self.url = reverse("bio_update")
        self.profile = "/@ayse_k/"

    def save_bio(self, text):
        return self.client.post(self.url, {"bio": text})

    def test_save_from_profile_and_everyone_sees_it(self):
        resp = self.client.post(self.url, {"bio": "  Kahve sever.\r\nKararsız biri.  "}, follow=True)
        self.assertEqual(resp.redirect_chain, [(self.profile, 302)])  # back to the same page
        self.assertContains(resp, "Profil yazın kaydedildi.")
        self.user.refresh_from_db()
        self.assertEqual(self.user.bio, "Kahve sever.\nKararsız biri.")
        self.client.logout()
        self.assertContains(self.client.get(self.profile), "Kahve sever.<br>Kararsız biri.")

    def test_owner_gets_inline_form_others_do_not(self):
        html = self.client.get(self.profile).content.decode()
        self.assertIn('<details class="bio-edit">', html)
        self.assertIn("+ Profil yazısı ekle", html)
        self.assertIn(f'action="{self.url}"', html)
        self.assertIn("bio-edit.js", html)
        other = self.client_class()
        User.objects.create_user("mehmet", "mehmet@example.com", "Guclu-Parola-91")
        other.login(username="mehmet@example.com", password="Guclu-Parola-91")
        for client in (other, self.client_class()):
            html = client.get(self.profile).content.decode()
            self.assertNotIn("bio-edit", html)
            self.assertNotIn("Profil yazısı ekle", html)

    def test_form_is_prefilled_and_says_edit(self):
        self.save_bio("Mevcut yazı")
        resp = self.client.get(self.profile)
        self.assertContains(resp, "Mevcut yazı</textarea>")
        self.assertContains(resp, "Profil yazısını düzenle")

    def test_150_characters_allowed_151_rejected(self):
        self.assertRedirects(self.save_bio("a" * 150), self.profile)
        resp = self.client.post(self.url, {"bio": "b" * 151}, follow=True)
        self.assertEqual(resp.redirect_chain, [(self.profile, 302)])
        self.assertContains(resp, "en fazla 150 karakter")
        self.user.refresh_from_db()
        self.assertEqual(self.user.bio, "a" * 150)

    def test_browser_line_breaks_do_not_eat_the_limit(self):
        # 75 lines of "a" = 149 chars with \n, but 223 characters as \r\n.
        self.save_bio("\r\n".join(["a"] * 75))
        self.user.refresh_from_db()
        self.assertEqual(len(self.user.bio), 149)

    def test_old_longer_text_still_shows_in_full(self):
        # Texts saved under the old 300 limit are kept and shown uncut.
        User.objects.filter(pk=self.user.pk).update(bio="u" * 250)
        self.client.logout()
        self.assertContains(self.client.get(self.profile), "u" * 250)

    def test_blank_lines_are_collapsed(self):
        self.save_bio("bir\n\n\n\n\niki")
        self.user.refresh_from_db()
        self.assertEqual(self.user.bio, "bir\n\niki")

    def test_empty_removes_bio(self):
        self.save_bio("Merhaba")
        self.save_bio("   \r\n  ")
        self.user.refresh_from_db()
        self.assertEqual(self.user.bio, "")
        self.assertContains(self.client.get(self.profile), "Profil yazın kaldırıldı.")

    def test_html_is_shown_as_text(self):
        self.save_bio("<script>alert(1)</script> <b>kalın</b>")
        html = self.client.get(self.profile).content.decode()
        self.assertNotIn("<script>alert(1)", html)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", html)

    def test_redirects_to_new_name_after_rename(self):
        self.user.username = "ayse.yeni"
        self.user.save()
        self.assertRedirects(self.save_bio("x"), "/@ayse.yeni/")

    def test_requires_login_and_post(self):
        self.assertEqual(self.client.get(self.url).status_code, 405)
        self.client.logout()
        self.save_bio("x")
        self.user.refresh_from_db()
        self.assertEqual(self.user.bio, "")

    def test_settings_page_points_to_profile(self):
        resp = self.client.get(reverse("account_settings"))
        self.assertContains(resp, "profil sayfandan")
        self.assertNotContains(resp, 'name="bio"')


class RegisterBioTests(TestCase):
    def test_register_page_explains_optional_bio_at_the_bottom(self):
        html = self.client.get(reverse("register")).content.decode()
        self.assertIn("Profil yazısı (isteğe bağlı)", html)
        self.assertIn("Zorunlu değil", html)
        self.assertGreater(html.index('name="bio"'), html.index('name="password2"'))
        self.assertIn("char-counter.js", html)

    def test_register_without_bio(self):
        self.client.post(reverse("register"), VALID)
        self.assertEqual(User.objects.get().bio, "")

    def test_register_with_bio(self):
        self.client.post(reverse("register"), {**VALID, "bio": "  Merhaba!\r\nYeniyim.  "})
        self.assertEqual(User.objects.get().bio, "Merhaba!\nYeniyim.")

    def test_register_with_too_long_bio_keeps_the_form(self):
        resp = self.client.post(reverse("register"), {**VALID, "bio": "x" * 151})
        self.assertContains(resp, "en fazla 150 karakter")
        self.assertEqual(User.objects.count(), 0)
