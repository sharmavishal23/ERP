from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.contrib.auth.models import Group, User
from django.core.files.base import ContentFile
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone
from django.utils.crypto import get_random_string

from broker import documents, groups, services
from broker.models import (
    CashEntry,
    Claim,
    Client,
    CommissionRule,
    Insurer,
    Lead,
    Line,
    Policy,
    Quote,
    Seller,
)

READABLE = "abcdefghjkmnpqrstuvwxyz23456789"  # no look-alikes such as l and 1


class Command(BaseCommand):
    help = "Fill an empty development or demo database with invented data."

    @transaction.atomic
    def handle(self, *args, **options):
        if not settings.SAMPLE:
            raise CommandError("Demo data only loads with DJANGO_DEBUG=1 or DJANGO_DEMO=1.")
        if Client.objects.exists() or User.objects.exists():
            raise CommandError("The database already has data.")
        # The simple password is published in the README, so a public demo gets a random one.
        password = "demo-pass-1" if settings.DEBUG else get_random_string(14, READABLE)
        call_command("setup_roles", stdout=self.stdout)
        User.objects.create_superuser("admin", password=password)
        for name in ("Sales", "Accounts", "Manager"):
            user = User.objects.create_user(name.lower(), password=password,
                                            is_staff=name == "Manager")
            user.groups.add(Group.objects.get(name=name))
        sales = User.objects.get(username="sales")
        accounts = User.objects.get(username="accounts")

        now, today = timezone.now(), timezone.localdate()
        day = lambda n: today + timedelta(days=n)
        insurers = [Insurer.objects.create(name=n) for n in
                    ("Demo General", "Example Assurance", "Sample Health")]
        for insurer in insurers:
            for line, rate in ((Line.MOTOR, 15), (Line.HEALTH, 15), (Line.GROUP_HEALTH, 7),
                               (Line.PROPERTY, 12)):
                CommissionRule.objects.create(insurer=insurer, line=line, rate=rate,
                                              effective_from=day(-800))
        asha = Seller.objects.create(code="P001", name="Demo POSP One", phone="0000000001",
                                     certified_on=day(-500), share=60)
        Seller.objects.create(code="P002", name="Demo POSP Two", phone="0000000002", share=55)

        def policy(name, kind, line, insurer, number, si, premium, start, seller=None):
            client = Client.objects.create(name=name, kind=kind, phone="00000 00000",
                                           city="Pune", contact_consent=kind == "company" or line == Line.MOTOR,
                                           email=f"client{number[-4:]}@example.com")
            lead = Lead.objects.create(client=client, line=line, owner=sales, seller=seller)
            quote = Quote.objects.create(lead=lead, insurer=insurer, product="Standard cover",
                                         sum_insured=si, net_premium=premium,
                                         gst_rate=0 if line == Line.HEALTH else 18,
                                         valid_until=day(start + 5))
            return services.issue_policy(quote, sales, number=number, premium_paid_on=day(start),
                                         start=day(start), end=day(start + 364))

        car = policy("Ravi (demo)", "person", Line.MOTOR, insurers[0], "DG/M/1001", 850000, 18400, -340, asha)
        health = policy("Meena (demo)", "person", Line.HEALTH, insurers[2], "SH/H/2044", 1000000, 21500, -200, asha)
        policy("Demo Textiles", "company", Line.PROPERTY, insurers[1], "EA/F/0310", 25000000, 64000, -361)
        group = policy("Demo Software", "company", Line.GROUP_HEALTH, insurers[2], "SH/G/0099", 50000000, 480000, -30)

        Claim.objects.create(policy=car, insurer_ref="CLM-501", loss_date=day(-3),
                             reported_at=now - timedelta(days=2), estimate=42000,
                             description="Front bumper and headlamp damage.",
                             documents_pending="Driving licence copy")
        Claim.objects.create(policy=health, insurer_ref="CLM-502", loss_date=day(-20),
                             reported_at=now - timedelta(days=12), estimate=68000,
                             documents_submitted_on=day(-10), stage=Claim.Stage.SURVEY,
                             description="Three-day hospital stay, bills submitted.")
        services.import_statement(
            insurers[0], "DG-DEMO-1", today, b"policy_number,amount\nDG/M/1001,2760\nDG/M/7777,900\n", accounts)
        services.import_statement(
            insurers[2], "SH-DEMO-1", today, b"policy_number,amount\nSH/H/2044,3000\n", accounts)
        services.create_payout(asha, accounts)

        def changes(*rows):
            text = "action,employee_id,name,relation,date_of_birth,effective_on\n" + "\n".join(rows)
            return groups.upload_changes(group, text.encode(), sales)

        opening = changes(*(
            f"add,E{n:03},Demo {who} {n},{relation},{born},{group.start}"
            for n in range(1, 13)
            for who, relation, born in (("Employee", "self", "1988-04-12"),
                                        ("Spouse", "spouse", "1990-09-03"))))
        groups.mark_sent(opening, sales)
        groups.confirm(opening, sales, insurer_ref="DEMO-0", premium_change=Decimal(0),
                       gst_rate=Decimal(18))
        CashEntry.objects.create(policy=group, kind="deposit", on=group.start, amount=40000,
                                 reference="DEMO-UTR-1", recorded_by=accounts)
        first = changes(f"add,E013,Demo Joiner,self,1995-01-20,{day(-10)}")
        groups.mark_sent(first, sales)
        groups.confirm(first, sales, insurer_ref="DEMO-1", premium_change=Decimal(18500),
                       gst_rate=Decimal(18))
        Policy.objects.filter(pk=group.pk).update(cd_alert_below=25000)
        groups.mark_sent(changes(f"add,E014,Demo New Hire,self,1998-06-11,{day(0)}",
                                 f"remove,E004,Demo Employee 4,self,,{day(6)}"), sales)

        client = Client.objects.create(name="Kiran (demo)", phone="00000 00000", city="Nagpur")
        lead = Lead.objects.create(client=client, line=Line.MOTOR, owner=sales, follow_up_on=today,
                                   stage=Lead.Stage.QUOTED, details="New hatchback, private use.")
        for insurer, premium, note in ((insurers[0], 16200, "Zero depreciation included"),
                                       (insurers[1], 14900, "No zero depreciation")):
            Quote.objects.create(lead=lead, insurer=insurer, product="Private car package",
                                 sum_insured=720000, net_premium=premium, gst_rate=18,
                                 valid_until=day(10), notes=note)
        documents.save("claim", Claim.objects.get(insurer_ref="CLM-501"), "claim_form", [
            (ContentFile(b"%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n"
                         b"2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n"
                         b"3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 300 200]>>endobj\n"
                         b"trailer<</Root 1 0 R>>\n%%EOF", "demo-claim-form.pdf"), "application/pdf"),
        ], sales)
        self.stdout.write(f"Demo users: admin, sales, accounts, manager. Password: {password}")
