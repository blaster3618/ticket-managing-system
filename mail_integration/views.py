from datetime import timedelta

from django import forms
from .configuration import settings as mail_settings, save_configuration
from .forms import EmailConfigurationForm
from config.runtime_guard import AlreadyRunning
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST
from django.views.decorators.debug import sensitive_post_parameters
from accounts.models import Company, Entity, User
from accounts.permissions import is_support
from tickets.forms import case_group_options
from tickets.models import CasePolicy, Ticket
from .inbound import accept, parse, files
from .models import InboundMail, MailboxCursor, MailWorkerState, OutboundMail, SENSITIVE_MAIL_KINDS
from .services import unique_user
from .transport import NO_SENT_COPY_KINDS


class ReviewForm(forms.Form):
    requester = forms.ModelChoiceField(queryset=User.objects.none(), label='Customer')
    ticket = forms.ModelChoiceField(
        queryset=Ticket.objects.none(), required=False, label='Existing case (leave blank to create a case)'
    )
    company = forms.ModelChoiceField(
        queryset=Company.objects.none(),
        required=False,
        label='Group',
        help_text='Choose a group for a new case. Existing cases keep their saved group and company.',
    )
    entity = forms.ModelChoiceField(
        queryset=Entity.objects.none(),
        required=False,
        label='Company requiring support',
        help_text='The parent company is selected by default.',
    )
    body = forms.CharField(widget=forms.Textarea, max_length=10000, label='Message to add')
    omit_files = forms.BooleanField(
        required=False, label='Accept without attachments (handle the original files in the mailbox)'
    )
    confirmed = forms.BooleanField(label='I verified the sender and their right to access this customer’s case.')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['requester'].queryset = (
            User.objects.filter(is_active=True, is_superuser=False)
            .exclude(groups__name='Support')
            .order_by('first_name', 'username')
        )
        self.fields['ticket'].queryset = (
            Ticket.objects.filter(archived_at__isnull=True)
            .exclude(status__in=['closed', 'closed_without_response'])
            .order_by('-created_at')
        )
        try:
            requester = self.fields['requester'].clean(self['requester'].value())
        except ValidationError:
            requester = None
        # Replies retain their saved company and entity even after access changes.
        replying = self.is_bound and bool(self.data.get(self.add_prefix('ticket')))
        for field in ('company', 'entity'):
            self.fields[field].disabled = replying
        if requester and not replying:
            self.fields['company'].queryset = Company.available()
            self.initial['company'] = (
                requester.company_id if requester.company_id and not requester.company.archived else None
            )
            company_id = self.data.get(self.add_prefix('company')) if self.is_bound else requester.company_id
            try:
                company = self.fields['company'].clean(company_id or requester.company_id)
            except ValidationError:
                company = None
            if company:
                self.fields['entity'].queryset = company.entities.filter(active=True)
                self.fields['entity'].empty_label = None
                self.initial["entity"] = company.entities.get(is_parent=True).pk


