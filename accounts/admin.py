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
    add_fieldsets = ((None, {"fields": ("username", "company", "email"), "description": "A password is generated immediately and shown once after saving. Login details are also queued for email."}), ("Account role", {"fields": ("role",), "classes": ("collapse",)}))

    def save_related(self, request, form, formsets, change):
        super().save_related(request, form, formsets, change)
        if not change:
            from mail_integration.services import queue_welcome
            queue_welcome(form.instance, form.instance.initial_password)
    def response_add(self, request, obj, post_url_continue=None):
        from django.template.response import TemplateResponse
        response = TemplateResponse(request, "admin/accounts/initial_password.html", {
            **self.admin_site.each_context(request), "title": "Account created",
            "account": obj, "initial_password": obj.initial_password,
        })
        response["Cache-Control"] = "no-store, private"
        return response

    def user_change_password(self, request, id, form_url=""):
        response = super().user_change_password(request, id, form_url)
        if request.method == "POST" and response.status_code == 302:
            User.objects.filter(pk=id).update(must_change_password=True)
        return response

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
