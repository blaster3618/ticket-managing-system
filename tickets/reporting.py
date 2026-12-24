"""Fixed-grain staff exports. CSV cells are safe to open in spreadsheet tools."""

import csv
import json
from datetime import date, datetime, timezone
from django.core.exceptions import PermissionDenied
from django.http import Http404, StreamingHttpResponse, HttpResponseBadRequest
from accounts.models import Company
from accounts.permissions import is_support
from .models import Ticket, Message, TicketEvent, Attachment, Category, Component, ExportEvent
from .queries import filtered_tickets, FILTER_KEYS

SCHEMAS = {
    "tickets": [
        "id",
        "reference",
        "requester_id",
        "created_by_id",
        "company_id",
        "requester_name_at_submission",
        "company_name_at_submission",
        "entity_id",
        "entity_name_at_submission",
        "subject",
        "category_id",
        "component_id",
        "category_label",
        "component_label",
        "scenario",
        "expected_result",
        "actual_result",
        "issue_date",
        "requester_priority",
        "staff_priority_override",
        "effective_priority",
        "status",
        "owner_id",
        "archived_at",
        "created_at",
        "public_updated_at",
        "internal_updated_at",
        "first_response_at",
        "last_requester_activity_at",
        "last_staff_response_at",
        "unanswered_since",
        "resolved_at",
        "closed_at",
        "resolved_by_id",
        "duplicate_of_id",
        "first_response_seconds",
        "latest_resolution_seconds",
    ],
    "messages": ["id", "ticket_id", "author_id", "body", "visibility", "created_at"],
    "events": ["id", "ticket_id", "actor_id", "kind", "visibility", "before", "after", "reason", "created_at"],
    "attachments": [
        "id",
        "ticket_id",
        "message_id",
        "uploader_id",
        "original_filename",
        "content_type",
        "size",
        "scan_status",
        "created_at",
    ],
    "companies": ["id", "name"],
    "categories": ["id", "name", "active"],
    "components": ["id", "name", "sort_order", "active", "is_fallback"],
}
SCHEMA_VERSION = "7"


def can_export(user):
    return is_support(user) and user.has_perm("tickets.export_reports")


def safe_cell(value):
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc).isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (dict, list)):
        value = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    if isinstance(value, str) and (
        value.startswith(("\t", "\r", "\n")) or value.lstrip().startswith(("=", "+", "-", "@"))
    ):
        return "'" + value
    return value


class Echo:
    def write(self, value):
        return value


def export_dataset(actor, dataset_name, filters):
    if not can_export(actor):
        raise PermissionDenied
    if dataset_name not in SCHEMAS:
        raise Http404
    from .forms import CreatedDateFilterForm

    dates = CreatedDateFilterForm(filters)
    if not dates.is_valid():
        return HttpResponseBadRequest("Invalid created date range. Check the dates in the queue and try again.")
    filters = {key: str(filters.get(key, ""))[:200] for key in FILTER_KEYS if filters.get(key, "")}
    # Freeze membership once per download; child rows never reapply changing joins.
    ticket_ids = list(filtered_tickets(actor, filters).values_list("pk", flat=True))
    selected = Ticket.objects.filter(pk__in=ticket_ids)
    if dataset_name == "tickets":
        records = selected.order_by("pk")
    elif dataset_name == "messages":
        records = Message.objects.filter(ticket_id__in=ticket_ids).order_by("pk")
    elif dataset_name == "events":
        records = TicketEvent.objects.filter(ticket_id__in=ticket_ids).order_by("pk")
    elif dataset_name == "attachments":
        records = Attachment.objects.filter(ticket_id__in=ticket_ids).order_by("pk")
    elif dataset_name == "companies":
        records = Company.objects.filter(pk__in=selected.values("company_id")).order_by("pk")
    elif dataset_name == "categories":
        records = Category.objects.filter(pk__in=selected.values("category_id")).order_by("pk")
    else:
        records = Component.objects.filter(pk__in=selected.values("component_id")).order_by("pk")
    ExportEvent.objects.create(actor=actor, dataset=dataset_name, filters=filters, ticket_count=len(ticket_ids))
    columns = SCHEMAS[dataset_name]

    def rows():
        writer = csv.writer(Echo(), quoting=csv.QUOTE_ALL)
        yield "\ufeff" + writer.writerow(["schema_version"] + columns)
        for record in records.iterator(chunk_size=1000):
            if dataset_name == "tickets":
                if record.issue_format == "html":
                    from .rich_text import IssueHTML

                    for field in ["scenario", "expected_result", "actual_result"]:
                        setattr(record, field, IssueHTML(getattr(record, field)).plain)
                record.effective_priority = record.staff_priority_override or record.requester_priority
                record.first_response_seconds = (
                    (record.first_response_at - record.created_at).total_seconds() if record.first_response_at else None
                )
                record.latest_resolution_seconds = (
                    (record.resolved_at - record.created_at).total_seconds()
                    if record.resolved_at and record.status in {"solution_given", "closed", "closed_without_response"}
                    else None
                )
            if dataset_name == "messages" and record.body_format == "html":
                from .rich_text import IssueHTML

                record.body = IssueHTML(record.body).plain
            yield writer.writerow([SCHEMA_VERSION] + [safe_cell(getattr(record, column)) for column in columns])

    response = StreamingHttpResponse(rows(), content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="support-{dataset_name}-v{SCHEMA_VERSION}.csv"'
    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"
    return response
