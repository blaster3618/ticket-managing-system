from django.contrib.auth.models import AbstractUser
from django.db import models, transaction
from django.db.models.functions import Trim
from django.db.models.signals import pre_delete
from django.dispatch import receiver
from django.db.models.functions import Upper
from django.core.validators import MinValueValidator, MaxValueValidator
from django.core.exceptions import ValidationError
from django.utils import timezone


class SessionPolicy(models.Model):
    idle_timeout_hours = models.PositiveIntegerField(
        default=10, validators=[MinValueValidator(1), MaxValueValidator(168)]
    )


class Company(models.Model):
    name = models.CharField(max_length=200, unique=True, verbose_name="group name")
    archived = models.BooleanField(default=False, db_default=False, editable=False)

    @classmethod
    def available(cls):
        """Choices for new assignments and cases. History still uses all groups."""
        return cls.objects.filter(archived=False).order_by("name", "pk")

    @transaction.atomic
    def save(self, *args, **kwargs):
        creating = self._state.adding
        super().save(*args, **kwargs)
        if creating:
            self.entities.get_or_create(is_parent=True, defaults={'name': self.name})

    photo = models.BinaryField(blank=True, default=bytes, editable=False, verbose_name="group photo")

    class Meta:
        verbose_name = "group"
        verbose_name_plural = "groups"

    def __str__(self):
        return self.name


class Entity(models.Model):
    is_parent = models.BooleanField(default=False, editable=False)
    name = models.CharField(max_length=200, verbose_name="company name")
    company = models.ForeignKey(Company, on_delete=models.CASCADE, related_name="entities", verbose_name="group")
    active = models.BooleanField(default=True)

    class Meta:
        verbose_name = "company"
        verbose_name_plural = "companies"
        ordering = ["company__name", "name", "pk"]
        constraints = [
            models.UniqueConstraint(Upper(Trim("name")), "company", name="entity_group_normal_name"),
            models.UniqueConstraint(
                fields=["company"], condition=models.Q(is_parent=True), name="one_parent_per_group"
            ),
            models.CheckConstraint(
                condition=models.Q(is_parent=False) | models.Q(active=True), name="parent_always_active"
            ),
            models.UniqueConstraint(fields=["id", "company"], name="entity_id_group_uniq"),
        ]

    def __str__(self):
        return self.name

    def clean(self):
        super().clean()
        if self.pk and type(self).objects.filter(pk=self.pk).exclude(company_id=self.company_id).exists():
            if self.tickets.exists():
                raise ValidationError({"company": "An entity used by cases cannot change group."})


@receiver(pre_delete, sender=Company)
def protect_group_permissions(sender, instance, using, **kwargs):
    # Legacy group grants are a many-to-many relation and would otherwise be silently removed.
    users = instance.authorised_users.using(using)
    if users.exists():
        raise models.ProtectedError("This group still has account permissions.", users)


@receiver(pre_delete, sender=Entity)
def protect_parent(sender, instance, origin, **kwargs):
    deleting_group = isinstance(origin, Company) or getattr(origin, "model", None) is Company
    if instance.is_parent and not deleting_group:
        raise models.ProtectedError("The parent company cannot be deleted.", [instance])


class User(AbstractUser):
    pending_email = models.EmailField(blank=True)
    email_change_token = models.UUIDField(null=True, editable=False)
    company = models.ForeignKey(Company, null=True, blank=True, on_delete=models.PROTECT, verbose_name="group")
    allowed_companies = models.ManyToManyField(Company, blank=True, related_name="authorised_users")
    phone = models.CharField(max_length=50, blank=True)
    position = models.CharField(max_length=100, blank=True)
    department = models.CharField(max_length=100, blank=True)
    time_zone = models.CharField(max_length=100, default="Asia/Kuala_Lumpur")
    font_family = models.CharField(
        max_length=20,
        default="system",
        choices=[
            ("system", "System default"),
            ("segoe", "Segoe UI"),
            ("arial", "Arial"),
            ("verdana", "Verdana"),
            ("georgia", "Georgia"),
        ],
    )
    font_size = models.PositiveSmallIntegerField(
        default=16, choices=[(14, "Small"), (16, "Default"), (18, "Large"), (20, "Extra large")]
    )
    cases_per_page = models.PositiveSmallIntegerField(default=30, editable=False)
    must_change_password = models.BooleanField(default=True)

    class Meta(AbstractUser.Meta):
        constraints = [
            models.CheckConstraint(
                condition=models.Q(cases_per_page__range=(1, 500)), name="user_cases_per_page_range"
            ),
            models.UniqueConstraint(Upper("username"), name="user_username_ci_uniq"),
            models.UniqueConstraint(Upper("email"), condition=~models.Q(email=""), name="user_email_ci_uniq"),
        ]

    def support_companies(self):
        if not self.pk or not self.company_id:
            return Company.objects.none()
        return Company.objects.filter(pk=self.company_id).order_by("name", "pk")

    def support_entities(self, company_id=None):
        company_id = self.company_id if company_id is None else company_id
        if not self.pk or not company_id:
            return Entity.objects.none()
        return Entity.objects.filter(
            company_id=company_id, company__in=self.support_companies(), company__archived=False, active=True
        )

    @property
    def role(self):
        if self.is_superuser:
            return "admin"
        return "staff" if self.groups.filter(name="Support").exists() else "customer"

    @property
    def role_label(self):
        return {"admin": "Admin", "staff": "Staff", "customer": "Customer"}[self.role]


