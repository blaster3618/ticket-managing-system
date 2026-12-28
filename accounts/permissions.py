def private_admin_origin(request):
    return request.is_secure() or request.get_host().partition(':')[0].lower() in {'localhost', '127.0.0.1'}


def is_support(user):
    return (
        user.is_authenticated and user.is_active and (user.is_superuser or user.groups.filter(name="Support").exists())
    )
