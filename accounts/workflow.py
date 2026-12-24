from django.core.exceptions import PermissionDenied
from django.db import transaction
from .models import User


@transaction.atomic
def set_user_active(actor, user_id, active):
    users = {
        user.pk: user
        for user in User.objects.select_for_update(no_key=True).filter(pk__in={actor.pk, user_id}).order_by("pk")
    }
    actor = users.get(actor.pk)
    if not actor or not actor.is_active or not actor.is_superuser:
        raise PermissionDenied
    user = users[user_id]
    was_active = user.is_active
    user.is_active = active
    user.save(update_fields=["is_active"])
    if was_active and not active:
        from tickets.workflow import release_owned_cases

        release_owned_cases(actor, user)
    return user
