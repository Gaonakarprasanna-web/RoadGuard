import os

from django.conf import settings
from django.contrib.sites.models import Site
from django.core.management.base import BaseCommand, CommandError

from allauth.socialaccount.models import SocialApp


class Command(BaseCommand):
    help = "Create or update the RoadGuard Google OAuth SocialApp from environment variables."

    def add_arguments(self, parser):
        parser.add_argument("--domain", default=os.environ.get("ROADGUARD_SITE_DOMAIN", "127.0.0.1:8000"))
        parser.add_argument("--site-name", default=os.environ.get("ROADGUARD_SITE_NAME", "RoadGuard"))

    def handle(self, *args, **options):
        client_id = os.environ.get("GOOGLE_CLIENT_ID") or os.environ.get("GOOGLE_OAUTH_CLIENT_ID")
        client_secret = os.environ.get("GOOGLE_CLIENT_SECRET") or os.environ.get("GOOGLE_OAUTH_CLIENT_SECRET")

        if not client_id or not client_secret:
            raise CommandError(
                "Set GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET before running this command."
            )

        site, _created = Site.objects.update_or_create(
            id=settings.SITE_ID,
            defaults={"domain": options["domain"], "name": options["site_name"]},
        )
        app, _created = SocialApp.objects.update_or_create(
            provider="google",
            name="RoadGuard Google OAuth",
            defaults={
                "client_id": client_id,
                "secret": client_secret,
                "key": "",
                "provider_id": "",
                "settings": {},
            },
        )
        app.sites.set([site])

        self.stdout.write(self.style.SUCCESS("Google OAuth SocialApp configured."))
        self.stdout.write(f"Site: {site.domain} ({site.name})")
        self.stdout.write(f"Client ID: {client_id}")
        self.stdout.write(
            "Authorized redirect URI: "
            f"http://{site.domain}/accounts/google/login/callback/"
        )
