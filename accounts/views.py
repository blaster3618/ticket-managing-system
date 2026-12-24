from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import PasswordChangeView
from django.core.exceptions import PermissionDenied
from django.shortcuts import render
from django.urls import reverse_lazy
from .permissions import is_support
from django.http import HttpResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_GET
from .forms import PortalPasswordChangeForm


@never_cache
@require_GET
def session_activity(request):
    response = HttpResponse(status=204 if request.user.is_authenticated else 401)
    response['X-Session-Idle-Seconds'] = str(request.session_idle_seconds)
    return response


class InitialPasswordChangeView(PasswordChangeView):
    form_class = PortalPasswordChangeForm
    template_name = "registration/password_change_form.html"
    success_url = reverse_lazy("home")

    def form_valid(self, form):
        from django.core.exceptions import ValidationError

        try:
            response = super().form_valid(form)
        except ValidationError as error:
            form.add_error(None, error)
            return self.form_invalid(form)
        self.request.user.must_change_password = False
        self.request.user.save(update_fields=["must_change_password"])
        return response


@login_required
def support_home(request):
    if not is_support(request.user):
        raise PermissionDenied
    from tickets.views import ticket_list

    return ticket_list(request)


@login_required
@sensitive_post_parameters("current_password")
def profile_settings(request):
    from django.contrib import messages
    from django.shortcuts import redirect
    from .forms import ProfileForm
    from .models import User

    form = ProfileForm(request.POST or None, instance=request.user)
    if request.method == "POST":
        import uuid
        from django.db import IntegrityError, transaction
        from django.core.exceptions import ValidationError
        from .audit import record
        from .account_identity import cancel_identity_mail, lock_identity, validate_identity
        from mail_integration.services import queue_email_change

        saved, email_requested = False, False
        try:
            with transaction.atomic():
                user = User.objects.select_for_update().get(pk=request.user.pk, is_active=True)
                before = {field: getattr(user, field) for field in ProfileForm.Meta.fields}
                form = ProfileForm(request.POST, instance=user)
                if form.is_valid():
                    values = {field: form.cleaned_data[field] for field in ProfileForm.Meta.fields}
                    lock_identity(username=values['username'], email=values['email'])
                    for field in ('username', 'email'):
                        validate_identity(field, values[field], user.pk)
                    email_requested = before['email'].casefold() != values['email'].casefold()
                    if email_requested:
                        user.pending_email, user.email_change_token = values['email'], uuid.uuid4()
                        values['email'] = before['email']
                        user.email = before['email']
                        User.objects.filter(pk=user.pk).update(
                            pending_email=user.pending_email, email_change_token=user.email_change_token
                        )
                        cancel_identity_mail(user, kinds=('email_change',))
                        queue_email_change(user)
                    changed = {field: value for field, value in values.items() if before[field] != value}
                    User.objects.filter(pk=user.pk).update(**values)
                    if changed:
                        record(
                            'profile_updated',
                            actor=user,
                            target_type='user',
                            target_id=user.pk,
                            details={'before': {field: before[field] for field in changed}, 'after': changed},
                        )
                    saved = True
        except IntegrityError as error:
            from .account_identity import identity_conflict

            conflict = identity_conflict(error)
            if conflict is None:
                raise
            form.add_error(None, conflict)
        except ValidationError as error:
            form.add_error(None, error)
        if saved:
            messages.success(
                request,
                'Profile saved. Check your new email to confirm the primary address change.'
                if email_requested
                else 'Profile saved.',
            )
            return redirect('profile_settings')
        request.user = User.objects.get(pk=request.user.pk)
    from mail_integration.services import verified

    return render(request, "accounts/profile.html", {"form": form, "email_verified": verified(request.user)})


def login_client_ip(request):
    # Forwarded headers are untrusted here; the host must sanitize proxy metadata.
    return request.META.get("REMOTE_ADDR")
