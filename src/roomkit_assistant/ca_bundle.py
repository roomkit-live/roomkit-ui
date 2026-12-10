"""Root certificates for HTTPS when this Python's OpenSSL finds none — leaf.

The macOS build runs python.org's Python. Its OpenSSL looks for certificates
in the framework it was built in (``.../Python.framework/.../etc/openssl``),
a folder no Mac the app is installed on has, and never reads the keychain.
Every connection left to OpenSSL's defaults then failed with
CERTIFICATE_VERIFY_FAILED: the model downloads (urllib) and the websockets of
roomkit's realtime providers and TTS. httpx brings certifi's bundle itself.

So when OpenSSL's default file and folder both miss, and the user set neither
``SSL_CERT_FILE`` nor ``SSL_CERT_DIR``, ``SSL_CERT_FILE`` points at certifi's
bundle. OpenSSL reads it each time a context loads its defaults, so it must be
set before the first connection, not before the first import. A Python that
finds a store keeps it, roots an administrator added included.
"""

from __future__ import annotations

import os
import ssl
from collections.abc import Mapping, MutableMapping

# (variable, bundle) apply() set, so a child's environment can shed it.
_applied: tuple[str, str] | None = None


def needs_bundle(paths: ssl.DefaultVerifyPaths, env: Mapping[str, str]) -> bool:
    """Whether OpenSSL would verify against nothing, the user having chosen nothing."""
    if env.get(paths.openssl_cafile_env) or env.get(paths.openssl_capath_env):
        return False
    return paths.cafile is None and paths.capath is None


def apply(
    paths: ssl.DefaultVerifyPaths | None = None,
    environ: MutableMapping[str, str] = os.environ,
) -> str | None:
    """Point ``SSL_CERT_FILE`` at certifi's bundle if OpenSSL finds no store.

    Returns the bundle's path when it was set, None when nothing changed.
    """
    global _applied
    if paths is None:
        paths = ssl.get_default_verify_paths()
    if not needs_bundle(paths, environ):
        return None
    import certifi

    bundle = certifi.where()
    environ[paths.openssl_cafile_env] = bundle
    _applied = (paths.openssl_cafile_env, bundle)
    return bundle


def applied() -> str | None:
    """The bundle :func:`apply` set for this process, or None."""
    return _applied[1] if _applied else None


def drop_from(env: MutableMapping[str, str]) -> None:
    """Remove from a child's *env* the variable the app set for itself.

    A child has its own trust store (a Go CLI, a Homebrew Python): it gets the
    environment it would have had, and a user's own ``SSL_CERT_FILE`` stays.
    """
    if _applied is not None and env.get(_applied[0]) == _applied[1]:
        del env[_applied[0]]
