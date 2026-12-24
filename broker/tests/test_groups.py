import csv
import io
from decimal import Decimal as D

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile

from broker import groups, services
from broker.models import (
    CashEntry,
    CommissionRule,
    Endorsement,
    Line,
    Member,
    MemberList,
)

from .test_broker import Base

HEAD = "action,employee_id,name,relation,date_of_birth,effective_on\n"


class GroupBase(Base):
    def setUp(self):
        super().setUp()
        CommissionRule.objects.create(insurer=self.insurer, line=Line.GROUP_HEALTH, rate=10,
                                      effective_from=self.day(-900))
        self.group = self.policy("G1", start=-100, quote=self.quote(100000, line=Line.GROUP_HEALTH, seller=None))

    def rows(self, *rows):
        lines = []
        for action, code, name, relation, day in rows:
            lines.append(f"{action},{code},{name},{relation},05/03/1990,{self.day(day):%d/%m/%Y}")
        return (HEAD + "\n".join(lines)).encode()

    def upload(self, *rows):
        return groups.upload_changes(self.group, self.rows(*rows), self.sales)

    def confirm(self, item, premium=0, gst=18, declined=()):
        groups.mark_sent(item, self.sales)
        groups.confirm(item, self.sales, insurer_ref="END1", premium_change=D(premium),
                       gst_rate=D(gst), declined=declined)

    def opening(self):
        self.confirm(self.upload(
            ("add", "E1", "Asha", "self", -100), ("add", "E1", "Vik", "husband", -100),
            ("add", "E2", "Binu", "Employee", -100)))

    def names(self, day=0):
        return set(self.group.members.covered_on(self.day(day)).values_list("name", flat=True))

    def assertRejected(self, text, *rows):
        before = MemberList.objects.count()
        with self.assertRaises(ValidationError) as caught:
            self.upload(*rows)
        self.assertIn(text, " ".join(caught.exception.messages))
        self.assertEqual(MemberList.objects.count(), before)


class UploadTests(GroupBase):
    def test_nothing_changes_until_insurer_confirms(self):
        item = self.upload(("add", "E1", "Asha", "self", -100))
        self.assertEqual(self.names(), set())
        with self.assertRaisesMessage(ValidationError, "sent"):
            groups.confirm(item, self.sales, insurer_ref="x", premium_change=D(0), gst_rate=D(18))
        self.confirm(item)
        self.assertEqual(self.names(), {"Asha"})

    def test_rejects_bad_rows(self):
        self.opening()
        for text, row in (
            ("already covered", ("add", "e1", "ASHA", "self", 0)),
            ("outside the policy", ("add", "E9", "New", "self", -101)),
            ("not on the member list", ("remove", "E9", "New", "self", 0)),
            ("employee (E9) is not covered", ("add", "E9", "Kid", "child", 0)),
            ("not known", ("add", "E1", "Kid", "cousin", 0)),
            ("add or remove", ("change", "E1", "Asha", "self", 0)),
            ("employee ID and name", ("add", "", "Asha", "self", 0)),
        ):
            with self.subTest(text):
                self.assertRejected(text, row)
        new = ("add", "E3", "Chandra", "self", 0)
        self.assertRejected("twice", new, new)
        self.upload(new)
        self.assertRejected("waiting for the insurer", new)

    def test_every_bad_row_is_reported(self):
        with self.assertRaises(ValidationError) as caught:
            self.upload(("x", "E1", "A", "self", 0), ("add", "E2", "B", "self", 0), ("add", "", "", "self", 0))
        self.assertEqual([m[:5] for m in caught.exception.messages], ["Row 2", "Row 4"])

    def test_bad_files(self):
        for raw in (b"", b"name\nx", HEAD.encode(), b"\xff\xfe\x00",
                    (HEAD + "add,E1,A,self,1990-13-45,2026-01-01").encode(),
                    (HEAD + f"add,E1,A,self,{self.day(1)},{self.today}").encode()):
            with self.subTest(raw), self.assertRaises(ValidationError):
                groups.upload_changes(self.group, raw, self.sales)

    def test_only_active_group_policies(self):
        motor = self.policy("M1")
        with self.assertRaisesMessage(ValidationError, "only for group"):
            groups.upload_changes(motor, self.rows(("add", "E1", "A", "self", 0)), self.sales)
        Endorsement.objects.create(policy=self.group, kind="cancel", effective_on=self.today,
                                   description="x", recorded_by=self.sales)
        self.assertRejected("cancelled", ("add", "E1", "A", "self", 0))


