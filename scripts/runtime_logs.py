"""Bounded binary logs for the supervisor and its subprocesses."""

from datetime import datetime, timedelta, timezone
import logging
import os
import re
import stat
import sys

# Each run has its own directory. Keep the active file and three older segments.
MAX_BYTES = 1024 * 1024
BACKUPS = 3
BLOCK_SIZE = 64 * 1024
LOG_RETENTION = timedelta(days=30)
RUN_NAME = re.compile(r'([0-9]{4}-[0-9]{2}-[0-9]{2}_[0-9]{6}Z)-([1-9][0-9]{0,9})')
LOG_NAME = re.compile(rf'(supervisor|web|mail|backup|preflight)\.log(?:\.[1-{BACKUPS}])?')


def _supervisor_alive(pid):
    if pid == os.getpid():
        # A reused PID (especially PID 1 in a container). Our actual directory is excluded separately.
        return False
    if os.name == 'nt':
        from scripts.windows_processes import close_handle, is_running, process_handle

        try:
            handle = process_handle(pid)
        except OSError as error:
            return error.winerror != 87  # ERROR_INVALID_PARAMETER means no such process.
        try:
            return is_running(handle)
        finally:
            close_handle(handle)
    try:
        os.kill(pid, 0)  # POSIX existence check only. Never use this on Windows.
    except ProcessLookupError:
        return False
    return True


def _prune_run(folder, cutoff):
    match = RUN_NAME.fullmatch(folder.name)
    if not match:
        return
    try:
        started = datetime.strptime(match[1], '%Y-%m-%d_%H%M%SZ').replace(tzinfo=timezone.utc)
    except ValueError:
        return
    if started >= cutoff or folder.resolve(strict=True) != folder:
        return
    info = folder.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_mtime >= cutoff.timestamp() or _supervisor_alive(int(match[2])):
        return
    # Only remove entire known, inactive runs. Never recursively delete arbitrary contents.
    files = []
    for path in folder.iterdir():
        info = path.lstat()
        if (
            not LOG_NAME.fullmatch(path.name)
            or not stat.S_ISREG(info.st_mode)
            or info.st_nlink != 1
            or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or info.st_mtime >= cutoff.timestamp()
        ):
            return
        files.append(path)
    for path in files:
        path.unlink()
    folder.rmdir()


def prune_old_logs(current):
    root = current.parent
    if root.name.lower() != 'logs' or not root.is_absolute() or root.resolve(strict=True) != root:
        return
    cutoff = datetime.now(timezone.utc) - LOG_RETENTION
    for folder in root.iterdir():
        if folder != current:
            try:
                _prune_run(folder, cutoff)
            except (OSError, OverflowError, RuntimeError) as error:
                logging.getLogger('local-runtime').warning('Log folder cleanup skipped (%s).', type(error).__name__)


class RuntimeLog:
    """A single writer owns each file. Retry storage on every new block."""

    def __init__(self, path, report):
        self.path = path
        self.report = report
        self.next_archive = BACKUPS
        self.failed = False

    def _rotate(self):
        # Close the current file before renaming it, including on Windows.
        # If a reader locks one file, retry that rename without shifting older files twice.
        while self.next_archive:
            n = self.next_archive
            source = self.path if n == 1 else self.path.with_name(f'{self.path.name}.{n - 1}')
            try:
                source.replace(self.path.with_name(f'{self.path.name}.{n}'))
            except FileNotFoundError:
                pass
            self.next_archive -= 1
        self.next_archive = BACKUPS

    def _append(self, data):
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        remaining = memoryview(data)
        while remaining:
            with self.path.open('ab', buffering=0) as stream:
                available = MAX_BYTES - os.fstat(stream.fileno()).st_size
                while remaining and available > 0:
                    written = stream.write(remaining[:available])
                    if not written:
                        raise OSError('Short log write')
                    remaining = remaining[written:]
                    available -= written
            if remaining:
                self._rotate()

    def _report(self, message):
        # The diagnostic stream can share the failed filesystem.
        try:
            self.report(message)
        except (OSError, ValueError):
            pass

    def write(self, data):
        try:
            self._append(data)
        except OSError as error:
            if not self.failed:
                self.failed = True
                self._report(f'{self.path.name} unavailable (errno {error.errno}). Log output may be lost.')
        else:
            if self.failed:
                self.failed = False
                self._report(f'{self.path.name} logging resumed.')


def drain_output(pipe, output):
    """Keep consuming both child streams, even if the log cannot be written."""
    with pipe:
        while block := pipe.read(BLOCK_SIZE):
            output.write(block)


def _console_warning(message):
    # Never report supervisor log errors through the same logging handler.
    if sys.stderr is not None:
        print(message, file=sys.stderr)


class SupervisorLogHandler(logging.Handler):
    def __init__(self, path):
        super().__init__()
        self.output = RuntimeLog(path, _console_warning)

    def emit(self, record):
        self.output.write((self.format(record) + '\n').encode('utf-8', errors='backslashreplace'))
