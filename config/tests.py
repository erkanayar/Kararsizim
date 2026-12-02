import json
import re
from unittest import mock

from django.conf import settings
from django.template import Context, Template
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from . import assets


class HealthTests(TestCase):
    url = "/saglik/"

    def test_queries_the_database_and_says_ok(self):
        with self.assertNumQueries(1):
            resp = self.client.get(self.url)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json(), {"ok": True})
        self.assertIn("no-cache", resp["Cache-Control"])

    def test_get_only(self):
        self.assertEqual(self.client.post(self.url).status_code, 405)

    def test_database_failure_is_503(self):
        with mock.patch("config.views.Poll.objects.exists", side_effect=RuntimeError("down")):
            with self.assertLogs("config.views", "ERROR"):
                resp = self.client.get(self.url)
        self.assertEqual(resp.status_code, 503)

    @override_settings(CRON_SECRET="gizli-deger")
    def test_secret_required_when_configured(self):
        self.assertEqual(self.client.get(self.url).status_code, 401)
        self.assertEqual(self.client.get(self.url, HTTP_AUTHORIZATION="Bearer yanlis").status_code, 401)
        ok = self.client.get(self.url, HTTP_AUTHORIZATION="Bearer gizli-deger")
        self.assertEqual(ok.status_code, 200)


class SiteIconTests(TestCase):
    def test_icon_files_exist(self):
        from django.contrib.staticfiles import finders
        for name in ("img/favicon.svg", "img/favicon-32.png", "img/apple-touch-icon.png"):
            self.assertIsNotNone(finders.find(name), name)

    def test_pages_link_the_icons(self):
        html = self.client.get("/").content.decode()
        self.assertIn(f'<link rel="icon" href="/static/img/favicon.svg?v={assets.VERSION}" type="image/svg+xml">', html)
        self.assertIn('<link rel="apple-touch-icon" href="/static/img/apple-touch-icon.png?v=', html)

    def test_favicon_ico_redirects_to_the_png(self):
        resp = self.client.get("/favicon.ico")
        self.assertEqual(resp.status_code, 301)
        self.assertEqual(resp["Location"], "/static/img/favicon-32.png")


class AssetTagTests(TestCase):
    """{% asset %} adds a version so browsers fetch new CSS/JS after a deploy."""

    def render(self, text):
        return Template(text).render(Context())

    def test_version_is_added(self):
        self.assertRegex(assets.VERSION, r"^[0-9a-f]{10}$")
        self.assertEqual(self.render("{% asset 'css/main.css' %}"),
                         f"/static/css/main.css?v={assets.VERSION}")

    def test_version_changes_when_a_static_file_changes(self):
        real_open = open
        def changed(path, *args, **kwargs):
            if str(path).replace("\\", "/").endswith("static/css/main.css"):
                return mock.mock_open(read_data=b"body{}")()
            return real_open(path, *args, **kwargs)
        with mock.patch("builtins.open", changed):
            self.assertNotEqual(assets._compute_version(), assets.VERSION)
        self.assertEqual(assets._compute_version(), assets.VERSION)  # stable otherwise

    def test_without_static_sources_falls_back_to_commit_or_nothing(self):
        with override_settings(STATICFILES_DIRS=[]):
            with mock.patch.dict("os.environ", {"VERCEL_GIT_COMMIT_SHA": "abcdef1234567890"}):
                self.assertEqual(assets._compute_version(), "abcdef1234")
            with mock.patch.dict("os.environ", {}, clear=True):
                self.assertEqual(assets._compute_version(), "")
        with mock.patch.object(assets, "VERSION", ""):
            self.assertEqual(self.render("{% asset 'js/vote.js' %}"), "/static/js/vote.js")

    def test_pages_use_versioned_urls_only(self):
        html = self.client.get("/").content.decode()
        self.assertIn(f"/static/css/main.css?v={assets.VERSION}", html)
        self.assertIn(f"/static/js/vote.js?v={assets.VERSION}", html)
        self.assertEqual(re.findall(r'/static/[^"?]+"', html), [])  # none without ?v=


class VercelConfigTests(SimpleTestCase):
    """A broken vercel.json would fail the deploy, so guard it."""

    def load(self):
        with open(settings.BASE_DIR / "vercel.json", encoding="utf-8") as f:
            return json.load(f)

    def test_is_valid_json_with_only_known_keys(self):
        self.assertLessEqual(set(self.load()), {"$schema", "regions", "crons"})

    def test_daily_keep_alive_cron_points_at_the_health_url(self):
        # Hobby allows cron jobs at most once a day; the free Supabase plan
        # pauses after a week without database requests.
        from django.urls import resolve
        crons = self.load()["crons"]
        self.assertEqual(len(crons), 1)
        self.assertEqual(crons[0]["path"], "/saglik/")
        self.assertEqual(resolve(crons[0]["path"]).url_name, "health")
        minute, hour, day, month, weekday = crons[0]["schedule"].split()
        self.assertTrue(minute.isdigit() and hour.isdigit())
        self.assertEqual((day, month, weekday), ("*", "*", "*"))

    def test_functions_run_in_tokyo_next_to_the_database(self):
        # The Supabase project is in ap-northeast-1 (Tokyo); in the default US
        # region every query crossed the Pacific. Hobby allows one region.
        self.assertEqual(self.load()["regions"], ["hnd1"])


