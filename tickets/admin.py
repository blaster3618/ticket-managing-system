from django.contrib import admin
from .models import Category

@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ["name", "active"]
    def has_delete_permission(self, request, obj=None):
        return False
# Ticket, message, event and component changes use audited portal workflows.
