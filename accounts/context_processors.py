from .permissions import is_support

def portal_role(request):
    navigation = [("all","All cases"),("mine","My cases"),("unassigned","Unassigned"),("needs_response","Needs Response"),("waiting","Waiting"),("completed","Completed")] if is_support(request.user) else [("all","My tickets"),("active","Active"),("completed","Completed")]
    route = request.resolver_match.url_name if request.resolver_match else ""
    settings_routes = {"portal_settings", "component_settings", "component_edit", "component_remove", "reports", "password_change"}
    labels = {"portal_settings":"Settings", "component_settings":"Components Configuration", "component_edit":"Modify component", "component_remove":"Components Configuration", "reports":"Reporting exports", "password_change":"Change password", "ticket_create":"New ticket"}
    current = labels.get(route, "Support queue" if is_support(request.user) else "My tickets")
    if route == "home":current = dict(navigation).get(request.GET.get("queue", "all"), navigation[0][1])
    if request.resolver_match and "ticket_id" in request.resolver_match.kwargs:
        current = f"TKT-{request.resolver_match.kwargs['ticket_id']:06d}"
    return {"breadcrumb_current":current,"breadcrumb_settings":route in settings_routes,"settings_current":route == "portal_settings","navigation_queues":navigation,"support": is_support(request.user), "can_report": is_support(request.user) and request.user.has_perm("tickets.export_reports")}
