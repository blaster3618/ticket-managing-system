from django.shortcuts import redirect
from django.urls import reverse


class ActivityMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        from .audit import current_actor, record

        actor = request.user if request.user.is_authenticated else None
        token = current_actor.set(actor)
        try:
            response = self.get_response(request)
            match = request.resolver_match
            if actor and match:
                route = match.view_name
                case_id = match.kwargs.get('ticket_id')
                if response.status_code == 403:
                    record(
                        'permission_denied',
                        actor=actor,
                        target_type='page',
                        target_id=route,
                        ticket_id=case_id,
                        outcome='failure',
                    )
                elif request.method == 'POST' and response.status_code >= 400:
                    record(
                        'request_failed',
                        actor=actor,
                        target_type='page',
                        target_id=route,
                        ticket_id=case_id,
                        outcome='failure',
                        details={'status_code': response.status_code},
                    )
                elif request.method == 'GET' and route == 'ticket_detail' and response.status_code == 200:
                    record('case_viewed', actor=actor, target_type='case', target_id=case_id, ticket_id=case_id)
            return response
        finally:
            current_actor.reset(token)


class IdleSessionMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        from django.contrib.auth import logout
        from django.utils import timezone
        from .models import SessionPolicy

        hours = SessionPolicy.objects.filter(pk=1).values_list('idle_timeout_hours', flat=True).first()
        request.session_idle_seconds = (hours if hours is not None else 10) * 3600
        now = timezone.now().timestamp()
        if request.user.is_authenticated:
            last = request.session.get('last_activity_at', now)
            if now - last >= request.session_idle_seconds:
                request.audit_logout_reason = 'session_expired'
                logout(request)
        response = self.get_response(request)
        if request.user.is_authenticated:
            request.session['last_activity_at'] = now
            request.session.set_expiry(request.session_idle_seconds)
        return response


class InitialPasswordChangeMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.user.is_authenticated and request.user.must_change_password:
            allowed = {
                reverse("password_change"),
                reverse("logout"),
                reverse("session_activity"),
                reverse("portal_logo"),
            }
            if request.user.company_id:
                allowed.add(reverse("company_photo", args=[request.user.company_id]))
            if request.path not in allowed:
                return redirect("password_change")
        return self.get_response(request)


class UserTimeZoneMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
        from django.utils import timezone

        name = request.user.time_zone if request.user.is_authenticated else "Asia/Kuala_Lumpur"
        try:
            zone = ZoneInfo(name)
        except (ZoneInfoNotFoundError, ValueError):
            zone = ZoneInfo("Asia/Kuala_Lumpur")
        with timezone.override(zone):
            return self.get_response(request)
