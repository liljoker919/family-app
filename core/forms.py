from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import PasswordChangeForm as DjangoPasswordChangeForm
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError

from .models import FamilyMember

User = get_user_model()

_INPUT = (
    "mt-1 block w-full rounded-lg border border-gray-300 px-3 py-2 text-sm shadow-sm "
    "focus:border-blue-500 focus:outline-none focus:ring-1 focus:ring-blue-500"
)


class _UsernamePasswordMixin:
    """Shared clean_username/password validation for SignupForm and
    InvitedSignupForm — both create a new User the same way."""

    def clean_username(self):
        username = self.cleaned_data["username"]
        if User.objects.filter(username__iexact=username).exists():
            raise ValidationError("That username is already taken.")
        return username

    def clean(self):
        cleaned = super().clean()
        password1 = cleaned.get("password1")
        password2 = cleaned.get("password2")
        if password1 and password2 and password1 != password2:
            self.add_error("password2", "Passwords don't match.")
        if password1:
            try:
                validate_password(password1)
            except ValidationError as exc:
                self.add_error("password1", exc)
        return cleaned


class SignupForm(_UsernamePasswordMixin, forms.Form):
    family_name = forms.CharField(
        max_length=255,
        label="Family name",
        widget=forms.TextInput(attrs={"class": _INPUT, "placeholder": "e.g. The Smiths"}),
    )
    username = forms.CharField(
        max_length=150,
        widget=forms.TextInput(attrs={"class": _INPUT, "placeholder": "Choose a username"}),
    )
    email = forms.EmailField(
        widget=forms.EmailInput(attrs={"class": _INPUT, "placeholder": "you@example.com"}),
    )
    password1 = forms.CharField(
        label="Password",
        widget=forms.PasswordInput(attrs={"class": _INPUT}),
    )
    password2 = forms.CharField(
        label="Confirm password",
        widget=forms.PasswordInput(attrs={"class": _INPUT}),
    )

    def clean_email(self):
        email = self.cleaned_data["email"]
        if User.objects.filter(email__iexact=email).exists():
            raise ValidationError("An account with that email already exists.")
        return email


class ProfileForm(forms.ModelForm):
    class Meta:
        model = User
        fields = ["first_name", "last_name", "email"]
        widgets = {
            "first_name": forms.TextInput(attrs={"class": _INPUT}),
            "last_name": forms.TextInput(attrs={"class": _INPUT}),
            "email": forms.EmailInput(attrs={"class": _INPUT}),
        }

    def clean_email(self):
        email = self.cleaned_data["email"]
        if User.objects.filter(email__iexact=email).exclude(pk=self.instance.pk).exists():
            raise ValidationError("Another account is already using that email.")
        return email


class AvatarForm(forms.ModelForm):
    class Meta:
        from core.models import UserProfile  # noqa: PLC0415

        model = UserProfile
        fields = ["avatar"]


class WeeklyDigestForm(forms.ModelForm):
    """Single-checkbox account-level preference (#384) — owner-only, no
    dedicated preferences page needed for v1."""

    class Meta:
        from core.models import FamilyAccount  # noqa: PLC0415

        model = FamilyAccount
        fields = ["email_weekly_digest"]
        widgets = {
            "email_weekly_digest": forms.CheckboxInput(attrs={"class": "rounded border-gray-300"}),
        }


class PasswordChangeForm(DjangoPasswordChangeForm):
    """Django's PasswordChangeForm has no CSS hooks — style it to match
    every other form in the app instead of leaving it bare."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs["class"] = _INPUT


class AccountDeleteConfirmForm(forms.Form):
    password = forms.CharField(
        label="Confirm your password",
        widget=forms.PasswordInput(attrs={"class": _INPUT}),
    )


class InvitedSignupForm(_UsernamePasswordMixin, forms.Form):
    """Step 1 for someone arriving via an invite link — the email is already
    verified/stashed in the session (core/views.py), so it's not a form field
    here, and there's no family_name: they're joining an existing account,
    not creating one."""

    username = forms.CharField(
        max_length=150,
        widget=forms.TextInput(attrs={"class": _INPUT, "placeholder": "Choose a username"}),
    )
    password1 = forms.CharField(
        label="Password",
        widget=forms.PasswordInput(attrs={"class": _INPUT}),
    )
    password2 = forms.CharField(
        label="Confirm password",
        widget=forms.PasswordInput(attrs={"class": _INPUT}),
    )


_HEX_COLOR = r"^#[0-9A-Fa-f]{6}$"


class FamilyMemberForm(forms.ModelForm):
    """#426 — the Family page. `is_kid` is only editable for members with no
    login and no School profile: an adult login is never a kid, and a
    Student's member is always one (their login rules depend on it)."""

    color = forms.RegexField(
        regex=_HEX_COLOR,
        error_messages={"invalid": "Pick a color."},
        widget=forms.TextInput(attrs={"type": "color", "class": "mt-1 h-10 w-16 cursor-pointer rounded-lg border border-gray-300 bg-white p-1"}),
    )

    class Meta:
        model = FamilyMember
        fields = ["name", "emoji", "color", "is_kid"]
        widgets = {
            "name": forms.TextInput(attrs={"class": _INPUT, "placeholder": "e.g. Maya"}),
            "emoji": forms.TextInput(attrs={"class": _INPUT, "placeholder": "Optional, e.g. 🦊", "maxlength": 8}),
            "is_kid": forms.CheckboxInput(attrs={"class": "h-4 w-4 rounded border-gray-300 text-blue-600"}),
        }
        labels = {"is_kid": "This is a kid"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        member = self.instance
        if member.pk and (member.user_id or hasattr(member, "student")):
            self.fields["is_kid"].disabled = True
            self.fields["is_kid"].help_text = (
                "Set by their School profile." if hasattr(member, "student") else "Members with their own login are adults."
            )
