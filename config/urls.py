from django.conf import settings
from django.contrib import admin
from django.templatetags.static import static
from django.urls import include, path
from django.views.generic import RedirectView

from .views import health, legal_page

urlpatterns = [
    # Daily keep-alive for the free Supabase plan (Vercel cron, see vercel.json).
    path("saglik/", health, name="health"),
    # Browsers and crawlers ask for /favicon.ico on their own; point them at the icon.
    path("favicon.ico", RedirectView.as_view(url=static("img/favicon-32.png"), permanent=True)),
    path("gizlilik/", legal_page, {"page": "privacy"}, name="privacy"),
    path("kullanim-kosullari/", legal_page, {"page": "terms"}, name="terms"),
    path("iletisim/", legal_page, {"page": "contact"}, name="contact"),
    path(settings.ADMIN_URL_PATH, admin.site.urls),
    path("", include("accounts.urls")),
    path("", include("polls.urls")),
]
