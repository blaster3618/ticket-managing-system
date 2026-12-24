"""OS-owned instance locks: a crashed process cannot leave a stale PID lock."""

from contextlib import contextmanager
import ctypes
import hashlib
import os
from pathlib import Path
import tempfile


class AlreadyRunning(RuntimeError):
    pass


@contextmanager
def single_instance(key):
    name = 'aureus-portal-' + hashlib.sha256(key.encode()).hexdigest()
    if os.name == 'nt':
        from ctypes import wintypes

        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
        kernel.CreateMutexW.restype = wintypes.HANDLE
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        # A boot task and interactive RDP sessions must see the same owner.
        handle = kernel.CreateMutexW(None, False, 'Global\\' + name)
        error = ctypes.get_last_error()
        if not handle:
            raise ctypes.WinError(error)
        try:
            if error == 183:  # ERROR_ALREADY_EXISTS
                raise AlreadyRunning('This runtime or worker is already running.')
            yield
        finally:
            kernel.CloseHandle(handle)
    else:
        import fcntl

        # Service and manual commands can have different temporary directories.
        state = (
            os.environ.get('PORTAL_STATE_DIR')
            if os.environ.get('DJANGO_SETTINGS_MODULE') == 'config.production'
            else None
        )
        with (Path(state or tempfile.gettempdir()) / (name + '.lock')).open('a') as handle:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as error:
                raise AlreadyRunning('This runtime or worker is already running.') from error
            try:
                yield
            finally:
                fcntl.flock(handle, fcntl.LOCK_UN)
