from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from .models import Company, User

# The product reserves all account/role administration for administrators.
admin.site.has_permission = lambda request: request.user.is_active and request.user.is_superuser

@admin.register(User)
class PortalUserAdmin(UserAdmin):
    fieldsets = UserAdmin.fieldsets + (("Portal profile", {"fields": ("company", "requester_type", "must_change_password")}),)
    add_fieldsets = UserAdmin.add_fieldsets + (("Portal profile", {"fields": ("first_name", "last_name", "company", "requester_type", "must_change_password")}),)
    def has_delete_permission(self, request, obj=None):
        return False

@admin.register(Company)
class CompanyAdmin(admin.ModelAdmin):
    search_fields = ["name"]
