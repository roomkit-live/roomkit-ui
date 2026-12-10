"""The application in front on macOS, for dictation: the one the user dictates
into, brought back to the front before the text is pasted there."""

from __future__ import annotations

import logging
import os
import sys

logger = logging.getLogger(__name__)


def frontmost_bundle() -> str | None:
    """The bundle ID of the application in front (macOS only).

    None when it is this app: bringing it back to the front would send the
    paste to the wrong window.
    """
    if sys.platform != "darwin":
        return None
    try:
        from AppKit import NSWorkspace

        front = NSWorkspace.sharedWorkspace().frontmostApplication()
        if front and front.processIdentifier() != os.getpid():
            return front.bundleIdentifier()  # type: ignore[no-any-return]
        return None
    except Exception:
        return None


def activate_bundle(bundle_id: str) -> None:
    """Bring an application to the front by bundle ID (macOS only)."""
    if sys.platform != "darwin" or not bundle_id:
        return
    try:
        from AppKit import NSRunningApplication

        apps = NSRunningApplication.runningApplicationsWithBundleIdentifier_(bundle_id)
        if apps:
            # 3 = NSApplicationActivateAllWindows | NSApplicationActivateIgnoringOtherApps
            apps[0].activateWithOptions_(3)
            logger.info("Activated app: %s", bundle_id)
    except Exception:
        logger.exception("Failed to activate app: %s", bundle_id)
