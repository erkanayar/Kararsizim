from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .models import Choice, Poll, Vote

User = get_user_model()
PASSWORD = "Guclu-Parola-91"


def make_user(name, email=None, verified=True):
    return User.objects.create_user(name, email or f"{name}@example.com", PASSWORD,
                                    email_verified=verified)


def make_poll(author, question="Sinema mı restoran mı?", texts=("Sinema", "Restoran")):
    poll = Poll.objects.create(author=author, question=question)
    for i, t in enumerate(texts):
        Choice.objects.create(poll=poll, text=t, order=i)
    return poll


def clear_cooldown(user):
    """Make the user's polls old enough that they may open another one."""
    Poll.objects.filter(author=user).update(created_at=timezone.now() - timedelta(hours=1))


class AccessTests(TestCase):
    def setUp(self):
        self.author = make_user("yazar")
        self.poll = make_poll(self.author)

    def test_guest_sees_feed_and_detail(self):
        self.assertEqual(self.client.get(reverse("feed")).status_code, 200)
        resp = self.client.get(reverse("poll_detail", args=[self.poll.pk]))
        self.assertContains(resp, "Sinema mı restoran mı?")

    def test_create_redirects_guest_to_login(self):
        url = reverse("poll_create")
        self.assertRedirects(self.client.get(url), f"{reverse('login')}?next={url}")

    def test_guest_cannot_delete_or_create_polls(self):
        self.assertEqual(self.client.post(reverse("poll_delete", args=[self.poll.pk])).status_code, 302)
        self.assertEqual(self.client.post(reverse("poll_create"), {
            "question": "Misafir anketi mi?", "choices": ["a", "b"]}).status_code, 302)
        self.assertEqual(Poll.objects.count(), 1)

    def test_empty_feed_message(self):
        Poll.objects.all().delete()
        self.assertContains(self.client.get(reverse("feed")), "Henüz anket yok")


class CreatePollTests(TestCase):
    def setUp(self):
        self.user = make_user("yazar")
        self.client.force_login(self.user)

    def post(self, choices, question="Hangisini seçsem?"):
        return self.client.post(
            reverse("poll_create"), {"question": question, "description": "", "choices": choices}
        )

    def test_two_and_five_choices_accepted(self):
        for n in (2, 5):
            clear_cooldown(self.user)  # one poll per 30 minutes
            resp = self.post([f"secenek {i}" for i in range(n)])
            self.assertEqual(resp.status_code, 302, n)
        self.assertEqual(Poll.objects.count(), 2)

    def test_one_and_six_choices_rejected(self):
        self.assertEqual(self.post(["tek"]).status_code, 200)
        self.assertEqual(self.post(["tek", "  "]).status_code, 200)
        self.assertEqual(self.post([f"s{i}" for i in range(6)]).status_code, 200)
        self.assertEqual(Poll.objects.count(), 0)

    def test_duplicate_choices_rejected_case_insensitive(self):
        self.assertEqual(self.post(["Sinema", "sinema"]).status_code, 200)
        self.assertEqual(Poll.objects.count(), 0)

    def test_short_question_rejected(self):
        self.assertEqual(self.post(["a", "b"], question="abc").status_code, 200)
        self.assertEqual(Poll.objects.count(), 0)

    def test_choice_order_and_author(self):
        self.post(["Bir", "İki", "Üç"])
        poll = Poll.objects.get()
        self.assertEqual(poll.author, self.user)
        self.assertEqual([c.text for c in poll.choices.all()], ["Bir", "İki", "Üç"])


class VoteTests(TestCase):
    def setUp(self):
        self.author = make_user("yazar")
        self.voter = make_user("oyuncu")
        self.poll = make_poll(self.author)
        self.a, self.b = self.poll.choices.all()
        self.url = reverse("vote", args=[self.poll.pk])
        self.client.force_login(self.voter)
        self.json = {"headers": {"x-requested-with": "XMLHttpRequest"}}

    def test_vote_returns_results_json(self):
        resp = self.client.post(self.url, {"choice": self.a.pk}, **self.json)
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data["ok"])
        self.assertEqual(data["total_votes"], 1)
        self.assertEqual(data["user_choice_id"], self.a.pk)
        self.assertEqual(data["choices"][0]["percent"], 100)

    def test_second_vote_is_409(self):
        self.client.post(self.url, {"choice": self.a.pk}, **self.json)
        resp = self.client.post(self.url, {"choice": self.b.pk}, **self.json)
        self.assertEqual(resp.status_code, 409)
        self.assertEqual(Vote.objects.count(), 1)

    def test_choice_from_other_poll_is_400(self):
        other = make_poll(self.author, question="Başka bir anket?")
        resp = self.client.post(self.url, {"choice": other.choices.first().pk}, **self.json)
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(Vote.objects.count(), 0)

    def test_garbage_choice_is_400(self):
        for bad in ("", "abc", "99999"):
            resp = self.client.post(self.url, {"choice": bad}, **self.json)
            self.assertEqual(resp.status_code, 400, bad)

    def test_get_not_allowed(self):
        self.assertEqual(self.client.get(self.url).status_code, 405)

    def test_form_post_redirects_to_detail(self):
        resp = self.client.post(self.url, {"choice": self.a.pk})
        self.assertRedirects(resp, reverse("poll_detail", args=[self.poll.pk]))

    def test_author_can_vote_on_own_poll(self):
        self.client.force_login(self.author)
        self.assertEqual(self.client.post(self.url, {"choice": self.a.pk}, **self.json).status_code, 200)

    def test_db_enforces_single_vote(self):
        Vote.objects.create(user=self.voter, poll=self.poll, choice=self.a)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Vote.objects.create(user=self.voter, poll=self.poll, choice=self.b)

    def test_vote_model_rejects_foreign_choice(self):
        other = make_poll(self.author, question="Başka bir anket?")
        with self.assertRaises(Exception):
            Vote.objects.create(user=self.voter, poll=self.poll, choice=other.choices.first())


