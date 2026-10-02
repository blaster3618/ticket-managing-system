import uuid
from django.conf import settings
from django.db import models
from django.utils import timezone


class EmailProof(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    address = models.EmailField()
    verified_at = models.DateTimeField(default=timezone.now)


class RateWindow(models.Model):
    key = models.CharField(max_length=64, unique=True)
    count = models.PositiveIntegerField(default=0)
    expires_at = models.DateTimeField()


class OutboundMail(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    dedup_key = models.CharField(max_length=120, unique=True)
    kind = models.CharField(max_length=16)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    ticket = models.ForeignKey('tickets.Ticket', null=True, on_delete=models.CASCADE)
    message = models.ForeignKey('tickets.Message', null=True, on_delete=models.CASCADE)
    recipient = models.EmailField()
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


class MailboxCursor(models.Model):
    key = models.CharField(max_length=64, unique=True)
    validity = models.CharField(max_length=50, blank=True)
    uid = models.PositiveBigIntegerField(default=0)
    checked_at = models.DateTimeField(null=True)
    error = models.CharField(max_length=200, blank=True)
