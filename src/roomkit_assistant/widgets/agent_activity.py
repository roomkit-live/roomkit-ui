"""A live board for coding tasks from every open conversation in this app run."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPlainTextEdit,
    QSizePolicy,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from roomkit_assistant.theme_live import bind_theme, themed_style
from roomkit_assistant.widgets.acp_permission import ACPPermissions
from roomkit_assistant.widgets.buttons import KeyboardButton
from roomkit_assistant.widgets.sliding_panel import SlidingPanel
from roomkit_assistant.widgets.tool_activity import ActivityIcon, ElidedLabel

if TYPE_CHECKING:
    from roomkit_assistant.acp_agents import ACPTask

_STATUS = {"completed": "Completed", "failed": "Failed", "cancelled": "Cancelled"}


class AgentActivityButton(KeyboardButton):
    def __init__(self) -> None:
        super().__init__()
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_LayoutUsesWidgetRect)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(12, 7, 12, 7)
        self._layout.setSpacing(2)
        header = QHBoxLayout()
        header.setSpacing(6)
        self.indicator = ActivityIcon(self)
        self.title = ElidedLabel("", self)
        self.summary = ElidedLabel("", self)
        self.summary.setObjectName("activitySummary")
        action = QLabel("View activity ›", self)
        action.setObjectName("activityAction")
        for child in (self.indicator, self.title, action, self.summary):
            child.setAttribute(Qt.WA_TransparentForMouseEvents)
        header.addWidget(self.indicator)
        header.addWidget(self.title, 1)
        header.addWidget(action)
        self._layout.addLayout(header)
        self._layout.addWidget(self.summary)
        themed_style(
            self,
            lambda c: (
                f"QPushButton {{ background: {c['BG_SECONDARY']}; border: 1px solid transparent;"
                " border-radius: 12px; padding: 0; }"
                f"QPushButton:hover {{ background: {c['BG_TERTIARY']}; }}"
                'QPushButton[keyboardFocus="true"] {'
                f" border-color: {c['ACCENT_BRAND']}; }}"
                f"QLabel {{ background: transparent; color: {c['TEXT_PRIMARY']}; }}"
                f"QLabel#activitySummary {{ color: {c['TEXT_SECONDARY']}; }}"
                f"QLabel#activityAction {{ color: {c['ACCENT_BRAND']}; }}"
            ),
        )
        self.hide()

    def sizeHint(self) -> QSize:  # noqa: N802
        return self._layout.totalSizeHint()


class AgentActivity(SlidingPanel):
    def __init__(
        self, parent: QWidget, approvals: ACPPermissions, link: AgentActivityButton
    ) -> None:
        super().__init__("Agent activity", parent, from_right=True)
        self._approvals = approvals
        self._link = link
        self._items: dict[str, QTreeWidgetItem] = {}
        self._link.clicked.connect(self._show_active)

        self.empty = QLabel("Tasks you give a coding agent will appear here.")
        self.empty.setWordWrap(True)
        self.empty.setAlignment(Qt.AlignCenter)
        self.body.addWidget(self.empty, 1)
        self.table = QTreeWidget()
        self.table.setAccessibleName("Coding tasks this app session")
        self.table.setHeaderLabels(["Task", "Project", "Status"])
        self.table.setRootIsDecorated(False)
        self.table.setItemsExpandable(False)
        self.table.setUniformRowHeights(True)
        header = self.table.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        header.setSectionResizeMode(1, QHeaderView.Fixed)
        header.resizeSection(1, 78)
        header.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.body.addWidget(self.table, 3)
        self.detail = QPlainTextEdit()
        self.detail.setAccessibleName("Selected task and result")
        self.detail.setReadOnly(True)
        self.body.addWidget(self.detail, 2)
        self.review = KeyboardButton("Review request")
        self.review.setObjectName("reviewRequest")
        self.review.setCursor(Qt.PointingHandCursor)
        self.review.clicked.connect(self._review)
        self.body.addWidget(self.review)
        self.table.currentItemChanged.connect(self._selection)
        self._approvals.changed.connect(self._refresh)
        self._approvals.task_requested.connect(self._show_task)
        self._refresh()
        bind_theme(self, self._render_theme)

    def update_task(self, task: ACPTask) -> None:
        item = self._items.get(task.id)
        if item is None:
            item = QTreeWidgetItem()
            self._items[task.id] = item
            self.table.insertTopLevelItem(0, item)
        item.setData(0, Qt.UserRole, task)
        item.setText(0, " ".join(task.instruction.split()))
        item.setToolTip(0, task.instruction)
        item.setText(1, task.project.name)
        item.setToolTip(1, task.project.label)
        if self.table.currentItem() is None:
            self.table.setCurrentItem(item)
        self._refresh()

    def forget(self, room: str) -> None:
        for key, item in list(self._items.items()):
            if item.data(0, Qt.UserRole).room == room:
                del self._items[key]
                self.table.takeTopLevelItem(self.table.indexOfTopLevelItem(item))
        self._refresh()

    def _show_active(self) -> None:
        active = [
            item
            for item in reversed(self._items.values())
            if item.data(0, Qt.UserRole).status == "running"
        ]
        if active:
            waiting = next(
                (
                    item
                    for item in active
                    if self._approvals.for_task(item.data(0, Qt.UserRole).id)
                ),
                active[0],
            )
            self.table.setCurrentItem(waiting)
        self.present(self._link)

    def _show_task(self, task_id: str) -> None:
        if item := self._items.get(task_id):
            self.table.setCurrentItem(item)
            self.present()

    def _refresh(self) -> None:
        active = []
        working = False
        for item in self._items.values():
            task = item.data(0, Qt.UserRole)
            status = _STATUS.get(task.status, task.status)
            if task.status == "running":
                active.append(task)
                status = "Needs approval" if self._approvals.for_task(task.id) else "Working"
                working |= status == "Working"
            item.setText(2, status)
        self._link.setVisible(bool(active) and (working or len(active) > 1))
        if active:
            if len(active) == 1:
                task = active[0]
                title = f"{task.project.name} · {self._items[task.id].text(2)}"
                summary = " ".join(task.instruction.split())
            else:
                title = f"{len(active)} active tasks"
                summary = " · ".join(task.project.name for task in active)
            self._link.indicator.set_status("running" if working else "waiting")
            self._link.title.set_full_text(title)
            self._link.summary.set_full_text(summary)
            self._link.summary.setVisible(not self._approvals.count() or len(active) > 1)
            self._link.setAccessibleName(f"Agent activity. {title}. {summary}")
            self._link.setToolTip(summary)
        self.empty.setVisible(not self._items)
        self.table.setVisible(bool(self._items))
        self._selection()

    def _selection(self) -> None:
        item = self.table.currentItem()
        self.detail.setVisible(item is not None)
        if item is None:
            self.detail.clear()
            self.review.hide()
            return
        task = item.data(0, Qt.UserRole)
        status = item.text(2)
        if task.steps:
            status += f" · {task.steps} action{'s' if task.steps != 1 else ''} reported"
        model = task.model.label if task.model else "Not reported"
        text = f"{task.project.label} · {status}\nModel at start · {model}\n\n{task.instruction}"
        if task.last_action:
            text += f"\n\nLast reported action · {task.last_action}"
        if task.output:
            text += f"\n\n{task.output}"
        if self.detail.toPlainText() != text:
            self.detail.setPlainText(text)
        self.review.setVisible(self._approvals.for_task(task.id) is not None)

    def _review(self) -> None:
        item = self.table.currentItem()
        if item is not None and (card := self._approvals.for_task(item.data(0, Qt.UserRole).id)):
            self.dismiss(immediate=True)
            self._approvals.setCurrentWidget(card)
            card.setFocus()

    def _styles(self, c: dict[str, str]) -> str:
        return super()._styles(c) + (
            f"QTreeWidget, QPlainTextEdit {{ background: {c['surface']}; color: {c['text']};"
            f" border: 1px solid {c['border']}; border-radius: 8px; }}"
            f"QHeaderView::section {{ background: {c['soft']}; color: {c['muted']};"
            " border: none; padding: 6px 4px; }"
            "QTreeWidget::item { padding: 7px 2px; }"
            f"QTreeWidget::item:selected {{ background: {c['selected']}; color: {c['text']}; }}"
            "QPlainTextEdit { padding: 8px; margin-top: 8px; }"
            f"QPushButton#reviewRequest {{ background: {c['selected']}; color: {c['accent']};"
            " margin-top: 6px; padding: 8px 12px; }"
        )
