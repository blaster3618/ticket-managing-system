from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core import signing
from collections import Counter
from hashlib import file_digest
from django.db import DatabaseError
from .attachments import upload_attachment, visible_attachments, retry_attachment, download_attachment
from django.core.paginator import Paginator
from django.db.models import Q, Count
from django.views.decorators.http import require_GET, require_POST
from django.views.decorators.clickjacking import xframe_options_sameorigin
from django.shortcuts import get_object_or_404, redirect, render
from django.http import JsonResponse
from django.urls import reverse
from accounts.models import Company, User
from accounts.permissions import is_support
from .forms import (
    ComponentForm,
    TicketForm,
    ClassificationForm,
    PriorityOverrideForm,
    HandoverForm,
    MessageForm,
    TransitionForm,
    DuplicateForm,
    case_group_options,
)
from .models import Category, Component, Ticket
from .upload_policies import effective_policy, MB
from .permissions import visible_messages, visible_tickets
from .workflow import (
    create_ticket,
    save_component,
    claim_ticket,
    update_ticket,
    set_priority_override,
    reassign_ticket,
    add_message,
    transition_ticket,
    close_duplicate,
)


@login_required
@xframe_options_sameorigin
def ticket_list(request):
    from .queries import filtered_tickets, FILTER_KEYS

    filters = {key: request.GET.get(key, "") for key in FILTER_KEYS}
    per_page = request.user.cases_per_page
    data = request.POST if request.method == "POST" else request.GET
    size = data.get("per_page", "")
    if size.isdecimal() and len(size) <= 3 and 1 <= int(size) <= 500:
        per_page = int(size)
    if request.method == "POST":
        if per_page != request.user.cases_per_page:
            User.objects.filter(pk=request.user.pk).update(cases_per_page=per_page)
        query = {key: value for key, value in filters.items() if value}
        return redirect(reverse(request.resolver_match.view_name, query=query))

    tickets = filtered_tickets(request.user, filters, organisation_table=True)
    from .forms import CreatedDateFilterForm

    date_filters = CreatedDateFilterForm(filters)
    date_filters.is_valid()
    page = Paginator(tickets, per_page).get_page(request.GET.get("page"))
    if not is_support(request.user):
        tickets = tickets.filter(requester=request.user)
    metrics = tickets.filter(archived_at__isnull=True).aggregate(
        active=Count("id", filter=~Q(status__in=["closed", "closed_without_response"])),
        needs_response=Count("id", filter=Q(status="pending_support")),
        unassigned=Count("id", filter=~Q(status__in=["closed", "closed_without_response"]) & Q(owner__isnull=True)),
        waiting=Count("id", filter=Q(status="pending_customer")),
        completed=Count("id", filter=Q(status__in=["closed", "closed_without_response"])),
    )
    params = request.GET.copy()
    params.pop("page", None)
    columns = [
        ("subject", "Case"),
        ("category", "Category"),
        ("component", "Functional module"),
        ("entity", "Company"),
        ("company", "Group"),
    ]
    if is_support(request.user):
        columns += [("owner", "Owner"), ("age", "Age"), ("response", "Support response")]
    columns += [("status", "Status"), ("priority", "Priority"), ("updated", "Last updated")]
    selected_sort = filters["sort"]
    if selected_sort.removeprefix("-") not in dict(columns):
        selected_sort = "-response" if is_support(request.user) and filters["queue"] == "needs_response" else "-updated"
    headers = []
    for key, label in columns:
        active = selected_sort.removeprefix("-") == key
        descending = active and selected_sort.startswith("-")
        sort_params = params.copy()
        sort_params["sort"] = "-" + key if active and not descending else key
        headers.append(
            {
                "key": key,
                "label": label,
                "query": sort_params.urlencode(),
                "direction": ("descending" if descending else "ascending") if active else "none",
            }
        )
    from accounts.models import Company, Entity

    advanced = [{"name": "status", "label": "Status", "options": Ticket.Status.choices, "selected": filters["status"]}]
    companies = (
        Company.objects.all()
        if is_support(request.user)
        else Company.objects.filter(
            Q(pk__in=request.user.support_companies()) | Q(ticket__requester=request.user)
        ).distinct()
    )
    entities = (
        Entity.objects.all()
        if is_support(request.user)
        else Entity.objects.filter(
            Q(company__in=request.user.support_companies()) | Q(tickets__requester=request.user)
        ).distinct()
    )
    company_options = [
        (str(item.pk), f"{item.company.name} — {item.name}") for item in entities.select_related("company")
    ]
    advanced.append({"name": "entity", "label": "Company", "options": company_options, "selected": filters["entity"]})
    advanced.append(
        {
            "name": "company",
            "label": "Group",
            "options": [(str(item.pk), item.name) for item in companies.order_by("name")],
            "selected": filters["company"],
        }
    )
    if is_support(request.user):
        advanced.append(
            {
                "name": "owner",
                "label": "Owner",
                "options": [
                    (str(item.pk), item.get_full_name() or item.username)
                    for item in User.objects.filter(Q(groups__name="Support") | Q(is_superuser=True))
                    .distinct()
                    .order_by("first_name", "username")
                ],
                "selected": filters["owner"],
            }
        )
    advanced_count = sum(bool(field["selected"]) for field in advanced) + int(
        bool(filters["date_from"] or filters["date_to"])
    )
    clear_params = params.copy()
    for key in [
        "q",
        "category",
        "component",
        "priority",
        "status",
        "company",
        "entity",
        "owner",
        "date_from",
        "date_to",
    ]:
        clear_params.pop(key, None)
    return render(
        request,
        "tickets/list.html",
        {
            "date_filters": date_filters,
            "per_page": per_page,
            "metrics": metrics,
            "page_obj": page,
            "query": filters["q"],
            "sort": filters["sort"],
            "queue": filters["queue"] or "all",
            "categories": Category.objects.all(),
            "category_filter": filters["category"],
            "components": Component.objects.all(),
            "priorities": Ticket.Priority.choices,
            "component_filter": filters["component"],
            "priority_filter": filters["priority"],
            "advanced_filters": advanced,
            "advanced_count": advanced_count,
            "has_filters": bool(
                filters["q"]
                or filters["category"]
                or filters["component"]
                or filters["priority"]
                or advanced_count
                or filters["date_from"]
                or filters["date_to"]
            ),
            "clear_query": clear_params.urlencode(),
            "table_headers": headers,
            "pagination_query": params.urlencode(),
        },
    )


