from django.db.models import Q, Case, When, Value, IntegerField
from django.db.models.functions import Coalesce
from accounts.permissions import is_support
from .models import Ticket
from .permissions import visible_tickets

QUEUES = [("all","All cases"),("active","All active"),("unassigned","Unassigned"),("mine","My cases"),("needs_response","Needs response"),("waiting","Waiting"),("completed","Completed")]
FILTER_KEYS = ["q","queue","status","category","component","company","owner","priority","sort"]


def filtered_tickets(user,filters):
    tickets=visible_tickets(user)
    support=is_support(user)
    query=filters.get("q","").strip()[:200]
    if query:
        match=Q(subject__icontains=query)
        ref=query.upper().removeprefix("TKT-")
        if ref.isdecimal() and len(ref)<=18:match|=Q(pk=int(ref))
        tickets=tickets.filter(match)
    completed=Q(status__in=["resolved","closed"])
    queue=filters.get("queue","all")
    if queue=="active":tickets=tickets.exclude(completed)
    elif queue=="completed":tickets=tickets.filter(completed)
    elif queue=="waiting":tickets=tickets.filter(status__in=["waiting_requester","waiting_third_party"])
    elif support and queue=="unassigned":tickets=tickets.exclude(completed).filter(owner__isnull=True)
    elif support and queue=="mine":tickets=tickets.exclude(completed).filter(owner=user)
    elif support and queue=="needs_response":tickets=tickets.exclude(completed).filter(unanswered_since__isnull=False)
    status=filters.get("status","")
    if status in Ticket.Status.values:tickets=tickets.filter(status=status)
    for key in ["category","component"]+(["company","owner"] if support else []):
        value=filters.get(key,"")
        if value:
            if not value.isdecimal() or len(value)>18:return tickets.none()
            tickets=tickets.filter(**{key+"_id":int(value)})
    priority=filters.get("priority","")
    if support:
        tickets=tickets.annotate(effective=Coalesce("staff_priority_override","requester_priority"))
        if priority in Ticket.Priority.values:tickets=tickets.filter(effective=priority)
    elif priority in Ticket.Priority.values:tickets=tickets.filter(requester_priority=priority)
    if support and queue=="needs_response":return tickets.order_by("unanswered_since","pk")
    if support and filters.get("sort")=="priority":
        return tickets.annotate(priority_rank=Case(*[When(effective=value,then=Value(rank)) for rank,value in enumerate(["urgent","high","normal","low"])],output_field=IntegerField())).order_by("priority_rank","created_at","pk")
    return tickets.order_by("-public_updated_at","-pk")
