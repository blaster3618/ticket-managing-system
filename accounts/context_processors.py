from .permissions import is_support

def portal_role(request):
    navigation = [("all","All cases"),("mine","My cases"),("unassigned","Unassigned"),("needs_response","Pending Support"),("waiting","Pending Customer"),("solution_given","Solution Given"),("completed","Closed"),("archived","Archived")] if is_support(request.user) else [("all","Organisation tickets"),("active","Active"),("completed","Closed")]
    captions = {"solution_given":"Cases awaiting solution confirmation","archived":"Read or restore archived cases","all":"Browse all support requests" if is_support(request.user) else "Browse organisation requests; open your own cases", "mine":"Cases assigned to you", "active":"Track requests still in progress", "unassigned":"Cases waiting for an owner", "needs_response":"Requests awaiting a support reply", "waiting":"Cases waiting for more information", "completed":"Review finished cases"}
    navigation_items = [{"value":value,"label":label,"caption":captions[value]} for value,label in navigation]
    route = request.resolver_match.url_name if request.resolver_match else ""
    settings_routes = {"case_policy_settings","email_settings", "review_email", "retry_email","upload_policy_settings","profile_settings","portal_settings", "component_settings", "component_edit", "component_remove", "category_settings", "category_edit", "category_remove", "reports", "password_change"}
    labels = {"case_policy_settings":"Case lifecycle","email_settings":"Email", "review_email":"Review email", "retry_email":"Email","upload_policy_settings":"Upload & Storage Policies","profile_settings":"Profile","category_settings":"Categories", "category_edit":"Modify category", "category_remove":"Categories", "portal_settings":"Settings", "component_settings":"Functional Modules", "component_edit":"Modify functional module", "component_remove":"Functional Modules", "reports":"Reporting exports", "password_change":"Change password", "ticket_create":"New ticket"}
    current = labels.get(route, "Support queue" if is_support(request.user) else "My tickets")
    if route == "home":current = dict(navigation).get(request.GET.get("queue", "all"), navigation[0][1])
    if request.resolver_match and "ticket_id" in request.resolver_match.kwargs:
        current = f"TKT-{request.resolver_match.kwargs['ticket_id']:06d}"
    return {"breadcrumb_current":current,"breadcrumb_settings":route in settings_routes,"settings_current":route == "portal_settings","navigation_queues":navigation,"navigation_items":navigation_items,"support": is_support(request.user), "can_report": is_support(request.user) and request.user.has_perm("tickets.export_reports")}
