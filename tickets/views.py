from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import DatabaseError
from .attachments import upload_attachment, visible_attachments, retry_attachment, download_attachment
from django.core.paginator import Paginator
from django.db.models import Q, Count
from django.views.decorators.http import require_POST
from django.views.decorators.clickjacking import xframe_options_sameorigin
from django.shortcuts import get_object_or_404, redirect, render
from django.http import JsonResponse
from django.urls import reverse
from accounts.models import User
from accounts.permissions import is_support
from .forms import ComponentForm, TicketForm, ClassificationForm, PriorityOverrideForm, HandoverForm, MessageForm, TransitionForm, DuplicateForm
from .models import Category, Component, Ticket
from .upload_policies import effective_policy, MB
from .permissions import visible_messages, visible_tickets
from .workflow import create_ticket, save_component, claim_ticket, update_ticket, set_priority_override, reassign_ticket, add_message, transition_ticket, close_duplicate

@login_required
@xframe_options_sameorigin
def ticket_list(request):
    from .queries import filtered_tickets,FILTER_KEYS
    filters={key:request.GET.get(key,"") for key in FILTER_KEYS}
    tickets=filtered_tickets(request.user,filters,organisation_table=True)
    page=Paginator(tickets,25).get_page(request.GET.get("page"))
    if not is_support(request.user): tickets = tickets.filter(requester=request.user)
    metrics=tickets.filter(archived_at__isnull=True).aggregate(active=Count("id",filter=~Q(status__in=["closed","closed_without_response"])),needs_response=Count("id",filter=Q(status="pending_support")),unassigned=Count("id",filter=~Q(status__in=["closed","closed_without_response"]) & Q(owner__isnull=True)),waiting=Count("id",filter=Q(status="pending_customer")),completed=Count("id",filter=Q(status__in=["closed","closed_without_response"])))
    params=request.GET.copy();params.pop("page",None)
    columns=[("subject","Case / Subject"),("category","Category"),("component","Functional Module")]
    if is_support(request.user):columns += [("company","Company"),("owner","Owner"),("age","Age"),("response","Awaiting response")]
    columns += [("status","Status"),("priority","Priority"),("updated","Updated")]
    selected_sort=filters["sort"]
    if selected_sort.removeprefix("-") not in dict(columns):
        selected_sort="-response" if is_support(request.user) and filters["queue"]=="needs_response" else "-updated"
    headers=[]
    for key,label in columns:
        active=selected_sort.removeprefix("-")==key
        descending=active and selected_sort.startswith("-")
        sort_params=params.copy();sort_params["sort"]="-"+key if active and not descending else key
        headers.append({"key":key,"label":label,"query":sort_params.urlencode(),"direction":("descending" if descending else "ascending") if active else "none"})
    from accounts.models import Company
    advanced=[{"name":"status","label":"Status","options":Ticket.Status.choices,"selected":filters["status"]}]
    if is_support(request.user):
        advanced += [{"name":"company","label":"Company","options":[(str(item.pk),item.name) for item in Company.objects.order_by("name")],"selected":filters["company"]}, {"name":"owner","label":"Owner","options":[(str(item.pk),item.get_full_name() or item.username) for item in User.objects.filter(Q(groups__name="Support")|Q(is_superuser=True)).distinct().order_by("first_name","username")],"selected":filters["owner"]}]
    advanced_count=sum(bool(field["selected"]) for field in advanced)
    clear_params=params.copy()
    for key in ["q","category","component","priority","status","company","owner"]:clear_params.pop(key,None)
    return render(request,"tickets/list.html",{"metrics":metrics,"page_obj":page,"query":filters["q"],"sort":filters["sort"],"queue":filters["queue"] or "all","categories":Category.objects.all(),"category_filter":filters["category"],"components":Component.objects.all(),"priorities":Ticket.Priority.choices,"component_filter":filters["component"],"priority_filter":filters["priority"],"advanced_filters":advanced,"advanced_count":advanced_count,"has_filters":bool(filters["q"] or filters["category"] or filters["component"] or filters["priority"] or advanced_count),"clear_query":clear_params.urlencode(),"table_headers":headers,"pagination_query":params.urlencode()})

