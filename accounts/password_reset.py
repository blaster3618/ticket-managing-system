import uuid
from datetime import timedelta
from django import forms
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import SetPasswordForm
from django.contrib.auth.tokens import default_token_generator
from django.contrib.auth.views import PasswordResetConfirmView
from django.core import signing
from django.shortcuts import redirect, render
from django.urls import reverse_lazy, reverse
from django.utils import timezone
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode
from django.views.decorators.http import require_POST
from mail_integration.models import EmailProof
from mail_integration.services import allow_request, enqueue, portal_url, unique_user


class ResetForm(forms.Form):
    email = forms.EmailField(label='Account email', max_length=254)


def password_reset(request):
    form = ResetForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        address = form.cleaned_data['email'].casefold()
        if allow_request('reset-ip:'+request.META.get('REMOTE_ADDR','')) and allow_request('reset-email:'+address):
            user = unique_user(address)
            if settings.PORTAL_MAIL_ENABLED and user and user.has_usable_password():
                token = default_token_generator.make_token(user)
                path = reverse('password_reset_confirm', kwargs={'uidb64':urlsafe_base64_encode(force_bytes(user.pk)), 'token':token})
                enqueue(user, 'reset', 'reset:'+uuid.uuid4().hex, 'Reset your support portal password',
                        'Use this link within one hour to choose a new password:\n'+portal_url(path)+'\n\nIf you did not request this, ignore this email.',
                        expires_at=timezone.now()+timedelta(hours=1))
        return redirect('password_reset_done')
    return render(request,'registration/password_reset_form.html',{'form':form})


class ResetPasswordForm(SetPasswordForm):
    def save(self, commit=True):
        user = super().save(commit=False)
        user.must_change_password = False
        if commit:
            user.save()
            EmailProof.objects.update_or_create(user=user, defaults={'address':user.email, 'verified_at':timezone.now()})
        return user


class ResetConfirmView(PasswordResetConfirmView):
    form_class = ResetPasswordForm
    template_name = 'registration/password_reset_confirm.html'
    success_url = reverse_lazy('password_reset_complete')


@login_required
@require_POST
def request_verification(request):
    user = request.user
    if not settings.PORTAL_MAIL_ENABLED:
        messages.error(request,'Email is not connected yet. Contact your administrator.')
    elif not user.email or unique_user(user.email) is None:
        messages.error(request,'Save a unique account email before requesting verification.')
    elif allow_request('verify:'+str(user.pk)):
        token = signing.dumps({'user':user.pk,'email':user.email}, salt='email-verification')
        enqueue(user, 'verify', 'verify:'+uuid.uuid4().hex, 'Verify your support portal email',
                'Sign in and confirm your email using this link within one hour:\n'+portal_url(reverse('verify_email',kwargs={'token':token})),
                expires_at=timezone.now()+timedelta(hours=1))
        messages.success(request,'Verification email queued. The link expires in one hour.')
    else: messages.info(request,'Please wait before requesting another verification email.')
    return redirect('profile_settings')


@login_required
def verify_email(request, token):
    try:
        data = signing.loads(token,salt='email-verification',max_age=3600)
        if data != {'user':request.user.pk,'email':request.user.email} or unique_user(request.user.email) is None:
            raise signing.BadSignature()
    except signing.BadSignature:
        return render(request,'registration/verify_email.html',{'invalid':True},status=400)
    if request.method == 'POST':
        EmailProof.objects.update_or_create(user=request.user,defaults={'address':request.user.email,'verified_at':timezone.now()})
        # A case created before verification can now receive its single acknowledgement.
        from mail_integration.services import queue_case
        for ticket in request.user.requested_tickets.filter(archived_at__isnull=True).exclude(status__in=['closed','closed_without_response']): queue_case(ticket)
        messages.success(request,'Email verified.')
        return redirect('profile_settings')
    return render(request,'registration/verify_email.html',{'address':request.user.email})
