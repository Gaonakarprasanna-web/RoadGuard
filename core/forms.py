from django import forms
from django.contrib.auth.forms import AuthenticationForm
from django.contrib.auth.forms import PasswordResetForm
from django.contrib.auth.forms import UserCreationForm
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator

from anomalies.models import Anomaly

from .models import SavedRoute, UserProfile


class RoadGuardAuthenticationForm(AuthenticationForm):
    def confirm_login_allowed(self, user):
        super().confirm_login_allowed(user)
        profile, _ = UserProfile.objects.get_or_create(user=user)
        if profile.is_banned:
            raise ValidationError(
                "Your account has been banned due to repeated fake reports.",
                code="banned",
            )
        if profile.is_suspended:
            raise ValidationError(
                "Your account is temporarily suspended from RoadGuard.",
                code="suspended",
            )


class SignupForm(UserCreationForm):
    username = forms.CharField(
        max_length=150,
        validators=[
            RegexValidator(
                regex=r"^[A-Za-z]+$",
                message="Username can contain only letters.",
                code="invalid_username",
            )
        ],
        widget=forms.TextInput(
            attrs={
                "autocomplete": "username",
                "pattern": "[A-Za-z]+",
                "title": "Username can contain only letters.",
            }
        ),
        help_text="Letters only.",
    )
    email = forms.EmailField(required=True)
    full_name = forms.CharField(max_length=120, required=False)
    city = forms.CharField(max_length=80, required=False)

    class Meta:
        model = User
        fields = ("username", "email", "full_name", "city", "password1", "password2")


class RoadGuardPasswordResetForm(PasswordResetForm):
    def clean_email(self):
        email = self.cleaned_data["email"]
        reset_users = list(self.get_users(email))
        if reset_users:
            return email

        if User.objects.filter(email__iexact=email).exists():
            raise ValidationError(
                "This account cannot be reset with a password link. If you use Google login, continue with Google.",
                code="unusable_password",
            )
        raise ValidationError(
            "No active RoadGuard account uses this email address.",
            code="unknown_email",
        )


class UserUpdateForm(forms.ModelForm):
    class Meta:
        model = User
        fields = ("first_name", "last_name", "email")


class ProfileForm(forms.ModelForm):
    class Meta:
        model = UserProfile
        fields = (
            "full_name",
            "profile_image",
            "phone",
            "city",
            "vehicle_number",
            "notification_radius_km",
            "wants_email_alerts",
        )


class ManualIssueReportForm(forms.ModelForm):
    severity = forms.ChoiceField(
        choices=(("", "Auto-score severity"),) + tuple(Anomaly.SEVERITY_CHOICES),
        required=False,
        help_text="Leave as auto-score to let RoadGuard estimate severity from the report details.",
    )

    class Meta:
        model = Anomaly
        fields = ("anomaly_type", "severity", "latitude", "longitude", "road_name", "city", "notes", "annotated_frame")
        widgets = {
            "notes": forms.Textarea(attrs={"rows": 4}),
            "latitude": forms.NumberInput(attrs={"step": "0.000001"}),
            "longitude": forms.NumberInput(attrs={"step": "0.000001"}),
        }

    def clean(self):
        cleaned_data = super().clean()
        if cleaned_data.get("latitude") is None or cleaned_data.get("longitude") is None:
            raise forms.ValidationError("Latitude and longitude are required so the report can appear on the map.")
        return cleaned_data

    def clean_annotated_frame(self):
        image = self.cleaned_data.get("annotated_frame")
        if image and getattr(image, "content_type", "").split("/", 1)[0] != "image":
            raise forms.ValidationError("Upload a valid road image for report review.")
        return image


class SavedRouteForm(forms.ModelForm):
    class Meta:
        model = SavedRoute
        fields = ("name", "start_label", "destination_label")
