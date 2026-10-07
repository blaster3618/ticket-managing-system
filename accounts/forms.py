from django import forms
from django.contrib.auth.forms import UserChangeForm
from django.contrib.auth.models import Group
from .models import User

ROLE_CHOICES=[("admin","Admin (superuser)"),("staff","Staff"),("customer","Customer")]

class PortalRoleMixin:
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        self.fields["role"].initial=self.instance.role if self.instance.pk else "customer"

    def save(self,commit=True):
        self.instance.is_superuser=self.cleaned_data["role"]=="admin"
        self.instance.is_staff=self.instance.is_superuser
        return super().save(commit=commit)

    def _save_m2m(self):
        super()._save_m2m()
        group,_=Group.objects.get_or_create(name="Support")
        if self.cleaned_data["role"]=="staff":self.instance.groups.add(group)
        else:self.instance.groups.remove(group)

class PortalUserChangeForm(PortalRoleMixin,UserChangeForm):
    role=forms.ChoiceField(choices=ROLE_CHOICES)
    class Meta(UserChangeForm.Meta):
        model=User

class PortalUserCreationForm(PortalRoleMixin, forms.ModelForm):
    role = forms.ChoiceField(choices=ROLE_CHOICES, initial="customer", required=False)
    email = forms.EmailField()
    class Meta:
        model = User
        fields = ["username", "company", "email"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["company"].required = True

    def clean_role(self):
        return self.cleaned_data["role"] or "customer"

    def clean_email(self):
        email = self.cleaned_data["email"].strip()
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError("An account already uses this email address.")
        return email

    def save(self, commit=True):
        from django.utils.crypto import get_random_string
        self.instance.initial_password = get_random_string(20)
        self.instance.set_password(self.instance.initial_password)
        self.instance.must_change_password = True
        return super().save(commit=commit)


COMMON_TIME_ZONES = [
    ("Universal", [("UTC", "UTC")]),
    ("Asia", [("Asia/Kuala_Lumpur", "Kuala Lumpur"), ("Asia/Singapore", "Singapore"), ("Asia/Bangkok", "Bangkok"), ("Asia/Jakarta", "Jakarta"), ("Asia/Manila", "Manila"), ("Asia/Hong_Kong", "Hong Kong"), ("Asia/Shanghai", "Shanghai / Beijing"), ("Asia/Tokyo", "Tokyo"), ("Asia/Seoul", "Seoul"), ("Asia/Kolkata", "New Delhi / Mumbai"), ("Asia/Dubai", "Dubai"), ("Asia/Riyadh", "Riyadh")]),
    ("Europe", [("Europe/London", "London"), ("Europe/Paris", "Paris"), ("Europe/Berlin", "Berlin"), ("Europe/Madrid", "Madrid"), ("Europe/Rome", "Rome"), ("Europe/Istanbul", "Istanbul"), ("Europe/Moscow", "Moscow")]),
    ("Africa", [("Africa/Cairo", "Cairo"), ("Africa/Lagos", "Lagos"), ("Africa/Nairobi", "Nairobi"), ("Africa/Johannesburg", "Johannesburg")]),
    ("North America", [("America/New_York", "New York / Eastern"), ("America/Chicago", "Chicago / Central"), ("America/Denver", "Denver / Mountain"), ("America/Los_Angeles", "Los Angeles / Pacific"), ("America/Toronto", "Toronto"), ("America/Vancouver", "Vancouver"), ("America/Mexico_City", "Mexico City")]),
    ("South America", [("America/Sao_Paulo", "São Paulo"), ("America/Argentina/Buenos_Aires", "Buenos Aires"), ("America/Bogota", "Bogotá")]),
    ("Oceania / Pacific", [("Australia/Sydney", "Sydney"), ("Australia/Melbourne", "Melbourne"), ("Australia/Brisbane", "Brisbane"), ("Australia/Perth", "Perth"), ("Pacific/Auckland", "Auckland"), ("Pacific/Honolulu", "Honolulu")]),
]

class ProfileForm(forms.ModelForm):
    first_name = forms.CharField(max_length=150, label="First name")
    class Meta:
        model = User
        fields = ["first_name", "last_name", "email", "phone", "position", "department", "time_zone", "font_family", "font_size"]
        labels = {"phone":"Phone number", "position":"Position / job title", "time_zone":"Time zone", "font_family":"Portal font", "font_size":"Text size"}
        widgets = {"phone":forms.TextInput(attrs={"type":"tel", "autocomplete":"tel"})}

    def __init__(self, *args, **kwargs):
        from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
        super().__init__(*args, **kwargs)
        self.fields["font_size"].required = False
        self.fields["font_size"].help_text = "Scales text across the portal. Preview before saving."
        self.fields["font_family"].required = False
        self.fields["font_family"].help_text = "Applies to your portal and default writing font."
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
        self.fields["time_zone"] = forms.ChoiceField(label="Time zone / region", choices=choices, help_text="Major cities grouped by region. Daylight saving adjusts automatically. Exports remain in UTC.")

    def clean_font_family(self):
        return self.cleaned_data["font_family"] or self.instance.font_family or "system"

    def clean_font_size(self):
        return self.cleaned_data["font_size"] or self.instance.font_size or 16
