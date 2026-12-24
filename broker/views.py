from datetime import timedelta
from functools import wraps

from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import documents, forms, reminders, services
from .models import (
    ZERO,
    AuditEvent,
    Claim,
    Client,
    Endorsement,
    Lead,
    Payout,
    Policy,
    Quote,
    Reminder,
    Seller,
    Statement,
    StatementLine,
)


def finance_only(view):
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if not services.is_finance(request.user):
            raise PermissionDenied
        return view(request, *args, **kwargs)

    return wrapped


def paginate(request, items):
    return Paginator(items, 50).get_page(request.GET.get("page"))


def form_page(request, form, title, back, **extra):
    return render(request, "broker/form.html", {"form": form, "title": title, "back": back, **extra})


def open_claims():
    claims = Claim.objects.exclude(
        stage__in=[Claim.Stage.SETTLED, Claim.Stage.REJECTED]
    ).select_related("policy__client", "policy__insurer")
    return sorted(claims, key=lambda c: (c.deadline is None, c.deadline[1] if c.deadline else c.reported_at))


def dashboard(request):
    today = timezone.localdate()
    claims = open_claims()
    renewals = reminders.renewals_due()
    context = {
        "renewals": renewals[:6], "renewal_count": len(renewals),
        "claims": claims[:6], "claim_count": len(claims),
        "overdue_count": sum(c.overdue for c in claims),
        "follow_ups": Lead.objects.filter(
            stage__in=[Lead.Stage.NEW, Lead.Stage.QUOTED], follow_up_on__lte=today
        ).select_related("client", "owner").order_by("follow_up_on")[:6],
        "open_leads": Lead.objects.filter(stage__in=[Lead.Stage.NEW, Lead.Stage.QUOTED]).count(),
    }
    context["low_groups"] = [
        p for p in Policy.objects.filter(cd_alert_below__isnull=False, end__gte=today)
        .select_related("client") if p.cd_low and not p.cancelled_on
    ]
    if services.is_finance(request.user):
        gaps = [p.commission_gap for p in Policy.objects.all()]
        context["commission_due"] = sum((g for g in gaps if g > 0), ZERO)
        context["payouts_waiting"] = Payout.objects.filter(status=Payout.Status.PENDING).count()
    return render(request, "broker/dashboard.html", context)


# Clients

def client_list(request):
    q = request.GET.get("q", "").strip()
    clients = Client.objects.all()
    if q:
        clients = clients.filter(Q(name__icontains=q) | Q(phone__icontains=q) | Q(policies__number__icontains=q)).distinct()
    return render(request, "broker/clients.html", {"page": paginate(request, clients), "q": q})


def client_edit(request, pk=None):
    client = get_object_or_404(Client, pk=pk) if pk else None
    form = forms.ClientForm(request.POST or None, instance=client)
    if request.method == "POST" and form.is_valid():
        saved = form.save()
        services.audit(request.user, "Client updated" if pk else "Client added", saved)
        return redirect("client", saved.pk)
    return form_page(request, form, "Edit client" if pk else "New client",
                     f"/clients/{pk}/" if pk else "/clients/")


def client_detail(request, pk):
    client = get_object_or_404(Client, pk=pk)
    return render(request, "broker/client.html", {
        "client": client,
        "documents": documents.for_client(client),
        "policies": client.policies.select_related("insurer"),
        "leads": client.leads.all(),
        "claims": Claim.objects.filter(policy__client=client).select_related("policy"),
    })


# Leads and quotes

def lead_list(request):
    stage = request.GET.get("stage", "open")
    leads = Lead.objects.select_related("client", "owner", "seller")
    if stage in Lead.Stage.values:
        leads = leads.filter(stage=stage)
    elif stage == "open":
        leads = leads.filter(stage__in=[Lead.Stage.NEW, Lead.Stage.QUOTED])
    return render(request, "broker/leads.html", {
        "page": paginate(request, leads), "stage": stage,
        "stages": [("open", "Open"), ("won", "Won"), ("lost", "Lost"), ("all", "All")],
    })


def lead_new(request):
    form = forms.LeadForm(request.POST or None, initial={"client": request.GET.get("client")})
    if request.method == "POST" and form.is_valid():
        form.instance.owner = request.user
        lead = form.save()
        services.audit(request.user, "Lead added", lead)
        return redirect("lead", lead.pk)
    return form_page(request, form, "New lead", "/leads/")


