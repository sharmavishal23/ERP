"""Who needs a renewal reminder, what it says, and sending it."""
import logging
import re
from datetime import timedelta
from urllib.parse import quote

from django.conf import settings
from django.core.mail import EmailMessage
from django.db import IntegrityError, transaction
from django.utils import timezone
from django.utils.formats import date_format

from .models import Endorsement, Lead, Policy, Reminder

logger = logging.getLogger(__name__)

MILESTONES = (60, 30, 15, 7, 1)  # days before the policy ends
SHORTEST_POLICY = 90  # shorter ones, such as travel, are not renewed


def renewals_due():
    today = timezone.localdate()
    policies = (
        Policy.objects.filter(
            end__range=(today - timedelta(days=30), today + timedelta(days=max(MILESTONES))),
            renewed_by__isnull=True,
        )
        .exclude(endorsements__kind=Endorsement.Kind.CANCEL)
        .select_related("client", "insurer", "seller")
        .prefetch_related("renewal_leads", "reminders")
        .order_by("end")
    )
    rows = []
    for policy in policies:
        leads = list(policy.renewal_leads.all())
        if any(lead.stage == Lead.Stage.LOST for lead in leads):
            continue
        rows.append({"policy": policy, "days": (policy.end - today).days,
                     "lead": leads[0] if leads else None})
    return rows


def email_blocked(policy):
    """Why this client gets no automatic email, or an empty string."""
    if not policy.client.contact_consent:
        return "client has not agreed"
    if not policy.client.email:
        return "no email address"
    if (policy.end - policy.start).days < SHORTEST_POLICY:
        return "short policy"
    return ""


def emails_due():
    """[(policy, milestone)] to send now. A missed milestone is replaced by the next one."""
    due = []
    for row in renewals_due():
        policy, days = row["policy"], row["days"]
        if days < 0 or email_blocked(policy):
            continue
        milestone = min(m for m in MILESTONES if m >= days)
        done = any(
            r.channel == Reminder.Channel.EMAIL and r.days_before == milestone
            and r.status != Reminder.Status.FAILED
            for r in policy.reminders.all()
        )
        if not done:
            due.append((policy, milestone))
    return due


def message(policy):
    days = (policy.end - timezone.localdate()).days
    end = date_format(policy.end, "j F Y")
    if days < 0:
        ending = f"ended on {end}, so you may not be covered now"
    else:
        ending = f"ends on {end}" + {0: " (today)", 1: " (tomorrow)"}.get(days, f" ({days} days left)")
    call = f" or call {settings.BROKERAGE_PHONE}" if settings.BROKERAGE_PHONE else ""
    return (
        f"Dear {policy.client.name},\n\n"
        f"Your {policy.insurer} policy {policy.number} {ending}.\n\n"
        f"To renew it, reply to this message{call}. "
        "If you have already renewed, please ignore this.\n\n"
        f"{settings.BROKERAGE_NAME}"
    )


def _claim(policy, milestone):
    """Reserve this reminder so two runs at the same time cannot both send it."""
    S = Reminder.Status
    try:
        with transaction.atomic():
            return Reminder.objects.create(
                policy=policy, channel=Reminder.Channel.EMAIL, days_before=milestone,
                status=S.SENDING)
    except IntegrityError:
        failed = Reminder.objects.filter(
            policy=policy, channel=Reminder.Channel.EMAIL, days_before=milestone, status=S.FAILED)
        if failed.update(status=S.SENDING, error=""):
            return Reminder.objects.get(
                policy=policy, channel=Reminder.Channel.EMAIL, days_before=milestone)
        return None


def send_email(policy, milestone):
    """True if sent, False if it failed, None if another run already has it."""
    reminder = _claim(policy, milestone)
    if reminder is None:
        return None
    try:
        EmailMessage(
            subject=f"Your policy ends on {date_format(policy.end, 'j F Y')}",
            body=message(policy) + "\n\nTo stop these reminders, reply with STOP.",
            to=[policy.client.email],
        ).send()
    except Exception as error:  # one bad address must not stop the rest
        logger.exception("Reminder failed for policy %s", policy.pk)
        reminder.status, reminder.error = Reminder.Status.FAILED, str(error)[:200]
    else:
        reminder.status = Reminder.Status.SENT
    reminder.save()
    return reminder.status == Reminder.Status.SENT


def whatsapp_number(phone):
    """Digits with country code, or None. Ten-digit numbers are taken as Indian mobiles."""
    digits = re.sub(r"\D", "", phone)
    if phone.strip().startswith("+"):
        return digits if 8 <= len(digits) <= 15 else None
    match = re.fullmatch(r"(?:0|91)?([6-9]\d{9})", digits)
    return f"91{match[1]}" if match else None


def can_whatsapp(policy):
    return policy.client.contact_consent and whatsapp_number(policy.client.phone) is not None


def whatsapp_link(policy):
    return f"https://wa.me/{whatsapp_number(policy.client.phone)}?text={quote(message(policy))}"
