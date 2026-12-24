from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import redirect, render

from tickets.models import ConfigurationEvent
from .models import SessionPolicy


class SessionPolicyForm(forms.ModelForm):
    class Meta:
        model = SessionPolicy
        fields = ['idle_timeout_hours']
        labels = {'idle_timeout_hours': 'Inactivity timeout (hours)'}
        widgets = {'idle_timeout_hours': forms.NumberInput(attrs={'min': 1, 'max': 168, 'step': 1})}


@login_required
def session_policy_settings(request):
    if not request.user.is_active or not request.user.is_superuser:
        raise PermissionDenied
    policy = SessionPolicy.objects.filter(pk=1).first() or SessionPolicy(pk=1)
    data = request.POST if request.method == 'POST' else None
    if request.method == 'POST' and request.POST.get('action') == 'reset':
        data = {'idle_timeout_hours': SessionPolicy._meta.get_field('idle_timeout_hours').get_default()}
    form = SessionPolicyForm(data, instance=policy)
    if request.method == 'POST' and form.is_valid():
        with transaction.atomic():
            SessionPolicy.objects.get_or_create(pk=1)
            policy = SessionPolicy.objects.select_for_update().get(pk=1)
            before = {'idle_timeout_hours': policy.idle_timeout_hours}
            policy.idle_timeout_hours = form.cleaned_data['idle_timeout_hours']
            policy.save(update_fields=['idle_timeout_hours'])
            ConfigurationEvent.objects.create(
                actor=request.user, before=before, after={'idle_timeout_hours': policy.idle_timeout_hours}
            )
        messages.success(request, 'Inactivity timeout saved.')
        return redirect('session_policy_settings')
    return render(request, 'accounts/session_policy.html', {'form': form})
