"""Narrowly identify reviewed upstream metadata and parser constants by file and hash."""

import hashlib

DELVEWHEEL = 'Runtime/Python/Lib/site-packages/psycopg_binary-3.3.6.dist-info/DELVEWHEEL'
CRYPTO_BINDING = 'Runtime/Python/Lib/site-packages/cryptography/hazmat/bindings/_rust.pyd'
RUNNER_BUILDS = {
    DELVEWHEEL: 'fcb6418c0b9349c6feee026a5bdd410855916a1bf1c8473822cab980751d56fe',
    CRYPTO_BINDING: '2ae1a27cbab160132751b03aea62b83a397ba1c050e17e786204c1061dc3468b',
}
SSH_PARSER = 'Runtime/Python/Lib/site-packages/cryptography/hazmat/primitives/serialization/ssh.py'
SSH_SHA = 'b01d1b8c833108619e39c1714eb178ad159d65a463f7d95c89dd36b8b5f9f9fd'


def credential_view(name, data):
    if name != SSH_PARSER:
        return data
    if hashlib.sha256(data).hexdigest() != SSH_SHA:
        raise ValueError('Unreviewed SSH parser')
    # The parser declares the opening delimiter with no key material.
    return data.replace(b'-----BEGIN OPENSSH ' + b'PRIVATE KEY-----', b'[delimiter]', 1)


def host_view(name, data, lower):
    # These two upstream wheels embed runneradmin in build paths. Other scans see the original bytes.
    if name not in RUNNER_BUILDS:
        return lower
    if hashlib.sha256(data).hexdigest() != RUNNER_BUILDS[name]:
        raise ValueError('Unreviewed vendor build metadata')
    return lower.replace(b'runneradmin', b'[vendor]')
