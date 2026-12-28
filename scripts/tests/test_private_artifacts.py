"""Check fixture names only. Never inspect an installed portal or a live Docker daemon."""

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]
PRIVATE = (
    'production.env',
    'production.env.old',
    '.env.production',
    'portal.env',
    'backup-identity.txt',
    'first-admin.txt',
    'backup-recipient.txt',
    'weekly.age',
    'db.dump',
    'db.sql.gz',
    'db.backup',
    'pgpass.conf',
    '.pgpass',
    'mail-settings.json',
    'support_restore_01-mail-settings.json',
    'support_restore_01-verified.json',
    'deployment.json',
    'web.config',
    'applicationHost.config',
    'redirection.config',
    'Caddyfile',
    'ticket-portal.service',
    'private_host.py',
    'check_private.py',
    'upstream.txt',
    'upstream-123.tmp',
    'appsettings.json',
    'appsettings.Production.json',
    'server.pfx',
    'server.p12',
    'server.crt',
    'server.cer',
    'server.pem',
    'server.key',
    'connection.rdp',
    'worker.log',
    'worker.log.1',
)
PRIVATE_DIRS = ('backups', 'pgdata', 'attachments', 'private-attachments', '.local', '.portable')


class PrivateArtifactTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which('git'), 'Git is required to check ignore rules')
    def test_git_ignores_private_artifacts_but_keeps_setup_examples(self):
        private = {f'config/{name}' for name in PRIVATE}
        private.update(f'deploy/{directory}/file' for directory in PRIVATE_DIRS)
        public = {
            '.env.example',
            'deploy/windows/production.env.example',
            'deploy/linux/production.env.example',
            'deploy/linux/Caddyfile.example',
            'deploy/linux/ticket-portal.service.example',
            'deploy/windows/web.config.example',
            'deploy/windows/production.py',
            'config/production.py',
        }
        with tempfile.TemporaryDirectory() as directory:
            shutil.copyfile(ROOT / '.gitignore', Path(directory) / '.gitignore')
            # A temporary repo must not inherit the caller's worktree, index or Git overrides.
            env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
            subprocess.run(['git', 'init', '--quiet'], cwd=directory, env=env, check=True)
            result = subprocess.run(
                ['git', '-c', 'core.excludesFile=', 'check-ignore', '--', *sorted(private | public)],
                cwd=directory,
                env=env,
                capture_output=True,
                text=True,
                check=True,
            )
        self.assertEqual(set(result.stdout.splitlines()), private)

    def test_docker_exclusions_follow_all_source_allow_rules(self):
        lines = (ROOT / '.dockerignore').read_text().splitlines()
        final_rules = set(lines[1 + max(i for i, line in enumerate(lines) if line.startswith('!')) :])
        for name in PRIVATE:
            with self.subTest(name=name):
                self.assertTrue(any(Path('config', name).match(rule) for rule in final_rules if rule.startswith('**/')))
        for directory in PRIVATE_DIRS:
            self.assertIn(f'**/{directory}/**', final_rules)
        self.assertEqual(lines[0], '**')
        self.assertEqual([line for line in lines if line.startswith('!deploy')], ['!deploy/docker/**'])