@login_required
@xframe_options_sameorigin
def ticket_create(request):
    support = is_support(request.user)
    form = TicketForm(
        request.POST if request.method == "POST" else None,
        actor=request.user,
        requester_id=request.GET.get("requester"),
    )
    requester = request.user
    customers = list(form.fields["requester"].queryset) if support else [request.user]
    if support:
        selected = request.POST.get("requester") if request.method == "POST" else request.GET.get("requester")
        requester = next((user for user in customers if str(user.pk) == selected), None)
        form.initial["requester"] = requester
    if request.method == "GET" and requester:
        form.initial.update(
            requester_name=requester.get_full_name(),
            **{field: getattr(requester, field) for field in ["email", "phone", "position", "department"]},
        )
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data.copy()
        data["requester"] = data.get("requester", request.user)
        for field in ["email", "phone", "position", "department"]:
            if field not in request.POST:
                data[field] = None
        try:
            ticket = create_ticket(actor=request.user, **data)
        except ValidationError as error:
            form.add_error(None, error) if not hasattr(error, "error_dict") else add_form_errors(form, error)
        else:
            messages.success(request, f"Case {ticket.reference} submitted for support review.")
            if request.FILES:
                save_uploads(request, ticket.pk, None)
            return upload_response(request, ticket.pk)
    requester_details = {}
    companies, group_ids = case_group_options(Company.available() if support else form.fields["company"].queryset)
    for user in customers:
        default = user.company_id if user.company_id in group_ids else None
        requester_details[str(user.pk)] = {
            "name": user.get_full_name() or user.username,
            "company_id": default,
            "companies": companies,
            **{field: getattr(user, field) for field in ["email", "phone", "position", "department"]},
        }
    return render(
        request,
        "tickets/create.html",
        {
            "form": form,
            "selected_requester": requester,
            "upload_policy": effective_policy(),
            "requester_details": requester_details,
        },
    )


def add_form_errors(form, error):
    for field, errors in error.error_dict.items():
        for item in errors:
            form.add_error(field if field in form.fields else None, item)


