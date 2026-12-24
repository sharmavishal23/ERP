import csv

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import forms, groups, services
from .models import CashEntry, Line, MemberList, Policy, Relation
from .views import finance_only, form_page, paginate


def get_group(pk):
    return get_object_or_404(
        Policy.objects.select_related("client", "insurer", "renewed_from"),
        pk=pk, line=Line.GROUP_HEALTH)


def csv_response(filename, header, rows):
    response = HttpResponse("\ufeff", content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    writer = csv.writer(response)
    writer.writerow(header)
    writer.writerows([groups.safe_cell(cell) for cell in row] for row in rows)
    return response


def group_list(request):
    today = timezone.localdate()
    page = paginate(request, Policy.objects.filter(line=Line.GROUP_HEALTH).select_related("client", "insurer"))
    for policy in page:
        members = policy.members.covered_on(today)
        policy.lives = members.count()
        policy.employees = members.filter(relation=Relation.SELF).count()
        policy.waiting = policy.member_lists.filter(
            status__in=[MemberList.Status.DRAFT, MemberList.Status.SENT]).count()
    return render(request, "broker/groups.html", {"page": page})


def group_detail(request, pk):
    policy = get_group(pk)
    q = request.GET.get("q", "").strip()
    current = policy.members.covered_on(timezone.localdate())
    members = policy.members.all() if request.GET.get("all") else current
    if q:
        members = members.filter(name__icontains=q) | members.filter(employee_id__icontains=q)
    lists = list(policy.member_lists.select_related("created_by")[:20])
    return render(request, "broker/group.html", {
        "policy": policy, "page": paginate(request, members), "q": q, "all": request.GET.get("all"),
        "lives": current.count(), "employees": current.filter(relation=Relation.SELF).count(),
        "lists": lists, "cash": policy.cash_entries.select_related("recorded_by")[:20],
        "can_copy": policy.renewed_from and not policy.members.exists()
                    and not any(m.is_open for m in lists),
    })


def sample(request):
    return csv_response("joiners-leavers-sample.csv", groups.CHANGE_COLUMNS, [
        ["add", "E101", "Example Employee", "self", "15/08/1990", "01/01/2027"],
        ["add", "E101", "Example Spouse", "spouse", "20/02/1992", "01/01/2027"],
        ["remove", "E042", "Example Leaver", "self", "", "31/01/2027"],
    ])


def members_csv(request, pk):
    policy = get_group(pk)
    members = policy.members.covered_on(timezone.localdate())
    services.audit(request.user, "Member list downloaded", policy, f"{len(members)} people")
    return csv_response(f"members-{policy.pk}.csv", [*groups.PERSON_COLUMNS, "covered_from"], [
        [m.employee_id, m.name, m.relation, f"{m.date_of_birth:%d/%m/%Y}", f"{m.joined_on:%d/%m/%Y}"]
        for m in members])


def upload(request, pk):
    policy = get_group(pk)
    form = forms.CsvForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        try:
            member_list = groups.upload_changes(policy, form.cleaned_data["file"].read(), request.user)
            return redirect("member_list", member_list.pk)
        except ValidationError as error:
            form.add_error("file", error)
    return form_page(
        request, form, "Upload joiners and leavers", f"/groups/{pk}/", sample=True,
        intro=f"Columns: {', '.join(groups.CHANGE_COLUMNS)}. The effective date is the first day of "
              "cover for a joiner and the last day of cover for a leaver. If any row has a problem, "
              "nothing is saved.")


@require_POST
def copy_last_year(request, pk):
    try:
        member_list = groups.copy_from_last_policy(get_group(pk), request.user)
        return redirect("member_list", member_list.pk)
    except ValidationError as error:
        messages.error(request, " ".join(error.messages))
        return redirect("group", pk)


def compare(request, pk):
    policy = get_group(pk)
    form = forms.CsvForm(request.POST or None, request.FILES or None)
    result = None
    if request.method == "POST" and form.is_valid():
        try:
            result = groups.compare(policy, form.cleaned_data["file"].read())
        except ValidationError as error:
            form.add_error("file", error)
    return render(request, "broker/group_compare.html", {
        "policy": policy, "form": form, "result": result, "columns": groups.PERSON_COLUMNS})


@finance_only
def cash_new(request, pk):
    policy = get_group(pk)
    form = forms.CashForm(request.POST or None,
                          instance=CashEntry(policy=policy, recorded_by=request.user))
    if request.method == "POST" and form.is_valid():
        entry = form.save()
        services.audit(request.user, f"Cash deposit: {entry.get_kind_display().lower()}", policy,
                       f"{entry.amount:+}, {entry.reference}")
        return redirect("group", pk)
    return form_page(request, form, "Add to cash deposit", f"/groups/{pk}/",
                     intro=f"{policy.client}. Record money the employer has paid to the insurer.")


def alert_edit(request, pk):
    policy = get_group(pk)
    form = forms.AlertForm(request.POST or None, instance=policy)
    if request.method == "POST" and form.is_valid():
        policy.save(update_fields=["cd_alert_below"])
        services.audit(request.user, "Deposit warning level set", policy, policy.cd_alert_below)
        return redirect("group", pk)
    return form_page(request, form, "Low deposit warning", f"/groups/{pk}/",
                     intro="Leave empty for no warning.")


def list_detail(request, pk):
    member_list = get_object_or_404(MemberList.objects.select_related("policy__client"), pk=pk)
    form = forms.ConfirmListForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        declined = {int(v) for v in request.POST.getlist("declined") if v.isdecimal()}
        try:
            groups.confirm(member_list, request.user, declined=declined, **form.cleaned_data)
            policy = member_list.policy
            if policy.cd_balance < 0:
                messages.warning(request, "Saved, but the cash deposit is now below zero. "
                                          "Check that every employer deposit has been recorded.")
            else:
                messages.success(request, "Members, premium and cash deposit updated.")
            return redirect("group", policy.pk)
        except ValidationError as error:
            form.add_error(None, ValidationError(error.messages))
    changes = list(member_list.changes.all())
    return render(request, "broker/member_list.html", {
        "list": member_list, "changes": changes, "summary": groups.summary(changes), "form": form,
        "declined": set(request.POST.getlist("declined"))})


def list_csv(request, pk):
    member_list = get_object_or_404(MemberList.objects.select_related("policy"), pk=pk)
    services.audit(request.user, "Joiner/leaver file downloaded", member_list)
    return csv_response(f"member-list-{pk}.csv", groups.CHANGE_COLUMNS, [
        [c.action, c.employee_id, c.name, c.relation, f"{c.date_of_birth:%d/%m/%Y}",
         f"{c.effective_on:%d/%m/%Y}"] for c in member_list.changes.all()])


def _list_action(request, pk, action):
    try:
        action(get_object_or_404(MemberList, pk=pk), request.user)
    except ValidationError as error:
        messages.error(request, " ".join(error.messages))
    return redirect("member_list", pk)


@require_POST
def list_sent(request, pk):
    return _list_action(request, pk, groups.mark_sent)


@require_POST
def list_withdraw(request, pk):
    return _list_action(request, pk, groups.withdraw)
