import uuid
from datetime import datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal

from django.conf import settings
from django.contrib.auth.models import Group
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Sum
from django.utils import timezone

ZERO = Decimal("0.00")
PERCENT = [MinValueValidator(0), MaxValueValidator(100)]


def percent_of(amount, rate):
    return (Decimal(amount) * Decimal(rate) / 100).quantize(Decimal("0.01"), ROUND_HALF_UP)


def money(label=None, **kwargs):
    return models.DecimalField(label, max_digits=14, decimal_places=2, **kwargs)


class Line(models.TextChoices):
    MOTOR = "motor", "Motor"
    HEALTH = "health", "Health (individual)"
    GROUP_HEALTH = "group_health", "Group health"
    LIFE = "life", "Life (individual)"
    PROPERTY = "property", "Property / fire"
    MARINE = "marine", "Marine"
    LIABILITY = "liability", "Liability"
    TRAVEL = "travel", "Travel"


HEALTH_LINES = {Line.HEALTH, Line.GROUP_HEALTH}
# Lines where the insurer normally appoints a surveyor.
SURVEY_LINES = {Line.MOTOR, Line.PROPERTY, Line.MARINE}


class Client(models.Model):
    class Kind(models.TextChoices):
        PERSON = "person", "Person"
        COMPANY = "company", "Company"

    kind = models.CharField(max_length=10, choices=Kind, default=Kind.PERSON)
    name = models.CharField(max_length=200)
    phone = models.CharField(max_length=20)
    email = models.EmailField(blank=True)
    city = models.CharField(max_length=100, blank=True)
    contact_consent = models.BooleanField(
        "Client agreed to be contacted", default=False
    )
    consent_at = models.DateTimeField(null=True, blank=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]

    def save(self, *args, **kwargs):
        if self.contact_consent and not self.consent_at:
            self.consent_at = timezone.now()
        elif not self.contact_consent:
            self.consent_at = None
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class Insurer(models.Model):
    name = models.CharField(max_length=200, unique=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class Seller(models.Model):
    """A POSP who brings business to the broker."""

    code = models.CharField(max_length=20, unique=True)
    name = models.CharField(max_length=200)
    phone = models.CharField(max_length=20)
    certified_on = models.DateField("Passed exam on", null=True, blank=True)
    active = models.BooleanField(default=True)
    share = models.DecimalField(
        "Share of commission (%)", max_digits=5, decimal_places=2, validators=PERCENT
    )

    class Meta:
        ordering = ["name"]
        verbose_name = "POSP"

    @property
    def can_sell(self):
        return self.active and self.certified_on is not None

    def payable_lines(self):
        """(policy, amount) not yet in a payout. Only commission actually received counts."""
        lines = []
        for policy in self.policies.all():
            due = policy.seller_due
            if due:
                lines.append((policy, due))
        return lines

    @property
    def payable(self):
        return sum((amount for _, amount in self.payable_lines()), ZERO)

    def __str__(self):
        return f"{self.name} ({self.code})"


class CommissionRule(models.Model):
    insurer = models.ForeignKey(Insurer, on_delete=models.PROTECT)
    line = models.CharField(max_length=20, choices=Line)
    rate = models.DecimalField("Rate (%)", max_digits=5, decimal_places=2, validators=PERCENT)
    effective_from = models.DateField()

    class Meta:
        ordering = ["insurer", "line", "-effective_from"]
        constraints = [
            models.UniqueConstraint(
                fields=["insurer", "line", "effective_from"], name="one_rule_per_start_date"
            )
        ]

    @classmethod
    def rate_for(cls, insurer, line, on):
        rule = (
            cls.objects.filter(insurer=insurer, line=line, effective_from__lte=on)
            .order_by("-effective_from")
            .first()
        )
        return rule.rate if rule else None

    def __str__(self):
        return f"{self.insurer} {self.get_line_display()} {self.rate}%"


class Lead(models.Model):
    class Stage(models.TextChoices):
        NEW = "new", "New"
        QUOTED = "quoted", "Quoted"
        WON = "won", "Won"
        LOST = "lost", "Lost"

    client = models.ForeignKey(Client, on_delete=models.PROTECT, related_name="leads")
    line = models.CharField("Type of insurance", max_length=20, choices=Line)
    details = models.TextField(
        "What needs cover", blank=True, help_text="Vehicle, members, property, sum insured needed…"
    )
    seller = models.ForeignKey(
        Seller, on_delete=models.PROTECT, null=True, blank=True, verbose_name="POSP",
        related_name="leads",
    )
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    stage = models.CharField(max_length=10, choices=Stage, default=Stage.NEW)
    follow_up_on = models.DateField(null=True, blank=True)
    lost_reason = models.CharField(max_length=200, blank=True)
    renewal_of = models.ForeignKey(
        "Policy", on_delete=models.PROTECT, null=True, blank=True, related_name="renewal_leads"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    @property
    def is_open(self):
        return self.stage in (self.Stage.NEW, self.Stage.QUOTED)

    def __str__(self):
        return f"{self.client} – {self.get_line_display()}"


class Quote(models.Model):
    lead = models.ForeignKey(Lead, on_delete=models.CASCADE, related_name="quotes")
    insurer = models.ForeignKey(Insurer, on_delete=models.PROTECT)
    product = models.CharField(max_length=200)
    sum_insured = money(validators=[MinValueValidator(1)])
    net_premium = money(validators=[MinValueValidator(1)])
    gst_rate = models.DecimalField("GST (%)", max_digits=5, decimal_places=2, validators=PERCENT)
    valid_until = models.DateField()
    notes = models.CharField("Main terms / exclusions", max_length=300, blank=True)

    class Meta:
        ordering = ["net_premium"]

    @property
    def gst(self):
        return percent_of(self.net_premium, self.gst_rate)

    @property
    def total(self):
        return self.net_premium + self.gst

    @property
    def expired(self):
        return self.valid_until < timezone.localdate()


class Policy(models.Model):
    """The policy as issued. Later changes are Endorsements, never edits."""

    number = models.CharField("Policy number", max_length=60)
    client = models.ForeignKey(Client, on_delete=models.PROTECT, related_name="policies")
    insurer = models.ForeignKey(Insurer, on_delete=models.PROTECT, related_name="policies")
    line = models.CharField(max_length=20, choices=Line)
    product = models.CharField(max_length=200)
    seller = models.ForeignKey(
        Seller, on_delete=models.PROTECT, null=True, blank=True, related_name="policies"
    )
    sum_insured = money()
    net_premium = money()
    gst = money()
    premium_paid_on = models.DateField()
    start = models.DateField()
    end = models.DateField()
    # Copied at issue so later rule changes do not alter old policies.
    commission_rate = models.DecimalField(max_digits=5, decimal_places=2)
    seller_share = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    cd_alert_below = money(
        "Warn when deposit falls below", null=True, blank=True, validators=[MinValueValidator(0)]
    )
    renewed_from = models.OneToOneField(
        "self", on_delete=models.PROTECT, null=True, blank=True, related_name="renewed_by"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-start", "-id"]
        verbose_name_plural = "policies"
        constraints = [
            models.UniqueConstraint(fields=["insurer", "number"], name="unique_policy_per_insurer")
        ]

    @property
    def cancelled_on(self):
        last = self.endorsements.filter(kind=Endorsement.Kind.CANCEL).first()
        return last.effective_on if last else None

    @property
    def status(self):
        today = timezone.localdate()
        cancelled = self.cancelled_on
        if cancelled and cancelled <= today:
            return "Cancelled"
        if self.end < today:
            return "Expired"
        return "Active" if self.start <= today else "Upcoming"

    @property
    def current_premium(self):
        change = self.endorsements.aggregate(t=Sum("premium_change"))["t"] or ZERO
        return self.net_premium + change

    @property
    def commission_expected(self):
        return percent_of(self.current_premium, self.commission_rate)

    @property
    def commission_received(self):
        return self.statement_lines.aggregate(t=Sum("amount"))["t"] or ZERO

    @property
    def commission_gap(self):
        return self.commission_expected - self.commission_received

    @property
    def seller_due(self):
        if not self.seller_id:
            return ZERO
        # Money received above what we expected is held back until someone checks it.
        safe = min(self.commission_received, self.commission_expected)
        paid = (
            self.payout_lines.exclude(payout__status=Payout.Status.REJECTED)
            .aggregate(t=Sum("amount"))["t"]
            or ZERO
        )
        return percent_of(safe, self.seller_share) - paid

    @property
    def cd_balance(self):
        """Employer's cash deposit held by the insurer (group policies)."""
        return self.cash_entries.aggregate(t=Sum("amount"))["t"] or ZERO

    @property
    def cd_low(self):
        return self.cd_alert_below is not None and self.cd_balance < self.cd_alert_below

    def covers(self, day):
        cancelled = self.cancelled_on
        return self.start <= day <= self.end and not (cancelled and day >= cancelled)

    def __str__(self):
        return self.number


class Relation(models.TextChoices):
    SELF = "self", "Employee"
    SPOUSE = "spouse", "Spouse"
    CHILD = "child", "Child"
    PARENT = "parent", "Parent"
    PARENT_IN_LAW = "parent_in_law", "Parent-in-law"


class Person(models.Model):
    employee_id = models.CharField(max_length=40)
    name = models.CharField(max_length=200)
    relation = models.CharField(max_length=20, choices=Relation)
    date_of_birth = models.DateField()

    class Meta:
        abstract = True

    @property
    def key(self):
        return person_key(self.employee_id, self.relation, self.name)


def person_key(employee_id, relation, name):
    return employee_id.casefold(), relation, " ".join(name.casefold().split())


class MemberQuerySet(models.QuerySet):
    def covered_on(self, day):
        return self.filter(joined_on__lte=day).filter(
            models.Q(left_on__isnull=True) | models.Q(left_on__gte=day)
        )


class Member(Person):
    """One person's period of cover, as confirmed by the insurer."""

    policy = models.ForeignKey(Policy, on_delete=models.PROTECT, related_name="members")
    joined_on = models.DateField()
    left_on = models.DateField("Last day of cover", null=True, blank=True)
    objects = MemberQuerySet.as_manager()

    class Meta:
        ordering = ["employee_id", "id"]


class MemberList(models.Model):
    """Joiners and leavers sent to the insurer together."""

    class Status(models.TextChoices):
        DRAFT = "draft", "Not sent yet"
        SENT = "sent", "With insurer"
        CONFIRMED = "confirmed", "Confirmed"
        WITHDRAWN = "withdrawn", "Withdrawn"

    policy = models.ForeignKey(Policy, on_delete=models.PROTECT, related_name="member_lists")
    status = models.CharField(max_length=10, choices=Status, default=Status.DRAFT)
    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    sent_at = models.DateTimeField(null=True, blank=True)
    insurer_ref = models.CharField(max_length=60, blank=True)
    endorsement = models.OneToOneField(
        "Endorsement", on_delete=models.PROTECT, null=True, blank=True
    )

    class Meta:
        ordering = ["-created_at", "-id"]

    @property
    def is_open(self):
        return self.status in (self.Status.DRAFT, self.Status.SENT)

    def __str__(self):
        return f"{self.policy} list {self.pk}"


class MemberChange(Person):
    class Action(models.TextChoices):
        ADD = "add", "Join"
        REMOVE = "remove", "Leave"

    member_list = models.ForeignKey(MemberList, on_delete=models.CASCADE, related_name="changes")
    action = models.CharField(max_length=10, choices=Action)
    # First day of cover for a joiner, last day of cover for a leaver.
    effective_on = models.DateField()
    declined = models.BooleanField(default=False)

    class Meta:
        ordering = ["id"]


class CashEntry(models.Model):
    """Movement on an employer's cash deposit. Never edited; mistakes get a correction."""

    class Kind(models.TextChoices):
        DEPOSIT = "deposit", "Deposit"
        CORRECTION = "correction", "Correction"
        PREMIUM = "premium", "Joiners and leavers"

    policy = models.ForeignKey(Policy, on_delete=models.PROTECT, related_name="cash_entries")
    kind = models.CharField(max_length=10, choices=Kind)
    on = models.DateField("Date", default=timezone.localdate)
    amount = money(help_text="Use a minus sign to reduce the balance (corrections only).")
    reference = models.CharField("Bank reference or reason", max_length=200)
    member_list = models.OneToOneField(MemberList, on_delete=models.PROTECT, null=True, blank=True)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)

    class Meta:
        ordering = ["-on", "-id"]

    def clean(self):
        if self.amount == 0 or (
            self.kind == self.Kind.DEPOSIT and self.amount is not None and self.amount < 0
        ):
            raise ValidationError({"amount": "Enter an amount above zero."})


class Reminder(models.Model):
    """One renewal message to a client."""

    class Channel(models.TextChoices):
        EMAIL = "email", "Email"
        WHATSAPP = "whatsapp", "WhatsApp"

    class Status(models.TextChoices):
        SENDING = "sending", "not confirmed"  # stays here only if the program stopped mid-send
        SENT = "sent", "sent"
        FAILED = "failed", "failed"
        OPENED = "opened", "opened by staff"  # WhatsApp does not tell us if it was sent

    policy = models.ForeignKey(Policy, on_delete=models.CASCADE, related_name="reminders")
    channel = models.CharField(max_length=10, choices=Channel)
    days_before = models.PositiveSmallIntegerField(null=True, blank=True)
    status = models.CharField(max_length=10, choices=Status)
    error = models.CharField(max_length=200, blank=True)
    at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-at", "-id"]
        constraints = [
            models.UniqueConstraint(
                fields=["policy", "days_before"],
                condition=models.Q(channel="email"),
                name="one_email_per_milestone",
            )
        ]

    def __str__(self):
        return f"{self.get_channel_display()} {self.get_status_display()}"


class Endorsement(models.Model):
    class Kind(models.TextChoices):
        CHANGE = "change", "Change"
        CANCEL = "cancel", "Cancellation"

    policy = models.ForeignKey(Policy, on_delete=models.PROTECT, related_name="endorsements")
    kind = models.CharField(max_length=10, choices=Kind, default=Kind.CHANGE)
    effective_on = models.DateField()
    description = models.CharField(max_length=300)
    premium_change = money(
        default=ZERO, help_text="Without GST. Use a minus sign for a refund."
    )
    recorded_at = models.DateTimeField(auto_now_add=True)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)

    class Meta:
        ordering = ["recorded_at", "id"]

    def clean(self):
        if self.effective_on and not self.policy.start <= self.effective_on <= self.policy.end:
            raise ValidationError({"effective_on": "Must fall inside the policy period."})
        if self.policy.cancelled_on:
            raise ValidationError("This policy is already cancelled.")
        if self.premium_change is not None:
            if self.policy.current_premium + self.premium_change < 0:
                raise ValidationError({"premium_change": "Refund is more than the premium."})
            if self.kind == self.Kind.CANCEL and self.premium_change > 0:
                raise ValidationError({"premium_change": "A cancellation cannot add premium."})


class Claim(models.Model):
    class Stage(models.TextChoices):
        REPORTED = "reported", "Reported"
        SURVEY = "survey", "Under survey / review"
        APPROVED = "approved", "Approved"
        SETTLED = "settled", "Settled"
        REJECTED = "rejected", "Rejected"

    class Mode(models.TextChoices):
        STANDARD = "standard", "Standard / reimbursement"
        CASHLESS = "cashless", "Cashless"

    policy = models.ForeignKey(Policy, on_delete=models.PROTECT, related_name="claims")
    insurer_ref = models.CharField("Insurer claim number", max_length=60, blank=True)
    mode = models.CharField(max_length=10, choices=Mode, default=Mode.STANDARD)
    loss_date = models.DateField("Date of loss / admission")
    reported_at = models.DateTimeField("Reported to insurer at", default=timezone.now)
    description = models.TextField()
    estimate = money(null=True, blank=True, validators=[MinValueValidator(0)])
    documents_pending = models.CharField(max_length=300, blank=True)
    surveyor_appointed_at = models.DateTimeField(null=True, blank=True)
    survey_report_on = models.DateField("Survey report received on", null=True, blank=True)
    documents_submitted_on = models.DateField("Claim papers submitted on", null=True, blank=True)
    stage = models.CharField(max_length=10, choices=Stage, default=Stage.REPORTED)
    settled_amount = money(null=True, blank=True, validators=[MinValueValidator(0)])
    outcome_reason = models.CharField("Reason / deductions", max_length=300, blank=True)

    class Meta:
        ordering = ["-reported_at"]

    @property
    def is_open(self):
        return self.stage not in (self.Stage.SETTLED, self.Stage.REJECTED)

    @property
    def deadline(self):
        """(what the insurer owes next, due datetime), or None when no clock is running."""
        if self.stage not in (self.Stage.REPORTED, self.Stage.SURVEY):
            return None
        line = self.policy.line
        if line in SURVEY_LINES:
            if self.survey_report_on:
                return "Claim decision", _day_end(self.survey_report_on + timedelta(days=7))
            if self.surveyor_appointed_at:
                return "Survey report", self.surveyor_appointed_at + timedelta(days=15)
            return "Appoint surveyor", self.reported_at + timedelta(hours=24)
        if line in HEALTH_LINES and self.mode == self.Mode.STANDARD and self.documents_submitted_on:
            return "Claim decision", _day_end(self.documents_submitted_on + timedelta(days=15))
        return None

    @property
    def overdue(self):
        return bool(self.deadline and self.deadline[1] < timezone.now())

    def clean(self):
        errors = {}
        if self._state.adding and self.loss_date:
            if self.loss_date > timezone.localdate():
                errors["loss_date"] = "This date is in the future."
            elif not self.policy.covers(self.loss_date):
                errors["loss_date"] = "The policy was not in force on this date."
        if self.stage == self.Stage.SETTLED and self.settled_amount is None:
            errors["settled_amount"] = "Enter the settled amount."
        if self.stage == self.Stage.REJECTED and not self.outcome_reason:
            errors["outcome_reason"] = "Record why the insurer rejected it."
        if errors:
            raise ValidationError(errors)

    def __str__(self):
        return self.insurer_ref or f"Claim {self.pk}"


def _day_end(day):
    return timezone.make_aware(datetime.combine(day, time.max))


class Statement(models.Model):
    """A commission statement received from an insurer."""

    insurer = models.ForeignKey(Insurer, on_delete=models.PROTECT)
    reference = models.CharField(max_length=60)
    received_on = models.DateField(default=timezone.localdate)
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)

    class Meta:
        ordering = ["-received_on", "-id"]
        constraints = [
            models.UniqueConstraint(
                fields=["insurer", "reference"], name="statement_uploaded_once"
            )
        ]

    @property
    def total(self):
        return self.lines.aggregate(t=Sum("amount"))["t"] or ZERO

    def __str__(self):
        return f"{self.insurer} {self.reference}"


