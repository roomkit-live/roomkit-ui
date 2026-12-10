"""Dialogs a session can show: macOS would hold the microphone through a sheet's animation."""

from __future__ import annotations

import pytest
import shiboken6
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QDialog, QMessageBox, QWidget

from roomkit_assistant.widgets.dialogs import open_dialog


@pytest.fixture
def parent(qapp):
    widget = QWidget()
    yield widget
    shiboken6.delete(widget)


def test_a_dialog_is_modal_without_being_a_sheet(parent):
    dialog = QDialog(parent)
    open_dialog(dialog)

    assert dialog.isVisible()
    assert dialog.windowModality() == Qt.ApplicationModal


def test_a_question_is_never_the_systems_own_alert(parent):
    box = QMessageBox(parent)
    open_dialog(box)

    assert box.isVisible()
    assert box.testOption(QMessageBox.Option.DontUseNativeDialog)


def test_the_larger_view_of_an_image_is_no_sheet(parent):
    from roomkit_assistant.images import ImageAttachment
    from roomkit_assistant.widgets.image_attachments import show_image

    picture = QImage(8, 8, QImage.Format_RGB32)
    picture.fill(Qt.red)
    show_image(ImageAttachment.from_image(picture), parent)

    (dialog,) = parent.findChildren(QDialog)
    assert dialog.isVisible() and dialog.windowModality() == Qt.ApplicationModal


async def test_a_skills_question_is_no_sheet(parent):
    from test_mcp_skills import _approval

    from roomkit_assistant.widgets.skill_approval_dialog import show_skill_approval

    box = show_skill_approval(parent, _approval())

    assert box.isVisible() and box.windowModality() == Qt.ApplicationModal


def test_the_camera_is_no_sheet(parent, monkeypatch):
    camera_dialog = pytest.importorskip("roomkit_assistant.widgets.camera_dialog")
    if not camera_dialog.HAS_CAMERA:
        pytest.skip("no Qt camera here")
    monkeypatch.setattr(camera_dialog.CameraDialog, "_request_access", lambda _self: None)
    dialog = camera_dialog.CameraDialog(parent)
    dialog.open()

    assert dialog.isVisible() and dialog.windowModality() == Qt.ApplicationModal
