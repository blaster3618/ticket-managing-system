from datetime import timedelta
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone
from accounts.models import User
from accounts.permissions import is_support
from .models import Category, Component, ConfigurationEvent, Ticket, TicketEvent, Message, CasePolicy
import uuid


@transaction.atomic
def create_ticket(
    actor,
    requester,
    subject,
    component,
    scenario,
    expected_result,
    actual_result,
    issue_date,
    requester_priority,
    category=None,
    issue_format="plain",
    requester_name="",
    company_name="",
    email=None,
    phone=None,
    position=None,
    department=None,
    additional_emails=None,
    entity=None,
    company=None,
):
    # Lock actor and requester in a stable order for concurrent submissions.
    users = {
        user.pk: user
        for user in User.objects.select_for_update().filter(pk__in={actor.pk, requester.pk}).order_by("pk")
    }
    actor, requester = users[actor.pk], users[requester.pk]
    if not actor.is_active or (actor.pk != requester.pk and not is_support(actor)):
        raise PermissionDenied
    if not requester.is_active or is_support(requester):
        raise ValidationError({"requester": "Select an active customer."})
    if not requester.company_id or not requester.get_full_name().strip():
        raise ValidationError(
            "Ask an administrator to configure the requester's name and group. Your draft has been kept."
        )
    # Recheck membership under the requester lock; the form is not an access boundary.
    from accounts.models import Company, Entity

    company_id = company.pk if company is not None else requester.company_id
    company = Company.available().select_for_update().filter(pk=company_id).first()
    if company is None or (not is_support(actor) and company_id != requester.company_id):
        raise ValidationError({"company": "Select an available group."})
    if entity is None:
        entity = company.entities.get(is_parent=True)
    else:
        entity = Entity.objects.select_for_update().filter(pk=entity.pk, company=company, active=True).first()
        if entity is None:
            raise ValidationError({"entity": "Select an active company within the selected group."})
    component = Component.objects.select_for_update().filter(pk=component.pk).first()
    if component is None:
        raise ValidationError({"component": "This functional module was deleted. Choose another."})
    errors = {}
    if not component.active:
        errors["component"] = "This functional module is no longer active. Choose another."
    if category is not None:
        category = Category.objects.select_for_update().filter(pk=category.pk).first()
        if category is None:
            raise ValidationError({"category": "This category was deleted. Choose another."})
        if not category.active:
            errors["category"] = "Choose an active category."
    if errors:
        raise ValidationError(errors)
    from .rich_text import clean_description

    descriptions = {}
    for field, value in [
        ("scenario", scenario),
        ("expected_result", expected_result),
        ("actual_result", actual_result),
    ]:
        try:
            descriptions[field] = clean_description(value, issue_format, required=field == "scenario")
        except ValidationError as error:
            raise ValidationError({field: error.messages})
    now = timezone.now()
    ticket = Ticket(
        requester=requester,
        created_by=actor,
        company=company,
        entity=entity,
        entity_name_at_submission=entity.name,
        requester_name_at_submission=requester_name.strip() or requester.get_full_name().strip(),
        company_name_at_submission=company_name.strip() or company.name,
        subject=subject.strip(),
        category=category,
        component=component,
        issue_format=issue_format,
        **descriptions,
        issue_date=issue_date,
        requester_priority=requester_priority,
        created_at=now,
        public_updated_at=now,
        internal_updated_at=now,
        unanswered_since=now,
    )
    from .forms import CaseDetailsForm

    contacts = {
        key: value
        for key, value in {
            "email": requester.email if email is None else email,
            "phone": phone,
            "position": position,
            "department": department,
            "additional_emails": additional_emails or [],
        }.items()
        if value is not None
    }
    contact_form = CaseDetailsForm(
        {
            "expected_version": 1,
            "requester_name": ticket.requester_name_at_submission,
            "company_name": ticket.company_name_at_submission,
            "issue_date": issue_date,
            **contacts,
        }
    )
    if not contact_form.is_valid():
        raise ValidationError(contact_form.errors)
    ticket.contact_details = {key: contact_form.cleaned_data[key] for key in contacts}
    ticket.full_clean()
    ticket.save()
    event = TicketEvent.objects.create(
        ticket=ticket,
        actor=actor,
        kind="created",
        visibility="public",
        after={
            "status": "pending_support",
            "category_id": ticket.category_id,
            "component_id": component.pk,
            "requester_priority": requester_priority,
            "company_id": company.pk,
            "entity_id": ticket.entity_id,
            "entity_name": ticket.entity_name,
        },
    )
    from mail_integration.services import notify

    notify(event)
    return ticket


