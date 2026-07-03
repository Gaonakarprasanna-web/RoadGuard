from django.conf import settings


def google_oauth_status(request):
    configured = bool(getattr(settings, "GOOGLE_CLIENT_ID", "") and getattr(settings, "GOOGLE_CLIENT_SECRET", ""))
    if not configured:
        try:
            from allauth.socialaccount.models import SocialApp

            configured = SocialApp.objects.filter(
                provider="google",
                sites__id=settings.SITE_ID,
                client_id__gt="",
                secret__gt="",
            ).exists()
        except Exception:
            configured = False

    current_user_profile = None
    if request.user.is_authenticated:
        try:
            current_user_profile = request.user.profile
        except Exception:
            current_user_profile = None

    return {
        "google_oauth_configured": configured,
        "current_user_profile": current_user_profile,
    }
