from django.forms import BaseInlineFormSet
from django.contrib import admin
from django.contrib.admin.utils import unquote
from django.contrib.auth.admin import UserAdmin
from .models import Company, Entity, User
from django.db import IntegrityError, transaction
from django.db.models import Count, OuterRef, Subquery
from django.db.models.functions import Coalesce
from .workflow import set_user_active
from .forms import CompanyAdminForm, PortalAdminPasswordChangeForm, PortalUserChangeForm, PortalUserCreationForm
from django.shortcuts import get_object_or_404, redirect
from django.template.response import TemplateResponse
from django.urls import path, reverse
from django.utils.html import format_html
from django.core.exceptions import PermissionDenied, ValidationError

# The product reserves all account/role administration for administrators.
admin.site.has_permission = lambda request: request.user.is_active and request.user.is_superuser


@admin.register(User)
class PortalUserAdmin(UserAdmin):
    change_password_form = PortalAdminPasswordChangeForm
    form = PortalUserChangeForm
    add_form = PortalUserCreationForm
    fieldsets = (
        (None, {"fields": ("username", "password")}),
        (
            "Profile",
            {
                "fields": (
                    "first_name",
                    "last_name",
                    "email",
                    "company",
                    "phone",
                    "position",
                    "department",
                    "photo_upload",
                    "remove_photo",
                    "company_photo_preview",
                )
            },
        ),
        ("Access", {"fields": ("role", "is_active", "must_change_password", "user_permissions")}),
        ("Dates", {"fields": ("last_login", "date_joined")}),
    )
    list_display = ("username", "first_name", "last_name", "company", "role_label", "is_active")
    list_filter = ("is_active", "company")
    add_fieldsets = (
        (
            None,
            {
                "fields": (
                    "username",
                    "first_name",
                    "last_name",
                    "company",
                    "email",
                    "phone",
                    "position",
                    "department",
                    "photo_upload",
                    "remove_photo",
                    "company_photo_preview",
                ),
                "description": (
                    "Username, first name, group and email are required. "
                    "A password is generated and shown once after saving. "
                    "Login details are also queued for email."
                ),
            },
        ),
        ("Account role", {"fields": ("role",), "classes": ("collapse",)}),
    )
    readonly_fields = ("company_photo_preview",)

    def get_readonly_fields(self, request, obj=None):
        fields = super().get_readonly_fields(request, obj)
        # Administrators change their own email through the verified profile flow.
        return (*fields, "email") if obj and obj.pk == request.user.pk else fields

    class Media:
        js = ("company-photo-admin.js",)
        css = {"all": ("company-photos.css",)}

    @admin.display(description="Group photo")
    def company_photo_preview(self, obj):
        company = obj.company if obj and obj.company_id else None
        photo_url = reverse("company_photo", args=[company.pk]) if company and company.photo else ""
        return format_html(
            '<div id="company-photo-preview" data-photo-url="{}" data-company-url="{}">'
            '<img class="company-photo-preview" alt="Selected group photo" {} {}>'
            '<p class="company-photo-status">{}</p>'
            '<p>Upload or change the shared photo directly above, or use the group edit/plus icon.</p>'
            '</div>',
            reverse("company_photo", args=[0]),
            reverse("admin:accounts_company_change", args=[0]),
            format_html('src="{}"', photo_url) if photo_url else "",
            "" if photo_url else "hidden",
            "" if photo_url else "Select a group with a photo, or upload one above.",
        )

    def save_related(self, request, form, formsets, change):
        super().save_related(request, form, formsets, change)
        if not change:
            from mail_integration.services import queue_welcome

            queue_welcome(form.instance, form.instance.initial_password)

    def response_add(self, request, obj, post_url_continue=None):
        response = TemplateResponse(
            request,
            "admin/accounts/initial_password.html",
            {
                **self.admin_site.each_context(request),
                "title": "Account created",
                "account": obj,
                "initial_password": obj.initial_password,
            },
        )
        response["Cache-Control"] = "no-store, private"
        return response

    @transaction.atomic
    def user_change_password(self, request, id, form_url=""):
        if self.get_object(request, unquote(id)) == request.user:
            return redirect("password_change")
        if request.method == 'POST':
            ids = {request.user.pk}
            if str(id).isdigit():
                ids.add(int(id))
            users = {user.pk: user for user in User.objects.select_for_update().filter(pk__in=ids).order_by('pk')}
            actor = users.get(request.user.pk)
            if not actor or not actor.is_active or not actor.is_superuser:
                raise PermissionDenied
        response = super().user_change_password(request, id, form_url)
        if request.method == "POST" and response.status_code == 302:
            User.objects.filter(pk=id).update(must_change_password=True)
        return response

    @transaction.atomic
    def _changeform_view(self, request, object_id, form_url, extra_context):
        if request.method == 'POST':
            from .account_identity import lock_identity

            ids = {request.user.pk}
            if object_id and str(object_id).isdigit():
                ids.add(int(object_id))
            users = {
                user.pk: user for user in User.objects.select_for_update(no_key=True).filter(pk__in=ids).order_by('pk')
            }
            actor = users.get(request.user.pk)
            if not actor or not actor.is_active or not actor.is_superuser:
                raise PermissionDenied
            lock_identity(
                username=User.normalize_username(request.POST.get('username', '').strip()),
                email=request.POST.get('email', '').strip(),
            )
        try:
            with transaction.atomic():
                return super()._changeform_view(request, object_id, form_url, extra_context)
        except (IntegrityError, ValidationError) as error:
            from .account_identity import identity_conflict

            conflict = error if isinstance(error, ValidationError) else identity_conflict(error)
            if conflict is None:
                raise
            request.identity_conflict = conflict
            return super()._changeform_view(request, object_id, form_url, extra_context)

    def get_form(self, request, obj=None, **kwargs):
        form_class = super().get_form(request, obj, **kwargs)
        conflict = getattr(request, 'identity_conflict', None)
        if conflict is None:
            return form_class

        class ConflictForm(form_class):
            def clean(self):
                cleaned = super().clean()
                self.add_error(None, conflict)
                return cleaned

        return ConflictForm

    @transaction.atomic
    def save_model(self, request, obj, form, change):
        from .account_identity import cancel_identity_mail, lock_identity, validate_identity, sync_email_contacts
        from mail_integration.models import EmailProof
        from mail_integration.services import queue_verification, queue_email_alert

        before = None
        if change:
            before = set_user_active(request.user, obj.pk, obj.is_active)
        elif not User.objects.filter(pk=request.user.pk, is_active=True, is_superuser=True).exists():
            raise PermissionDenied
        if obj.company_id and (not before or obj.company_id != before.company_id):
            if not Company.available().select_for_update().filter(pk=obj.company_id).exists():
                raise ValidationError({"company": "This group is no longer available. Select another group."})
        lock_identity(username=obj.username, email=obj.email)
        validate_identity('username', obj.username, obj.pk)
        validate_identity('email', obj.email, obj.pk)
        email_changed = before and before.email.casefold() != obj.email.casefold()
        if email_changed:
            obj.pending_email, obj.email_change_token = '', None
            # Synchronize before a username change can strengthen the user row lock.
            sync_email_contacts(obj, before.email)
        super().save_model(request, obj, form, change)
        if email_changed:
            EmailProof.objects.filter(user=obj).delete()
            cancel_identity_mail(obj)
            queue_verification(obj)
            queue_email_alert(obj, before.email)

    def has_delete_permission(self, request, obj=None):
        return request.user.is_active and request.user.is_superuser and (obj is None or obj.pk != request.user.pk)

    def get_deleted_objects(self, objs, request):
        deleted, counts, lacking, protected = super().get_deleted_objects(objs, request)
        if any(obj.pk == request.user.pk for obj in objs):
            lacking.add("your signed-in account")
        if protected:
            protected.insert(
                0,
                (
                    "Case and audit history must be preserved. "
                    "Clear Active on the user profile to disable this account and release its active cases."
                ),
            )
        return deleted, counts, lacking, protected