@transaction.atomic
def save_component(actor, component_id_or_none, name=None, sort_order=None, active=True):
    actor = User.objects.get(pk=actor.pk)
    if not is_support(actor):
        raise PermissionDenied
    # Serialize settings writes on the seeded component rows, including fallback checks.
    components = list(Component.objects.select_for_update().order_by("pk"))
    component = next((item for item in components if item.pk == component_id_or_none), None)
    if component_id_or_none is not None and component is None:
        raise ValidationError("This functional module no longer exists.")
    before = (
        {}
        if component is None
        else {"name": component.name, "sort_order": component.sort_order, "active": component.active}
    )
    component = component or Component()
    if (
        component.is_fallback
        and not active
        and not any(item.is_fallback and item.active and item.pk != component.pk for item in components)
    ):
        raise ValidationError({"active": "Keep the last General / Not sure fallback active."})
    component.name = name.strip() if name is not None else component.name
    component.sort_order = sort_order if sort_order is not None else component.sort_order
    component.active = active
    component.full_clean()
    component.save()
    ConfigurationEvent.objects.create(
        component=component,
        actor=actor,
        before=before,
        after={"name": component.name, "sort_order": component.sort_order, "active": component.active},
    )
    return component


def _lock_staff(actor, *other_user_ids):
    users = {
        user.pk: user
        for user in User.objects.select_for_update().filter(pk__in={actor.pk, *other_user_ids}).order_by("pk")
    }
    actor = users.get(actor.pk)
    if actor is None or not is_support(actor):
        raise PermissionDenied
    return actor, users


def _locked_ticket(ticket_id, expected_version=None, *, allow_archived=False, allow_finished=False):
    ticket = Ticket.objects.select_for_update().get(pk=ticket_id)
    if ticket.archived_at and not allow_archived:
        raise ValidationError("This case is archived and read-only. Ask support to restore it before making changes.")
    if ticket.is_finished and not allow_finished:
        raise ValidationError("This case is closed. Create a new case for further assistance.")
    if expected_version is not None and ticket.version != expected_version:
        raise ValidationError(
            (
                "This case changed since you opened it. Your input is kept below. "
                "Reload the case to review the latest changes before submitting again."
            )
        )
    return ticket


def _record_change(ticket, actor, kind, before, after, reason="", public=False):
    now = timezone.now()
    ticket.version += 1
    ticket.internal_updated_at = now
    if public:
        ticket.public_updated_at = now
    ticket.save(
        update_fields=[
            "owner",
            "status",
            "category",
            "component",
            "staff_priority_override",
            "version",
            "internal_updated_at",
            "public_updated_at",
        ]
    )
    return TicketEvent.objects.create(
        ticket=ticket,
        actor=actor,
        kind=kind,
        visibility="public" if public else "internal",
        before=before,
        after=after,
        reason=reason,
    )


@transaction.atomic
def claim_ticket(actor, ticket_id):
    actor, _ = _lock_staff(actor)
    ticket = _locked_ticket(ticket_id)
    if ticket.owner_id is not None:
        owner = ticket.owner.get_full_name() or ticket.owner.username
        raise ValidationError(f"This case is already owned by {owner}.")
    if ticket.is_finished:
        raise ValidationError("Only active cases can be claimed.")
    ticket.owner = actor
    _record_change(
        ticket,
        actor,
        "claimed",
        {"owner_id": None},
        {"owner_id": actor.pk, "owner_name": actor.get_full_name() or actor.username},
    )
    return ticket


@transaction.atomic
def update_ticket(actor, ticket_id, expected_version, component, category=None):
    actor, _ = _lock_staff(actor)
    ticket = _locked_ticket(ticket_id, expected_version)
    component = Component.objects.select_for_update().filter(pk=component.pk).first()
    if component is None:
        raise ValidationError({"component": "This functional module was deleted. Choose another."})
    # Existing inactive classifications may remain while the other field is corrected.
    if not component.active and ticket.component_id != component.pk:
        raise ValidationError({"component": "Choose an active functional module."})
    before = {
        "category_id": ticket.category_id,
        "category_name": ticket.category_label,
        "component_id": ticket.component_id,
        "component_name": ticket.component_label,
    }
    if category is not None:
        category = Category.objects.select_for_update().filter(pk=category.pk).first()
        if category is None:
            raise ValidationError({"category": "This category was deleted. Choose another."})
        if not category.active and ticket.category_id != category.pk:
            raise ValidationError({"category": "Choose an active category."})
        ticket.category = category
    ticket.component = component
    _record_change(
        ticket,
        actor,
        "classification_changed",
        before,
        {
            "category_id": ticket.category_id,
            "category_name": ticket.category_label,
            "component_id": component.pk,
            "component_name": component.name,
        },
        public=True,
    )
    return ticket


