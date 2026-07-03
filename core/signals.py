from allauth.socialaccount.signals import social_account_added, social_account_updated
from django.dispatch import receiver

from .models import UserProfile


def sync_google_photo(sociallogin):
    account = sociallogin.account
    if account.provider != "google":
        return

    picture = (account.extra_data or {}).get("picture")
    if not picture:
        return

    profile, _ = UserProfile.objects.get_or_create(user=account.user)
    if profile.google_photo_url != picture:
        profile.google_photo_url = picture
        profile.save(update_fields=["google_photo_url", "updated_at"])


@receiver(social_account_added)
def save_google_photo_on_account_added(request, sociallogin, **kwargs):
    sync_google_photo(sociallogin)


@receiver(social_account_updated)
def save_google_photo_on_account_updated(request, sociallogin, **kwargs):
    sync_google_photo(sociallogin)
