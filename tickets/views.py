from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db.models import Q, Case, When, Value, IntegerField
from django.db.models.functions import Coalesce
from django.views.decorators.http import require_POST
from django.shortcuts import get_object_or_404, redirect, render
from accounts.models import User
from accounts.permissions import is_support
from .forms import ComponentForm, TicketForm, ClassificationForm, PriorityOverrideForm, HandoverForm
from .models import Component, Ticket
from .permissions import visible_messages, visible_tickets
from .workflow import create_ticket, save_component, claim_ticket, update_ticket, set_priority_override, reassign_ticket

@login_required
def ticket_list(request):
    tickets = visible_tickets(request.user)
    query = request.GET.get("q", "").strip()[:200]
    if query:
        reference = query.upper().removeprefix("TKT-")
        match = Q(subject__icontains=query)
        if reference.isdecimal() and len(reference) <= 18: match |= Q(pk=int(reference))
        tickets = tickets.filter(match)
    status = request.GET.get("status", "")
    if status in Ticket.Status.values: tickets = tickets.filter(status=status)
    sort = request.GET.get("sort", "")
    if is_support(request.user) and sort == "priority":
        tickets = tickets.annotate(effective=Coalesce("staff_priority_override", "requester_priority")).annotate(priority_rank=Case(*[When(effective=value, then=Value(rank)) for rank,value in enumerate(["urgent", "high", "normal", "low"])], output_field=IntegerField())).order_by("priority_rank", "created_at", "pk")
    page = Paginator(tickets, 25).get_page(request.GET.get("page"))
    return render(request, "tickets/list.html", {"page_obj": page, "query": query, "status": status, "statuses": Ticket.Status.choices, "sort": sort})

@login_required
def ticket_create(request):
    support = is_support(request.user)
    selected = request.POST.get("requester") if request.method == "POST" else request.GET.get("requester", str(request.user.pk))
    requester = request.user
    if support:
        requester = User.objects.filter(pk=selected, is_active=True).select_related("company").first() if selected and selected.isdecimal() and len(selected)<19 else None
    form = TicketForm(request.POST or None, actor=request.user, initial={"requester": requester})
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data.copy()
        data["requester"] = data.get("requester", request.user)
        try:
            ticket = create_ticket(actor=request.user, **data)
        except ValidationError as error:
            form.add_error(None, error) if not hasattr(error, "error_dict") else add_form_errors(form, error)
        else:
            messages.success(request, f"{ticket.reference} saved. Your support team can now review it.")
            return redirect("ticket_detail", ticket_id=ticket.pk)
    return render(request, "tickets/create.html", {"form": form, "selected_requester": requester, "requesters": User.objects.filter(is_active=True).select_related("company").order_by("username") if support else []})

def add_form_errors(form, error):
    for field, errors in error.error_dict.items():
        for item in errors: form.add_error(field if field in form.fields else None, item)

def detail_response(request, ticket, bound_forms=None, action_error=None, status=200):
    events = ticket.events.select_related("actor")
    support = is_support(request.user)
    context = {"ticket": ticket, "conversation": visible_messages(request.user, ticket), "events": events if support else events.filter(visibility="public"), "action_error": action_error}
    if support:
        initial = {"expected_version": ticket.version}
        context.update({
            "classification_form": ClassificationForm(ticket=ticket, initial={**initial, "category":ticket.category_id, "component":ticket.component_id}),
            "priority_form": PriorityOverrideForm(initial={**initial, "priority_or_none":ticket.staff_priority_override}),
            "handover_form": HandoverForm(initial=initial),
            "can_handover": ticket.owner_id and (ticket.owner_id == request.user.pk or request.user.is_superuser),
            "active_case": ticket.status not in [Ticket.Status.RESOLVED, Ticket.Status.CLOSED],
        })
        context.update(bound_forms or {})
    return render(request, "tickets/detail.html", context, status=status)

@login_required
def ticket_detail(request, ticket_id):
    ticket = get_object_or_404(visible_tickets(request.user), pk=ticket_id)
    return detail_response(request, ticket)

@login_required
@require_POST
def ticket_action(request, ticket_id, action):
    if not is_support(request.user): raise PermissionDenied
    ticket = get_object_or_404(visible_tickets(request.user), pk=ticket_id)
    if action == "claim":
        try:
            claim_ticket(request.user, ticket_id)
        except ValidationError as error:
            ticket.refresh_from_db()
            return detail_response(request, ticket, action_error=" ".join(error.messages), status=409)
    else:
        form_class, form_name, operation = {
            "classify": (ClassificationForm, "classification_form", update_ticket),
            "priority": (PriorityOverrideForm, "priority_form", set_priority_override),
            "reassign": (HandoverForm, "handover_form", reassign_ticket),
        }[action]
        form = form_class(request.POST, **({"ticket": ticket} if action == "classify" else {}))
        if form.is_valid():
            try:
                operation(request.user, ticket_id, **form.cleaned_data)
            except ValidationError as error:
                if hasattr(error, "error_dict"): add_form_errors(form, error)
                else: form.add_error(None, error)
            else:
                messages.success(request, "Case updated.")
                return redirect("ticket_detail", ticket_id=ticket_id)
        ticket.refresh_from_db()
        return detail_response(request, ticket, {form_name: form}, status=409)
    messages.success(request, "Case claimed. Teammates can still help update it.")
    return redirect("ticket_detail", ticket_id=ticket_id)

@login_required
def component_settings(request, component_id=None):
    if not is_support(request.user): raise PermissionDenied
    component = get_object_or_404(Component, pk=component_id) if component_id else None
    form = ComponentForm(request.POST or None, instance=component)
    if request.method == "POST" and form.is_valid():
        try:
            save_component(request.user, component_id, **form.cleaned_data)
        except ValidationError as error:
            if hasattr(error, "error_dict"): add_form_errors(form, error)
            else: form.add_error(None, error)
        else:
            messages.success(request, "Component settings saved.")
            return redirect("component_settings")
    return render(request, "tickets/settings.html", {"form": form, "component": component, "components": Component.objects.all()})
