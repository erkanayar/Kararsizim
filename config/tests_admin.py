"""The admin: access, Türkçe/English switch, summary page and moderation actions."""
import re
from datetime import timedelta
from pathlib import Path

from django.conf import settings
from django.contrib.auth.models import Permission
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone, translation

from accounts import moderation
from accounts.models import LoginAttempt, RateEvent
from polls.models import Choice, Comment, Notification, Poll, Report, Vote
from scripts.compile_messages import compile_file, parse_po

from .admin_site import ADMIN_LANGUAGE_SESSION_KEY

User = get_user_model()
PASSWORD = "Guclu-Parola-91"
PO = Path(settings.BASE_DIR) / "locale" / "en" / "LC_MESSAGES" / "django.po"


def make_user(name, **extra):
    return User.objects.create_user(name, f"{name}@example.com", PASSWORD, **extra)


def make_poll(author, question="Sinema mı restoran mı?", **extra):
    poll = Poll.objects.create(author=author, question=question, **extra)
    for i, text in enumerate(("Sinema", "Restoran")):
        Choice.objects.create(poll=poll, text=text, order=i)
    return poll


def action(client, model_url, name, objects):
    return client.post(model_url, {
        "action": name, "_selected_action": [str(o.pk) for o in objects],
    }, follow=True)


def fill_account(user, other):
    """Give `user` one of everything that belongs to an account; `other` interacts with it."""
    own = make_poll(user, "Silinecek kişinin anketi?")
    Vote.objects.create(poll=own, choice=own.choices.first(), user=other)
    Comment.objects.create(poll=own, author=other, text="başkasının yorumu")
    theirs = make_poll(other, "Başkasının anketi?")
    Vote.objects.create(poll=theirs, choice=theirs.choices.first(), user=user)
    comment = Comment.objects.create(poll=theirs, author=user, text="silinecek yorum")
    Notification.objects.create(recipient=other, comment=comment)
    Report.objects.create(reporter=user, poll=theirs, reason="spam")
    Report.objects.create(reporter=other, comment=comment, reason="hakaret")
    RateEvent.objects.create(scope="username", key=str(user.pk), created_at=timezone.now())
    RateEvent.objects.create(scope="verify-mail", key=str(user.pk), created_at=timezone.now())
    return theirs


def assert_account_gone(test, pk, other, theirs):
    test.assertFalse(User.objects.filter(pk=pk).exists())
    test.assertFalse(Poll.objects.filter(author_id=pk).exists())
    test.assertFalse(Comment.objects.filter(author_id=pk).exists())
    test.assertFalse(Vote.objects.filter(user_id=pk).exists())
    test.assertFalse(Report.objects.filter(reporter_id=pk).exists())
    test.assertFalse(RateEvent.objects.filter(key=str(pk)).exists())
    test.assertFalse(Notification.objects.exists())  # it pointed at the deleted comment
    # Votes and comments of others on the deleted polls went with them; the rest stays.
    test.assertEqual(list(Poll.objects.values_list("pk", flat=True)), [theirs.pk])
    test.assertFalse(Vote.objects.filter(user=other).exists())
    test.assertFalse(Comment.objects.exists())
    test.assertTrue(User.objects.filter(pk=other.pk).exists())
    test.assertFalse(Report.objects.exists())  # the report on the deleted comment too


class AdminTestCase(TestCase):
    def setUp(self):
        self.admin = make_user("yonetici", is_staff=True, is_superuser=True)
        self.client.force_login(self.admin)


class AdminAccessTests(TestCase):
    def test_guest_and_normal_user_are_sent_to_login(self):
        index = reverse("admin:index")
        self.assertRedirects(self.client.get(index), f"{reverse('admin:login')}?next={index}")
        self.client.force_login(make_user("normal"))
        self.assertEqual(self.client.get(index).status_code, 302)

    def test_language_switch_needs_staff(self):
        url = reverse("admin:set_language")
        self.client.force_login(make_user("normal"))
        response = self.client.post(url, {"language": "en"})
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("admin:login"), response["Location"])
        self.assertNotIn(ADMIN_LANGUAGE_SESSION_KEY, self.client.session)


