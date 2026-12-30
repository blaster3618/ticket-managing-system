"""A rebuilt installer must never count as a separately approved release."""

import hashlib
import json
from pathlib import Path
import runpy
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch


SRC = Path(__file__).resolve().parents[2] / 'deploy/windows/installer/src'


class InstallerAudit(unittest.TestCase):
    def setUp(self):
        marker = SimpleNamespace(source_brand=lambda revision: 'fixture-brand')
        with patch.dict('sys.modules', source_brand=marker):
            self.audit = runpy.run_path(str(SRC / 'privacy.py'))
            self.stage = runpy.run_path(str(SRC / 'stage.py'))

    def test_private_logo_is_never_an_installer_input(self):
        for path in ('Application/portal-logo.png', 'Application/static/Portal-Logo.PNG'):
            with self.subTest(path=path):
                self.assertFalse(self.audit['name_ok'](path))
                with self.assertRaises(ValueError):
                    self.stage['scan'](path, b'synthetic picture')

    def test_new_binary_is_unapproved(self):
        verify = self.audit['executable_sha']
        header = b'MZ' + bytes(58) + (64).to_bytes(4, 'little') + b'PE\x00\x00'
        description = 'Ticket Support System - Setup and maintenance'.ljust(60)
        version = '0.6.0-preview'.ljust(50)
        binary = header + f'FileDescription\x00\x00{description}\x00ProductVersion\x00{version}\x00'.encode('utf-16le')
        self.assertEqual(verify(binary, candidate=True), hashlib.sha256(binary).hexdigest())
        with self.assertRaises(ValueError):
            verify(binary)
        wrong_version = binary.replace('0.6.0'.encode('utf-16le'), '0.5.0'.encode('utf-16le'))
        wrong_name = binary.replace('Ticket'.encode('utf-16le'), 'Sample'.encode('utf-16le'))
        for invalid in (b'MZ', header, binary.replace(b'PE', b'XX'), wrong_version, wrong_name):
            with self.assertRaises(ValueError):
                verify(invalid, candidate=True)
        with self.assertRaises(ValueError):
            self.audit['audit'](published=True, ci='ci-candidate')

    def test_inputs_and_candidate_are_separate_and_never_approve(self):
        check, receipt = self.audit['ci_check'], self.audit['ci_receipt']
        self.assertIn(self.audit['ISCC_SHA'].upper(), (SRC / 'compiler.ps1').read_text(encoding='utf8'))
        with TemporaryDirectory() as temp:
            work = Path(temp).resolve()
            exe = work / 'compiled' / self.audit['EXE'].name
            compiler = work / 'inno/tools/ISCC.exe'
            compiler.parent.mkdir(parents=True)
            compiler.write_bytes(b'fixture')
            with patch.dict(check.__globals__, W=work, EXE=exe, read=Path.read_bytes):
                with self.assertRaises(ValueError):
                    check('ci-inputs')
                check.__globals__['ISCC_SHA'] = hashlib.sha256(b'fixture').hexdigest()
                check('ci-inputs')
                preflight = dict(installer_sha256=None, verified=['inputs'])
                path = receipt('ci-inputs', preflight)
                self.assertEqual(path, work / 'ci-inputs.json')
                path.write_text(json.dumps(preflight), encoding='utf8')
                exe.parent.mkdir()
                exe.touch()
                with self.assertRaises(ValueError):
                    check('ci-inputs')
                check('ci-candidate')
                candidate = dict(installer_sha256='unapproved', verified=['inputs'])
                with self.assertRaises(ValueError):
                    receipt('ci-candidate', dict(candidate, unexpected=True))
                self.assertEqual(receipt('ci-candidate', candidate), work / 'ci-candidate.json')
                self.assertFalse(candidate['approved'])
                self.assertFalse((work / 'privacy.json').exists())
                self.assertFalse((work / 'candidate.sha256').exists())
                (exe.parent / 'extra.txt').touch()
                with self.assertRaises(ValueError):
                    check('ci-candidate')
                (exe.parent / 'extra.txt').unlink()
                (work / 'candidate.sha256').touch()
                with self.assertRaises(ValueError):
                    check('ci-candidate')
