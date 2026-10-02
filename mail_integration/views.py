from django import forms
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST
from accounts.models import User
from accounts.permissions import is_support
from tickets.models import Ticket
from .inbound import accept, parse, files
from .models import InboundMail, MailboxCursor, OutboundMail
from .services import unique_user


class ReviewForm(forms.Form):
    requester = forms.ModelChoiceField(queryset=User.objects.none(), label='Customer')
    ticket = forms.ModelChoiceField(queryset=Ticket.objects.none(), required=False, label='Existing case (leave blank to create a case)')
    body = forms.CharField(widget=forms.Textarea, max_length=10000, label='Message to add')
    omit_files = forms.BooleanField(required=False, label='Accept without attachments (handle the original files in the mailbox)')
    confirmed = forms.BooleanField(label='I verified the sender and their right to access this customer’s case.')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['requester'].queryset = User.objects.filter(is_active=True, is_superuser=False).exclude(groups__name='Support').order_by('first_name','username')
        self.fields['ticket'].queryset = Ticket.objects.filter(archived_at__isnull=True).exclude(status__in=['closed','closed_without_response']).order_by('-created_at')


@login_required
def email_settings(request):
    if not is_support(request.user): raise PermissionDenied
    state = request.GET.get('state','review')
    if state not in {'review','accepted','ignored','rejected'}: state = 'review'
    incoming = Paginator(InboundMail.objects.filter(status=state).order_by('-created_at'), 25).get_page(request.GET.get('page'))
    deliveries = OutboundMail.objects.all() if request.user.is_superuser else OutboundMail.objects.filter(kind__in=['ack','reply'])
    return render(request, 'mail_integration/settings.html', {'incoming':incoming, 'state':state,
        'deliveries':deliveries.order_by('-created_at')[:25], 'cursors':MailboxCursor.objects.all(),
        'enabled':settings.PORTAL_MAIL_ENABLED, 'smtp_host':settings.MAIL_SMTP_HOST,
        'imap_host':settings.MAIL_IMAP_HOST, 'mail_from':settings.MAIL_FROM,
        'portal_url':settings.PORTAL_BASE_URL, 'automatic':bool(settings.MAIL_TRUSTED_AUTHSERV)})


@login_required
def review_email(request, mail_id):
    if not is_support(request.user): raise PermissionDenied
    row = get_object_or_404(InboundMail, pk=mail_id)
    user = unique_user(row.sender)
    form = ReviewForm(request.POST or None, initial={'requester':user, 'body':row.body})
    if request.method == 'POST':
        if request.POST.get('action') == 'reject':
            changed = InboundMail.objects.filter(pk=row.pk, status='review').update(status='rejected', reviewed_by=request.user, reason='Rejected by staff.')
            messages.info(request,'Email rejected.' if changed else 'This email was already handled.')
            return redirect('email_settings')
        if form.is_valid():
            try:
                accepted = accept(row.pk, form.cleaned_data['requester'], reviewer=request.user,
                    ticket=form.cleaned_data['ticket'], body=form.cleaned_data['body'], omit_files=form.cleaned_data['omit_files'])
            except ValidationError as error: form.add_error(None, error)
            else:
                messages.success(request,'Email added to the case.')
                return redirect('ticket_detail', ticket_id=accepted.ticket_id)
    try: filenames = [item.name for item in files(parse(bytes(row.raw)))] if row.raw else []
    except (ValidationError, ValueError, TypeError, RecursionError): filenames = ['Unsupported MIME attachment — handle in the mailbox.']
    return render(request, 'mail_integration/review.html', {'mail':row,'form':form,'filenames':filenames})


@login_required
@require_POST
def retry_email(request, mail_id):
    if not request.user.is_superuser: raise PermissionDenied
    with transaction.atomic():
        row = get_object_or_404(OutboundMail.objects.select_for_update(), pk=mail_id)
        if request.POST.get('confirm') != 'yes':
            messages.error(request,'Confirm that you checked delivery before retrying.')
        elif row.status not in {'failed','uncertain'} or not row.body or (row.expires_at and row.expires_at <= timezone.now()):
            messages.error(request,'This email cannot be retried. Request a new link if it expired.')
        else:
            row.status, row.attempts, row.next_attempt_at, row.last_error = 'pending', 0, timezone.now(), ''
            row.save()
            messages.success(request,'Email queued for retry.')
    return redirect('email_settings')
