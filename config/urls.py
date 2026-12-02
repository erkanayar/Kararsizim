from django.contrib import admin
from django.templatetags.static import static
from django.urls import include, path
from django.views.generic import RedirectView

from .views import health

urlpatterns = [
    # Daily keep-alive for the free Supabase plan (Vercel cron, see vercel.json).
    path("saglik/", health, name="health"),
    # Browsers and crawlers ask for /favicon.ico on their own; point them at the icon.
    path("favicon.ico", RedirectView.as_view(url=static("img/favicon-32.png"), permanent=True)),
    path("admin/", admin.site.urls),
    path("", include("accounts.urls")),
    path("", include("polls.urls")),
]
