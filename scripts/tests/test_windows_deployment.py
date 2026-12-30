"""Offline deployment contract. No database, IIS, Windows task or mailbox required."""

from pathlib import Path
import os
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

from deploy import production as deploy


class WindowsDeploymentTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        self.state = self.root / 'portal data'
        (self.state / 'attachments').mkdir(parents=True)
        self.config = self.root / 'private' / 'production.env'
        self.config.parent.mkdir()
        template = (deploy.ROOT / 'deploy/windows/production.env.example').read_text()
        self.values = dict(line.split('=', 1) for line in template.splitlines() if line and not line.startswith('#'))
        self.values.update(
            DJANGO_ALLOWED_HOSTS='tickets.test',
            PORTAL_BASE_URL='https://tickets.test',
            DJANGO_SECRET_KEY='abcdefghijk' * 6,
            PGPASSWORD='test=#$ value',
            PGPORT='55433',
            PORTAL_PORT='18881',
            PORTAL_STATE_DIR=str(self.state),
            PORTAL_PG_BIN=str(self.root / 'pgsql'),
            PORTAL_BACKUP_AGE=str(self.root / 'age'),
            PORTAL_BACKUP_RECIPIENTS=str(self.root / 'recipients'),
        )
        self.save()

    def save(self, extra=''):
        self.config.write_text(''.join(f'{key}={v}\n' for key, v in self.values.items()) + extra, encoding='utf-8-sig')

    def test_external_windows_launcher_passes_private_state_to_supervisor(self):
        from deploy.windows import production as windows

        argv = [
            'launcher',
            '--config',
            str(self.config),
            'run',
            '--parent-pid',
            '42',
            '--installed-state',
            str(self.state),
        ]
        with (
            patch.dict(os.environ),
            patch.object(sys, 'argv', argv),
            patch('django.setup'),
            patch.object(deploy, 'validate_mail') as validate,
            patch('scripts.local_runtime.main') as run,
        ):
            self.assertEqual(windows.configure(self.config), self.state)
            run.return_value = 3
            self.assertEqual(windows.main(), 3)
            validate.assert_called_once_with()
            run.assert_called_once_with(
                [
                    '--production',
                    '--runtime',
                    str(self.state),
                    '--port',
                    self.values['PORTAL_PORT'],
                    '--parent-pid',
                    '42',
                ]
            )
            argv[-1] = str(self.root / 'other')
            with self.assertRaises(deploy.DeploymentError):
                windows.main()
            run.assert_called_once()

    def test_private_env_is_literal_and_clears_inherited_pilot_settings(self):
        with patch.dict(os.environ, PRIVATE_ATTACHMENT_ROOT='invalid', MAIL_FROM='old@example.org', DJANGO_DEBUG='1'):
            self.assertEqual(deploy.configure(self.config), self.state)
            self.assertEqual(os.environ['PGPASSWORD'], 'test=#$ value')
            self.assertEqual(os.environ['PGPORT'], '55433')
            self.assertEqual(os.environ['DJANGO_DEBUG'], '0')
            self.assertNotIn('MAIL_FROM', os.environ)
            self.assertNotIn('PRIVATE_ATTACHMENT_ROOT', os.environ)

    def test_update_settings_are_supplied_only_by_the_deployment(self):
        with patch.dict(os.environ, PORTAL_UPDATE_REPOSITORY='untrusted/repo'):
            deploy.configure(self.config)
            self.assertNotIn('PORTAL_UPDATE_REPOSITORY', os.environ)
            self.save(
                'PORTAL_UPDATE_REPOSITORY=example/portal\nPORTAL_UPDATE_AUTOMATIC=0\nPORTAL_UPDATE_PUBLIC_KEY=test\n'
            )
            deploy.configure(self.config)
            self.assertEqual(os.environ['PORTAL_UPDATE_REPOSITORY'], 'example/portal')
            self.assertEqual(os.environ['PORTAL_UPDATE_AUTOMATIC'], '0')

    def test_bad_settings_rejected_without_printing_values(self):
        for key, value in (
            ('DJANGO_SETTINGS_MODULE', 'config.pilot'),
            ('DJANGO_TRUST_PROXY_SSL', '0'),
            ('DJANGO_ALLOWED_HOSTS', '*'),
            ('PORTAL_BASE_URL', 'http://tickets.test'),
            ('PORTAL_PORT', '65536'),
            ('PGPORT', '0'),
            ('PGPASSWORD', ''),
            ('PORTAL_MAIL_PAUSED', 'yes'),
            ('PORTAL_UPDATE_AUTOMATIC', 'yes'),
            ('PORTAL_PG_BIN', 'relative'),
        ):
            with self.subTest(key=key), patch.dict(self.values, {key: value}):
                self.save()
                with self.assertRaises(deploy.DeploymentError) as error:
                    deploy.read_config(self.config)
                self.assertNotIn(self.values['DJANGO_SECRET_KEY'], str(error.exception))
        for extra in ('PGPASSWORD=secret', 'PYTHONPATH=secret', 'BAD KEY=secret'):
            self.save(extra)
            with self.assertRaises(deploy.DeploymentError) as error:
                deploy.read_config(self.config)
            self.assertNotIn('secret', str(error.exception))

    def test_iis_render_uses_external_host_and_port_without_overwriting(self):
        site = self.root / 'site'
        site.mkdir()
        output = site / 'web.config'
        command = [
            sys.executable,
            '-B',
            '-m',
            'deploy.windows.production',
            '--config',
            str(self.config),
            'render-iis',
            '--output',
            str(output),
        ]
        first = subprocess.run(command, cwd=deploy.ROOT, capture_output=True, text=True)
        self.assertEqual(first.returncode, 0, first.stderr)
        document = ET.parse(output)
        self.assertEqual(document.find('.//action[@type="Rewrite"]').get('url'), 'http://127.0.0.1:18881/{R:1}')
        self.assertEqual(document.find('.//set[@name="HTTP_X_FORWARDED_HOST"]').get('value'), 'tickets.test')
        self.assertNotIn('support.example.com', output.read_text())
        self.assertNotIn(self.values['PGPASSWORD'], output.read_text())
        output.write_text('existing')
        self.assertNotEqual(subprocess.run(command, cwd=deploy.ROOT, capture_output=True).returncode, 0)
        self.assertEqual(output.read_text(), 'existing')

    def test_iis_render_refuses_shared_sites_or_private_paths(self):
        other = self.root / 'existing site'
        other.mkdir()
        (other / 'index.html').write_text('unchanged')
        uploads = self.root / 'external uploads'
        uploads.mkdir()
        self.values['PRIVATE_ATTACHMENT_ROOT'] = str(uploads)
        self.save()
        with patch.dict(os.environ):
            deploy.configure(self.config)
            for directory in (other, self.root, self.config.parent, self.state / 'attachments', uploads):
                with self.subTest(directory=directory), self.assertRaises(deploy.DeploymentError):
                    deploy.render_iis(self.config, directory / 'web.config')
                self.assertFalse((directory / 'web.config').exists())
        self.assertEqual((other / 'index.html').read_text(), 'unchanged')

    def test_incompatible_schema_is_never_reversed(self):
        with patch('django.db.migrations.executor.MigrationExecutor') as executor:
            db = executor.return_value
            db.loader.applied_migrations = {('accounts', '0020')}
            db.loader.disk_migrations = {('accounts', '0019')}
            with self.assertRaisesRegex(deploy.DeploymentError, 'unknown'):
                deploy.schema_check(allow_pending=True)
            db.loader.applied_migrations = set()
            db.migration_plan.return_value = [('migration', False)]
            with self.assertRaisesRegex(deploy.DeploymentError, 'Schema differs'):
                deploy.schema_check()
            deploy.schema_check(allow_pending=True)
            db.migration_plan.return_value = [('migration', True)]
            with self.assertRaises(deploy.DeploymentError):
                deploy.schema_check(allow_pending=True)

    @patch('deploy.production.http.client.HTTPSConnection')
    def test_health_checks_login_and_css_and_recognises_only_backup_maintenance(self, connection):
        response = connection.return_value.getresponse.return_value
        response.status = 200
        response.read.side_effect = [b'csrfmiddlewaretoken', b'body {}']
        response.headers.get_content_type.return_value = 'text/css'
        self.assertTrue(deploy.probe_https('tickets.test'))
        self.assertEqual(connection.return_value.close.call_count, 2)
        for code, body in ((301, b''), (503, b'unavailable'), (200, b'unrelated site')):
            response.status = code
            response.read.side_effect = [body]
            with self.assertRaises(deploy.DeploymentError):
                deploy.probe_https('tickets.test')
        response.status = 503
        response.getheader.return_value = '60'
        response.read.side_effect = [b'A scheduled backup is in progress.']
        self.assertFalse(deploy.probe_https('tickets.test'))

    @patch('deploy.production.time.sleep')
    @patch('deploy.production.health')
    def test_startup_waits_for_worker_and_backup_while_manual_checks_return_promptly(self, health, sleep):
        health.side_effect = [OSError(), deploy.DeploymentError('waiting'), False, True, False]
        self.assertEqual(deploy.check_ready(1000), 0)
        self.assertEqual(sleep.call_count, 3)
        self.assertEqual(deploy.check_ready(None), 75)
        self.assertEqual(sleep.call_count, 3)

    def test_collectstatic_rejects_unrelated_content(self):
        public = self.state / 'staticfiles'
        public.mkdir()
        document = public / 'document'
        document.write_text('keep')
        with self.assertRaisesRegex(deploy.DeploymentError, 'unmanaged'):
            deploy.publish_assets(self.state)
        self.assertEqual(document.read_text(), 'keep')