class ActivityLog(models.Model):
    ACTION_LABELS = {
        'case_created': 'Case created',
        'case_claimed': 'Case claimed',
        'case_reassigned': 'Case reassigned',
        'case_owner_deactivated': 'Case owner deactivated',
        'case_classification_changed': 'Case classification changed',
        'case_priority_override': 'Case priority changed',
        'case_status_changed': 'Case status changed',
        'case_reopened': 'Case reopened',
        'case_auto_closed': 'Case automatically closed',
        'case_duplicate_linked': 'Duplicate case linked',
        'case_archived': 'Case archived',
        'case_restored': 'Case restored',
        'case_deleted': 'Case deleted',
        'case_details_updated': 'Case details updated',
        'case_viewed': 'Case viewed',
        'case_upload_policy_changed': 'Case upload policy changed',
        'case_email_received': 'Email reply received',
        'reply_added': 'Public reply added',
        'note_added': 'Internal note added',
        'configuration_changed': 'Configuration changed',
        'data_exported': 'Data exported',
        'database_backup': 'Database backup',
        'database_download': 'Encrypted backup downloaded',
        'database_restore': 'Database restore',
        'software_update_check': 'Software update check',
        'software_update_download': 'Installer download',
        'activity_exported': 'Activity log exported',
        'file_uploaded': 'File uploaded',
        'file_upload_failed': 'File upload failed',
        'file_downloaded': 'File download served',
        'file_previewed': 'File preview served',
        'profile_updated': 'Profile updated',
        'account_created': 'Account created',
        'account_updated': 'Account updated',
        'account_deleted': 'Account deleted',
        'password_changed': 'Password changed',
        'permissions_changed': 'Permissions changed',
        'company_created': 'Group created',
        'company_updated': 'Group updated',
        'company_deleted': 'Group deleted',
        'company_archived': 'Group archived',
        'company_restored': 'Group restored',
        'group_created': 'Role group created',
        'group_updated': 'Role group updated',
        'group_deleted': 'Role group deleted',
        'signed_in': 'Signed in',
        'signed_out': 'Signed out',
        'session_expired': 'Session expired',
        'sign_in_failed': 'Sign-in failed',
        'permission_denied': 'Access denied',
        'request_failed': 'Action failed',
        'email_verified': 'Email verified',
        'email_rejected': 'Incoming email rejected',
        'email_retried': 'Email delivery retried',
    }
    created_at = models.DateTimeField(default=timezone.now, db_index=True, editable=False)
    actor = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name='activity_logs')
    actor_name = models.CharField(max_length=150, blank=True)
    action = models.CharField(max_length=80, db_index=True)
    target_type = models.CharField(max_length=40, blank=True)
    target_id = models.CharField(max_length=80, blank=True)
    # Plain identifiers keep the log after a case or account is deleted.
    ticket_id = models.PositiveBigIntegerField(null=True, blank=True, db_index=True)
    outcome = models.CharField(max_length=16, default='success')
    details = models.JSONField(default=dict, blank=True)
    source_ref = models.CharField(max_length=100, unique=True, null=True, blank=True)

    class Meta:
        ordering = ['-created_at', '-pk']

    @property
    def action_label(self):
        return self.ACTION_LABELS.get(self.action, self.action.replace('_', ' ').capitalize())
