from django.db.models import Q, Case, When, Value, IntegerField, F, Exists, OuterRef
from django.db.models.functions import Coalesce, Lower
from accounts.permissions import is_support
from .models import Ticket, Message
from .permissions import visible_tickets

QUEUES = [("all","All cases"),("active","All active"),("unassigned","Unassigned"),("mine","My cases"),("waiting","Waiting"),("needs_response","Pending Support"),("pending_customer","Pending Customer"),("waiting_third_party","Pending for third party"),("solution_given","Solution Given"),("completed","Closed")]
FILTER_KEYS = ["q","queue","status","category","component","company","owner","priority","sort"]


def filtered_tickets(user,filters, *, organisation_table=False):
    tickets=visible_tickets(user)
    support=is_support(user)
    if organisation_table and not support and user.is_authenticated and user.is_active and user.company_id:
        tickets = tickets | Ticket.objects.filter(company_id=user.company_id)
    if support or (filters.get("queue") or "all") != "all":
        tickets = tickets.filter(archived_at__isnull=not (support and filters.get("queue") == "archived"))
    query=filters.get("q","").strip()[:200]
    if query:
        replies = Message.objects.filter(ticket_id=OuterRef("pk"), body__icontains=query)
        if not support: replies = replies.filter(visibility="public")
        tickets = tickets.alias(content_match=Exists(replies))
        details=(Q(requester_name_at_submission__icontains=query) | Q(company_name_at_submission__icontains=query) |
                 Q(scenario__icontains=query) | Q(expected_result__icontains=query) |
                 Q(actual_result__icontains=query) | Q(content_match=True))
        if not support: details &= Q(requester=user)
        match=Q(subject__icontains=query) | details
        ref=query.upper().removeprefix("TKT-")
        if ref.isdecimal() and len(ref)<=18:match|=Q(pk=int(ref))
        tickets=tickets.filter(match)
    completed=Q(status__in=["closed","closed_without_response"])
    queue=filters.get("queue","all")
    if queue=="active":tickets=tickets.exclude(completed)
    elif queue=="completed":tickets=tickets.filter(completed)
    elif queue=="solution_given":tickets=tickets.filter(status="solution_given")
    elif queue=="waiting":tickets=tickets.filter(status__in=["pending_support","pending_customer","waiting_third_party"])
    elif queue in {"pending_customer","waiting_third_party"}:tickets=tickets.filter(status=queue)
    elif queue=="needs_response":tickets=tickets.filter(status="pending_support")
    elif support and queue=="unassigned":tickets=tickets.exclude(completed).filter(owner__isnull=True)
    elif support and queue=="mine":tickets=tickets.exclude(completed).filter(owner=user)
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
    sort=filters.get("sort", "")
    key=sort.removeprefix("-")
    fields={"subject":"subject_order", "category":"category_order", "component":"component_order", "status":"status_rank", "priority":"priority_rank", "updated":"public_updated_at"}
    if support:fields.update(company="company_order",owner="owner_order",age="created_at",response="unanswered_since")
    if key in fields:
        if key=="subject":tickets=tickets.annotate(subject_order=Lower("subject"))
        elif key=="category":tickets=tickets.annotate(category_order=Lower(Coalesce("category__name","deleted_category_name")))
        elif key=="component":tickets=tickets.annotate(component_order=Lower(Coalesce("component__name","deleted_component_name")))
        elif key=="company":tickets=tickets.annotate(company_order=Lower("company_name_at_submission"))
        elif key=="owner":
            from django.db.models.functions import Concat, NullIf, Trim
            tickets=tickets.annotate(owner_order=Lower(Coalesce(NullIf(Trim(Concat("owner__first_name",Value(" "),"owner__last_name")),Value("")),"owner__username")))
        elif key=="priority":
            field="effective" if support else "requester_priority"
            tickets=tickets.annotate(priority_rank=Case(*[When(**{field:value},then=Value(rank)) for rank,value in enumerate(["urgent","high","normal","low"])],output_field=IntegerField()))
        elif key=="status":tickets=tickets.annotate(status_rank=Case(*[When(status=value,then=Value(rank)) for rank,value in enumerate(Ticket.Status.values)],output_field=IntegerField()))
        descending=sort.startswith("-")
        if key in {"age","response"}:descending=not descending
        ordering=F(fields[key]).desc(nulls_last=True) if descending else F(fields[key]).asc(nulls_last=True)
        return tickets.order_by(ordering,"pk")
    if support and queue=="needs_response":return tickets.order_by("unanswered_since","pk")
    return tickets.order_by("-public_updated_at","-pk")
