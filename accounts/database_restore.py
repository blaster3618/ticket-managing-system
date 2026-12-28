"""Restore portal data without executing SQL supplied by a backup."""

from contextlib import ExitStack
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from django import forms
from django.conf import settings
from django.contrib.sessions.models import Session
from django.db import connection, transaction
from django.views.decorators.debug import sensitive_variables

from config.maintenance import exclusive_access
from mail_integration.configuration import read_configuration, save_configuration
from mail_integration.services import allow_request
from scripts import recovery, weekly_backup
from scripts.restore_data import restore_tables
from .models import ActivityLog, User


class RestoreUnavailable(ValueError):
    """A restore condition that can be explained without exposing private data."""


class RestoreForm(forms.Form):
    backup = forms.FileField(label='Encrypted backup (.age)', widget=forms.FileInput(attrs={'accept': '.age'}))
    identity = forms.FileField(label='Matching recovery key (backup-identity.txt)')
    current_password = forms.CharField(
        strip=False, widget=forms.PasswordInput(attrs={'autocomplete': 'current-password'})
    )
    confirmation = forms.CharField(label='Type RESTORE to confirm')

    def __init__(self, user, upload, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        if not upload:
            del self.fields['backup']

    def clean_backup(self):
        backup = self.cleaned_data['backup']
        if not backup.name.endswith('.age') or backup.read(22) != b'age-encryption.org/v1\n':
            raise forms.ValidationError('Choose an encrypted .age backup downloaded from the portal.')
        backup.seek(0)
        return backup

    def clean_identity(self):
        file = self.cleaned_data['identity']
        if file.size <= 16384:
            keys = [line.strip() for line in file.read().splitlines() if line.strip() and not line.startswith(b'#')]
            if keys and all(re.fullmatch(rb'AGE-SECRET-KEY-1[A-Z0-9]{58}', key) for key in keys):
                return b'\n'.join(keys) + b'\n'
        raise forms.ValidationError('Choose the original backup-identity.txt file for this backup.')

    def clean_current_password(self):
        if not allow_request(f'database-restore:{self.user.pk}'):
            raise forms.ValidationError('Too many restore attempts. Wait 15 minutes and try again.')
        if not self.user.check_password(self.cleaned_data['current_password']):
            raise forms.ValidationError('Enter your current administrator password.')

    def clean_confirmation(self):
        if self.cleaned_data['confirmation'] != 'RESTORE':
            raise forms.ValidationError('Type RESTORE exactly as shown.')


def recover_files(source, destination, rollback):
    # Storage keys are immutable. Keep newer files for rollback and never replace an existing file.
    for file in source.iterdir():
        target = destination / file.name
        if target.exists() or target.is_symlink():
            if target.is_symlink() or recovery.digest(target) != recovery.digest(file):
                raise RestoreUnavailable('Restore failed. An attachment has different contents on this host.')
            continue
        with file.open('rb') as incoming, target.open('xb') as outgoing:
            rollback.callback(target.unlink, missing_ok=True)
            shutil.copyfileobj(incoming, outgoing)
            outgoing.flush()
            os.fsync(outgoing.fileno())


@sensitive_variables()
def restore_database(user, runtime, archive, data):
    project = settings.BASE_DIR
    config = weekly_backup.configuration(project, runtime)
    state = config.mail_settings.parent
    state.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=state, prefix='restore-', ignore_cleanup_errors=True) as folder:
        temp = Path(folder)
        if archive is None:
            archive = temp / 'upload.age'
            with archive.open('xb') as output:
                for chunk in data['backup'].chunks():
                    output.write(chunk)
        subprocess.run(
            [str(config.age), '--decrypt', '--identity', '-', '--output', str(temp / 'backup.tar'), str(archive)],
            input=data['identity'],
            check=True,
            stderr=subprocess.DEVNULL,
        )
        root, manifest = recovery.unpack_backup(temp)
        if set(manifest['tables']) != {*connection.introspection.django_table_names(), 'django_migrations'}:
            raise RestoreUnavailable(
                'Restore failed. Use a backup from the same portal version and a dedicated database.'
            )
        files = root / 'attachments'
        files.mkdir(exist_ok=True)
        with exclusive_access(connection):
            if not User.objects.filter(
                pk=user.pk, is_active=True, is_superuser=True, must_change_password=False, password=user.password
            ).exists():
                raise RestoreUnavailable('Administrator access changed. Sign in again before restoring.')
            # Keep this lock from the safety snapshot through the transaction commit.
            safety = weekly_backup.run_backup(project, runtime, connection=connection)
            mail, error = read_configuration()
            if error:
                raise RestoreUnavailable('Check the current email configuration before restoring.')
            with ExitStack() as rollback, transaction.atomic():
                restore_tables(connection, config.pg_bin, root / 'database.dump', set(manifest['tables']))
                database = connection.settings_dict['NAME']
                if recovery.database_state(database, session=connection.connection) != manifest['tables']:
                    raise ValueError('Restored data differs from the backup manifest.')
                recovery.checked_attachments(files, database, session=connection.connection)
                admins = User.objects.filter(is_active=True, is_superuser=True).only('password')
                if not any(admin.has_usable_password() for admin in admins):
                    raise RestoreUnavailable('This backup has no active administrator. Choose a later backup.')
                recover_files(files, config.files, rollback)
                Session.objects.all().delete()
                # The initiating account may be absent or have a different ID in the restored data.
                ActivityLog.objects.create(
                    actor_name=user.username,
                    action='database_restore',
                    target_type='backup',
                    target_id=archive.name,
                    details={'safety_backup': safety.name},
                )
                save_configuration({**mail, 'PORTAL_MAIL_ENABLED': False})
                transaction.on_commit(rollback.pop_all)
