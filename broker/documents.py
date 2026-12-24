"""Checking, storing and deleting client files."""
import zipfile
from pathlib import Path

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils.text import get_valid_filename

from .models import Document
from .services import audit

MAX_MB = 10
MAX_FILES = 10
OFFICE = "application/vnd.openxmlformats-officedocument."
TYPES = {
    ".pdf": "application/pdf",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".docx": OFFICE + "wordprocessingml.document",
    ".xlsx": OFFICE + "spreadsheetml.sheet",
}
SIGNATURES = {
    "application/pdf": b"%PDF-", "image/jpeg": b"\xff\xd8\xff", "image/png": b"\x89PNG\r\n\x1a\n",
}
# Safe to show in the browser. Anything else is downloaded.
VIEWABLE = set(SIGNATURES)


def _office_ok(upload, folder):
    try:
        with zipfile.ZipFile(upload) as archive:
            names = archive.namelist()
    except zipfile.BadZipFile:
        return False
    return (
        "[Content_Types].xml" in names
        and any(n.startswith(folder) for n in names)
        and not any("vbaproject" in n.lower() for n in names)
    )


def check(upload):
    """Content type of an acceptable file. Trusts the bytes, not the browser or the name."""
    extension = Path(upload.name).suffix.lower()
    content_type = TYPES.get(extension)
    if not content_type:
        raise ValidationError(f"{upload.name}: this file type is not accepted.")
    if upload.size > MAX_MB * 1024 * 1024:
        raise ValidationError(f"{upload.name}: larger than {MAX_MB} MB.")
    upload.seek(0)
    if content_type in SIGNATURES:
        valid = upload.read(8).startswith(SIGNATURES[content_type])
    else:
        valid = _office_ok(upload, "word/" if extension == ".docx" else "xl/")
    upload.seek(0)
    if not valid:
        raise ValidationError(f"{upload.name}: the contents do not match the file type.")
    return content_type


def _short_name(name):
    path = Path(get_valid_filename(Path(name).name))
    return path.stem[: 150 - len(path.suffix)] + path.suffix


def save(owner_type, owner, kind, files, user):
    """Store files from check(). All or none are recorded."""
    stored = []
    try:
        with transaction.atomic():
            for upload, content_type in files:
                document = Document(kind=kind, name=_short_name(upload.name), size=upload.size,
                                    content_type=content_type, uploaded_by=user, **{owner_type: owner})
                document.file.save(upload.name, upload, save=False)
                stored.append(document.file)
                document.save()
                audit(user, "Document added", document, f"{document.get_kind_display()}, {owner_type}: {owner}")
    except Exception:
        for file in stored:
            file.storage.delete(file.name)
        raise


@transaction.atomic
def delete(document, user):
    file = document.file
    audit(user, "Document deleted", document,
          f"{document.get_kind_display()}, {document.owner_type}: {document.owner}")
    document.delete()
    transaction.on_commit(lambda: file.storage.delete(file.name))


def for_client(client):
    """Every document about a client, wherever it was attached."""
    return Document.objects.filter(
        Q(client=client) | Q(lead__client=client) | Q(policy__client=client)
        | Q(claim__policy__client=client)
    ).select_related("client", "lead__client", "policy", "claim", "uploaded_by")
