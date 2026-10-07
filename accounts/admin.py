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
    add_fieldsets = UserAdmin.add_fieldsets + (("Portal profile", {"fields": ("first_name", "last_name", "email", "company", "role", "must_change_password")}),)
    @transaction.atomic
    def save_model(self, request, obj, form, change):
        if change:
            set_user_active(request.user, obj.pk, obj.is_active)
        super().save_model(request, obj, form, change)

    def has_delete_permission(self, request, obj=None):
        return request.user.is_active and request.user.is_superuser and (obj is None or obj.pk != request.user.pk)

    def get_deleted_objects(self, objs, request):
        deleted, counts, lacking, protected = super().get_deleted_objects(objs, request)
        if any(obj.pk == request.user.pk for obj in objs):
            lacking.add("your signed-in account")
        if protected:
            protected.insert(0, "Ticket and audit history must be preserved. Clear Active on the user profile to disable this account and release its active cases.")
        return deleted, counts, lacking, protected

@admin.register(Company)
class CompanyAdmin(admin.ModelAdmin):
    search_fields = ["name"]
