"""Administrator-initiated downloads and a shared, disposable release cache."""

import json
import logging
import os
import tempfile
import time
from datetime import datetime, timedelta
from pathlib import Path
from threading import Thread

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core import signing
from django.core.exceptions import PermissionDenied
from django.http import FileResponse, HttpResponseBadRequest
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from config.production_paths import native_pilot, storage_layout
from config.runtime_guard import AlreadyRunning, single_instance
from . import release_client as releases
from .audit import record
from .permissions import private_admin_origin


def repository():
    value = settings.PORTAL_UPDATE_REPOSITORY
    return value if releases.valid_repository(value) else ''


def _version():
    try:
        version = (settings.BASE_DIR / 'VERSION').read_text(encoding='ascii').strip()
        releases.version_key(version)
        return version
    except (OSError, UnicodeError, releases.InvalidRelease):
        return ''


def _platform(version):
    root = settings.BASE_DIR
    if native_pilot():
        if root.name == 'Application' and version:
            try:
                manifest = json.loads((root.parent / 'Manifest.json').read_bytes())
                if (
                    isinstance(manifest, dict)
                    and manifest.get('product') == 'Ticket Support System'
                    and manifest.get('platform') == 'Windows x64'
                    and manifest.get('version') == version
                ):
                    return 'installer'
            except (OSError, ValueError, RecursionError):
                pass
        return 'native'
    return 'docker' if Path('/.dockerenv').exists() else 'source'


def _cache_path():
    return storage_layout(settings.BASE_DIR).logs / 'software-updates.json'


def _salt():
    return f'portal.updates.v1:{repository()}:{settings.PORTAL_UPDATE_PUBLIC_KEY}'


def _cached():
    if not repository():
        return {}
    try:
        path = _cache_path()
        if path.resolve() != path or not path.is_file() or path.stat().st_size > 256 * 1024:
            return {}
        return signing.loads(path.read_text(encoding='ascii'), salt=_salt())
    except (OSError, ValueError, RuntimeError, signing.BadSignature):
        return {}


def _save(path, state):
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.resolve() != path:
        raise OSError('Invalid update cache location.')
    temp = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
    try:
        with temp as f:
            f.write(signing.dumps(state, salt=_salt()).encode('ascii'))
        os.replace(temp.name, path)
    finally:
        Path(temp.name).unlink(missing_ok=True)


def _date(state, field):
    return datetime.fromisoformat(state[field]) if state.get(field) else None


def check_updates(*, manual=False):
    source = repository()
    if not source or not (manual or settings.PORTAL_UPDATE_AUTOMATIC):
        return 'disabled'
    try:
        path = _cache_path()
        with single_instance('software-updates:' + str(path)):
            state = _cached()
            now = timezone.now()
            previous = _date(state, 'attempted_at')
            delay = timedelta(seconds=30) if manual else timedelta(days=1)
            if previous and previous <= now < previous + delay:
                return 'recent'
            state['attempted_at'] = now.isoformat()
            try:
                state['release'] = releases.latest(source, settings.PORTAL_UPDATE_PUBLIC_KEY)
                state['checked_at'] = state['attempted_at']
                state['error'] = ''
            except releases.InvalidRelease:
                state['error'] = 'invalid'
            except releases.ReleaseError:
                state['error'] = 'unavailable'
            _save(path, state)
            return state['error'] or 'checked'
    except AlreadyRunning:
        return 'busy'
    except (OSError, ValueError, RuntimeError):
        return 'storage'


def start_daily_checks():
    if not repository() or not settings.PORTAL_UPDATE_AUTOMATIC:
        return

    def run():
        while True:
            try:
                if check_updates() == 'storage':
                    logging.getLogger(__name__).warning('Software update cache unavailable.')
            except Exception:
                logging.getLogger(__name__).warning('Software update check failed.')
            time.sleep(3600)

    # Keep network waits outside the mail cycle and the database maintenance lock.
    try:
        Thread(target=run, name='software-updates', daemon=True).start()
    except RuntimeError:
        logging.getLogger(__name__).warning('Automatic software checks could not start.')


def _available(state, current):
    release = state.get('release')
    return bool(current and release and releases.version_key(release['version']) > releases.version_key(current))


def available_version():
    state = _cached()
    if state.get('release') and not state.get('error') and _available(state, _version()):
        return state['release']['version']
    return ''


def _details(request, state):
    source = repository()
    current = _version()
    platform = _platform(current)
    release = state.get('release') or {}
    latest = release.get('version', '')
    private = request.is_secure() or (
        private_admin_origin(request) and request.META.get('REMOTE_ADDR') in ('127.0.0.1', '::1')
    )
    available = _available(state, current)
    status = state.get('error')
    if not status:
        if not source:
            status = 'unconfigured'
        elif not state.get('checked_at'):
            status = 'unchecked'
        elif not latest:
            status = 'no_release'
        elif not current:
            status = 'unknown'
        else:
            status = 'available' if available else 'current'
    signing_configured = bool(settings.PORTAL_UPDATE_PUBLIC_KEY)
    return {
        **release,
        'repository': source,
        'current': current,
        'latest': latest,
        'checked_at': _date(state, 'checked_at'),
        'attempted_at': _date(state, 'attempted_at'),
        'failed': bool(state.get('error')),
        'status': status,
        'available': available,
        'automatic': bool(source and settings.PORTAL_UPDATE_AUTOMATIC),
        'private_origin': private,
        'platform': platform,
        'signing_configured': signing_configured,
        'can_download': status == 'available'
        and platform == 'installer'
        and private
        and signing_configured
        and release.get('verified') is True,
    }


@login_required
@never_cache
@require_http_methods(['GET', 'POST'])
def software_updates(request):
    if not request.user.is_active or not request.user.is_superuser:
        raise PermissionDenied
    if request.method == 'POST' and request.POST.get('action') == 'check':
        result = check_updates(manual=True)
        outcome = 'success' if result == 'checked' else 'failure'
        if result in ('recent', 'busy', 'disabled'):
            outcome = 'skipped'
        record('software_update_check', actor=request.user, outcome=outcome, details={'result': result})
        if result == 'busy':
            messages.info(request, 'An update check is already running.')
        elif result == 'recent':
            messages.info(request, 'The portal checked within the last 30 seconds. Try again shortly.')
        elif result == 'storage':
            messages.error(request, 'Unable to save the update check. Check the server’s storage permissions.')
        return redirect('software_updates')

    state = _cached()
    update = _details(request, state)
    if request.method == 'GET':
        return render(request, 'accounts/software_updates.html', {'update': update})
    if request.POST.get('action') != 'download':
        return HttpResponseBadRequest('Unknown update action.')
    if not update['can_download'] or request.POST.get('version') != update['latest']:
        raise PermissionDenied
    try:
        file = releases.download(update['repository'], settings.PORTAL_UPDATE_PUBLIC_KEY, state['release'])
    except releases.ReleaseError:
        record('software_update_download', actor=request.user, outcome='failure')
        messages.error(request, 'Download could not be verified. Check for updates and try again.')
        return redirect('software_updates')
    record('software_update_download', actor=request.user, details={'version': update['latest']})
    return FileResponse(file, as_attachment=True, filename=update['filename'], content_type='application/octet-stream')
