from .permissions import is_support

def portal_role(request):
    navigation = [("all","All cases"),("mine","My cases"),("unassigned","Unassigned"),("needs_response","Needs Response"),("waiting","Waiting"),("completed","Completed")] if is_support(request.user) else [("all","My tickets"),("active","Active"),("completed","Completed")]
    return {"navigation_queues":navigation,"support": is_support(request.user), "can_report": is_support(request.user) and request.user.has_perm("tickets.export_reports")}
