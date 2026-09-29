from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from .models import Company, User
from django.db import transaction
from .workflow import set_user_active
from .forms import PortalUserChangeForm, PortalUserCreationForm

# The product reserves all account/role administration for administrators.
admin.site.has_permission = lambda request: request.user.is_active and request.user.is_superuser

@admin.register(User)
class PortalUserAdmin(UserAdmin):
    form = PortalUserChangeForm
    add_form = PortalUserCreationForm
    fieldsets = ((None,{"fields":("username","password")}), ("Profile",{"fields":("first_name","last_name","email","company")}), ("Access",{"fields":("role","is_active","must_change_password","user_permissions")}), ("Dates",{"fields":("last_login","date_joined")}))
    list_display = ("username","first_name","last_name","role_label","is_active")
    list_filter = ("is_active",)
    add_fieldsets = UserAdmin.add_fieldsets + (("Portal profile", {"fields": ("first_name", "last_name", "company", "role", "must_change_password")}),)
    @transaction.atomic
    def save_model(self, request, obj, form, change):
        if change:
            set_user_active(request.user, obj.pk, obj.is_active)
        super().save_model(request, obj, form, change)

    def has_delete_permission(self, request, obj=None):
        return False

@admin.register(Company)
class CompanyAdmin(admin.ModelAdmin):
    search_fields = ["name"]
