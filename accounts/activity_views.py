import csv
import re

from django import forms
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Max
from django.http import HttpResponseBadRequest, StreamingHttpResponse
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from tickets.reporting import Echo, safe_cell
from tickets.models import Ticket
from .audit import record
from .models import ActivityLog


FIELD_LABELS = {
    'component_id': 'Functional module ID',
    'component_name': 'Functional module',
    'staff_priority_override': 'Support priority',
    'requester_priority': 'Customer priority',
    'owner_name': 'Owner',
    'requester_name': 'Requester',
    'company_name': 'Group name',
    'company_id': 'Group ID',
    'company': 'Group',
    'entity_name': 'Company name',
    'entity_id': 'Company ID',
    'entity': 'Company',
    'companies': 'Groups',
    'group': 'Role group',
    'groups': 'Role groups',
    'original_id': 'Original case',
    'idle_timeout_hours': 'Session timeout (hours)',
    'solution_timeout_hours': 'Solution response period (hours)',
    'max_file_mb': 'File size limit (MB)',
    'max_batch_mb': 'Upload size limit (MB)',
    'max_case_mb': 'Case storage limit (MB)',
    'max_files': 'Files per upload',
    'uses_defaults': 'Use administrator defaults',
    'visibility': 'Audience',
    'row_count': 'Rows exported',
    'case_count': 'Cases exported',
    'is_superuser': 'Administrator',
    'is_staff': 'Administration access',
    'is_active': 'Account active',
    'must_change_password': 'Password change required',
    'user_permissions': 'Account permissions',
    'user_set': 'Users',
    'group_set': 'Role groups',
    'status_code': 'Response code',
    'functional_module': 'Functional module',
    'system_configuration': 'System configuration',
}


def field_label(key):
    return FIELD_LABELS.get(key, key.replace('_', ' ').capitalize().replace(' id', ' ID'))


def detail_value(key, value):
    if value is None or value == '':
        return '—'
    if isinstance(value, bool):
        return 'Yes' if value else 'No'
    if isinstance(value, dict):
        return '\n'.join(f'{field_label(name)}: {detail_value(name, item)}' for name, item in value.items()) or '—'
    if isinstance(value, list):
        return '\n'.join(detail_value(key, item) for item in value) or '—'
    if key == 'status':
        return dict(Ticket.Status.choices).get(value, value)
    if key in {'requester_priority', 'staff_priority_override', 'priority'}:
        return dict(Ticket.Priority.choices).get(value, value)
    if key in {'ticket_id', 'original_id'} and str(value).isdigit():
        return f'TKT-{int(value):05d}'
    if key in {'visibility', 'relation', 'operation', 'dataset'}:
        return field_label(str(value))
    return str(value)


class ActivityFilterForm(forms.Form):
    date_from = forms.DateField(label='From date', required=False, widget=forms.DateInput(attrs={'type': 'date'}))
    date_to = forms.DateField(label='To date', required=False, widget=forms.DateInput(attrs={'type': 'date'}))
    actor = forms.CharField(
        label='User', required=False, max_length=150, widget=forms.TextInput(attrs={'placeholder': 'Search user name'})
    )
    action = forms.ChoiceField(required=False)
    case_id = forms.CharField(
        label='Case', required=False, max_length=24, widget=forms.TextInput(attrs={'placeholder': 'TKT-00017 or 17'})
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['action'].choices = [('', 'All actions')] + sorted(
            ActivityLog.ACTION_LABELS.items(), key=lambda item: item[1]
        )

    def clean_case_id(self):
        value = self.cleaned_data['case_id']
        if not value:
            return None
        match = re.fullmatch(r'(?:TKT-)?([0-9]+)', value, flags=re.I)
        if not match or not 0 < int(match[1]) <= 9223372036854775807:
            raise forms.ValidationError('Enter a case reference such as TKT-00017 or 17.')
        return int(match[1])

    def clean(self):
        data = super().clean()
        if data.get('date_from') and data.get('date_to') and data['date_from'] > data['date_to']:
            self.add_error('date_to', 'Choose an end date on or after the start date.')
        return data


def filtered_activity(request):
    if not request.user.is_superuser:
        raise PermissionDenied
    form = ActivityFilterForm(request.GET)
    records = ActivityLog.objects.all()
    if not form.is_valid():
        return form, records.none()
    filters = form.cleaned_data
    for field, lookup in [
        ('date_from', 'created_at__date__gte'),
        ('date_to', 'created_at__date__lte'),
        ('actor', 'actor_name__icontains'),
        ('action', 'action'),
        ('case_id', 'ticket_id'),
    ]:
        if filters[field]:
            records = records.filter(**{lookup: filters[field]})
    return form, records


@never_cache
@login_required
@require_GET
def activity_log(request):
    form, records = filtered_activity(request)
    page = Paginator(records, 50).get_page(request.GET.get('page'))
    for event in page:
        before, after = event.details.get('before', {}), event.details.get('after', {})
        event.detail_changes = []
        if isinstance(before, dict) and isinstance(after, dict):
            event.detail_changes = [
                (field_label(key), detail_value(key, before.get(key)), detail_value(key, after.get(key)))
                for key in dict.fromkeys([*before, *after])
            ]
        event.detail_metadata = [
            (field_label(key), detail_value(key, value))
            for key, value in event.details.items()
            if key not in {'before', 'after'} or not isinstance(value, dict)
        ]
        event.case_reference = f'TKT-{event.ticket_id:05d}' if event.ticket_id else ''
        event.record_label = event.case_reference if event.target_type == 'case' else field_label(event.target_type)
        if event.target_id and event.target_type != 'case':
            event.record_label += f' #{event.target_id}'
        event.outcome_label = 'Failed' if event.outcome in {'failed', 'failure'} else event.outcome.capitalize()
    query = request.GET.copy()
    query.pop('page', None)
    return render(
        request,
        'accounts/activity_log.html',
        {
            'form': form,
            'page_obj': page,
            'filter_query': query.urlencode(),
            'activity_timezone': timezone.get_current_timezone_name(),
        },
    )


@never_cache
@login_required
@require_GET
def activity_export(request):
    form, records = filtered_activity(request)
    if not form.is_valid():
        return HttpResponseBadRequest('Invalid activity filters. Check the filters and try again.')
    # Exclude the export event itself and any activity arriving during the download.
    last_id = records.aggregate(last_id=Max('pk'))['last_id'] or 0
    records = records.filter(pk__lte=last_id)
    count = records.count()
    record('activity_exported', actor=request.user, target_type='activity_log', details={'row_count': count})

    def rows():
        writer = csv.writer(Echo(), quoting=csv.QUOTE_ALL)
        yield '\ufeff' + writer.writerow(
            ['id', 'time_utc', 'user', 'action', 'record_type', 'record_id', 'case_id', 'result', 'details']
        )
        for event in records.iterator(chunk_size=1000):
            yield writer.writerow(
                [
                    safe_cell(value)
                    for value in [
                        event.pk,
                        event.created_at,
                        event.actor_name,
                        event.action_label,
                        event.target_type,
                        event.target_id,
                        event.ticket_id,
                        event.outcome,
                        event.details,
                    ]
                ]
            )

    response = StreamingHttpResponse(rows(), content_type='text/csv; charset=utf-8')
    response['Content-Disposition'] = 'attachment; filename="activity-log.csv"'
    response['X-Content-Type-Options'] = 'nosniff'
    return response