@login_required
@xframe_options_sameorigin
def ticket_create(request):
    support = is_support(request.user)
    form = TicketForm(request.POST if request.method == "POST" else None, actor=request.user)
    requester = request.user
    customers = list(form.fields["requester"].queryset) if support else []
    if support:
        selected = request.POST.get("requester") if request.method == "POST" else request.GET.get("requester")
        requester = next((user for user in customers if str(user.pk) == selected), None)
        if selected is None and request.method == "GET": requester = next(iter(customers), None)
        form.initial["requester"] = requester
    if request.method == "GET" and requester:
        form.initial.update(requester_name=requester.get_full_name(), company_name=str(requester.company or ""), **{field:getattr(requester,field) for field in ["email","phone","position","department"]})
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data.copy()
        data["requester"] = data.get("requester", request.user)
        for field in ["email","phone","position","department"]:
            if field not in request.POST: data[field] = None
        try:
            ticket = create_ticket(actor=request.user, **data)
        except ValidationError as error:
            form.add_error(None, error) if not hasattr(error, "error_dict") else add_form_errors(form, error)
        else:
            messages.success(request, f"{ticket.reference} saved. Your support team can now review it.")
            if request.FILES: save_uploads(request,ticket.pk,None)
            return upload_response(request, ticket.pk)
    return render(request, "tickets/create.html", {"form": form, "selected_requester": requester, "upload_policy":effective_policy(), "requester_details": {str(user.pk): {"name": user.get_full_name() or user.username, "company": str(user.company or "Company not configured"), **{field:getattr(user,field) for field in ["email","phone","position","department"]}} for user in customers}})

def add_form_errors(form, error):
    for field, errors in error.error_dict.items():
        for item in errors: form.add_error(field if field in form.fields else None, item)

@xframe_options_sameorigin
def detail_response(request, ticket, bound_forms=None, action_error=None, status=200):
    events = ticket.events.select_related("actor")
    support = is_support(request.user)
    context = {"ticket": ticket, "conversation": visible_messages(request.user, ticket), "events": events if support else events.filter(visibility="public"), "action_error": action_error, "attachments":visible_attachments(request.user).filter(ticket=ticket), "upload_policy":effective_policy(ticket)}
    context.update({"reply_form": MessageForm(initial={"visibility":"public", "next_status":"keep" if ticket.status == "solution_given" else "pending_customer"}, auto_id="reply_%s"), "note_form": MessageForm(initial={"visibility":"internal"},auto_id="note_%s"), "transition_form": TransitionForm(ticket=ticket,support=support,initial={"expected_version":ticket.version}), "duplicate_form": DuplicateForm(initial={"expected_version":ticket.version})})
    if ticket.status == Ticket.Status.SOLUTION_GIVEN:
        context["reply_form"].fields["next_status"].choices = [("keep", "Await solution confirmation")]
    elif ticket.status != Ticket.Status.PENDING_SUPPORT:
        context["reply_form"].fields["next_status"].choices = [("pending_customer", "Request customer response"), ("keep", "Keep current status")]
    files = list(context["attachments"])
    context["conversation"] = list(context["conversation"])
    by_message = {}
    for file in files:
        by_message.setdefault(file.message_id, []).append(file)
    context["case_attachments"] = by_message.get(None, [])
    for entry in context["conversation"]:
        entry.display_attachments = by_message.get(entry.pk, [])
    from .forms import CaseDetailsForm
    context["details_form"] = CaseDetailsForm(initial={"expected_version":ticket.version,
        "requester_name":ticket.requester_name_at_submission, "company_name":ticket.company_name_at_submission,
        "issue_date":ticket.issue_date, **{field:getattr(ticket, "contact_"+field) for field in ["email","phone","position","department"]}})
    context.update(bound_forms or {})
    if support:
        from .forms import CaseUploadPolicyForm
        initial = {"expected_version": ticket.version}
        context.update({
            "upload_policy_form": CaseUploadPolicyForm(initial={**context["upload_policy"], **initial}, auto_id="policy_%s"),
            "case_override": bool(ticket.upload_policy_override),
            "classification_form": ClassificationForm(ticket=ticket, initial={**initial, "category":ticket.category_id, "component":ticket.component_id}),
            "priority_form": PriorityOverrideForm(initial={**initial, "priority_or_none":ticket.staff_priority_override}),
            "handover_form": HandoverForm(initial=initial),
            "can_handover": ticket.owner_id and (ticket.owner_id == request.user.pk or request.user.is_superuser),
            "active_case": not ticket.archived_at and ticket.status not in [Ticket.Status.CLOSED, Ticket.Status.CLOSED_WITHOUT_RESPONSE],
        })
        context.update(bound_forms or {})
    if ticket.archived_at:
        context["transition_form"].fields["target_status"].choices = []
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
            messages.success(request, "Functional module settings saved.")
            return redirect("component_settings")
    return render(request, "tickets/settings.html", {"form": form, "component": component, "components": Component.objects.all()})