class LegalPageTests(TestCase):
    """Privacy / KVKK notice, terms, contact page and the footer that links them."""

    PAGES = {"privacy": "/gizlilik/", "terms": "/kullanim-kosullari/", "contact": "/iletisim/"}

    def test_urls(self):
        for name, path in self.PAGES.items():
            self.assertEqual(reverse(name), path)

    @override_settings(SITE_OWNER_NAME="Deneme Sahip", CONTACT_EMAIL="iletisim@example.test")
    def test_pages_open_for_guests_and_show_owner_and_contact(self):
        for path in self.PAGES.values():
            resp = self.client.get(path)
            self.assertEqual(resp.status_code, 200, path)
            self.assertContains(resp, "Deneme Sahip")
            self.assertContains(resp, 'href="mailto:iletisim@example.test"')

    def test_privacy_page_has_kvkk_rights_and_cookie_sections(self):
        resp = self.client.get("/gizlilik/")
        for anchor in ('id="kvkk"', 'id="haklar"', 'id="cerezler"'):
            self.assertContains(resp, anchor)
        for cookie in ("sessionid", "csrftoken", "messages", "voter", "voted_as"):
            self.assertContains(resp, f"<code>{cookie}</code>")
        self.assertContains(resp, "6698")

    def test_cookie_table_matches_cookies_the_site_sets(self):
        from polls.views import ACCOUNT_COOKIE, VOTER_COOKIE
        resp = self.client.get("/gizlilik/")
        self.assertContains(resp, f"<code>{VOTER_COOKIE}</code>")
        self.assertContains(resp, f"<code>{ACCOUNT_COOKIE}</code>")
        self.assertContains(resp, f"<code>{settings.SESSION_COOKIE_NAME}</code>")
        self.assertContains(resp, f"<code>{settings.CSRF_COOKIE_NAME}</code>")

    @override_settings(CONTACT_EMAIL="")
    def test_missing_contact_address_shows_note_not_empty_link(self):
        resp = self.client.get("/iletisim/")
        self.assertContains(resp, "iletişim adresi henüz ayarlanmadı")
        self.assertNotContains(resp, 'href="mailto:')

    def test_footer_links_on_ordinary_and_error_pages(self):
        for path, status in (("/", 200), ("/giris/", 200), ("/yok-boyle-sayfa/", 404)):
            resp = self.client.get(path)
            self.assertEqual(resp.status_code, status)
            html = resp.content.decode()
            footer = html[html.index('<footer class="site-footer">'):]
            for label in ("Gizlilik Politikası", "KVKK Aydınlatma Metni", "Kullanım Koşulları",
                          "Çerez Politikası", "İletişim"):
                self.assertIn(label, footer, path)
            self.assertIn('href="/gizlilik/#cerezler"', footer)

    def test_footer_marks_current_page(self):
        resp = self.client.get("/kullanim-kosullari/")
        self.assertContains(resp, 'href="/kullanim-kosullari/" aria-current="page"')

    def test_register_page_points_to_terms_and_privacy(self):
        html = self.client.get(reverse("register")).content.decode()
        form = html[html.index("<form"):html.index("</form>")]
        self.assertIn('href="/kullanim-kosullari/"', form)
        self.assertIn('href="/gizlilik/"', form)

    def test_no_third_party_assets(self):
        # The privacy page promises that pages load nothing from other sites
        # (the font is self-hosted); keep it true.
        for path in ("/", "/gizlilik/", "/giris/"):
            html = self.client.get(path).content.decode()
            self.assertNotIn("googleapis", html)
            self.assertNotIn("gstatic", html)
            for url in re.findall(r'(?:src|href)="(https?://[^"]+)"', html):
                self.fail(f"{path} loads {url}")
        css = (settings.BASE_DIR / "static/css/main.css").read_text(encoding="utf-8")
        self.assertNotIn("@import", css)
        self.assertNotRegex(css, r"url\(\s*[\"']?https?:")
        for name in ("inter-latin.woff2", "inter-latin-ext.woff2", "Inter-OFL.txt"):
            self.assertTrue((settings.BASE_DIR / "static/fonts" / name).exists(), name)

    def test_pages_never_show_visitor_email(self):
        from django.contrib.auth import get_user_model
        user = get_user_model().objects.create_user("gizli", "gizli@example.com", "Guclu-Parola-91")
        self.client.force_login(user)
        for path in self.PAGES.values():
            self.assertNotContains(self.client.get(path), "gizli@example.com")