class ResultVisibilityTests(TestCase):
    def setUp(self):
        self.author = make_user("yazar")
        self.voter = make_user("oyuncu")
        self.other = make_user("gozlemci")
        self.poll = make_poll(self.author)
        self.a = self.poll.choices.first()
        Vote.objects.create(user=self.voter, poll=self.poll, choice=self.a)
        self.url = reverse("poll_detail", args=[self.poll.pk])

    def test_guest_who_has_not_voted_sees_options_not_results(self):
        resp = self.client.get(self.url)
        self.assertContains(resp, 'class="vote-form"')
        self.assertNotContains(resp, "result-pct")

    def test_logged_in_non_voter_sees_options_not_results(self):
        self.client.force_login(self.other)
        resp = self.client.get(self.url)
        self.assertContains(resp, 'class="vote-form"')
        self.assertNotContains(resp, "result-pct")

    def test_voter_sees_results(self):
        self.client.force_login(self.voter)
        resp = self.client.get(self.url)
        self.assertContains(resp, "result-pct")
        self.assertContains(resp, "is-chosen")

    # The author sees percentages of their own open poll before voting.

    def test_author_sees_percentages_and_can_still_vote(self):
        self.client.force_login(self.author)
        resp = self.client.get(self.url)
        self.assertContains(resp, 'class="vote-form"')
        self.assertContains(resp, '<span class="option-pct">%100</span>')  # 1 of 1 vote
        self.assertContains(resp, '<span class="option-pct">%0</span>')
        self.assertContains(resp, "Karar net")
        self.assertContains(resp, "anketin sahibi olarak görüyorsun")
        self.assertEqual(self.client.post(reverse("vote", args=[self.poll.pk]),
                                          {"choice": self.a.pk}).status_code, 302)
        resp = self.client.get(self.url)
        self.assertContains(resp, "result-pct")  # normal results after voting
        self.assertNotContains(resp, 'class="vote-form"')
        self.assertNotContains(resp, "anketin sahibi olarak")

    def test_author_sees_percentages_on_feed_cards(self):
        self.client.force_login(self.author)
        resp = self.client.get(reverse("feed"))
        self.assertContains(resp, '<span class="option-pct">%100</span>')
        self.assertNotContains(resp, "anketin sahibi olarak")  # note is detail-only

    def test_nobody_else_sees_percentages_before_voting(self):
        others_poll = make_poll(self.other, question="Başkasının anketi?")
        Vote.objects.create(user=self.voter, poll=others_poll, choice=others_poll.choices.first())
        for login in (None, self.other, self.author):
            if login:
                self.client.force_login(login)
            else:
                self.client.logout()
            # The author of self.poll must not see percentages of someone else's poll,
            # and nobody but the author sees them for self.poll.
            target = others_poll if login in (None, self.author) else self.poll
            resp = self.client.get(reverse("poll_detail", args=[target.pk]))
            self.assertContains(resp, 'class="vote-form"')
            self.assertNotContains(resp, "option-pct")
            self.assertNotContains(resp, "%100")
            self.assertNotContains(resp, "Karar net")
        self.client.logout()
        self.assertNotContains(self.client.get(reverse("feed")), "option-pct")
        self.assertNotContains(self.client.get(self.url), "option-pct")


class DeleteTests(TestCase):
    def setUp(self):
        self.author = make_user("yazar")
        self.other = make_user("baskasi")
        self.poll = make_poll(self.author)
        self.url = reverse("poll_delete", args=[self.poll.pk])

    def test_owner_can_delete(self):
        self.client.force_login(self.author)
        self.assertRedirects(self.client.post(self.url), reverse("feed"))
        self.assertFalse(Poll.objects.exists())

    def test_other_user_cannot_delete(self):
        self.client.force_login(self.other)
        self.assertEqual(self.client.post(self.url).status_code, 403)
        self.assertTrue(Poll.objects.exists())

    def test_guest_cannot_delete_and_get_not_allowed(self):
        self.assertEqual(self.client.post(self.url).status_code, 302)
        self.client.force_login(self.author)
        self.assertEqual(self.client.get(self.url).status_code, 405)
        self.assertTrue(Poll.objects.exists())


def close_poll(poll):
    poll.ends_at = timezone.now() - timedelta(minutes=1)
    poll.save()
    return poll


class ExpiryTests(TestCase):
    def setUp(self):
        self.author = make_user("yazar")
        self.voter = make_user("oyuncu")
        self.poll = make_poll(self.author)
        self.a = self.poll.choices.first()
        self.vote_url = reverse("vote", args=[self.poll.pk])
        self.detail_url = reverse("poll_detail", args=[self.poll.pk])
        self.json = {"headers": {"x-requested-with": "XMLHttpRequest"}}

    def create(self, duration):
        self.client.force_login(self.author)
        clear_cooldown(self.author)
        return self.client.post(reverse("poll_create"), {
            "question": "Süreli bir anket mi?", "choices": ["Evet", "Hayır"], "duration": duration,
        })

    def test_is_closed_property(self):
        self.assertFalse(self.poll.is_closed)  # no end date
        self.poll.ends_at = timezone.now() + timedelta(hours=1)
        self.assertFalse(self.poll.is_closed)
        self.poll.ends_at = timezone.now() - timedelta(seconds=1)
        self.assertTrue(self.poll.is_closed)

    def test_duration_choices_set_ends_at(self):
        for key, delta in (("1h", timedelta(hours=1)), ("1d", timedelta(days=1)),
                           ("1w", timedelta(weeks=1))):
            before = timezone.now()
            self.assertEqual(self.create(key).status_code, 302, key)
            poll = Poll.objects.latest("id")
            self.assertAlmostEqual(
                (poll.ends_at - before).total_seconds(), delta.total_seconds(), delta=30
            )

    def test_no_duration_means_never_closes(self):
        self.create("")
        self.assertIsNone(Poll.objects.latest("id").ends_at)

    def test_invalid_duration_rejected(self):
        count = Poll.objects.count()
        resp = self.create("1y")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(Poll.objects.count(), count)

    def test_vote_on_closed_poll_rejected_json_and_form(self):
        close_poll(self.poll)
        self.client.force_login(self.voter)
        resp = self.client.post(self.vote_url, {"choice": self.a.pk}, **self.json)
        self.assertEqual(resp.status_code, 403)
        self.assertTrue(resp.json()["closed"])
        resp = self.client.post(self.vote_url, {"choice": self.a.pk})
        self.assertRedirects(resp, self.detail_url)
        self.assertEqual(Vote.objects.count(), 0)

    def test_vote_before_deadline_still_works(self):
        self.poll.ends_at = timezone.now() + timedelta(hours=1)
        self.poll.save()
        self.client.force_login(self.voter)
        self.assertEqual(self.client.post(self.vote_url, {"choice": self.a.pk}, **self.json).status_code, 200)

    def test_closed_poll_shows_results_to_logged_in_non_voter(self):
        close_poll(self.poll)
        self.client.force_login(self.voter)
        resp = self.client.get(self.detail_url)
        self.assertContains(resp, "Kapalı")
        self.assertContains(resp, "result-pct")
        self.assertNotContains(resp, 'class="vote-form"')

    def test_closed_poll_shows_results_to_guests(self):
        close_poll(self.poll)
        resp = self.client.get(self.detail_url)
        self.assertContains(resp, "Kapalı")
        self.assertContains(resp, "result-pct")
        self.assertNotContains(resp, 'class="vote-form"')

    def test_open_poll_with_deadline_shows_time_left(self):
        self.poll.ends_at = timezone.now() + timedelta(hours=3, minutes=30)
        self.poll.save()
        self.client.force_login(self.voter)
        resp = self.client.get(self.detail_url)
        self.assertContains(resp, "kaldı")
        self.assertNotContains(resp, "Kapalı")
        self.assertContains(resp, 'class="vote-form"')  # still votable, results hidden


