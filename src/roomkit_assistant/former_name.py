"""The one-time move off RoomKit UI, the app's name until 0.5.0.

Every name the app persisted under changed with its own: the data folder
(``paths.former_data_dir``), the QSettings store (organization "RoomKit",
application "RoomKit UI"), the keyring service ("RoomKit UI") and the account
prefix of each secret ("roomkit-ui:").  ``app.main`` moves them before
anything reads them, in two calls:

- :func:`move_data_folder` first, before logging: on Linux and Windows the
  log folder is inside the data folder, and creating it would make the move
  find the new folder already there.
- :func:`migrate` then: the settings, the secrets' fallback copies, the
  keyring entries, and the caches the move left stale.

Every step can run again: the folder moves only when the new one is absent
(both there: the new one is kept), the settings are copied only into an
empty store and the old one is left in place, and each secret is read,
written under the new name, read back, and only then deleted from the old
one.  A secret value is never logged.

The keyring entries are moved in one pass at startup, all together: on macOS
an app with another identity than the one that saved them (the built app,
renamed) makes the keychain ask for each one.  A refusal ends the pass: what
is left is asked again at the next start, three starts at most, then left
under the old service.
"""

from __future__ import annotations

import json
import logging
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

from PySide6.QtCore import QSettings

from roomkit_assistant import paths, secret_store
from roomkit_assistant.features import DISTRIBUTION
from roomkit_assistant.settings import stored_secret_names

logger = logging.getLogger(__name__)

FORMER_ORGANIZATION = "RoomKit"
FORMER_APPLICATION = "RoomKit UI"
FORMER_SERVICE = "RoomKit UI"
FORMER_NAMESPACE = "roomkit-ui"
# The telemetry service name's default until 0.5.0 (settings.otlp_service_name).
_FORMER_SERVICE_NAME = "roomkit-ui"

# Kept in the new store: the keyring move is done, or how many starts tried it.
_KEYRING_MOVED = "former_name/keyring_moved"
_KEYRING_TRIES = "former_name/keyring_tries"
_MAX_TRIES = 3

_DEFAULT_KEYRING = object()


def move_data_folder() -> tuple[int, str] | None:
    """Rename the former data folder to the new one, when only it exists.

    Returns what to log, as ``(level, message)``: this runs before logging
    is set up.  None when there was nothing to move.
    """
    old, new = paths.former_data_dir(), paths.data_dir()
    if not old.is_dir():
        return None
    if _holds_only_rebuilt(new):
        # An earlier start of the renamed app rendered its icons there before
        # anything of the user's: nothing to keep, rebuilt on demand.
        shutil.rmtree(new, ignore_errors=True)
    if new.exists():
        return (
            logging.WARNING,
            f"Kept {new}: {old}, from before the app was renamed, stays where it is",
        )
    try:
        new.parent.mkdir(parents=True, exist_ok=True)
        old.rename(new)
    except OSError as exc:
        return logging.ERROR, f"Could not move {old} to {new}: {exc}"
    return logging.INFO, f"Moved {old} to {new}"


def _holds_only_rebuilt(folder: Path) -> bool:
    """Whether *folder* is a directory holding only what the app rebuilds
    (``paths.REBUILT``, and Finder's .DS_Store)."""
    try:
        return folder.is_dir() and all(
            child.name in paths.REBUILT or child.name == ".DS_Store" for child in folder.iterdir()
        )
    except OSError:
        return False


def migrate(*, keyring_backend: Any = _DEFAULT_KEYRING) -> None:
    """Move the settings, then the secrets, then drop stale caches.

    Never raises: a step that fails is logged and the app starts with what
    the others moved.
    """
    old = _settings_store(FORMER_ORGANIZATION, FORMER_APPLICATION)
    new = _settings_store(paths.SETTINGS_ORGANIZATION, paths.SETTINGS_APPLICATION)
    keyring = (
        secret_store._load_keyring() if keyring_backend is _DEFAULT_KEYRING else keyring_backend
    )
    steps: tuple[tuple[str, Callable[[], None]], ...] = (
        ("settings", lambda: _copy_settings(old, new)),
        ("secrets kept in the settings", lambda: _move_fallback_secrets(old, new)),
        ("keyring entries", lambda: _move_keyring_secrets(old, new, keyring)),
        ("stale caches", _drop_former_caches),
    )
    for what, step in steps:
        try:
            step()
        except Exception:
            logger.exception("Could not move the %s of RoomKit UI", what)


def _settings_store(organization: str, application: str) -> QSettings:
    """One store alone: on macOS the fallbacks add the system's own keys."""
    qs = QSettings(QSettings.defaultFormat(), QSettings.Scope.UserScope, organization, application)
    qs.setFallbacksEnabled(False)
    return qs


def _copy_settings(old: QSettings, new: QSettings) -> None:
    """Copy every key of the former store into the new one, when it is empty."""
    keys = old.allKeys()
    if not keys or new.allKeys():
        return
    rewrite = _path_rewriter()
    for key in keys:
        new.setValue(key, rewrite(old.value(key)))
    if new.value("room/otlp_service_name") == _FORMER_SERVICE_NAME:
        new.setValue("room/otlp_service_name", DISTRIBUTION)
    new.sync()
    logger.info("Copied %d settings of RoomKit UI from %s", len(keys), old.fileName())


