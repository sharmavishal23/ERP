"""Group health: checking HR's joiner/leaver files, insurer confirmation, cash deposit."""
import csv
import io
from datetime import datetime, timedelta

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from .models import (
    CashEntry,
    Endorsement,
    Line,
    Member,
    MemberChange,
    MemberList,
    Policy,
    Relation,
    percent_of,
    person_key,
)
from .services import audit

ADD, REMOVE = MemberChange.Action.ADD, MemberChange.Action.REMOVE
PERSON_COLUMNS = ["employee_id", "name", "relation", "date_of_birth"]
CHANGE_COLUMNS = ["action", *PERSON_COLUMNS, "effective_on"]
MAX_ROWS = 5000

ACTIONS = {"add": ADD, "join": ADD, "remove": REMOVE, "leave": REMOVE, "delete": REMOVE}
RELATIONS = {
    "self": Relation.SELF, "employee": Relation.SELF,
    "spouse": Relation.SPOUSE, "wife": Relation.SPOUSE, "husband": Relation.SPOUSE,
    "child": Relation.CHILD, "son": Relation.CHILD, "daughter": Relation.CHILD,
    "parent": Relation.PARENT, "father": Relation.PARENT, "mother": Relation.PARENT,
    "parent-in-law": Relation.PARENT_IN_LAW, "father-in-law": Relation.PARENT_IN_LAW,
    "mother-in-law": Relation.PARENT_IN_LAW,
}


class RowError(Exception):
    pass


def _date(text, label):
    for pattern in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(text, pattern).date()
        except ValueError:
            pass
    raise RowError(f"{label} “{text[:20]}” is not a date. Use DD/MM/YYYY.")


def _read(raw, columns):
    """CSV bytes -> [(line number, {column: text})], skipping blank rows."""
    try:
        reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig")))
        reader.fieldnames = [
            (n or "").strip().lower().replace(" ", "_") for n in reader.fieldnames or []
        ]
        missing = [c for c in columns if c not in reader.fieldnames]
        if missing:
            raise ValidationError(f"The file is missing these columns: {', '.join(missing)}.")
        rows = [(reader.line_num, {c: (row[c] or "").strip() for c in columns}) for row in reader]
    except (UnicodeDecodeError, csv.Error):
        raise ValidationError("This is not a readable CSV file. In Excel, save as “CSV UTF-8”.")
    rows = [(number, row) for number, row in rows if any(row.values())]
    if not rows:
        raise ValidationError("The file has no rows.")
    if len(rows) > MAX_ROWS:
        raise ValidationError(f"The file has more than {MAX_ROWS} rows. Split it into parts.")
    return rows


def _person(row, need_birth_date=True):
    if not row["employee_id"] or not row["name"]:
        raise RowError("employee ID and name are both needed.")
    if len(row["employee_id"]) > 40 or len(row["name"]) > 200:
        raise RowError("employee ID or name is too long.")
    relation = RELATIONS.get(row["relation"].lower().replace(" ", "-").replace("_", "-"))
    if not relation:
        raise RowError(f"relation “{row['relation'][:20]}” is not known.")
    born = None
    if row["date_of_birth"] or need_birth_date:
        born = _date(row["date_of_birth"], "date of birth")
        if not timezone.localdate() - timedelta(days=366 * 120) < born <= timezone.localdate():
            raise RowError("date of birth is not possible.")
    return {"employee_id": row["employee_id"], "name": " ".join(row["name"].split()),
            "relation": relation, "date_of_birth": born}


def _raise_if(errors):
    if errors:
        shown = errors[:30]
        if len(errors) > 30:
            shown.append(f"…and {len(errors) - 30} more problems.")
        raise ValidationError(shown)


