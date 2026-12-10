"""Secure secret storage with a QSettings fallback.

The primary backend is the platform keyring exposed by the ``keyring``
package: macOS Keychain, Windows Credential Manager, or Linux Secret Service
when available.  If no keyring backend is usable, values fall back to QSettings
under an encoded namespace so callers can keep using one API.
"""

from __future__ import annotations

import base64
import importlib
import logging
from typing import Any

from PySide6.QtCore import QSettings

logger = logging.getLogger(__name__)

# The keyring entry of a secret: service SERVICE, account "<NAMESPACE>:<name>".
# RoomKit UI (until 0.5.0) used others: former_name moves its entries.
SERVICE = "roomkit assistant"
NAMESPACE = "roomkit-assistant"
FALLBACK_PREFIX = "room/secrets"
_DEFAULT_KEYRING = object()


class SecretStore:
    """Store secrets in the OS keyring, falling back to QSettings when needed."""

    def __init__(
        self,
        *,
        service: str = SERVICE,
        namespace: str = NAMESPACE,
        qsettings: QSettings | None = None,
        keyring_backend: Any = _DEFAULT_KEYRING,
    ) -> None:
        self._service = service
        self._namespace = namespace
        self._qs = qsettings or QSettings()
        self._keyring = _load_keyring() if keyring_backend is _DEFAULT_KEYRING else keyring_backend
        self._fallback_reason: str | None = None
        # Secrets the keyring would not give: an empty value read for one of
        # them says nothing about it (see delete_secret).
        self._unread: set[str] = set()
        if self._keyring is None:
            self._fallback_reason = "keyring package is unavailable"

    @property
    def is_secure(self) -> bool:
        """Return True while the keyring backend is available and has not failed."""
        return self._keyring is not None and self._fallback_reason is None

    @property
    def refused_reads(self) -> bool:
        """Whether a secret could not be read: it reads as empty, and is kept."""
        return bool(self._unread)

    @property
    def backend_name(self) -> str:
        """Return the active storage family: ``keyring`` or ``qsettings``."""
        return "keyring" if self.is_secure else "qsettings"

    @property
    def fallback_reason(self) -> str | None:
        """Return why QSettings fallback is active, if known."""
        return self._fallback_reason

    def get_secret(self, name: str, default: str = "") -> str:
        """Return a stored secret or *default* when no value exists.

        A fallback copy wins over the keyring: one only exists when the last
        write could not reach the keyring (a successful write removes it), so
        any keyring copy is older — reading it first would bring back a value
        the user replaced while the keyring was locked.
        """
        fallback = self._qs.value(self._fallback_key(name), None)
        if fallback is not None:
            self._migrate_fallback(name, str(fallback))
            return str(fallback)

        value = self._get_from_keyring(name)
        return default if value is None else value

    def _migrate_fallback(self, name: str, value: str) -> None:
        """Move a fallback copy into the keyring once it accepts writes again.

        Only tried while the keyring has not failed in this process, so a
        locked keyring is not asked to unlock on every read.
        """
        if self._keyring is None or self._fallback_reason is not None:
            return
        if self._set_in_keyring(name, value):
            self._qs.remove(self._fallback_key(name))
            self._qs.sync()

    def set_secret(self, name: str, value: str) -> None:
        """Store *value* for *name*.

        Empty strings are valid values.  Call :meth:`delete_secret` to remove a
        secret.
        """
        self._unread.discard(name)
        if self._set_in_keyring(name, value):
            self._qs.remove(self._fallback_key(name))
            self._qs.sync()
            return

        self._qs.setValue(self._fallback_key(name), value)
        self._qs.sync()
        logger.warning("Secret %r stored in QSettings fallback: %s", name, self._fallback_reason)

    def delete_secret(self, name: str) -> None:
        """Remove *name* from both keyring and fallback storage.

        Not one the keyring refused to read in this process (macOS, when the
        user denies access): Settings showed it empty, and saving them would
        delete a key the user never saw.  It is kept until it can be read.
        """
        if name in self._unread:
            logger.warning("Secret %r kept: the keyring refused to read it", name)
            return
        self._delete_from_keyring(name)
        self._qs.remove(self._fallback_key(name))
        self._qs.sync()

    def _account(self, name: str) -> str:
        return f"{self._namespace}:{name}"

    def _fallback_key(self, name: str) -> str:
        return fallback_key(self._account(name))

    def _get_from_keyring(self, name: str) -> str | None:
        if self._keyring is None:
            return None
        try:
            value = self._keyring.get_password(self._service, self._account(name))
        except Exception as exc:
            self._unread.add(name)
            self._mark_fallback(exc)
            return None
        self._unread.discard(name)
        return str(value) if value is not None else None

    def _set_in_keyring(self, name: str, value: str) -> bool:
        if self._keyring is None:
            return False
        try:
            self._keyring.set_password(self._service, self._account(name), value)
        except Exception as exc:
            self._mark_fallback(exc)
            return False
        self._fallback_reason = None
        return True

    def _delete_from_keyring(self, name: str) -> None:
        if self._keyring is None:
            return
        try:
            self._keyring.delete_password(self._service, self._account(name))
        except Exception as exc:
            logger.debug("SecretStore keyring delete failed for %r: %s", name, exc)

    def _mark_fallback(self, exc: Exception) -> None:
        self._fallback_reason = f"{type(exc).__name__}: {exc}"
        logger.debug("SecretStore keyring backend unavailable", exc_info=True)


def fallback_key(account: str) -> str:
    """The QSettings key a secret's fallback copy is kept under."""
    token = base64.urlsafe_b64encode(account.encode("utf-8")).decode("ascii").rstrip("=")
    return f"{FALLBACK_PREFIX}/{token}"


def fallback_account(key: str) -> str | None:
    """The account a fallback key was made from (:func:`fallback_key`), or None."""
    prefix = f"{FALLBACK_PREFIX}/"
    if not key.startswith(prefix):
        return None
    token = key[len(prefix) :]
    try:
        raw = base64.urlsafe_b64decode(token + "=" * (-len(token) % 4))
        return raw.decode("utf-8")
    except (ValueError, UnicodeDecodeError):
        return None


_default_store: SecretStore | None = None


def get_secret_store() -> SecretStore:
    """Return the process-wide default secret store."""
    global _default_store
    if _default_store is None:
        _default_store = SecretStore()
    return _default_store


def reset_secret_store_for_tests() -> None:
    """Clear the process-wide store singleton."""
    global _default_store
    _default_store = None


def set_secret_store_for_tests(store: SecretStore | None) -> None:
    """Replace the process-wide store singleton for tests."""
    global _default_store
    _default_store = store


def _load_keyring() -> Any | None:
    try:
        return importlib.import_module("keyring")
    except ImportError:
        return None
