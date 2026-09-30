from django import forms
from django.contrib.auth.forms import UserChangeForm, AdminUserCreationForm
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

class PortalUserCreationForm(PortalRoleMixin,AdminUserCreationForm):
    role=forms.ChoiceField(choices=ROLE_CHOICES)
    class Meta(AdminUserCreationForm.Meta):
        model=User


class ProfileForm(forms.ModelForm):
    first_name = forms.CharField(max_length=150, label="First name")
    class Meta:
        model = User
        fields = ["first_name", "last_name", "email", "phone", "position", "department", "time_zone", "font_family", "font_size"]
        labels = {"phone":"Phone number", "position":"Position / job title", "time_zone":"Time zone", "font_family":"Portal font", "font_size":"Text size"}
        widgets = {"phone":forms.TextInput(attrs={"type":"tel", "autocomplete":"tel"})}

    def __init__(self, *args, **kwargs):
        from zoneinfo import available_timezones
        super().__init__(*args, **kwargs)
        self.fields["font_size"].required = False
        self.fields["font_size"].help_text = "Scales text across the portal. Preview before saving."
        self.fields["font_family"].required = False
        self.fields["font_family"].help_text = "Applies to your portal and default writing font."
        self.fields["time_zone"] = forms.ChoiceField(label="Time zone", choices=[(zone, zone.replace("_", " ")) for zone in sorted(available_timezones())], help_text="Dates and times in the portal use this zone. Exports remain in UTC.")

    def clean_font_family(self):
        return self.cleaned_data["font_family"] or self.instance.font_family or "system"

    def clean_font_size(self):
        return self.cleaned_data["font_size"] or self.instance.font_size or 16