class AdminLanguageTests(AdminTestCase):
    def switch(self, lang, next_url=None):
        data = {"language": lang}
        if next_url is not None:
            data["next"] = next_url
        return self.client.post(reverse("admin:set_language"), data)

    def test_turkish_by_default(self):
        response = self.client.get(reverse("admin:index"))
        self.assertContains(response, "Kararsızım yönetimi")
        self.assertContains(response, "Genel bakış")
        self.assertContains(response, "Şikâyetler")
        self.assertEqual(response["Content-Language"], "tr")

    def test_switch_to_english_and_back(self):
        index = reverse("admin:index")
        self.assertRedirects(self.switch("en", index), index)
        response = self.client.get(index)
        self.assertContains(response, "Kararsızım administration")
        self.assertContains(response, "Overview")
        self.assertContains(response, "Reports")
        self.assertContains(response, "Log out")  # Django's own admin texts too
        self.assertNotContains(response, "Genel bakış")
        self.assertEqual(response["Content-Language"], "en")

        self.switch("tr", index)
        self.assertContains(self.client.get(index), "Genel bakış")

    def test_switch_is_post_only(self):
        self.assertEqual(self.client.get(reverse("admin:set_language")).status_code, 405)

    def test_unknown_language_is_ignored(self):
        self.switch("de")
        self.assertNotIn(ADMIN_LANGUAGE_SESSION_KEY, self.client.session)
        self.assertContains(self.client.get(reverse("admin:index")), "Genel bakış")

    def test_next_must_stay_inside_the_admin(self):
        index = reverse("admin:index")
        for bad in ("https://evil.example/", "//evil.example/", "/", reverse("feed")):
            self.assertRedirects(self.switch("en", bad), index, fetch_redirect_response=False)
        poll_list = reverse("admin:polls_poll_changelist")
        self.assertRedirects(self.switch("en", poll_list), poll_list)

    def test_public_site_stays_turkish(self):
        """The English admin must never leak into site pages (thread-local language)."""
        poll = make_poll(self.admin)
        Poll.objects.filter(pk=poll.pk).update(created_at=timezone.now() - timedelta(days=2))
        self.switch("en")
        self.client.get(reverse("admin:index"))
        self.assertEqual(translation.get_language(), settings.LANGUAGE_CODE)
        response = self.client.get(reverse("feed"))
        self.assertContains(response, 'lang="tr"')
        self.assertContains(response, "2 gün önce")  # timesince in Turkish
        self.assertNotContains(response, "ago")

    def test_messages_follow_the_admin_language(self):
        poll = make_poll(make_user("yazar"))
        self.switch("en")
        response = action(self.client, reverse("admin:polls_poll_changelist"), "close_now", [poll])
        self.assertContains(response, "1 poll closed.")

    def test_every_changelist_renders_in_both_languages(self):
        author = make_user("yazar")
        poll = make_poll(author)
        comment = Comment.objects.create(poll=poll, author=author, text="Bence sinema")
        Vote.objects.create(poll=poll, choice=poll.choices.first(), user=author)
        Vote.objects.create(poll=poll, choice=poll.choices.last(), voter_token="t" * 32)
        Report.objects.create(reporter=self.admin, comment=comment, reason="spam")
        Report.objects.create(reporter=self.admin, poll=poll, reason="diger")
        LoginAttempt.objects.create(key="203.0.113.9", failures=5, last_failure_at=timezone.now(),
                                    locked_until=timezone.now() + timedelta(minutes=5))
        names = ["accounts_user", "accounts_loginattempt", "polls_poll", "polls_vote",
                 "polls_comment", "polls_report"]
        for lang in ("tr", "en"):
            self.switch(lang)
            for name in names:
                with self.subTest(lang=lang, model=name):
                    self.assertEqual(self.client.get(reverse(f"admin:{name}_changelist")).status_code, 200)
            for url in (reverse("admin:polls_poll_change", args=[poll.pk]),
                        reverse("admin:polls_comment_change", args=[comment.pk]),
                        reverse("admin:accounts_user_change", args=[author.pk])):
                with self.subTest(lang=lang, url=url):
                    self.assertEqual(self.client.get(url).status_code, 200)


class AdminTranslationTests(TestCase):
    """Every Turkish text marked in the admin code has an English translation,
    and the committed .mo matches its .po (scripts/compile_messages.py)."""

    FILES = ["config/admin_site.py", "accounts/admin.py", "polls/admin.py", "accounts/models.py",
             "polls/models.py", "accounts/apps.py", "polls/apps.py",
             "templates/admin/base_site.html", "templates/admin/kararsizim_index.html",
             "templates/admin/delete_confirmation.html", "templates/admin/accounts/user/change_form.html",
             "templates/admin/polls/report/inbox.html", "templates/admin/polls/report/review.html",
             "templates/admin/includes/kz_account_decision.html", "templates/admin/actions.html"]
    STRING = r'"((?:[^"\\]|\\.)*)"'

    # Django's own English msgids used in our templates (Django translates them).
    DJANGO_OWN = {"Home", "Added:", "Changed:", "Deleted:", "My actions", "None available", "Welcome,",
                  "Clear selection", "Select all %(total_count)s %(module_name)s"}

    def marked_strings(self, text):
        found = set(re.findall(r'\b_g?\(\s*' + self.STRING, text))
        found |= set(re.findall(r'ngettext\(\s*' + self.STRING, text))
        found |= set(re.findall(r'{%\s*translate\s+' + self.STRING, text))
        found |= set(re.findall(r"{%\s*translate\s+'([^']*)'", text)) - self.DJANGO_OWN
        for body in re.findall(r'{%\s*blocktranslate[^%]*%}(.*?){%\s*(?:plural|endblocktranslate)', text, re.S):
            found.add(re.sub(r'{{\s*(\w+)\s*}}', r'%(\1)s', body))
        return found - self.DJANGO_OWN

    def test_all_marked_strings_are_translated(self):
        catalog = parse_po(PO.read_text(encoding="utf-8"))
        translated = {key.split("\0")[0] for key in catalog}
        missing = set()
        for name in self.FILES:
            text = (Path(settings.BASE_DIR) / name).read_text(encoding="utf-8")
            missing |= self.marked_strings(text) - translated
        self.assertEqual(missing, set())

    def test_mo_is_up_to_date(self):
        self.assertEqual(PO.with_suffix(".mo").read_bytes(), compile_file(PO))


