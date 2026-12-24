from django.conf import settings
from django.core.validators import MaxLengthValidator
from django.db import models
from django.db.models.functions import Lower
from django.utils import timezone


class Category(models.Model):
    name = models.CharField(max_length=100, unique=True)
    active = models.BooleanField(default=True)

    class Meta:
        ordering = [Lower("name")]

    def __str__(self):
        return self.name


class Component(models.Model):
    name = models.CharField(max_length=100)
    sort_order = models.PositiveIntegerField(default=0)
    active = models.BooleanField(default=True)
    is_fallback = models.BooleanField(default=False, editable=False)

    class Meta:
        ordering = [Lower("name")]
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
        PENDING_SUPPORT = "pending_support", "Awaiting support"
        PENDING_CUSTOMER = "pending_customer", "Awaiting customer"
        WAITING_THIRD_PARTY = "waiting_third_party", "Awaiting third party"
        SOLUTION_GIVEN = "solution_given", "Solution proposed"
        CLOSED = "closed", "Closed"
        CLOSED_WITHOUT_RESPONSE = "closed_without_response", "Closed without response"

    requester = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="requested_tickets")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="created_tickets")
    company = models.ForeignKey("accounts.Company", on_delete=models.PROTECT)
    entity = models.ForeignKey("accounts.Entity", on_delete=models.PROTECT, related_name="tickets")
    entity_name_at_submission = models.CharField(max_length=200, blank=True)
    requester_name_at_submission = models.CharField(max_length=301)
    company_name_at_submission = models.CharField(max_length=200)
    contact_details = models.JSONField(default=dict, blank=True)
    archived_at = models.DateTimeField(null=True, blank=True, db_index=True)
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="owned_tickets"
    )
    subject = models.CharField(max_length=200)
    category = models.ForeignKey(
        Category, null=True, blank=True, on_delete=models.SET_NULL
    )  # Older cases may have no category.
    component = models.ForeignKey(Component, null=True, blank=True, on_delete=models.SET_NULL)
    deleted_category_name = models.CharField(max_length=100, blank=True)
    deleted_component_name = models.CharField(max_length=100, blank=True)
    upload_policy_override = models.JSONField(default=dict, blank=True)
    issue_format = models.CharField(
        max_length=5, choices=[("plain", "Plain text"), ("html", "Formatted")], default="plain"
    )
    scenario = models.TextField(validators=[MaxLengthValidator(10000)])
    expected_result = models.TextField(blank=True, validators=[MaxLengthValidator(10000)])
    actual_result = models.TextField(blank=True, validators=[MaxLengthValidator(10000)])
    issue_date = models.DateField(null=True, blank=True)
    requester_priority = models.CharField(max_length=10, choices=Priority.choices)
    staff_priority_override = models.CharField(max_length=10, choices=Priority.choices, null=True, blank=True)
    status = models.CharField(max_length=25, choices=Status.choices, default=Status.PENDING_SUPPORT)
    solution_expires_at = models.DateTimeField(null=True, blank=True, editable=False, db_index=True)
    solution_cycle = models.UUIDField(null=True, blank=True, editable=False)
    version = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    public_updated_at = models.DateTimeField(default=timezone.now, editable=False)
    internal_updated_at = models.DateTimeField(default=timezone.now, editable=False)
    unanswered_since = models.DateTimeField(default=timezone.now, null=True, blank=True)
    first_response_at = models.DateTimeField(null=True, blank=True)
    last_requester_activity_at = models.DateTimeField(null=True, blank=True)
    last_staff_response_at = models.DateTimeField(null=True, blank=True)
    resolved_at = models.DateTimeField(null=True, blank=True)
    closed_at = models.DateTimeField(null=True, blank=True)
    resolved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="resolved_tickets"
    )
    duplicate_of = models.ForeignKey("self", null=True, blank=True, on_delete=models.PROTECT)

    class Meta:
        ordering = ["-public_updated_at", "-id"]
        permissions = [("export_reports", "Can export support reporting datasets")]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(entity__isnull=True) | models.Q(company__isnull=False),
                name="ticket_entity_has_group",
            )
        ]

    def save(self, *args, **kwargs):
        if self._state.adding and "email" not in self.contact_details:
            self.contact_details = {**self.contact_details, "email": self.requester.email}
        return super().save(*args, **kwargs)

    @property
    def entity_name(self):
        return self.entity_name_at_submission or self.company_name_at_submission

    @property
    def contact_email(self):
        return self.contact_details.get("email", "")

    @property
    def notification_emails(self):
        return list(
            dict.fromkeys(
                address.strip().casefold()
                for address in [self.contact_email, *self.contact_details.get('additional_emails', [])]
                if address and address.strip()
            )
        )

    @property
    def contact_phone(self):
        return self.contact_details.get("phone", self.requester.phone)

    @property
    def contact_position(self):
        return self.contact_details.get("position", self.requester.position)

    @property
    def contact_department(self):
        return self.contact_details.get("department", self.requester.department)

    @property
    def category_label(self):
        return str(self.category or self.deleted_category_name or "Uncategorised")

    @property
    def component_label(self):
        return str(self.component or self.deleted_component_name or "Not specified")

    @property
    def age_days(self):
        return max(0, (timezone.now() - self.created_at).total_seconds() / 86400)

    @property
    def response_wait_hours(self):
        return (
            None
            if self.unanswered_since is None or self.status != self.Status.PENDING_SUPPORT
            else max(0, (timezone.now() - self.unanswered_since).total_seconds() / 3600)
        )

    @property
    def is_finished(self):
        return self.status in {self.Status.CLOSED, self.Status.CLOSED_WITHOUT_RESPONSE}

    @property
    def response_wait_label(self):
        hours = self.response_wait_hours
        if hours is None:
            return "No response pending"
        minutes = int(hours * 60)
        duration = f"{minutes // 60}h {minutes % 60}m" if minutes >= 60 else f"{minutes}m" if minutes else "Under 1m"
        return f"{duration} awaiting reply"

    @property
    def reference(self):
        return f"TKT-{self.pk:05d}"

    def __str__(self):
        return self.reference