def _check_changes(policy, rows):
    """Rows -> unsaved MemberChange objects, or a ValidationError naming every bad row."""
    periods, pending = {}, set()
    for member in policy.members.all():
        periods.setdefault(member.key, []).append(member)
    for change in MemberChange.objects.filter(
        member_list__policy=policy,
        member_list__status__in=[MemberList.Status.DRAFT, MemberList.Status.SENT],
    ):
        pending.add(change.key)

    errors, parsed, seen = [], [], set()
    for number, row in rows:
        try:
            action = ACTIONS.get(row["action"].lower())
            if not action:
                raise RowError("action must be add or remove.")
            data = _person(row, need_birth_date=action == ADD)
            day = _date(row["effective_on"], "effective date")
            if not policy.start <= day <= policy.end:
                raise RowError("effective date is outside the policy period.")
            key = person_key(data["employee_id"], data["relation"], data["name"])
            if key in seen:
                raise RowError(f"{data['name']} appears twice in this file.")
            if key in pending:
                raise RowError(f"{data['name']} is already in a list waiting for the insurer.")
            history = periods.get(key, [])
            current = next((m for m in history if m.left_on is None), None)
            if action == ADD:
                if current:
                    raise RowError(f"{data['name']} is already covered.")
                if any(m.left_on >= day for m in history):
                    raise RowError(f"{data['name']} is still covered on that date.")
            else:
                if not current:
                    raise RowError(f"{data['name']} is not on the member list.")
                if day < current.joined_on:
                    raise RowError(f"{data['name']} joined after that date.")
                data["date_of_birth"] = current.date_of_birth
            seen.add(key)
            parsed.append((number, MemberChange(action=action, effective_on=day, **data)))
        except RowError as error:
            errors.append(f"Row {number}: {error}")
    _raise_if(errors)

    changes = [change for _, change in parsed]
    joining = {}
    for change in changes:
        if change.relation == Relation.SELF and change.action == ADD:
            joining[change.employee_id.casefold()] = change.effective_on
    leaving = {c.employee_id.casefold(): c for c in changes
               if c.relation == Relation.SELF and c.action == REMOVE}
    employees = {}
    for member in policy.members.filter(relation=Relation.SELF, left_on__isnull=True):
        employees[member.employee_id.casefold()] = member.joined_on
    for number, change in parsed:
        code = change.employee_id.casefold()
        if change.relation == Relation.SELF:
            continue
        if change.action == ADD:
            since = joining.get(code, None if code in leaving else employees.get(code))
            if since is None:
                errors.append(f"Row {number}: {change.name}'s employee ({change.employee_id}) is not covered.")
            elif change.effective_on < since:
                errors.append(f"Row {number}: {change.name} cannot be covered before the employee.")
        elif code in leaving and change.effective_on > leaving[code].effective_on:
            errors.append(f"Row {number}: {change.name} cannot stay covered after the employee leaves.")
    _raise_if(errors)

    # Family members leave with the employee even when HR lists only the employee.
    for member in policy.members.filter(left_on__isnull=True).exclude(relation=Relation.SELF):
        employee = leaving.get(member.employee_id.casefold())
        if employee and member.key not in seen:
            if member.key in pending or member.joined_on > employee.effective_on:
                errors.append(f"{member.name} ({member.employee_id}) must be sorted out before "
                              "the employee can be removed.")
                continue
            changes.append(MemberChange(
                action=REMOVE, effective_on=employee.effective_on, employee_id=member.employee_id,
                name=member.name, relation=member.relation, date_of_birth=member.date_of_birth))
    _raise_if(errors)
    return changes


def _locked(policy):
    policy = Policy.objects.select_for_update().get(pk=policy.pk)
    if policy.line != Line.GROUP_HEALTH:
        raise ValidationError("Member lists are only for group health policies.")
    if policy.cancelled_on:
        raise ValidationError("This policy is cancelled.")
    return policy


def _save_list(policy, changes, user):
    member_list = MemberList.objects.create(policy=policy, created_by=user)
    for change in changes:
        change.member_list = member_list
    MemberChange.objects.bulk_create(changes)
    audit(user, "Member list added", member_list, summary(changes))
    return member_list


def summary(changes):
    joined = sum(c.action == ADD for c in changes)
    return f"{joined} joining, {len(changes) - joined} leaving"


@transaction.atomic
def upload_changes(policy, raw, user):
    policy = _locked(policy)
    changes = _check_changes(policy, _read(raw, CHANGE_COLUMNS))
    return _save_list(policy, changes, user)


@transaction.atomic
def copy_from_last_policy(policy, user):
    policy = _locked(policy)
    old = policy.renewed_from
    if not old or policy.members.exists() or any(m.is_open for m in policy.member_lists.all()):
        raise ValidationError("Members can only be copied once, into a renewed policy.")
    members = old.members.covered_on(old.end)
    if not members:
        raise ValidationError("The last policy has no members to copy.")
    return _save_list(policy, [
        MemberChange(action=ADD, effective_on=policy.start, employee_id=m.employee_id, name=m.name,
                     relation=m.relation, date_of_birth=m.date_of_birth) for m in members
    ], user)


def _open_list(pk):
    member_list = MemberList.objects.select_for_update().get(pk=pk)
    if not member_list.is_open:
        raise ValidationError("This list is already closed.")
    return member_list


@transaction.atomic
def mark_sent(member_list, user):
    member_list = _open_list(member_list.pk)
    member_list.status, member_list.sent_at = MemberList.Status.SENT, timezone.now()
    member_list.save()
    audit(user, "Member list sent", member_list)


@transaction.atomic
def withdraw(member_list, user):
    member_list = _open_list(member_list.pk)
    member_list.status = MemberList.Status.WITHDRAWN
    member_list.save()
    audit(user, "Member list withdrawn", member_list)


