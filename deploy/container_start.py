"""Use the same deadline, restart, log and backup supervisor in Docker."""
import os
import subprocess
import sys

subprocess.run([sys.executable, 'manage.py', 'check'], check=True)
subprocess.run([sys.executable, 'manage.py', 'migrate', '--noinput'], check=True)
os.execv(sys.executable, [sys.executable, '-u', 'scripts/local_runtime.py', '--runtime', '/app',
                        '--parent-pid', str(os.getppid()), '--lan'])
