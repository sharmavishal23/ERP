from io import StringIO
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

from django.core import mail
from django.core.management import CommandError, call_command
from django.test import override_settings

from broker import reminders
from broker.models import Endorsement, Lead, Policy, Reminder

from .test_broker import Base


@override_settings(BROKERAGE_NAME="Test Brokers", BROKERAGE_PHONE="020 1", DEFAULT_FROM_EMAIL="a@b.c")
class ReminderTests(Base):
    def setUp(self):
        super().setUp()
        self.buyer.email, self.buyer.phone = "buyer@example.com", "98765 43210"
        self.buyer.contact_consent = True
        self.buyer.save()

    def ending(self, days, number="R1"):
        return self.policy(number, start=days - 364)

    def left(self, policy, days):
        """Move the policy so it ends this many days from now."""
        Policy.objects.filter(pk=policy.pk).update(start=self.day(days - 364), end=self.day(days))

    def run_job(self, **options):
        out = StringIO()
        call_command("send_renewal_reminders", stdout=out, **options)
        return out.getvalue()

    def test_each_milestone_is_sent_once(self):
        policy = self.ending(61)
        sent = []
        for days in range(61, -3, -1):
            self.left(policy, days)
            before = len(mail.outbox)
            self.run_job()
            self.run_job()
            if len(mail.outbox) > before:
                sent.append(days)
                self.assertEqual(len(mail.outbox), before + 1)
        self.assertEqual(sent, [60, 30, 15, 7, 1])

    def test_missed_days_send_only_the_latest(self):
        self.ending(5)
        self.run_job()
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(Reminder.objects.get().days_before, 7)
        body = mail.outbox[0].body
        for text in ("Buyer", "R1", "5 days left", "020 1", "Test Brokers", "STOP"):
            self.assertIn(text, body)

    def test_who_is_not_emailed(self):
        policy = self.ending(10)
        for field, value in (("contact_consent", False), ("email", "")):
            old = getattr(self.buyer, field)
            setattr(self.buyer, field, value)
            self.buyer.save()
            self.assertEqual(reminders.emails_due(), [], field)
            setattr(self.buyer, field, old)
            self.buyer.save()
        self.assertEqual(len(reminders.emails_due()), 1)
        lead = Lead.objects.create(client=self.buyer, line=policy.line, owner=self.sales,
                                   renewal_of=policy, stage="lost")
        self.assertEqual(reminders.emails_due(), [])
        lead.delete()
        new = self.policy("R2")
        Policy.objects.filter(pk=new.pk).update(renewed_from=policy)
        self.assertEqual(reminders.emails_due(), [])
        Policy.objects.filter(pk=new.pk).update(renewed_from=None)
        Endorsement.objects.create(policy=policy, kind="cancel", effective_on=self.today,
                                   description="x", recorded_by=self.sales)
        self.assertEqual(reminders.emails_due(), [])
        self.policy("SHORT", start=0, end=20)
        self.assertEqual(reminders.emails_due(), [])

    def test_failure_is_recorded_retried_and_does_not_stop_others(self):
        self.ending(3, "R1")
        self.ending(4, "R2")
        real = mail.EmailMessage.send

        def send(message, *args, **kwargs):
            if "R1" in message.body:
                raise OSError("mailbox unavailable")
            return real(message, *args, **kwargs)

        with (patch.object(mail.EmailMessage, "send", send), self.assertRaises(CommandError),
              self.assertLogs("broker.reminders", "ERROR")):
            self.run_job()
        self.assertEqual(len(mail.outbox), 1)
        self.client.force_login(self.sales)
        self.assertContains(self.client.get("/renewals/"), "Email failed")
        self.assertIn("1 sent, 0 failed", self.run_job())
        self.assertEqual(set(Reminder.objects.values_list("status", flat=True)), {"sent"})

    def test_two_runs_at_once_send_one_email(self):
        policy = self.ending(3)
        due = reminders.emails_due()
        self.assertTrue(reminders.send_email(*due[0]))
        self.assertIsNone(reminders.send_email(*due[0]))
        self.assertEqual((len(mail.outbox), policy.reminders.count()), (1, 1))

    def test_dry_run_and_missing_settings(self):
        self.ending(3)
        self.assertIn("1 would be sent", self.run_job(dry_run=True))
        with override_settings(BROKERAGE_NAME=""), self.assertRaisesMessage(CommandError, "BROKERAGE_NAME"):
            self.run_job()
        self.assertEqual((len(mail.outbox), Reminder.objects.count()), (0, 0))

    def test_whatsapp(self):
        policy = self.ending(3)
        self.client.force_login(self.sales)
        self.assertContains(self.client.get("/renewals/"), "WhatsApp")
        url = urlparse(self.client.post(f"/policies/{policy.pk}/whatsapp/")["Location"])
        self.assertEqual((url.netloc, url.path), ("wa.me", "/919876543210"))
        self.assertIn("R1", parse_qs(url.query)["text"][0])
        self.assertContains(self.client.get(f"/policies/{policy.pk}/"), "opened by staff")
        self.buyer.contact_consent = False
        self.buyer.save()
        self.assertRedirects(self.client.post(f"/policies/{policy.pk}/whatsapp/"), "/renewals/")
        self.assertEqual(Reminder.objects.count(), 1)

    def test_phone_numbers(self):
        for phone, expected in (("98765-43210", "919876543210"), ("09876543210", "919876543210"),
                                ("+91 98765 43210", "919876543210"), ("+44 7700 900123", "447700900123"),
                                ("020 2345678", None), ("12345", None), ("", None)):
            self.assertEqual(reminders.whatsapp_number(phone), expected, phone)