class ConfirmTests(GroupBase):
    def test_family_leaves_with_employee_and_last_day_is_covered(self):
        self.opening()
        item = self.upload(("remove", "E1", "Asha", "self", 0))
        self.assertEqual(item.changes.count(), 2)
        self.confirm(item, premium=-1000)
        self.assertEqual(self.names(0), {"Asha", "Vik", "Binu"})
        self.assertEqual(self.names(1), {"Binu"})
        self.assertRejected("still covered", ("add", "E1", "Asha", "self", 0))
        self.confirm(self.upload(("add", "E1", "Asha", "self", 10)))
        self.assertEqual(self.names(10), {"Asha", "Binu"})
        self.assertEqual(Member.objects.filter(name="Asha").count(), 2)

    def test_money_moves_together(self):
        self.opening()
        CashEntry.objects.create(policy=self.group, kind="deposit", amount=5000, reference="U",
                                 recorded_by=self.accounts)
        self.confirm(self.upload(("add", "E3", "Chandra", "self", 0)), premium=1000)
        self.assertEqual(self.group.cd_balance, D("3820.00"))
        self.assertEqual(self.group.current_premium, D("101000.00"))
        self.assertEqual(self.group.commission_expected, D("10100.00"))
        self.confirm(self.upload(("remove", "E3", "Chandra", "self", 5)), premium=-500)
        self.assertEqual(self.group.cd_balance, D("4410.00"))

    def test_failed_confirmation_changes_nothing(self):
        self.opening()
        item = self.upload(("remove", "E2", "Binu", "self", -1))
        with self.assertRaisesMessage(ValidationError, "more than the premium"):
            self.confirm(item, premium=-999999)
        self.assertEqual(self.names(), {"Asha", "Vik", "Binu"})
        self.assertEqual(self.group.cd_balance, 0)
        item.refresh_from_db()
        self.assertEqual(item.status, "sent")

    def test_cannot_confirm_twice_or_after_withdrawing(self):
        item = self.upload(("add", "E1", "Asha", "self", 0))
        self.confirm(item)
        with self.assertRaisesMessage(ValidationError, "closed"):
            self.confirm(item)
        other = self.upload(("add", "E2", "Binu", "self", 0))
        groups.withdraw(other, self.sales)
        with self.assertRaisesMessage(ValidationError, "closed"):
            self.confirm(other)
        self.upload(("add", "E2", "Binu", "self", 0))

    def test_declined_rows(self):
        item = self.upload(("add", "E1", "Asha", "self", 0), ("add", "E1", "Vik", "spouse", 0),
                           ("add", "E2", "Binu", "self", 0))
        ids = {c.name: c.pk for c in item.changes.all()}
        for declined, text in (({ids["Asha"]}, "is declined"), (set(ids.values()), "Every row")):
            with self.assertRaisesMessage(ValidationError, text):
                self.confirm(item, declined=declined)
        self.confirm(item, declined={ids["Vik"]})
        self.assertEqual(self.names(), {"Asha", "Binu"})
        leaving = self.upload(("remove", "E1", "Asha", "self", 0))
        self.assertEqual(leaving.changes.count(), 1)

    def test_family_cannot_stay_when_employee_goes(self):
        self.opening()
        item = self.upload(("remove", "E1", "Asha", "self", 0))
        with self.assertRaisesMessage(ValidationError, "cannot stay"):
            self.confirm(item, declined={item.changes.get(name="Vik").pk})

    def test_copy_to_renewed_policy(self):
        self.opening()
        self.confirm(self.upload(("remove", "E2", "Binu", "self", 5)))
        new = self.policy("G2", start=0, quote=self.quote(line=Line.GROUP_HEALTH, seller=None))
        new.renewed_from = self.group
        new.save()
        item = groups.copy_from_last_policy(new, self.sales)
        self.assertEqual({c.name for c in item.changes.all()}, {"Asha", "Vik"})
        with self.assertRaises(ValidationError):
            groups.copy_from_last_policy(new, self.sales)


class CompareTests(GroupBase):
    def test_differences(self):
        self.opening()
        raw = (b"employee_id,name,relation,date_of_birth\ne1,asha,self,05/03/1990\n"
               b"E1,Vikram,spouse,1990-03-05\nE7,Ghost,self,\n")
        r = groups.compare(self.group, raw)
        self.assertEqual((r["matched"], [m.name for m in r["missing"]], [d["name"] for d in r["extra"]]),
                         (1, ["Binu"], ["Ghost"]))
        self.assertIn("Vikram", r["different"][0][1])
        r = groups.compare(self.group, b"employee_id,name,relation,date_of_birth\nE1,Asha,self,06/03/1990\n")
        self.assertIn("06 Mar 1990", r["different"][0][1])


class GroupPageTests(GroupBase):
    def test_screens(self):
        c = self.client
        c.force_login(self.sales)
        base = f"/groups/{self.group.pk}/"
        self.assertEqual(c.get(base + "deposit/").status_code, 403)
        c.force_login(self.accounts)
        c.post(base + "deposit/", {"kind": "deposit", "on": self.today, "amount": 1000, "reference": "UTR"})
        self.assertContains(c.post(base + "deposit/", {"kind": "deposit", "on": self.today, "amount": -5,
                                                       "reference": "x"}), "above zero")
        self.assertContains(c.post(base + "deposit/", {"kind": "premium", "on": self.today, "amount": 5,
                                                       "reference": "x"}), "valid choice")
        c.post(base + "alert/", {"cd_alert_below": 500})
        self.assertNotContains(c.get("/"), "cash deposit is down")
        file = SimpleUploadedFile("m.csv", self.rows(("add", "E1", "=1+1", "self", 0)))
        r = c.post(base + "upload/", {"file": file}, follow=True)
        item = MemberList.objects.get()
        self.assertContains(r, "1 joining, 0 leaving")
        text = c.get(f"/member-lists/{item.pk}/file.csv").content.decode("utf-8-sig")
        self.assertEqual(list(csv.reader(io.StringIO(text)))[1][2], "'=1+1")
        c.post(f"/member-lists/{item.pk}/sent/")
        r = c.post(f"/member-lists/{item.pk}/", {"insurer_ref": "E", "premium_change": 500, "gst_rate": 18},
                   follow=True)
        self.assertContains(r, "₹410")
        self.assertContains(c.get("/"), "cash deposit is down")
        file = SimpleUploadedFile("m.csv", b"employee_id,name,relation,date_of_birth\nE9,Z,self,\n")
        self.assertContains(c.post(base + "compare/", {"file": file}), "Missing at insurer")
        for url in ("/groups/", base, base + "?all=1&q=e1", base + "members.csv", "/groups/sample.csv",
                    base + "upload/", f"/policies/{self.group.pk}/", f"/member-lists/{item.pk}/"):
            self.assertEqual(c.get(url).status_code, 200, url)
        self.assertEqual(c.get(f"/groups/{self.policy('M9').pk}/").status_code, 404)
        self.assertTrue(services.is_finance(self.accounts))
