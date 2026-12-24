from django import forms
from django.contrib.auth.forms import AdminPasswordChangeForm, PasswordChangeForm, UserChangeForm
from django.contrib.auth.models import Group
from django.db import transaction
from django.db.models import Q
from .company_photos import CompanyPhotoForm, clean_company_photo
from .models import User

ROLE_CHOICES = [("admin", "Admin (superuser)"), ("staff", "Staff"), ("customer", "Customer")]


class CompanyAdminForm(CompanyPhotoForm):
    pass


class PasswordIdentitySaveMixin:
    @transaction.atomic
    def save(self, commit=True):
        from .account_identity import cancel_identity_mail

        if not commit:
            return super().save(commit=False)
        current = User.objects.select_for_update().get(pk=self.user.pk)
        if (
            current.password != self.user.password
            or current.email.casefold() != self.user.email.casefold()
            or current.is_active != self.user.is_active
        ):
            raise forms.ValidationError('Your account changed. Reload this page before changing the password.')
        self.user = current
        user = super().save(commit=False)
        user.pending_email, user.email_change_token = '', None
        user.save(update_fields=['password', 'pending_email', 'email_change_token'])
        cancel_identity_mail(user, kinds=('reset', 'email_change'))
        return user


class PortalPasswordChangeForm(PasswordIdentitySaveMixin, PasswordChangeForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["old_password"].label = "Current password"


class PortalAdminPasswordChangeForm(PasswordIdentitySaveMixin, AdminPasswordChangeForm):
    pass


class PortalRoleMixin(forms.ModelForm):
    photo_upload = forms.FileField(
        label="Group photo",
        required=False,
        widget=forms.FileInput(attrs={"accept": "image/png,image/jpeg,image/webp"}),
        help_text=(
            "Optional. PNG, JPEG or WebP, up to 5 MB. Replaces the top-left logo on the user page for this group."
        ),
    )
    remove_photo = forms.BooleanField(
        label="Remove current photo",
        required=False,
        help_text="Revert this group to the default top-left logo.",
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["role"].initial = self.instance.role if self.instance.pk else "customer"
        # Existing assignments must remain editable when their group is archived.
        field = self.fields["company"]
        field.queryset = field.queryset.filter(Q(archived=False) | Q(pk=self.instance.company_id))
        field.label_from_instance = lambda group: f"{group.name} (archived)" if group.archived else group.name

    def clean_photo_upload(self):
        return clean_company_photo(self.cleaned_data.get("photo_upload"))

    def clean_username(self):
        from .account_identity import validate_identity

        return validate_identity('username', User.normalize_username(self.cleaned_data['username']), self.instance.pk)

    def clean_email(self):
        from .account_identity import validate_identity

        return validate_identity('email', self.cleaned_data['email'].strip().casefold(), self.instance.pk)

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("role") == "customer" and not cleaned.get("company"):
            self.add_error("company", "Assign this customer to a group.")
        if cleaned.get("photo_upload") and cleaned.get("remove_photo"):
            raise forms.ValidationError("Upload a replacement photo or remove the current photo, not both.")
        if (cleaned.get("photo_upload") or cleaned.get("remove_photo")) and not (
            cleaned.get("company") or getattr(self.instance, "company_id", None)
        ):
            self.add_error("company", "Select a group before changing its photo.")
        return cleaned

    def save(self, commit=True):
        self.instance.is_superuser = self.cleaned_data["role"] == "admin"
        self.instance.is_staff = self.instance.is_superuser
        return super().save(commit=commit)

    def _save_m2m(self):
        super()._save_m2m()
        group, _ = Group.objects.get_or_create(name="Support")
        if self.cleaned_data["role"] == "staff":
            self.instance.groups.add(group)
        else:
            self.instance.groups.remove(group)
        company = self.cleaned_data.get("company") or self.instance.company
        if company:
            if self.cleaned_data.get("remove_photo"):
                company.photo = b""
                company.save(update_fields=["photo"])
            elif self.cleaned_data.get("photo_upload"):
                company.photo = self.cleaned_data["photo_upload"]
                company.save(update_fields=["photo"])


class PortalUserChangeForm(PortalRoleMixin, UserChangeForm):
    role = forms.ChoiceField(choices=ROLE_CHOICES)

    class Meta(UserChangeForm.Meta):
        model = User
        exclude = ["allowed_companies"]


class PortalUserCreationForm(PortalRoleMixin, forms.ModelForm):
    role = forms.ChoiceField(choices=ROLE_CHOICES, initial="customer", required=False)
    first_name = forms.CharField(
        max_length=150, label="First name", help_text="Required so the customer can open cases."
    )
    email = forms.EmailField()

    class Meta:
        model = User
        fields = ["username", "first_name", "last_name", "company", "email", "phone", "position", "department"]
        labels = {"phone": "Contact number", "position": "Position / job title"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["company"].required = True

    def clean_role(self):
        return self.cleaned_data["role"] or "customer"

    def save(self, commit=True):
        from django.utils.crypto import get_random_string

        self.instance.initial_password = get_random_string(20)
        self.instance.set_password(self.instance.initial_password)
        self.instance.must_change_password = True
        return super().save(commit=commit)


COMMON_TIME_ZONES = [
    ("Universal", [("UTC", "UTC")]),
    (
        "Asia",
        [
            ("Asia/Kuala_Lumpur", "Kuala Lumpur"),
            ("Asia/Singapore", "Singapore"),
            ("Asia/Bangkok", "Bangkok"),
            ("Asia/Jakarta", "Jakarta"),
            ("Asia/Manila", "Manila"),
            ("Asia/Hong_Kong", "Hong Kong"),
            ("Asia/Shanghai", "Shanghai / Beijing"),
            ("Asia/Tokyo", "Tokyo"),
            ("Asia/Seoul", "Seoul"),
            ("Asia/Kolkata", "New Delhi / Mumbai"),
            ("Asia/Dubai", "Dubai"),
            ("Asia/Riyadh", "Riyadh"),
        ],
    ),
    (
        "Europe",
        [
            ("Europe/London", "London"),
            ("Europe/Paris", "Paris"),
            ("Europe/Berlin", "Berlin"),
            ("Europe/Madrid", "Madrid"),
            ("Europe/Rome", "Rome"),
            ("Europe/Istanbul", "Istanbul"),
            ("Europe/Moscow", "Moscow"),
        ],
    ),
    (
        "Africa",
        [
            ("Africa/Cairo", "Cairo"),
            ("Africa/Lagos", "Lagos"),
            ("Africa/Nairobi", "Nairobi"),
            ("Africa/Johannesburg", "Johannesburg"),
        ],
    ),
    (
        "North America",
        [
            ("America/New_York", "New York / Eastern"),
            ("America/Chicago", "Chicago / Central"),
            ("America/Denver", "Denver / Mountain"),
            ("America/Los_Angeles", "Los Angeles / Pacific"),
            ("America/Toronto", "Toronto"),
            ("America/Vancouver", "Vancouver"),
            ("America/Mexico_City", "Mexico City"),
        ],
    ),
    (
        "South America",
        [
            ("America/Sao_Paulo", "São Paulo"),
            ("America/Argentina/Buenos_Aires", "Buenos Aires"),
            ("America/Bogota", "Bogotá"),
        ],
    ),
    (
        "Oceania / Pacific",
        [
            ("Australia/Sydney", "Sydney"),
            ("Australia/Melbourne", "Melbourne"),
            ("Australia/Brisbane", "Brisbane"),
            ("Australia/Perth", "Perth"),
            ("Pacific/Auckland", "Auckland"),
            ("Pacific/Honolulu", "Honolulu"),
        ],
    ),
]


class ProfileForm(forms.ModelForm):
    first_name = forms.CharField(max_length=150, label="First name")
    email = forms.EmailField(
        label='Primary account email',
        help_text=(
            'Confirm the new address to update your primary email and matching case recipients. '
            'We also notify your previous address. Other case contacts stay unchanged.'
        ),
    )
    current_password = forms.CharField(
        required=False,
        strip=False,
        label="Current password",
        widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}),
        help_text="Required only when changing your primary email.",
    )
    field_order = ["username", "first_name", "last_name", "email", "current_password"]

    class Meta:
        model = User
        fields = [
            "username",
            "first_name",
            "last_name",
            "email",
            "phone",
            "position",
            "department",
            "time_zone",
            "font_family",
            "font_size",
        ]
        labels = {
            "phone": "Phone number",
            "position": "Position / job title",
            "time_zone": "Time zone",
            "font_family": "Portal font",
            "font_size": "Text size",
        }
        widgets = {"phone": forms.TextInput(attrs={"type": "tel", "autocomplete": "tel"})}

    def __init__(self, *args, **kwargs):
        from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

        super().__init__(*args, **kwargs)
        self.fields["font_size"].required = False
        self.fields["font_size"].help_text = "Adjusts text size across the portal. Preview changes before saving."
        self.fields["font_family"].required = False
        self.fields["font_family"].help_text = "Sets the portal font and the default font for your messages."
        choices = list(COMMON_TIME_ZONES)
        current = self.instance.time_zone or "Asia/Kuala_Lumpur"
        if current not in {value for _, zones in choices for value, _ in zones}:
            try:
                ZoneInfo(current)
            except (ZoneInfoNotFoundError, ValueError):
                current = "Asia/Kuala_Lumpur"
            else:
                choices.append(("Current saved setting", [(current, current.replace("_", " "))]))
        self.initial["time_zone"] = current
        self.fields["time_zone"] = forms.ChoiceField(
            label="Time zone / region",
            choices=choices,
            help_text=(
                "Choose a city in your time zone. "
                "Daylight saving time adjusts automatically. Exported dates and times remain in UTC."
            ),
        )

    def clean_font_family(self):
        return self.cleaned_data["font_family"] or self.instance.font_family or "system"

    def clean_font_size(self):
        return self.cleaned_data["font_size"] or self.instance.font_size or 16

    def clean_username(self):
        from .account_identity import validate_identity

        return validate_identity('username', User.normalize_username(self.cleaned_data['username']), self.instance.pk)

    def clean_email(self):
        from .account_identity import validate_identity

        return validate_identity('email', self.cleaned_data['email'].strip().casefold(), self.instance.pk)

    def clean(self):
        cleaned = super().clean()
        email_changed = cleaned.get('email', self.instance.email).casefold() != self.instance.email.casefold()
        if email_changed:
            from mail_integration.services import allow_request

            if not allow_request(f'profile-identity:{self.instance.pk}'):
                self.add_error('email', 'Too many email change attempts. Please wait 15 minutes and try again.')
            elif not cleaned.get('current_password') or not self.instance.check_password(cleaned['current_password']):
                self.add_error('current_password', 'Enter your current password to change your email.')
        return cleaned
