import uuid
from django.conf import settings
from django.db import models
from django.utils import timezone

SENSITIVE_MAIL_KINDS = ('reset', 'verify', 'welcome', 'email_change', 'email_alert')


class EmailProof(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    address = models.EmailField()
    verified_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['user', 'address'], name='unique_email_proof')]


class RateWindow(models.Model):
    key = models.CharField(max_length=64, unique=True)
    count = models.PositiveIntegerField(default=0)
    expires_at = models.DateTimeField()


class OutboundMail(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    dedup_key = models.CharField(max_length=120, unique=True)
    kind = models.CharField(max_length=16)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.CASCADE)
    ticket = models.ForeignKey('tickets.Ticket', null=True, on_delete=models.CASCADE)
    message = models.ForeignKey('tickets.Message', null=True, on_delete=models.CASCADE)
    recipient = models.EmailField()
    cc = models.JSONField(default=list, blank=True)
    event = models.ForeignKey('tickets.TicketEvent', null=True, on_delete=models.SET_NULL)
    audience = models.CharField(max_length=16, blank=True)
    subject = models.CharField(max_length=255)
    body = models.TextField()
    in_reply_to = models.CharField(max_length=255, blank=True)
    rfc_message_id = models.CharField(max_length=255, unique=True)
    status = models.CharField(max_length=16, default='pending', db_index=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    next_attempt_at = models.DateTimeField(default=timezone.now)
    last_error = models.CharField(max_length=200, blank=True)
    created_at = models.DateTimeField(default=timezone.now)
    sent_at = models.DateTimeField(null=True)
    expires_at = models.DateTimeField(null=True)
    raw_mime = models.BinaryField(default=bytes)
    sent_sync_status = models.CharField(max_length=16, blank=True, db_index=True)
    sent_sync_attempts = models.PositiveIntegerField(default=0)
    sent_sync_error = models.CharField(max_length=200, blank=True)
    sent_sync_next_attempt_at = models.DateTimeField(default=timezone.now)
    sent_synced_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['event', 'audience'], name='unique_notification_audience'),
            models.CheckConstraint(
                condition=models.Q(message__isnull=True) | models.Q(ticket__isnull=False),
                name='outbound_message_has_ticket',
            ),
            models.CheckConstraint(
                condition=models.Q(event__isnull=True) | models.Q(ticket__isnull=False),
                name='outbound_event_has_ticket',
            ),
        ]


class MailWorkerState(models.Model):
    started_at = models.DateTimeField(null=True)
    checked_at = models.DateTimeField(null=True)
    last_error = models.CharField(max_length=200, blank=True)


class InboundMail(models.Model):
    dedup_key = models.CharField(max_length=64, unique=True)
    rfc_message_id = models.CharField(max_length=255, blank=True)
    sender = models.EmailField(blank=True)
    subject = models.CharField(max_length=255, blank=True)
    body = models.TextField(blank=True)
    raw = models.BinaryField(default=bytes)
    status = models.CharField(max_length=16, default='review', db_index=True)
    reason = models.CharField(max_length=250, default='Waiting for staff review.')
    ticket = models.ForeignKey('tickets.Ticket', null=True, on_delete=models.SET_NULL)
    message = models.ForeignKey('tickets.Message', null=True, on_delete=models.SET_NULL)
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(message__isnull=True) | models.Q(ticket__isnull=False),
                name='inbound_message_has_ticket',
            )
        ]


class MailboxCursor(models.Model):
    key = models.CharField(max_length=64, unique=True)
    validity = models.CharField(max_length=50, blank=True)
    uid = models.PositiveBigIntegerField(default=0)
    seen_uids = models.JSONField(default=list, blank=True)
    checked_at = models.DateTimeField(null=True)
    error = models.CharField(max_length=200, blank=True)
