from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone
from accounts.models import User
from accounts.permissions import is_support
from .models import Category, Component, ConfigurationEvent, Ticket, TicketEvent, Message, CasePolicy

@transaction.atomic
def create_ticket(actor, requester, subject, component, scenario, expected_result, actual_result, issue_date, requester_priority, category=None, issue_format="plain", requester_name="", company_name="", email=None, phone=None, position=None, department=None):
    # Lock actor and requester in a stable order for concurrent submissions.
    users = {user.pk: user for user in User.objects.select_for_update().filter(pk__in={actor.pk, requester.pk}).order_by("pk")}
    actor, requester = users[actor.pk], users[requester.pk]
    if not actor.is_active or (actor.pk != requester.pk and not is_support(actor)):
        raise PermissionDenied
    if not requester.is_active or is_support(requester):
        raise ValidationError({"requester": "Select an active customer."})
    if not requester.company_id or not requester.get_full_name().strip():
        raise ValidationError("Ask an administrator to configure the requester's name and company. Your draft has been kept.")
    component = Component.objects.select_for_update().filter(pk=component.pk).first()
    if component is None: raise ValidationError({"component": "This functional module was deleted. Choose another."})
    errors = {}
    if not component.active: errors["component"] = "This functional module is no longer active. Choose another."
    if category is not None:
        category = Category.objects.select_for_update().filter(pk=category.pk).first()
        if category is None: raise ValidationError({"category": "This category was deleted. Choose another."})
        if not category.active: errors["category"] = "Choose an active category."
    if errors: raise ValidationError(errors)
    from .rich_text import clean_description
    descriptions = {}
    for field, value in [("scenario", scenario), ("expected_result", expected_result), ("actual_result", actual_result)]:
        try: descriptions[field] = clean_description(value, issue_format, required=field == "scenario")
        except ValidationError as error: raise ValidationError({field: error.messages})
    now = timezone.now()
    ticket = Ticket(requester=requester, created_by=actor, company=requester.company, requester_name_at_submission=requester_name.strip() or requester.get_full_name().strip(), company_name_at_submission=company_name.strip() or requester.company.name, subject=subject.strip(), category=category, component=component, issue_format=issue_format, **descriptions, issue_date=issue_date, requester_priority=requester_priority, created_at=now, public_updated_at=now, internal_updated_at=now, unanswered_since=now)
    from .forms import CaseDetailsForm
    contacts = {key:value for key,value in {"email":email,"phone":phone,"position":position,"department":department}.items() if value is not None}
    contact_form = CaseDetailsForm({"expected_version":1,"requester_name":ticket.requester_name_at_submission,"company_name":ticket.company_name_at_submission,"issue_date":issue_date, **contacts})
    if not contact_form.is_valid(): raise ValidationError(contact_form.errors)
    ticket.contact_details = {key:contact_form.cleaned_data[key] for key in contacts}
    ticket.full_clean()
    ticket.save()
    TicketEvent.objects.create(ticket=ticket, actor=actor, kind="created", visibility="public", after={"status": "pending_support", "category_id": ticket.category_id, "component_id": component.pk, "requester_priority": requester_priority})
    from mail_integration.services import queue_case
    queue_case(ticket)
    return ticket

@transaction.atomic
def save_component(actor, component_id_or_none, name=None, sort_order=None, active=True):
    actor = User.objects.get(pk=actor.pk)
    if not is_support(actor): raise PermissionDenied
    # Serialize settings writes on the seeded component rows, including fallback checks.
    components = list(Component.objects.select_for_update().order_by("pk"))
    component = next((item for item in components if item.pk == component_id_or_none), None)
    if component_id_or_none is not None and component is None:
        raise ValidationError("This functional module no longer exists.")
    before = {} if component is None else {"name": component.name, "sort_order": component.sort_order, "active": component.active}
    component = component or Component()
    if component.is_fallback and not active and not any(item.is_fallback and item.active and item.pk != component.pk for item in components):
        raise ValidationError({"active": "Keep the last General / Not sure fallback active."})
    component.name = name.strip() if name is not None else component.name
    component.sort_order = sort_order if sort_order is not None else component.sort_order
    component.active = active
    component.full_clean()
    component.save()
    ConfigurationEvent.objects.create(component=component, actor=actor, before=before, after={"name": component.name, "sort_order": component.sort_order, "active": component.active})
    return component


