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