class FeedTabTests(TestCase):
    def setUp(self):
        self.author = make_user("yazar")
        self.me = make_user("ben")
        self.old = make_poll(self.author, question="Eski ama popüler anket")
        self.new = make_poll(self.author, question="Yeni ve sessiz anket")
        # make `old` clearly older and give it votes
        Poll.objects.filter(pk=self.old.pk).update(created_at=timezone.now() - timedelta(days=2))
        for i in range(3):
            u = make_user(f"oyuncu{i}")
            Vote.objects.create(user=u, poll=self.old, choice=self.old.choices.first())

    def questions(self, resp):
        return [p.question for p in resp.context["page"].object_list]

    def test_default_tab_is_newest_first(self):
        resp = self.client.get(reverse("feed"))
        self.assertEqual(resp.context["tab"], "yeni")
        self.assertEqual(self.questions(resp), ["Yeni ve sessiz anket", "Eski ama popüler anket"])

    def test_popular_tab_orders_by_vote_count(self):
        resp = self.client.get(reverse("feed"), {"sekme": "populer"})
        self.assertEqual(self.questions(resp), ["Eski ama popüler anket", "Yeni ve sessiz anket"])

    def test_popular_ties_fall_back_to_newest(self):
        Poll.objects.filter(pk=self.old.pk).update(created_at=timezone.now() + timedelta(days=1))
        third = make_poll(self.author, question="Oysuz anket")
        resp = self.client.get(reverse("feed"), {"sekme": "populer"})
        self.assertEqual(self.questions(resp)[0], "Eski ama popüler anket")
        self.assertEqual(self.questions(resp)[1:], ["Oysuz anket", "Yeni ve sessiz anket"])
        self.assertTrue(third.pk)

    def test_unvoted_tab_works_for_guests(self):
        resp = self.client.get(reverse("feed"), {"sekme": "oy-vermediklerim"})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(len(self.questions(resp)), 2)  # both polls are open and unvoted
        # after a guest vote that poll disappears from the tab
        self.client.post(reverse("vote", args=[self.new.pk]),
                         {"choice": self.new.choices.first().pk})
        resp = self.client.get(reverse("feed"), {"sekme": "oy-vermediklerim"})
        self.assertEqual(self.questions(resp), ["Eski ama popüler anket"])

    def test_unvoted_tab_excludes_voted_and_closed(self):
        closed = close_poll(make_poll(self.author, question="Kapanmış anket"))
        self.client.force_login(self.me)
        Vote.objects.create(user=self.me, poll=self.old, choice=self.old.choices.first())
        resp = self.client.get(reverse("feed"), {"sekme": "oy-vermediklerim"})
        self.assertEqual(self.questions(resp), ["Yeni ve sessiz anket"])
        self.assertTrue(closed.pk)

    def test_unvoted_tab_hides_result_numbers(self):
        self.client.force_login(self.me)
        resp = self.client.get(reverse("feed"), {"sekme": "oy-vermediklerim"})
        self.assertContains(resp, 'class="vote-form"')
        self.assertNotContains(resp, 'class="stack"')
        self.assertNotContains(resp, "Karar net")
        self.assertNotContains(resp, "result-pct")

    def test_unvoted_empty_state(self):
        self.client.force_login(self.me)
        for poll in (self.old, self.new):
            Vote.objects.create(user=self.me, poll=poll, choice=poll.choices.first())
        resp = self.client.get(reverse("feed"), {"sekme": "oy-vermediklerim"})
        self.assertContains(resp, "açık anket kalmadı")

    def test_invalid_tab_falls_back_to_default(self):
        resp = self.client.get(reverse("feed"), {"sekme": "saçma"})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.context["tab"], "yeni")

    def test_all_tabs_listed_for_everyone(self):
        for login in (False, True):
            if login:
                self.client.force_login(self.me)
            resp = self.client.get(reverse("feed"))
            for label in ("Yeni", "Popüler", "Kapananlar", "Oy vermediklerim"):
                self.assertContains(resp, label)

    def test_search_works_within_a_tab_and_tab_links_keep_query(self):
        resp = self.client.get(reverse("feed"), {"sekme": "populer", "q": "sessiz"})
        self.assertEqual(self.questions(resp), ["Yeni ve sessiz anket"])
        self.assertContains(resp, "?sekme=populer&amp;q=sessiz")  # active tab link
        self.assertContains(resp, 'href="?q=sessiz"')  # default tab link

    def test_pagination_keeps_tab_and_query(self):
        for i in range(12):
            make_poll(self.author, question=f"Sayfalı anket {i}")
        resp = self.client.get(reverse("feed"), {"sekme": "populer", "q": "Sayfalı"})
        self.assertContains(resp, "page=2&amp;sekme=populer&amp;q=Say")
        resp = self.client.get(reverse("feed"), {"sekme": "populer", "q": "Sayfalı", "page": 2})
        self.assertEqual(len(self.questions(resp)), 2)


class SearchTests(TestCase):
    def setUp(self):
        author = make_user("yazar")
        make_poll(author, question="Sinema mı restoran mı?")
        make_poll(author, question="Hangi telefonu alsam?")

    def questions(self, resp):
        return [p.question for p in resp.context["page"].object_list]

    def test_search_filters_by_question_case_insensitive(self):
        resp = self.client.get(reverse("feed"), {"q": "SINEMA"})
        self.assertEqual(self.questions(resp), ["Sinema mı restoran mı?"])
        resp = self.client.get(reverse("feed"), {"q": "telefon"})
        self.assertEqual(self.questions(resp), ["Hangi telefonu alsam?"])

    def test_no_results_message_and_clear_link(self):
        resp = self.client.get(reverse("feed"), {"q": "yokboyle"})
        self.assertEqual(self.questions(resp), [])
        self.assertContains(resp, "eşleşen anket bulunamadı")
        self.assertContains(resp, "Aramayı temizle")

    def test_blank_query_shows_everything(self):
        resp = self.client.get(reverse("feed"), {"q": "   "})
        self.assertEqual(len(self.questions(resp)), 2)

    def test_search_does_not_match_description_or_choices(self):
        poll = make_poll(make_user("gizli"), question="Başka bir konu hakkında?",
                         texts=("benzersizsecenek", "diger"))
        poll.description = "benzersizaciklama"
        poll.save()
        for word in ("benzersizsecenek", "benzersizaciklama"):
            resp = self.client.get(reverse("feed"), {"q": word})
            self.assertEqual(self.questions(resp), [], word)

    def test_pagination_keeps_query(self):
        author = make_user("cok")
        for i in range(12):
            make_poll(author, question=f"Ortak kelime {i}")
        resp = self.client.get(reverse("feed"), {"q": "Ortak kelime"})
        self.assertContains(resp, "q=Ortak%20kelime")
        resp = self.client.get(reverse("feed"), {"q": "Ortak kelime", "page": 2})
        self.assertEqual(len(self.questions(resp)), 2)

    def test_query_is_escaped(self):
        resp = self.client.get(reverse("feed"), {"q": "<script>x</script>"})
        self.assertNotContains(resp, "<script>x</script>")


