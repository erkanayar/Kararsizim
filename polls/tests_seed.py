from io import StringIO
from unittest import mock

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase

from polls.models import Poll


class SeedDemoTests(TestCase):
    def test_creates_data_once(self):
        call_command("seed_demo", stdout=StringIO())
        self.assertEqual(Poll.objects.count(), 5)
        call_command("seed_demo", stdout=StringIO())  # idempotent
        self.assertEqual(Poll.objects.count(), 5)

    def test_refuses_non_sqlite_database(self):
        fake = {"default": {"ENGINE": "django.db.backends.postgresql"}}
        with mock.patch("polls.management.commands.seed_demo.settings.DATABASES", fake):
            with self.assertRaises(CommandError):
                call_command("seed_demo", stdout=StringIO())
        self.assertEqual(Poll.objects.count(), 0)