def _path_rewriter() -> Callable[[Any], Any]:
    """Points a saved path into the former data folder at the new one.

    Settings keep absolute paths there (a skill installed from skills.sh, a
    folder the user picked).  Only once the folder has moved: left in place,
    what they name is still there.  JSON values carry it escaped, and Qt
    writes Windows paths with forward slashes.
    """
    old, new = paths.former_data_dir(), paths.data_dir()
    if old.exists():
        return lambda value: value
    pairs = {
        str(old): str(new),
        old.as_posix(): new.as_posix(),
        json.dumps(str(old))[1:-1]: json.dumps(str(new))[1:-1],
    }

    def rewrite(value: Any) -> Any:
        if isinstance(value, str):
            for before, after in pairs.items():
                value = value.replace(before, after)
            return value
        if isinstance(value, list):
            return [rewrite(item) for item in value]
        return value

    return rewrite


def _former_fallback_names(qs: QSettings) -> dict[str, str]:
    """``{key: secret name}`` of the fallback copies kept under the former prefix."""
    found: dict[str, str] = {}
    for key in qs.allKeys():
        account = secret_store.fallback_account(key)
        if account is not None and account.startswith(f"{FORMER_NAMESPACE}:"):
            found[key] = account.removeprefix(f"{FORMER_NAMESPACE}:")
    return found


def _move_fallback_secrets(old: QSettings, new: QSettings) -> None:
    """Key the secrets saved in QSettings (no keyring then) by the new prefix.

    The settings copy brought them over under the former one; a store copied
    from nothing may lack them.  The former store's copies go once the new
    one holds them: they are secrets, in plain text.
    """
    moved = 0
    for qs in (new, old):
        for key, name in _former_fallback_names(qs).items():
            target = secret_store.fallback_key(f"{secret_store.NAMESPACE}:{name}")
            if not new.contains(target):
                new.setValue(target, qs.value(key))
            if new.contains(target):
                qs.remove(key)
                moved += 1
    new.sync()
    old.sync()
    if moved:
        logger.info("Moved %d secrets RoomKit UI kept in its settings", moved)


def _move_keyring_secrets(old: QSettings, new: QSettings, keyring: Any) -> None:
    """Move each keyring entry of RoomKit UI under the new service and prefix."""
    if new.value(_KEYRING_MOVED, False, type=bool):
        return
    if keyring is None or not old.allKeys():
        # No keyring, or RoomKit UI never ran here: nothing it could have saved.
        new.setValue(_KEYRING_MOVED, True)
        new.sync()
        return
    names = sorted(stored_secret_names(old) | stored_secret_names(new))
    moved = 0
    left: list[str] = []
    refused: Exception | None = None
    for name in names:
        account = f"{FORMER_NAMESPACE}:{name}"
        try:
            value = keyring.get_password(FORMER_SERVICE, account)
        except Exception as exc:  # denied, locked, or no keyring at all
            if _no_keyring(keyring, exc):
                # Nothing to read: RoomKit UI kept its secrets in its settings.
                new.setValue(_KEYRING_MOVED, True)
                new.sync()
                return
            refused = exc
            break
        if value is None:
            continue
        if _keep_under_new_name(keyring, name, value):
            _delete_former(keyring, account)
            moved += 1
        else:
            left.append(name)
    if moved:
        logger.info("Moved %d keyring entries to the service %r", moved, secret_store.SERVICE)
    if refused is None and not left:
        new.setValue(_KEYRING_MOVED, True)
        new.sync()
        return
    stored = new.value(_KEYRING_TRIES, 0, type=int)
    tries = (stored if isinstance(stored, int) else 0) + 1
    new.setValue(_KEYRING_TRIES, tries)
    if refused is not None:
        logger.warning(
            "The keyring refused a secret of RoomKit UI (%s): it stays under %r",
            type(refused).__name__,
            FORMER_SERVICE,
        )
    if left:
        logger.warning("Could not move %s: they stay under %r", ", ".join(left), FORMER_SERVICE)
    if tries >= _MAX_TRIES:
        logger.warning("Secrets of RoomKit UI not asked for again after %d starts", tries)
        new.setValue(_KEYRING_MOVED, True)
    new.sync()


def _keep_under_new_name(keyring: Any, name: str, value: str) -> bool:
    """Write *value* under the new entry, unless one is there; True once it reads back."""
    account = f"{secret_store.NAMESPACE}:{name}"
    try:
        if keyring.get_password(secret_store.SERVICE, account) is None:
            keyring.set_password(secret_store.SERVICE, account, value)
            # Read back: the former entry goes only once this one holds it.
            return bool(keyring.get_password(secret_store.SERVICE, account) == value)
        return True  # already saved by roomkit assistant: the newer one wins
    except Exception as exc:
        logger.warning("Could not save %s under the new name: %s", name, type(exc).__name__)
        return False


def _no_keyring(keyring: Any, exc: Exception) -> bool:
    """Whether *exc* says no keyring backend runs here (keyring's NoKeyringError)."""
    errors = getattr(keyring, "errors", None)
    no_keyring = getattr(errors, "NoKeyringError", None)
    return isinstance(no_keyring, type) and isinstance(exc, no_keyring)


def _delete_former(keyring: Any, account: str) -> None:
    try:
        keyring.delete_password(FORMER_SERVICE, account)
    except Exception as exc:
        logger.warning(
            "Could not delete %s from %r: %s", account, FORMER_SERVICE, type(exc).__name__
        )


def _drop_former_caches() -> None:
    """The macOS camera helper's bundles named after the former app: rebuilt
    under the new name at the next photo, never used again."""
    cache = paths.data_dir() / "cache" / "macos-app"
    for bundle in cache.glob(f"*/{FORMER_APPLICATION}.app"):
        shutil.rmtree(bundle, ignore_errors=True)
        logger.info("Removed %s: the camera helper is rebuilt under the new name", bundle)
