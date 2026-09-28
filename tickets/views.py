from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from accounts.models import User
from accounts.permissions import is_support
from .forms import ComponentForm, TicketForm
from .models import Component, Ticket
from .permissions import visible_messages, visible_tickets
from .workflow import create_ticket, save_component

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
    page = Paginator(tickets, 25).get_page(request.GET.get("page"))
    return render(request, "tickets/list.html", {"page_obj": page, "query": query, "status": status, "statuses": Ticket.Status.choices})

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

@login_required
def ticket_detail(request, ticket_id):
    ticket = get_object_or_404(visible_tickets(request.user), pk=ticket_id)
    events = ticket.events.select_related("actor")
    if not is_support(request.user): events = events.filter(visibility="public")
    return render(request, "tickets/detail.html", {"ticket": ticket, "conversation": visible_messages(request.user, ticket), "events": events})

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
