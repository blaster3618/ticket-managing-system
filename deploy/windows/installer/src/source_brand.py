"""Read the excluded branding identifier from the pinned tree without inspecting a live checkout."""

from pathlib import Path
import re
import subprocess


def source_brand(revision):
    repo = Path(__file__).resolve().parents[4]
    guard = subprocess.check_output(
        ['git', '-C', str(repo), '--no-optional-locks', 'show', f'{revision}:config/runtime_guard.py']
    )
    match = re.search(rb"'([a-z0-9-]+)-portal-'", guard)
    if not match:
        raise ValueError('Review the branding marker before changing the source revision')
    return match[1].decode('ascii')
