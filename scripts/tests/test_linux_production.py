"""Verify the shipped Linux files agree without starting any services."""

from configparser import ConfigParser
import os
from pathlib import Path
import shlex
import tempfile
import unittest
from unittest.mock import patch

from config.runtime_guard import AlreadyRunning, single_instance

LINUX = Path(__file__).resolve().parents[2] / 'deploy/linux'


class LinuxProductionTests(unittest.TestCase):
    def test_unit_keeps_the_supervisor_and_private_config_separate(self):
        unit = ConfigParser(interpolation=None)
        unit.read(LINUX / 'ticket-portal.service.example')
        service = unit['Service']
        self.assertEqual(service['User'], 'ticket-portal')
        self.assertEqual(service['Group'], 'ticket-portal')
        self.assertEqual(service['Restart'], 'on-failure')
        self.assertEqual(service['KillMode'], 'mixed')
        self.assertEqual(unit['Unit']['ConditionPathExists'], '!/etc/ticket-portal/maintenance')
        self.assertEqual(unit['Install']['WantedBy'], 'multi-user.target')
        self.assertEqual(
            shlex.split(service['ExecStart']),
            [
                service['WorkingDirectory'] + '/.venv/bin/python',
                '-B',
                '-m',
                'deploy.production',
                '--config',
                '/etc/ticket-portal/production.env',
                'run',
            ],
        )
        self.assertEqual(service['ReadWritePaths'], '/var/lib/ticket-portal')

    def test_caddy_serves_only_static_and_matches_loopback(self):
        config = dict(
            line.split('=', 1)
            for line in (LINUX / 'production.env.example').read_text().splitlines()
            if line and not line.startswith('#')
        )
        site = (LINUX / 'Caddyfile.example').read_text()
        self.assertIn(config['DJANGO_ALLOWED_HOSTS'] + ' {', site)
        self.assertEqual(config['PORTAL_BASE_URL'], 'https://' + config['DJANGO_ALLOWED_HOSTS'])
        self.assertEqual(config['DJANGO_SETTINGS_MODULE'], 'config.production')
        self.assertEqual(config['DJANGO_TRUST_PROXY_SSL'], '1')
        self.assertEqual(config['PORTAL_MAIL_PAUSED'], '1')
        self.assertIn('handle_path /static/*', site)
        self.assertEqual(
            [line.strip() for line in site.splitlines() if line.strip().startswith('root ')],
            ['root * ' + config['PORTAL_STATE_DIR'] + '/staticfiles'],
        )
        self.assertIn('reverse_proxy 127.0.0.1:' + config['PORTAL_PORT'], site)

    @unittest.skipUnless(os.name == 'posix', 'POSIX file lock')
    def test_service_and_manual_launch_share_lock_even_with_different_temp_dirs(self):
        with (
            tempfile.TemporaryDirectory() as directory,
            patch.dict(os.environ, DJANGO_SETTINGS_MODULE='config.production', PORTAL_STATE_DIR=directory),
        ):
            with single_instance('example'), patch('tempfile.gettempdir', return_value='/unavailable-dir'):
                with self.assertRaises(AlreadyRunning), single_instance('example'):
                    self.fail('Duplicate supervisor')
            self.assertTrue(list(Path(directory).glob('*.lock')))