@transaction.atomic
def confirm(member_list, user, *, insurer_ref, premium_change, gst_rate, declined=()):
    """Apply what the insurer accepted: members, premium, commission and deposit together."""
    policy = _locked(member_list.policy)
    member_list = _open_list(member_list.pk)
    if member_list.status != MemberList.Status.SENT:
        raise ValidationError("Mark the list as sent to the insurer first.")
    changes = list(member_list.changes.all())
    declined = set(declined)
    accepted = [c for c in changes if c.pk not in declined]
    if not accepted:
        raise ValidationError("Every row is declined. Withdraw the list instead.")

    # An employee and their family must not end up half in, half out.
    refused = {(c.employee_id.casefold(), c.action) for c in changes
               if c.pk in declined and c.relation == Relation.SELF}
    kept_family = {(c.employee_id.casefold()) for c in changes
                   if c.pk in declined and c.relation != Relation.SELF and c.action == REMOVE}
    for change in accepted:
        code = change.employee_id.casefold()
        if change.relation != Relation.SELF and change.action == ADD and (code, ADD) in refused:
            raise ValidationError(f"{change.name} cannot be accepted: employee {change.employee_id} is declined.")
        if change.relation == Relation.SELF and change.action == REMOVE and code in kept_family:
            raise ValidationError(f"Employee {change.employee_id} is leaving, so their family cannot stay covered.")

    for change in accepted:
        if change.action == REMOVE:
            member = next(m for m in policy.members.filter(
                employee_id__iexact=change.employee_id, relation=change.relation,
                left_on__isnull=True) if m.key == change.key)
            member.left_on = change.effective_on
            member.save(update_fields=["left_on"])
    Member.objects.bulk_create(
        Member(policy=policy, employee_id=c.employee_id, name=c.name, relation=c.relation,
               date_of_birth=c.date_of_birth, joined_on=c.effective_on)
        for c in accepted if c.action == ADD
    )
    member_list.changes.filter(pk__in=declined).update(declined=True)

    endorsement = Endorsement(
        policy=policy, recorded_by=user, premium_change=premium_change,
        effective_on=min(c.effective_on for c in accepted),
        description=f"Members: {summary(accepted)}. Insurer ref {insurer_ref}",
    )
    endorsement.full_clean()
    endorsement.save()
    total = premium_change + percent_of(premium_change, gst_rate)
    if total:
        CashEntry.objects.create(
            policy=policy, kind=CashEntry.Kind.PREMIUM, amount=-total, member_list=member_list,
            reference=f"Insurer ref {insurer_ref}, including GST", recorded_by=user)
    member_list.status = MemberList.Status.CONFIRMED
    member_list.insurer_ref, member_list.endorsement = insurer_ref, endorsement
    member_list.save()
    audit(user, "Member list confirmed", member_list,
          f"{summary(accepted)}, {len(changes) - len(accepted)} declined, deposit {-total:+}")


def compare(policy, raw):
    """Differences between our members today and the insurer's own list."""
    errors, theirs = [], {}
    for number, row in _read(raw, PERSON_COLUMNS):
        try:
            data = _person(row, need_birth_date=False)
            theirs[person_key(data["employee_id"], data["relation"], data["name"])] = data
        except RowError as error:
            errors.append(f"Row {number}: {error}")
    _raise_if(errors)
    ours = {m.key: m for m in policy.members.covered_on(timezone.localdate())}
    missing = {k: m for k, m in ours.items() if k not in theirs}
    extra = {k: d for k, d in theirs.items() if k not in ours}
    different = []
    for key, member in list(missing.items()):
        # Same employee and birth date, but the name or relation is written differently.
        twin = next((k for k, d in extra.items()
                     if k[0] == key[0] and d["date_of_birth"] == member.date_of_birth), None)
        if twin:
            data = extra.pop(twin)
            del missing[key]
            different.append((member, f"Insurer has “{data['name']}”, {data['relation'].label.lower()}"))
    for key in ours.keys() & theirs.keys():
        born = theirs[key]["date_of_birth"]
        if born and born != ours[key].date_of_birth:
            different.append((ours[key], f"Insurer has date of birth {born:%d %b %Y}"))
    return {
        "missing": list(missing.values()),
        "extra": [{**d, "relation": d["relation"].label} for d in extra.values()],
        "different": sorted(different, key=lambda pair: pair[0].employee_id),
        "matched": len(ours.keys() & theirs.keys()),
    }


def safe_cell(value):
    """Stop names such as “=HYPERLINK(…)” from running as formulas in Excel."""
    text = str(value)
    return f"'{text}" if text[:1] in "=+-@\t\r" else text
