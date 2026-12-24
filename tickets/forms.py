import re

from django import forms
from django.utils.safestring import mark_safe
from accounts.models import Company, Entity, User
from accounts.permissions import is_support
from .models import Category, Component, Ticket

PRIORITY_GUIDE = mark_safe(
    (
        '<span class="priority-guide">'
        '<span><strong>Low:</strong> Minor impact; daily work can continue.</span>'
        '<span><strong>Normal:</strong> Work is affected, but a workaround is available.</span>'
        '<span><strong>High:</strong> Key tasks are blocked; business is seriously affected.</span>'
        '<span><strong>Urgent:</strong> Critical operations have stopped; immediate help is needed.</span>'
        '</span>'
    )
)


class CreatedDateFilterForm(forms.Form):
    date_from = forms.DateField(
        label="Created on or after", required=False, widget=forms.DateInput(attrs={"type": "date"})
    )
    date_to = forms.DateField(
        label="Created on or before", required=False, widget=forms.DateInput(attrs={"type": "date"})
    )

    def clean(self):
        data = super().clean()
        if data.get("date_from") and data.get("date_to") and data["date_from"] > data["date_to"]:
            raise forms.ValidationError("The start date must be on or before the end date.")
        return data


class EmailListField(forms.CharField):
    def __init__(self, **kwargs):
        super().__init__(
            **{
                'label': 'Additional emails',
                'required': False,
                'max_length': 2804,
                'widget': forms.TextInput(attrs={'inputmode': 'email', 'class': 'email-addresses', 'dir': 'ltr'}),
                'help_text': 'Separate addresses with commas or spaces.',
                **kwargs,
            }
        )

    def prepare_value(self, value):
        return ', '.join(value) if isinstance(value, list) else value

    def clean(self, value):
        from django.core.validators import validate_email

        value = super().clean(self.prepare_value(value))
        addresses = list(dict.fromkeys(address.casefold() for address in re.split(r'[,\s]+', value) if address))
        if len(addresses) > 11:
            raise forms.ValidationError('Use one primary email and no more than 10 additional email addresses.')
        for address in addresses:
            validate_email(address)
        return addresses


def clean_case_emails(data):
    addresses = data.get('email', [])
    data['email'] = addresses[0] if addresses else ''
    data['additional_emails'] = list(dict.fromkeys(addresses[1:] + data.get('additional_emails', [])))
    if len(data['additional_emails']) > 10:
        raise forms.ValidationError('Add no more than 10 additional email addresses.')
    return data


def case_group_options(groups):
    """The case form and email review share the same group and company choices."""
    choices = []
    for group in groups.prefetch_related("entities"):
        entities = [
            {"id": item.pk, "name": item.name, "parent": item.is_parent} for item in group.entities.all() if item.active
        ]
        choices.append({"id": group.pk, "name": group.name, "entities": entities})
    return choices, {item["id"] for item in choices}