class DashboardTests(AdminTestCase):
    def test_counts_and_lists(self):
        author = make_user("yazar")
        make_user("askida", is_active=False)
        open_poll = make_poll(author, "Açık anket sorusu?")
        make_poll(author, "Kapalı anket sorusu?", ends_at=timezone.now() - timedelta(hours=1))
        Vote.objects.create(poll=open_poll, choice=open_poll.choices.first(), voter_token="g" * 32)
        Report.objects.create(reporter=self.admin, poll=open_poll, reason="spam")

        response = self.client.get(reverse("admin:index"))
        stats = response.context["stats"]
        self.assertEqual(stats["users"]["total"], 3)
        self.assertEqual(stats["users"]["suspended"], 1)
        self.assertEqual((stats["polls"]["open"], stats["polls"]["closed"]), (1, 1))
        self.assertEqual((stats["votes"]["total"], stats["votes"]["guest"]), (1, 1))
        self.assertEqual(stats["reports"]["total"], 1)
        self.assertContains(response, "Son şikâyetler")
        self.assertContains(response, "Açık anket sorusu?")
        self.assertContains(response, "@askida")
        self.assertNotContains(response, "askida@example.com")

    def test_query_count_does_not_grow_with_data(self):
        author = make_user("yazar")
        for i in range(8):
            poll = make_poll(author, f"Soru numarası {i}?")
            Report.objects.create(reporter=self.admin, poll=poll, reason="spam")
        self.client.get(reverse("admin:index"))  # warm up session/content types
        with self.assertNumQueries(13):
            self.client.get(reverse("admin:index"))

    def test_banned_and_closed_accounts_are_listed(self):
        banned = make_user("cezali")
        moderation.ban(banned, 3, reason="Spam paylaşımı <b>yasak</b>")
        make_user("kapanmis", is_active=False)
        make_user("temiz")
        response = self.client.get(reverse("admin:index"))
        names = [u.username for u in response.context["stats"]["restricted_users"]]
        self.assertEqual(names, ["cezali", "kapanmis"])
        self.assertContains(response, "Engelli ve kapalı hesaplar")
        self.assertContains(response, "tarihine kadar engelli")
        self.assertContains(response, "&lt;b&gt;yasak&lt;/b&gt;")  # reason is escaped
        self.assertContains(response, reverse("admin:accounts_user_change", args=[banned.pk]))
        self.assertNotContains(response, "cezali@example.com")

    def test_sections_follow_permissions(self):
        response = self.client.get(reverse("admin:index"))
        titles = [str(s["title"]) for s in response.context["sections"]]
        self.assertEqual(titles, ["Moderasyon", "İçerik", "Hesaplar ve güvenlik"])
        viewer = make_user("izleyici", is_staff=True)
        viewer.user_permissions.add(Permission.objects.get(codename="view_poll"))
        self.client.force_login(viewer)
        sections = self.client.get(reverse("admin:index")).context["sections"]
        self.assertEqual([[str(i["name"]) for i in s["items"]] for s in sections], [["Anketler"]])


