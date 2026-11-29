from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from .forms import RegisterForm

User = get_user_model()

VALID = {
    "username": "ayse_k",
    "email": "ayse@example.com",
    "password1": "Guclu-Parola-91",
    "password2": "Guclu-Parola-91",
}


class RegisterTests(TestCase):
    def test_register_logs_in_and_redirects_to_feed(self):
        resp = self.client.post(reverse("register"), VALID)
        self.assertRedirects(resp, reverse("feed"))
        self.assertEqual(int(self.client.session["_auth_user_id"]), User.objects.get().pk)

    def test_email_is_lowercased(self):
        self.client.post(reverse("register"), {**VALID, "email": "Ayse@Example.COM"})
        self.assertEqual(User.objects.get().email, "ayse@example.com")

    def test_duplicate_email_rejected(self):
        User.objects.create_user("baska", "ayse@example.com", "Guclu-Parola-91")
        resp = self.client.post(reverse("register"), {**VALID, "email": "AYSE@example.com"})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(User.objects.count(), 1)

    def test_duplicate_username_rejected_case_insensitive(self):
        User.objects.create_user("Ayse_K", "x@example.com", "Guclu-Parola-91")
        resp = self.client.post(reverse("register"), VALID)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(User.objects.count(), 1)

    def test_invalid_username_rejected(self):
        for bad in ("ab", "a b c", "ayşe", "x" * 31):
            resp = self.client.post(reverse("register"), {**VALID, "username": bad})
            self.assertEqual(resp.status_code, 200, bad)
        self.assertEqual(User.objects.count(), 0)

    def test_signup_race_shows_form_error_instead_of_500(self):
        # Another sign-up took the same e-mail after the form's uniqueness check
        # ran; simulate that by letting the check pass.
        User.objects.create_user("rakip", "ayse@example.com", "Guclu-Parola-91")
        with mock.patch.object(RegisterForm, "clean_email", lambda form: form.cleaned_data["email"]):
            resp = self.client.post(reverse("register"), VALID)
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "az önce alındı")
        self.assertEqual(User.objects.count(), 1)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_password_mismatch_and_weak_rejected(self):
        self.client.post(reverse("register"), {**VALID, "password2": "farkli"})
        self.client.post(reverse("register"), {**VALID, "password1": "123", "password2": "123"})
        self.assertEqual(User.objects.count(), 0)


class LoginTests(TestCase):
    def setUp(self):
        User.objects.create_user("ayse_k", "ayse@example.com", "Guclu-Parola-91")

    def test_login_with_email(self):
        resp = self.client.post(
            reverse("login"), {"username": "Ayse@example.com", "password": "Guclu-Parola-91"}
        )
        self.assertRedirects(resp, reverse("feed"))

    def test_wrong_password(self):
        resp = self.client.post(
            reverse("login"), {"username": "ayse@example.com", "password": "yanlis"}
        )
        self.assertEqual(resp.status_code, 200)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_logout_requires_post(self):
        self.client.login(username="ayse@example.com", password="Guclu-Parola-91")
        self.assertEqual(self.client.get(reverse("logout")).status_code, 405)
        self.client.post(reverse("logout"))
        self.assertNotIn("_auth_user_id", self.client.session)