def effective_priority(ticket):
    return ticket.staff_priority_override or ticket.requester_priority


def _lock_staff(actor, *other_user_ids):
    users = {user.pk: user for user in User.objects.select_for_update().filter(pk__in={actor.pk, *other_user_ids}).order_by("pk")}
    actor = users.get(actor.pk)
    if actor is None or not is_support(actor):
        raise PermissionDenied
    return actor, users


def _locked_ticket(ticket_id, expected_version=None, *, allow_archived=False, allow_finished=False):
    ticket = Ticket.objects.select_for_update().get(pk=ticket_id)
    if ticket.archived_at and not allow_archived:
        raise ValidationError("This case is archived and read-only. Ask support to restore it before making changes.")
    if ticket.is_finished and not allow_finished:
        raise ValidationError("This case is finished. Create a new ticket for further help.")
    if expected_version is not None and ticket.version != expected_version:
        raise ValidationError("This case changed since you opened it. Your input is kept below. Reload the case to review the latest changes before submitting again.")
    return ticket


def _record_change(ticket, actor, kind, before, after, reason="", public=False):
    now = timezone.now()
    ticket.version += 1
    ticket.internal_updated_at = now
    if public: ticket.public_updated_at = now
    ticket.save(update_fields=["owner", "status", "category", "component", "staff_priority_override", "version", "internal_updated_at", "public_updated_at"])
    TicketEvent.objects.create(ticket=ticket, actor=actor, kind=kind, visibility="public" if public else "internal", before=before, after=after, reason=reason)
    return ticket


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
    _record_change(ticket, actor, "claimed", {"owner_id": None}, {"owner_id": actor.pk, "owner_name": actor.get_full_name() or actor.username})
    return ticket


@transaction.atomic
def update_ticket(actor, ticket_id, expected_version, component, category=None):
    actor, _ = _lock_staff(actor)
    ticket = _locked_ticket(ticket_id, expected_version)
    component = Component.objects.select_for_update().filter(pk=component.pk).first()
    if component is None: raise ValidationError({"component": "This functional module was deleted. Choose another."})
    # Existing inactive classifications may remain while the other field is corrected.
    if not component.active and ticket.component_id != component.pk:
        raise ValidationError({"component": "Choose an active functional module."})
    before = {"category_id": ticket.category_id, "category_name": ticket.category_label, "component_id": ticket.component_id, "component_name": ticket.component_label}
    if category is not None:
        category = Category.objects.select_for_update().filter(pk=category.pk).first()
        if category is None: raise ValidationError({"category": "This category was deleted. Choose another."})
        if not category.active and ticket.category_id != category.pk:
            raise ValidationError({"category": "Choose an active category."})
        ticket.category = category
    ticket.component = component
    return _record_change(ticket, actor, "classification_changed", before, {"category_id": ticket.category_id, "category_name": ticket.category_label, "component_id": component.pk, "component_name": component.name}, public=True)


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
    return _record_change(ticket, actor, "priority_override", before, {"staff_priority_override": priority_or_none}, reason)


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
    return _record_change(ticket, actor, "reassigned", before, {"owner_id": new_owner.pk, "owner_name": new_owner.get_full_name() or new_owner.username}, note)


def release_owned_cases(actor, owner):
    for ticket in Ticket.objects.select_for_update().filter(owner=owner).exclude(status__in=[Ticket.Status.CLOSED, Ticket.Status.CLOSED_WITHOUT_RESPONSE]).order_by("pk"):
        ticket.owner = None
        _record_change(ticket, actor, "owner_deactivated", {"owner_id": owner.pk, "owner_name": owner.get_full_name() or owner.username}, {"owner_id": None}, "Owner account deactivated; returned to the unassigned queue.")


COMPLETED = {Ticket.Status.CLOSED, Ticket.Status.CLOSED_WITHOUT_RESPONSE}