@transaction.atomic
def set_priority_override(actor, ticket_id, expected_version, priority_or_none, reason):
    actor, _ = _lock_staff(actor)
    ticket = _locked_ticket(ticket_id, expected_version)
    if priority_or_none is not None and priority_or_none not in Ticket.Priority.values:
        raise ValidationError({"priority_or_none": "Choose a valid priority or clear the override."})
    reason = reason.strip()
    if not reason or len(reason) > 10000:
        raise ValidationError({"reason": "Provide an internal reason of 1–10,000 characters."})
    before = {"staff_priority_override": ticket.staff_priority_override}
    ticket.staff_priority_override = priority_or_none
    _record_change(ticket, actor, "priority_override", before, {"staff_priority_override": priority_or_none}, reason)
    return ticket


@transaction.atomic
def reassign_ticket(actor, ticket_id, expected_version, new_owner, note):
    actor, users = _lock_staff(actor, new_owner.pk)
    new_owner = users.get(new_owner.pk)
    ticket = _locked_ticket(ticket_id, expected_version)
    if ticket.owner_id != actor.pk and not actor.is_superuser:
        raise PermissionDenied
    if ticket.owner_id is None:
        raise ValidationError("Claim this case before handing it over.")
    if not new_owner or not is_support(new_owner):
        raise ValidationError({"new_owner": "Choose an active support member."})
    if ticket.is_finished:
        raise ValidationError("Only active cases can be handed over.")
    if new_owner.pk == ticket.owner_id:
        raise ValidationError({"new_owner": "Choose a different support member."})
    note = note.strip()
    if not note or len(note) > 10000:
        raise ValidationError({"note": "Add an internal handover note of 1–10,000 characters."})
    before = {"owner_id": ticket.owner_id, "owner_name": ticket.owner.get_full_name() or ticket.owner.username}
    ticket.owner = new_owner
    event = _record_change(
        ticket,
        actor,
        "reassigned",
        before,
        {"owner_id": new_owner.pk, "owner_name": new_owner.get_full_name() or new_owner.username},
        note,
    )
    from mail_integration.services import notify

    notify(event)
    return ticket


def release_owned_cases(actor, owner):
    for ticket in (
        Ticket.objects.select_for_update()
        .filter(owner=owner)
        .exclude(status__in=[Ticket.Status.CLOSED, Ticket.Status.CLOSED_WITHOUT_RESPONSE])
        .order_by("pk")
    ):
        ticket.owner = None
        _record_change(
            ticket,
            actor,
            "owner_deactivated",
            {"owner_id": owner.pk, "owner_name": owner.get_full_name() or owner.username},
            {"owner_id": None},
            "Owner account deactivated; returned to the unassigned queue.",
        )


COMPLETED = {Ticket.Status.CLOSED, Ticket.Status.CLOSED_WITHOUT_RESPONSE}


def _case_actor(actor, ticket_id, *, allow_archived=False, allow_finished=False):
    actor = User.objects.select_for_update().get(pk=actor.pk)
    ticket = _locked_ticket(ticket_id, allow_archived=True, allow_finished=True)
    if not actor.is_active or (not is_support(actor) and ticket.requester_id != actor.pk):
        raise PermissionDenied
    if ticket.archived_at and not allow_archived:
        raise ValidationError("This case is archived and read-only. Ask support to restore it before making changes.")
    if ticket.is_finished and not allow_finished:
        raise ValidationError("This case is closed. Create a new case for further assistance.")
    return actor, ticket


