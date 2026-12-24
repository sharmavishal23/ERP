from datetime import timedelta
from decimal import Decimal as D
from io import StringIO

from django.contrib.auth.models import Group, User
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from broker import services
from broker.models import (
    AuditEvent,
    Claim,
    Client,
    CommissionRule,
    Endorsement,
    Insurer,
    Lead,
    Line,
    Payout,
    Policy,
    Quote,
    Seller,
    StatementLine,
)
from broker.templatetags.broker_tags import inr


class Base(TestCase):
    def setUp(self):
        call_command("setup_roles", verbosity=0, stdout=StringIO())
        self.today = timezone.localdate()
        self.sales, self.accounts, self.manager = (
            self.user(n) for n in ("Sales", "Accounts", "Manager"))
        self.insurer = Insurer.objects.create(name="Insurer A")
        self.rule = CommissionRule.objects.create(
            insurer=self.insurer, line=Line.MOTOR, rate=10, effective_from=self.day(-900))
        self.seller = Seller.objects.create(
            code="P1", name="Posp", phone="1", certified_on=self.day(-900), share=60)
        self.buyer = Client.objects.create(name="Buyer", phone="9")

    def user(self, role, name=None):
        user = User.objects.create_user(name or role.lower(), password="x")
        user.groups.add(Group.objects.get(name=role))
        return user

    def day(self, n):
        return self.today + timedelta(days=n)

    def quote(self, premium=10000, valid=30, **lead):
        lead = Lead.objects.create(**{"client": self.buyer, "line": Line.MOTOR, "owner": self.sales,
                                      "seller": self.seller, **lead})
        return Quote.objects.create(lead=lead, insurer=self.insurer, product="Car", sum_insured=500000,
                                    net_premium=premium, gst_rate=18, valid_until=self.day(valid))

    def policy(self, number="A1", start=0, paid=None, quote=None, end=None):
        return services.issue_policy(
            quote or self.quote(), self.sales, number=number,
            premium_paid_on=self.day(min(start, 0) if paid is None else paid),
            start=self.day(start), end=self.day(start + 364 if end is None else end))

    def statement(self, text, ref="S1"):
        return services.import_statement(
            self.insurer, ref, self.today, ("policy_number,amount\n" + text).encode(), self.accounts)


class IssueTests(Base):
    def test_policy_copies_quote_and_rates(self):
        policy = self.policy()
        self.rule.rate = 5
        self.rule.save()
        policy.refresh_from_db()
        self.assertEqual((policy.gst, policy.commission_expected), (D("1800.00"), D("1000.00")))
        self.assertEqual(policy.client.leads.get().stage, Lead.Stage.WON)

    def test_rate_in_force_on_start_date_is_used(self):
        CommissionRule.objects.create(insurer=self.insurer, line=Line.MOTOR, rate=5,
                                      effective_from=self.day(10))
        self.assertEqual(self.policy("A1", start=0).commission_rate, 10)
        self.assertEqual(self.policy("A2", start=10).commission_rate, 5)

    def test_no_cover_before_premium(self):
        with self.assertRaisesMessage(ValidationError, "before the premium"):
            self.policy(start=-1, paid=0)
        self.assertFalse(Policy.objects.exists())

    def test_blocks_expired_quote_duplicate_and_missing_rate(self):
        with self.assertRaisesMessage(ValidationError, "expired"):
            self.policy(quote=self.quote(valid=-1))
        self.policy("A1")
        with self.assertRaisesMessage(ValidationError, "already has"):
            self.policy("a1")
        with self.assertRaisesMessage(ValidationError, "No commission rate"):
            self.policy("A3", quote=self.quote(line=Line.MARINE))

    def test_uncertified_posp_cannot_sell(self):
        self.seller.certified_on = None
        self.seller.save()
        with self.assertRaisesMessage(ValidationError, "exam"):
            self.policy()


