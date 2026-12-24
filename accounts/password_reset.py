import uuid
from datetime import timedelta
from django import forms
from mail_integration.configuration import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import SetPasswordForm
from django.contrib.auth.tokens import default_token_generator
from django.contrib.auth.views import PasswordResetConfirmView
from django.core import signing
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.shortcuts import redirect, render
from django.urls import reverse_lazy, reverse
from django.utils import timezone
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode
from django.views.decorators.http import require_POST
from mail_integration.models import EmailProof
from mail_integration.services import (
    allow_request,
    enqueue,
    portal_url,
    unique_user,
    queue_verification,
    queue_email_alert,
)


class ResetForm(forms.Form):
    email = forms.EmailField(label='Account email', max_length=254)


def password_reset(request):
    form = ResetForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        address = form.cleaned_data['email'].casefold()
        if allow_request('reset-ip:' + request.META.get('REMOTE_ADDR', '')) and allow_request('reset-email:' + address):
            user = unique_user(address)
            if settings.PORTAL_MAIL_ENABLED and user and user.has_usable_password():
                token = default_token_generator.make_token(user)
                path = reverse(
                    'password_reset_confirm',
                    kwargs={'uidb64': urlsafe_base64_encode(force_bytes(user.pk)), 'token': token},
                )
                enqueue(
                    user,
                    'reset',
                    'reset:' + uuid.uuid4().hex,
                    'Reset your support portal password',
                    'Use this link within one hour to choose a new password:\n'
                    + portal_url(path)
                    + '\n\nIf you did not request this, ignore this email.',
                    expires_at=timezone.now() + timedelta(hours=1),
                )
        return redirect('password_reset_done')
    return render(request, 'registration/password_reset_form.html', {'form': form})


class ResetPasswordForm(SetPasswordForm):
    @transaction.atomic
    def save(self, commit=True):
        from .models import User
        from .account_identity import cancel_identity_mail, lock_identity, validate_identity

        if commit:
            current = User.objects.select_for_update().get(pk=self.user.pk)
            if (
                not current.is_active
                or current.password != self.user.password
                or current.email.casefold() != self.user.email.casefold()
            ):
                raise ValidationError('Your account changed. Request a new password reset link.')
            lock_identity(email=current.email)
            validate_identity('email', current.email, current.pk)
            self.user = current
        user = super().save(commit=False)
        user.must_change_password = False
        if commit:
            user.pending_email, user.email_change_token = '', None
            user.save(update_fields=['password', 'must_change_password', 'pending_email', 'email_change_token'])
            cancel_identity_mail(user)
            EmailProof.objects.filter(user=user).delete()
            EmailProof.objects.create(user=user, address=user.email.casefold(), verified_at=timezone.now())
        return user


class ResetConfirmView(PasswordResetConfirmView):
    form_class = ResetPasswordForm
    template_name = 'registration/password_reset_confirm.html'
    success_url = reverse_lazy('password_reset_complete')

    def form_valid(self, form):
        try:
            return super().form_valid(form)
        except ValidationError as error:
            form.add_error(None, error)
            return self.form_invalid(form)


@login_required
@require_POST
def request_verification(request):
    user = request.user
    if not settings.PORTAL_MAIL_ENABLED:
        messages.error(request, 'Email is not connected yet. Contact your administrator.')
    elif not user.email or unique_user(user.email) is None:
        messages.error(request, 'Save a unique account email before requesting verification.')
    elif allow_request('verify:' + str(user.pk)):
        try:
            queue_verification(user)
        except ValidationError:
            messages.error(request, 'Email is not configured correctly. Contact your administrator.')
        else:
            messages.success(request, 'Verification email queued. The link expires in one hour.')
    else:
        messages.info(request, 'Please wait before requesting another verification email.')
    return redirect('profile_settings')


@login_required
def verify_email(request, token):
    from .account_identity import cancel_identity_mail, lock_identity, validate_identity, sync_email_contacts
    from .models import User

    try:
        data = signing.loads(token, salt='email-verification', max_age=3600)
        with transaction.atomic():
            user = User.objects.select_for_update(no_key=True).get(pk=request.user.pk, is_active=True)
            address = data.get('email') if isinstance(data, dict) else None
            if (
                not isinstance(data, dict)
                or 'ticket' in data
                or data.get('user') != user.pk
                or not isinstance(address, str)
                or not address
            ):
                raise signing.BadSignature()
            changing = 'change' in data
            if changing:
                valid = (
                    user.pending_email
                    and user.email_change_token
                    and address.casefold() == user.pending_email.casefold()
                    and data.get('current_email') == user.email.casefold()
                    and data.get('change') == str(user.email_change_token)
                    and data.get('auth') == user.get_session_auth_hash()
                )
            else:
                valid = address.casefold() == user.email.casefold()
            if not valid:
                raise signing.BadSignature()
            lock_identity(email=address)
            validate_identity('email', address, user.pk)
            if request.method == 'POST':
                if changing:
                    previous_address = user.email
                    user.email, user.pending_email, user.email_change_token = address.casefold(), '', None
                    user.save(update_fields=['email', 'pending_email', 'email_change_token'])
                    sync_email_contacts(user, previous_address)
                    cancel_identity_mail(user)
                    queue_email_alert(user, previous_address)
                EmailProof.objects.filter(user=user).delete()
                EmailProof.objects.create(user=user, address=address.casefold(), verified_at=timezone.now())
                from .audit import record

                record('email_verified', actor=user, target_type='user', target_id=user.pk)
                messages.success(request, 'Primary email changed and verified.' if changing else 'Email verified.')
                return redirect('profile_settings')
    except IntegrityError as error:
        from .account_identity import identity_conflict

        if identity_conflict(error) is None:
            raise
        return render(request, 'registration/verify_email.html', {'invalid': True}, status=400)
    except (signing.BadSignature, ValidationError, User.DoesNotExist):
        return render(request, 'registration/verify_email.html', {'invalid': True}, status=400)
    return render(request, 'registration/verify_email.html', {'address': address, 'changing': changing})
