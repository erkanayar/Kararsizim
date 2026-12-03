"""Temporary bans and closed accounts (accounts.moderation): login, sessions, expiry."""
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts import moderation

User = get_user_model()
PASSWORD = "Guclu-Parola-91"


def make_user(name, **extra):
    return User.objects.create_user(name, f"{name}@example.com", PASSWORD, **extra)


def login(client, name, password=PASSWORD):
    return client.post(reverse("login"), {"username": f"{name}@example.com", "password": password})


class BanTests(TestCase):
    def test_ban_ends_the_open_session_and_blocks_login_with_end_time(self):
        user = make_user("kural_disi")
        self.client.force_login(user)
        self.assertEqual(self.client.get(reverse("account_settings")).status_code, 200)

        moderation.ban(user, 3)
        self.assertTrue(user.is_banned)
        self.assertEqual(self.client.get(reverse("account_settings")).status_code, 302)

        fresh = self.client_class()
        response = login(fresh, "kural_disi")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "giriş engeli kondu")
        self.assertNotIn("_auth_user_id", fresh.session)

    def test_wrong_password_never_reveals_the_ban(self):
        user = make_user("gizli")
        moderation.ban(user, 7)
        response = login(self.client, "gizli", "yanlis-parola")
        self.assertNotContains(response, "engel")

    def test_closed_account_message_only_with_correct_password(self):
        user = make_user("kapanan")
        moderation.close(user)
        self.assertContains(login(self.client, "kapanan"), "Bu hesap kapatıldı.")
        self.assertNotContains(login(self.client, "kapanan", "yanlis-parola"), "kapatıldı")

    def test_ban_expires_by_itself(self):
        user = make_user("sureli")
        moderation.ban(user, 1, now=timezone.now() - timedelta(days=2))
        self.assertFalse(user.is_banned)
        self.assertRedirects(login(self.client, "sureli"), reverse("feed"))

    def test_lift_reopens_and_clears(self):
        user = make_user("affedilen")
        moderation.ban(user, 30)
        moderation.close(user)
        moderation.lift(user)
        user.refresh_from_db()
        self.assertTrue(user.is_active)
        self.assertIsNone(user.banned_until)
        self.assertRedirects(login(self.client, "affedilen"), reverse("feed"))

    def test_only_listed_lengths(self):
        user = make_user("uzun")
        with self.assertRaises(ValueError):
            moderation.ban(user, 365)
        for days in moderation.BAN_DAYS:
            moderation.ban(user, days)

    def test_staff_self_and_superusers_cannot_be_moderated(self):
        boss = make_user("patron", is_staff=True, is_superuser=True)
        helper = make_user("yardimci", is_staff=True)
        member = make_user("uye")
        self.assertFalse(moderation.can_moderate(boss, boss))
        self.assertFalse(moderation.can_moderate(helper, boss))
        self.assertFalse(moderation.can_moderate(boss, helper))
        self.assertTrue(moderation.can_moderate(boss, member))

    def test_status(self):
        user = make_user("durum")
        self.assertEqual(moderation.status(user), ("active", None))
        moderation.ban(user, 1)
        self.assertEqual(moderation.status(user)[0], "banned")
        moderation.close(user)
        self.assertEqual(moderation.status(user), ("closed", None))

    def test_daily_cron_clears_passed_bans_only(self):
        old = make_user("eski")
        running = make_user("suren")
        moderation.ban(old, 1, now=timezone.now() - timedelta(days=3))
        moderation.ban(running, 7)
        self.client.get(reverse("health"))
        old.refresh_from_db()
        running.refresh_from_db()
        self.assertIsNone(old.banned_until)
        self.assertIsNotNone(running.banned_until)
