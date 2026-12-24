from django.contrib.auth.models import Group, Permission
from django.core.management.base import BaseCommand

from broker.models import ApprovalLimit


class Command(BaseCommand):
    help = "Create the Sales, Accounts and Manager roles and a starting approval limit."

    def handle(self, *args, **options):
        for name in ("Sales", "Accounts", "Manager"):
            Group.objects.get_or_create(name=name)
        # Managers maintain insurers and rates, but not approval limits: only an admin sets those.
        Group.objects.get(name="Manager").permissions.add(
            *Permission.objects.filter(
                content_type__app_label="broker",
                content_type__model__in=["insurer", "commissionrule"],
            )
        )
        ApprovalLimit.objects.get_or_create(
            role=Group.objects.get(name="Manager"), defaults={"max_payout": 50000}
        )
        self.stdout.write("Roles ready. Change limits under Settings.")
