from django.contrib.auth.models import Group
from django.contrib.auth.signals import user_logged_in, user_logged_out, user_login_failed
from django.db.models.signals import m2m_changed, post_save, pre_delete, pre_save
from django.dispatch import receiver

from .audit import current_actor, record
from .models import Company, User


USER_FIELDS = (
    'username',
    'first_name',
    'last_name',
    'email',
    'company_id',
    'phone',
    'position',
    'department',
    'is_active',
    'is_staff',
    'is_superuser',
    'must_change_password',
    'time_zone',
    'font_family',
    'font_size',
)
SNAPSHOT_FIELDS = {User: (*USER_FIELDS, 'password'), Company: ('name', 'photo'), Group: ('name',)}
TARGETS = {User: 'account', Company: 'company', Group: 'group'}


def _snapshot(sender, instance, using):
    return sender.objects.using(using).filter(pk=instance.pk).values(*SNAPSHOT_FIELDS[sender]).first()


@receiver(pre_save, sender=User)
@receiver(pre_save, sender=Company)
@receiver(pre_save, sender=Group)
def remember_identity(sender, instance, raw=False, using='default', **kwargs):
    if not raw:
        instance._audit_identity_before = _snapshot(sender, instance, using)


@receiver(post_save, sender=User)
@receiver(post_save, sender=Company)
@receiver(post_save, sender=Group)
def identity_saved(sender, instance, created, raw=False, using='default', **kwargs):
    if raw:
        return
    before = getattr(instance, '_audit_identity_before', None) or {}
    # Read saved values so update_fields cannot log unsaved in-memory edits.
    after = _snapshot(sender, instance, using)
    fields = [
        field
        for field in SNAPSHOT_FIELDS[sender]
        if field not in {'password', 'photo'} and (created or before.get(field) != after[field])
    ]
    photo_changed = sender is Company and bytes(before.get('photo') or b'') != bytes(after['photo'] or b'')
    target = TARGETS[sender]
    if created or fields or photo_changed:
        details = {'after': {field: after[field] for field in fields}}
        if not created:
            details['before'] = {field: before.get(field) for field in fields}
        if sender is Company:
            details['photo_changed'] = photo_changed
        record(
            f'{target}_{"created" if created else "updated"}',
            actor=current_actor.get(),
            target_type=target,
            target_id=instance.pk,
            details=details,
        )
    if sender is User and not created and before.get('password') != after['password']:
        record('password_changed', actor=current_actor.get(), target_type=target, target_id=instance.pk)


@receiver(pre_delete, sender=User)
@receiver(pre_delete, sender=Company)
@receiver(pre_delete, sender=Group)
def identity_deleted(sender, instance, using='default', **kwargs):
    before = _snapshot(sender, instance, using) or {}
    before = {field: value for field, value in before.items() if field not in {'password', 'photo'}}
    # Record while the actor exists; deletion then nulls its FK but retains its name.
    record(
        f'{TARGETS[sender]}_deleted',
        actor=current_actor.get(),
        target_type=TARGETS[sender],
        target_id=instance.pk,
        details={'before': before},
    )


@receiver(m2m_changed, sender=User.groups.through)
@receiver(m2m_changed, sender=User.user_permissions.through)
@receiver(m2m_changed, sender=Group.permissions.through)
def access_changed(sender, instance, action, reverse, model, pk_set, using, **kwargs):
    relations = {
        User.groups.through: ('groups', 'user_set'),
        User.user_permissions.through: ('user_permissions', 'user_set'),
        Group.permissions.through: ('permissions', 'group_set'),
    }
    relation = relations[sender][int(reverse)]
    key = (sender, reverse)
    if action.startswith('pre_'):
        related = model.objects.using(using) if action == 'pre_add' else getattr(instance, relation).using(using)
        if pk_set is not None:
            related = related.filter(pk__in=pk_set)
        name_field = 'username' if model is User else 'name'
        items = [{'id': item.pk, 'name': getattr(item, name_field)} for item in related.order_by('pk')]
        if not hasattr(instance, '_audit_access_changes'):
            instance._audit_access_changes = {}
        instance._audit_access_changes[key] = items
    elif action.startswith('post_'):
        items = getattr(instance, '_audit_access_changes', {}).pop(key, [])
        if items:
            record(
                'permissions_changed',
                actor=current_actor.get(),
                target_type=TARGETS.get(type(instance), 'permission'),
                target_id=instance.pk,
                details={'relation': relation, 'operation': action[5:], 'items': items},
            )


@receiver(user_logged_in)
def signed_in(sender, request, user, **kwargs):
    record('signed_in', actor=user, target_type='account', target_id=user.pk)


@receiver(user_logged_out)
def signed_out(sender, request, user, **kwargs):
    if user is not None and user.is_authenticated:
        action = 'session_expired' if getattr(request, 'audit_logout_reason', '') == 'session_expired' else 'signed_out'
        record(action, actor=user, target_type='account', target_id=user.pk)


@receiver(user_login_failed)
def sign_in_failed(sender, **kwargs):
    record('sign_in_failed', outcome='failure')
