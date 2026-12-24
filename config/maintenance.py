"""Coordinate database and private-file writers with consistent backups."""

from contextlib import contextmanager
import time

LOCK = 742032


class MaintenanceBusy(RuntimeError):
    pass


@contextmanager
def shared_access(connection):
    with connection.cursor() as cursor:
        cursor.execute('SELECT pg_try_advisory_lock_shared(%s)', [LOCK])
        if not cursor.fetchone()[0]:
            raise MaintenanceBusy('A backup is in progress. Please try again shortly.')
    try:
        yield
    finally:
        with connection.cursor() as cursor:
            cursor.execute('SELECT pg_advisory_unlock_shared(%s)', [LOCK])


@contextmanager
def exclusive_access(connection, timeout=60):
    deadline = time.monotonic() + timeout
    while True:
        with connection.cursor() as cursor:
            cursor.execute('SELECT pg_try_advisory_lock(%s)', [LOCK])
            if cursor.fetchone()[0]:
                break
        if time.monotonic() >= deadline:
            raise MaintenanceBusy('Active requests did not finish before the backup timeout.')
        time.sleep(0.25)
    try:
        yield
    finally:
        with connection.cursor() as cursor:
            cursor.execute('SELECT pg_advisory_unlock(%s)', [LOCK])


class MaintenanceMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        from django.db import connection
        from django.http import HttpResponse

        try:
            with shared_access(connection):
                return self.get_response(request)
        except MaintenanceBusy:
            response = HttpResponse(
                'A scheduled backup is in progress. Please try again shortly.', status=503, content_type='text/plain'
            )
            response['Retry-After'] = '60'
            return response
