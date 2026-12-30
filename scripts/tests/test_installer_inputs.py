"""Only reviewed application inputs may be rebuilt by the Windows workflow."""

import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from deploy.windows.installer.bundle import application


class InstallerInputs(unittest.TestCase):
    def test_only_pinned_vendor_metadata_may_contain_the_runner_name(self):
        installer = application.ROOT.parent
        marker = SimpleNamespace(source_brand=lambda revision: 'fixture-brand')
        with (
            patch.object(sys, 'path', [str(application.ROOT), *sys.path]),
            patch.dict(sys.modules, source_brand=marker, application=application),
            patch.dict(os.environ, USERNAME='runneradmin'),
        ):
            package = runpy.run_path(str(application.ROOT / 'package.py'))
            stage = runpy.run_path(str(installer / 'src/stage.py'))
            audit = runpy.run_path(str(installer / 'src/privacy.py'))
            name = sys.modules['vendor_review'].DELVEWHEEL
            binding = sys.modules['vendor_review'].CRYPTO_BINDING
        # Reconstruct the upstream wheel's 460-byte metadata without a network download.
        root = r'C:\Users\runneradmin\AppData\Local\Temp\cibw-run-10hxiq_2\cp312-win_amd64'
        args = [
            root + r'\build\venv\Scripts\delvewheel',
            'repair',
            '-w',
            root + r'\repaired_wheel',
            '--no-mangle',
            'libiconv-2.dll;libwinpthread-1.dll',
            root + r'\built_wheel\psycopg_binary-3.3.6-cp312-cp312-win_amd64.whl',
        ]
        data = f'Version: 1.13.0\nArguments: {args!r}\n'.encode()
        package['inspect'](name, data, 'fixture-brand')
        stage['scan'](name, data)
        audit['check'](name, data, False)
        self.assertFalse(audit['hits'])
        for gate in (
            lambda path, raw: package['inspect'](path, raw, 'fixture-brand'),
            stage['scan'],
            lambda path, raw: audit['check'](path, raw, False),
        ):
            with self.assertRaisesRegex(ValueError, 'Unreviewed vendor'):
                gate(name, data + b'!')
            with self.assertRaisesRegex(ValueError, 'Unreviewed vendor'):
                gate(binding, data)
        with self.assertRaises(ValueError):
            package['inspect'](name + '.other', data, 'fixture-brand')
        with self.assertRaises(ValueError):
            stage['scan'](name + '.other', data)
        audit['check'](name + '.other', data, False)
        self.assertEqual(audit['hits'], {'local_or_company_identifier': 1})

    def test_build_uses_reviewed_git_objects_and_rejects_stale_sources(self):
        env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
        env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM='1')
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, env, clear=True):
            root = Path(folder)

            def git(*args):
                return subprocess.check_output(
                    ['git', '-c', 'user.name=Test', '-c', 'user.email=test@example.invalid', *args], cwd=root
                )

            git('init', '--quiet')
            app = root / 'manage.py'
            app.write_bytes(b'pass')
            git('add', 'manage.py')
            git('commit', '-qm', 'reviewed application')
            revision = git('rev-parse', 'HEAD').decode().strip()
            (root / 'README.md').touch()
            git('add', 'README.md')
            git('commit', '-qm', 'documentation')
            with patch.object(application, 'REVISION', revision), patch.object(application, 'SCRIPTS', set()):
                app.write_bytes(b'local changes')
                self.assertEqual(application.source(root), {'manage.py': 'pass'})
                git('commit', '-qam', 'unreviewed edit')
                with self.assertRaisesRegex(ValueError, 'Packaged application changed'):
                    application.source(root)
                git('mv', 'manage.py', 'excluded.txt')
                (root / 'excluded.txt').write_bytes(b'pass')
                git('commit', '-qam', 'move out of packaged tree')
                with self.assertRaisesRegex(ValueError, 'Packaged application changed'):
                    application.source(root)