class CompanyRows(BaseInlineFormSet):
    def add_fields(self, form, index):
        super().add_fields(form, index)
        if form.instance.is_parent:
            form.fields['active'].disabled = True
            if 'DELETE' in form.fields:
                form.fields['DELETE'].disabled = True

    def clean(self):
        super().clean()
        names = set() if self.instance.pk else {self.instance.name.strip().upper()}
        for form in self.forms:
            data = form.cleaned_data
            if data.get('DELETE') or not data.get('name'):
                continue
            key = data['name'].strip().upper()
            if key in names:
                form.add_error('name', 'Company names must be unique within this group, including the parent company.')
            names.add(key)


class EntityInline(admin.TabularInline):
    verbose_name_plural = "Companies"
    formset = CompanyRows
    readonly_fields = ('is_parent',)
    ordering = ('-is_parent', 'name')
    model = Entity
    fields = ("name", "is_parent", "active")
    extra = 1


class GroupActiveFilter(admin.SimpleListFilter):
    title = "active"
    # Keep existing group filter URLs while presenting the same choices as Users.
    parameter_name = "archived__exact"

    def lookups(self, request, model_admin):
        return (("0", "Yes"), ("1", "No"))

    def queryset(self, request, queryset):
        if self.value() in ("0", "1"):
            return queryset.filter(archived=self.value() == "1")
        return queryset


