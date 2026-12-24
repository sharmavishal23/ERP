"""Business actions that touch several records. Each one is all-or-nothing."""
import csv
import io
from decimal import Decimal, InvalidOperation

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from .models import (
    ApprovalLimit,
    AuditEvent,
    CommissionRule,
    Lead,
    Payout,
    PayoutLine,
    Policy,
    Seller,
    Statement,
    StatementLine,
)

FINANCE_ROLES = ("Accounts", "Manager")


def audit(user, action, subject, details=""):
    AuditEvent.objects.create(
        user=user, action=action, subject=str(subject)[:200], details=str(details)[:500]
    )


def is_finance(user):
    return user.is_superuser or user.groups.filter(name__in=FINANCE_ROLES).exists()


def is_manager(user):
    return user.is_superuser or user.groups.filter(name="Manager").exists()


def approval_limit(user):
    """Largest payout this user may approve; None means unlimited."""
    if user.is_superuser:
        return None
    limits = ApprovalLimit.objects.filter(role__user=user).values_list("max_payout", flat=True)
    return max(limits, default=Decimal(0))


@transaction.atomic
def issue_policy(quote, user, *, number, premium_paid_on, start, end):
    lead = Lead.objects.select_for_update().get(pk=quote.lead_id)
    if not lead.is_open:
        raise ValidationError("This lead is already closed.")
    if quote.valid_until < premium_paid_on:
        raise ValidationError("This quote had expired when the premium was paid. Get a fresh quote.")
    if premium_paid_on > timezone.localdate():
        raise ValidationError("The premium payment date is in the future.")
    if start < premium_paid_on:
        raise ValidationError("Cover cannot start before the premium is paid.")
    if end <= start:
        raise ValidationError("The end date must be after the start date.")
    if Policy.objects.filter(insurer=quote.insurer, number__iexact=number).exists():
        raise ValidationError("This insurer already has a policy with that number.")
    if lead.seller and not lead.seller.can_sell:
        raise ValidationError("The POSP on this lead is inactive or has not passed the exam.")
    if lead.renewal_of and Policy.objects.filter(renewed_from=lead.renewal_of).exists():
        raise ValidationError("The old policy has already been renewed.")
    rate = CommissionRule.rate_for(quote.insurer, lead.line, start)
    if rate is None:
        raise ValidationError(
            f"No commission rate is set for {quote.insurer} – {lead.get_line_display()}. "
            "Ask a manager to add it under Settings."
        )
    policy = Policy.objects.create(
        number=number, client=lead.client, insurer=quote.insurer, line=lead.line,
        product=quote.product, seller=lead.seller, sum_insured=quote.sum_insured,
        net_premium=quote.net_premium, gst=quote.gst, premium_paid_on=premium_paid_on,
        start=start, end=end, commission_rate=rate,
        seller_share=lead.seller.share if lead.seller else 0, renewed_from=lead.renewal_of,
    )
    lead.stage = Lead.Stage.WON
    lead.save(update_fields=["stage"])
    audit(user, "Policy recorded", policy, f"Premium {policy.net_premium}, commission {rate}%")
    return policy


def parse_statement(raw):
    """CSV bytes -> [(policy_number, amount)]. Reports every bad row, not just the first."""
    try:
        reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig")))
        reader.fieldnames = [(n or "").strip().lower() for n in reader.fieldnames or []]
        if not {"policy_number", "amount"} <= set(reader.fieldnames):
            raise ValidationError("The file needs two columns: policy_number and amount.")
        rows, errors = [], []
        for row in reader:
            number = (row["policy_number"] or "").strip()
            text = (row["amount"] or "").strip().replace(",", "")
            if not number and not text:
                continue
            try:
                amount = Decimal(text)
                valid = amount.is_finite() and amount and abs(amount) < Decimal(10) ** 12
                valid = valid and amount == amount.quantize(Decimal("0.01"))
            except InvalidOperation:
                valid = False
            if not number:
                errors.append(f"Row {reader.line_num}: policy number is missing.")
            elif len(number) > 60:
                errors.append(f"Row {reader.line_num}: policy number is too long.")
            elif not valid:
                errors.append(f"Row {reader.line_num}: “{text[:30]}” is not a valid amount.")
            else:
                rows.append((number, amount))
    except (UnicodeDecodeError, csv.Error):
        raise ValidationError("This is not a readable CSV file.")
    if errors:
        raise ValidationError(errors[:20])
    if not rows:
        raise ValidationError("The file has no rows.")
    return rows


