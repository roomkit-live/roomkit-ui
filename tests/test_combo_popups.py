"""Every list in Settings shows all its choices, or a scroll bar to reach them."""

import shiboken6
from PySide6.QtWidgets import QComboBox

from roomkit_assistant.theme import get_stylesheet
from roomkit_assistant.widgets.settings.page_registry import PAGE_SPECS
from roomkit_assistant.widgets.settings.panel import SettingsPanel


def test_no_list_hides_its_last_choice(qapp):
    # On macOS "Never: every tool in the prompt" was under the edge of its list.
    before = qapp.styleSheet()
    qapp.setStyleSheet(get_stylesheet("dark"))
    panel = SettingsPanel()
    short, opened = [], 0
    try:
        panel.resize(1060, 920)
        panel.show()
        for spec in PAGE_SPECS:
            panel._sidebar.select_page(spec.key)
            qapp.processEvents()
            for combo in panel.page(spec.key).findChildren(QComboBox):
                if not combo.count():
                    continue
                combo.showPopup()
                view = combo.view()
                rows = range(min(combo.count(), combo.maxVisibleItems()))
                needed = sum(view.sizeHintForRow(row) for row in rows)
                # A list the screen's edge cuts scrolls, and shows that it does.
                scrolls = view.verticalScrollBar().isVisible()
                if view.viewport().height() < needed and not scrolls:
                    short.append(f"{spec.key}: {combo.itemText(0)}")
                combo.hidePopup()
                opened += 1
    finally:
        shiboken6.delete(panel)
        qapp.setStyleSheet(before)

    assert opened > 50
    assert not short
