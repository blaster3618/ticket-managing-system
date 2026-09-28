from django.conf import settings
from django.core.validators import MaxLengthValidator
from django.db import models
from django.db.models.functions import Lower
from django.utils import timezone

class Category(models.Model):
    name = models.CharField(max_length=100, unique=True)
    active = models.BooleanField(default=True)
    class Meta:
        ordering = ["name"]
    def __str__(self):
        return self.name

class Component(models.Model):
    name = models.CharField(max_length=100)
    sort_order = models.PositiveIntegerField(default=0)
    active = models.BooleanField(default=True)
    is_fallback = models.BooleanField(default=False, editable=False)
    class Meta:
        ordering = ["sort_order", "name"]
        constraints = [models.UniqueConstraint(Lower("name"), name="component_name_case_insensitive")]
    def __str__(self):
        return self.name

class Ticket(models.Model):
    class Priority(models.TextChoices):
        LOW = "low", "Low"
        NORMAL = "normal", "Normal"
        HIGH = "high", "High"
        URGENT = "urgent", "Urgent"
    class Status(models.TextChoices):
        NEW = "new", "New"
        IN_PROGRESS = "in_progress", "In progress"
        WAITING_REQUESTER = "waiting_requester", "Waiting for requester"
        WAITING_THIRD_PARTY = "waiting_third_party", "Waiting for third party"
        RESOLVED = "resolved", "Resolved"
        CLOSED = "closed", "Closed"
    requester = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="requested_tickets")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="created_tickets")
    company = models.ForeignKey("accounts.Company", on_delete=models.PROTECT)
    requester_name_at_submission = models.CharField(max_length=301)
    company_name_at_submission = models.CharField(max_length=200)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="owned_tickets")
    subject = models.CharField(max_length=200)
    category = models.ForeignKey(Category, on_delete=models.PROTECT)
    component = models.ForeignKey(Component, on_delete=models.PROTECT)
    scenario = models.TextField(validators=[MaxLengthValidator(10000)])
    expected_result = models.TextField(blank=True, validators=[MaxLengthValidator(10000)])
    actual_result = models.TextField(blank=True, validators=[MaxLengthValidator(10000)])
    issue_date = models.DateField(null=True, blank=True)
    requester_priority = models.CharField(max_length=10, choices=Priority.choices)
    staff_priority_override = models.CharField(max_length=10, choices=Priority.choices, null=True, blank=True)
    status = models.CharField(max_length=25, choices=Status.choices, default=Status.NEW)
    version = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    public_updated_at = models.DateTimeField(default=timezone.now, editable=False)
    internal_updated_at = models.DateTimeField(default=timezone.now, editable=False)
    unanswered_since = models.DateTimeField(default=timezone.now)
    first_response_at = models.DateTimeField(null=True, blank=True)
    class Meta:
        ordering = ["-public_updated_at", "-id"]
    @property
    def reference(self):
        return f"TKT-{self.pk:06d}"
    def __str__(self):
        return self.reference

class Message(models.Model):
    ticket = models.ForeignKey(Ticket, on_delete=models.PROTECT, related_name="messages")
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    body = models.TextField(validators=[MaxLengthValidator(10000)])
    visibility = models.CharField(max_length=10, choices=[("public", "Public"), ("internal", "Internal")])
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    class Meta:
        ordering = ["created_at", "id"]

class TicketEvent(models.Model):
    ticket = models.ForeignKey(Ticket, on_delete=models.PROTECT, related_name="events")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    kind = models.CharField(max_length=40)
    visibility = models.CharField(max_length=10, choices=[("public", "Public"), ("internal", "Internal")])
    before = models.JSONField(default=dict)
    after = models.JSONField(default=dict)
    reason = models.TextField(blank=True, validators=[MaxLengthValidator(10000)])
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    class Meta:
        ordering = ["created_at", "id"]

class ConfigurationEvent(models.Model):
    component = models.ForeignKey(Component, on_delete=models.PROTECT)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    before = models.JSONField(default=dict)
    after = models.JSONField(default=dict)
    created_at = models.DateTimeField(default=timezone.now, editable=False)