def _case_actor(actor, ticket_id, *, allow_archived=False, allow_finished=False):
    actor = User.objects.select_for_update().get(pk=actor.pk)
    ticket = _locked_ticket(ticket_id, allow_archived=True, allow_finished=True)
    if not actor.is_active or (not is_support(actor) and ticket.requester_id != actor.pk):
        raise PermissionDenied
    if ticket.archived_at and not allow_archived:
        raise ValidationError("This case is archived and read-only. Ask support to restore it before making changes.")
    if ticket.is_finished and not allow_finished:
        raise ValidationError("This case is finished. Create a new ticket for further help.")
    return actor, ticket


def _set_status(ticket, actor, target, *, kind="status_changed", reason=""):
    from datetime import timedelta
    from .models import CasePolicy
    previous = ticket.status
    if previous == target: return
    now = timezone.now()
    ticket.status = target
    ticket.public_updated_at = now
    ticket.solution_expires_at = None
    if target == Ticket.Status.PENDING_SUPPORT:
        ticket.unanswered_since = now
    else:
        ticket.unanswered_since = None
    if target == Ticket.Status.SOLUTION_GIVEN:
        ticket.resolved_at, ticket.resolved_by = now, actor
        days = CasePolicy.objects.filter(pk=1).values_list('solution_timeout_days',flat=True).first()
        ticket.solution_expires_at = now + timedelta(days=days) if days else None
    if target in COMPLETED: ticket.closed_at = now
    TicketEvent.objects.create(ticket=ticket,actor=actor,kind=kind,visibility="public",before={"status":previous},after={"status":target},reason=reason)


def _append_message(actor, ticket, body, visibility, body_format="plain", next_status=None, *, transition=False):
    from .rich_text import clean_description
    if ticket.is_finished: raise ValidationError("This case is finished. Create a new ticket for further help.")
    body = clean_description(body, body_format, required=True)
    if not body or len(body) > 10000 or visibility not in {"public", "internal"}:
        raise ValidationError("Enter a message of 1–10,000 characters with a valid audience.")
    support = is_support(actor)
    if visibility == "internal" and not support: raise PermissionDenied
    if next_status and (not support or visibility != "public"): raise PermissionDenied
    if next_status and next_status not in {"keep", "pending_customer", "pending_support", "waiting_third_party", "solution_given"}:
        raise ValidationError("Choose a valid reply action.")
    if ticket.status == Ticket.Status.SOLUTION_GIVEN and next_status not in {None, "", "keep"}:
        raise ValidationError("This case is awaiting solution confirmation. Keep its current status when following up.")
    if next_status == "solution_given" and ticket.status != Ticket.Status.PENDING_SUPPORT:
        raise ValidationError("Only a Pending Support case can receive a proposed solution.")
    if support and visibility == "public" and ticket.owner_id is None:
        ticket.owner = actor
        _record_change(ticket, actor, "claimed", {"owner_id": None}, {"owner_id": actor.pk, "owner_name": actor.get_full_name() or actor.username})
    now = timezone.now()
    message = Message.objects.create(ticket=ticket, author=actor, body=body, body_format=body_format, visibility=visibility, created_at=now)
    ticket.internal_updated_at = now
    ticket.version += 1
    if visibility == "public":
        ticket.public_updated_at = now
        if support:
            ticket.first_response_at = ticket.first_response_at or now
            ticket.last_staff_response_at = now
            if not transition:
                target = ticket.status if next_status == "keep" or (not next_status and ticket.status == Ticket.Status.SOLUTION_GIVEN) else next_status or Ticket.Status.PENDING_CUSTOMER
                _set_status(ticket, actor, target)
        else:
            ticket.last_requester_activity_at = now
            if not transition: _set_status(ticket, actor, Ticket.Status.PENDING_SUPPORT)
            ticket.unanswered_since = ticket.unanswered_since or now
    ticket.save()
    from mail_integration.services import queue_case
    queue_case(ticket, message)
    return message


@transaction.atomic
def add_message(actor, ticket_id, body, visibility, body_format="plain", next_status=None):
    if next_status == "solution_given":
        CasePolicy.objects.get_or_create(pk=1)
        CasePolicy.objects.select_for_update().get(pk=1)
    actor, ticket = _case_actor(actor, ticket_id)
    return _append_message(actor, ticket, body, visibility, body_format, next_status)