@xframe_options_sameorigin
def detail_response(request, ticket, bound_forms=None, action_error=None, status=200):
    events = ticket.events.select_related("actor")
    support = is_support(request.user)
    context = {
        "ticket": ticket,
        "conversation": visible_messages(request.user, ticket),
        "events": events if support else events.filter(visibility="public"),
        "action_error": action_error,
        "attachments": visible_attachments(request.user).filter(ticket=ticket),
        "upload_policy": effective_policy(ticket),
    }
    context.update(
        {
            "reply_form": MessageForm(initial={"visibility": "public"}, require_status=support, auto_id="reply_%s"),
            "note_form": MessageForm(initial={"visibility": "internal"}, auto_id="note_%s"),
            "transition_form": TransitionForm(
                ticket=ticket, support=support, initial={"expected_version": ticket.version}
            ),
            "duplicate_form": DuplicateForm(initial={"expected_version": ticket.version}),
        }
    )
    files = list(context["attachments"])
    context["conversation"] = list(context["conversation"])
    by_message = {}
    for file in files:
        by_message.setdefault(file.message_id, []).append(file)
    context["case_attachments"] = by_message.get(None, [])
    for entry in context["conversation"]:
        entry.display_attachments = by_message.get(entry.pk, [])
    from .forms import CaseDetailsForm

    context["details_form"] = CaseDetailsForm(
        initial={
            "expected_version": ticket.version,
            "requester_name": ticket.requester_name_at_submission,
            "company_name": ticket.company_name_at_submission,
            "issue_date": ticket.issue_date,
            **{field: getattr(ticket, "contact_" + field) for field in ["email", "phone", "position", "department"]},
            "email": ', '.join(ticket.notification_emails),
        }
    )
    context.update(bound_forms or {})
    if support:
        from .forms import CaseUploadPolicyForm

        initial = {"expected_version": ticket.version}
        context.update(
            {
                "upload_policy_form": CaseUploadPolicyForm(
                    initial={**context["upload_policy"], **initial}, auto_id="policy_%s"
                ),
                "case_override": bool(ticket.upload_policy_override),
                "classification_form": ClassificationForm(
                    ticket=ticket, initial={**initial, "category": ticket.category_id, "component": ticket.component_id}
                ),
                "priority_form": PriorityOverrideForm(
                    initial={**initial, "priority_or_none": ticket.staff_priority_override}
                ),
                "handover_form": HandoverForm(initial=initial),
                "can_handover": ticket.owner_id and (ticket.owner_id == request.user.pk or request.user.is_superuser),
                "active_case": not ticket.archived_at
                and ticket.status not in [Ticket.Status.CLOSED, Ticket.Status.CLOSED_WITHOUT_RESPONSE],
            }
        )
        context.update(bound_forms or {})
    if ticket.archived_at:
        context["transition_form"].fields["target_status"].choices = []
    return render(request, "tickets/detail.html", context, status=status)


@login_required
@require_GET
def conversation_export(request, ticket_id):
    if not is_support(request.user):
        raise PermissionDenied
    ticket = get_object_or_404(visible_tickets(request.user), pk=ticket_id)
    file_format = request.GET.get("format", "html")
    if file_format not in {"html", "json"}:
        return JsonResponse({"error": "Choose HTML or JSON."}, status=400)
    conversation = visible_messages(request.user, ticket)
    if file_format == "json":
        response = JsonResponse(
            {
                "case": {
                    "id": ticket.pk,
                    "reference": ticket.reference,
                    "subject": ticket.subject,
                    "entity_id": ticket.entity_id,
                    "entity_name": ticket.entity_name,
                    "status": ticket.status,
                    "created_at": ticket.created_at,
                    "requester": ticket.requester_name_at_submission
                    or ticket.requester.get_full_name()
                    or ticket.requester.username,
                    "issue_format": ticket.issue_format,
                    "scenario": ticket.scenario,
                    "expected_result": ticket.expected_result,
                    "actual_result": ticket.actual_result,
                },
                "messages": [
                    {
                        "id": entry.pk,
                        "author": entry.author.get_full_name() or entry.author.username,
                        "created_at": entry.created_at,
                        "visibility": entry.visibility,
                        "body_format": entry.body_format,
                        "body": entry.body,
                    }
                    for entry in conversation
                ],
            },
            json_dumps_params={"ensure_ascii": False, "indent": 2},
        )
    else:
        response = render(
            request,
            "tickets/conversation_export.html",
            {
                "ticket": ticket,
                "conversation": conversation,
            },
        )
    response["Content-Disposition"] = f'attachment; filename="{ticket.reference}-conversation.{file_format}"'
    response["Cache-Control"] = "private, no-store"
    from .models import ExportEvent

    ExportEvent.objects.create(
        actor=request.user, dataset="conversation", filters={"ticket_id": ticket.pk}, ticket_count=1
    )
    return response


