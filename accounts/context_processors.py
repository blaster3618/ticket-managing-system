from .permissions import is_support

def portal_role(request):
    from tickets.queries import QUEUES
    navigation = QUEUES if is_support(request.user) else [("all","My tickets"),("active","Active"),("completed","Completed")]
    return {"navigation_queues":navigation,"support": is_support(request.user), "can_report": is_support(request.user) and request.user.has_perm("tickets.export_reports")}