@login_required
@require_POST
def message_create(request,ticket_id):
    ticket=get_object_or_404(visible_tickets(request.user),pk=ticket_id)
    visibility=request.POST.get("visibility", "public")
    if visibility=="internal" and not is_support(request.user):raise PermissionDenied
    form=MessageForm(request.POST,auto_id="note_%s" if visibility=="internal" else "reply_%s")
    if form.is_valid():
        try: message=add_message(request.user,ticket_id,**form.cleaned_data)
        except ValidationError as error:form.add_error(None,error)
        else:
            if request.FILES: save_uploads(request,ticket_id,message.pk)
            return upload_response(request, ticket_id)
    return detail_response(request,ticket,{"note_form" if visibility=="internal" else "reply_form":form},status=400)

@login_required
@require_POST
def ticket_transition(request,ticket_id):
    ticket=get_object_or_404(visible_tickets(request.user),pk=ticket_id)
    if not is_support(request.user) and request.POST.get("target_status") not in {"closed","not_solved"}:raise PermissionDenied
    form=TransitionForm(request.POST,ticket=ticket,support=is_support(request.user))
    if form.is_valid():
        try:transition_ticket(request.user,ticket_id,**form.cleaned_data)
        except ValidationError as error:form.add_error(None,error)
        else:return redirect("ticket_detail",ticket_id=ticket_id)
    return detail_response(request,ticket,{"transition_form":form},status=409)

@login_required
@require_POST
def ticket_duplicate(request,ticket_id):
    if not is_support(request.user):raise PermissionDenied
    ticket=get_object_or_404(visible_tickets(request.user),pk=ticket_id)
    form=DuplicateForm(request.POST)
    if form.is_valid():
        try:close_duplicate(request.user,ticket_id,**form.cleaned_data)
        except ValidationError as error:form.add_error(None,error)
        else:return redirect("ticket_detail",ticket_id=ticket_id)
    return detail_response(request,ticket,{"duplicate_form":form},status=409)



def upload_response(request, ticket_id):
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return JsonResponse({"redirect":reverse("ticket_detail", kwargs={"ticket_id":ticket_id}), **getattr(request, "upload_result", {})})
    return redirect("ticket_detail", ticket_id=ticket_id)


