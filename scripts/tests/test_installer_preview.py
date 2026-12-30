"""Build-only outputs have exactly three files and cannot approve themselves."""

import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from deploy.windows.installer.src.preview import digest, export


class InstallerPreview(unittest.TestCase):
    def setUp(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.root = base / 'deploy/windows/installer'
        (base / 'VERSION').write_text('0.3.3-preview\n', encoding='ascii')
        work = self.root / 'work'
        self.exe = work / 'compiled/TicketSupportSetup-0.3.3-preview-x64.exe'
        self.exe.parent.mkdir(parents=True)
        self.exe.write_bytes(b'test-only content')
        self.output = work / 'preview'
        self.commit = 'a' * 40
        self.audit = {
            'result': 'PASS',
            'approved': False,
            'unconfigured': True,
            'unresolved_findings': {},
            'installer_sha256': digest(self.exe),
            'source_commit': 'b' * 40,
            'manifest_sha256': 'c' * 64,
        }
        self.receipt = work / 'ci-candidate.json'
        self.receipt.write_text(json.dumps(self.audit), encoding='utf8')
        self.enterContext(
            patch.dict(
                os.environ,
                GITHUB_ACTIONS='true',
                GITHUB_SHA=self.commit,
                GITHUB_REPOSITORY='example/fork',
                GITHUB_RUN_ID='42',
                GITHUB_RUN_NUMBER='8',
                GITHUB_RUN_ATTEMPT='2',
            )
        )

    def test_only_expected_files_and_metadata_are_exported(self):
        self.exe.with_suffix('.log').write_bytes(b'private fixture')
        export(self.root, self.commit)
        self.assertEqual(
            {file.name for file in self.output.iterdir()},
            {self.exe.name, 'SHA256SUMS.txt', 'build-manifest.json'},
        )
        checksum = (self.output / 'SHA256SUMS.txt').read_text(encoding='ascii')
        self.assertEqual(checksum, f'{digest(self.exe)}  {self.exe.name}\n')
        manifest = json.loads((self.output / 'build-manifest.json').read_bytes())
        self.assertNotIn('uninstaller', manifest)
        self.assertEqual(manifest['repository'], 'example/fork')
        self.assertEqual(manifest['build_commit'], self.commit)
        self.assertEqual(manifest['sha256'], digest(self.output / self.exe.name))
        for key in 'approved', 'installer_executed', 'signed':
            self.assertIs(manifest[key], False)

    def test_numbered_draft_stays_unsigned_and_unapproved(self):
        (self.root.parents[2] / 'VERSION').write_text('1.0.0\n', encoding='ascii')
        name = 'TicketSupportSetup-1.0.0-x64.exe'
        self.exe.with_name(name).write_bytes(self.exe.read_bytes())
        export(self.root, self.commit)
        manifest = json.loads((self.output / 'build-manifest.json').read_bytes())
        self.assertEqual((manifest['version'], manifest['file']), ('1.0.0', name))
        for key in 'approved', 'signed', 'installer_executed':
            self.assertIs(manifest[key], False)
        self.assertFalse((self.output / 'release-manifest.sig').exists())

    def test_rejects_modified_output_or_mismatched_audit(self):
        for change in (
            {'approved': True},
            {'unconfigured': False},
            {'result': 'REVIEW'},
            {'unresolved_findings': {'keys': 1}},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.receipt.write_text(json.dumps(self.audit | change), encoding='utf8')
                export(self.root, self.commit)
        self.receipt.write_text(json.dumps(self.audit), encoding='utf8')
        with self.assertRaises(ValueError):
            export(self.root, 'd' * 40)
        self.exe.write_bytes(b'changed')
        with self.assertRaises(ValueError):
            export(self.root, self.commit)
        self.assertFalse(self.output.exists())

    def test_repository_version_matches_inno_setup(self):
        base = Path(__file__).resolve().parents[2]
        version = (base / 'VERSION').read_text(encoding='ascii').strip()
        lines = (base / 'deploy/windows/installer/src/setup.iss').read_text(encoding='utf8').splitlines()
        self.assertIn('AppVersion=' + version, lines)
        self.assertIn('OutputBaseFilename=TicketSupportSetup-' + version + '-x64', lines)
        self.assertNotIn('ticketsupportuninstall-', '\n'.join(lines).lower())