@login_required
def ticket_detail(request, ticket_id):
    ticket = get_object_or_404(visible_tickets(request.user), pk=ticket_id)
    return detail_response(request, ticket)


@login_required
@require_POST
def ticket_action(request, ticket_id, action):
    if not is_support(request.user):
        raise PermissionDenied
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
                if hasattr(error, "error_dict"):
                    add_form_errors(form, error)
                else:
                    form.add_error(None, error)
            else:
                messages.success(request, "Case updated.")
                return redirect("ticket_detail", ticket_id=ticket_id)
        ticket.refresh_from_db()
        return detail_response(request, ticket, {form_name: form}, status=409)
    messages.success(request, "Case assigned to you. Other support team members can still contribute.")
    return redirect("ticket_detail", ticket_id=ticket_id)


@login_required
def component_settings(request, component_id=None):
    if not is_support(request.user):
        raise PermissionDenied
    component = get_object_or_404(Component, pk=component_id) if component_id else None
    form = ComponentForm(request.POST or None, instance=component)
    if request.method == "POST" and form.is_valid():
        try:
            save_component(request.user, component_id, **form.cleaned_data)
        except ValidationError as error:
            if hasattr(error, "error_dict"):
                add_form_errors(form, error)
            else:
                form.add_error(None, error)
        else:
            messages.success(request, "Functional module settings saved.")
            return redirect("component_settings")
    return render(
        request, "tickets/settings.html", {"form": form, "component": component, "components": Component.objects.all()}
    )


@login_required
@require_POST
def message_create(request, ticket_id):
    ticket = get_object_or_404(visible_tickets(request.user), pk=ticket_id)
    visibility = request.POST.get("visibility", "public")
    if visibility == "internal" and not is_support(request.user):
        raise PermissionDenied
    form = MessageForm(
        request.POST,
        require_status=is_support(request.user) and visibility == "public",
        auto_id="note_%s" if visibility == "internal" else "reply_%s",
    )
    if form.is_valid():
        try:
            message = add_message(request.user, ticket_id, **form.cleaned_data)
        except ValidationError as error:
            form.add_error(None, error)
        else:
            if request.FILES:
                save_uploads(request, ticket_id, message.pk)
            return upload_response(request, ticket_id)
    return detail_response(
        request, ticket, {"note_form" if visibility == "internal" else "reply_form": form}, status=400
    )


@login_required
@require_POST
def ticket_transition(request, ticket_id):
    ticket = get_object_or_404(visible_tickets(request.user), pk=ticket_id)
    if not is_support(request.user) and request.POST.get("target_status") not in {"closed", "not_solved"}:
        raise PermissionDenied
    form = TransitionForm(request.POST, ticket=ticket, support=is_support(request.user))
    if form.is_valid():
        try:
            transition_ticket(request.user, ticket_id, **form.cleaned_data)
        except ValidationError as error:
            form.add_error(None, error)
        else:
            return redirect("ticket_detail", ticket_id=ticket_id)
    return detail_response(request, ticket, {"transition_form": form}, status=409)


@login_required
@require_POST
def ticket_duplicate(request, ticket_id):
    if not is_support(request.user):
        raise PermissionDenied
    ticket = get_object_or_404(visible_tickets(request.user), pk=ticket_id)
    form = DuplicateForm(request.POST)
    if form.is_valid():
        try:
            close_duplicate(request.user, ticket_id, **form.cleaned_data)
        except ValidationError as error:
            form.add_error(None, error)
        else:
            return redirect("ticket_detail", ticket_id=ticket_id)
    return detail_response(request, ticket, {"duplicate_form": form}, status=409)


def upload_response(request, ticket_id):
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return JsonResponse(
            {
                "redirect": reverse("ticket_detail", kwargs={"ticket_id": ticket_id}),
                **getattr(request, "upload_result", {}),
            }
        )
    return redirect("ticket_detail", ticket_id=ticket_id)