class TicketForm(forms.Form):
    requester = forms.ModelChoiceField(queryset=User.objects.none(), empty_label="Select a requester")
    company = forms.ModelChoiceField(
        label="Group",
        queryset=Company.objects.none(),
        required=False,
        empty_label="Select a group",
        help_text="Choose the group this case concerns.",
    )
    entity = forms.ModelChoiceField(
        label="Company requiring support",
        queryset=Entity.objects.none(),
        required=False,
        empty_label="Select a group first",
        help_text="The parent company is selected by default.",
    )
    issue_format = forms.ChoiceField(
        choices=[("plain", "Plain text"), ("html", "Formatted")],
        required=False,
        initial="plain",
        widget=forms.HiddenInput,
    )
    requester_name = forms.CharField(label="Requester", max_length=200, required=False)
    email = EmailListField(label='Email')
    additional_emails = EmailListField(widget=forms.HiddenInput)
    phone = forms.CharField(
        label="Contact number", max_length=50, required=False, widget=forms.TextInput(attrs={"type": "tel"})
    )
    position = forms.CharField(max_length=100, required=False)
    department = forms.CharField(max_length=100, required=False)
    subject = forms.CharField(max_length=200)
    category = forms.ModelChoiceField(queryset=Category.objects.filter(active=True), empty_label="Select a category")
    component = forms.ModelChoiceField(
        label="Functional module",
        queryset=Component.objects.none(),
        empty_label="Select a functional module",
        help_text="Select the affected SAP Business One module.",
    )
    issue_date = forms.DateField(
        required=False, widget=forms.DateInput(attrs={"type": "date"}), help_text="Date the issue occurred (optional)."
    )
    requester_priority = forms.ChoiceField(
        label="Priority", choices=Ticket.Priority.choices, initial=Ticket.Priority.NORMAL, help_text=PRIORITY_GUIDE
    )
    scenario = forms.CharField(
        max_length=10000,
        widget=forms.Textarea(attrs={"rows": 4, "data-rich-editor": "issue_format"}),
        help_text="Describe the situation and steps leading to the issue.",
    )
    expected_result = forms.CharField(
        max_length=10000,
        required=False,
        widget=forms.Textarea(attrs={"rows": 4, "data-rich-editor": "issue_format"}),
        help_text="Describe the expected outcome (optional).",
    )
    actual_result = forms.CharField(
        max_length=10000,
        required=False,
        widget=forms.Textarea(attrs={"rows": 4, "data-rich-editor": "issue_format"}),
        help_text="Describe the actual outcome and include any error messages.",
    )

    def __init__(self, *args, actor, requester_id=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["component"].queryset = Component.objects.filter(active=True)
        support = is_support(actor)
        if support:
            self.fields["requester"].queryset = (
                User.objects.filter(is_active=True, is_superuser=False)
                .exclude(groups__name="Support")
                .select_related("company")
                .order_by("first_name", "last_name", "username")
            )
            self.fields["requester"].label_from_instance = lambda user: (
                f"{user.get_full_name() or user.username} ({user.username}) — {user.company or 'No group assigned'}"
            )
            selected = self.data.get("requester") if self.is_bound else requester_id
            requester = (
                self.fields["requester"].queryset.filter(pk=selected).first()
                if str(selected).isdecimal() and len(str(selected)) <= 18
                else None
            )
        else:
            del self.fields["requester"]
            requester = actor
            self.fields["company"].disabled = True
            self.fields[
                "company"
            ].help_text = "Your assigned group is fixed. Contact an administrator if it is missing or incorrect."
            if requester.company_id and requester.company.archived:
                self.fields[
                    "company"
                ].help_text = "Your group is archived. Contact an administrator before opening a new case."
        company = None
        if requester:
            self.fields["company"].queryset = (
                Company.available() if support else requester.support_companies().filter(archived=False)
            )
            selected_company = (
                self.data.get("company", requester.company_id)
                if self.is_bound and not self.fields["company"].disabled
                else requester.company_id
            )
            if str(selected_company).isdecimal() and len(str(selected_company)) <= 18:
                company = self.fields["company"].queryset.filter(pk=selected_company).first()
            self.initial["company"] = company
        self.selected_company = company
        if company:
            self.fields["entity"].queryset = company.entities.filter(active=True)
            self.fields["entity"].empty_label = None
            self.initial["entity"] = company.entities.get(is_parent=True).pk
        self.show_entity = True

    def clean(self):
        from .rich_text import clean_description

        data = clean_case_emails(super().clean())
        if "company" not in self.errors:
            if not data.get("company") and "company" not in self.data:
                data["company"] = self.selected_company
            if not data.get("company"):
                self.add_error("company", "Select an available group.")
        data["issue_format"] = data.get("issue_format") or "plain"
        for field in ["scenario", "expected_result", "actual_result"]:
            if field in data:
                try:
                    data[field] = clean_description(data[field], data["issue_format"], required=field == "scenario")
                except forms.ValidationError as error:
                    self.add_error(field, error)
        return data


class ComponentForm(forms.ModelForm):
    class Meta:
        model = Component
        fields = ["name", "active"]


class CategoryForm(forms.ModelForm):
    class Meta:
        model = Category
        fields = ["name", "active"]


class VersionedForm(forms.Form):
    def __init__(self, *args, **kwargs):
        kwargs.setdefault("auto_id", f"{type(self).__name__.lower()}_%s")
        super().__init__(*args, **kwargs)

    expected_version = forms.IntegerField(min_value=1, widget=forms.HiddenInput)


class CaseDetailsForm(VersionedForm):
    requester_name = forms.CharField(label="Requester", max_length=301)
    company_name = forms.CharField(label="Group", max_length=200)
    email = EmailListField(label='Email')
    additional_emails = EmailListField(widget=forms.HiddenInput)
    phone = forms.CharField(
        label="Contact number", max_length=50, required=False, widget=forms.TextInput(attrs={"type": "tel"})
    )
    position = forms.CharField(max_length=100, required=False)
    department = forms.CharField(max_length=100, required=False)
    issue_date = forms.DateField(required=False, widget=forms.DateInput(attrs={"type": "date"}))

    def clean(self):
        return clean_case_emails(super().clean())


class ClassificationForm(VersionedForm):
    category = forms.ModelChoiceField(queryset=Category.objects.filter(active=True), empty_label="Select a category")
    component = forms.ModelChoiceField(
        label="Functional module", queryset=Component.objects.none(), empty_label="Select a functional module"
    )

    def __init__(self, *args, ticket, **kwargs):
        from django.db.models import Q

        super().__init__(*args, **kwargs)
        self.fields["category"].queryset = Category.objects.filter(Q(active=True) | Q(pk=ticket.category_id))
        self.fields["component"].queryset = Component.objects.filter(Q(active=True) | Q(pk=ticket.component_id))


class PriorityOverrideForm(VersionedForm):
    priority_or_none = forms.ChoiceField(
        label="Internal priority",
        required=False,
        choices=[("", "Use requester priority")] + list(Ticket.Priority.choices),
        help_text=PRIORITY_GUIDE,
    )
    reason = forms.CharField(label="Internal reason", max_length=10000, widget=forms.Textarea(attrs={"rows": 3}))

    def clean_priority_or_none(self):
        return self.cleaned_data["priority_or_none"] or None


class HandoverForm(VersionedForm):
    new_owner = forms.ModelChoiceField(
        label="Hand over to", queryset=User.objects.none(), empty_label="Select a support team member"
    )
    note = forms.CharField(
        label="Internal handover note",
        max_length=10000,
        widget=forms.Textarea(attrs={"rows": 3}),
        help_text="Record work done and the next steps.",
    )

    def __init__(self, *args, **kwargs):
        from django.db.models import Q

        super().__init__(*args, **kwargs)
        self.fields["new_owner"].queryset = (
            User.objects.filter(is_active=True)
            .filter(Q(is_superuser=True) | Q(groups__name="Support"))
            .distinct()
            .order_by("username")
        )
        self.fields["new_owner"].label_from_instance = lambda user: user.get_full_name() or user.username


class MessageForm(forms.Form):
    next_status = forms.ChoiceField(
        label="Status after reply",
        required=False,
        initial="",
        choices=[("", ""), ("pending_customer", "Request customer response"), ("solution_given", "Propose a solution")],
    )
    body_format = forms.ChoiceField(
        choices=[("plain", "Plain text"), ("html", "Formatted")],
        required=False,
        initial="plain",
        widget=forms.HiddenInput,
    )
    body = forms.CharField(
        label="Message",
        max_length=10000,
        widget=forms.Textarea(attrs={"rows": 4, "placeholder": "Write a message…", "data-rich-editor": "body_format"}),
    )
    visibility = forms.ChoiceField(
        choices=[("public", "Public reply"), ("internal", "Internal note")], widget=forms.HiddenInput
    )

    def __init__(self, *args, require_status=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["next_status"].required = require_status

    def clean(self):
        from .rich_text import clean_description

        data = super().clean()
        data["body_format"] = data.get("body_format") or "plain"
        if "body" in data:
            try:
                data["body"] = clean_description(data["body"], data["body_format"], required=True)
            except forms.ValidationError as error:
                self.add_error("body", error)
        return data


class TransitionForm(VersionedForm):
    target_status = forms.ChoiceField(label="Action", choices=[])
    reason = forms.CharField(
        label="Explanation or next steps", max_length=10000, required=False, widget=forms.Textarea(attrs={"rows": 3})
    )

    def __init__(self, *args, ticket, support, **kwargs):
        super().__init__(*args, **kwargs)
        if ticket.is_finished:
            choices = []
        elif ticket.status == "solution_given":
            choices = [("closed", "Confirm resolution"), ("not_solved", "Issue not resolved")]
        elif support:
            choices = [("pending_customer", "Request customer response")]
            if ticket.status != "pending_support":
                choices.append(("pending_support", "Return to support"))
            if ticket.status == "pending_support":
                choices.append(("solution_given", "Propose a solution"))
        else:
            choices = []
        self.fields["target_status"].choices = choices


class DuplicateForm(VersionedForm):
    original_id = forms.IntegerField(label="Original case number (numeric part)", min_value=1)
    reason = forms.CharField(
        label="Closing explanation (visible to customer)", max_length=10000, widget=forms.Textarea(attrs={"rows": 3})
    )


class UploadPolicyForm(VersionedForm):
    from .upload_policies import TYPES

    allowed_types = forms.MultipleChoiceField(
        label="Allowed file types", choices=TYPES, widget=forms.CheckboxSelectMultiple
    )
    max_file_mb = forms.IntegerField(label="Maximum file size (MB)", min_value=1, max_value=100)
    max_files = forms.IntegerField(label="Maximum files per submission", min_value=1, max_value=20)
    max_batch_mb = forms.IntegerField(label="Maximum total upload size per submission (MB)", min_value=1, max_value=500)
    max_case_mb = forms.IntegerField(
        label="Total storage per case (MB)",
        min_value=0,
        max_value=10240,
        help_text="Enter 0 for unlimited storage per case. Existing files are retained.",
    )

    def clean(self):
        data = super().clean()
        file_size = data.get("max_file_mb", 0)
        if data.get("max_batch_mb", file_size) < file_size:
            self.add_error("max_batch_mb", "The submission limit must be at least the per-file limit.")
        if data.get("max_case_mb", 0) and data["max_case_mb"] < file_size:
            self.add_error("max_case_mb", "The case quota must be at least the per-file limit.")
        return data


class CaseUploadPolicyForm(UploadPolicyForm):
    reason = forms.CharField(
        label="Internal reason", max_length=500, required=False, widget=forms.Textarea(attrs={"rows": 2})
    )

    def clean(self):
        data = super().clean()
        if self.data.get("policy_action") != "reset" and not data.get("reason"):
            self.add_error("reason", "Record why this case needs different upload limits.")
        return data