def save_uploads(request,ticket_id,message_id):
    files=request.FILES.getlist("files")
    ticket = get_object_or_404(visible_tickets(request.user), pk=ticket_id)
    policy = effective_policy(ticket)
    result = {"failed_indexes": [], "upload_errors": [], "retry_url": reverse("attachment_upload", kwargs={"ticket_id":ticket_id}), "message_id": message_id}
    request.upload_result = result
    def failed(index, text):
        result["failed_indexes"].append(index)
        result["upload_errors"].append(text)
        if request.headers.get("X-Requested-With") != "XMLHttpRequest":
            messages.error(request, text)
    limit_error = "This case is archived. Ask support to restore it before uploading." if ticket.archived_at else "No files selected." if not files else ""
    if len(files)>policy["max_files"] or sum(item.size for item in files)>policy["max_batch_mb"]*MB:
        limit_error = f'Upload at most {policy["max_files"]} files and {policy["max_batch_mb"]} MB per batch.'
    if limit_error:
        for index in range(len(files)): failed(index, limit_error)
        if not files: result["upload_errors"].append(limit_error)
        return
    for index, uploaded in enumerate(files):
        try:
            item=upload_attachment(request.user,ticket_id,message_id,uploaded)
        except ValidationError as error:
            failed(index, f"{uploaded.name}: {' '.join(error.messages)}")
        except (OSError,DatabaseError):
            failed(index, f"{uploaded.name}: upload failed. Retry this file.")
        else:
            if item.scan_status in {"rejected", "storage_failed"}:
                failed(index, f"{item.original_filename}: {item.get_scan_status_display()}.")
            else:
                messages.info(request,f"{item.original_filename}: {item.get_scan_status_display()}.")

@login_required
@require_POST
def attachment_upload(request,ticket_id):
    ticket=get_object_or_404(visible_tickets(request.user),pk=ticket_id)
    message_id=request.POST.get("message_id") or None
    if message_id is not None:
        if not message_id.isdecimal() or len(message_id)>18:raise PermissionDenied
        parent=visible_messages(request.user,ticket).filter(pk=int(message_id)).first()
        if not parent:raise PermissionDenied
        message_id=parent.pk
    save_uploads(request,ticket_id,message_id)
    return upload_response(request, ticket_id)

@login_required
def attachment_download(request,attachment_id):
    return download_attachment(request.user,attachment_id)

@login_required
@require_POST
def attachment_retry(request,attachment_id):
    item=get_object_or_404(visible_attachments(request.user),pk=attachment_id)
    try:
        item=retry_attachment(request.user,attachment_id)
        messages.info(request,f"{item.original_filename}: {item.get_scan_status_display()}.")
    except ValidationError as error:messages.error(request," ".join(error.messages))
    return redirect("ticket_detail",ticket_id=item.ticket_id)


@login_required
def reports(request):
    from .reporting import can_export,SCHEMAS
    from .queries import FILTER_KEYS
    if not can_export(request.user):raise PermissionDenied
    filters={key:request.GET.get(key,"") for key in FILTER_KEYS}
    params=request.GET.copy()
    return render(request,"tickets/reports.html",{"datasets":SCHEMAS,"export_query":params.urlencode(),"filters":{key:value for key,value in filters.items() if value}})

@login_required
def report_download(request,dataset):
    from .reporting import export_dataset
    return export_dataset(request.user,dataset,request.GET)

@login_required
@require_POST
def component_remove(request,component_id):
    if not is_support(request.user):raise PermissionDenied
    get_object_or_404(Component,pk=component_id)
    from .workflow import delete_choice
    try:delete_choice(request.user,component_id)
    except ValidationError as error:
        return render(request,"tickets/component_remove_error.html",{"error":" ".join(error.messages)},status=409)
    messages.success(request,"Functional module permanently deleted. Existing case labels are preserved.")
    return redirect("component_settings")

@login_required
def portal_settings(request):
    return render(request,"tickets/settings_home.html")


@login_required
def category_settings(request, category_id=None):
    from .forms import CategoryForm
    from .workflow import save_category
    if not is_support(request.user): raise PermissionDenied
    category = get_object_or_404(Category, pk=category_id) if category_id else None
    form = CategoryForm(request.POST or None, instance=category)
    if request.method == "POST" and form.is_valid():
        try: save_category(request.user, category_id, **form.cleaned_data)
        except ValidationError as error: add_form_errors(form, error) if hasattr(error, "error_dict") else form.add_error(None, error)
        else:
            messages.success(request, "Category saved.")
            return redirect("category_settings")
    return render(request, "tickets/category_settings.html", {"form": form, "category": category, "categories": Category.objects.all()})


