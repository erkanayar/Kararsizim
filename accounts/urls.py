from django.urls import path

from . import views

urlpatterns = [
    path("kayit/", views.register, name="register"),
    path("giris/", views.GuestLoginView.as_view(), name="login"),
    path("cikis/", views.logout_view, name="logout"),
    path("ayarlar/", views.account_settings, name="account_settings"),
    path("profil-yazisi/", views.bio_update, name="bio_update"),
    path("avatar/", views.avatar_update, name="avatar_update"),
    path("eposta-dogrula/tekrar/", views.resend_verification, name="resend_verification"),
    path("eposta-dogrula/<str:token>/", views.verify_email, name="verify_email"),
    path("sifremi-unuttum/", views.ResetRequestView.as_view(), name="password_reset"),
    path("sifremi-unuttum/gonderildi/", views.ResetSentView.as_view(),
         name="password_reset_done"),
    path("sifre-sifirla/<uidb64>/<token>/", views.ResetConfirmView.as_view(),
         name="password_reset_confirm"),
    path("sifre-sifirla/tamam/", views.ResetCompleteView.as_view(),
         name="password_reset_complete"),
]
