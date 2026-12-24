"""Keep each service's descendants owned even when that service crashes."""

import os
from pathlib import Path
import signal
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from scripts.windows_processes import OwnedProcesses

if __name__ == '__main__':
    owner = OwnedProcesses(os.getppid())
    signal.signal(signal.SIGBREAK, signal.default_int_handler)
    try:
        raise SystemExit(subprocess.call(sys.argv[1:]))
    except KeyboardInterrupt:
        raise SystemExit(0)