def save_uploads(request, ticket_id, message_id):
    files = request.FILES.getlist("files")
    ticket = get_object_or_404(visible_tickets(request.user), pk=ticket_id)
    policy = effective_policy(ticket)
    result = {
        "failed_indexes": [],
        "upload_errors": [],
        "retry_url": reverse("attachment_upload", kwargs={"ticket_id": ticket_id}),
        "message_id": message_id,
    }
    request.upload_result = result

    def failed(index, text):
        result["failed_indexes"].append(index)
        result["upload_errors"].append(text)
        if request.headers.get("X-Requested-With") != "XMLHttpRequest":
            messages.error(request, text)

    def allow_retries():
        if result["failed_indexes"]:
            result["retry_token"] = signing.dumps(
                {
                    "actor": request.user.pk,
                    "ticket": ticket_id,
                    "message": message_id,
                    "count": ticket.attachments.count(),
                    "files": [upload_fingerprint(files[index]) for index in result["failed_indexes"]],
                },
                salt="ticket-upload-retry",
                compress=True,
            )

    limit_error = (
        "This case is archived. Ask support to restore it before uploading."
        if ticket.archived_at
        else "No files selected."
        if not files
        else ""
    )
    if len(files) > policy["max_files"] or sum(item.size for item in files) > policy["max_batch_mb"] * MB:
        limit_error = f'Upload at most {policy["max_files"]} files and {policy["max_batch_mb"]} MB per batch.'
    if limit_error:
        for index in range(len(files)):
            failed(index, limit_error)
        if not files:
            result["upload_errors"].append(limit_error)
        allow_retries()
        return
    for index, uploaded in enumerate(files):
        try:
            item = upload_attachment(request.user, ticket_id, message_id, uploaded)
        except ValidationError as error:
            failed(index, f"{uploaded.name}: {' '.join(error.messages)}")
        except (OSError, DatabaseError):
            failed(index, f"{uploaded.name}: upload failed. Retry this file.")
        else:
            if item.scan_status in {"rejected", "storage_failed"}:
                failed(index, f"{item.original_filename}: {item.get_scan_status_display()}.")
            else:
                messages.add_message(
                    request,
                    messages.WARNING if item.scan_status == "scan_failed" else messages.INFO,
                    f"{item.original_filename}: {item.get_scan_status_display()}.",
                )
    allow_retries()


def upload_fingerprint(uploaded):
    uploaded.seek(0)
    digest = file_digest(uploaded.file, "sha256").hexdigest()
    uploaded.seek(0)
    return (uploaded.name, uploaded.size, digest)


@login_required
@require_POST
def attachment_upload(request, ticket_id):
    from django.db import transaction

    try:
        retry = signing.loads(request.POST.get("retry_token", ""), salt="ticket-upload-retry", max_age=86400)
    except (signing.BadSignature, TypeError, ValueError):
        raise PermissionDenied
    if (
        not isinstance(retry, dict)
        or retry.get("actor") != request.user.pk
        or retry.get("ticket") != ticket_id
        or not isinstance(retry.get("files"), list)
        or not isinstance(retry.get("count"), int)
        or retry.get("count") < 0
        or (retry.get("message") is not None and not isinstance(retry.get("message"), int))
    ):
        raise PermissionDenied
    files = request.FILES.getlist("files")
    if any(
        not isinstance(item, (list, tuple))
        or len(item) != 3
        or not isinstance(item[0], str)
        or not isinstance(item[1], int)
        or not isinstance(item[2], str)
        for item in retry["files"]
    ):
        raise PermissionDenied
    allowed = Counter(tuple(item) for item in retry["files"])
    if not files or Counter(upload_fingerprint(item) for item in files) - allowed:
        raise PermissionDenied
    with transaction.atomic():
        request.user = User.objects.select_for_update().get(pk=request.user.pk)
        ticket = get_object_or_404(visible_tickets(request.user).select_related(None).select_for_update(), pk=ticket_id)
        if ticket.attachments.count() != retry["count"]:
            raise PermissionDenied
        save_uploads(request, ticket_id, retry["message"])
    return upload_response(request, ticket_id)


@login_required
def attachment_download(request, attachment_id):
    return download_attachment(request.user, attachment_id)


@login_required
@require_POST
def attachment_retry(request, attachment_id):
    item = get_object_or_404(visible_attachments(request.user), pk=attachment_id)
    try:
        item = retry_attachment(request.user, attachment_id)
        messages.add_message(
            request,
            messages.WARNING if item.scan_status in {"scan_failed", "rejected", "storage_failed"} else messages.INFO,
            f"{item.original_filename}: {item.get_scan_status_display()}.",
        )
    except ValidationError as error:
        messages.error(request, " ".join(error.messages))
    return redirect("ticket_detail", ticket_id=item.ticket_id)