def _set_status(ticket, actor, target, *, kind="status_changed", reason=""):
    from datetime import timedelta
    from .models import CasePolicy

    previous = ticket.status
    if previous == target and target != Ticket.Status.SOLUTION_GIVEN:
        return
    now = timezone.now()
    ticket.status = target
    ticket.public_updated_at = now
    ticket.solution_expires_at = None
    ticket.solution_cycle = None
    if target == Ticket.Status.PENDING_SUPPORT:
        ticket.unanswered_since = now
    else:
        ticket.unanswered_since = None
    if target == Ticket.Status.SOLUTION_GIVEN:
        ticket.resolved_at, ticket.resolved_by = now, actor
        ticket.solution_cycle = uuid.uuid4()
        hours = CasePolicy.objects.filter(pk=1).values_list('solution_timeout_hours', flat=True).first()
        ticket.solution_expires_at = now + timedelta(hours=hours) if hours else None
    if target in COMPLETED:
        ticket.closed_at = now
    return TicketEvent.objects.create(
        ticket=ticket,
        actor=actor,
        kind=kind,
        visibility="public",
        before={"status": previous},
        after={"status": target},
        reason=reason,
    )


def _append_message(actor, ticket, body, visibility, body_format="plain", next_status=None, *, transition=False):
    from .rich_text import clean_description

    if ticket.is_finished:
        raise ValidationError("This case is closed. Create a new case for further assistance.")
    body = clean_description(body, body_format, required=True)
    if not body or len(body) > 10000 or visibility not in {"public", "internal"}:
        raise ValidationError("Enter a message of 1–10,000 characters with a valid audience.")
    support = is_support(actor)
    if visibility == "internal" and not support:
        raise PermissionDenied
    if next_status and (not support or visibility != "public"):
        raise PermissionDenied
    if next_status and next_status not in {"keep", "pending_customer", "pending_support", "solution_given"}:
        raise ValidationError("Choose a valid reply action.")
    auto_claimed = support and visibility == "public" and ticket.owner_id is None
    if auto_claimed:
        ticket.owner = actor
        _record_change(
            ticket,
            actor,
            "claimed",
            {"owner_id": None},
            {"owner_id": actor.pk, "owner_name": actor.get_full_name() or actor.username},
        )
    now = timezone.now()
    message = Message.objects.create(
        ticket=ticket, author=actor, body=body, body_format=body_format, visibility=visibility, created_at=now
    )
    ticket.internal_updated_at = now
    ticket.version += 1
    if visibility == "public":
        ticket.public_updated_at = now
        if support:
            ticket.first_response_at = ticket.first_response_at or now
            ticket.last_staff_response_at = now
            if not transition:
                target = (
                    ticket.status
                    if next_status == "keep" or (not next_status and ticket.status == Ticket.Status.SOLUTION_GIVEN)
                    else next_status or Ticket.Status.PENDING_CUSTOMER
                )
                if target != ticket.status or next_status == Ticket.Status.SOLUTION_GIVEN:
                    _set_status(ticket, actor, target)
        else:
            ticket.last_requester_activity_at = now
            if not transition:
                _set_status(ticket, actor, Ticket.Status.PENDING_SUPPORT)
            ticket.unanswered_since = ticket.unanswered_since or now
    ticket.save()
    return message, auto_claimed


@transaction.atomic
def add_message(actor, ticket_id, body, visibility, body_format="plain", next_status=None):
    if next_status == "solution_given":
        CasePolicy.objects.get_or_create(pk=1)
        CasePolicy.objects.select_for_update().get(pk=1)
    actor, ticket = _case_actor(actor, ticket_id)
    message, auto_claimed = _append_message(actor, ticket, body, visibility, body_format, next_status)
    if visibility == "public":
        event = TicketEvent.objects.create(
            ticket=ticket,
            actor=actor,
            kind="public_reply",
            visibility="public",
            after={"status": ticket.status, "auto_claimed": auto_claimed},
        )
        from mail_integration.services import notify

        notify(event, message)
    return message


