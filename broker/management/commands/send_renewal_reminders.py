from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from broker import reminders


class Command(BaseCommand):
    help = "Email clients whose policies end soon. Run once a day."

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true", help="List them without sending.")

    def handle(self, *args, dry_run, **options):
        due = reminders.emails_due()
        if dry_run:
            for policy, milestone in due:
                self.stdout.write(f"{milestone}-day reminder: {policy} to {policy.client.email}")
            self.stdout.write(f"{len(due)} would be sent.")
            return
        needed = ["BROKERAGE_NAME", "DEFAULT_FROM_EMAIL"]
        if "smtp" in settings.EMAIL_BACKEND:
            needed.append("EMAIL_HOST")
        missing = [name for name in needed if not getattr(settings, name)]
        if missing:
            raise CommandError(f"Set these first (see README): {', '.join(missing)}")
        results = [reminders.send_email(policy, milestone) for policy, milestone in due]
        self.stdout.write(f"{results.count(True)} sent, {results.count(False)} failed.")
        if False in results:
            raise CommandError("Some reminders failed. They are marked on the Renewals page and "
                               "will be retried on the next run.")
