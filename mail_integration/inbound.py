"""Bounded MIME intake; only authenticated, unambiguous customer mail is automatic."""
import hashlib
import re
from contextlib import suppress
from email import policy
from email.parser import BytesParser
from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.validators import validate_email
from django.db import transaction
from django.utils import timezone
from accounts.permissions import is_support
from tickets import workflow
from tickets.attachments import upload_attachment, validate_file
from tickets.models import Component, Ticket, TicketEvent
from tickets.rich_text import IssueHTML
from tickets.upload_policies import effective_policy, MB
from .models import InboundMail, MailboxCursor, OutboundMail
from .services import unique_user, verified


def parse(raw):
    return BytesParser(policy=policy.default).parsebytes(raw)


def identifiers(value):
    return re.findall(r'<[^<>\s\x00-\x1f\x7f]{1,250}>', str(value or ''))[-50:]


def authenticated(mail, sender):
    gateway = settings.MAIL_TRUSTED_AUTHSERV.strip().casefold()
    if not gateway: return False
    results = [str(value).split(';') for value in mail.get_all('Authentication-Results', [])]
    trusted = [parts for parts in results if parts[0].strip().casefold() == gateway]
    if len(trusted) != 1: return False
    domain = sender.rsplit('@', 1)[-1].casefold()
    clauses = trusted[0][1:]
    for _ in range(4): clauses = [re.sub(r'\([^()]*\)', '', part) for part in clauses]
    # Only the configured receiving gateway may assert DMARC; it must strip forged copies.
    return any(re.fullmatch(r'\s*dmarc=pass\s+header\.from='+re.escape(domain)+r'\s*', part, re.I)
               for part in clauses)


def files(mail):
    items = []
    for part in mail.walk():
        name = part.get_filename()
        if name:
            data = part.get_payload(decode=True)
            if data is None: raise ValidationError('An attached message or unsupported MIME file needs manual handling.')
            items.append(SimpleUploadedFile(name, data, content_type=part.get_content_type()))
    return items


def referenced_ticket(mail):
    refs = identifiers(mail.get('In-Reply-To')) + identifiers(mail.get('References'))
    ids = set(OutboundMail.objects.filter(rfc_message_id__in=refs, kind__in=['ack','reply']).exclude(ticket=None).values_list('ticket_id', flat=True))
    ids.update(InboundMail.objects.filter(rfc_message_id__in=refs, status='accepted').exclude(ticket=None).values_list('ticket_id', flat=True))
    return Ticket.objects.filter(pk=next(iter(ids))).first() if len(ids) == 1 else None


@transaction.atomic
def accept(row_id, requester, *, reviewer=None, ticket=None, body=None, omit_files=False):
    row = InboundMail.objects.select_for_update().get(pk=row_id)
    if row.status != 'review': raise ValidationError('This email has already been handled.')
    if reviewer and not is_support(reviewer): raise PermissionDenied
    if not requester.is_active or is_support(requester): raise ValidationError('Select an active customer.')
    if not row.raw: raise ValidationError('This message was too large or its source expired. Handle it in the mailbox.')
    mail = parse(bytes(row.raw))
    if reviewer is None and (not verified(requester) or requester.email.casefold() != row.sender.casefold() or not authenticated(mail, row.sender)):
        raise ValidationError('Sender identity needs staff verification.')
    if ticket and (ticket.requester_id != requester.pk or ticket.archived_at or ticket.status in workflow.COMPLETED):
        raise ValidationError('Choose an active case belonging to this customer. Restore an archived case, or create a new ticket for a finished case.')
    text = row.body if body is None else body
    if not text.strip(): text = 'Email received with attachments.'
    if len(text) > 10000: raise ValidationError('The email exceeds 10,000 characters. Shorten it during review.')
    uploads = [] if omit_files else files(mail)
    upload_policy = effective_policy(ticket)
    if len(uploads) > upload_policy['max_files'] or sum(item.size for item in uploads) > upload_policy['max_batch_mb'] * MB:
        raise ValidationError('Email attachments exceed the case upload policy. Review them before accepting.')
    for item in uploads: validate_file(item, upload_policy)
    if ticket:
        message = workflow.add_message(requester, ticket.pk, text, 'public')
    else:
        component = Component.objects.filter(active=True, is_fallback=True).first()
        if not component: raise ValidationError('Configure an active General / Not sure functional module.')
        ticket = workflow.create_ticket(reviewer or requester, requester, row.subject[:200] or 'Email support request', component, text, '', '', None, 'normal')
        message = None
    for item in uploads:
        upload_attachment(requester, ticket.pk, message.pk if message else None, item)
    row.status, row.ticket, row.message, row.reviewed_by = 'accepted', ticket, message, reviewer
    row.reason = 'Accepted without attachments by staff.' if omit_files else 'Accepted from email.'
    row.save()
    TicketEvent.objects.create(ticket=ticket, actor=reviewer or requester, kind='email_received', visibility='internal',
                               after={'inbound_email_id':row.pk, 'reviewed':bool(reviewer), 'files_omitted':omit_files})
    return row


