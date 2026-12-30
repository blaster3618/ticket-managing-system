"""Read the excluded logo identifier from the pinned tree without inspecting a live checkout."""

from pathlib import Path
import re
import subprocess


def source_brand(revision):
    repo = Path(__file__).resolve().parents[4]
    template = subprocess.check_output(
        ['git', '-C', str(repo), '--no-optional-locks', 'show', f'{revision}:templates/base.html']
    )
    match = re.search(rb'logo-([a-z0-9-]+)\.png', template)
    if not match:
        raise ValueError('Review the logo marker before changing the source revision')
    return match[1].decode('ascii')
