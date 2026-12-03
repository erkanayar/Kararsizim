import re

from django import forms
from django.contrib.auth import get_user_model, password_validation
from django.contrib.auth.forms import AuthenticationForm, PasswordResetForm
from django.urls import reverse
from django.utils import timezone
from django.utils.formats import date_format
from django.utils.html import format_html

from . import throttle
from .models import AVATARS, BIO_MAX_LENGTH, validate_username

User = get_user_model()


def bio_field(label, help_text):
    # No max_length on the field: browsers send line breaks as CR+LF, so the
    # limit is checked in clean_bio_text() after normalising them.
    return forms.CharField(
        label=label, required=False, strip=False, help_text=help_text,
        widget=forms.Textarea(attrs={
            "rows": 4, "maxlength": BIO_MAX_LENGTH, "data-counter": BIO_MAX_LENGTH,
            "placeholder": "Kendinden kısaca bahset",
        }),
    )


def normalise_text(value):
    """Normalise line breaks, trim line ends, collapse blank lines.

    Shared by the profile text and comments. Browsers send CR+LF, so length
    limits are checked on the result, not by the field's max_length.
    """
    text = value.replace("\r\n", "\n").replace("\r", "\n")
    text = "\n".join(line.rstrip() for line in text.split("\n"))
    return re.sub(r"\n{3,}", "\n\n", text).strip()  # at most one empty line in a row


def clean_bio_text(value):
    """Normalise the profile text and enforce its length."""
    text = normalise_text(value)
    if len(text) > BIO_MAX_LENGTH:
        raise forms.ValidationError(
            f"Profil yazısı en fazla {BIO_MAX_LENGTH} karakter olabilir (şu an {len(text)})."
        )
    return text


