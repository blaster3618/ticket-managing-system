from django import forms
from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from .configuration import MAIL_KEYS, MailSettings, settings


folder_validator = RegexValidator(
    r'[\x00-\x1f\x7f]', 'Folder names cannot contain control characters.', inverse_match=True
)


class EmailConfigurationForm(forms.Form):
    PORTAL_MAIL_ENABLED = forms.BooleanField(required=False, label='Enable automatic email')
    MAIL_FROM = forms.EmailField(label='Sending address', help_text='Use an address authorised by your email provider.')
    MAIL_SUPPORT_ADDRESS = forms.EmailField(
        required=False,
        label='Support notification address',
        help_text='Receives notifications for cases without an assigned support owner.',
    )
    PORTAL_BASE_URL = forms.URLField(
        label='Portal address',
        assume_scheme='https',
        help_text=(
            'The address customers use to open the portal. Use HTTPS; localhost links only work on the host computer.'
        ),
    )
    MAIL_SENT_FOLDER = forms.CharField(max_length=200, label='Sent folder', validators=[folder_validator])

    def __init__(self, *args, **kwargs):
        self.current = settings.snapshot()
        initial = {
            key: getattr(self.current, key) for key in MAIL_KEYS if not key.endswith(('_PASSWORD', '_OAUTH2_TOKEN'))
        }
        # The host pause overrides sending, but must not erase the saved enable choice.
        initial['PORTAL_MAIL_ENABLED'] = self.current.values.get('PORTAL_MAIL_ENABLED', initial['PORTAL_MAIL_ENABLED'])
        super().__init__(*args, initial=initial, **kwargs)
        for prefix in ('MAIL_SMTP_', 'MAIL_IMAP_', 'MAIL_SUPPORT_IMAP_'):
            self.fields[prefix + 'HOST'] = forms.RegexField(
                r'^[A-Za-z0-9][A-Za-z0-9.-]*$',
                max_length=253,
                required=False,
                label='Server hostname',
                error_messages={'invalid': 'Enter a hostname without a scheme, path or port.'},
            )
            self.fields[prefix + 'PORT'] = forms.IntegerField(min_value=1, max_value=65535, label='Port')
            self.fields[prefix + 'SECURITY'] = forms.ChoiceField(
                choices=[('ssl', 'SSL/TLS'), ('starttls', 'STARTTLS')], label='Security'
            )
            self.fields[prefix + 'USER'] = forms.CharField(max_length=254, required=False, label='Username')
            for name, label in [('PASSWORD', 'Password'), ('OAUTH2_TOKEN', 'OAuth access token (optional)')]:
                self.fields[prefix + name] = forms.CharField(
                    max_length=4096,
                    required=False,
                    strip=False,
                    label=label,
                    widget=forms.PasswordInput(attrs={'autocomplete': 'new-password'}),
                    help_text='Leave blank to keep the saved credential. Enter a new password or token to replace it.',
                )
            if prefix != 'MAIL_SMTP_':
                self.fields[prefix + 'FOLDER'] = forms.CharField(
                    max_length=200, label='Inbox folder', validators=[folder_validator]
                )
        self.fields['MAIL_TRUSTED_AUTHSERV'] = forms.CharField(
            max_length=253,
            required=False,
            label='Trusted authentication server',
            help_text='Keep blank unless your mail administrator provides this value.',
        )

        for name, field in self.fields.items():
            if field.required or name == 'MAIL_SMTP_HOST':
                field.label += ' *'

    @property
    def sections(self):
        groups = [
            ('General', ['PORTAL_MAIL_ENABLED', 'MAIL_FROM', 'MAIL_SUPPORT_ADDRESS', 'PORTAL_BASE_URL']),
            (
                'Outgoing mail (SMTP)',
                ['MAIL_SMTP_' + key for key in ('HOST', 'PORT', 'SECURITY', 'USER', 'PASSWORD', 'OAUTH2_TOKEN')],
            ),
            (
                'Incoming mail and Sent copies (optional)',
                [
                    'MAIL_IMAP_' + key
                    for key in ('HOST', 'PORT', 'SECURITY', 'USER', 'PASSWORD', 'OAUTH2_TOKEN', 'FOLDER')
                ]
                + ['MAIL_SENT_FOLDER'],
            ),
            (
                'Additional support inbox (optional)',
                [
                    'MAIL_SUPPORT_IMAP_' + key
                    for key in ('HOST', 'PORT', 'SECURITY', 'USER', 'PASSWORD', 'OAUTH2_TOKEN', 'FOLDER')
                ]
                + ['MAIL_TRUSTED_AUTHSERV'],
            ),
        ]
        return [(title, [self[name] for name in names]) for title, names in groups]

    def clean(self):
        data = super().clean()
        values = {key: getattr(self.current, key) for key in MAIL_KEYS}
        values.update(data)
        for prefix in ('MAIL_SMTP_', 'MAIL_IMAP_', 'MAIL_SUPPORT_IMAP_'):
            password, token = prefix + 'PASSWORD', prefix + 'OAUTH2_TOKEN'
            supplied = bool(data.get(password) or data.get(token))
            changed = any(data.get(prefix + key) != getattr(self.current, prefix + key) for key in ('HOST', 'USER'))
            if data.get(password) and data.get(token):
                self.add_error(password, 'Enter a password or an OAuth token, not both.')
            elif not supplied and not changed:
                values[password], values[token] = getattr(self.current, password), getattr(self.current, token)
            elif not supplied and changed and data.get(prefix + 'HOST') and data.get(prefix + 'USER'):
                self.add_error(password, 'Enter the credential again when changing the server or username.')
            if not data.get(prefix + 'USER'):
                values[password] = values[token] = ''
        values['PORTAL_BASE_URL'] = str(values['PORTAL_BASE_URL']).rstrip('/')
        if not self.errors:
            from .apps import mail_configuration
            from .services import portal_url

            try:
                portal_url('/', mail_settings=MailSettings(values))
            except (ValidationError, ValueError) as error:
                self.add_error('PORTAL_BASE_URL', error)
            for error in mail_configuration(values=MailSettings(values)):
                self.add_error(None, error.msg)
        self.values = values
        return data