@transaction.atomic
def transition_ticket(actor, ticket_id, expected_version, target_status, reason):
    if target_status == Ticket.Status.SOLUTION_GIVEN:
        CasePolicy.objects.get_or_create(pk=1)
        CasePolicy.objects.select_for_update().get(pk=1)
    actor, ticket = _case_actor(actor, ticket_id)
    if ticket.version != expected_version:
        raise ValidationError("This case changed. Review the latest state before submitting again; your text is kept.")
    if ticket.is_finished:
        raise ValidationError("This case is closed. Create a new case for further assistance.")
    support = is_support(actor)
    reason = reason.strip()
    if len(reason) > 10000:
        raise ValidationError("Use at most 10,000 characters.")
    if target_status in {"closed", "not_solved"}:
        if ticket.status != Ticket.Status.SOLUTION_GIVEN:
            raise ValidationError("A solution must be proposed before this action.")
        if support and not reason:
            raise ValidationError("Record the customer's confirmation or feedback.")
        reason = reason or (
            "Customer confirmed the solution works."
            if target_status == "closed"
            else "Customer marked the solution as not solved."
        )
        target = Ticket.Status.CLOSED if target_status == "closed" else Ticket.Status.PENDING_SUPPORT
    elif support and target_status in {
        Ticket.Status.PENDING_CUSTOMER,
        Ticket.Status.PENDING_SUPPORT,
        Ticket.Status.SOLUTION_GIVEN,
    }:
        if ticket.status == Ticket.Status.SOLUTION_GIVEN:
            raise ValidationError("Record the customer's confirmation or feedback before proceeding.")
        if target_status == Ticket.Status.SOLUTION_GIVEN and ticket.status != Ticket.Status.PENDING_SUPPORT:
            raise ValidationError("A solution can only be proposed for a case awaiting support.")
        if not reason:
            raise ValidationError("Provide the public question or proposed solution.")
        target = target_status
    elif not support:
        raise PermissionDenied
    else:
        raise ValidationError("Choose a valid case action.")
    message, auto_claimed = _append_message(actor, ticket, reason, "public", transition=True)
    kind = (
        "solution_confirmed"
        if target_status == "closed"
        else "solution_rejected"
        if target_status == "not_solved"
        else "public_reply"
    )
    event = _set_status(ticket, actor, target, kind=kind)
    if event is None:
        event = TicketEvent.objects.create(
            ticket=ticket, actor=actor, kind=kind, visibility="public", after={"status": target}
        )
    event.after["auto_claimed"] = auto_claimed
    event.save(update_fields=["after"])
    ticket.save()
    from mail_integration.services import notify

    notify(event, message)
    return ticket


def close_expired_solutions():
    from .models import CasePolicy

    if not CasePolicy.objects.filter(pk=1, solution_timeout_hours__gt=0).exists():
        return 0
    count = 0
    due = Ticket.objects.filter(
        status=Ticket.Status.SOLUTION_GIVEN, archived_at__isnull=True, solution_expires_at__lte=timezone.now()
    ).values_list('pk', flat=True)
    for ticket_id in due.iterator():
        with transaction.atomic():
            policy = CasePolicy.objects.select_for_update().filter(pk=1).first()
            if not policy or not policy.solution_timeout_hours:
                break
            ticket = Ticket.objects.select_for_update().filter(pk=ticket_id).first()
            if ticket is None:
                continue
            if (
                ticket.archived_at
                or ticket.status != Ticket.Status.SOLUTION_GIVEN
                or not ticket.solution_expires_at
                or ticket.solution_expires_at > timezone.now()
            ):
                continue
            deadline = ticket.solution_expires_at.isoformat()
            cycle = str(ticket.solution_cycle) if ticket.solution_cycle else ""
            event = _set_status(
                ticket,
                None,
                Ticket.Status.CLOSED_WITHOUT_RESPONSE,
                kind="auto_closed",
                reason="No customer response before the admin-configured timeout.",
            )
            event.before.update({"solution_expires_at": deadline, "solution_cycle": cycle})
            event.save(update_fields=["before"])
            ticket.version += 1
            ticket.internal_updated_at = timezone.now()
            ticket.save()
            from mail_integration.services import notify

            notify(event)
            count += 1
    return count


