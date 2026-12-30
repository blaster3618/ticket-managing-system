"""Export only the audited preview, its checksum and non-sensitive build metadata."""

import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sys


def digest(path):
    with path.open('rb') as file:
        return hashlib.file_digest(file, 'sha256').hexdigest()


def export(root, commit):
    version = (root.parents[2] / 'VERSION').read_text(encoding='ascii').strip()
    if not re.fullmatch(r'\d+\.\d+\.\d+-preview', version) or not re.fullmatch('[0-9a-f]{40}', commit):
        raise ValueError('Invalid preview version or commit')
    work = root / 'work'
    receipt = json.loads((work / 'ci-candidate.json').read_bytes())
    name = f'TicketSupportSetup-{version}-x64.exe'
    uninstall = f'TicketSupportUninstall-{version}-x64.exe'
    binary = work / 'compiled' / name
    if (
        receipt['result'] != 'PASS'
        or receipt['approved'] is not False
        or receipt['unconfigured'] is not True
        or receipt['unresolved_findings'] != {}
        or binary.resolve(strict=True) != binary
        or binary.stat().st_nlink != 1
        or digest(binary) != receipt['installer_sha256']
    ):
        raise ValueError('Missing or mismatched unapproved candidate')
    manifest = {
        'version': version,
        'file': name,
        'uninstaller': uninstall,
        'sha256': receipt['installer_sha256'],
        'manifest_sha256': receipt['manifest_sha256'],
        'source_commit': receipt['source_commit'],
        'build_commit': commit,
        'approved': False,
        'signed': False,
        'installer_executed': False,
    }
    if os.environ.get('GITHUB_ACTIONS') == 'true':
        if os.environ['GITHUB_SHA'] != commit:
            raise ValueError('Wrong GitHub build commit')
        manifest.update(
            repository=os.environ['GITHUB_REPOSITORY'],
            run_id=int(os.environ['GITHUB_RUN_ID']),
            build_number=int(os.environ['GITHUB_RUN_NUMBER']),
            attempt=int(os.environ['GITHUB_RUN_ATTEMPT']),
        )
    dest = work / 'preview'
    dest.mkdir()
    # Setup selects its data-preserving uninstall flow by the executable name.
    with (dest / 'SHA256SUMS.txt').open('x', encoding='ascii', newline='\n') as sums:
        for filename in (name, uninstall):
            shutil.copyfile(binary, dest / filename)
            if digest(dest / filename) != manifest['sha256']:
                raise ValueError('Preview copy changed')
            sums.write(f'{manifest["sha256"]}  {filename}\n')
    (dest / 'build-manifest.json').write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8', newline='\n')
    print('Unsigned, unapproved preview:', name, manifest['sha256'])


if __name__ == '__main__':
    export(Path(__file__).resolve().parents[1], sys.argv[1])