class UserAdminTests(AdminTestCase):
    def setUp(self):
        super().setUp()
        self.url = reverse("admin:accounts_user_changelist")

    def test_suspend_logs_the_user_out_and_blocks_login(self):
        target = make_user("kural_disi")
        other = self.client_class()
        other.force_login(target)
        self.assertEqual(other.get(reverse("account_settings")).status_code, 200)

        response = action(self.client, self.url, "suspend", [target])
        self.assertContains(response, "1 hesap kapatıldı.")
        target.refresh_from_db()
        self.assertFalse(target.is_active)
        # The existing session no longer authenticates...
        self.assertEqual(other.get(reverse("account_settings")).status_code, 302)
        # ...and a fresh login fails.
        self.assertFalse(self.client_class().login(username="kural_disi@example.com", password=PASSWORD))

    def test_suspend_skips_self_and_superusers(self):
        boss = make_user("patron", is_staff=True, is_superuser=True)
        response = action(self.client, self.url, "suspend", [self.admin, boss])
        self.assertContains(response, "2 hesap atlandı")
        self.admin.refresh_from_db()
        boss.refresh_from_db()
        self.assertTrue(self.admin.is_active and boss.is_active)

    def test_reactivate_also_lifts_a_ban(self):
        target = make_user("geri_gelen", is_active=False)
        banned = make_user("engelli")
        moderation.ban(banned, 7)
        action(self.client, self.url, "reactivate", [target, banned])
        target.refresh_from_db()
        banned.refresh_from_db()
        self.assertTrue(target.is_active)
        self.assertIsNone(banned.banned_until)

    def test_suspend_skips_staff(self):
        helper = make_user("yardimci", is_staff=True)
        response = action(self.client, self.url, "suspend", [helper])
        self.assertContains(response, "1 hesap atlandı")
        helper.refresh_from_db()
        self.assertTrue(helper.is_active)

    def test_status_column_and_filter(self):
        make_user("normal")
        banned = make_user("engelli")
        moderation.ban(banned, 3)
        make_user("kapali", is_active=False)
        response = self.client.get(self.url)
        self.assertContains(response, "tarihine kadar engelli")
        for value, names in (("aktif", {"normal", "yonetici"}), ("engelli", {"engelli"}), ("kapali", {"kapali"})):
            with self.subTest(value=value):
                rows = self.client.get(self.url, {"hesap": value}).context["cl"].result_list
                self.assertEqual({u.username for u in rows}, names)

    def test_moderation_box_on_the_change_page(self):
        target = make_user("hedef")
        page = self.client.get(reverse("admin:accounts_user_change", args=[target.pk]))
        self.assertContains(page, "Geçici engelle")
        url = reverse("admin:accounts_user_moderate", args=[target.pk])
        response = self.client.post(url, {"action": "ban", "days": "30"})
        self.assertRedirects(response, reverse("admin:accounts_user_change", args=[target.pk]))
        target.refresh_from_db()
        self.assertTrue(target.is_banned)
        self.client.post(url, {"action": "lift"})
        target.refresh_from_db()
        self.assertIsNone(target.banned_until)
        self.client.post(url, {"action": "close"})
        target.refresh_from_db()
        self.assertFalse(target.is_active)
        self.assertEqual(self.client.post(url, {"action": "ban", "days": "2"}).status_code, 400)
        self.assertEqual(self.client.post(url, {"action": "sil"}).status_code, 400)

    def test_change_page_suggests_from_reports_on_the_users_content(self):
        target = make_user("hedef")
        Report.objects.create(reporter=self.admin, poll=make_poll(target), reason="spam")
        page = self.client.get(reverse("admin:accounts_user_change", args=[target.pk]))
        self.assertContains(page, "Spam veya reklam içerikli anket açtın.")  # only a poll was reported
        self.client.post(reverse("admin:accounts_user_moderate", args=[target.pk]),
                         {"action": "close", "reason": "Tekrarlanan spam."})
        target.refresh_from_db()
        self.assertEqual(target.moderation_reason, "Tekrarlanan spam.")

    def test_bulk_close_sets_the_generic_reason_and_reopen_clears_it(self):
        target = make_user("toplu")
        action(self.client, self.url, "suspend", [target])
        target.refresh_from_db()
        self.assertEqual(target.moderation_reason, moderation.GENERIC_REASON)
        action(self.client, self.url, "reactivate", [target])
        target.refresh_from_db()
        self.assertEqual(target.moderation_reason, "")

    def test_moderation_refuses_self_and_staff(self):
        helper = make_user("yardimci", is_staff=True)
        for target in (self.admin, helper):
            with self.subTest(target=target.username):
                page = self.client.get(reverse("admin:accounts_user_change", args=[target.pk]))
                self.assertFalse(page.context["mod_allowed"])
                url = reverse("admin:accounts_user_moderate", args=[target.pk])
                self.assertEqual(self.client.post(url, {"action": "close"}).status_code, 403)
                target.refresh_from_db()
                self.assertTrue(target.is_active)

    def test_delete_page_is_plain_and_points_to_ban(self):
        target = make_user("silinecek")
        page = self.client.get(reverse("admin:accounts_user_delete", args=[target.pk]))
        self.assertContains(page, "Bu işlem geri alınamaz")
        self.assertContains(page, "Evet, kalıcı olarak sil")
        self.assertContains(page, "Geçici engelle")

    def test_delete_account_from_the_user_page_removes_everything(self):
        from django.contrib.admin.models import LogEntry
        target, other = make_user("silinecek"), make_user("diger")
        theirs = fill_account(target, other)
        page = self.client.get(reverse("admin:accounts_user_change", args=[target.pk]))
        self.assertContains(page, "Hesabı ve tüm içeriğini sil")
        self.assertContains(page, 'data-confirm-title="Hesap tamamen silinsin mi?"')
        pk = target.pk
        response = self.client.post(reverse("admin:accounts_user_moderate", args=[pk]),
                                    {"action": "delete_account"}, follow=True)
        self.assertRedirects(response, self.url)
        self.assertContains(response, "@silinecek hesabı ve ona ait her şey silindi.")
        assert_account_gone(self, pk, other, theirs)
        self.assertTrue(LogEntry.objects.filter(object_id=str(pk), object_repr="@silinecek").exists())

    def test_django_delete_page_also_removes_rate_rows(self):
        target, other = make_user("silinecek"), make_user("diger")
        theirs = fill_account(target, other)
        pk = target.pk
        self.client.post(reverse("admin:accounts_user_delete", args=[pk]), {"post": "yes"})
        assert_account_gone(self, pk, other, theirs)

    def test_delete_account_refuses_self_staff_and_missing_permission(self):
        boss = make_user("patron2", is_staff=True)
        for target in (self.admin, boss):
            with self.subTest(target=target.username):
                url = reverse("admin:accounts_user_moderate", args=[target.pk])
                self.assertEqual(self.client.post(url, {"action": "delete_account"}).status_code, 403)
                self.assertTrue(User.objects.filter(pk=target.pk).exists())
        victim = make_user("kurban")
        editor = make_user("editor", is_staff=True)
        editor.user_permissions.add(Permission.objects.get(codename="change_user"),
                                    Permission.objects.get(codename="view_user"))
        self.client.force_login(editor)
        page = self.client.get(reverse("admin:accounts_user_change", args=[victim.pk]))
        self.assertNotContains(page, "Hesabı ve tüm içeriğini sil")
        url = reverse("admin:accounts_user_moderate", args=[victim.pk])
        self.assertEqual(self.client.post(url, {"action": "delete_account"}).status_code, 403)
        self.assertTrue(User.objects.filter(pk=victim.pk).exists())

    def test_mark_email_verified(self):
        target = make_user("dogrulanacak")
        self.assertFalse(target.email_verified)
        action(self.client, self.url, "mark_email_verified", [target])
        target.refresh_from_db()
        self.assertTrue(target.email_verified)

    def test_list_shows_counts_and_profile_link(self):
        author = make_user("yazar")
        poll = make_poll(author)
        Comment.objects.create(poll=poll, author=author, text="a")
        Comment.objects.create(poll=poll, author=author, text="b")
        response = self.client.get(self.url, {"q": "yazar"})
        row = response.context["cl"].result_list[0]
        self.assertEqual((row._poll_count, row._comment_count), (1, 2))
        self.assertContains(response, reverse("user_polls", args=["yazar"]))

    def test_list_has_no_email_column_but_search_finds_by_email(self):
        make_user("arananhesap")
        listing = self.client.get(self.url)
        self.assertNotContains(listing, "arananhesap@example.com")
        found = self.client.get(self.url, {"q": "arananhesap@example.com"}).context["cl"].result_list
        self.assertEqual([u.username for u in found], ["arananhesap"])

    def test_deleting_a_user_who_voted_works(self):
        voter = make_user("secmen")
        poll = make_poll(make_user("yazar"))
        vote = Vote.objects.create(poll=poll, choice=poll.choices.first(), user=voter)
        url = reverse("admin:accounts_user_delete", args=[voter.pk])
        page = self.client.get(url)
        self.assertFalse(page.context["perms_lacking"])
        self.assertNotContains(page, reverse("admin:polls_vote_change", args=[vote.pk]))
        self.client.post(url, {"post": "yes"})
        self.assertFalse(User.objects.filter(pk=voter.pk).exists())
        self.assertFalse(Vote.objects.exists())

    def test_staff_without_superuser_cannot_act(self):
        """Actions follow Django's permissions: plain staff with no rights get nothing."""
        helper = make_user("yardimci", is_staff=True)
        target = make_user("hedef")
        client = self.client_class()
        client.force_login(helper)
        response = client.post(self.url, {"action": "suspend", "_selected_action": [target.pk]})
        self.assertEqual(response.status_code, 403)
        target.refresh_from_db()
        self.assertTrue(target.is_active)