class UserPageTests(TestCase):
    def setUp(self):
        self.ayse = make_user("Ayse.K", "ayse-gizli@example.com")
        self.can = make_user("can_x", "can-gizli@example.com")
        make_poll(self.ayse, question="Ayşe'nin anketi?")
        make_poll(self.can, question="Can'ın anketi?")

    def test_lists_only_that_users_polls(self):
        resp = self.client.get(reverse("user_polls", args=["Ayse.K"]))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual([p.question for p in resp.context["page"].object_list],
                         ["Ayşe'nin anketi?"])
        self.assertContains(resp, "@Ayse.K")

    def test_username_lookup_redirects_to_canonical_case(self):
        resp = self.client.get(reverse("user_polls", args=["ayse.k"]))
        self.assertRedirects(resp, reverse("user_polls", args=["Ayse.K"]))

    def test_unknown_user_is_404(self):
        self.assertEqual(self.client.get("/@yok_boyle_biri/").status_code, 404)

    def test_user_without_polls(self):
        make_user("bos")
        self.assertContains(self.client.get("/@bos/"), "henüz anket açmamış")

    def test_never_exposes_email(self):
        resp = self.client.get(reverse("user_polls", args=["Ayse.K"]))
        self.assertNotContains(resp, "@example.com")

    def test_author_name_links_to_profile(self):
        resp = self.client.get(reverse("feed"))
        self.assertContains(resp, 'href="/@Ayse.K/"')

    def test_user_page_pagination(self):
        for i in range(11):
            make_poll(self.ayse, question=f"Ayşe soru {i}")
        resp = self.client.get(reverse("user_polls", args=["Ayse.K"]), {"page": 2})
        self.assertEqual(len(resp.context["page"].object_list), 2)


class ShareTests(TestCase):
    def setUp(self):
        self.author = make_user("yazar", "yazar-gizli@example.com")
        self.poll = make_poll(self.author, question='Tırnaklı "soru" mu?')
        self.url = reverse("poll_detail", args=[self.poll.pk])

    def test_share_button_present_but_hidden_by_default(self):
        resp = self.client.get(self.url)
        self.assertContains(resp, 'class="share-btn"')
        self.assertContains(resp, f'data-share-path="{self.url}"')
        self.assertContains(resp, " hidden>")

    def test_open_graph_tags(self):
        resp = self.client.get(self.url)
        self.assertContains(resp, 'property="og:title"')
        self.assertContains(resp, "&quot;soru&quot;")  # attribute is escaped
        self.assertContains(resp, f'content="http://testserver{self.url}"')
        self.assertContains(resp, "Sinema · Restoran")  # choices, no vote numbers

    def test_open_graph_has_no_votes_or_email(self):
        voter = make_user("oyuncu", "oyuncu-gizli@example.com")
        Vote.objects.create(user=voter, poll=self.poll, choice=self.poll.choices.first())
        resp = self.client.get(self.url)
        og = [line for line in resp.content.decode().splitlines() if "og:" in line]
        self.assertTrue(og)
        for line in og:
            self.assertNotIn("%", line)
            self.assertNotIn("@example.com", line)


class GuestVoteTests(TestCase):
    def setUp(self):
        self.author = make_user("yazar")
        self.poll = make_poll(self.author)
        self.a, self.b = self.poll.choices.all()
        self.url = reverse("vote", args=[self.poll.pk])
        self.detail = reverse("poll_detail", args=[self.poll.pk])
        self.json = {"headers": {"x-requested-with": "XMLHttpRequest"}}

    def test_guest_can_vote_and_gets_a_signed_cookie(self):
        resp = self.client.post(self.url, {"choice": self.a.pk}, **self.json)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["total_votes"], 1)
        vote = Vote.objects.get()
        self.assertIsNone(vote.user)
        self.assertTrue(vote.voter_token)
        cookie = resp.cookies["voter"]
        self.assertTrue(cookie["httponly"])
        self.assertEqual(cookie["samesite"], "Lax")
        self.assertNotEqual(cookie.value, vote.voter_token)  # signed, not the raw token

    def test_guest_cannot_vote_twice_on_same_poll(self):
        self.client.post(self.url, {"choice": self.a.pk}, **self.json)
        resp = self.client.post(self.url, {"choice": self.b.pk}, **self.json)
        self.assertEqual(resp.status_code, 409)
        self.assertEqual(Vote.objects.count(), 1)

    def test_guest_can_vote_on_different_polls(self):
        other = make_poll(self.author, question="Başka bir anket?")
        self.client.post(self.url, {"choice": self.a.pk}, **self.json)
        resp = self.client.post(reverse("vote", args=[other.pk]),
                                {"choice": other.choices.first().pk}, **self.json)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(Vote.objects.count(), 2)
        self.assertEqual(Vote.objects.values("voter_token").distinct().count(), 1)

    def test_guest_sees_results_after_voting_and_options_before(self):
        self.assertContains(self.client.get(self.detail), 'class="vote-form"')
        self.client.post(self.url, {"choice": self.a.pk}, **self.json)
        resp = self.client.get(self.detail)
        self.assertContains(resp, "result-pct")
        self.assertContains(resp, "is-chosen")
        self.assertNotContains(resp, 'class="vote-form"')

    def test_other_guest_is_independent(self):
        self.client.post(self.url, {"choice": self.a.pk}, **self.json)
        self.client.cookies.clear()
        resp = self.client.post(self.url, {"choice": self.b.pk}, **self.json)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(Vote.objects.count(), 2)

    def test_tampered_cookie_is_ignored(self):
        self.client.cookies["voter"] = "deadbeef:forged"
        resp = self.client.post(self.url, {"choice": self.a.pk}, **self.json)
        self.assertEqual(resp.status_code, 200)
        self.assertNotIn("forged", Vote.objects.get().voter_token)
        self.assertIn("voter", resp.cookies)  # a fresh valid cookie is issued

    def test_form_post_redirects_and_sets_cookie(self):
        resp = self.client.post(self.url, {"choice": self.a.pk})
        self.assertRedirects(resp, self.detail)
        self.assertIn("voter", resp.cookies)

    def test_guest_vote_validates_choice_and_closed_poll(self):
        other = make_poll(self.author, question="Başka bir anket?")
        resp = self.client.post(self.url, {"choice": other.choices.first().pk}, **self.json)
        self.assertEqual(resp.status_code, 400)
        close_poll(self.poll)
        resp = self.client.post(self.url, {"choice": self.a.pk}, **self.json)
        self.assertEqual(resp.status_code, 403)
        self.assertEqual(Vote.objects.count(), 0)

    def test_logging_in_does_not_reset_a_guest_vote(self):
        self.client.post(self.url, {"choice": self.a.pk}, **self.json)
        user = make_user("sonradan_uye")
        self.client.force_login(user)  # same browser, cookie kept
        resp = self.client.post(self.url, {"choice": self.b.pk}, **self.json)
        self.assertEqual(resp.status_code, 409)
        self.assertEqual(Vote.objects.count(), 1)
        # the page also treats the poll as already voted
        self.assertContains(self.client.get(self.detail), "result-pct")

    def test_database_enforces_guest_and_identity_rules(self):
        Vote.objects.create(voter_token="t" * 32, poll=self.poll, choice=self.a)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Vote.objects.create(voter_token="t" * 32, poll=self.poll, choice=self.b)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Vote.objects.create(poll=self.poll, choice=self.a)  # neither user nor token
        with self.assertRaises(IntegrityError), transaction.atomic():
            Vote.objects.create(user=self.author, voter_token="x" * 32,
                                poll=self.poll, choice=self.a)  # both

    def test_guest_and_user_votes_are_counted_together(self):
        self.client.post(self.url, {"choice": self.a.pk}, **self.json)
        self.client.cookies.clear()
        self.client.force_login(make_user("oyuncu"))
        resp = self.client.post(self.url, {"choice": self.b.pk}, **self.json)
        self.assertEqual(resp.json()["total_votes"], 2)

    def test_logging_out_does_not_allow_a_second_vote(self):
        user = make_user("oyuncu")
        self.client.force_login(user)
        resp = self.client.post(self.url, {"choice": self.a.pk}, **self.json)
        self.assertIn("voted_as", resp.cookies)
        self.assertTrue(resp.cookies["voted_as"]["httponly"])
        self.client.post(reverse("logout"))  # a real logout keeps the browser's cookies
        resp = self.client.post(self.url, {"choice": self.b.pk}, **self.json)
        self.assertEqual(resp.status_code, 409)
        self.assertEqual(Vote.objects.count(), 1)
        # The page shows results, but never which option the account chose.
        page = self.client.get(self.detail)
        self.assertContains(page, "result-pct")
        self.assertNotContains(page, 'class="vote-form"')
        self.assertNotContains(page, "is-chosen")
        # Other polls stay open to this guest.
        other = make_poll(self.author, question="Başka bir anket?")
        resp = self.client.post(reverse("vote", args=[other.pk]),
                                {"choice": other.choices.first().pk}, **self.json)
        self.assertEqual(resp.status_code, 200)

    def test_login_remembers_the_account_for_earlier_votes(self):
        user = make_user("oyuncu")
        Vote.objects.create(user=user, poll=self.poll, choice=self.a)  # voted elsewhere
        resp = self.client.post(reverse("login"), {"username": user.email, "password": PASSWORD})
        self.assertIn("voted_as", resp.cookies)
        self.client.post(reverse("logout"))
        resp = self.client.post(self.url, {"choice": self.b.pk}, **self.json)
        self.assertEqual(resp.status_code, 409)

    def test_another_account_in_the_same_browser_can_vote(self):
        self.client.force_login(make_user("oyuncu"))
        self.client.post(self.url, {"choice": self.a.pk}, **self.json)
        self.client.post(reverse("logout"))
        self.client.force_login(make_user("ikinci"))
        resp = self.client.post(self.url, {"choice": self.b.pk}, **self.json)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(Vote.objects.count(), 2)

    def test_forged_account_cookie_is_ignored(self):
        user = make_user("oyuncu")
        Vote.objects.create(user=user, poll=self.poll, choice=self.a)
        self.client.cookies["voted_as"] = f"{user.pk}:forged"
        resp = self.client.post(self.url, {"choice": self.b.pk}, **self.json)
        self.assertEqual(resp.status_code, 200)

    def test_guest_still_cannot_create_polls(self):
        resp = self.client.get(reverse("poll_create"))
        self.assertEqual(resp.status_code, 302)
        self.assertIn(reverse("login"), resp.url)



