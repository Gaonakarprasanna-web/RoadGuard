import os

from django.conf import settings
from django.core.mail import send_mail
from django.core.management.base import BaseCommand
from django.utils import dateparse, timezone

from anomalies.services import daily_report_context, render_daily_report_text


class Command(BaseCommand):
    help = "Send the scheduled RoadGuard daily anomaly report by email."

    def add_arguments(self, parser):
        parser.add_argument("--date", help="Report date in YYYY-MM-DD format. Defaults to today.")
        parser.add_argument("--dry-run", action="store_true", help="Print the report without sending email.")

    def handle(self, *args, **options):
        target_date = dateparse.parse_date(options.get("date") or "") or timezone.localdate()
        context = daily_report_context(target_date)
        report = render_daily_report_text(context)

        if options["dry_run"]:
            self.stdout.write(report)
            return

        recipients = [
            email.strip()
            for email in os.environ.get("ROADGUARD_DAILY_REPORT_EMAILS", os.environ.get("ROADGUARD_ALERT_EMAILS", "")).split(",")
            if email.strip()
        ]
        if not recipients:
            self.stdout.write(self.style.WARNING("No ROADGUARD_DAILY_REPORT_EMAILS recipients configured."))
            self.stdout.write(report)
            return

        send_mail(
            subject=f"RoadGuard daily report - {target_date}",
            message=report,
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=recipients,
            fail_silently=False,
        )
        self.stdout.write(self.style.SUCCESS(f"Daily report sent to {len(recipients)} recipient(s)."))
