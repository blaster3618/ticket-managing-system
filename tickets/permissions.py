from django.core.exceptions import PermissionDenied
from accounts.permissions import is_support
from .models import Ticket


def visible_tickets(user):
    if not user.is_authenticated or not user.is_active:
        return Ticket.objects.none()
    tickets = Ticket.objects.select_related("requester", "company", "category", "component", "owner")
    return tickets if is_support(user) else tickets.filter(requester=user)


def visible_messages(user, ticket):
    if not visible_tickets(user).filter(pk=ticket.pk).exists():
        raise PermissionDenied
    messages = ticket.messages.select_related("author")
    return messages if is_support(user) else messages.filter(visibility="public")
