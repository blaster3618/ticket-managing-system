"""Keep the vendored wheel builder's name distinct from our own build host."""

import hashlib

DELVEWHEEL = 'Runtime/Python/Lib/site-packages/psycopg_binary-3.3.6.dist-info/DELVEWHEEL'
DELVEWHEEL_SHA = 'fcb6418c0b9349c6feee026a5bdd410855916a1bf1c8473822cab980751d56fe'


def host_view(name, data, lower):
    # The upstream Windows wheel was also built as runneradmin. All other scans see the original bytes.
    if name != DELVEWHEEL:
        return lower
    if hashlib.sha256(data).hexdigest() != DELVEWHEEL_SHA:
        raise ValueError('Unreviewed vendor build metadata')
    return lower.replace(b'runneradmin', b'[vendor]')
