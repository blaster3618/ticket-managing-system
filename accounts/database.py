import logging
import os
import subprocess
import tarfile

import psycopg
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import PermissionDenied
from django.db import connection, DatabaseError
from django.http import FileResponse, Http404, HttpResponseBadRequest
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods

from config.maintenance import MaintenanceBusy
from config.runtime_guard import AlreadyRunning, single_instance
from scripts import weekly_backup
from tickets.models import Ticket
from .audit import record
from .database_restore import RestoreForm, RestoreUnavailable, restore_database
from .models import User
from .permissions import private_admin_origin

logger = logging.getLogger(__name__)


def restore_page(request, runtime, name, archives):
    if not private_admin_origin(request):
        raise PermissionDenied
    if name != 'upload' and name not in archives:
        raise Http404
    form = RestoreForm(
        request.user, name == 'upload', request.POST if request.method == 'POST' else None, request.FILES or None
    )
    if form.is_valid():
        try:
            with single_instance('portal-maintenance:' + weekly_backup.database_key()):
                restore_database(request.user, runtime, archives.get(name), form.cleaned_data)
        except (AlreadyRunning, MaintenanceBusy):
            form.add_error(None, 'The portal is busy. Wait for active work to finish and try again.')
        except RestoreUnavailable as error:
            form.add_error(None, str(error))
        except (
            OSError,
            ValueError,
            KeyError,
            TypeError,
            psycopg.Error,
            DatabaseError,
            subprocess.SubprocessError,
            tarfile.TarError,
        ) as error:
            logger.error('Database restore failed (%s).', type(error).__name__)
            form.add_error(
                None,
                'Restore failed. Check the recovery key, portal version and free space. '
                'The current database and attachments must also pass a safety backup.',
            )
        else:
            request.session.flush()
            request.user = AnonymousUser()
            messages.success(
                request, 'Database restored. Sign in with a restored account. Email is off until reviewed.'
            )
            return redirect('login')
    if request.method == 'POST':
        record('database_restore', actor=request.user, outcome='failure')
    return render(request, 'accounts/database_restore.html', {'form': form, 'archive': name})


@login_required
@never_cache
@sensitive_post_parameters()
@require_http_methods(['GET', 'POST'])
def database_settings(request):
    if not request.user.is_active or not request.user.is_superuser:
        raise PermissionDenied
    project = settings.BASE_DIR
    runtime = os.environ.get('PORTAL_RUNTIME', project)
    action = request.POST.get('action')
    context = {
        'database': connection.settings_dict['NAME'],
        'users': User.objects.count(),
        'cases': Ticket.objects.count(),
        'private_origin': private_admin_origin(request),
    }
    archives = {}
    if connection.vendor == 'postgresql':
        with connection.cursor() as cursor:
            cursor.execute('SELECT current_database(), pg_database_size(current_database())')
            context['database'], context['size'] = cursor.fetchone()
        if context['database'] == os.environ.get('PGDATABASE'):
            try:
                history = weekly_backup.successful_backups(project)
                archives = {path.name: path for _, path in history}
                context['backups'] = [(date, path.name, path.stat().st_size) for date, path in reversed(history)]
                weekly_backup.configuration(project, runtime)
                context['ready'] = True
            except (ValueError, OSError):
                logger.warning('Backup storage or configuration unavailable.')
    if action == 'restore' or (request.method == 'GET' and 'restore' in request.GET):
        if not context.get('ready'):
            return HttpResponseBadRequest('Restore unavailable.')
        name = request.POST.get('archive') if action else request.GET['restore']
        return restore_page(request, runtime, name, archives)
    if request.method == 'POST':
        if action == 'download':
            path = archives.get(request.POST.get('archive'))
            if not path:
                raise Http404
            record('database_download', actor=request.user, target_type='backup', target_id=path.name)
            return FileResponse(path.open('rb'), as_attachment=True, filename=path.name)
        if action != 'backup' or not context.get('ready'):
            return HttpResponseBadRequest('Backup unavailable.')
        try:
            with single_instance('portal-maintenance:' + weekly_backup.database_key()):
                path = weekly_backup.run_backup(project, runtime, connection=connection)
        except (AlreadyRunning, MaintenanceBusy):
            messages.warning(request, 'The portal is busy. Wait for active work to finish and try again.')
        except (OSError, ValueError, psycopg.Error, subprocess.SubprocessError) as error:
            logger.error('Manual backup failed (%s).', type(error).__name__)
            record('database_backup', actor=request.user, outcome='failure')
            messages.error(request, 'Backup failed. Check free space, attachment storage and backup configuration.')
        else:
            record('database_backup', actor=request.user, target_type='backup', target_id=path.name)
            messages.success(request, 'Encrypted backup saved. Download a copy to keep off this computer.')
        return redirect('database_settings')
    return render(request, 'accounts/database.html', context)