class StatementLine(models.Model):
    class Result(models.TextChoices):
        MATCHED = "matched", "Matched"
        SHORT = "short", "Short paid"
        EXCESS = "excess", "More than expected"
        CLAWBACK = "clawback", "Taken back"
        UNKNOWN = "unknown", "Policy not found"

    statement = models.ForeignKey(Statement, on_delete=models.CASCADE, related_name="lines")
    policy_number = models.CharField(max_length=60)
    amount = money()
    policy = models.ForeignKey(
        Policy, on_delete=models.PROTECT, null=True, blank=True, related_name="statement_lines"
    )
    result = models.CharField(max_length=10, choices=Result)

    class Meta:
        ordering = ["id"]


class Payout(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Waiting for approval"
        APPROVED = "approved", "Approved"
        PAID = "paid", "Paid"
        REJECTED = "rejected", "Rejected"

    seller = models.ForeignKey(Seller, on_delete=models.PROTECT, related_name="payouts")
    amount = money()
    status = models.CharField(max_length=10, choices=Status, default=Status.PENDING)
    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    decided_at = models.DateTimeField(null=True, blank=True)
    bank_reference = models.CharField(max_length=60, blank=True)

    class Meta:
        ordering = ["-created_at"]


class PayoutLine(models.Model):
    payout = models.ForeignKey(Payout, on_delete=models.CASCADE, related_name="lines")
    policy = models.ForeignKey(Policy, on_delete=models.PROTECT, related_name="payout_lines")
    amount = money()


def document_path(document, filename):
    """Random name on disk, so nothing about the client shows in file listings."""
    return f"documents/{timezone.localdate():%Y/%m}/{uuid.uuid4().hex}"


class Document(models.Model):
    class Kind(models.TextChoices):
        POLICY = "policy", "Policy copy"
        PROPOSAL = "proposal", "Proposal form"
        QUOTE = "quote", "Quote"
        IDENTITY = "identity", "Identity / address proof"
        VEHICLE = "vehicle", "Vehicle papers / licence"
        CLAIM_FORM = "claim_form", "Claim form"
        BILL = "bill", "Bill / estimate"
        MEDICAL = "medical", "Medical report"
        SURVEY = "survey", "Survey report"
        PHOTO = "photo", "Photo"
        OTHER = "other", "Other"

    OWNERS = ("client", "lead", "policy", "claim")

    client = models.ForeignKey(Client, models.PROTECT, null=True, related_name="documents")
    lead = models.ForeignKey(Lead, models.PROTECT, null=True, related_name="documents")
    policy = models.ForeignKey(Policy, models.PROTECT, null=True, related_name="documents")
    claim = models.ForeignKey(Claim, models.PROTECT, null=True, related_name="documents")
    kind = models.CharField("Type of document", max_length=20, choices=Kind)
    name = models.CharField(max_length=150)
    file = models.FileField(upload_to=document_path)
    content_type = models.CharField(max_length=100)
    size = models.PositiveIntegerField()
    uploaded_at = models.DateTimeField(auto_now_add=True)
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)

    class Meta:
        ordering = ["-uploaded_at", "-id"]
        constraints = [
            models.CheckConstraint(
                name="document_has_one_owner",
                condition=models.Q(client__isnull=False, lead=None, policy=None, claim=None)
                | models.Q(client=None, lead__isnull=False, policy=None, claim=None)
                | models.Q(client=None, lead=None, policy__isnull=False, claim=None)
                | models.Q(client=None, lead=None, policy=None, claim__isnull=False),
            )
        ]

    @property
    def owner_type(self):
        return next(name for name in self.OWNERS if getattr(self, f"{name}_id"))

    @property
    def owner(self):
        return getattr(self, self.owner_type)

    def __str__(self):
        return self.name


class ApprovalLimit(models.Model):
    """Delegation of authority: the largest payout a role may approve."""

    role = models.OneToOneField(Group, on_delete=models.CASCADE)
    max_payout = money(validators=[MinValueValidator(0)])

    def __str__(self):
        return f"{self.role}: {self.max_payout}"


class AuditEvent(models.Model):
    at = models.DateTimeField(auto_now_add=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    action = models.CharField(max_length=60)
    subject = models.CharField(max_length=200)
    details = models.CharField(max_length=500, blank=True)

    class Meta:
        ordering = ["-at", "-id"]
