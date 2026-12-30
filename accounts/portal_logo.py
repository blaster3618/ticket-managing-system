"""The host's default sidebar logo. A group's own photo always takes priority."""

from pathlib import Path
from tempfile import NamedTemporaryFile

from django import forms
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods, require_safe

from .audit import record
from .company_photos import clean_company_photo, photo_response


class PortalLogoForm(forms.Form):
    logo = forms.FileField(
        label='Logo image',
        help_text='Choose a PNG, JPEG or WebP image up to 5 MB and 16 million pixels.',
        widget=forms.FileInput(attrs={'accept': 'image/png,image/jpeg,image/webp'}),
    )

    def clean_logo(self):
        return clean_company_photo(self.cleaned_data['logo'])


def has_portal_logo():
    path = settings.PORTAL_LOGO_FILE
    try:
        return path is not None and path.is_file() and not path.is_symlink()
    except OSError:
        return False


@login_required
@require_safe
def portal_logo(request):
    if not has_portal_logo():
        raise Http404
    try:
        with settings.PORTAL_LOGO_FILE.open('rb') as source:
            # The shared photo validator produces at most a 512 x 512 RGBA PNG.
            data = source.read(2 * 1024 * 1024)
    except OSError as error:
        raise Http404 from error
    if not data.startswith(b'\x89PNG\r\n\x1a\n'):
        raise Http404
    return photo_response(data)


def save_logo(data):
    path = settings.PORTAL_LOGO_FILE
    if path is None:
        raise OSError('Logo storage is disabled.')
    if data is None:
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with NamedTemporaryFile(dir=path.parent, prefix='.portal-logo-', delete=False) as output:
            temporary = Path(output.name)
            output.write(data)
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


@login_required
@require_http_methods(['GET', 'POST'])
def portal_logo_settings(request):
    if not request.user.is_active or not request.user.is_superuser:
        raise PermissionDenied
    form = PortalLogoForm()
    if request.method == 'POST':
        action = request.POST.get('action', 'save')
        remove = action == 'remove' and not request.FILES
        if not remove:
            form = PortalLogoForm(request.POST, request.FILES)
        if remove or (form.is_valid() and action == 'save'):
            try:
                save_logo(None if remove else form.cleaned_data['logo'])
            except OSError:
                messages.error(request, 'The logo could not be updated. Check the portal’s storage permissions.')
            else:
                record(
                    'configuration_changed', actor=request.user, target_type='portal_logo', details={'action': action}
                )
                messages.success(request, 'Default portal logo removed.' if remove else 'Default portal logo saved.')
                return redirect('portal_logo_settings')
        elif action != 'save':
            form.add_error(None, 'Choose either a replacement image or removal.')
    return render(request, 'accounts/portal_logo.html', {'form': form})