@transaction.atomic
def transition_ticket(actor, ticket_id, expected_version, target_status, reason):
    if target_status == Ticket.Status.SOLUTION_GIVEN:
        CasePolicy.objects.get_or_create(pk=1)
        CasePolicy.objects.select_for_update().get(pk=1)
    actor, ticket = _case_actor(actor, ticket_id)
    if ticket.version != expected_version: raise ValidationError("This case changed. Review the latest state before submitting again; your text is kept.")
    if ticket.is_finished: raise ValidationError("This case is finished. Create a new ticket for further help.")
    support = is_support(actor)
    reason = reason.strip()
    if len(reason)>10000: raise ValidationError("Use at most 10,000 characters.")
    if target_status in {"closed", "not_solved"}:
        if ticket.status != Ticket.Status.SOLUTION_GIVEN: raise ValidationError("A solution must be given before this action.")
        if support and not reason: raise ValidationError("Record the customer's confirmation or feedback.")
        reason = reason or ("Customer confirmed the solution works." if target_status == "closed" else "Customer marked the solution as not solved.")
        target = Ticket.Status.CLOSED if target_status == "closed" else Ticket.Status.PENDING_SUPPORT
    elif support and target_status in {Ticket.Status.PENDING_CUSTOMER,Ticket.Status.PENDING_SUPPORT,Ticket.Status.WAITING_THIRD_PARTY,Ticket.Status.SOLUTION_GIVEN}:
        if ticket.status == Ticket.Status.SOLUTION_GIVEN:
            raise ValidationError("Record the customer's confirmation or Not solved feedback first.")
        if target_status == Ticket.Status.SOLUTION_GIVEN and ticket.status != Ticket.Status.PENDING_SUPPORT:
            raise ValidationError("Only a Pending Support case can receive a proposed solution.")
        if not reason: raise ValidationError("Provide the public question or proposed solution.")
        target = target_status
    elif not support: raise PermissionDenied
    else: raise ValidationError("Choose a valid case action.")
    _append_message(actor, ticket, reason, "public", transition=True)
    _set_status(ticket, actor, target, kind="reopened" if target_status == "not_solved" else "status_changed")
    ticket.save()
    return ticket


@transaction.atomic
def customer_attachment_activity(actor, ticket_id):
    if is_support(actor): return
    actor, ticket = _case_actor(actor, ticket_id, allow_archived=True, allow_finished=True)
    if ticket.archived_at or ticket.is_finished: return
    now = timezone.now()
    _set_status(ticket, actor, Ticket.Status.PENDING_SUPPORT)
    ticket.last_requester_activity_at = ticket.public_updated_at = ticket.internal_updated_at = now
    ticket.unanswered_since = ticket.unanswered_since or now
    ticket.version += 1
    ticket.save()


def close_expired_solutions():
    from .models import CasePolicy
    if not CasePolicy.objects.filter(pk=1,solution_timeout_days__gt=0).exists(): return 0
    count = 0
    due = Ticket.objects.filter(status=Ticket.Status.SOLUTION_GIVEN,archived_at__isnull=True,solution_expires_at__lte=timezone.now()).values_list('pk',flat=True)
    for ticket_id in due.iterator():
        with transaction.atomic():
            policy = CasePolicy.objects.select_for_update().filter(pk=1).first()
            if not policy or not policy.solution_timeout_days: break
            ticket = Ticket.objects.select_for_update().filter(pk=ticket_id).first()
            if ticket is None: continue
            if ticket.archived_at or ticket.status != Ticket.Status.SOLUTION_GIVEN or not ticket.solution_expires_at or ticket.solution_expires_at > timezone.now(): continue
            _set_status(ticket,None,Ticket.Status.CLOSED_WITHOUT_RESPONSE,kind="auto_closed",reason="No customer response before the admin-configured timeout.")
            ticket.version += 1
            ticket.internal_updated_at = timezone.now()
            ticket.save()
            count += 1
    return count


