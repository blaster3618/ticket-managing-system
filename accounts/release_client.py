"""Read public stable GitHub releases and verify signed installer bytes before serving them."""

import base64
import hashlib
import json
import re
import tempfile
import time
from contextlib import ExitStack
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

_API = 'https://api.github.com/repos/'
_ASSET_HOSTS = {
    'release-assets.githubusercontent.com',
    'objects.githubusercontent.com',
    'github-releases.githubusercontent.com',
}
_NUMBER = r'(0|[1-9][0-9]{0,8})'
_VERSION = re.compile(rf'{_NUMBER}\.{_NUMBER}\.{_NUMBER}(-preview)?')
_MAX_INSTALLER = 256 * 1024 * 1024


class ReleaseError(Exception):
    """The release service or download is unavailable."""


class InvalidRelease(ReleaseError):
    """The release failed a validation or integrity check."""


def valid_repository(value):
    return (
        isinstance(value, str)
        and re.fullmatch(r'[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,37}[a-zA-Z0-9])?/[a-zA-Z0-9_.-]{1,100}', value) is not None
        and '--' not in value.split('/')[0]
        and value.split('/')[1] not in ('.', '..')
    )


def version_key(text):
    match = _VERSION.fullmatch(text) if isinstance(text, str) else None
    if not match:
        raise InvalidRelease('Invalid software version.')
    return (*map(int, match.groups()[:3]), int(match[4] is None))


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _open(url, asset, deadline):
    # No environment proxies, cookies, authentication handlers or automatic redirects.
    opener = build_opener(ProxyHandler({}), _NoRedirect())
    headers = {
        'User-Agent': 'TicketSupport-ReleaseCheck',
        'Accept': 'application/octet-stream' if asset else 'application/vnd.github+json',
    }

    def request(target):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise ReleaseError('Release request timed out.')
        return opener.open(Request(target, headers=headers), timeout=min(8, remaining))

    try:
        return request(url)
    except HTTPError as error:
        with error:
            if not asset or error.code not in (301, 302, 303, 307, 308):
                raise
            location = error.headers.get('Location', '')
            target = urlsplit(location)
            if target.scheme != 'https' or target.netloc not in _ASSET_HOSTS or target.fragment:
                raise InvalidRelease('Invalid release asset redirect.') from None
    # GitHub delivers release assets through a single temporary HTTPS URL.
    return request(location)


def _fetch(url, limit, deadline, *, asset=False, allow_missing=False, output=None):
    try:
        with _open(url, asset, deadline) as response:
            if response.status != 200:
                raise InvalidRelease('Unexpected release response.')
            digest = hashlib.sha256()
            data = bytearray()
            size = 0
            while chunk := response.read1(64 * 1024):
                size += len(chunk)
                if time.monotonic() > deadline:
                    raise ReleaseError('Release request timed out.')
                if size > limit:
                    raise InvalidRelease('Release response exceeded the size limit.')
                if output:
                    digest.update(chunk)
                    output.write(chunk)
                else:
                    data.extend(chunk)
            if output:
                if size != limit:
                    raise InvalidRelease('Incorrect installer size.')
                return digest.hexdigest()
            return bytes(data)
    except HTTPError as error:
        error.close()
        if allow_missing and error.code == 404:
            return None
        raise ReleaseError('Release service unavailable.') from None
    except (OSError, HTTPException, ValueError):
        raise ReleaseError('Unable to retrieve release data.') from None