@login_required
@sensitive_post_parameters(
    'MAIL_SMTP_PASSWORD',
    'MAIL_SMTP_OAUTH2_TOKEN',
    'MAIL_IMAP_PASSWORD',
    'MAIL_IMAP_OAUTH2_TOKEN',
    'MAIL_SUPPORT_IMAP_PASSWORD',
    'MAIL_SUPPORT_IMAP_OAUTH2_TOKEN',
)
def email_settings(request):
    if not is_support(request.user):
        raise PermissionDenied
    if request.method == 'POST' and not request.user.is_superuser:
        raise PermissionDenied
    settings = mail_settings.snapshot()
    from .apps import mail_configuration

    form = (
        EmailConfigurationForm(request.POST if request.method == 'POST' else None)
        if request.user.is_superuser
        else None
    )
    if request.method == 'POST' and form.is_valid():
        try:
            save_configuration(form.values)
        except (OSError, AlreadyRunning):
            form.add_error(None, 'Email settings could not be saved. Check folder access or try again shortly.')
        else:
            from accounts.audit import record

            record(
                'email_configuration_changed',
                actor=request.user,
                target_type='email_configuration',
                details={
                    'fields_changed': [key for key, value in form.values.items() if value != getattr(settings, key)]
                },
            )
            messages.success(
                request,
                (
                    'Email settings saved. '
                    'The worker uses the new configuration on its next cycle (normally within 30 seconds).'
                ),
            )
            return redirect('email_settings')
    state = request.GET.get('state', 'review')
    if state not in {'review', 'accepted', 'ignored', 'rejected'}:
        state = 'review'
    incoming = Paginator(InboundMail.objects.filter(status=state).order_by('-created_at'), 25).get_page(
        request.GET.get('page')
    )
    deliveries = (
        OutboundMail.objects.all()
        if request.user.is_superuser
        else OutboundMail.objects.filter(kind__in=['ack', 'reply', 'notification'])
    )
    delivery_state = 'attention' if request.GET.get('delivery_state') == 'attention' else 'all'
    if delivery_state == 'attention':
        deliveries = deliveries.filter(status__in=['failed', 'uncertain'])
    context = {
        'incoming': incoming,
        'state': state,
        'deliveries': Paginator(deliveries.order_by('-created_at', '-pk'), 25).get_page(
            request.GET.get('delivery_page')
        ),
        'delivery_state': delivery_state,
        'enabled': settings.PORTAL_MAIL_ENABLED,
        'smtp_host': settings.MAIL_SMTP_HOST,
        'imap_host': settings.MAIL_IMAP_HOST,
        'imap_port': settings.MAIL_IMAP_PORT,
        'imap_security': settings.MAIL_IMAP_SECURITY,
        'mail_from': settings.MAIL_FROM,
        'support_address': settings.MAIL_SUPPORT_ADDRESS,
        'portal_url': settings.PORTAL_BASE_URL,
        'configuration_form': form,
        'configuration_error': settings.error or ' '.join(error.msg for error in mail_configuration()),
        'mail_paused': settings.PORTAL_MAIL_PAUSED,
    }
    if request.user.is_superuser:
        delivery_counts = {status: 0 for status in ('pending', 'sending', 'sent', 'failed', 'uncertain', 'cancelled')}
        delivery_counts.update(
            OutboundMail.objects.values('status').annotate(total=Count('pk')).values_list('status', 'total')
        )
        worker = MailWorkerState.objects.order_by('-checked_at').first()
        now = timezone.now()
        worker_stale = not worker or not worker.checked_at or worker.checked_at < now - timedelta(seconds=180)
        context.update(
            {
                'cursors': MailboxCursor.objects.order_by('key'),
                'delivery_counts': delivery_counts,
                'sent_sync_counts': dict(
                    OutboundMail.objects.filter(status='sent')
                    .exclude(sent_sync_status='')
                    .values('sent_sync_status')
                    .annotate(total=Count('pk'))
                    .values_list('sent_sync_status', 'total')
                ),
                'sent_sync_failures': OutboundMail.objects.filter(
                    status='sent',
                    sent_sync_status__in=('failed', 'uncertain'),
                )
                .exclude(kind__in=NO_SENT_COPY_KINDS)
                .order_by('-sent_sync_next_attempt_at', '-created_at'),
                'worker': worker,
                'worker_stale': worker_stale,
                'worker_healthy': bool(worker and not worker_stale and not worker.last_error),
                'case_policy': CasePolicy.objects.filter(pk=1).first(),
                'support_imap_configured': bool(settings.MAIL_SUPPORT_IMAP_HOST),
            }
        )
    return render(request, 'mail_integration/settings.html', context)