def queue_solution_reminders(now=None):
    """Queue each configured reminder once for the active solution cycle."""
    policy = CasePolicy.objects.filter(pk=1).first()
    if not policy or not policy.solution_timeout_hours:
        return 0
    now = timezone.now() if now is None else now
    count = 0
    due_ids = Ticket.objects.filter(
        status=Ticket.Status.SOLUTION_GIVEN,
        archived_at__isnull=True,
        resolved_at__isnull=False,
        solution_expires_at__isnull=False,
    ).values_list("pk", flat=True)
    for ticket_id in due_ids.iterator():
        with transaction.atomic():
            policy = CasePolicy.objects.select_for_update().filter(pk=1).first()
            if not policy or not policy.solution_timeout_hours:
                break
            ticket = (
                Ticket.objects.select_for_update()
                .filter(
                    pk=ticket_id,
                    status=Ticket.Status.SOLUTION_GIVEN,
                    archived_at__isnull=True,
                    resolved_at__isnull=False,
                    solution_expires_at__isnull=False,
                )
                .first()
            )
            if not ticket:
                continue
            if now >= ticket.solution_expires_at:
                continue
            if ticket.solution_cycle is None:
                ticket.solution_cycle = uuid.uuid4()
                ticket.save(update_fields=["solution_cycle"])
            cycle = str(ticket.solution_cycle)
            for stage in (2, 3):
                days = getattr(policy, f"reminder_stage{stage}_days", 0)
                if not days:
                    continue
                due_at = ticket.solution_expires_at - timedelta(days=days)
                # A reminder at or before the proposal is not a useful deadline reminder.
                if due_at <= ticket.resolved_at or due_at > now:
                    continue
                kind = f"reminder_stage{stage}"
                if TicketEvent.objects.filter(
                    ticket=ticket,
                    kind=kind,
                    after__solution_cycle=cycle,
                ).exists():
                    continue
                event = TicketEvent.objects.create(
                    ticket=ticket,
                    actor=None,
                    kind=kind,
                    visibility="public",
                    before={"status": ticket.status},
                    after={
                        "status": ticket.status,
                        "solution_cycle": cycle,
                        "solution_deadline": ticket.solution_expires_at.isoformat(),
                        "reminder_days": days,
                    },
                    reason="Configured solution deadline reminder.",
                )
                from mail_integration.services import notify

                notify(event)
                count += 1
    return count


@transaction.atomic
def close_duplicate(actor, ticket_id, expected_version, original_id, reason):
    actor, _ = _lock_staff(actor)
    if original_id == ticket_id:
        raise ValidationError("A case cannot be its own duplicate.")
    # Lock both case rows consistently for simultaneous cross-reference attempts.
    cases = {
        item.pk: item
        for item in Ticket.objects.select_for_update().filter(pk__in=[ticket_id, original_id]).order_by("pk")
    }
    ticket = cases.get(ticket_id)
    if ticket is None:
        raise ValidationError("This case no longer exists.")
    if original_id not in cases:
        raise ValidationError("Select an existing original case.")
    if ticket.archived_at:
        raise ValidationError("This case is archived and read-only. Restore it before making changes.")
    if ticket.version != expected_version:
        raise ValidationError("The case changed. Reload before closing it.")
    if ticket.status in COMPLETED:
        raise ValidationError("Only active cases can be closed as duplicates.")
    message, auto_claimed = _append_message(actor, ticket, reason, "public", transition=True)
    previous = ticket.status
    ticket.duplicate_of_id = original_id
    ticket.status = Ticket.Status.CLOSED
    ticket.closed_at = timezone.now()
    ticket.unanswered_since = None
    ticket.solution_expires_at = None
    ticket.solution_cycle = None
    ticket.save(
        update_fields=[
            "duplicate_of",
            "status",
            "closed_at",
            "unanswered_since",
            "solution_expires_at",
            "solution_cycle",
        ]
    )
    TicketEvent.objects.create(
        ticket=ticket,
        actor=actor,
        kind="duplicate_linked",
        visibility="internal",
        after={"original_id": original_id},
        reason=f"Original case: {cases[original_id].reference}",
    )
    event = TicketEvent.objects.create(
        ticket=ticket,
        actor=actor,
        kind="duplicate_closed",
        visibility="public",
        before={"status": previous},
        after={"status": ticket.status, "auto_claimed": auto_claimed},
    )
    from mail_integration.services import notify

    notify(event, message)
    return ticket


@transaction.atomic
def save_category(actor, category_id=None, name=None, active=True):
    actor = User.objects.get(pk=actor.pk)
    if not is_support(actor):
        raise PermissionDenied
    category = Category.objects.select_for_update().get(pk=category_id) if category_id else Category()
    before = {"name": category.name, "active": category.active} if category.pk else {}
    if name is not None:
        category.name = name.strip()
    category.active = active
    category.full_clean()
    category.save()
    ConfigurationEvent.objects.create(
        category=category, actor=actor, before=before, after={"name": category.name, "active": category.active}
    )
    return category


