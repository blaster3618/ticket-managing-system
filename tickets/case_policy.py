from datetime import timedelta
from decimal import Decimal
import uuid
from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import render, redirect
from django.utils import timezone
from .models import CasePolicy, ConfigurationEvent, Ticket
from .workflow import close_expired_solutions


def _format_days(hours):
    if not hours:
        return None
    if hours % 24 == 0:
        return int(hours // 24)
    return (Decimal(hours) / Decimal(24)).quantize(Decimal("0.000001")).normalize()


class CasePolicyForm(forms.Form):
    reminder_stage2_days = forms.IntegerField(
        label="Stage 2 reminder (days before closure)",
        min_value=0,
        max_value=3650,
        required=False,
        initial=0,
        help_text="Whole days. 0 disables this reminder.",
    )
    reminder_stage3_days = forms.IntegerField(
        label="Stage 3 reminder (days before closure)",
        min_value=0,
        max_value=3650,
        required=False,
        initial=0,
        help_text="Whole days. 0 disables this reminder.",
    )
    solution_timeout_days = forms.DecimalField(
        label="Calendar days",
        required=False,
        min_value=Decimal("0.041667"),
        max_value=Decimal("3650"),
        decimal_places=6,
        max_digits=12,
        widget=forms.NumberInput(attrs={"step": "any", "min": "0.041667", "max": "3650", "data-unit": "days"}),
        help_text="Both fields stay synchronized. 1 day = 24 hours.",
    )
    solution_timeout_hours = forms.IntegerField(
        label="Hours",
        required=False,
        min_value=1,
        max_value=87600,
        widget=forms.NumberInput(attrs={"step": "1", "min": "1", "max": "87600", "data-unit": "hours"}),
        help_text="Leave both fields blank to disable automatic closure.",
    )

    def clean(self):
        cleaned = super().clean()
        days = cleaned.get("solution_timeout_days")
        hours = cleaned.get("solution_timeout_hours")
        if days is not None and hours is not None:
            if abs(days * 24 - hours) >= Decimal("0.001"):
                raise forms.ValidationError(
                    "Calendar days and hours must represent the same period (1 day = 24 hours)."
                )
            cleaned["resolved_hours"] = hours
        elif hours is not None:
            cleaned["resolved_hours"] = hours
            cleaned["solution_timeout_days"] = _format_days(hours)
        elif days is not None:
            resolved_hours = round(days * 24)
            if resolved_hours < 1 or abs(days * 24 - resolved_hours) >= Decimal("0.001"):
                self.add_error("solution_timeout_days", "Choose a period that converts to a whole number of hours.")
            else:
                cleaned["resolved_hours"] = resolved_hours
                cleaned["solution_timeout_hours"] = resolved_hours
        else:
            cleaned["resolved_hours"] = None
        stage2 = cleaned["reminder_stage2_days"] = cleaned.get("reminder_stage2_days") or 0
        stage3 = cleaned["reminder_stage3_days"] = cleaned.get("reminder_stage3_days") or 0
        if stage2 and stage3 and stage2 <= stage3:
            self.add_error("reminder_stage3_days", "Stage 3 must occur after Stage 2 (fewer days before closure).")
        for field, days_before in [("reminder_stage2_days", stage2), ("reminder_stage3_days", stage3)]:
            if days_before and (not cleaned.get("resolved_hours") or days_before * 24 >= cleaned["resolved_hours"]):
                self.add_error(field, "The reminder must fall after the solution is proposed and before closure.")
        return cleaned


@login_required
def case_policy_settings(request):
    if not request.user.is_active or not request.user.is_superuser:
        raise PermissionDenied
    policy = CasePolicy.objects.filter(pk=1).first() or CasePolicy(pk=1)
    initial_hours = policy.solution_timeout_hours
    initial = {
        "solution_timeout_hours": initial_hours,
        "solution_timeout_days": _format_days(initial_hours),
        "reminder_stage2_days": policy.reminder_stage2_days,
        "reminder_stage3_days": policy.reminder_stage3_days,
    }
    form = CasePolicyForm(request.POST if request.method == "POST" else None, initial=initial)
    if request.method == "POST" and form.is_valid():
        resolved_hours = form.cleaned_data["resolved_hours"]
        with transaction.atomic():
            CasePolicy.objects.get_or_create(pk=1)
            policy = CasePolicy.objects.select_for_update().get(pk=1)
            before = {
                field: getattr(policy, field)
                for field in ["solution_timeout_hours", "reminder_stage2_days", "reminder_stage3_days"]
            }
            policy.solution_timeout_hours = resolved_hours
            policy.reminder_stage2_days = form.cleaned_data["reminder_stage2_days"]
            policy.reminder_stage3_days = form.cleaned_data["reminder_stage3_days"]
            policy.save()
            if before["solution_timeout_hours"] != resolved_hours:
                for ticket in (
                    Ticket.objects.select_for_update().filter(status=Ticket.Status.SOLUTION_GIVEN).order_by("pk")
                ):
                    ticket.solution_expires_at = (
                        ticket.resolved_at + timedelta(hours=resolved_hours)
                        if ticket.resolved_at and resolved_hours
                        else None
                    )
                    ticket.solution_cycle = uuid.uuid4() if ticket.solution_expires_at else None
                    ticket.save(update_fields=["solution_expires_at", "solution_cycle"])
            ConfigurationEvent.objects.create(
                actor=request.user,
                before=before,
                after={field: getattr(policy, field) for field in before},
            )
            close_expired_solutions()
        messages.success(request, "Case policy saved.")
        return redirect("case_policy_settings")
    preview_hours = form.cleaned_data.get("resolved_hours") if form.is_bound and form.is_valid() else initial_hours
    expected_closure_at = timezone.now() + timedelta(hours=preview_hours) if preview_hours else None
    return render(
        request,
        "tickets/case_policy.html",
        {
            "form": form,
            "preview_hours": preview_hours,
            "preview_days": _format_days(preview_hours),
            "expected_closure_at": expected_closure_at,
            "affected_case_count": Ticket.objects.filter(
                status=Ticket.Status.SOLUTION_GIVEN,
                archived_at__isnull=True,
                resolved_at__isnull=False,
            ).count(),
        },
    )
