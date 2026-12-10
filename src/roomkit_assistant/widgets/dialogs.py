"""Open a dialog over the conversation without stopping a session's audio."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QMessageBox


def open_dialog(dialog: QDialog) -> None:
    """Show *dialog*, modal, and return at once.

    Never ``QDialog.open()`` on what a session can show: macOS makes it a sheet,
    whose animation runs inside the call, and PySide keeps the GIL through it
    (270 ms to open, as much to close). The microphone's buffer holds 256 ms.
    """
    if isinstance(dialog, QMessageBox):
        # The system's own alert, modal to the application, waits for its answer.
        dialog.setOption(QMessageBox.Option.DontUseNativeDialog)
    dialog.setWindowModality(Qt.ApplicationModal)
    dialog.show()