class PollAdminTests(AdminTestCase):
    def setUp(self):
        super().setUp()
        self.url = reverse("admin:polls_poll_changelist")
        self.author = make_user("yazar")

    def test_close_now_and_reopen(self):
        poll = make_poll(self.author)
        action(self.client, self.url, "close_now", [poll])
        poll.refresh_from_db()
        self.assertTrue(poll.is_closed)
        vote = self.client_class().post(reverse("vote", args=[poll.pk]),
                                        {"choice": poll.choices.first().pk},
                                        HTTP_ACCEPT="application/json")
        self.assertEqual(vote.status_code, 403)

        action(self.client, self.url, "reopen", [poll])
        poll.refresh_from_db()
        self.assertIsNone(poll.ends_at)

    def test_actions_are_buttons_with_the_site_dialog(self):
        poll = make_poll(self.author, "Buton testi?")
        page = self.client.get(self.url)
        self.assertNotContains(page, '<select name="action"')
        self.assertContains(page, 'name="action" value="close_now"')
        self.assertContains(page, 'name="action" value="reopen"')
        self.assertContains(page, 'data-confirm-title="Seçili anketleri şimdi kapat"')
        self.assertContains(page, "js/admin-actions.js")
        self.assertContains(page, "js/confirm-dialog.js")
        # What a button sends (action + index, no dropdown) runs the action.
        self.client.post(self.url, {"action": "close_now", "index": "0", "_selected_action": [poll.pk]})
        poll.refresh_from_db()
        self.assertTrue(poll.is_closed)

    def test_close_now_leaves_closed_polls_alone(self):
        ended = timezone.now() - timedelta(days=2)
        poll = make_poll(self.author, ends_at=ended)
        response = action(self.client, self.url, "close_now", [poll])
        self.assertContains(response, "0 anket kapatıldı.")
        poll.refresh_from_db()
        self.assertEqual(poll.ends_at, ended)

    def test_reopen_leaves_open_polls_alone(self):
        later = timezone.now() + timedelta(days=1)
        poll = make_poll(self.author, ends_at=later)
        action(self.client, self.url, "reopen", [poll])
        poll.refresh_from_db()
        self.assertEqual(poll.ends_at, later)

    def test_status_filter_and_counts(self):
        open_poll = make_poll(self.author, "Açık olan soru?")
        make_poll(self.author, "Kapanmış soru?", ends_at=timezone.now() - timedelta(minutes=1))
        Vote.objects.create(poll=open_poll, choice=open_poll.choices.first(), user=self.author)
        Comment.objects.create(poll=open_poll, author=self.author, text="x")
        Report.objects.create(reporter=self.admin, poll=open_poll, reason="spam")
        response = self.client.get(self.url, {"durum": "acik"})
        rows = list(response.context["cl"].result_list)
        self.assertEqual([p.question for p in rows], ["Açık olan soru?"])
        self.assertEqual((rows[0]._vote_count, rows[0]._comment_count, rows[0]._report_count), (1, 1, 1))
        # Authors appear as @username, never by e-mail (User.__str__).
        self.assertContains(response, "@yazar")
        self.assertNotContains(response, "yazar@example.com")
        self.assertEqual(
            [p.question for p in self.client.get(self.url, {"durum": "kapali"}).context["cl"].result_list],
            ["Kapanmış soru?"],
        )

    def test_only_the_end_time_can_be_changed(self):
        """The author's words are never rewritten in the admin (they would still
        show under the author's name and change what earlier votes meant)."""
        poll = make_poll(self.author, "Asıl soru burada?")
        first, second = poll.choices.all()
        url = reverse("admin:polls_poll_change", args=[poll.pk])
        response = self.client.post(url, {
            "question": "Başka soru?", "description": "eklendi",
            "ends_at_0": "2030-01-01", "ends_at_1": "12:00:00",
            "choices-TOTAL_FORMS": "2", "choices-INITIAL_FORMS": "2",
            "choices-MIN_NUM_FORMS": "0", "choices-MAX_NUM_FORMS": "1000",
            "choices-0-id": first.pk, "choices-0-poll": poll.pk, "choices-0-text": "Başka şık",
            "choices-1-id": second.pk, "choices-1-poll": poll.pk, "choices-1-text": second.text,
        })
        self.assertEqual(response.status_code, 302, response.context and [
            response.context["adminform"].form.errors,
            [f.errors for f in response.context["inline_admin_formsets"][0].formset]])
        poll.refresh_from_db()
        first.refresh_from_db()
        self.assertEqual((poll.question, poll.description, first.text), ("Asıl soru burada?", "", "Sinema"))
        self.assertEqual(poll.ends_at.year, 2030)

    def test_deleting_a_poll_with_votes_works_and_lists_no_votes(self):
        poll = make_poll(self.author)
        voter = make_user("secmen")
        vote = Vote.objects.create(poll=poll, choice=poll.choices.first(), user=voter)
        url = reverse("admin:polls_poll_delete", args=[poll.pk])
        page = self.client.get(url)
        self.assertEqual(page.status_code, 200)
        self.assertNotContains(page, reverse("admin:polls_vote_change", args=[vote.pk]))  # no per-vote links
        self.assertFalse(page.context["perms_lacking"])
        self.client.post(url, {"post": "yes"})
        self.assertFalse(Poll.objects.exists())
        self.assertFalse(Vote.objects.exists())

    def test_cannot_add_polls_or_options_here(self):
        self.assertEqual(self.client.get(reverse("admin:polls_poll_add")).status_code, 403)
        poll = make_poll(self.author)
        response = self.client.get(reverse("admin:polls_poll_change", args=[poll.pk]))
        formset = response.context["inline_admin_formsets"][0]
        self.assertFalse(formset.has_add_permission)
        self.assertFalse(formset.formset.can_delete)


