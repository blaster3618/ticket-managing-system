"""Validated attachments in private local storage; no antivirus scanning."""

import io
import re
import uuid
import warnings
import zipfile
from pathlib import Path
from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Q, Sum
from django.http import FileResponse, Http404
from PIL import Image
from pypdf import PdfReader
from accounts.permissions import is_support
from .models import Attachment, Message, Ticket
from .permissions import visible_tickets
from .workflow import _case_actor

from .upload_policies import effective_policy, MB
from .file_types import MIMES, PREVIEW_TYPES


def enforce_file_policy(name, size, policy):
    if Path(name).suffix.lower() not in policy["accept"].split(","):
        raise ValidationError("This file type is not allowed by the case upload policy.")
    if size <= 0 or size > policy["max_file_mb"] * MB:
        raise ValidationError(f'Each file must contain data and be at most {policy["max_file_mb"]} MB.')


def validate_file(uploaded, policy=None):
    policy = policy or effective_policy()
    maximum = policy["max_file_mb"] * MB
    name = Path(uploaded.name.replace("\\", "/")).name
    suffix = Path(name).suffix.lower()
    expected = MIMES.get(suffix)
    if not expected or len(name) > 255 or any(ord(c) < 32 for c in name):
        raise ValidationError("Choose a supported file type with a valid filename.")
    enforce_file_policy(name, uploaded.size, policy)
    declared = (uploaded.content_type or "").split(";")[0].lower()
    aliases = {
        ".csv": {"text/plain", "application/vnd.ms-excel"},
        ".xml": {"text/xml"},
        ".rtf": {"text/rtf"},
        ".zip": {"application/x-zip-compressed"},
        ".rar": {"application/x-rar-compressed"},
        ".wav": {"audio/x-wav", "audio/vnd.wave"},
        ".m4a": {"audio/x-m4a"},
        ".ogg": {"application/ogg"},
        ".mp3": {"audio/mp3"},
        ".bmp": {"image/x-ms-bmp"},
        ".avi": {"video/avi"},
    }
    if declared not in {expected, "", "application/octet-stream", *aliases.get(suffix, set())}:
        raise ValidationError("The declared file type does not match its extension.")
    data = uploaded.read(maximum + 1)
    uploaded.seek(0)
    if not data or len(data) > maximum:
        raise ValidationError("Invalid file size.")
    try:
        if suffix in {".txt", ".log", ".csv", ".json", ".xml"}:
            text = data.decode("utf-8-sig")
            if any(ord(c) < 32 and c not in "\t\n\r" for c in text) or re.search(
                r"<(?:!doctype|html|script|svg|iframe|object|embed)\b", text, re.I
            ):
                raise ValueError("Not plain text")
        elif expected.startswith("image/"):
            with warnings.catch_warnings():
                warnings.simplefilter("error", Image.DecompressionBombWarning)
                with Image.open(io.BytesIO(data)) as image:
                    if Image.MIME.get(image.format) != expected:
                        raise ValueError("Image mismatch")
                    image.verify()
        elif suffix == ".pdf":
            if not data.startswith(b"%PDF-") or b"%%EOF" not in data[-1024:]:
                raise ValueError("PDF signature")
            reader = PdfReader(io.BytesIO(data), strict=True)
            if reader.is_encrypted:
                raise ValueError("Encrypted PDF cannot be inspected")
            if not reader.pages:
                raise ValueError("Empty PDF")
        elif suffix in {".zip", ".docx", ".xlsx", ".pptx", ".odt", ".ods", ".odp"}:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                entries = archive.infolist()
                if any(item.flag_bits & 1 for item in entries):
                    raise ValueError("Encrypted archive")
                if len(entries) > 10000 or sum(item.file_size for item in entries) > 500 * MB:
                    raise ValueError("Archive exceeds inspection limits")
                names = set(archive.namelist())
                required = {
                    ".docx": "word/document.xml",
                    ".xlsx": "xl/workbook.xml",
                    ".pptx": "ppt/presentation.xml",
                    ".odt": "content.xml",
                    ".ods": "content.xml",
                    ".odp": "content.xml",
                }.get(suffix)
                if required and required not in names:
                    raise ValueError("Document mismatch")
        elif suffix in {".doc", ".xls", ".ppt"}:
            if not data.startswith(bytes.fromhex("d0cf11e0a1b11ae1")):
                raise ValueError("Office signature")
        elif suffix == ".rtf":
            if not data.startswith(b"{\\rtf"):
                raise ValueError("RTF signature")
        elif suffix == ".7z":
            if not data.startswith(bytes.fromhex("377abcaf271c")):
                raise ValueError("7z signature")
        elif suffix == ".rar":
            if not data.startswith(b"Rar!\x1a\x07"):
                raise ValueError("RAR signature")
        elif suffix in {".mp4", ".m4a", ".mov"}:
            if data[4:8] not in {b"ftyp", b"moov", b"mdat", b"wide"}:
                raise ValueError("Media signature")
        elif suffix in {".wav", ".avi"}:
            if data[:4] != b"RIFF" or data[8:12] != (b"WAVE" if suffix == ".wav" else b"AVI "):
                raise ValueError("Media signature")
        elif suffix == ".mp3":
            if not (data.startswith(b"ID3") or (len(data) > 1 and data[0] == 255 and data[1] & 224 == 224)):
                raise ValueError("MP3 signature")
        elif suffix == ".ogg":
            if not data.startswith(b"OggS"):
                raise ValueError("OGG signature")
        elif suffix == ".webm":
            if not data.startswith(bytes.fromhex("1a45dfa3")):
                raise ValueError("WebM signature")
    except Exception as error:
        raise ValidationError("File contents do not match an accepted, readable format.") from error
    return name, expected, data