@transaction.atomic
def close_duplicate(actor, ticket_id, expected_version, original_id, reason):
    actor, _ = _lock_staff(actor)
    if original_id == ticket_id: raise ValidationError("A case cannot be its own duplicate.")
    # Lock both case rows consistently for simultaneous cross-reference attempts.
    cases = {item.pk:item for item in Ticket.objects.select_for_update().filter(pk__in=[ticket_id, original_id]).order_by("pk")}
    ticket = cases[ticket_id]
    if original_id not in cases: raise ValidationError("Select an existing original case.")
    if ticket.version != expected_version: raise ValidationError("The case changed. Reload before closing it.")
    if ticket.status in COMPLETED: raise ValidationError("Only active cases can be closed as duplicates.")
    _append_message(actor,ticket,reason,"public",transition=True)
    previous = ticket.status
    ticket.duplicate_of_id = original_id
    ticket.status = Ticket.Status.CLOSED
    ticket.closed_at = timezone.now()
    ticket.unanswered_since = None
    ticket.solution_expires_at = None
    ticket.save(update_fields=["duplicate_of", "status", "closed_at", "unanswered_since", "solution_expires_at"])
    TicketEvent.objects.create(ticket=ticket,actor=actor,kind="duplicate_linked",visibility="internal",after={"original_id":original_id},reason=f"Original case: {cases[original_id].reference}")
    TicketEvent.objects.create(ticket=ticket,actor=actor,kind="status_changed",visibility="public",before={"status":previous},after={"status":ticket.status})
    return ticket


@transaction.atomic
def save_category(actor, category_id=None, name=None, active=True):
    actor = User.objects.get(pk=actor.pk)
    if not is_support(actor): raise PermissionDenied
    category = Category.objects.select_for_update().get(pk=category_id) if category_id else Category()
    before = {"name": category.name, "active": category.active} if category.pk else {}
    if name is not None: category.name = name.strip()
    category.active = active
    category.full_clean()
    category.save()
    ConfigurationEvent.objects.create(category=category, actor=actor, before=before,
                                      after={"name": category.name, "active": category.active})
    return category


@transaction.atomic
def delete_choice(actor, choice_id, *, category=False):
    actor = User.objects.get(pk=actor.pk)
    if not is_support(actor): raise PermissionDenied
    model, field = (Category, "category") if category else (Component, "component")
    list(Ticket.objects.select_for_update().filter(**{field+"_id": choice_id}).order_by("pk"))
    choice = model.objects.select_for_update().get(pk=choice_id)
    # Preserve the label on cases, while deleting the configured choice itself.
    Ticket.objects.filter(**{field: choice}).update(**{"deleted_"+field+"_name": choice.name})
    ConfigurationEvent.objects.create(actor=actor, **{field: choice},
        before={"id":choice.pk, "name":choice.name, "active":choice.active}, after={"deleted":True})
    choice.delete()


@transaction.atomic
def archive_ticket(actor, ticket_id, expected_version, *, restore=False):
    actor, _ = _lock_staff(actor)
    ticket = _locked_ticket(ticket_id, expected_version, allow_archived=True, allow_finished=True)
    if bool(ticket.archived_at) == (not restore):
        raise ValidationError("This case is already in the requested archive state.")
    ticket.archived_at = None if restore else timezone.now()
    ticket.save(update_fields=["archived_at"])
    return _record_change(ticket, actor, "restored" if restore else "archived", {}, {"archived": not restore})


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
                logging.getLogger(__name__).exception("Private attachment cleanup failed; cleanup_attachments will retry")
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
    before = {"requester_name":ticket.requester_name_at_submission, "company_name":ticket.company_name_at_submission,
              "issue_date":ticket.issue_date.isoformat() if ticket.issue_date else None,
              **{field:getattr(ticket, "contact_"+field) for field in ["email","phone","position","department"]}}
    ticket.requester_name_at_submission = values["requester_name"]
    ticket.company_name_at_submission = values["company_name"]
    ticket.issue_date = values["issue_date"]
    ticket.contact_details = {field:values[field] for field in ["email","phone","position","department"]}
    ticket.save(update_fields=["requester_name_at_submission", "company_name_at_submission", "issue_date", "contact_details"])
    after = {**values, "issue_date":ticket.issue_date.isoformat() if ticket.issue_date else None}
    return _record_change(ticket, actor, "details_updated", before, after, public=True)
