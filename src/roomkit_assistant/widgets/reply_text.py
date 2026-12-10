"""Selectable assistant prose that wraps long paths within the conversation."""

from __future__ import annotations

from math import ceil

from PySide6.QtCore import QSizeF, Qt
from PySide6.QtGui import QTextOption, QWheelEvent
from PySide6.QtWidgets import QFrame, QSizePolicy, QTextBrowser


class ReplyText(QTextBrowser):
    def __init__(self, text: str) -> None:
        super().__init__()
        self._format = Qt.PlainText
        self._source = ""
        self.setObjectName("assistantReply")
        self.setFrameShape(QFrame.NoFrame)
        self.setOpenLinks(False)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.setViewportMargins(14, 6, 14, 6)
        self.document().setDocumentMargin(0)
        self.setWordWrapMode(QTextOption.WrapAtWordBoundaryOrAnywhere)
        self.document().documentLayout().documentSizeChanged.connect(self._fit_height)
        self.setText(text)

    def _fit_height(self, size: QSizeF) -> None:
        margins = self.viewportMargins()
        self.setFixedHeight(ceil(size.height()) + margins.top() + margins.bottom())

    def setTextFormat(self, fmt: Qt.TextFormat) -> None:  # noqa: N802
        self._format = fmt

    def setText(self, text: str) -> None:  # noqa: N802
        self._source = text
        if self._format == Qt.RichText:
            self.setHtml(text)
        else:
            self.setPlainText(text)

    def text(self) -> str:
        return self._source

    def wheelEvent(self, event: QWheelEvent) -> None:  # noqa: N802
        event.ignore()  # Scroll the conversation even when the pointer is over a reply.
