from .permissions import is_support

def portal_role(request):
    return {"support": is_support(request.user)}