class CloseTests(TestCase):
    def setUp(self):
        self.author = make_user("yazar")
        self.other = make_user("baskasi")
        self.poll = make_poll(self.author)
        self.url = reverse("poll_close", args=[self.poll.pk])
        self.detail = reverse("poll_detail", args=[self.poll.pk])
        self.json = {"headers": {"x-requested-with": "XMLHttpRequest"}}

    def test_owner_closes_open_poll_and_sees_message(self):
        self.client.force_login(self.author)
        resp = self.client.post(self.url, follow=True)
        self.assertRedirects(resp, self.detail)
        self.assertContains(resp, "Anket kapatıldı")
        self.poll.refresh_from_db()
        self.assertTrue(self.poll.is_closed)
        self.assertContains(resp, "Kapalı")

    def test_closing_cuts_a_future_deadline_short(self):
        self.poll.ends_at = timezone.now() + timedelta(days=5)
        self.poll.save()
        self.client.force_login(self.author)
        self.client.post(self.url)
        self.poll.refresh_from_db()
        self.assertTrue(self.poll.is_closed)
        self.assertLess(self.poll.ends_at, timezone.now() + timedelta(seconds=1))

    def test_votes_are_rejected_after_closing_and_results_open_up(self):
        voter = make_user("oyuncu")
        self.client.force_login(self.author)
        self.client.post(self.url)
        self.client.force_login(voter)
        resp = self.client.post(reverse("vote", args=[self.poll.pk]),
                                {"choice": self.poll.choices.first().pk}, **self.json)
        self.assertEqual(resp.status_code, 403)
        self.assertEqual(Vote.objects.count(), 0)
        page = self.client.get(self.detail)
        self.assertContains(page, "result-pct")  # non-voter sees results now
        self.assertNotContains(page, 'class="vote-form"')

    def test_existing_votes_are_kept(self):
        Vote.objects.create(user=self.other, poll=self.poll, choice=self.poll.choices.first())
        self.client.force_login(self.author)
        self.client.post(self.url)
        self.assertEqual(Vote.objects.count(), 1)

    def test_closing_twice_does_not_move_the_end_time(self):
        self.client.force_login(self.author)
        self.client.post(self.url)
        first = Poll.objects.get(pk=self.poll.pk).ends_at
        resp = self.client.post(self.url, follow=True)
        self.assertContains(resp, "zaten kapalı")
        self.assertEqual(Poll.objects.get(pk=self.poll.pk).ends_at, first)

    def test_other_user_cannot_close(self):
        self.client.force_login(self.other)
        self.assertEqual(self.client.post(self.url).status_code, 403)
        self.poll.refresh_from_db()
        self.assertIsNone(self.poll.ends_at)

    def test_guest_is_sent_to_login_and_get_is_not_allowed(self):
        resp = self.client.post(self.url)
        self.assertEqual(resp.status_code, 302)
        self.assertIn(reverse("login"), resp.url)
        self.client.force_login(self.author)
        self.assertEqual(self.client.get(self.url).status_code, 405)
        self.poll.refresh_from_db()
        self.assertIsNone(self.poll.ends_at)

    def test_unknown_poll_is_404(self):
        self.client.force_login(self.author)
        self.assertEqual(self.client.post(reverse("poll_close", args=[9999])).status_code, 404)

    def test_button_only_for_owner_on_detail_page_of_open_poll(self):
        label = "Anketi kapat"
        self.client.force_login(self.author)
        resp = self.client.get(self.detail)
        self.assertContains(resp, label)
        self.assertContains(resp, f'action="{self.url}"')
        self.assertContains(resp, "geri alınamaz")  # confirmation text
        # same footer: the close button sits next to the delete button
        body = resp.content.decode()
        self.assertLess(body.index(label), body.index(">Sil<"))
        # not in the compact feed cards
        self.assertNotContains(self.client.get(reverse("feed")), label)
        # not for other users or guests
        self.client.force_login(self.other)
        self.assertNotContains(self.client.get(self.detail), label)
        self.client.logout()
        self.assertNotContains(self.client.get(self.detail), label)

    def test_no_button_once_closed(self):
        close_poll(self.poll)
        self.client.force_login(self.author)
        resp = self.client.get(self.detail)
        self.assertNotContains(resp, "Anketi kapat")
        self.assertContains(resp, ">Sil<")  # delete is still there