@transaction.atomic
def delete_choice(actor, choice_id, *, category=False):
    actor = User.objects.get(pk=actor.pk)
    if not is_support(actor):
        raise PermissionDenied
    model, field = (Category, "category") if category else (Component, "component")
    list(Ticket.objects.select_for_update().filter(**{field + "_id": choice_id}).order_by("pk"))
    if category:
        choice = model.objects.select_for_update().filter(pk=choice_id).first()
    else:
        # Share save_component's lock order so deletion and deactivation preserve a fallback.
        components = list(Component.objects.select_for_update().order_by("pk"))
        choice = next((item for item in components if item.pk == choice_id), None)
        if (
            choice
            and choice.is_fallback
            and choice.active
            and not any(item.is_fallback and item.active and item.pk != choice.pk for item in components)
        ):
            raise ValidationError("Keep the last General / Not sure fallback active.")
    if choice is None:
        raise ValidationError(
            "This category no longer exists." if category else "This functional module no longer exists."
        )
    # Preserve the label on cases, while deleting the configured choice itself.
    Ticket.objects.filter(**{field: choice}).update(**{"deleted_" + field + "_name": choice.name})
    ConfigurationEvent.objects.create(
        actor=actor,
        **{field: choice},
        before={"id": choice.pk, "name": choice.name, "active": choice.active},
        after={"deleted": True},
    )
    choice.delete()


@transaction.atomic
def archive_ticket(actor, ticket_id, expected_version, *, restore=False):
    actor, _ = _lock_staff(actor)
    ticket = _locked_ticket(ticket_id, expected_version, allow_archived=True, allow_finished=True)
    if bool(ticket.archived_at) == (not restore):
        raise ValidationError("This case is already in the requested archive state.")
    ticket.archived_at = None if restore else timezone.now()
    ticket.save(update_fields=["archived_at"])
    _record_change(ticket, actor, "restored" if restore else "archived", {}, {"archived": not restore})
    return ticket


@transaction.atomic
def delete_ticket(actor, ticket_id, expected_version, confirmation):
    actor, _ = _lock_staff(actor)
    if not actor.is_superuser:
        raise PermissionDenied
    ticket = _locked_ticket(ticket_id, expected_version, allow_archived=True, allow_finished=True)
    if confirmation.strip() != ticket.reference:
        raise ValidationError("Enter the exact case reference to confirm permanent deletion.")
    from .attachments import private_path

    paths = [private_path(key) for key in ticket.attachments.values_list("storage_key", flat=True)]
    from accounts.audit import record

    record(
        'case_deleted',
        actor=actor,
        target_type='case',
        target_id=ticket.pk,
        ticket_id=ticket.pk,
        details={'reference': ticket.reference},
    )
    # Keep related duplicate cases and their recorded history when their original is removed.
    Ticket.objects.filter(duplicate_of=ticket).update(duplicate_of=None)
    ticket.attachments.all().delete()
    ticket.messages.all().delete()
    ticket.events.all().delete()
    ticket.delete()

    def remove_files():
        import logging

        for path in paths:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                logging.getLogger(__name__).exception(
                    "Private attachment cleanup failed; cleanup_attachments will retry"
                )

    transaction.on_commit(remove_files)


@transaction.atomic
def update_case_details(actor, ticket_id, **data):
    actor, ticket = _case_actor(actor, ticket_id)
    from .forms import CaseDetailsForm

    form = CaseDetailsForm(data)
    if not form.is_valid():
        raise ValidationError(form.errors)
    values = form.cleaned_data
    if ticket.version != values.pop("expected_version"):
        raise ValidationError("This case changed. Reload it before saving; your input is kept.")
    before = {
        "requester_name": ticket.requester_name_at_submission,
        "company_name": ticket.company_name_at_submission,
        "issue_date": ticket.issue_date.isoformat() if ticket.issue_date else None,
        "additional_emails": ticket.contact_details.get("additional_emails", []),
        **{field: getattr(ticket, "contact_" + field) for field in ["email", "phone", "position", "department"]},
    }
    ticket.requester_name_at_submission = values["requester_name"]
    ticket.company_name_at_submission = values["company_name"]
    ticket.issue_date = values["issue_date"]
    ticket.contact_details = {
        field: values[field] for field in ["email", "phone", "position", "department", "additional_emails"]
    }
    ticket.save(
        update_fields=["requester_name_at_submission", "company_name_at_submission", "issue_date", "contact_details"]
    )
    after = {**values, "issue_date": ticket.issue_date.isoformat() if ticket.issue_date else None}
    _record_change(ticket, actor, "details_updated", before, after, public=True)
    return ticket
