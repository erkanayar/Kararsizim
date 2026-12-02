import json
import re
from unittest import mock

from django.conf import settings
from django.template import Context, Template
from django.test import SimpleTestCase, TestCase, override_settings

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
