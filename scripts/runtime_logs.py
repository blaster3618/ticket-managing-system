"""Bounded binary logs for the supervisor and its subprocesses."""

import logging
import os
import sys

# Each run has its own directory. Keep the active file and three older segments.
MAX_BYTES = 1024 * 1024
BACKUPS = 3
BLOCK_SIZE = 64 * 1024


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