class ThemeTests(TestCase):
    def test_every_page_ships_theme_switch_hidden_until_js_runs(self):
        user = make_user("yazar")
        poll = make_poll(user)
        pages = [reverse("feed"), reverse("login"), reverse("register"),
                 reverse("poll_detail", args=[poll.pk]), reverse("user_polls", args=[user.username])]
        for url in pages:
            body = self.client.get(url).content.decode()
            self.assertIn('id="theme-toggle"', body, url)
            self.assertIn("theme-toggle", body)
            self.assertIn("hidden>", body.split('id="theme-toggle"')[1][:120], url)
            self.assertIn("js/theme.js", body, url)
            # the inline script runs before the stylesheet, so there is no flash
            self.assertLess(body.index("dataset.theme"), body.index("css/main.css"), url)

    def test_stylesheet_defines_dark_palette_for_the_same_variables(self):
        from pathlib import Path
        from django.conf import settings
        css = (Path(settings.BASE_DIR) / "static" / "css" / "main.css").read_text(encoding="utf-8")
        light, dark = css.split(':root[data-theme="dark"]')
        dark_block = dark[: dark.index("}")]
        for variable in ("--bg", "--surface", "--text", "--text-muted", "--primary",
                         "--link", "--border-strong", "--opt-1", "--danger"):
            self.assertIn(variable + ":", light.split("}")[0], variable)
            self.assertIn(variable + ":", dark_block, variable)

    def test_no_hard_coded_light_colours_left_in_components(self):
        from pathlib import Path
        from django.conf import settings
        css = (Path(settings.BASE_DIR) / "static" / "css" / "main.css").read_text(encoding="utf-8")
        components = css.split(':root[data-theme="dark"]')[1].split("}", 1)[1]
        for light_colour in ("#F6F7FB", "#E2E2EA", "#DDF5EA", "#FDE4E7"):
            self.assertNotIn(light_colour, components)


class ClosedTabTests(TestCase):
    def test_lists_only_closed_polls_most_recently_closed_first(self):
        author = make_user("yazar")
        open_poll = make_poll(author, question="Hâlâ açık anket")
        older = make_poll(author, question="Önce kapanan anket")
        newer = make_poll(author, question="Sonra kapanan anket")
        Poll.objects.filter(pk=older.pk).update(ends_at=timezone.now() - timedelta(days=2))
        Poll.objects.filter(pk=newer.pk).update(ends_at=timezone.now() - timedelta(hours=1))
        future = make_poll(author, question="Süresi gelecekte anket")
        Poll.objects.filter(pk=future.pk).update(ends_at=timezone.now() + timedelta(days=1))
        resp = self.client.get(reverse("feed"), {"sekme": "kapananlar"})
        self.assertEqual([p.question for p in resp.context["page"].object_list],
                         ["Sonra kapanan anket", "Önce kapanan anket"])
        self.assertTrue(open_poll.pk)

    def test_empty_state(self):
        self.assertContains(self.client.get(reverse("feed"), {"sekme": "kapananlar"}),
                            "Henüz kapanan anket yok")

    def test_closed_polls_only_appear_under_closed_tab(self):
        author = make_user("yazar")
        make_poll(author, question="Açık anket")
        make_poll(author, question="Süreli açık anket")
        Poll.objects.filter(question="Süreli açık anket").update(
            ends_at=timezone.now() + timedelta(hours=1))
        closed = close_poll(make_poll(author, question="Kapanmış anket"))
        Vote.objects.create(user=author, poll=closed, choice=closed.choices.first())
        for tab in ("yeni", "populer", "oy-vermediklerim"):
            for params in ({"sekme": tab}, {"sekme": tab, "q": "anket"}):
                questions = [p.question for p in
                             self.client.get(reverse("feed"), params).context["page"].object_list]
                self.assertNotIn("Kapanmış anket", questions, params)
                self.assertIn("Açık anket", questions, params)
                self.assertIn("Süreli açık anket", questions, params)
        closed_tab = self.client.get(reverse("feed"), {"sekme": "kapananlar", "q": "anket"})
        self.assertEqual([p.question for p in closed_tab.context["page"].object_list],
                         ["Kapanmış anket"])

    def test_closed_polls_stay_on_profile_and_detail(self):
        author = make_user("yazar")
        closed = close_poll(make_poll(author, question="Kapanmış anket"))
        self.assertContains(self.client.get("/@yazar/"), "Kapanmış anket")
        self.assertContains(self.client.get(reverse("poll_detail", args=[closed.pk])),
                            "Kapanmış anket")


class ResultBarTests(TestCase):
    def setUp(self):
        self.author = make_user("yazar")
        self.poll = make_poll(self.author, texts=("Sinema", "Restoran", "Ev"))
        a, b, c = self.poll.choices.all()
        for i, choice in enumerate((a, a, a, a, b)):
            Vote.objects.create(user=make_user(f"oy{i}"), poll=self.poll, choice=choice)

    def test_voter_sees_stack_bar_verdict_and_count(self):
        self.client.force_login(User.objects.get(username="oy0"))  # voted for the leader
        resp = self.client.get(reverse("feed"))
        self.assertContains(resp, 'class="stack"')
        self.assertContains(resp, "Sinema %80, Restoran %20, Ev %0")
        self.assertContains(resp, "Karar net")
        self.assertContains(resp, ">5</span> kişi oy verdi")

    def test_voter_sees_choice_names_and_percentages_on_feed(self):
        self.client.force_login(User.objects.get(username="oy0"))  # voted for Sinema
        resp = self.client.get(reverse("feed"))
        self.assertContains(resp, 'class="stack-legend"')
        self.assertContains(resp, 'class="legend-item opt-1 is-chosen"')
        self.assertContains(resp, 'Senin seçimin">✓</span> Sinema</span><span class="legend-pct">%80<')
        self.assertContains(resp, 'Restoran</span><span class="legend-pct">%20<')
        self.assertContains(resp, 'Ev</span><span class="legend-pct">%0<')

    def test_legend_escapes_choice_text(self):
        poll = make_poll(self.author, question="Kaçış", texts=("<b>kalın</b>", "düz"))
        Vote.objects.create(user=self.author, poll=poll, choice=poll.choices.first())
        self.client.force_login(self.author)
        resp = self.client.get(reverse("feed"))
        self.assertContains(resp, "&lt;b&gt;kalın&lt;/b&gt;")
        self.assertNotContains(resp, "<b>kalın</b>")

    def test_logged_in_non_voter_gets_no_bar_or_verdict(self):
        self.client.force_login(make_user("izleyici"))
        resp = self.client.get(reverse("feed"))
        self.assertNotContains(resp, 'class="stack"')
        self.assertNotContains(resp, "stack-legend")
        self.assertNotContains(resp, "Karar net")
        self.assertNotContains(resp, "%80")
        self.assertContains(resp, ">5</span> kişi oy verdi")  # total is still shown

    def test_verdict_labels(self):
        from .views import _verdict
        self.assertEqual(_verdict([0, 0], 0), "Henüz oy yok")
        self.assertEqual(_verdict([80, 20], 5), "Karar net")
        self.assertEqual(_verdict([60, 40], 5), "Az farkla önde")
        self.assertEqual(_verdict([30, 30, 25, 15], 20), "Kalabalık da kararsız")
        self.assertEqual(_verdict([100], 3), "Karar net")

    def test_vote_json_includes_verdict(self):
        self.client.force_login(make_user("yeni_oyuncu"))
        choice = self.poll.choices.first()
        resp = self.client.post(reverse("vote", args=[self.poll.pk]), {"choice": choice.pk},
                                headers={"x-requested-with": "XMLHttpRequest"})
        self.assertEqual(resp.json()["verdict"], "Karar net")

    def test_detail_page_still_lists_full_rows(self):
        self.client.force_login(User.objects.get(username="oy0"))
        resp = self.client.get(reverse("poll_detail", args=[self.poll.pk]))
        self.assertContains(resp, "result-pct")
        self.assertContains(resp, "Karar net")