def _post_line(line):
    policy = Policy.objects.filter(
        insurer=line.statement.insurer, number__iexact=line.policy_number
    ).first()
    R = StatementLine.Result
    line.policy = policy
    line.result = R.UNKNOWN
    line.save()
    if policy:
        gap = policy.commission_gap  # already includes this line
        if line.amount < 0:
            line.result = R.CLAWBACK
        else:
            line.result = R.MATCHED if gap == 0 else R.SHORT if gap > 0 else R.EXCESS
        line.save(update_fields=["result"])


@transaction.atomic
def import_statement(insurer, reference, received_on, raw, user):
    rows = parse_statement(raw)
    if Statement.objects.filter(insurer=insurer, reference__iexact=reference).exists():
        raise ValidationError("This statement has already been uploaded.")
    statement = Statement.objects.create(
        insurer=insurer, reference=reference, received_on=received_on, uploaded_by=user
    )
    for number, amount in rows:
        _post_line(StatementLine(statement=statement, policy_number=number, amount=amount))
    audit(user, "Statement uploaded", statement, f"{len(rows)} rows, total {statement.total}")
    return statement


@transaction.atomic
def rematch(statement, user):
    """Retry rows whose policy was not in the system when the file was uploaded."""
    lines = statement.lines.select_for_update().filter(result=StatementLine.Result.UNKNOWN)
    found = 0
    for line in lines:
        _post_line(line)
        found += line.policy_id is not None
    audit(user, "Statement re-matched", statement, f"{found} more rows matched")
    return found


@transaction.atomic
def create_payout(seller, user):
    seller = Seller.objects.select_for_update().get(pk=seller.pk)
    lines = seller.payable_lines()
    total = sum(amount for _, amount in lines)
    if total <= 0:
        raise ValidationError("There is nothing to pay this POSP yet.")
    payout = Payout.objects.create(seller=seller, amount=total, created_by=user)
    PayoutLine.objects.bulk_create(
        PayoutLine(payout=payout, policy=policy, amount=amount) for policy, amount in lines
    )
    audit(user, "Payout requested", seller, total)
    return payout


def can_approve(payout, user):
    limit = approval_limit(user)
    return payout.created_by_id != user.pk and (limit is None or payout.amount <= limit)


@transaction.atomic
def decide_payout(payout, user, approve):
    payout = Payout.objects.select_for_update().get(pk=payout.pk)
    if payout.status != Payout.Status.PENDING:
        raise ValidationError("This payout has already been decided.")
    if not can_approve(payout, user):
        raise PermissionDenied("You cannot approve this payout.")
    payout.status = Payout.Status.APPROVED if approve else Payout.Status.REJECTED
    payout.decided_by, payout.decided_at = user, timezone.now()
    payout.save()
    audit(user, f"Payout {payout.get_status_display().lower()}", payout.seller, payout.amount)


@transaction.atomic
def mark_paid(payout, user, bank_reference):
    payout = Payout.objects.select_for_update().get(pk=payout.pk)
    if payout.status != Payout.Status.APPROVED:
        raise ValidationError("Only an approved payout can be marked as paid.")
    if not bank_reference:
        raise ValidationError("Enter the bank reference.")
    payout.status, payout.bank_reference = Payout.Status.PAID, bank_reference[:60]
    payout.save()
    audit(user, "Payout paid", payout.seller, f"{payout.amount}, ref {bank_reference}")