class CommissionTests(Base):
    def test_results(self):
        for n in ("A1", "A2", "A3"):
            self.policy(n)
        s = self.statement('A1,1000\nA2,"900"\nA3,"1,200.00"\nZZ,50\nA1,-1000\n')
        self.assertEqual([line.result for line in s.lines.all()],
                         ["matched", "short", "excess", "unknown", "clawback"])

    def test_statement_uploaded_once_and_bad_rows_reject_file(self):
        self.policy()
        self.statement("A1,1000")
        with self.assertRaisesMessage(ValidationError, "already been uploaded"):
            self.statement("A1,1000", ref="s1")
        for bad in ("abc", "NaN", "0", "1.234", "", "1e500"):
            with self.subTest(bad), self.assertRaises(ValidationError):
                self.statement(f"A1,5\nA1,{bad}", ref="S2")
        self.assertEqual(StatementLine.objects.count(), 1)

    def test_rematch_after_policy_is_recorded(self):
        s = self.statement("A9,1000")
        policy = self.policy("A9")
        self.assertEqual(services.rematch(s, self.accounts), 1)
        self.assertEqual(policy.commission_gap, 0)
        self.assertEqual(services.rematch(s, self.accounts), 0)

    def test_cancellation_reduces_commission(self):
        policy = self.policy()
        Endorsement.objects.create(policy=policy, kind="cancel", effective_on=self.today,
                                   description="Sold car", premium_change=-6000, recorded_by=self.sales)
        self.assertEqual(policy.commission_expected, D("400.00"))
        self.assertEqual(policy.status, "Cancelled")


class PayoutTests(Base):
    def test_only_received_commission_is_payable_and_only_once(self):
        self.policy()
        self.assertEqual(self.seller.payable, 0)
        self.statement("A1,500")
        self.assertEqual(services.create_payout(self.seller, self.accounts).amount, D("300.00"))
        with self.assertRaises(ValidationError):
            services.create_payout(self.seller, self.accounts)
        self.statement("A1,500", ref="S2")
        self.assertEqual(self.seller.payable, D("300.00"))

    def test_excess_is_held_back_and_clawback_is_recovered(self):
        self.policy("A1")
        self.policy("A2")
        self.statement("A1,1500")
        self.assertEqual(services.create_payout(self.seller, self.accounts).amount, D("600.00"))
        self.statement("A1,-1500\nA2,1000", ref="S2")
        self.assertEqual(self.seller.payable, 0)

    def test_rejected_payout_becomes_payable_again(self):
        self.policy()
        self.statement("A1,1000")
        payout = services.create_payout(self.seller, self.accounts)
        services.decide_payout(payout, self.manager, approve=False)
        self.assertEqual(self.seller.payable, D("600.00"))

    def test_approval_rules(self):
        self.policy("A1")
        self.statement("A1,1000")
        own = services.create_payout(self.seller, self.manager)
        for user in (self.manager, self.accounts):
            with self.assertRaises(PermissionDenied):
                services.decide_payout(own, user, approve=True)
        second = self.user("Manager", "manager2")
        with self.assertRaises(ValidationError):
            services.mark_paid(own, self.accounts, "UTR1")
        services.decide_payout(own, second, approve=True)
        services.mark_paid(own, self.accounts, "UTR1")
        own.refresh_from_db()
        self.assertEqual(own.status, Payout.Status.PAID)

    def test_limit(self):
        self.policy("A1", quote=self.quote(premium=1000000))
        self.statement("A1,100000")
        payout = services.create_payout(self.seller, self.accounts)  # 60,000 > 50,000 limit
        with self.assertRaises(PermissionDenied):
            services.decide_payout(payout, self.manager, approve=True)
        services.decide_payout(payout, User.objects.create_superuser("root"), approve=True)


class ClaimTests(Base):
    def test_deadlines_move_with_the_claim(self):
        now = timezone.now()
        claim = Claim(policy=self.policy(start=-30), loss_date=self.day(-3), description="x",
                      reported_at=now - timedelta(hours=25))
        self.assertEqual((claim.deadline[0], claim.overdue), ("Appoint surveyor", True))
        claim.surveyor_appointed_at = now
        self.assertEqual(claim.deadline, ("Survey report", now + timedelta(days=15)))
        claim.survey_report_on = self.today
        self.assertEqual(timezone.localdate(claim.deadline[1]), self.day(7))
        claim.stage = Claim.Stage.SETTLED
        self.assertIsNone(claim.deadline)

    def test_loss_must_be_in_cover(self):
        policy = self.policy(start=-30)
        with self.assertRaisesMessage(ValidationError, "not in force"):
            Claim(policy=policy, loss_date=self.day(-31), description="x").full_clean()


