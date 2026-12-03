from django.urls import path

from . import views

urlpatterns = [
    path("", views.feed, name="feed"),
    path("@<str:username>/", views.user_polls, name="user_polls"),
    path("anket/yeni/", views.poll_create, name="poll_create"),
    path("anket/<int:pk>/", views.poll_detail, name="poll_detail"),
    path("anket/<int:pk>/oy/", views.vote, name="vote"),
    path("anket/<int:pk>/kapat/", views.poll_close, name="poll_close"),
    path("anket/<int:pk>/sil/", views.poll_delete, name="poll_delete"),
    path("anket/<int:pk>/yorum/", views.comment_create, name="comment_create"),
    path("anket/<int:pk>/bildir/", views.report_poll, name="report_poll"),
    path("anket/<int:pk>/bildir/geri-cek/", views.withdraw_poll_report, name="withdraw_poll_report"),
    path("yorum/<int:pk>/sil/", views.comment_delete, name="comment_delete"),
    path("yorum/<int:pk>/bildir/", views.report_comment, name="report_comment"),
    path("yorum/<int:pk>/bildir/geri-cek/", views.withdraw_comment_report, name="withdraw_comment_report"),
    path("bildirimler/", views.notifications, name="notifications"),
]