def private_path(key):
    if not re.fullmatch(r"[0-9a-f]{32}", key):
        raise ValueError("Invalid private storage key")
    return Path(settings.PRIVATE_ATTACHMENT_ROOT) / key


def write_private_file(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as target:
        target.write(data)


def visible_attachments(actor):
    items = Attachment.objects.filter(ticket__in=visible_tickets(actor)).select_related("message", "ticket")
    return items if is_support(actor) else items.filter(Q(message__isnull=True) | Q(message__visibility="public"))


def _finish_upload(item, actor):
    path = private_path(item.storage_key)
    status = "approved" if path.is_file() and path.stat().st_size == item.size else "storage_failed"
    try:
        updated = Attachment.objects.filter(pk=item.pk, scan_status="pending").update(scan_status=status)
        if not updated:
            path.unlink(missing_ok=True)
    except Exception:
        path.unlink(missing_ok=True)
        raise
    item.scan_status = status
    if status == "storage_failed":
        path.unlink(missing_ok=True)
    if updated:
        from accounts.audit import record

        record(
            'file_uploaded' if status == 'approved' else 'file_upload_failed',
            actor=actor,
            target_type='attachment',
            target_id=item.pk,
            ticket_id=item.ticket_id,
            outcome='success' if status == 'approved' else 'failure',
            details={'filename': item.original_filename, 'size': item.size, 'status': status},
        )
    return item


def upload_attachment(actor, ticket_id, message_id_or_none, uploaded_file):
    # Check parent access before parsing or touching storage.
    visible_ticket = visible_tickets(actor).filter(pk=ticket_id).first()
    if not visible_ticket:
        raise PermissionDenied
    if message_id_or_none is not None:
        message = Message.objects.filter(pk=message_id_or_none, ticket_id=ticket_id).first()
        if not message or (message.visibility == "internal" and not is_support(actor)):
            raise PermissionDenied
    name, mime, data = validate_file(uploaded_file, effective_policy(visible_ticket))
    with transaction.atomic():
        actor, ticket = _case_actor(actor, ticket_id)
        if ticket.is_finished:
            raise ValidationError("This case is closed. Create a new case for further assistance.")
        policy = effective_policy(ticket)
        enforce_file_policy(name, len(data), policy)
        stored = Attachment.objects.filter(ticket=ticket).exclude(scan_status__in=["rejected", "storage_failed"])
        # Case-level batches are checked by the caller; only a message has persistent siblings.
        if message_id_or_none is not None:
            siblings = stored.filter(message_id=message_id_or_none)
            if (
                siblings.count() >= policy["max_files"]
                or (siblings.aggregate(total=Sum("size"))["total"] or 0) + len(data) > policy["max_batch_mb"] * MB
            ):
                raise ValidationError(
                    f'At most {policy["max_files"]} files and {policy["max_batch_mb"]} MB are allowed per message.'
                )
        if (
            policy["max_case_mb"]
            and (stored.aggregate(total=Sum("size"))["total"] or 0) + len(data) > policy["max_case_mb"] * MB
        ):
            raise ValidationError("This case has reached its storage quota. Ask support to review its upload policy.")
        item = Attachment.objects.create(
            ticket=ticket,
            message_id=message_id_or_none,
            uploader=actor,
            storage_key=uuid.uuid4().hex,
            original_filename=name,
            content_type=mime,
            size=len(data),
        )
    path = private_path(item.storage_key)
    try:
        write_private_file(path, data)
    except OSError:
        path.unlink(missing_ok=True)
        item.scan_status = "storage_failed"
        item.save(update_fields=["scan_status"])
        from accounts.audit import record

        record(
            'file_upload_failed',
            actor=actor,
            target_type='attachment',
            target_id=item.pk,
            ticket_id=item.ticket_id,
            outcome='failure',
            details={'filename': item.original_filename, 'size': item.size, 'status': item.scan_status},
        )
        return item
    item = _finish_upload(item, actor)
    return item


def retry_attachment(actor, attachment_id):
    item = visible_attachments(actor).filter(pk=attachment_id).first()
    if not item:
        raise Http404
    if item.ticket.archived_at:
        raise ValidationError("Restore the archived case before retrying its files.")
    if not private_path(item.storage_key).is_file():
        raise ValidationError("File data is unavailable. Select and upload the file again.")
    if not Attachment.objects.filter(pk=item.pk, scan_status="scan_failed").update(scan_status="pending"):
        raise ValidationError("Only unavailable uploads may be retried.")
    item.scan_status = "pending"
    return _finish_upload(item, actor)


def download_attachment(actor, attachment_id, *, preview=False):
    item = visible_attachments(actor).filter(pk=attachment_id, scan_status="approved").first()
    if not item:
        raise Http404
    try:
        source = private_path(item.storage_key).open("rb")
    except OSError:
        raise Http404
    preview = preview and item.content_type in PREVIEW_TYPES
    response = FileResponse(
        source, as_attachment=not preview, filename=item.original_filename, content_type=item.content_type
    )
    response["X-Content-Type-Options"] = "nosniff"
    response["Cache-Control"] = "private, no-store"
    if preview:
        response["Content-Security-Policy"] = "sandbox; default-src 'none'; frame-ancestors 'self'"
    from accounts.audit import record

    record(
        'file_previewed' if preview else 'file_downloaded',
        actor=actor,
        target_type='attachment',
        target_id=item.pk,
        ticket_id=item.ticket_id,
        details={'filename': item.original_filename, 'size': item.size},
    )
    return response
