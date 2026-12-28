"""Claim a new portable installation with the code held on its host."""

import hashlib
import os
import re
import secrets

from django import forms
from django.contrib import messages
from django.contrib.auth.forms import UserCreationForm
from django.contrib.auth.views import LoginView
from django.db import connection, transaction
from django.http import Http404
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods

from .models import ActivityLog, User
from .permissions import private_admin_origin


def setup_available(request):
    return (
        re.fullmatch('[0-9a-f]{64}', os.environ.get('PORTAL_FIRST_ADMIN_SHA256', '')) is not None
        and private_admin_origin(request)
        and not User.objects.exists()
        and not ActivityLog.objects.filter(action='account_created').exists()
    )


class PortalLoginView(LoginView):
    def get_context_data(self, **kwargs):
        return super().get_context_data(first_admin_available=setup_available(self.request), **kwargs)


class FirstAdminForm(UserCreationForm):
    email = forms.EmailField()
    setup_code = forms.CharField(max_length=64, widget=forms.PasswordInput(attrs={'autocomplete': 'one-time-code'}))

    class Meta(UserCreationForm.Meta):
        model = User
        fields = ('username', 'email')

    def clean_setup_code(self):
        digest = hashlib.sha256(self.cleaned_data['setup_code'].encode()).hexdigest()
        if not secrets.compare_digest(digest, os.environ['PORTAL_FIRST_ADMIN_SHA256']):
            raise forms.ValidationError('Enter the code from this installation’s first-admin.txt file.')


@never_cache
@sensitive_post_parameters()
@require_http_methods(['GET', 'POST'])
def first_admin(request):
    if not setup_available(request):
        raise Http404
    form = FirstAdminForm(request.POST if request.method == 'POST' else None)
    if form.is_valid():
        with transaction.atomic():
            # An empty users table has no row to lock against concurrent setup requests.
            if connection.vendor == 'postgresql':
                with connection.cursor() as cursor:
                    cursor.execute('LOCK TABLE accounts_user IN SHARE ROW EXCLUSIVE MODE')
            if not setup_available(request):
                raise Http404
            user = form.save(commit=False)
            user.is_staff = user.is_superuser = True
            user.must_change_password = False
            user.save()
        messages.success(request, 'Administrator created. Sign in with your new password.')
        return redirect('login')
    return render(request, 'registration/first_admin.html', {'form': form})