def lead_detail(request, pk):
    lead = get_object_or_404(Lead.objects.select_related("client", "seller", "renewal_of"), pk=pk)
    form = forms.QuoteForm(request.POST or None, line=lead.line)
    if request.method == "POST" and lead.is_open and form.is_valid():
        form.instance.lead = lead
        quote = form.save()
        lead.stage = Lead.Stage.QUOTED
        lead.save(update_fields=["stage"])
        services.audit(request.user, "Quote added", lead, f"{quote.insurer} {quote.net_premium}")
        return redirect("lead", pk)
    return render(request, "broker/lead.html", {
        "lead": lead, "form": form, "quotes": lead.quotes.select_related("insurer")
    })


@require_POST
def lead_lost(request, pk):
    lead = get_object_or_404(Lead, pk=pk)
    reason = request.POST.get("reason", "").strip()[:200]
    if not lead.is_open or not reason:
        messages.error(request, "Give a reason to close an open lead.")
    else:
        lead.stage, lead.lost_reason = Lead.Stage.LOST, reason
        lead.save()
        services.audit(request.user, "Lead lost", lead, reason)
    return redirect("lead", pk)


def quote_issue(request, pk):
    quote = get_object_or_404(Quote.objects.select_related("lead__client", "insurer"), pk=pk)
    today = timezone.localdate()
    old = quote.lead.renewal_of
    start = max(today, old.end + timedelta(days=1)) if old else today
    try:
        end = start.replace(year=start.year + 1) - timedelta(days=1)
    except ValueError:  # 29 February
        end = start + timedelta(days=364)
    form = forms.IssueForm(request.POST or None,
                           initial={"premium_paid_on": today, "start": start, "end": end})
    if request.method == "POST" and form.is_valid():
        try:
            policy = services.issue_policy(quote, request.user, **form.cleaned_data)
            messages.success(request, "Policy recorded.")
            return redirect("policy", policy.pk)
        except ValidationError as error:
            form.add_error(None, error)
    return form_page(
        request, form, "Record policy", f"/leads/{quote.lead_id}/",
        intro=f"{quote.lead.client} · {quote.insurer} · {quote.product} · ₹{quote.total:,} including GST. "
              "Fill this in after the insurer has issued the policy.",
    )


# Policies

def policy_list(request):
    q = request.GET.get("q", "").strip()
    policies = Policy.objects.select_related("client", "insurer", "seller")
    if q:
        policies = policies.filter(Q(number__icontains=q) | Q(client__name__icontains=q))
    return render(request, "broker/policies.html", {"page": paginate(request, policies), "q": q})


def policy_detail(request, pk):
    policy = get_object_or_404(Policy.objects.select_related("client", "insurer", "seller"), pk=pk)
    return render(request, "broker/policy.html", {
        "policy": policy, "lines": policy.statement_lines.select_related("statement"),
    })


def endorse(request, pk):
    policy = get_object_or_404(Policy, pk=pk)
    form = forms.EndorsementForm(
        request.POST or None, instance=Endorsement(policy=policy, recorded_by=request.user)
    )
    if request.method == "POST" and form.is_valid():
        item = form.save()
        services.audit(request.user, f"Policy {item.get_kind_display().lower()}", policy,
                       f"{item.description}; premium {item.premium_change:+}")
        return redirect("policy", pk)
    return form_page(request, form, f"Change or cancel {policy}", f"/policies/{pk}/")


def renewal_list(request):
    rows = reminders.renewals_due()
    for row in rows:
        sent = list(row["policy"].reminders.all())
        row["last"] = sent[0] if sent else None
        row["blocked"] = reminders.email_blocked(row["policy"])
        row["whatsapp"] = reminders.can_whatsapp(row["policy"])
    return render(request, "broker/renewals.html", {"rows": rows, "days": reminders.MILESTONES})


@require_POST
def renewal_whatsapp(request, pk):
    policy = get_object_or_404(Policy.objects.select_related("client", "insurer"), pk=pk)
    if not reminders.can_whatsapp(policy):
        messages.error(request, "This client cannot be messaged on WhatsApp.")
        return redirect("renewals")
    policy.reminders.create(channel=Reminder.Channel.WHATSAPP, status=Reminder.Status.OPENED)
    services.audit(request.user, "WhatsApp reminder opened", policy)
    return redirect(reminders.whatsapp_link(policy))


@require_POST
def renewal_start(request, pk):
    policy = get_object_or_404(Policy, pk=pk)
    if policy.cancelled_on or Policy.objects.filter(renewed_from=policy).exists():
        messages.error(request, "This policy cannot be renewed.")
        return redirect("policy", pk)
    lead = policy.renewal_leads.filter(stage__in=[Lead.Stage.NEW, Lead.Stage.QUOTED]).first()
    if not lead:
        seller = policy.seller if policy.seller and policy.seller.can_sell else None
        lead = Lead.objects.create(
            client=policy.client, line=policy.line, seller=seller, owner=request.user,
            renewal_of=policy, follow_up_on=timezone.localdate(),
            details=f"Renewal of {policy.number} ({policy.product}), sum insured ₹{policy.sum_insured:,}",
        )
        services.audit(request.user, "Renewal started", policy)
    return redirect("lead", lead.pk)