class VoteAdminTests(AdminTestCase):
    def test_votes_are_read_only(self):
        author = make_user("yazar")
        poll = make_poll(author)
        vote = Vote.objects.create(poll=poll, choice=poll.choices.first(), user=author)
        self.assertEqual(self.client.get(reverse("admin:polls_vote_add")).status_code, 403)
        change_url = reverse("admin:polls_vote_change", args=[vote.pk])
        self.assertEqual(self.client.get(change_url).status_code, 200)  # view only
        self.client.post(change_url, {"poll": poll.pk, "choice": poll.choices.last().pk, "user": author.pk})
        vote.refresh_from_db()
        self.assertEqual(vote.choice, poll.choices.first())
        self.assertEqual(self.client.post(reverse("admin:polls_vote_delete", args=[vote.pk]),
                                          {"post": "yes"}).status_code, 403)
        action(self.client, reverse("admin:polls_vote_changelist"), "delete_selected", [vote])
        self.assertTrue(Vote.objects.filter(pk=vote.pk).exists())

    def test_guest_filter(self):
        author = make_user("yazar")
        poll = make_poll(author)
        Vote.objects.create(poll=poll, choice=poll.choices.first(), user=author)
        Vote.objects.create(poll=poll, choice=poll.choices.first(), voter_token="m" * 32)
        response = self.client.get(reverse("admin:polls_vote_changelist"), {"veren": "misafir"})
        self.assertEqual([v.user_id for v in response.context["cl"].result_list], [None])
        self.assertContains(response, "Misafir")

    def test_voters_are_never_shown_or_searchable(self):
        """Who chose what is shown to nobody, the admin included (privacy page)."""
        author = make_user("yazar")
        poll = make_poll(author, "Gizli oylama mı?")
        vote = Vote.objects.create(poll=poll, choice=poll.choices.first(), user=author)
        token_vote = Vote.objects.create(poll=poll, choice=poll.choices.last(), voter_token="z" * 32)
        url = reverse("admin:polls_vote_changelist")
        listing = self.client.get(url)
        self.assertContains(listing, "Üye")
        self.assertNotContains(listing, "yazar")
        self.assertNotContains(listing, "z" * 32)
        self.assertNotContains(self.client.get(reverse("admin:polls_vote_change", args=[vote.pk])), "yazar")
        self.assertEqual(list(self.client.get(url, {"q": "yazar"}).context["cl"].result_list), [])
        for lookup in ({"user": author.pk}, {"user__id__exact": author.pk}, {"user__username": "yazar"},
                       {"voter_token": token_vote.voter_token}):
            with self.subTest(lookup=lookup):
                self.assertEqual(self.client.get(url, lookup).status_code, 400)


