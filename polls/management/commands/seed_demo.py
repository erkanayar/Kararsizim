"""Create demo users and polls for local manual testing.

Refuses to run unless the database is SQLite, so it can never write demo data
into the real (Supabase) database.

Demo accounts (all use DEMO_PASSWORD): demo-ayse@example.test,
demo-can@example.test, demo-deniz@example.test
"""
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from polls.models import Choice, Poll, Vote

DEMO_PASSWORD = "Demo-Parola-5512"
User = get_user_model()


def make_poll(author, question, texts, description="", ends_at=None):
    poll = Poll.objects.create(
        author=author, question=question, description=description, ends_at=ends_at
    )
    for order, text in enumerate(texts):
        Choice.objects.create(poll=poll, text=text, order=order)
    return poll


class Command(BaseCommand):
    help = "Create demo users and polls (SQLite only)."

    def handle(self, *args, **options):
        if settings.DATABASES["default"]["ENGINE"] != "django.db.backends.sqlite3":
            raise CommandError(
                "seed_demo only runs on SQLite. Run it with an empty DATABASE_URL "
                '(PowerShell: $env:DATABASE_URL="").'
            )
        if User.objects.filter(email="demo-ayse@example.test").exists():
            self.stdout.write("Demo data already exists, nothing to do.")
            return

        ayse = User.objects.create_user("ayse_k", "demo-ayse@example.test", DEMO_PASSWORD)
        can = User.objects.create_user("can.x", "demo-can@example.test", DEMO_PASSWORD)
        deniz = User.objects.create_user("deniz", "demo-deniz@example.test", DEMO_PASSWORD)
        now = timezone.now()

        cinema = make_poll(
            ayse, "Bugün sinemaya mı gitsem, restorana mı?", ["Sinema", "Restoran"],
            description="Hava yağmurlu, canım dışarı çıkmak istiyor.",
        )
        make_poll(can, "Hafta sonu tatil: deniz mi dağ mı?", ["Deniz", "Dağ"],
                  ends_at=now + timedelta(hours=3, minutes=20))
        dinner = make_poll(can, "Dün akşam ne yesek? (bitti)", ["Pizza", "Burger", "Kebap"],
                           ends_at=now - timedelta(hours=2))
        make_poll(ayse, "Kahve mi çay mı?", ["Kahve", "Çay"])
        make_poll(deniz, "Yeni telefon: hangisi?", ["iPhone", "Samsung", "Xiaomi"])
        pet = make_poll(ayse, "Yeni evcil hayvan hangisi olmalı?",
                        ["Kedi", "Köpek", "Kuş", "Balık"])
        gym = make_poll(deniz, "Spor salonuna mı yürüyüşe mi gitsem?", ["Spor salonu", "Yürüyüş"])
        show = make_poll(can, "Akşam dizisi mi film mi izlesek?", ["Dizi", "Film", "Belgesel"])

        Vote.objects.create(user=can, poll=cinema, choice=cinema.choices.first())
        Vote.objects.create(user=deniz, poll=cinema, choice=cinema.choices.first())
        Vote.objects.create(user=deniz, poll=dinner, choice=dinner.choices.first())
        Vote.objects.create(user=ayse, poll=dinner, choice=dinner.choices.last())
        for poll, picks in ((pet, (0, 1, 3)), (gym, (0, 0)), (show, (0, 1, 2))):
            for user, index in zip((ayse, can, deniz), picks):
                if user != poll.author:
                    Vote.objects.create(user=user, poll=poll, choice=poll.choices.all()[index])

        self.stdout.write(self.style.SUCCESS("Demo users and polls created."))