# Claims

def claim_list(request):
    closed = Claim.objects.filter(
        stage__in=[Claim.Stage.SETTLED, Claim.Stage.REJECTED]
    ).select_related("policy__client", "policy__insurer")[:50]
    return render(request, "broker/claims.html", {"claims": open_claims(), "closed": closed})


def claim_new(request, pk):
    policy = get_object_or_404(Policy, pk=pk)
    form = forms.ClaimForm(request.POST or None, instance=Claim(policy=policy))
    if request.method == "POST" and form.is_valid():
        claim = form.save()
        services.audit(request.user, "Claim added", claim, policy)
        return redirect("claim", claim.pk)
    return form_page(request, form, f"New claim on {policy}", f"/policies/{pk}/")


def claim_detail(request, pk):
    claim = get_object_or_404(Claim.objects.select_related("policy__client", "policy__insurer"), pk=pk)
    form = forms.ClaimUpdateForm(request.POST or None, instance=claim)
    if request.method == "POST" and form.is_valid():
        claim = form.save()
        changed = ", ".join(form.changed_data)
        if changed:
            services.audit(request.user, "Claim updated", claim, f"{claim.get_stage_display()}; {changed}")
        messages.success(request, "Claim saved.")
        return redirect("claim", pk)
    if form.errors:
        claim = Claim.objects.select_related("policy__client", "policy__insurer").get(pk=pk)
    return render(request, "broker/claim.html", {"claim": claim, "form": form})


# Commission and payouts

@finance_only
def commission(request):
    policies = Policy.objects.select_related("client", "insurer")
    gaps = [p for p in policies if p.commission_gap]
    return render(request, "broker/commission.html", {
        "gaps": gaps, "statements": Statement.objects.select_related("insurer")[:50],
        "due": sum((p.commission_gap for p in gaps if p.commission_gap > 0), ZERO),
        "unknown": StatementLine.objects.filter(
            result=StatementLine.Result.UNKNOWN).select_related("statement__insurer"),
    })


@finance_only
def statement_new(request):
    form = forms.StatementForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        try:
            statement = services.import_statement(
                data["insurer"], data["reference"], data["received_on"], data["file"].read(), request.user
            )
            return redirect("statement", statement.pk)
        except ValidationError as error:
            form.add_error("file", error)
    return form_page(request, form, "Upload commission statement", "/commission/")


@finance_only
def statement_detail(request, pk):
    statement = get_object_or_404(Statement.objects.select_related("insurer"), pk=pk)
    if request.method == "POST":
        messages.success(request, f"{services.rematch(statement, request.user)} more rows matched.")
        return redirect("statement", pk)
    lines = statement.lines.select_related("policy__client")
    return render(request, "broker/statement.html", {
        "statement": statement, "lines": lines,
        "has_unknown": any(line.result == StatementLine.Result.UNKNOWN for line in lines),
    })


@finance_only
def seller_list(request):
    payouts = list(Payout.objects.select_related("seller", "created_by", "decided_by")[:50])
    for payout in payouts:
        payout.can_decide = (payout.status == Payout.Status.PENDING
                             and services.can_approve(payout, request.user))
    return render(request, "broker/sellers.html", {"sellers": Seller.objects.all(), "payouts": payouts})


@finance_only
def seller_edit(request, pk=None):
    seller = get_object_or_404(Seller, pk=pk) if pk else None
    form = forms.SellerForm(request.POST or None, instance=seller)
    if request.method == "POST" and form.is_valid():
        saved = form.save()
        services.audit(request.user, "POSP updated" if pk else "POSP added", saved, f"Share {saved.share}%")
        return redirect("sellers")
    return form_page(request, form, "Edit POSP" if pk else "New POSP", "/posp/")


@require_POST
@finance_only
def payout_action(request, action, pk):
    try:
        if action == "create":
            services.create_payout(get_object_or_404(Seller, pk=pk), request.user)
            messages.success(request, "Payout sent for approval.")
        else:
            payout = get_object_or_404(Payout, pk=pk)
            if action == "paid":
                services.mark_paid(payout, request.user, request.POST.get("bank_reference", "").strip())
            else:
                services.decide_payout(payout, request.user, approve=action == "approve")
    except ValidationError as error:
        messages.error(request, " ".join(error.messages))
    return redirect("sellers")


@finance_only
def history(request):
    events = AuditEvent.objects.select_related("user")
    return render(request, "broker/history.html", {"page": paginate(request, events)})