@login_required
def review_email(request, mail_id):
    if not is_support(request.user):
        raise PermissionDenied
    row = get_object_or_404(InboundMail, pk=mail_id)
    user = unique_user(row.sender)
    form = ReviewForm(request.POST or None, initial={'requester': user, 'body': row.body})
    if request.method == 'POST':
        if request.POST.get('action') == 'reject':
            changed = InboundMail.objects.filter(pk=row.pk, status='review').update(
                status='rejected', reviewed_by=request.user, reason='Rejected by staff.'
            )
            if changed:
                from accounts.audit import record

                record(
                    'email_rejected',
                    actor=request.user,
                    target_type='inbound_email',
                    target_id=row.pk,
                    ticket_id=row.ticket_id,
                )
            messages.info(request, 'Email rejected.' if changed else 'This email was already handled.')
            return redirect('email_settings')
        if form.is_valid():
            try:
                accepted = accept(
                    row.pk,
                    form.cleaned_data['requester'],
                    reviewer=request.user,
                    ticket=form.cleaned_data['ticket'],
                    company=form.cleaned_data['company'],
                    entity=form.cleaned_data['entity'],
                    body=form.cleaned_data['body'],
                    omit_files=form.cleaned_data['omit_files'],
                )
            except ValidationError as error:
                if hasattr(error, 'message_dict'):
                    for field, errors in error.message_dict.items():
                        form.add_error(field if field in form.fields else None, errors)
                else:
                    form.add_error(None, error)
            else:
                messages.success(request, 'Email added to the case.')
                return redirect('ticket_detail', ticket_id=accepted.ticket_id)
    try:
        filenames = [item.name for item in files(parse(bytes(row.raw)))] if row.raw else []
    except (ValidationError, ValueError, TypeError, RecursionError):
        filenames = ['Unsupported attachment format — handle the file in the mailbox.']
    company_options = {}
    companies, group_ids = case_group_options(Company.available())
    for customer in form.fields['requester'].queryset:
        default = customer.company_id if customer.company_id in group_ids else None
        company_options[str(customer.pk)] = {'default_company': default, 'companies': companies}
    return render(
        request,
        'mail_integration/review.html',
        {
            'mail': row,
            'form': form,
            'filenames': filenames,
            'company_options': company_options,
        },
    )


@login_required
@require_POST
def retry_email(request, mail_id):
    if not request.user.is_active or not request.user.is_superuser:
        raise PermissionDenied
    with transaction.atomic():
        row = get_object_or_404(OutboundMail.objects.select_for_update(), pk=mail_id)
        if request.POST.get('action') == 'sent_sync':
            sensitive_expired = row.kind in SENSITIVE_MAIL_KINDS and row.expires_at and row.expires_at <= timezone.now()
            if (
                row.status != 'sent'
                or row.sent_sync_status not in {'failed', 'uncertain'}
                or row.kind in NO_SENT_COPY_KINDS
                or not row.raw_mime
                or sensitive_expired
            ):
                messages.error(request, 'This Sent-folder synchronization cannot be retried.')
            else:
                row.sent_sync_status = 'pending'
                row.sent_sync_attempts = 0
                row.sent_sync_error = ''
                row.sent_sync_next_attempt_at = timezone.now()
                row.sent_synced_at = None
                row.save(
                    update_fields=[
                        'sent_sync_status',
                        'sent_sync_attempts',
                        'sent_sync_error',
                        'sent_sync_next_attempt_at',
                        'sent_synced_at',
                    ]
                )
                messages.success(request, 'Sent-folder synchronization queued for retry.')
        elif request.POST.get('confirm') != 'yes':
            messages.error(request, 'Confirm that you checked delivery before retrying.')
        elif (
            row.status not in {'failed', 'uncertain'}
            or not row.body
            or (row.expires_at and row.expires_at <= timezone.now())
        ):
            messages.error(request, 'This email cannot be retried. Request a new link if it expired.')
        else:
            previous = row.status
            row.status, row.attempts, row.next_attempt_at, row.last_error = 'pending', 0, timezone.now(), ''
            row.save()
            from accounts.audit import record

            record(
                'email_retried',
                actor=request.user,
                target_type='outbound_email',
                target_id=row.pk,
                ticket_id=row.ticket_id,
                details={'before': {'status': previous}, 'after': {'status': row.status}},
            )
            messages.success(request, 'Email queued for retry.')
    return redirect('email_settings')
