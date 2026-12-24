"""Shared policy values for upload enforcement and the file picker."""

from .models import UploadPolicy

FIELDS = ("max_file_mb", "max_files", "max_batch_mb", "max_case_mb", "allowed_types")
from .file_types import TYPES, EXTENSIONS

MB = 1_000_000


def default_policy():
    return UploadPolicy.objects.filter(pk=1).first() or UploadPolicy(pk=1)


def policy_values(policy):
    return {field: getattr(policy, field) for field in FIELDS}


def effective_policy(ticket=None):
    values = policy_values(default_policy())
    if ticket:
        values.update(ticket.upload_policy_override)
    values["accept"] = ",".join(ext for kind in values["allowed_types"] for ext in EXTENSIONS[kind])
    values["types_label"] = ", ".join(dict(TYPES)[kind] for kind in values["allowed_types"])
    return values


def save_policy(actor, data, ticket_id=None, reset=False):
    from django.core.exceptions import PermissionDenied, ValidationError
    from django.db import transaction
    from django.utils import timezone
    from accounts.models import User
    from accounts.permissions import is_support
    from .forms import UploadPolicyForm, CaseUploadPolicyForm
    from .models import ConfigurationEvent, TicketEvent
    from .workflow import _case_actor

    with transaction.atomic():
        actor = User.objects.select_for_update().get(pk=actor.pk)
        if not is_support(actor) or (ticket_id is None and not actor.is_superuser):
            raise PermissionDenied
        ticket = None
        if ticket_id is not None:
            actor, ticket = _case_actor(actor, ticket_id)
        form = (CaseUploadPolicyForm if ticket else UploadPolicyForm)(data)
        if not form.is_valid():
            raise ValidationError(form.errors)
        values = {field: form.cleaned_data[field] for field in FIELDS}
        if ticket:
            if ticket.version != form.cleaned_data["expected_version"]:
                raise ValidationError("This case changed. Reload the policy page before saving. Your draft is kept.")
            current = effective_policy(ticket)
            before = {
                "uses_defaults": not bool(ticket.upload_policy_override),
                **{field: current[field] for field in FIELDS},
            }
            ticket.upload_policy_override = {} if reset else values
            ticket.version += 1
            ticket.internal_updated_at = timezone.now()
            ticket.save(update_fields=["upload_policy_override", "version", "internal_updated_at"])
            TicketEvent.objects.create(
                ticket=ticket,
                actor=actor,
                kind="upload_policy_changed",
                visibility="internal",
                before=before,
                after={"uses_defaults": reset, **(policy_values(default_policy()) if reset else values)},
                reason=form.cleaned_data.get("reason", ""),
            )
        else:
            policy, _ = UploadPolicy.objects.get_or_create(pk=1)
            policy = UploadPolicy.objects.select_for_update().get(pk=1)
            if policy.version != form.cleaned_data["expected_version"]:
                raise ValidationError("The default policy changed. Reload this page before saving. Your draft is kept.")
            before = policy_values(policy)
            for field, value in values.items():
                setattr(policy, field, value)
            policy.version += 1
            policy.save()
            ConfigurationEvent.objects.create(
                actor=actor, before={"upload_policy": before}, after={"upload_policy": values}
            )
