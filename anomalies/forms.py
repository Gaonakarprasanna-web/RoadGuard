import json
import os
from decimal import Decimal, InvalidOperation
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError

from .models import Corporator


def decimal_coordinate(value):
    try:
        return Decimal(str(value)).quantize(Decimal("0.000001"))
    except (InvalidOperation, TypeError, ValueError):
        return None


def geocode_area(area):
    query = str(area or "").strip()
    if not query:
        return None, None

    google_key = os.environ.get("GOOGLE_MAPS_GEOCODING_API_KEY", "").strip() or os.environ.get("GOOGLE_MAPS_API_KEY", "").strip()
    if google_key:
        params = urlencode({"address": query, "key": google_key})
        request = Request(f"https://maps.googleapis.com/maps/api/geocode/json?{params}")
        try:
            with urlopen(request, timeout=8) as response:
                payload = json.loads(response.read().decode("utf-8"))
            result = (payload.get("results") or [None])[0]
            location = ((result or {}).get("geometry") or {}).get("location") or {}
            latitude = decimal_coordinate(location.get("lat"))
            longitude = decimal_coordinate(location.get("lng"))
            if latitude is not None and longitude is not None:
                return latitude, longitude
        except Exception:
            pass

    params = urlencode({"q": query, "format": "json", "limit": 1})
    request = Request(
        f"https://nominatim.openstreetmap.org/search?{params}",
        headers={"User-Agent": "RoadGuard corporator geocoder"},
    )
    try:
        with urlopen(request, timeout=8) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except Exception:
        return None, None

    result = (payload or [None])[0]
    if not result:
        return None, None
    return decimal_coordinate(result.get("lat")), decimal_coordinate(result.get("lon"))


class CorporatorForm(forms.ModelForm):
    latitude = forms.DecimalField(
        required=False,
        max_digits=9,
        decimal_places=6,
        min_value=Decimal("-90"),
        max_value=Decimal("90"),
        help_text="Optional manual latitude if automatic area lookup fails.",
    )
    longitude = forms.DecimalField(
        required=False,
        max_digits=9,
        decimal_places=6,
        min_value=Decimal("-180"),
        max_value=Decimal("180"),
        help_text="Optional manual longitude if automatic area lookup fails.",
    )
    login_username = forms.CharField(
        required=False,
        label="Corporator login ID",
        help_text="Create or update the dedicated corporator username.",
    )
    login_password = forms.CharField(
        required=False,
        label="Set / reset password",
        widget=forms.PasswordInput(render_value=False),
        help_text="Leave blank to keep the current password.",
    )

    class Meta:
        model = Corporator
        fields = (
            "name",
            "area",
            "phone_number",
            "email",
            "latitude",
            "longitude",
            "coverage_radius_m",
            "is_active",
            "notes",
        )
        labels = {
            "name": "Corporator name",
            "area": "Ward / place / area name",
            "latitude": "Assigned area latitude",
            "longitude": "Assigned area longitude",
            "coverage_radius_m": "Coverage radius or assigned area",
            "is_active": "Status active",
        }
        widgets = {
            "notes": forms.Textarea(attrs={"rows": 3, "placeholder": "Optional assigned area notes"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance and getattr(self.instance, "login_user_id", None):
            self.fields["login_username"].initial = self.instance.login_user.username

    def clean(self):
        cleaned_data = super().clean()
        area = cleaned_data.get("area")
        latitude = cleaned_data.get("latitude")
        longitude = cleaned_data.get("longitude")
        has_manual_coordinates = latitude is not None and longitude is not None
        has_partial_coordinates = (latitude is None) != (longitude is None)
        if has_partial_coordinates:
            raise forms.ValidationError("Enter both latitude and longitude, or leave both blank for automatic lookup.")

        should_geocode = (not self.instance.pk or self.changed_data and "area" in self.changed_data) and not has_manual_coordinates
        if should_geocode:
            latitude, longitude = geocode_area(area)
            if latitude is None or longitude is None:
                raise forms.ValidationError(
                    "Could not find coordinates for this ward/place. Enter a more specific area name or add latitude and longitude manually."
                )
            self._geocoded_coordinates = (latitude, longitude)
        elif has_manual_coordinates:
            self._geocoded_coordinates = (latitude, longitude)
        username = str(cleaned_data.get("login_username") or "").strip()
        password = cleaned_data.get("login_password") or ""
        if username:
            existing = get_user_model().objects.filter(username__iexact=username).first()
            if existing and existing != getattr(self.instance, "login_user", None):
                self.add_error("login_username", "This login ID is already used.")
            if not self.instance.pk and not password:
                self.add_error("login_password", "Set a password when creating a corporator login.")
            if password:
                user = getattr(self.instance, "login_user", None) or get_user_model()(username=username)
                try:
                    validate_password(password, user=user)
                except ValidationError as exc:
                    self.add_error("login_password", exc)
        return cleaned_data

    def save(self, commit=True):
        instance = super().save(commit=False)
        instance.authority_type = Corporator.CORPORATOR
        instance.whatsapp_number = instance.phone_number
        latitude, longitude = getattr(self, "_geocoded_coordinates", (None, None))
        if latitude is not None and longitude is not None:
            instance.latitude = latitude
            instance.longitude = longitude
        if commit:
            username = str(self.cleaned_data.get("login_username") or "").strip()
            password = self.cleaned_data.get("login_password") or ""
            if username:
                user = instance.login_user
                if user is None:
                    user = get_user_model()(username=username)
                user.username = username
                user.email = instance.email
                user.is_active = instance.is_active
                if password:
                    user.set_password(password)
                user.save()
                instance.login_user = user
            elif instance.login_user:
                instance.login_user.email = instance.email
                instance.login_user.is_active = instance.is_active
                if password:
                    instance.login_user.set_password(password)
                instance.login_user.save()
            instance.save()
            self.save_m2m()
        return instance