class RegisterForm(forms.Form):
    username = forms.CharField(
        label="Kullanıcı adı", min_length=3, max_length=30,
        validators=[validate_username],
        help_text="3-30 karakter; harf, rakam, _ ve .",
    )
    email = forms.EmailField(label="E-posta")
    password1 = forms.CharField(label="Parola", widget=forms.PasswordInput,
                                strip=False, help_text="En az 8 karakter.")
    password2 = forms.CharField(label="Parola (tekrar)", widget=forms.PasswordInput,
                                strip=False)
    bio = bio_field(
        "Profil yazısı (isteğe bağlı)",
        f"Profil sayfanda adının altında herkese görünür. En fazla {BIO_MAX_LENGTH} karakter. "
        "Zorunlu değil: boş bırakıp sonra profilinden de ekleyebilirsin.",
    )

    # Clickwrap acceptance of the terms (user's decision). The terms carry the
    # 15+ age rule (5651 ek md. 4/7); the user chose not to repeat it in the
    # label. The KVKK notice is information, not something to "accept", so it is
    # only linked below the form. static/js/terms-gate.js keeps the submit
    # button disabled until this is ticked; the server check below is the rule.
    terms = forms.BooleanField(
        error_messages={"required": "Kayıt olmak için Kullanım Koşulları'nı kabul etmelisin."},
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["terms"].label = format_html(
            "<a href=\"{}\" target=\"_blank\" rel=\"noopener\">Kullanım Koşulları</a>'nı okudum ve kabul ediyorum.",
            reverse("terms"),
        )

    def clean_bio(self):
        return clean_bio_text(self.cleaned_data["bio"])

    def clean_username(self):
        username = self.cleaned_data["username"]
        if User.objects.filter(username__iexact=username).exists():
            raise forms.ValidationError("Bu kullanıcı adı zaten alınmış.")
        return username

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            # code="taken": the view counts these per IP (no unlimited address probing).
            raise forms.ValidationError("Bu e-posta ile zaten bir hesap var.", code="taken")
        return email

    def clean(self):
        cleaned = super().clean()
        p1, p2 = cleaned.get("password1"), cleaned.get("password2")
        if p1 and p2:
            if p1 != p2:
                self.add_error("password2", "Parolalar eşleşmiyor.")
            else:
                user = User(username=cleaned.get("username", ""),
                            email=cleaned.get("email", ""))
                try:
                    password_validation.validate_password(p1, user)
                except forms.ValidationError as e:
                    self.add_error("password1", e)
        return cleaned

    def save(self):
        return User.objects.create_user(
            username=self.cleaned_data["username"],
            email=self.cleaned_data["email"],
            password=self.cleaned_data["password1"],
            bio=self.cleaned_data.get("bio", ""),
        )


class LoginForm(AuthenticationForm):
    username = forms.EmailField(label="E-posta")
    password = forms.CharField(label="Parola", strip=False, widget=forms.PasswordInput)
    error_messages = {
        "invalid_login": "E-posta veya parola hatalı.",
        "inactive": "Bu hesap devre dışı.",
    }

    def clean(self):
        # Checked before the password, so a locked-out IP learns nothing.
        if self.request is not None and throttle.is_locked(self.request):
            raise forms.ValidationError(throttle.locked_message(), code="locked")
        try:
            return super().clean()
        except forms.ValidationError:
            # Only someone who knows the password learns that the account is
            # banned or closed; everyone else keeps seeing "wrong password".
            blocked = self._blocked_message()
            if blocked:
                raise forms.ValidationError(blocked, code="banned") from None
            raise

    def _blocked_message(self):
        email = (self.cleaned_data.get("username") or "").strip()
        password = self.cleaned_data.get("password")
        if not email or not password:
            return None
        user = User.objects.filter(email__iexact=email).first()
        if user is None or not user.check_password(password):
            return None
        # The moderator's reason (accounts.moderation) is shown only here, to
        # someone who knows the password.
        reason = f" Sebep: {user.moderation_reason}" if user.moderation_reason else ""
        if not user.is_active:
            return (
                f"Bu hesap kapatıldı.{reason} "
                "Bir yanlışlık olduğunu düşünüyorsan bizimle iletişime geç."
            )
        if user.is_banned:
            until = timezone.localtime(user.banned_until)
            return (
                f"Hesabına {date_format(until, 'j F Y H:i')} tarihine kadar giriş engeli kondu.{reason} "
                "Bu süre dolunca yeniden giriş yapabilirsin."
            )
        return None


class UsernameChangeForm(forms.Form):
    username = forms.CharField(
        label="Yeni kullanıcı adı", min_length=3, max_length=30,
        validators=[validate_username],
        help_text="3-30 karakter; harf, rakam, _ ve .",
    )

    def __init__(self, user, *args, **kwargs):
        self.user = user
        super().__init__(*args, **kwargs)

    def clean_username(self):
        username = self.cleaned_data["username"]
        if username == self.user.username:
            raise forms.ValidationError("Bu zaten senin kullanıcı adın.")
        # A case-only change of one's own name (erkan -> Erkan) is allowed.
        taken = User.objects.filter(username__iexact=username).exclude(pk=self.user.pk)
        if taken.exists():
            raise forms.ValidationError("Bu kullanıcı adı zaten alınmış.")
        return username


class AccountDeleteForm(forms.Form):
    """Delete one's own account: the current password plus an explicit tick."""

    password = forms.CharField(
        label="Parolan", strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}),
    )
    confirm = forms.BooleanField(
        label="Hesabımın ve tüm içeriğimin kalıcı olarak silineceğini anlıyorum.",
        error_messages={"required": "Devam etmek için bu kutuyu işaretle."},
    )

    def __init__(self, user, *args, **kwargs):
        self.user = user
        super().__init__(*args, **kwargs)

    def clean_password(self):
        password = self.cleaned_data["password"]
        if not self.user.check_password(password):
            raise forms.ValidationError("Parola yanlış.", code="password_incorrect")
        return password


class AvatarForm(forms.Form):
    # "" = the coloured initial. Anything not in the list is rejected here.
    avatar = forms.ChoiceField(
        label="Avatar", required=False, choices=[("", "Baş harfim")] + AVATARS,
        error_messages={"invalid_choice": "Listeden bir avatar seç."},
    )


class BioForm(forms.Form):
    bio = bio_field(
        "Profil yazısı",
        f"En fazla {BIO_MAX_LENGTH} karakter. Herkes görebilir; boş bırakırsan kaldırılır.",
    )

    def clean_bio(self):
        return clean_bio_text(self.cleaned_data["bio"])


class ResetRequestForm(PasswordResetForm):
    email = forms.EmailField(label="E-posta", max_length=254,
                             widget=forms.EmailInput(attrs={"autocomplete": "email"}))
