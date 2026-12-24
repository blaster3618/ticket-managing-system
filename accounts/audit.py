"""Record explicit business events; never request bodies or credential dictionaries."""

from contextvars import ContextVar

from django.db.models.signals import post_save
from django.dispatch import receiver

from tickets.models import ConfigurationEvent, ExportEvent, Message, TicketEvent
from .models import ActivityLog


current_actor = ContextVar('audit_actor', default=None)


def record(
    action,
    *,
    actor=None,
    target_type='',
    target_id='',
    ticket_id=None,
    outcome='success',
    details=None,
    created_at=None,
    source_ref=None,
):
    values = dict(
        action=action,
        actor=actor if actor and actor.is_authenticated else None,
        actor_name=actor.username
        if actor and actor.is_authenticated
        else 'Anonymous'
        if action == 'sign_in_failed'
        else 'System',
        target_type=target_type,
        target_id=str(target_id),
        ticket_id=ticket_id,
        outcome=outcome,
        details=details or {},
    )
    if created_at is not None:
        values['created_at'] = created_at
    if source_ref:
        return ActivityLog.objects.get_or_create(source_ref=source_ref, defaults=values)[0]
    return ActivityLog.objects.create(**values)


SNAPSHOT_FIELDS = {
    'status',
    'category_id',
    'category_name',
    'component_id',
    'component_name',
    'requester_priority',
    'staff_priority_override',
    'owner_id',
    'owner_name',
    'original_id',
    'archived',
    'requester_name',
    'company_name',
    'issue_date',
    'email',
    'additional_emails',
    'phone',
    'position',
    'department',
    'name',
    'sort_order',
    'active',
    'id',
    'deleted',
    'uses_defaults',
    'max_file_mb',
    'max_files',
    'max_batch_mb',
    'max_case_mb',
    'allowed_types',
    'version',
    'solution_timeout_hours',
    'idle_timeout_hours',
    'inbound_email_id',
    'reviewed',
    'files_omitted',
}


def snapshot(values):
    result = {key: value for key, value in values.items() if key in SNAPSHOT_FIELDS}
    if isinstance(values.get('upload_policy'), dict):
        result['upload_policy'] = snapshot(values['upload_policy'])
    return result


def record_existing_event(event):
    source = f'{event._meta.label_lower}:{event.pk}'
    common = dict(created_at=event.created_at, source_ref=source)
    if isinstance(event, TicketEvent):
        return record(
            'case_' + event.kind,
            actor=event.actor,
            target_type='case',
            target_id=event.ticket_id,
            ticket_id=event.ticket_id,
            details={'before': snapshot(event.before), 'after': snapshot(event.after), 'visibility': event.visibility},
            **common,
        )
    if isinstance(event, ConfigurationEvent):
        target = (
            'category' if event.category_id else 'functional_module' if event.component_id else 'system_configuration'
        )
        return record(
            'configuration_changed',
            actor=event.actor,
            target_type=target,
            target_id=event.category_id or event.component_id or '',
            details={'before': snapshot(event.before), 'after': snapshot(event.after)},
            **common,
        )
    if isinstance(event, ExportEvent):
        filters = {
            key: value
            for key, value in event.filters.items()
            if key
            in {
                'ticket_id',
                'queue',
                'status',
                'company',
                'category',
                'component',
                'owner',
                'priority',
                'date_from',
                'date_to',
            }
        }
        return record(
            'data_exported',
            actor=event.actor,
            target_type='data_export',
            target_id=event.pk,
            ticket_id=filters.get('ticket_id'),
            details={'dataset': event.dataset, 'case_count': event.ticket_count, 'filters': filters},
            **common,
        )
    if isinstance(event, Message):
        return record(
            'note_added' if event.visibility == 'internal' else 'reply_added',
            actor=event.author,
            target_type='message',
            target_id=event.pk,
            ticket_id=event.ticket_id,
            details={'visibility': event.visibility},
            **common,
        )


@receiver(post_save, sender=TicketEvent)
@receiver(post_save, sender=ConfigurationEvent)
@receiver(post_save, sender=ExportEvent)
@receiver(post_save, sender=Message)
def copy_business_event(sender, instance, created, raw=False, **kwargs):
    if created and not raw:
        record_existing_event(instance)
