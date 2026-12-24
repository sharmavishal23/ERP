import io
import shutil
import tempfile
import zipfile
from pathlib import Path
from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, transaction
from django.test import override_settings

from broker import documents
from broker.models import AuditEvent, Document

from .test_broker import Base

PDF = b"%PDF-1.4 test"
PNG = b"\x89PNG\r\n\x1a\n rest"


def office(*names):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name in ("[Content_Types].xml", *names):
            archive.writestr(name, "x")
    return buffer.getvalue()


class DocumentTests(Base):
    def setUp(self):
        super().setUp()
        self.folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.folder)
        setting = override_settings(MEDIA_ROOT=self.folder)
        setting.enable()
        self.addCleanup(setting.disable)
        self.item = self.policy()
        self.url = f"/documents/add/policy/{self.item.pk}/"
        self.client.force_login(self.sales)

    def send(self, *files, url=None, **data):
        return self.client.post(url or self.url, {
            "kind": "policy", "files": [SimpleUploadedFile(n, b) for n, b in files], **data})

    def on_disk(self):
        return [p for p in Path(self.folder).rglob("*") if p.is_file()]

    def test_upload_and_open(self):
        self.assertRedirects(self.send(("My policy.pdf", PDF), ("photo.PNG", PNG)),
                             f"/policies/{self.item.pk}/")
        document = Document.objects.get(name="My_policy.pdf")
        self.assertNotIn("policy", self.on_disk()[0].name)
        self.assertEqual(self.on_disk()[0].stat().st_mode & 0o777, 0o600)
        r = self.client.get(f"/documents/{document.pk}/")
        self.assertEqual(b"".join(r.streaming_content), PDF)
        self.assertEqual((r["Content-Type"], r["X-Content-Type-Options"]), ("application/pdf", "nosniff"))
        self.assertIn("no-store", r["Cache-Control"])
        self.assertTrue(r["Content-Disposition"].startswith("inline"))
        self.assertTrue(AuditEvent.objects.filter(action="Document opened").exists())

    def test_office_files_download(self):
        self.send(("list.xlsx", office("xl/workbook.xml")))
        r = self.client.get(f"/documents/{Document.objects.get().pk}/")
        self.assertTrue(r["Content-Disposition"].startswith("attachment"))
        r.close()

    def test_refuses_unsafe_files(self):
        for name, body in (
            ("page.html", b"<script>"), ("run.exe", b"MZ"), ("none", PDF), ("x.svg", b"<svg>"),
            ("fake.pdf", b"<script>alert(1)</script>"), ("fake.png", b"GIF89a"),
            ("fake.docx", b"not a zip"), ("macro.docx", office("word/a.xml", "word/vbaProject.bin")),
            ("sheet.docx", office("xl/workbook.xml")), ("empty.pdf", b""),
        ):
            with self.subTest(name):
                self.assertEqual(self.send((name, body)).status_code, 200)
        self.assertEqual((Document.objects.count(), self.on_disk()), (0, []))

    def test_one_bad_file_stops_all_and_limits(self):
        self.assertContains(self.send(("a.pdf", PDF), ("b.exe", b"MZ")), "b.exe")
        with patch.object(documents, "MAX_MB", 0):
            self.assertContains(self.send(("a.pdf", PDF)), "larger than")
        self.assertContains(self.send(*[(f"{n}.pdf", PDF) for n in range(11)]), "up to 10 files")
        self.assertEqual(Document.objects.count(), 0)

    def test_failed_save_leaves_no_files(self):
        with patch.object(documents, "audit", side_effect=[None, RuntimeError]), self.assertRaises(RuntimeError):
            self.send(("a.pdf", PDF), ("b.pdf", PDF))
        self.assertEqual((Document.objects.count(), self.on_disk()), (0, []))

    def test_only_signed_in_staff_can_open(self):
        self.send(("a.pdf", PDF))
        url = f"/documents/{Document.objects.get().pk}/"
        self.client.logout()
        self.assertRedirects(self.client.get(url), f"/accounts/login/?next={url}")

    def test_only_managers_delete_and_file_is_removed(self):
        self.send(("a.pdf", PDF))
        url = f"/documents/{Document.objects.get().pk}/delete/"
        for user in (self.sales, self.accounts):
            self.client.force_login(user)
            self.assertEqual(self.client.post(url).status_code, 403)
        self.client.force_login(self.manager)
        self.assertEqual(self.client.get(url).status_code, 405)
        with self.captureOnCommitCallbacks(execute=True):
            self.assertRedirects(self.client.post(url), f"/policies/{self.item.pk}/")
        self.assertEqual((Document.objects.count(), self.on_disk()), (0, []))
        self.assertTrue(AuditEvent.objects.filter(action="Document deleted").exists())

    def test_missing_file_is_not_an_error_page(self):
        self.send(("a.pdf", PDF))
        self.on_disk()[0].unlink()
        self.assertEqual(self.client.get(f"/documents/{Document.objects.get().pk}/").status_code, 404)

    def test_client_page_shows_everything_and_nothing_of_others(self):
        claim = self.item.claims.create(loss_date=self.today, description="x")
        lead = self.buyer.leads.get()
        for owner, pk in (("client", self.buyer.pk), ("lead", lead.pk), ("policy", self.item.pk),
                          ("claim", claim.pk)):
            self.send((f"{owner}.pdf", PDF), url=f"/documents/add/{owner}/{pk}/")
            self.assertContains(self.client.get(
                f"/{'policies' if owner == 'policy' else owner + 's'}/{pk}/"), f"{owner}.pdf")
        page = self.client.get(f"/clients/{self.buyer.pk}/")
        for owner in Document.OWNERS:
            self.assertContains(page, f"{owner}.pdf")
        other = type(self.buyer).objects.create(name="Other", phone="1")
        self.assertContains(self.client.get(f"/clients/{other.pk}/"), "No documents yet")
        self.assertEqual(self.client.get("/documents/add/user/1/").status_code, 404)

    def test_document_needs_exactly_one_owner(self):
        for owners in ({}, {"client": self.buyer, "policy": self.item}):
            with self.assertRaises(IntegrityError), transaction.atomic():
                Document.objects.create(kind="other", name="x", size=1, uploaded_by=self.sales, **owners)