@login_required
def reports(request):
    from .reporting import can_export
    from .queries import FILTER_KEYS

    if not can_export(request.user):
        raise PermissionDenied
    filters = {key: request.GET.get(key, "") for key in FILTER_KEYS}
    params = request.GET.copy()
    return render(
        request,
        "tickets/reports.html",
        {
            "datasets": {
                "tickets": "Cases",
                "messages": "Messages",
                "events": "Activity history",
                "attachments": "Attachments",
                "companies": "Groups",
                "categories": "Categories",
                "components": "Functional modules",
            },
            "export_query": params.urlencode(),
            "filters": {key: value for key, value in filters.items() if value},
        },
    )


@login_required
def report_download(request, dataset):
    from .reporting import export_dataset

    return export_dataset(request.user, dataset, request.GET)


@login_required
@require_POST
def component_remove(request, component_id):
    if not is_support(request.user):
        raise PermissionDenied
    get_object_or_404(Component, pk=component_id)
    from .workflow import delete_choice

    try:
        delete_choice(request.user, component_id)
    except ValidationError as error:
        return render(request, "tickets/component_remove_error.html", {"error": " ".join(error.messages)}, status=409)
    messages.success(request, "Functional module permanently deleted. Existing case labels are preserved.")
    return redirect("component_settings")


@login_required
def portal_settings(request):
    return render(request, "tickets/settings_home.html")


@login_required
def category_settings(request, category_id=None):
    from .forms import CategoryForm
    from .workflow import save_category

    if not is_support(request.user):
        raise PermissionDenied
    category = get_object_or_404(Category, pk=category_id) if category_id else None
    form = CategoryForm(request.POST or None, instance=category)
    if request.method == "POST" and form.is_valid():
        try:
            save_category(request.user, category_id, **form.cleaned_data)
        except ValidationError as error:
            add_form_errors(form, error) if hasattr(error, "error_dict") else form.add_error(None, error)
        else:
            messages.success(request, "Category saved.")
            return redirect("category_settings")
    return render(
        request,
        "tickets/category_settings.html",
        {"form": form, "category": category, "categories": Category.objects.all()},
    )


@login_required
@require_POST
def category_remove(request, category_id):
    if not is_support(request.user):
        raise PermissionDenied
    get_object_or_404(Category, pk=category_id)
    from .workflow import delete_choice

    try:
        delete_choice(request.user, category_id, category=True)
    except ValidationError as error:
        return render(
            request,
            "tickets/component_remove_error.html",
            {"error": " ".join(error.messages), "category": True},
            status=409,
        )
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

    if not is_support(request.user) or (ticket_id is None and not request.user.is_superuser):
        raise PermissionDenied
    ticket = get_object_or_404(Ticket, pk=ticket_id) if ticket_id else None
    policy = default_policy()
    initial = {
        **(effective_policy(ticket) if ticket else policy_values(policy)),
        "expected_version": ticket.version if ticket else policy.version,
    }
    inline = ticket is not None and request.method == "POST" and request.POST.get("return_to_case") == "1"
    form = (CaseUploadPolicyForm if ticket else UploadPolicyForm)(
        request.POST if request.method == "POST" else None, initial=initial, auto_id="policy_%s" if inline else "id_%s"
    )
    status = 200
    if request.method == "POST" and form.is_valid():
        try:
            save_policy(request.user, request.POST, ticket_id, reset=request.POST.get("policy_action") == "reset")
        except ValidationError as error:
            if hasattr(error, "error_dict"):
                add_form_errors(form, error)
            else:
                form.add_error(None, error)
            status = 409
        else:
            messages.success(
                request,
                "Default upload policy restored for this case."
                if ticket and request.POST.get("policy_action") == "reset"
                else "Upload policy saved.",
            )
            if inline:
                return redirect("ticket_detail", ticket_id=ticket.pk)
            return redirect("case_upload_policy", ticket_id=ticket.pk) if ticket else redirect("upload_policy_settings")
    if inline:
        return detail_response(request, ticket, {"upload_policy_form": form}, status=status)
    return render(
        request,
        "tickets/upload_policy.html",
        {"form": form, "ticket": ticket, "case_override": bool(ticket and ticket.upload_policy_override)},
        status=status,
    )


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
    messages.success(
        request,
        "Case permanently deleted."
        if action == "delete"
        else "Case restored."
        if action == "restore"
        else "Case archived.",
    )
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
            if hasattr(error, "error_dict"):
                add_form_errors(form, error)
            else:
                form.add_error(None, error)
        else:
            messages.success(request, "Case details updated.")
            return redirect("ticket_detail", ticket_id=ticket_id)
    return detail_response(request, ticket, {"details_form": form}, status=409)