def _unique_keys(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise InvalidRelease('Duplicate release field.')
    return result


def _object(raw):
    try:
        obj = json.loads(raw.decode('utf-8'), object_pairs_hook=_unique_keys)
    except (ValueError, RecursionError):
        raise InvalidRelease('Invalid release metadata.') from None
    if not isinstance(obj, dict):
        raise InvalidRelease('Invalid release metadata.')
    return obj


def _verify(raw, signature, public_key):
    try:
        from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    except ImportError:
        raise ReleaseError('Release signature verification unavailable.') from None
    try:
        key = Ed25519PublicKey.from_public_bytes(base64.b64decode(public_key, validate=True))
        key.verify(base64.b64decode(signature.strip(), validate=True), raw)
    except (InvalidSignature, UnsupportedAlgorithm, ValueError, TypeError):
        raise InvalidRelease('Release signature verification failed.') from None


def _asset_url(repository, version, filename):
    return f'https://github.com/{repository}/releases/download/v{version}/{filename}'


def _manifest(repository, version, assets, public_key, deadline):
    filename = f'TicketSupportSetup-{version}-x64.exe'
    limits = {filename: _MAX_INSTALLER, 'release-manifest.json': 16384, 'release-manifest.sig': 256}
    if not isinstance(assets, list):
        raise InvalidRelease('Missing release assets.')
    sizes = {}
    for asset in assets:
        name = asset.get('name') if isinstance(asset, dict) else None
        if not isinstance(name, str) or name not in limits:
            continue
        size = asset.get('size')
        if name in sizes or asset.get('state') != 'uploaded' or type(size) is not int or not 0 < size <= limits[name]:
            raise InvalidRelease('Invalid release asset.')
        sizes[name] = size
    if sizes.keys() != limits.keys():
        raise InvalidRelease('Missing release files.')

    def read(name):
        data = _fetch(_asset_url(repository, version, name), sizes[name], deadline, asset=True)
        if len(data) != sizes[name]:
            raise InvalidRelease('Incorrect release asset size.')
        return data

    raw = read('release-manifest.json')
    _verify(raw, read('release-manifest.sig'), public_key)
    manifest = _object(raw)
    digest = manifest.get('sha256')
    if (
        manifest.keys() != {'repository', 'version', 'file', 'size', 'sha256'}
        or manifest['repository'] != repository
        or manifest['version'] != version
        or manifest['file'] != filename
        or type(manifest['size']) is not int
        or manifest['size'] != sizes[filename]
        or not isinstance(digest, str)
        or not re.fullmatch('[0-9a-f]{64}', digest)
    ):
        raise InvalidRelease('Signed manifest does not match this release.')
    return {'verified': True, 'filename': filename, 'sha256': digest, 'size': sizes[filename]}


def latest(repository, public_key, *, deadline=None):
    """Check a public repository. A missing signing key permits notifications only."""
    if not valid_repository(repository):
        raise InvalidRelease('Invalid release repository.')
    endpoint = _API + repository
    if deadline is None:
        deadline = time.monotonic() + 20
    raw = _fetch(endpoint + '/releases/latest', 1024 * 1024, deadline, allow_missing=True)
    if raw is None:
        repo = _object(_fetch(endpoint, 128 * 1024, deadline))
        if repo.get('private') is not False or str(repo.get('full_name')).lower() != repository.lower():
            raise InvalidRelease('Unable to confirm public repository.')
        return None

    release = _object(raw)
    tag = release.get('tag_name')
    if not isinstance(tag, str) or not tag.startswith('v') or not version_key(tag[1:])[-1]:
        raise InvalidRelease('Expected a stable release tag.')
    if release.get('draft') is not False or release.get('prerelease') is not False:
        raise InvalidRelease('Expected a published stable release.')
    version = tag[1:]
    notes = release.get('body')
    # PostgreSQL text and UTF-8 templates cannot represent NULs or unpaired surrogates.
    notes = re.sub(r'[\x00\ud800-\udfff]', '\ufffd', notes[:8000]) if isinstance(notes, str) else ''
    result = {
        'version': version,
        'url': f'https://github.com/{repository}/releases/tag/{tag}',
        'notes': notes,
        'verified': False,
    }
    if public_key:
        result.update(_manifest(repository, version, release.get('assets'), public_key, deadline))
    return result


def download(repository, public_key, release):
    """Recheck the approved release, spool it privately and return only a verified file."""
    if not public_key or not isinstance(release, dict) or release.get('verified') is not True:
        raise InvalidRelease('A verified release is required.')
    # Leave time for the backup lock before its 60-second acquisition timeout.
    deadline = time.monotonic() + 45
    current = latest(repository, public_key, deadline=deadline)
    if not current or any(current[field] != release.get(field) for field in ('version', 'filename', 'size', 'sha256')):
        raise InvalidRelease('Release changed. Check for updates again.')
    url = _asset_url(repository, current['version'], current['filename'])
    try:
        with ExitStack() as stack:
            output = stack.enter_context(tempfile.TemporaryFile())
            digest = _fetch(url, current['size'], deadline, asset=True, output=output)
            if digest != current['sha256']:
                raise InvalidRelease('Installer checksum mismatch.')
            output.seek(0)
            stack.pop_all()
            return output
    except OSError:
        raise ReleaseError('Unable to prepare the download.') from None