class ReportAdminTests(AdminTestCase):
    def setUp(self):
        super().setUp()
        self.url = reverse("admin:polls_report_changelist")
        self.author = make_user("yazar")
        self.reporter = make_user("bildiren")
        self.poll = make_poll(self.author)
        self.comment = Comment.objects.create(poll=self.poll, author=self.author, text="Kötü yorum")

    def review(self, kind, obj):
        return reverse("admin:polls_report_review", args=[kind, obj.pk])

    def test_inbox_groups_reports_per_item(self):
        Report.objects.create(reporter=self.reporter, comment=self.comment, reason="spam")
        Report.objects.create(reporter=self.admin, comment=self.comment, reason="hakaret")
        Report.objects.create(reporter=self.reporter, poll=self.poll, reason="spam")
        response = self.client.get(self.url)
        items = response.context["items"]
        self.assertEqual(sorted((i["kind"], i["count"]) for i in items), [("anket", 1), ("yorum", 2)])
        self.assertContains(response, self.review("yorum", self.comment))
        self.assertContains(response, self.review("anket", self.poll))
        self.assertNotContains(response, "yazar@example.com")

    def test_empty_inbox(self):
        self.assertContains(self.client.get(self.url), "Bekleyen şikâyet yok.")

    def test_review_page_shows_content_reports_and_author_but_no_email(self):
        Report.objects.create(reporter=self.reporter, comment=self.comment, reason="hakaret")
        response = self.client.get(self.review("yorum", self.comment))
        self.assertContains(response, "Kötü yorum")
        self.assertContains(response, "@bildiren")
        self.assertContains(response, "@yazar")
        self.assertContains(response, reverse("admin:accounts_user_change", args=[self.author.pk]))
        self.assertNotContains(response, "yazar@example.com")
        self.assertNotContains(response, "bildiren@example.com")
        self.assertTrue(response.context["can_moderate"])

    def test_review_of_unknown_kind_or_item_is_404(self):
        self.assertEqual(self.client.get(reverse(
            "admin:polls_report_review", args=["kullanici", self.author.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse(
            "admin:polls_report_review", args=["anket", 9999])).status_code, 404)

    def test_delete_reported_comment(self):
        other_poll = make_poll(self.author, "Başka bir soru?")
        Report.objects.create(reporter=self.reporter, comment=self.comment, reason="hakaret")
        keep = Report.objects.create(reporter=self.reporter, poll=other_poll, reason="spam")
        response = self.client.post(self.review("yorum", self.comment), {"action": "delete"}, follow=True)
        self.assertContains(response, "Yorum silindi.")
        self.assertFalse(Comment.objects.filter(pk=self.comment.pk).exists())
        self.assertTrue(Poll.objects.filter(pk=self.poll.pk).exists())
        self.assertEqual(list(Report.objects.all()), [keep])

    def test_delete_reported_poll_takes_its_comments_and_reports(self):
        Report.objects.create(reporter=self.reporter, poll=self.poll, reason="uygunsuz")
        Report.objects.create(reporter=self.reporter, comment=self.comment, reason="spam")
        self.client.post(self.review("anket", self.poll), {"action": "delete"})
        self.assertFalse(Poll.objects.exists())
        self.assertFalse(Comment.objects.exists())
        self.assertFalse(Report.objects.exists())

    def test_dismiss_keeps_the_content(self):
        Report.objects.create(reporter=self.reporter, comment=self.comment, reason="spam")
        response = self.client.post(self.review("yorum", self.comment), {"action": "dismiss"}, follow=True)
        self.assertContains(response, "yerinde duruyor")
        self.assertFalse(Report.objects.exists())
        self.assertTrue(Comment.objects.filter(pk=self.comment.pk).exists())

    def test_ban_from_review_with_content_deletion(self):
        Report.objects.create(reporter=self.reporter, comment=self.comment, reason="hakaret")
        response = self.client.post(self.review("yorum", self.comment),
                                    {"action": "ban", "days": "3", "delete_content": "1"}, follow=True)
        self.assertContains(response, "3 gün engellendi")
        self.author.refresh_from_db()
        self.assertTrue(self.author.is_banned)
        self.assertAlmostEqual(self.author.banned_until - timezone.now(), timedelta(days=3),
                               delta=timedelta(minutes=1))
        self.assertFalse(Comment.objects.exists())

    def test_ban_without_deletion_keeps_content_and_stays_on_page(self):
        Report.objects.create(reporter=self.reporter, poll=self.poll, reason="spam")
        url = self.review("anket", self.poll)
        response = self.client.post(url, {"action": "ban", "days": "7"})
        self.assertRedirects(response, url)
        self.assertTrue(Poll.objects.filter(pk=self.poll.pk).exists())
        self.assertEqual(self.client.get(url).context["author_state"], "banned")

    def test_unsupported_ban_length_is_400(self):
        response = self.client.post(self.review("anket", self.poll), {"action": "ban", "days": "365"})
        self.assertEqual(response.status_code, 400)
        self.author.refresh_from_db()
        self.assertIsNone(self.author.banned_until)

    def test_close_and_lift(self):
        url = self.review("anket", self.poll)
        self.client.post(url, {"action": "close"})
        self.author.refresh_from_db()
        self.assertFalse(self.author.is_active)
        self.client.post(url, {"action": "lift"})
        self.author.refresh_from_db()
        self.assertTrue(self.author.is_active)

    def test_staff_authors_cannot_be_banned_here(self):
        helper = make_user("yardimci", is_staff=True)
        poll = make_poll(helper)
        url = self.review("anket", poll)
        self.assertFalse(self.client.get(url).context["can_moderate"])
        self.assertEqual(self.client.post(url, {"action": "ban", "days": "1"}).status_code, 403)
        own = make_poll(self.admin)
        self.assertEqual(self.client.post(self.review("anket", own), {"action": "close"}).status_code, 403)
        helper.refresh_from_db()
        self.assertIsNone(helper.banned_until)

    def test_staff_without_permissions_gets_nothing(self):
        helper = make_user("yardimci", is_staff=True)
        client = self.client_class()
        client.force_login(helper)
        self.assertEqual(client.get(self.url).status_code, 403)
        url = self.review("anket", self.poll)
        self.assertEqual(client.get(url).status_code, 403)
        self.assertEqual(client.post(url, {"action": "delete"}).status_code, 403)
        self.assertTrue(Poll.objects.filter(pk=self.poll.pk).exists())

    def test_ban_with_deletion_needs_delete_permission_before_anything_changes(self):
        from django.contrib.auth.models import Permission

        helper = make_user("yardimci", is_staff=True)
        helper.user_permissions.add(*Permission.objects.filter(
            codename__in=["view_report", "change_user"]))
        client = self.client_class()
        client.force_login(helper)
        response = client.post(self.review("anket", self.poll),
                               {"action": "ban", "days": "1", "delete_content": "1"})
        self.assertEqual(response.status_code, 403)
        self.author.refresh_from_db()
        self.assertIsNone(self.author.banned_until)
        self.assertTrue(Poll.objects.filter(pk=self.poll.pk).exists())

    def test_delete_account_from_the_review_page(self):
        other = make_user("diger")
        Report.objects.create(reporter=self.reporter, comment=self.comment, reason="hakaret")
        url = self.review("yorum", self.comment)
        self.assertContains(self.client.get(url), "Hesabı ve tüm içeriğini sil")
        pk = self.author.pk
        response = self.client.post(url, {"action": "delete_account"})
        self.assertRedirects(response, self.url)
        self.assertFalse(User.objects.filter(pk=pk).exists())
        self.assertFalse(Poll.objects.exists())
        self.assertFalse(Report.objects.exists())
        self.assertTrue(User.objects.filter(pk=other.pk).exists())

    def test_review_delete_account_needs_permission(self):
        Report.objects.create(reporter=self.reporter, poll=self.poll, reason="spam")
        mod = make_user("moderator", is_staff=True)
        mod.user_permissions.add(*Permission.objects.filter(codename__in=[
            "view_report", "change_report", "change_user", "view_user"]))
        self.client.force_login(mod)
        url = self.review("anket", self.poll)
        self.assertNotContains(self.client.get(url), "Hesabı ve tüm içeriğini sil")
        self.assertEqual(self.client.post(url, {"action": "delete_account"}).status_code, 403)
        self.assertTrue(User.objects.filter(pk=self.author.pk).exists())

    def test_reports_cannot_be_added_or_edited(self):
        report = Report.objects.create(reporter=self.reporter, poll=self.poll, reason="spam")
        self.assertEqual(self.client.get(reverse("admin:polls_report_add")).status_code, 403)
        self.client.post(reverse("admin:polls_report_change", args=[report.pk]), {"reason": "diger"})
        report.refresh_from_db()
        self.assertEqual(report.reason, "spam")

    def test_dashboard_links_reports_to_the_review_page(self):
        Report.objects.create(reporter=self.reporter, comment=self.comment, reason="spam")
        self.assertContains(self.client.get(reverse("admin:index")), self.review("yorum", self.comment))

    def test_actions_use_the_site_dialog_not_the_browser_box(self):
        Report.objects.create(reporter=self.reporter, poll=self.poll, reason="spam")
        for url in (self.review("anket", self.poll),
                    reverse("admin:accounts_user_change", args=[self.author.pk])):
            with self.subTest(url=url):
                page = self.client.get(url)
                self.assertContains(page, "js/confirm-dialog.js")
                self.assertContains(page, 'data-confirm-title="')
                self.assertContains(page, 'data-confirm-cancel="Vazgeç"')
        self.assertFalse((Path(settings.BASE_DIR) / "static/js/admin-confirm.js").exists())

    def test_reason_box_is_prefilled_from_the_reports_and_saved(self):
        Report.objects.create(reporter=self.reporter, comment=self.comment, reason="hakaret")
        Report.objects.create(reporter=self.admin, comment=self.comment, reason="hakaret")
        url = self.review("yorum", self.comment)
        page = self.client.get(url)
        self.assertContains(page, "Başka kullanıcılara hakaret veya taciz içeren yorum yaptın.")
        self.client.post(url, {"action": "ban", "days": "7", "reason": "Kendi yazdığım sebep."})
        self.author.refresh_from_db()
        self.assertEqual(self.author.moderation_reason, "Kendi yazdığım sebep.")
        self.assertContains(self.client.get(url), "Kendi yazdığım sebep.")
        self.client.post(url, {"action": "close", "reason": ""})
        self.author.refresh_from_db()
        self.assertFalse(self.author.is_active)
        self.assertEqual(self.author.moderation_reason, moderation.GENERIC_REASON)

    def test_both_pages_render_in_english(self):
        Report.objects.create(reporter=self.reporter, poll=self.poll, reason="spam")
        self.client.post(reverse("admin:set_language"), {"language": "en", "next": self.url})
        self.assertContains(self.client.get(self.url), "Review")
        self.assertContains(self.client.get(self.review("anket", self.poll)), "Temporary ban")


class CommentAdminTests(AdminTestCase):
    def test_comments_are_view_and_delete_only(self):
        author = make_user("yazar")
        poll = make_poll(author)
        comment = Comment.objects.create(poll=poll, author=author, text="Ham metin")
        url = reverse("admin:polls_comment_change", args=[comment.pk])
        self.assertEqual(self.client.get(url).status_code, 200)
        self.client.post(url, {"text": "Değiştirilmiş metin"})
        comment.refresh_from_db()
        self.assertEqual(comment.text, "Ham metin")
        self.assertEqual(self.client.get(reverse("admin:polls_comment_add")).status_code, 403)
        action(self.client, reverse("admin:polls_comment_changelist"), "delete_selected", [comment])
        self.client.post(reverse("admin:polls_comment_changelist"), {
            "action": "delete_selected", "_selected_action": [comment.pk], "post": "yes"})
        self.assertFalse(Comment.objects.exists())


class LoginAttemptAdminTests(AdminTestCase):
    def test_unlock_lets_the_ip_log_in_again(self):
        make_user("kilitli")
        ip = "198.51.100.7"
        LoginAttempt.objects.create(key=ip, failures=5, last_failure_at=timezone.now(),
                                    locked_until=timezone.now() + timedelta(minutes=5))
        visitor = self.client_class(REMOTE_ADDR=ip)
        credentials = {"username": "kilitli@example.com", "password": PASSWORD}
        self.assertEqual(visitor.post(reverse("login"), credentials).status_code, 200)  # refused

        url = reverse("admin:accounts_loginattempt_changelist")
        self.assertEqual(
            [a.key for a in self.client.get(url, {"kilit": "var"}).context["cl"].result_list], [ip])
        action(self.client, url, "unlock", LoginAttempt.objects.filter(key=ip))
        self.assertFalse(LoginAttempt.objects.exists())
        self.assertEqual(visitor.post(reverse("login"), credentials).status_code, 302)


class AdminLogRetentionTests(AdminTestCase):
    def test_daily_cron_deletes_old_admin_history(self):
        from django.contrib.admin.models import CHANGE, LogEntry
        from django.contrib.contenttypes.models import ContentType

        poll = make_poll(make_user("yazar"))
        ct = ContentType.objects.get_for_model(Poll)
        old = LogEntry.objects.create(user=self.admin, content_type=ct, object_id=str(poll.pk),
                                      object_repr=poll.question, action_flag=CHANGE)
        LogEntry.objects.filter(pk=old.pk).update(action_time=timezone.now() - timedelta(days=91))
        recent = LogEntry.objects.create(user=self.admin, content_type=ct, object_id=str(poll.pk),
                                         object_repr=poll.question, action_flag=CHANGE)
        self.assertEqual(self.client.get(reverse("health")).status_code, 200)
        self.assertEqual(list(LogEntry.objects.values_list("pk", flat=True)), [recent.pk])
