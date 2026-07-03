from allauth.core.exceptions import ImmediateHttpResponse
from allauth.socialaccount.adapter import DefaultSocialAccountAdapter
from django.contrib import messages
from django.shortcuts import redirect

from .models import UserProfile


class RoadGuardSocialAccountAdapter(DefaultSocialAccountAdapter):
    def populate_user(self, request, sociallogin, data):
        user = super().populate_user(request, sociallogin, data)
        name = data.get("name") or ""
        if name and not (user.first_name or user.last_name):
            first_name, _, last_name = name.partition(" ")
            user.first_name = first_name
            user.last_name = last_name
        return user

    def pre_social_login(self, request, sociallogin):
        user = sociallogin.user
        email = (getattr(user, "email", "") or "").strip()
        if not email:
            return

        existing_user = sociallogin.account.user if sociallogin.is_existing else None
        if existing_user is None:
            existing_user = user.__class__.objects.filter(email__iexact=email).first()
        if not existing_user:
            return

        profile, _ = UserProfile.objects.get_or_create(user=existing_user)
        if profile.is_banned or profile.is_suspended:
            messages.error(request, "Google login failed because this RoadGuard account is not active.")
            raise ImmediateHttpResponse(redirect("login"))

    def save_user(self, request, sociallogin, form=None):
        user = super().save_user(request, sociallogin, form)
        self._sync_google_profile(user, sociallogin)
        return user

    def on_authentication_error(self, request, provider, error=None, exception=None, extra_context=None):
        messages.error(request, "Google login failed. Please try again or use your RoadGuard password.")
        return super().on_authentication_error(request, provider, error, exception, extra_context)

    def _sync_google_profile(self, user, sociallogin):
        extra_data = sociallogin.account.extra_data or {}
        email = extra_data.get("email") or user.email
        name = extra_data.get("name") or f"{user.first_name} {user.last_name}".strip()
        picture = extra_data.get("picture", "")

        update_fields = []
        if email and user.email != email:
            user.email = email
            update_fields.append("email")
        if name and not (user.first_name or user.last_name):
            first_name, _, last_name = name.partition(" ")
            user.first_name = first_name
            user.last_name = last_name
            update_fields.extend(["first_name", "last_name"])
        if update_fields:
            user.save(update_fields=update_fields)

        profile, _ = UserProfile.objects.get_or_create(user=user)
        profile_updates = []
        if name and not profile.full_name:
            profile.full_name = name
            profile_updates.append("full_name")
        if picture:
            profile.google_photo_url = picture
            profile_updates.append("google_photo_url")
        if profile_updates:
            profile_updates.append("updated_at")
            profile.save(update_fields=profile_updates)