class PageTests(Base):
    def test_sales_cannot_open_finance_pages(self):
        self.client.force_login(self.sales)
        for name in ("commission", "statement_new", "sellers", "seller_new", "history"):
            self.assertEqual(self.client.get(reverse(name)).status_code, 403, name)
        self.assertEqual(self.client.post(
            reverse("payout_action", args=["create", self.seller.pk])).status_code, 403)

    def test_manager_sets_rates_but_not_approval_limits(self):
        self.manager.is_staff = True
        self.manager.save()
        self.client.force_login(self.manager)
        self.assertEqual(self.client.get("/admin/broker/commissionrule/add/").status_code, 200)
        self.assertEqual(self.client.get("/admin/broker/approvallimit/").status_code, 403)

    def test_login_required(self):
        self.assertRedirects(self.client.get("/"), "/accounts/login/?next=/")

    def test_full_journey_through_the_screens(self):
        c = self.client
        c.force_login(self.manager)
        c.post("/clients/new/", {"kind": "person", "name": "Nila", "phone": "12"})
        client = Client.objects.get(name="Nila")
        c.post("/leads/new/", {"client": client.pk, "line": "motor", "seller": self.seller.pk})
        lead = Lead.objects.get(client=client)
        c.post(f"/leads/{lead.pk}/", {
            "insurer": self.insurer.pk, "product": "Car", "sum_insured": 1, "net_premium": 10000,
            "gst_rate": 18, "valid_until": self.day(5)})
        r = c.post(f"/quotes/{lead.quotes.get().pk}/issue/", {
            "number": "N1", "premium_paid_on": self.day(-1), "start": self.today, "end": self.day(20)})
        policy = Policy.objects.get(number="N1")
        self.assertRedirects(r, f"/policies/{policy.pk}/")
        self.assertContains(c.get("/renewals/"), "N1")
        c.post(f"/policies/{policy.pk}/renew/")
        c.post(f"/policies/{policy.pk}/renew/")
        renewal = policy.renewal_leads.get()
        new = services.issue_policy(self.quote_for(renewal), self.sales, number="N2",
                                    premium_paid_on=self.today, start=self.day(21), end=self.day(385))
        self.assertEqual(new.renewed_from, policy)
        self.assertNotContains(c.get("/renewals/"), "N1")
        r = c.post(f"/policies/{policy.pk}/claim/", {
            "loss_date": self.today, "reported_at": timezone.localtime().strftime("%Y-%m-%dT%H:%M"),
            "mode": "standard", "description": "Dent"})
        claim = Claim.objects.get()
        r = c.post(f"/claims/{claim.pk}/", {"stage": "settled"})
        self.assertContains(r, "Enter the settled amount")
        c.post(f"/claims/{claim.pk}/", {"stage": "settled", "settled_amount": 100})
        claim.refresh_from_db()
        self.assertEqual(claim.stage, "settled")
        r = c.post("/commission/upload/", {
            "insurer": self.insurer.pk, "reference": "R", "received_on": self.today,
            "file": SimpleUploadedFile("s.csv", b"policy_number,amount\nN1,1000\n")}, follow=True)
        self.assertContains(r, "Matched")
        c.post(f"/payouts/create/{self.seller.pk}/")
        self.assertContains(c.get("/posp/"), "Needs another approver")
        c.post(f"/policies/{policy.pk}/change/", {
            "kind": "cancel", "effective_on": self.today, "description": "Sold", "premium_change": -5000})
        self.assertEqual(policy.status, "Cancelled")
        # A claim stays editable after a later cancellation.
        self.assertEqual(c.post(f"/claims/{claim.pk}/", {"stage": "settled", "settled_amount": 90}).status_code, 302)
        for url in ("/", "/clients/", f"/clients/{client.pk}/", "/leads/?stage=all", "/policies/",
                    f"/policies/{policy.pk}/", "/claims/", "/commission/", "/history/"):
            self.assertEqual(c.get(url).status_code, 200, url)
        self.assertGreater(AuditEvent.objects.count(), 8)

    def quote_for(self, lead):
        return Quote.objects.create(lead=lead, insurer=self.insurer, product="Car", sum_insured=1,
                                    net_premium=1, gst_rate=0, valid_until=self.day(9))

    @override_settings(DEBUG=True)
    def test_indian_number_format(self):
        self.assertEqual([inr(D("1234567.5")), inr(-1000), inr(0)], ["₹12,34,567.50", "−₹1,000", "₹0"])