@login_required
@require_POST
def category_remove(request, category_id):
    from .workflow import save_category
    if not is_support(request.user): raise PermissionDenied
    get_object_or_404(Category, pk=category_id)
    from .workflow import delete_choice
    delete_choice(request.user, category_id, category=True)
    messages.success(request, "Category permanently deleted. Existing case labels are preserved.")
    return redirect("category_settings")


@login_required
@xframe_options_sameorigin
def attachment_preview(request, attachment_id):
    return download_attachment(request.user, attachment_id, preview=True)


@login_required
@xframe_options_sameorigin
def upload_policy_settings(request, ticket_id=None):
    from .forms import UploadPolicyForm, CaseUploadPolicyForm
    from .upload_policies import default_policy, policy_values, save_policy
    if not is_support(request.user) or (ticket_id is None and not request.user.is_superuser): raise PermissionDenied
    ticket = get_object_or_404(Ticket, pk=ticket_id) if ticket_id else None
    policy = default_policy()
    initial = {**(effective_policy(ticket) if ticket else policy_values(policy)), "expected_version":ticket.version if ticket else policy.version}
    inline = ticket is not None and request.method == "POST" and request.POST.get("return_to_case") == "1"
    form = (CaseUploadPolicyForm if ticket else UploadPolicyForm)(request.POST if request.method == "POST" else None, initial=initial, auto_id="policy_%s" if inline else "id_%s")
    status = 200
    if request.method == "POST" and form.is_valid():
        try: save_policy(request.user, request.POST, ticket_id, reset=request.POST.get("policy_action") == "reset")
        except ValidationError as error:
            if hasattr(error, "error_dict"): add_form_errors(form, error)
            else: form.add_error(None, error)
            status = 409
        else:
            messages.success(request, "Default upload policy restored for this case." if ticket and request.POST.get("policy_action") == "reset" else "Upload policy saved.")
            if inline: return redirect("ticket_detail", ticket_id=ticket.pk)
            return redirect("case_upload_policy", ticket_id=ticket.pk) if ticket else redirect("upload_policy_settings")
    if inline: return detail_response(request, ticket, {"upload_policy_form":form}, status=status)
    return render(request, "tickets/upload_policy.html", {"form":form, "ticket":ticket, "case_override":bool(ticket and ticket.upload_policy_override)}, status=status)


@login_required
@require_POST
def ticket_retention(request, ticket_id, action):
    if not is_support(request.user) or (action == "delete" and not request.user.is_superuser):
        raise PermissionDenied
    ticket = get_object_or_404(visible_tickets(request.user), pk=ticket_id)
    from .workflow import archive_ticket, delete_ticket
    try:
        version = int(request.POST.get("expected_version", ""))
        if action == "delete":
            delete_ticket(request.user, ticket_id, version, request.POST.get("confirmation", ""))
        else:
            archive_ticket(request.user, ticket_id, version, restore=action == "restore")
    except (ValueError, ValidationError) as error:
        message = "Reload this case and try again." if isinstance(error, ValueError) else " ".join(error.messages)
        return detail_response(request, ticket, action_error=message, status=409)
    messages.success(request, "Case permanently deleted." if action == "delete" else "Case restored." if action == "restore" else "Case archived.")
    return redirect("home")


@login_required
@require_POST
def ticket_details_edit(request, ticket_id):
    ticket = get_object_or_404(visible_tickets(request.user), pk=ticket_id)
    from .forms import CaseDetailsForm
    from .workflow import update_case_details
    form = CaseDetailsForm(request.POST)
    if form.is_valid():
        try:
            update_case_details(request.user, ticket_id, **form.cleaned_data)
        except ValidationError as error:
            if hasattr(error, "error_dict"): add_form_errors(form, error)
            else: form.add_error(None, error)
        else:
            messages.success(request, "Case details updated.")
            return redirect("ticket_detail", ticket_id=ticket_id)
    return detail_response(request, ticket, {"details_form":form}, status=409)