@admin.register(Company)
class CompanyAdmin(admin.ModelAdmin):
    form = CompanyAdminForm
    search_fields = ["name"]
    list_display = ("name", "company_count", "user_count", "group_action", "is_active")
    list_filter = (GroupActiveFilter,)
    actions = ("archive_groups", "restore_groups")
    readonly_fields = ("is_active", "group_action", "photo_preview")
    inlines = (EntityInline,)

    def get_queryset(self, request):
        # PostgreSQL needs an ungrouped outer query to lock rows for archive and restore.
        def group_total(model):
            totals = (
                model.objects.filter(company_id=OuterRef("pk"))
                .order_by()
                .values("company_id")
                .annotate(total=Count("pk"))
                .values("total")
            )
            return Coalesce(Subquery(totals), 0)

        return (
            super()
            .get_queryset(request)
            .annotate(
                _company_count=group_total(Entity),
                _user_count=group_total(User),
            )
        )

    @admin.display(description="Total companies", ordering="_company_count")
    def company_count(self, obj):
        return obj._company_count

    @admin.display(description="Total users", ordering="_user_count")
    def user_count(self, obj):
        url = reverse("admin:accounts_user_changelist", query={"company__id__exact": obj.pk})
        return format_html('<a href="{0}" aria-label="Users in {1} ({2})">{2}</a>', url, obj.name, obj._user_count)

    def get_fields(self, request, obj=None):
        status = [("is_active", "group_action")] if obj else []
        return ["name", *status, "photo_upload", "remove_photo", "photo_preview"]

    @admin.display(boolean=True, description="Active", ordering="-archived")
    def is_active(self, obj):
        return not obj.archived

    @admin.display(description="Action")
    def group_action(self, obj):
        return format_html(
            '<a href="{}">{}</a>',
            reverse("admin:accounts_company_status", args=[obj.pk]),
            "Restore group" if obj.archived else "Archive group",
        )

    def get_urls(self):
        return [
            path("<int:pk>/status/", self.admin_site.admin_view(self.status_view), name="accounts_company_status"),
        ] + super().get_urls()

    def status_view(self, request, pk):
        group = get_object_or_404(Company.objects.defer("photo"), pk=pk)
        if not self.has_change_permission(request, group):
            raise PermissionDenied
        return self.status_confirmation(request, [group], not group.archived)

    def status_confirmation(self, request, groups, archive):
        verb = "Archive" if archive else "Restore"
        return TemplateResponse(
            request,
            "admin/accounts/company/status.html",
            {
                **self.admin_site.each_context(request),
                "opts": self.opts,
                "groups": groups,
                "title": f"{verb} group" if len(groups) == 1 else f"{verb} groups",
                "archive": archive,
            },
        )

    @admin.action(description="Archive selected groups", permissions=["change"])
    def archive_groups(self, request, queryset):
        return self.set_archived(request, queryset, True)

    @admin.action(description="Restore selected groups", permissions=["change"])
    def restore_groups(self, request, queryset):
        return self.set_archived(request, queryset, False)

    def set_archived(self, request, queryset, archive):
        from .audit import record

        groups = queryset.filter(archived=not archive).order_by("pk").defer("photo")
        if not request.POST.get("confirm"):
            return self.status_confirmation(request, groups, archive)
        self.lock_admin(request)
        groups = list(groups.select_for_update())
        Company.objects.filter(pk__in=[group.pk for group in groups]).update(archived=archive)
        verb = "archived" if archive else "restored"
        for group in groups:
            self.log_change(request, group, f"Group {verb}.")
            record(
                f"company_{verb}",
                actor=request.user,
                target_type="company",
                target_id=group.pk,
                details={"name": group.name},
            )
        label = "group" if len(groups) == 1 else "groups"
        self.message_user(request, f"{len(groups)} {label} {verb}.")

    @transaction.atomic
    def response_action(self, request, queryset):
        # Bulk deletion and status changes must include their checks and logs in one transaction.
        return super().response_action(request, queryset)

    def get_deleted_objects(self, objs, request):
        ids = [obj.pk for obj in objs]
        if request.method == "POST":
            self.lock_admin(request)
            list(Company.objects.select_for_update().filter(pk__in=ids).order_by("pk").values_list("pk", flat=True))
        deleted, counts, lacking, protected = super().get_deleted_objects(objs, request)
        if User.objects.filter(allowed_companies__in=ids).exists():
            protected.append("An existing account has a saved group permission.")
        if protected:
            protected.insert(0, "Archive the group to keep its linked accounts, permissions and case history.")
        return deleted, counts, lacking, protected

    def lock_admin(self, request):
        if not User.objects.select_for_update().filter(pk=request.user.pk, is_active=True, is_superuser=True).exists():
            raise PermissionDenied

    @transaction.atomic
    def _changeform_view(self, request, object_id, form_url, extra_context):
        if request.method == "POST":
            self.lock_admin(request)
            if object_id and str(object_id).isdigit():
                list(Company.objects.select_for_update().filter(pk=object_id))
        return super()._changeform_view(request, object_id, form_url, extra_context)

    class Media:
        css = {"all": ("company-photos.css",)}

    @admin.display(description="Current group photo")
    def photo_preview(self, obj):
        if not obj or not obj.photo:
            return "No group photo uploaded."
        return format_html(
            '<img class="company-photo-preview" src="{}" alt="{}">', reverse("company_photo", args=[obj.pk]), obj.name
        )
