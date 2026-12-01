import json

from django.conf import settings
from django.test import SimpleTestCase


class VercelConfigTests(SimpleTestCase):
    """A broken vercel.json would fail the deploy, so guard it."""

    def load(self):
        with open(settings.BASE_DIR / "vercel.json", encoding="utf-8") as f:
            return json.load(f)

    def test_is_valid_json_with_only_known_keys(self):
        self.assertLessEqual(set(self.load()), {"$schema", "regions"})

    def test_functions_run_in_tokyo_next_to_the_database(self):
        # The Supabase project is in ap-northeast-1 (Tokyo); in the default US
        # region every query crossed the Pacific. Hobby allows one region.
        self.assertEqual(self.load()["regions"], ["hnd1"])