class PrivacyTests(TestCase):
    def test_emails_never_in_html_or_json(self):
        author = make_user("yazar", "gizli-yazar@example.com")
        voter = make_user("oyuncu", "gizli-oyuncu@example.com")
        poll = make_poll(author)
        self.client.force_login(voter)
        pages = [
            self.client.get(reverse("feed")),
            self.client.get(reverse("poll_detail", args=[poll.pk])),
            self.client.post(
                reverse("vote", args=[poll.pk]),
                {"choice": poll.choices.first().pk},
                headers={"x-requested-with": "XMLHttpRequest"},
            ),
            self.client.get(reverse("poll_detail", args=[poll.pk])),
        ]
        self.client.logout()
        pages.append(self.client.get(reverse("feed")))
        for resp in pages:
            body = resp.content.decode()
            self.assertNotIn("gizli-yazar@example.com", body)
            self.assertNotIn("gizli-oyuncu@example.com", body)
            self.assertNotIn("@example.com", body)

    def test_pagination(self):
        author = make_user("yazar")
        for i in range(12):
            make_poll(author, question=f"Soru numarası {i}")
        self.assertEqual(len(self.client.get(reverse("feed")).context["page"].object_list), 10)
        self.assertEqual(len(self.client.get(reverse("feed") + "?page=2").context["page"].object_list), 2)


class NulByteTests(TestCase):
    """PostgreSQL rejects NUL in text, so it must never reach a query (else 500)."""

    def setUp(self):
        self.author = make_user("yazar")
        make_poll(self.author)

    def test_search_drops_nul(self):
        resp = self.client.get(reverse("feed"), {"q": "Sine\x00ma"})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.context["q"], "Sinema")

    def test_user_page_with_nul_is_404_without_query(self):
        with self.assertNumQueries(0):
            resp = self.client.get("/@yazar%00/")
        self.assertEqual(resp.status_code, 404)

    def test_choice_with_nul_is_rejected(self):
        self.client.login(email="yazar@example.com", password=PASSWORD)
        resp = self.client.post(reverse("poll_create"), {
            "question": "Hangisi daha iyi?", "choices": ["A\x00", "B"],
        })
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Seçeneklerde geçersiz karakter var.")
        self.assertFalse(Poll.objects.filter(question="Hangisi daha iyi?").exists())


class LiveUpdateTests(TestCase):
    """The page re-fetches itself in the background (static/js/live-update.js).

    That request must change nothing a normal page view would not, and must not
    reveal results early or use up the visitor's pending flash messages.
    """
    live = {"HTTP_X_LIVE_UPDATE": "1"}

    def setUp(self):
        self.author = make_user("yazar")
        self.voter = make_user("oyuncu")
        self.poll = make_poll(self.author)
        self.a = self.poll.choices.first()
        Vote.objects.create(user=self.voter, poll=self.poll, choice=self.a)
        self.url = reverse("poll_detail", args=[self.poll.pk])

    def test_pages_load_the_script_and_have_a_live_area(self):
        feed = self.client.get(reverse("feed")).content.decode()
        self.assertIn("live-update.js", feed)
        self.assertIn('id="live-area"', feed)
        profile = self.client.get("/@yazar/").content.decode()
        self.assertIn("live-update.js", profile)
        self.assertIn('id="live-area"', profile)
        self.assertIn("live-update.js", self.client.get(self.url).content.decode())

    def test_script_is_not_on_other_pages(self):
        self.client.force_login(self.author)
        for name in ("account_settings", "poll_create"):
            self.assertNotContains(self.client.get(reverse(name)), "live-update.js")

    def test_background_fetch_does_not_use_up_flash_messages(self):
        other = make_poll(self.author, question="İkinci anket mi?")
        self.client.force_login(make_user("yeni_oyuncu"))
        self.client.post(reverse("vote", args=[other.pk]), {"choice": other.choices.first().pk})
        # A background refresh (e.g. from another tab) comes first...
        self.assertNotContains(self.client.get(self.url, **self.live), "Oyun alındı")
        # ...and the visitor's own next page view still shows the message.
        self.assertContains(self.client.get(self.url), "Oyun alındı")
        self.assertNotContains(self.client.get(self.url), "Oyun alındı")  # shown once

    def test_background_fetch_hides_results_like_a_normal_view(self):
        other = make_user("gozlemci")
        for login in (None, other):
            if login:
                self.client.force_login(login)
            else:
                self.client.logout()
            for kwargs in ({}, self.live):
                for url in (self.url, reverse("feed"), "/@yazar/"):
                    resp = self.client.get(url, **kwargs)
                    self.assertContains(resp, 'class="vote-form"')
                    self.assertNotContains(resp, "result-pct")
                    self.assertNotContains(resp, "option-pct")
                    self.assertNotContains(resp, "Karar net")

    def test_background_fetch_shows_voter_and_author_what_they_may_see(self):
        self.client.force_login(self.voter)
        self.assertContains(self.client.get(self.url, **self.live), "result-pct")
        self.client.force_login(self.author)
        self.assertContains(self.client.get(self.url, **self.live), "option-pct")

    def test_new_vote_shows_up_on_the_next_background_fetch(self):
        self.client.force_login(self.voter)
        before = self.client.get(self.url, **self.live).content.decode()
        self.assertIn(">1</span> kişi oy verdi", before)
        Vote.objects.create(user=self.author, poll=self.poll, choice=self.a)
        after = self.client.get(self.url, **self.live).content.decode()
        self.assertIn(">2</span> kişi oy verdi", after)

    def test_new_poll_shows_up_in_the_live_area(self):
        self.assertNotContains(self.client.get(reverse("feed"), **self.live), "Yepyeni anket mi?")
        make_poll(self.author, question="Yepyeni anket mi?")
        self.assertContains(self.client.get(reverse("feed"), **self.live), "Yepyeni anket mi?")


