from .permissions import is_support
from .portal_logo import has_portal_logo
from .software_updates import available_version
from mail_integration.configuration import settings


def portal_role(request):
    verification_pending = False
    if request.user.is_authenticated and request.user.is_active and settings.PORTAL_MAIL_ENABLED:
        from mail_integration.services import verified

        verification_pending = bool(request.user.email and not verified(request.user))
    navigation = (
        [
            ("all", "All cases"),
            ("mine", "My cases"),
            ("unassigned", "Unassigned"),
            ("waiting", "Waiting"),
            ("solution_given", "Solution proposed"),
            ("completed", "Closed"),
            ("archived", "Archived"),
        ]
        if is_support(request.user)
        else [("all", "Organisation cases"), ("active", "Active"), ("waiting", "Waiting"), ("completed", "Closed")]
    )
    waiting_queues = [("needs_response", "Awaiting support"), ("pending_customer", "Awaiting customer")]
    captions = {
        "solution_given": "Cases awaiting solution confirmation",
        "archived": "Read or restore archived cases",
        "all": "Browse all support cases"
        if is_support(request.user)
        else "Browse organisation cases; open your own cases",
        "mine": "Cases assigned to you",
        "active": "Track active cases",
        "unassigned": "Cases waiting for an owner",
        "needs_response": "Cases awaiting a support response",
        "waiting": "Cases awaiting a response",
        "pending_customer": "Cases awaiting the customer's reply",
        "completed": "Review closed cases",
    }
    navigation_items = [{"value": value, "label": label, "caption": captions[value]} for value, label in navigation]
    for item in navigation_items:
        if item["value"] == "waiting":
            item["children"] = [
                {"value": value, "label": label, "caption": captions[value]} for value, label in waiting_queues
            ]
    route = request.resolver_match.url_name if request.resolver_match else ""
    settings_routes = {
        "portal_logo_settings",
        "software_updates",
        "database_settings",
        "customer_group_settings",
        "activity_log",
        "activity_export",
        "session_policy_settings",
        "case_policy_settings",
        "email_settings",
        "review_email",
        "retry_email",
        "upload_policy_settings",
        "profile_settings",
        "portal_settings",
        "component_settings",
        "component_edit",
        "component_remove",
        "category_settings",
        "category_edit",
        "category_remove",
        "reports",
        "password_change",
    }
    labels = {
        "portal_logo_settings": "Default portal logo",
        "software_updates": "Software updates",
        "database_settings": "Database and backups",
        "customer_group_settings": "Customer groups",
        "activity_log": "Activity log",
        "activity_export": "Activity log",
        "session_policy_settings": "Session timeout",
        "case_policy_settings": "Case lifecycle",
        "email_settings": "Email",
        "review_email": "Review email",
        "retry_email": "Email",
        "upload_policy_settings": "Upload and storage policies",
        "profile_settings": "Profile",
        "category_settings": "Categories",
        "category_edit": "Edit category",
        "category_remove": "Categories",
        "portal_settings": "Settings",
        "component_settings": "Functional modules",
        "component_edit": "Edit functional module",
        "component_remove": "Functional modules",
        "reports": "Data exports",
        "password_change": "Change password",
        "ticket_create": "New case",
    }
    current = labels.get(route, "Support queue" if is_support(request.user) else "My cases")
    if route == "home":
        current = dict(navigation + waiting_queues).get(request.GET.get("queue", "all"), navigation[0][1])
    if request.resolver_match and "ticket_id" in request.resolver_match.kwargs:
        current = f"TKT-{request.resolver_match.kwargs['ticket_id']:05d}"
    admin = request.user.is_active and request.user.is_superuser
    return {
        "software_update_available": available_version() if admin else "",
        "has_portal_logo": has_portal_logo,
        "verification_pending": verification_pending,
        "session_idle_seconds": getattr(request, "session_idle_seconds", settings.SESSION_COOKIE_AGE),
        "breadcrumb_current": current,
        "breadcrumb_settings": route in settings_routes,
        "settings_current": route == "portal_settings",
        "navigation_queues": navigation,
        "navigation_items": navigation_items,
        "support": is_support(request.user),
        "can_report": is_support(request.user) and request.user.has_perm("tickets.export_reports"),
    }
