"""Preset avatars: choosing one in the settings and showing it everywhere."""
from django.contrib.auth import get_user_model
from django.contrib.staticfiles import finders
from django.test import TestCase
from django.urls import reverse

from polls.models import Choice, Comment, Poll, Vote

from .models import AVATARS

User = get_user_model()
PASSWORD = "Guclu-Parola-91"


class AvatarTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("ayse", "ayse@example.com", PASSWORD,
                                             email_verified=True)
        self.client.force_login(self.user)
        self.url = reverse("account_settings")

    def choose(self, value, user=None):
        return self.client.post(self.url, {"action": "avatar", "avatar": value})

    def test_every_preset_has_a_static_file(self):
        for key, _ in AVATARS:
            self.assertIsNotNone(finders.find(f"img/avatars/{key}.svg"), key)

    def test_settings_lists_all_avatars_and_marks_current(self):
        resp = self.client.get(self.url)
        for key, label in AVATARS:
            self.assertContains(resp, f'value="{key}"')
            self.assertContains(resp, label)
        self.assertContains(resp, 'name="avatar" value="" checked')

    def test_choose_and_reset(self):
        resp = self.choose("tilki")
        self.assertRedirects(resp, self.url + "#avatar", fetch_redirect_response=False)
        self.user.refresh_from_db()
        self.assertEqual(self.user.avatar, "tilki")
        self.assertContains(self.client.get(self.url), 'value="tilki" checked')
        self.choose("")
        self.user.refresh_from_db()
        self.assertEqual(self.user.avatar, "")

    def test_unknown_or_path_like_value_rejected(self):
        self.choose("kedi")
        for bad in ("ejderha", "../../secret", "kedi.svg", "https://evil.example/x.png"):
            resp = self.client.post(self.url, {"action": "avatar", "avatar": bad}, follow=True)
            self.assertContains(resp, "Listeden bir avatar seç")
        self.user.refresh_from_db()
        self.assertEqual(self.user.avatar, "kedi")

    def test_stray_db_value_falls_back_to_initial(self):
        User.objects.filter(pk=self.user.pk).update(avatar="../../x")
        self.user.refresh_from_db()
        self.assertEqual(self.user.avatar_path, "")
        resp = self.client.get(reverse("feed"))
        self.assertNotContains(resp, "../../x")
        self.assertContains(resp, f'avatar-{self.user.avatar_slot}" aria-hidden="true">A<')

    def test_requires_login_and_only_changes_own_account(self):
        other = User.objects.create_user("baska", "baska@example.com", PASSWORD)
        self.client.post(self.url, {"action": "avatar", "avatar": "panda", "user": other.pk})
        other.refresh_from_db()
        self.assertEqual(other.avatar, "")
        self.client.logout()
        resp = self.choose("ayi")
        self.assertEqual(resp.status_code, 302)
        self.assertIn(reverse("login"), resp["Location"])
        self.user.refresh_from_db()
        self.assertEqual(self.user.avatar, "panda")

    def test_shown_in_header_profile_and_comments(self):
        self.choose("penguen")
        img = "img/avatars/penguen.svg"
        self.assertContains(self.client.get(reverse("feed")), img)
        self.assertContains(self.client.get("/@ayse/"), img)
        poll = Poll.objects.create(author=self.user, question="Deniz mi dağ mı?")
        choice = Choice.objects.create(poll=poll, text="Deniz", order=0)
        Choice.objects.create(poll=poll, text="Dağ", order=1)
        Vote.objects.create(user=self.user, poll=poll, choice=choice)
        Comment.objects.create(poll=poll, author=self.user, text="Deniz tabii")
        page = self.client.get(reverse("poll_detail", args=[poll.pk])).content.decode()
        self.assertGreaterEqual(page.count(img), 3)  # header, comment, comment box

    def test_without_choice_initial_is_shown(self):
        resp = self.client.get("/@ayse/")
        self.assertNotContains(resp, "img/avatars/")
        self.assertContains(resp, 'avatar avatar-lg avatar-')