class PollCooldownTests(TestCase):
    """One new poll per user every 5 minutes (settings.POLL_COOLDOWN_SECONDS)."""

    def setUp(self):
        self.user = make_user("yazar")
        self.client.force_login(self.user)
        self.url = reverse("poll_create")

    def post(self, question="Hangisini seçsem?", choices=("Bir", "İki")):
        return self.client.post(self.url, {"question": question, "description": "", "choices": list(choices)})

    def age_last_poll(self, **delta):
        Poll.objects.filter(author=self.user).update(created_at=timezone.now() - timedelta(**delta))

    def test_limit_is_five_minutes(self):
        self.assertEqual(settings.POLL_COOLDOWN_SECONDS, 300)

    def test_second_poll_within_5_minutes_is_blocked_and_input_kept(self):
        self.assertEqual(self.post("İlk anket mi bu?").status_code, 302)
        resp = self.post("İkinci anket mi bu?", ("Evet", "Hayır"))
        self.assertEqual(resp.status_code, 429)
        self.assertContains(resp, "Çok sık anket açıyorsun", status_code=429)
        self.assertContains(resp, "5 dakika sonra", status_code=429)
        self.assertContains(resp, "İkinci anket mi bu?", status_code=429)  # nothing typed is lost
        self.assertContains(resp, 'value="Evet"', status_code=429)
        self.assertEqual(Poll.objects.count(), 1)
        self.assertEqual(Choice.objects.count(), 2)

    def test_boundary_just_under_and_just_over_5_minutes(self):
        self.post("İlk anket mi bu?")
        self.age_last_poll(minutes=4, seconds=59)
        self.assertEqual(self.post("İkinci anket mi bu?").status_code, 429)
        self.age_last_poll(minutes=5, seconds=1)
        self.assertEqual(self.post("İkinci anket mi bu?").status_code, 302)
        self.assertEqual(Poll.objects.count(), 2)

    def test_remaining_time_is_rounded_up_to_whole_minutes(self):
        self.post("İlk anket mi bu?")
        self.age_last_poll(minutes=1)
        self.assertContains(self.post("İkinci anket mi bu?"), "4 dakika sonra", status_code=429)
        self.age_last_poll(minutes=4, seconds=30)
        self.assertContains(self.post("İkinci anket mi bu?"), "1 dakika sonra", status_code=429)

    def test_other_users_are_not_affected(self):
        self.post("İlk anket mi bu?")
        self.client.force_login(make_user("baska"))
        self.assertEqual(self.post("Başkasının anketi mi?").status_code, 302)

    def test_invalid_form_does_not_use_up_the_wait(self):
        self.assertEqual(self.post("kısa", ("a",)).status_code, 200)  # rejected, nothing created
        self.assertEqual(Poll.objects.count(), 0)
        self.assertEqual(self.post("Şimdi geçerli bir anket").status_code, 302)

    def test_a_blocked_attempt_does_not_extend_the_wait(self):
        self.post("İlk anket mi bu?")
        self.age_last_poll(minutes=4)
        for _ in range(3):
            self.assertEqual(self.post("Çok erken deneme mi?").status_code, 429)
        self.age_last_poll(minutes=6)
        self.assertEqual(self.post("Artık sırası geldi mi?").status_code, 302)

    def test_deleting_the_newest_poll_ends_the_wait(self):
        # Known, deliberate: the wait is measured from the newest existing poll.
        self.post("İlk anket mi bu?")
        Poll.objects.all().delete()
        self.assertEqual(self.post("Düzeltilmiş anket mi?").status_code, 302)

    def test_create_page_shows_notice_only_while_waiting(self):
        self.assertNotContains(self.client.get(self.url), "dakika beklemelisin")
        self.post("İlk anket mi bu?")
        self.age_last_poll(minutes=1)
        resp = self.client.get(self.url)
        self.assertContains(resp, "4 dakika beklemelisin")
        self.assertContains(resp, 'name="question"')  # the form stays usable to prepare a poll
        self.age_last_poll(minutes=6)
        self.assertNotContains(self.client.get(self.url), "dakika beklemelisin")

    def test_guest_is_still_sent_to_login(self):
        self.client.logout()
        self.assertEqual(self.post().status_code, 302)
        self.assertEqual(Poll.objects.count(), 0)

    def test_limit_comes_from_settings(self):
        self.post("İlk anket mi bu?")
        self.age_last_poll(minutes=2)
        self.assertEqual(self.post("Hâlâ erken mi?").status_code, 429)
        with self.settings(POLL_COOLDOWN_SECONDS=60):
            self.assertEqual(self.post("Artık uygun mu?").status_code, 302)


class ConfirmDialogTests(TestCase):
    """Delete / close confirmations use our own dialog, not the browser's confirm()."""

    def setUp(self):
        from pathlib import Path
        self.root = Path(settings.BASE_DIR)
        self.author = make_user("yazar")
        self.poll = make_poll(self.author)

    def read(self, *parts):
        return self.root.joinpath(*parts).read_text(encoding="utf-8")

    def test_owner_forms_carry_title_label_and_tone(self):
        self.client.force_login(self.author)
        html = self.client.get(reverse("poll_detail", args=[self.poll.pk])).content.decode()
        delete = html[html.index(f'action="{reverse("poll_delete", args=[self.poll.pk])}"'):]
        delete = delete[:delete.index(">")]
        self.assertIn('data-confirm-title="Anketi sil?"', delete)
        self.assertIn('data-confirm-ok="Sil"', delete)
        self.assertIn('data-confirm-tone="danger"', delete)
        self.assertIn("geri alınamaz", delete)
        close = html[html.index(f'action="{reverse("poll_close", args=[self.poll.pk])}"'):]
        close = close[:close.index(">")]
        self.assertIn('data-confirm-title="Anketi kapat?"', close)
        self.assertIn('data-confirm-ok="Kapat"', close)
        self.assertNotIn("data-confirm-tone", close)  # closing is not red

    def test_visitors_get_no_delete_or_close_forms(self):
        self.client.logout()
        html = self.client.get(reverse("poll_detail", args=[self.poll.pk])).content.decode()
        self.assertNotIn("data-confirm", html)

    def test_pages_with_poll_cards_load_the_dialog_script_after_vote_js(self):
        for url in (reverse("feed"), "/@yazar/", reverse("poll_detail", args=[self.poll.pk])):
            html = self.client.get(url).content.decode()
            self.assertIn("confirm-dialog.js", html, url)
            self.assertLess(html.index("vote.js"), html.index("confirm-dialog.js"), url)

    def test_only_one_script_asks_the_question(self):
        # vote.js asking too would show two prompts in a row.
        self.assertNotIn("confirm", self.read("static", "js", "vote.js"))
        dialog_js = self.read("static", "js", "confirm-dialog.js")
        self.assertEqual(dialog_js.count("window.confirm("), 1)  # the old-browser fallback

    def test_dialog_defaults_to_the_safe_button(self):
        js = self.read("static", "js", "confirm-dialog.js")
        self.assertIn("parts.cancel.focus()", js)
        self.assertIn('cancel.value = "cancel"', js)

    def test_keyboard_confirmation_is_not_mistaken_for_a_backdrop_click(self):
        # Enter/Space on "Sil" sends a click with coordinates 0,0; without this
        # guard it counted as "outside the card" and cancelled the dialog.
        js = self.read("static", "js", "confirm-dialog.js")
        self.assertIn("if (event.target !== dialog) return;", js)
        self.assertLess(js.index("if (event.target !== dialog) return;"), js.index("getBoundingClientRect"))

    def test_red_button_has_readable_colours_in_both_themes(self):
        css = self.read("static", "css", "main.css")
        light, dark = css.split(':root[data-theme="dark"]')
        self.assertIn("--on-danger:", light.split("}")[0])
        self.assertIn("--on-danger:", dark[: dark.index("}")])
        self.assertIn("color: var(--on-danger)", css)

    def test_live_update_does_not_swap_cards_under_an_open_dialog(self):
        self.assertIn('dialog[open]', self.read("static", "js", "live-update.js"))
