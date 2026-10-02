from datetime import timedelta
from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import F
from django.shortcuts import render, redirect
from .models import CasePolicy, ConfigurationEvent, Ticket


class CasePolicyForm(forms.Form):
    solution_timeout_days = forms.IntegerField(label='Close without response after (calendar days)', required=False, min_value=1, max_value=3650,
        help_text='Leave blank to disable automatic closure. Applies to current and future Solution Given cases, measured from the latest solution date.')


@login_required
def case_policy_settings(request):
    if not request.user.is_active or not request.user.is_superuser: raise PermissionDenied
    policy = CasePolicy.objects.filter(pk=1).first() or CasePolicy(pk=1)
    form = CasePolicyForm(request.POST if request.method == 'POST' else None, initial={'solution_timeout_days':policy.solution_timeout_days})
    if request.method == 'POST' and form.is_valid():
        with transaction.atomic():
            CasePolicy.objects.get_or_create(pk=1)
            policy = CasePolicy.objects.select_for_update().get(pk=1)
            before = {'solution_timeout_days':policy.solution_timeout_days}
            policy.solution_timeout_days = form.cleaned_data['solution_timeout_days']
            policy.save()
            deadline = F('resolved_at') + timedelta(days=policy.solution_timeout_days) if policy.solution_timeout_days else None
            Ticket.objects.filter(status=Ticket.Status.SOLUTION_GIVEN).update(solution_expires_at=deadline)
            ConfigurationEvent.objects.create(actor=request.user,before=before,after={'solution_timeout_days':policy.solution_timeout_days})
        messages.success(request,'Case policy saved.')
        return redirect('case_policy_settings')
    return render(request,'tickets/case_policy.html',{'form':form})
