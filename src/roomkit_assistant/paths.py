"""Where roomkit assistant keeps its files.

One root per platform: ``~/Library/Application Support/roomkit assistant`` on
macOS, ``~/.local/share/roomkit-assistant`` elsewhere.  Every module that
stores something (models, skills, speakers, the conversation database,
recordings) builds its folder under :func:`data_dir`.

Until 0.5.0 the app was RoomKit UI, and its folder took that name
(:func:`former_data_dir`): ``former_name`` moves it once.  Older versions
also split macOS data between two roots: skills, speakers and conversations
in Application Support, everything else under ``~/.local/share/roomkit-ui``.
:func:`migrate_legacy_mac_data` moves the latter once.
"""

from __future__ import annotations

import logging
import shutil
import sys
from pathlib import Path

logger = logging.getLogger(__name__)

# The app's name on disk: on macOS the name it shows, elsewhere one without
# capitals or spaces.  The QSettings store goes by the organization and
# application names (app._create_app, former_name).
MAC_DIR_NAME = "roomkit assistant"
DIR_NAME = "roomkit-assistant"
SETTINGS_ORGANIZATION = "roomkit"
SETTINGS_APPLICATION = "roomkit assistant"

# The folder names of RoomKit UI, the app's name until 0.5.0.
_FORMER_MAC_DIR_NAME = "RoomKit UI"
_FORMER_DIR_NAME = "roomkit-ui"

# What older macOS versions kept under ~/.local/share/roomkit-ui.
_MOVED_ON_MACOS = ("models", "wakeword", "recordings", "debug_audio", "cache")

# The recorded wake phrase of older versions and the model that matched it.
# The phrase is typed now: nothing reads them, and no page deletes them.
_RETIRED = ("wakeword", "models/wakeword-encoder")

# Folders whose content the app rebuilds: an old copy next to a new one is
# dropped, where user data (models, recordings…) stays put and is reported.
_REBUILT = frozenset({"cache"})


def data_dir() -> Path:
    """The root every stored file lives under (not created here)."""
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / MAC_DIR_NAME
    return _local_share() / DIR_NAME


def former_data_dir() -> Path:
    """Where RoomKit UI kept what :func:`data_dir` holds now."""
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / _FORMER_MAC_DIR_NAME
    return _local_share() / _FORMER_DIR_NAME


def _local_share() -> Path:
    return Path.home() / ".local" / "share"


def migrate_legacy_mac_data() -> None:
    """Move what older versions kept under ``~/.local/share`` on macOS.

    Each folder moves only when its new home does not exist yet — never
    merged, never overwritten; one already there leaves the old copy in
    place and says so.  A no-op off macOS and once everything has moved.
    """
    if sys.platform != "darwin":
        return
    legacy = _local_share() / _FORMER_DIR_NAME
    if not legacy.is_dir():
        return
    target = data_dir()
    for name in _MOVED_ON_MACOS:
        _move_legacy(legacy / name, target / name)
    try:
        legacy.rmdir()  # only once nothing is left in it
    except OSError:
        pass


def remove_retired_data() -> None:
    """Delete what only older versions read."""
    for name in _RETIRED:
        folder = data_dir() / name
        if folder.is_dir():
            shutil.rmtree(folder, ignore_errors=True)
            logger.info("Removed %s: nothing uses it any more", folder)


def _move_legacy(source: Path, dest: Path) -> None:
    if not source.exists():
        return
    if dest.exists():
        if source.name in _REBUILT:
            # Said once: left there, it was reported again at every start.
            shutil.rmtree(source, ignore_errors=True)
            logger.info("Dropped the old %s: %s is the one in use", source, dest)
            return
        logger.warning("Not moving %s: %s already exists", source, dest)
        return
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(source), str(dest))
        logger.info("Moved %s to %s", source, dest)
    except OSError:
        logger.exception("Could not move %s to %s", source, dest)
