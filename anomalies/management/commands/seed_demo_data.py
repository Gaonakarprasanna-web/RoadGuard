from django.core.management.base import BaseCommand

from anomalies.utils import seed_demo_anomalies


class Command(BaseCommand):
    help = "Populate the database with demo anomalies and refresh daily stats."

    def handle(self, *args, **options):
        seed_demo_anomalies()
        self.stdout.write(self.style.SUCCESS("Demo data populated."))