class Message(models.Model):
    ticket = models.ForeignKey(Ticket, on_delete=models.PROTECT, related_name="messages")
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    body_format = models.CharField(
        max_length=5, choices=[("plain", "Plain text"), ("html", "Formatted")], default="plain"
    )
    body = models.TextField(validators=[MaxLengthValidator(10000)])
    visibility = models.CharField(max_length=10, choices=[("public", "Public"), ("internal", "Internal")])
    created_at = models.DateTimeField(default=timezone.now, editable=False)

    class Meta:
        ordering = ["created_at", "id"]
        constraints = [models.UniqueConstraint(fields=["id", "ticket"], name="message_id_ticket_uniq")]


class TicketEvent(models.Model):
    ticket = models.ForeignKey(Ticket, on_delete=models.PROTECT, related_name="events")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT)
    kind = models.CharField(max_length=40)
    visibility = models.CharField(max_length=10, choices=[("public", "Public"), ("internal", "Internal")])
    before = models.JSONField(default=dict)
    after = models.JSONField(default=dict)
    reason = models.TextField(blank=True, validators=[MaxLengthValidator(10000)])
    created_at = models.DateTimeField(default=timezone.now, editable=False)

    class Meta:
        ordering = ["created_at", "id"]
        constraints = [models.UniqueConstraint(fields=["id", "ticket"], name="event_id_ticket_uniq")]

    @property
    def label(self):
        return self.kind.replace("_", " ").capitalize()

    @property
    def summary(self):
        before, after = self.before, self.after
        if self.kind == "details_updated":
            return "Case contact details updated."
        if self.kind == "archived":
            return "Case archived; conversation and files retained."
        if self.kind == "restored":
            return "Case restored to the workspace."
        if self.kind == "created":
            return "Case submitted."
        if self.kind == "claimed":
            return f"Claimed by {after.get('owner_name', 'a support member')}."
        if self.kind == "reassigned":
            return (
                f"Handed over from {before.get('owner_name', 'the previous owner')} to "
                f"{after.get('owner_name', 'the next support member')}."
            )
        if self.kind == "owner_deactivated":
            return f"{before.get('owner_name', 'The owner')} was deactivated. Returned to the unassigned queue."
        if self.kind in ["status_changed", "reopened", "auto_closed"]:
            labels = {
                "new": "New",
                "in_progress": "In progress",
                "waiting_requester": "Waiting for requester",
                "waiting_third_party": "Awaiting third party",
                "resolved": "Resolved",
                **dict(Ticket.Status.choices),
            }
            return (
                f"Status: {labels.get(before.get('status'), 'Unknown')} → {labels.get(after.get('status'), 'Unknown')}."
            )
        if self.kind == "priority_override":
            labels = dict(Ticket.Priority.choices)
            old = labels.get(before.get('staff_priority_override'), 'Use requester priority')
            new = labels.get(after.get('staff_priority_override'), 'Use requester priority')
            return f"Internal priority: {old} → {new}."
        if self.kind == "classification_changed":
            return (
                (
                    f"Category: {before.get('category_name', 'Uncategorised')} → "
                    f"{after.get('category_name', 'Uncategorised')}. "
                )
                if "category_id" in after
                else ""
            ) + (
                f"Functional module: {before.get('component_name', 'previous choice')} → "
                f"{after.get('component_name', 'updated choice')}."
            )
        if self.kind == "upload_policy_changed":
            return (
                "Default upload limits restored." if self.after.get("uses_defaults") else "Case upload limits updated."
            )
        return "Case updated."


