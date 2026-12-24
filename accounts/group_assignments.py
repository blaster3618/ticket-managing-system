from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from .models import Company, User


class CustomerGroupForm(forms.Form):
    customer = forms.ModelChoiceField(
        queryset=User.objects.filter(is_superuser=False)
        .exclude(groups__name="Support")
        .select_related("company")
        .order_by("first_name", "last_name", "username"),
        empty_label="Select a customer",
    )
    company = forms.ModelChoiceField(
        label="Assigned group",
        queryset=Company.available(),
        empty_label="Select a group",
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["customer"].label_from_instance = lambda user: (
            f"{user.get_full_name() or user.username} ({user.username}) — "
            f"Current group: {user.company or 'Not assigned'}"
        )


@login_required
@require_http_methods(["GET", "POST"])
def customer_group_settings(request):
    if not request.user.is_active or not request.user.is_superuser:
        raise PermissionDenied
    form = CustomerGroupForm(request.POST if request.method == "POST" else None)
    if request.method == "POST":
        valid = form.is_valid()
        customer = form.cleaned_data.get("customer")
        ids = {request.user.pk, customer.pk} if customer else {request.user.pk}
        with transaction.atomic():
            # Match account administration's lock order before rechecking roles.
            users = {
                user.pk: user for user in User.objects.select_for_update(no_key=True).filter(pk__in=ids).order_by("pk")
            }
            actor = users.get(request.user.pk)
            if not actor or not actor.is_active or not actor.is_superuser:
                raise PermissionDenied
            if valid:
                customer = users.get(customer.pk)
                company = Company.available().select_for_update().filter(pk=form.cleaned_data["company"].pk).first()
                if not customer or customer.role != "customer":
                    form.add_error("customer", "This account is no longer a customer. Select another customer.")
                if not company:
                    form.add_error("company", "This group is no longer available. Select another group.")
                if not form.errors:
                    customer.company = company
                    customer.save(update_fields=["company"])
                    messages.success(
                        request,
                        f"Assigned group saved for {customer.get_full_name() or customer.username}: {company.name}.",
                    )
                    return redirect("customer_group_settings")
    return render(request, "accounts/group_assignments.html", {"form": form})
