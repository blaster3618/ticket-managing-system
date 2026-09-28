from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone
from accounts.models import User
from accounts.permissions import is_support
from .models import Category, Component, ConfigurationEvent, Ticket, TicketEvent

@transaction.atomic
def create_ticket(actor, requester, subject, category, component, scenario, expected_result, actual_result, issue_date, requester_priority):
    actor = User.objects.get(pk=actor.pk)
    if not actor.is_active or (actor.pk != requester.pk and not is_support(actor)):
        raise PermissionDenied
    requester = User.objects.select_for_update(of=("self",)).select_related("company").get(pk=requester.pk)
    if not requester.is_active:
        raise ValidationError({"requester": "Select an active requester."})
    if not requester.company_id or not requester.get_full_name().strip():
        raise ValidationError("Ask an administrator to configure the requester's name and company. Your draft has been kept.")
    category = Category.objects.select_for_update().get(pk=category.pk)
    component = Component.objects.select_for_update().get(pk=component.pk)
    errors = {}
    if not category.active: errors["category"] = "This category is no longer active. Choose another."
    if not component.active: errors["component"] = "This component is no longer active. Choose another."
    if errors: raise ValidationError(errors)
    now = timezone.now()
    ticket = Ticket(requester=requester, created_by=actor, company=requester.company, requester_name_at_submission=requester.get_full_name().strip(), company_name_at_submission=requester.company.name, subject=subject.strip(), category=category, component=component, scenario=scenario.strip(), expected_result=expected_result.strip(), actual_result=actual_result.strip(), issue_date=issue_date, requester_priority=requester_priority, created_at=now, public_updated_at=now, internal_updated_at=now, unanswered_since=now)
    ticket.full_clean()
    ticket.save()
    TicketEvent.objects.create(ticket=ticket, actor=actor, kind="created", visibility="public", after={"status": "new", "category_id": category.pk, "component_id": component.pk, "requester_priority": requester_priority})
    return ticket

@transaction.atomic
def save_component(actor, component_id_or_none, name, sort_order, active):
    actor = User.objects.get(pk=actor.pk)
    if not is_support(actor): raise PermissionDenied
    # Serialize settings writes on the seeded component rows, including fallback checks.
    components = list(Component.objects.select_for_update().order_by("pk"))
    component = next((item for item in components if item.pk == component_id_or_none), None)
    if component_id_or_none is not None and component is None:
        raise ValidationError("This component no longer exists.")
    before = {} if component is None else {"name": component.name, "sort_order": component.sort_order, "active": component.active}
    component = component or Component()
    if component.is_fallback and not active and not any(item.is_fallback and item.active and item.pk != component.pk for item in components):
        raise ValidationError({"active": "Keep the last General / Not sure fallback active."})
    component.name, component.sort_order, component.active = name.strip(), sort_order, active
    component.full_clean()
    component.save()
    ConfigurationEvent.objects.create(component=component, actor=actor, before=before, after={"name": component.name, "sort_order": component.sort_order, "active": component.active})
    return component
