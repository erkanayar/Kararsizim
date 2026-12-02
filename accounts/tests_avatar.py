"""Preset avatars: picking one on one's own profile and showing it everywhere."""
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
        self.url = reverse("avatar_update")
        self.profile = "/@ayse/"

    def choose(self, value, **extra):
        return self.client.post(self.url, {"avatar": value, **extra})

    def test_every_preset_has_a_static_file(self):
        for key, _ in AVATARS:
            self.assertIsNotNone(finders.find(f"img/avatars/{key}.svg"), key)

    def test_own_profile_lists_all_avatars_and_marks_current(self):
        resp = self.client.get(self.profile)
        self.assertContains(resp, 'class="avatar-edit"')
        self.assertContains(resp, f'action="{self.url}"')
        for key, label in AVATARS:
            self.assertContains(resp, f'value="{key}"')
            self.assertContains(resp, label)
        self.assertContains(resp, 'name="avatar" value="" checked')
        # Category tabs; with no avatar yet the first one ("İnsanlar") is open.
        self.assertContains(resp, 'name="avatar_tab" value="1" checked>İnsanlar')
        self.assertContains(resp, 'name="avatar_tab" value="2">Hayvanlar')
        self.assertContains(resp, 'data-group="1" role="group" aria-label="İnsanlar"')
        self.assertContains(resp, 'data-group="2" role="group" aria-label="Hayvanlar"')
        # "Vazgeç" is a reset button: it restores the saved pick even without JS.
        self.assertContains(resp, '<button type="reset" class="btn btn-small btn-soft">Vazgeç</button>')

    def test_other_profiles_and_guests_get_no_picker(self):
        User.objects.create_user("baska", "baska@example.com", PASSWORD)
        self.assertNotContains(self.client.get("/@baska/"), "avatar-edit")
        self.client.logout()
        self.assertNotContains(self.client.get(self.profile), "avatar-edit")

    def test_settings_points_to_profile_instead(self):
        resp = self.client.get(reverse("account_settings"))
        self.assertNotContains(resp, 'name="avatar"')
        self.assertContains(resp, "Avatarını ve profil yazını")
        self.assertContains(resp, f'href="{self.profile}"')

    def test_humans_and_animals_both_selectable(self):
        from .models import ANIMAL_AVATARS, HUMAN_AVATARS
        self.assertEqual(len(HUMAN_AVATARS), 8)
        self.assertEqual(len(ANIMAL_AVATARS), 8)
        self.assertEqual(len(set(dict(AVATARS))), 16)  # no duplicate keys
        for key, tab in (("basortulu", "1"), ("kedi", "2")):
            self.choose(key, avatar_tab="2")  # the tab field is ignored by the server
            self.user.refresh_from_db()
            self.assertEqual(self.user.avatar_path, f"img/avatars/{key}.svg")
            # The picker reopens on the category of the saved avatar.
            self.assertContains(self.client.get(self.profile), f'name="avatar_tab" value="{tab}" checked>')

    def test_choose_and_reset(self):
        resp = self.choose("tilki")
        self.assertRedirects(resp, self.profile, fetch_redirect_response=False)
        self.user.refresh_from_db()
        self.assertEqual(self.user.avatar, "tilki")
        page = self.client.get(self.profile)
        self.assertContains(page, "Avatarın güncellendi")
        self.assertContains(page, 'value="tilki" checked')
        self.choose("")
        self.user.refresh_from_db()
        self.assertEqual(self.user.avatar, "")

    def test_unknown_or_path_like_value_rejected(self):
        self.choose("kedi")
        for bad in ("ejderha", "../../secret", "kedi.svg", "https://evil.example/x.png"):
            resp = self.choose(bad)
            self.assertRedirects(resp, self.profile, fetch_redirect_response=False)
            self.assertContains(self.client.get(self.profile), "Listeden bir avatar seç")
        self.user.refresh_from_db()
        self.assertEqual(self.user.avatar, "kedi")

    def test_stray_db_value_falls_back_to_initial(self):
        User.objects.filter(pk=self.user.pk).update(avatar="../../x")
        self.user.refresh_from_db()
        self.assertEqual(self.user.avatar_path, "")
        resp = self.client.get(reverse("feed"))
        self.assertNotContains(resp, "../../x")
        self.assertContains(resp, f'avatar-{self.user.avatar_slot}" aria-hidden="true">A<')

    def test_post_only_login_required_and_only_own_account(self):
        other = User.objects.create_user("baska", "baska@example.com", PASSWORD)
        self.choose("panda", user=other.pk, username="baska")
        other.refresh_from_db()
        self.assertEqual(other.avatar, "")
        self.assertEqual(self.client.get(self.url).status_code, 405)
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
        User.objects.create_user("baska", "baska@example.com", PASSWORD)
        self.client.force_login(User.objects.get(username="baska"))
        self.assertContains(self.client.get(self.profile), img)  # seen by others too
        self.client.force_login(self.user)
        poll = Poll.objects.create(author=self.user, question="Deniz mi dağ mı?")
        choice = Choice.objects.create(poll=poll, text="Deniz", order=0)
        Choice.objects.create(poll=poll, text="Dağ", order=1)
        Vote.objects.create(user=self.user, poll=poll, choice=choice)
        Comment.objects.create(poll=poll, author=self.user, text="Deniz tabii")
        page = self.client.get(reverse("poll_detail", args=[poll.pk])).content.decode()
        self.assertGreaterEqual(page.count(img), 3)  # header, comment, comment box

    def test_without_choice_initial_is_shown(self):
        self.client.logout()
        resp = self.client.get(self.profile)
        self.assertNotContains(resp, "img/avatars/")
        self.assertContains(resp, 'avatar avatar-lg avatar-')
