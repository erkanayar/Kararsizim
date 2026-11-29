"""Error pages: Turkish, styled, and never leaking technical details."""
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import Client, RequestFactory, TestCase
from django.urls import reverse
from django.views.defaults import server_error

from .models import Choice, Poll

User = get_user_model()


def make_poll(author):
    poll = Poll.objects.create(author=author, question="Hata sayfası testi?")
    for order, text in enumerate(("Evet", "Hayır")):
        Choice.objects.create(poll=poll, text=text, order=order)
    return poll


class ErrorPageTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user("sahip", "sahip@example.com", "Guclu-Parola-91")
        self.other = User.objects.create_user("baska", "baska@example.com", "Guclu-Parola-91")
        self.poll = make_poll(self.owner)

    def assert_friendly(self, resp, status, heading):
        self.assertEqual(resp.status_code, status)
        body = resp.content.decode()
        self.assertIn('lang="tr"', body)
        self.assertIn(heading, body)
        self.assertIn("Anasayfaya dön", body)
        self.assertIn("css/main.css", body)  # styled, not a bare page
        # nothing technical or English leaks through
        for leak in ("Traceback", "Request Method", "Exception", "CSRF verification",
                     "Not Found", "Server Error", "Bad Request", "DEBUG"):
            self.assertNotIn(leak, body, leak)

    def test_404_for_unknown_url_poll_and_user(self):
        for url in ("/boyle-bir-sayfa/", reverse("poll_detail", args=[99999]), "/@yok_boyle_biri/"):
            self.assert_friendly(self.client.get(url), 404, "Aradığın sayfa bulunamadı")

    def test_404_keeps_the_site_header_for_logged_in_users(self):
        self.client.force_login(self.owner)
        body = self.client.get("/yok/").content.decode()
        self.assertIn("@sahip", body)
        self.assertIn("Çıkış", body)

    def test_403_when_someone_else_closes_or_deletes(self):
        self.client.force_login(self.other)
        for name in ("poll_close", "poll_delete"):
            resp = self.client.post(reverse(name, args=[self.poll.pk]))
            self.assert_friendly(resp, 403, "Bu işlem için yetkin yok")
        self.assertTrue(Poll.objects.filter(pk=self.poll.pk).exists())

    def test_403_csrf_failure_is_explained(self):
        client = Client(enforce_csrf_checks=True)
        resp = client.post(reverse("vote", args=[self.poll.pk]), {"choice": 1})
        self.assert_friendly(resp, 403, "Sayfanın süresi doldu")
        # the failure page is standalone: no user-dependent header
        self.assertNotIn("Çıkış", resp.content.decode())

    def test_405_has_a_readable_page_and_keeps_allow_header(self):
        resp = self.client.get(reverse("vote", args=[self.poll.pk]))
        self.assert_friendly(resp, 405, "Bu adrese böyle ulaşılamaz")
        self.assertEqual(resp["Allow"], "POST")
        self.client.force_login(self.owner)
        resp = self.client.get(reverse("poll_close", args=[self.poll.pk]))
        self.assert_friendly(resp, 405, "Bu adrese böyle ulaşılamaz")

    def test_405_page_is_not_applied_to_other_empty_responses(self):
        # a normal redirect (empty body, status 302) must be left alone
        resp = self.client.post(reverse("poll_delete", args=[self.poll.pk]))
        self.assertEqual(resp.status_code, 302)

    def test_400_for_a_bad_host_header(self):
        resp = self.client.get("/", HTTP_HOST="kotu-site.example")
        self.assert_friendly(resp, 400, "İsteğin anlaşılamadı")

    def test_500_page_is_friendly_and_hides_the_traceback(self):
        client = Client(raise_request_exception=False)
        with mock.patch("polls.views._with_choices", side_effect=RuntimeError("gizli ayrıntı")):
            resp = client.get(reverse("feed"))
        self.assert_friendly(resp, 500, "Bir şeyler ters gitti")
        self.assertNotIn("gizli ayrıntı", resp.content.decode())

    def test_500_page_needs_no_database_session_or_user(self):
        request = RequestFactory().get("/")
        with self.assertNumQueries(0):
            resp = server_error(request)
        body = resp.content.decode()
        self.assertEqual(resp.status_code, 500)
        self.assertIn("Bir şeyler ters gitti", body)
        self.assertNotIn("Çıkış", body)
        self.assertNotIn("Giriş yap", body)

    def test_theme_script_runs_on_standalone_error_pages_too(self):
        body = self.client.get("/", HTTP_HOST="kotu-site.example").content.decode()
        self.assertIn("dataset.theme", body)
        self.assertLess(body.index("dataset.theme"), body.index("css/main.css"))

    def test_normal_vote_errors_stay_json_for_ajax(self):
        # JSON answers (e.g. 409/400) must not be replaced by an HTML page
        self.client.force_login(self.owner)
        url = reverse("vote", args=[self.poll.pk])
        resp = self.client.post(url, {"choice": "abc"},
                                headers={"x-requested-with": "XMLHttpRequest"})
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(resp.json()["error"], "Geçersiz seçenek.")
