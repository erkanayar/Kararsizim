from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse

from .models import Choice, Poll, Vote

User = get_user_model()
PASSWORD = "Guclu-Parola-91"


def make_user(name, email=None):
    return User.objects.create_user(name, email or f"{name}@example.com", PASSWORD)


def make_poll(author, question="Sinema mı restoran mı?", texts=("Sinema", "Restoran")):
    poll = Poll.objects.create(author=author, question=question)
    for i, t in enumerate(texts):
        Choice.objects.create(poll=poll, text=t, order=i)
    return poll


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

    def test_guest_vote_is_rejected(self):
        choice = self.poll.choices.first()
        url = reverse("vote", args=[self.poll.pk])
        resp = self.client.post(url, {"choice": choice.pk}, headers={"accept": "application/json"})
        self.assertEqual(resp.status_code, 401)
        resp = self.client.post(url, {"choice": choice.pk})
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(Vote.objects.count(), 0)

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

    def test_guest_sees_results(self):
        resp = self.client.get(self.url)
        self.assertContains(resp, "result-pct")
        self.assertNotContains(resp, 'class="vote-form"')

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