def ingest(raw, source):
    if len(raw) > settings.MAIL_MAX_BYTES:
        return InboundMail.objects.get_or_create(dedup_key=hashlib.sha256(source.encode()).hexdigest(), defaults={'reason':'Email exceeds the 10 MB intake limit. Handle it in the mailbox.'})[0]
    try:
        mail = parse(raw)
        mids = identifiers(mail.get('Message-ID'))
        mid = mids[0] if len(mids) == 1 else ''
        addresses = mail['From'].addresses if len(mail.get_all('From', [])) == 1 else []
        sender = addresses[0].addr_spec if len(addresses) == 1 else ''
        try: validate_email(sender)
        except ValidationError: sender = ''
        part = mail.get_body(preferencelist=('plain','html'))
        body = part.get_content() if part else ''
        if part and part.get_content_type() == 'text/html': body = IssueHTML(body).plain
        body = body.replace('\x00','')
        subject = str(mail.get('Subject','')).replace('\x00','')
        malformed = any(part.defects for part in mail.walk())
    except (ValueError, TypeError, LookupError, AttributeError, RecursionError):
        mail, mid, sender, body, subject, malformed = None, '', '', '', '', True
    key = hashlib.sha256(('id:'+mid).encode() if mid else raw).hexdigest()
    row, created = InboundMail.objects.get_or_create(dedup_key=key, defaults={
        'raw':raw, 'rfc_message_id':mid, 'sender':sender, 'subject':subject[:255], 'body':body[:20000]})
    if not created: return row
    if malformed or not mail or not sender:
        row.reason = 'Malformed email or ambiguous sender. Verify it manually.'
    elif (str(mail.get('Auto-Submitted','no')).casefold() != 'no' or mail.get('List-Id') or
          str(mail.get('Precedence','')).casefold() in {'bulk','junk','list'} or
          str(mail.get('Return-Path','')).strip() == '<>' or mail.get_content_type() == 'multipart/report' or
          sender.casefold() == settings.MAIL_FROM.casefold() or sender.split('@')[0].casefold() in {'mailer-daemon','postmaster'}):
        row.status, row.reason = 'ignored', 'Automatic, list, bounce or own-mailbox message.'
    else:
        user = unique_user(sender)
        ticket = referenced_ticket(mail)
        if not user or is_support(user) or not verified(user) or not authenticated(mail, sender):
            row.reason = 'Sender is not a unique verified customer, or trusted DMARC evidence is missing.'
        elif not ticket and (mail.get('In-Reply-To') or mail.get('References') or re.search(r'(^\s*(re|fw|fwd)\s*:|TKT-\d+)', subject, re.I)):
            row.reason = 'Reply could not be matched to one case. A subject number alone is not sufficient.'
        elif not body.strip() and not any(part.get_filename() for part in mail.walk()):
            row.reason = 'The email contains no readable message or files.'
        else:
            try: return accept(row.pk, user, ticket=ticket)
            except ValidationError as error: row.reason = ' '.join(error.messages)[:250]
    row.save(update_fields=['status','reason'])
    return row


def poll_inbox(limit=25):
    from .transport import open_inbox
    if not settings.PORTAL_MAIL_ENABLED or not settings.MAIL_IMAP_HOST: return 0
    identity = '|'.join([settings.MAIL_IMAP_HOST, str(settings.MAIL_IMAP_PORT), settings.MAIL_IMAP_USER, settings.MAIL_IMAP_FOLDER])
    cursor, _ = MailboxCursor.objects.get_or_create(key=hashlib.sha256(identity.encode()).hexdigest())
    connection, count = None, 0
    try:
        connection = open_inbox()
        status, _ = connection.select('"'+settings.MAIL_IMAP_FOLDER.replace('\\','\\\\').replace('"','\\"')+'"', readonly=True)
        if status != 'OK': raise ValueError('Mailbox unavailable')
        validity = connection.response('UIDVALIDITY')[1][0].decode()
        if not validity.isdigit(): raise ValueError('Missing UIDVALIDITY')
        status, result = connection.uid('search', None, 'UID', f'{cursor.uid+1 if cursor.validity == validity else 1}:*')
        if status != 'OK': raise ValueError('Search failed')
        uids = sorted(int(value) for value in result[0].split())
        if not cursor.validity:
            # Start at the current mailbox boundary: never turn years of old mail into cases.
            cursor.uid = max(uids, default=0)
        else:
            if cursor.validity != validity: cursor.uid = 0
            for uid in [uid for uid in uids if uid > cursor.uid][:limit]:
                source = f'{cursor.key}:{validity}:{uid}'
                status, result = connection.uid('fetch', str(uid), '(RFC822.SIZE)')
                if status != 'OK': raise ValueError('Size fetch failed')
                size = re.search(rb'RFC822.SIZE (\d+)', b' '.join(value for value in result if isinstance(value, bytes)))
                if not size: raise ValueError('Missing size')
                if int(size[1]) > settings.MAIL_MAX_BYTES:
                    InboundMail.objects.get_or_create(dedup_key=hashlib.sha256(source.encode()).hexdigest(), defaults={'reason':'Email exceeds the 10 MB intake limit. Handle it in the mailbox.'})
                else:
                    status, result = connection.uid('fetch', str(uid), f'(BODY.PEEK[]<0.{settings.MAIL_MAX_BYTES+1}>)')
                    if status != 'OK': raise ValueError('Body fetch failed')
                    chunks = [value[1] for value in result if isinstance(value, tuple)]
                    if len(chunks) != 1: raise ValueError('Missing body')
                    ingest(chunks[0], source)
                cursor.uid, cursor.validity = uid, validity
                cursor.save(update_fields=['uid','validity'])
                count += 1
        cursor.validity, cursor.checked_at, cursor.error = validity, timezone.now(), ''
    except Exception as error:
        cursor.error = f'Inbox check failed ({type(error).__name__}). Check TLS, credentials and mailbox access; the next run will retry.'
    finally:
        cursor.save()
        if connection:
            with suppress(Exception): connection.logout()
    return count