class ConfigurationEvent(models.Model):
    component = models.ForeignKey(Component, null=True, blank=True, on_delete=models.SET_NULL)
    category = models.ForeignKey(Category, null=True, blank=True, on_delete=models.SET_NULL)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    before = models.JSONField(default=dict)
    after = models.JSONField(default=dict)
    created_at = models.DateTimeField(default=timezone.now, editable=False)


class Attachment(models.Model):
    ticket = models.ForeignKey(Ticket, on_delete=models.PROTECT, related_name="attachments")
    message = models.ForeignKey(Message, null=True, blank=True, on_delete=models.PROTECT, related_name="attachments")
    uploader = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    storage_key = models.CharField(max_length=40, unique=True)
    original_filename = models.CharField(max_length=255)
    content_type = models.CharField(max_length=100)
    size = models.PositiveIntegerField()
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    scan_status = models.CharField(
        max_length=20,
        choices=[
            ("pending", "Saving"),
            ("approved", "Ready"),
            ("scan_failed", "Upload unavailable — retry"),
            ("rejected", "Rejected"),
            ("storage_failed", "Upload failed — select file again"),
        ],
        default="pending",
    )

    class Meta:
        ordering = ["created_at", "id"]


class ExportEvent(models.Model):
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    dataset = models.CharField(max_length=30)
    filters = models.JSONField(default=dict)
    ticket_count = models.PositiveIntegerField()
    created_at = models.DateTimeField(default=timezone.now, editable=False)


def default_upload_types():
    from .file_types import TYPES

    return [key for key, _ in TYPES]


class UploadPolicy(models.Model):
    max_file_mb = models.PositiveIntegerField(default=10)
    max_files = models.PositiveIntegerField(default=5)
    max_batch_mb = models.PositiveIntegerField(default=50)
    max_case_mb = models.PositiveIntegerField(default=0)
    allowed_types = models.JSONField(default=default_upload_types)
    version = models.PositiveIntegerField(default=1)


class CasePolicy(models.Model):
    solution_timeout_hours = models.PositiveIntegerField(null=True, blank=True)
    reminder_stage2_days = models.PositiveIntegerField(default=0)
    reminder_stage3_days = models.PositiveIntegerField(default=0)
