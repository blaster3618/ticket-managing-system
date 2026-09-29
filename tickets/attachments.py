"""Private local storage; scanner errors always leave files unavailable."""
import io
import re
import subprocess
import time
import uuid
import warnings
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

from .upload_policies import effective_policy, MIB
MIMES = {".txt":"text/plain", ".png":"image/png", ".jpg":"image/jpeg", ".jpeg":"image/jpeg", ".pdf":"application/pdf"}


def enforce_file_policy(name, size, policy):
    if Path(name).suffix.lower() not in policy["accept"].split(","):
        raise ValidationError("This file type is not allowed by the case upload policy.")
    if size <= 0 or size > policy["max_file_mb"] * MIB:
        raise ValidationError(f'Each file must contain data and be at most {policy["max_file_mb"]} MiB.')


def validate_file(uploaded, policy=None):
    policy = policy or effective_policy()
    maximum = policy["max_file_mb"] * MIB
    name=Path(uploaded.name.replace("\\","/")).name
    suffix=Path(name).suffix.lower()
    expected=MIMES.get(suffix)
    if not expected or len(name)>255 or any(ord(c)<32 for c in name):
        raise ValidationError("Use a PNG, JPEG, PDF or plain-text file with a valid filename.")
    enforce_file_policy(name, uploaded.size, policy)
    if uploaded.content_type.split(";")[0].lower()!=expected:
        raise ValidationError("The declared file type does not match its extension.")
    data=uploaded.read(maximum+1);uploaded.seek(0)
    if not data or len(data)>maximum:raise ValidationError("Invalid file size.")
    try:
        if suffix==".txt":
            text=data.decode("utf-8-sig")
            if any(ord(c)<32 and c not in "\t\n\r" for c in text) or re.search(r"<(?:!doctype|html|script|svg|iframe|object|embed)\b",text,re.I):
                raise ValueError("Not plain text")
        elif suffix in {".png",".jpg",".jpeg"}:
            with warnings.catch_warnings():
                warnings.simplefilter("error",Image.DecompressionBombWarning)
                with Image.open(io.BytesIO(data)) as image:
                    if image.format != ("PNG" if suffix==".png" else "JPEG"):raise ValueError("Image mismatch")
                    image.verify()
        else:
            if not data.startswith(b"%PDF-") or b"%%EOF" not in data[-1024:]:raise ValueError("PDF signature")
            reader=PdfReader(io.BytesIO(data),strict=True)
            if reader.is_encrypted:raise ValueError("Encrypted PDF cannot be inspected")
            if not reader.pages:raise ValueError("Empty PDF")
    except Exception as error:
        raise ValidationError("File contents do not match an accepted, readable format.") from error
    return name,expected,data


def scan_file(path):
    command=[settings.CLAMSCAN_PATH,"--no-summary","--infected"]
    if settings.CLAMAV_DATABASE:
        database=Path(settings.CLAMAV_DATABASE)
        definitions=list(database.glob("daily.c?d"))
        if not definitions or max(item.stat().st_mtime for item in definitions)<time.time()-7*86400:return "scan_failed"
        command += ["--database",str(database)]
    command += [str(path)]
    try:
        result=subprocess.run(command,capture_output=True,timeout=settings.ATTACHMENT_SCAN_TIMEOUT,check=False,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    except (OSError,subprocess.TimeoutExpired):return "scan_failed"
    return {0:"approved",1:"rejected"}.get(result.returncode,"scan_failed")


def private_path(key):
    if not re.fullmatch(r"[0-9a-f]{32}",key):raise ValueError("Invalid private storage key")
    return Path(settings.PRIVATE_ATTACHMENT_ROOT)/key


def write_private_file(path,data):
    path.parent.mkdir(parents=True,exist_ok=True)
    with path.open("xb") as target:target.write(data)


def visible_attachments(actor):
    items=Attachment.objects.filter(ticket__in=visible_tickets(actor)).select_related("message","ticket")
    return items if is_support(actor) else items.filter(Q(message__isnull=True)|Q(message__visibility="public"))


def _finish_scan(item):
    path=private_path(item.storage_key)
    status=scan_file(path)
    try:
        Attachment.objects.filter(pk=item.pk,scan_status="pending").update(scan_status=status)
    except Exception:
        path.unlink(missing_ok=True)
        raise
    item.scan_status=status
    if status=="rejected":path.unlink(missing_ok=True)
    return item


def upload_attachment(actor,ticket_id,message_id_or_none,uploaded_file):
    # Check parent access before parsing or touching storage.
    visible_ticket = visible_tickets(actor).filter(pk=ticket_id).first()
    if not visible_ticket:raise PermissionDenied
    if message_id_or_none is not None:
        message=Message.objects.filter(pk=message_id_or_none,ticket_id=ticket_id).first()
        if not message or (message.visibility=="internal" and not is_support(actor)):raise PermissionDenied
    name,mime,data=validate_file(uploaded_file, effective_policy(visible_ticket))
    with transaction.atomic():
        actor,ticket=_case_actor(actor,ticket_id)
        policy = effective_policy(ticket)
        enforce_file_policy(name, len(data), policy)
        stored = Attachment.objects.filter(ticket=ticket).exclude(scan_status__in=["rejected","storage_failed"])
        siblings = stored.filter(message_id=message_id_or_none)
        if siblings.count() >= policy["max_files"] or (siblings.aggregate(total=Sum("size"))["total"] or 0) + len(data) > policy["max_batch_mb"] * MIB:
            raise ValidationError(f'At most {policy["max_files"]} files and {policy["max_batch_mb"]} MiB are allowed per submission or message.')
        if policy["max_case_mb"] and (stored.aggregate(total=Sum("size"))["total"] or 0) + len(data) > policy["max_case_mb"] * MIB:
            raise ValidationError("This case has reached its storage quota. Ask support to review its upload policy.")
        item=Attachment.objects.create(ticket=ticket,message_id=message_id_or_none,uploader=actor,storage_key=uuid.uuid4().hex,original_filename=name,content_type=mime,size=len(data))
    path=private_path(item.storage_key)
    try:write_private_file(path,data)
    except OSError:
        path.unlink(missing_ok=True)
        item.scan_status="storage_failed";item.save(update_fields=["scan_status"])
        return item
    return _finish_scan(item)


def retry_attachment(actor,attachment_id):
    item=visible_attachments(actor).filter(pk=attachment_id).first()
    if not item:raise Http404
    if not private_path(item.storage_key).is_file():raise ValidationError("File data is unavailable. Select and upload the file again.")
    if not Attachment.objects.filter(pk=item.pk,scan_status="scan_failed").update(scan_status="pending"):
        raise ValidationError("Only unavailable scans may be retried.")
    item.scan_status="pending"
    return _finish_scan(item)


def download_attachment(actor,attachment_id, *, preview=False):
    item=visible_attachments(actor).filter(pk=attachment_id,scan_status="approved").first()
    if not item:raise Http404
    try:source=private_path(item.storage_key).open("rb")
    except OSError:raise Http404
    response=FileResponse(source,as_attachment=not preview,filename=item.original_filename,content_type=item.content_type)
    response["X-Content-Type-Options"]="nosniff"
    response["Cache-Control"]="private, no-store"
    if preview:
        response["Content-Security-Policy"]="sandbox; default-src 'none'; frame-ancestors 'self'"
    return response
