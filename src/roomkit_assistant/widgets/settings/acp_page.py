"""Choose the projects, folders and coding agents available for delegation."""

from __future__ import annotations

import asyncio
import json
from dataclasses import asdict, replace
from functools import partial
from pathlib import Path

from PySide6.QtCore import QEvent, QProcess, Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices, QShowEvent
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)
from shiboken6 import isValid

from roomkit_assistant.acp_adapters import (
    ADAPTER_PACKAGES,
    AGENTS,
    adapter_install_plan,
    agent_command,
)
from roomkit_assistant.acp_model import CODE_MODES, SessionChoice, SessionSettings
from roomkit_assistant.acp_projects import ACPProject, acp_projects, test_connection
from roomkit_assistant.component_installer import installer
from roomkit_assistant.components import Installer
from roomkit_assistant.widgets.dialogs import open_dialog
from roomkit_assistant.widgets.settings.controls import FeedbackLabel, SettingsForm
from roomkit_assistant.widgets.settings.integration_controls import IntegrationCatalog


class ACPPage(QWidget):
    def __init__(self, settings: dict) -> None:
        super().__init__()
        self.projects = acp_projects(settings)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.catalog = IntegrationCatalog(
            "ACP agents",
            "Choose which agent can work on each project.",
            "+ Add project",
            "No coding projects yet",
            "Add a named folder to delegate coding tasks from a conversation.",
            "command-line",
        )
        layout.addWidget(self.catalog)
        self.catalog.add_requested.connect(lambda: self._edit(None))
        self.catalog.edit_requested.connect(self._edit)
        self.catalog.remove_requested.connect(self._remove)
        installer().finished.connect(self._adapter_finished)
        for project in self.projects:
            self.catalog.append(*self._entry(project))

    @staticmethod
    def _entry(project: ACPProject) -> tuple[str, str, str, str]:
        try:
            project.command()
        except ValueError as exc:
            return project.label, str(exc), "Unavailable", "error"
        return project.label, project.folder, "Configured", "active"

    def _adapter_finished(self, agent: str, _ok: bool, _message: str) -> None:
        for i, project in enumerate(self.projects):
            if project.agent == agent:
                self.catalog.update_entry(i, *self._entry(project))

    def _edit(self, index: int | None) -> None:
        previous = self.projects[index] if index is not None else None
        dialog = _ProjectDialog(previous, self)

        def save() -> None:
            project = dialog.project()
            if index is None:
                self.projects.append(project)
                self.catalog.append(*self._entry(project))
            else:
                self.projects[index] = project
                self.catalog.update_entry(index, *self._entry(project))

        dialog.accepted.connect(save)
        open_dialog(dialog)

    def _remove(self, index: int) -> None:
        self.projects.pop(index)
        self.catalog.remove(index)

    def get_settings(self) -> dict:
        return {"acp_projects": json.dumps([asdict(project) for project in self.projects])}


class _ProjectDialog(QDialog):
    def __init__(self, project: ACPProject | None, parent: ACPPage) -> None:
        super().__init__(parent)
        self.setWindowTitle("Coding project")
        self.setAttribute(Qt.WA_DeleteOnClose)
        layout = QVBoxLayout(self)
        form = SettingsForm()
        layout.addLayout(form)
        self.agent = QComboBox()
        for key, (name, _command) in AGENTS.items():
            self.agent.addItem(name, key)
        self.name = QLineEdit()
        self.folder = QLineEdit()
        browse = QPushButton("Browse…")
        browse.clicked.connect(self._browse)
        path_widget = QWidget()
        path = QHBoxLayout(path_widget)
        path.setContentsMargins(0, 0, 0, 0)
        path.addWidget(self.folder, 1)
        path.addWidget(browse)
        form.addRow("Agent", self.agent)
        self.adapter_status = FeedbackLabel()
        form.addWidget(self.adapter_status)
        self.adapter_action = QPushButton()
        self.adapter_action.setAutoDefault(False)
        self.adapter_action.clicked.connect(self._setup_adapter)
        form.addWidget(self.adapter_action)
        form.addRow("Project name", self.name)
        form.addRow("Working folder", path_widget)
        self.options_hint = QLabel()
        self.options_hint.setTextFormat(Qt.PlainText)
        self.options_hint.setWordWrap(True)
        form.addWidget(self.options_hint)
        self.selectors: dict[str, QComboBox] = {}
        self.option_labels = {}
        for key, title in (
            ("mode", "Mode"),
            ("collaboration_mode", "Collaboration"),
            ("model", "Model"),
            ("effort", "Reasoning effort"),
        ):
            combo = QComboBox()
            combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            combo.setMinimumContentsLength(18)
            self.option_labels[key] = QLabel(title)
            form.addRow(self.option_labels[key], combo)
            self.selectors[key] = combo
            combo.activated.connect(lambda _index, key=key: self._select(key))
        self.choose_model = QPushButton("Choose model in RoomKit Code…")
        self.choose_model.clicked.connect(self._choose_model)
        form.addWidget(self.choose_model)
        self.preferences = {key: getattr(project, key, "") for key in self.selectors}
        if project is not None:
            self.agent.setCurrentIndex(self.agent.findData(project.agent))
            self.name.setText(project.name)
            self.folder.setText(project.folder)
        self._reset_options()
        self.feedback = FeedbackLabel()
        layout.addWidget(self.feedback)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        self.test = buttons.addButton("Test connection", QDialogButtonBox.ActionRole)
        self.test.clicked.connect(self._test)
        self.task: asyncio.Task[SessionSettings] | None = None
        self._discovery_context: tuple[str, str, bool] | None = None
        self._refresh_on_return = False
        self._load_timer = QTimer(self)
        self._load_timer.setSingleShot(True)
        self._load_timer.setInterval(350)
        self._load_timer.timeout.connect(self._test)
        self.save_button = buttons.button(QDialogButtonBox.Save)
        self.agent.currentIndexChanged.connect(self._agent_changed)
        self.folder.textChanged.connect(self._refresh_adapter)
        self.finished.connect(self._cancel_test)

        def save() -> None:
            chosen = self.project()
            if (
                not chosen.name
                or not Path(chosen.folder).is_absolute()
                or not Path(chosen.folder).is_dir()
            ):
                self.feedback.set_status(
                    "Enter a project name and choose an existing absolute folder.", "error"
                )
            elif any(
                p != project
                and (p.agent, p.name.casefold()) == (chosen.agent, chosen.name.casefold())
                for p in parent.projects
            ):
                self.feedback.set_status(
                    "This agent already has a project with that name.", "error"
                )
            else:
                self.accept()

        buttons.accepted.connect(save)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        runner = installer()
        runner.started.connect(self._refresh_adapter)
        runner.finished.connect(self._install_finished)
        self._refresh_adapter()

    def project(self) -> ACPProject:
        return ACPProject(
            self.agent.currentData(),
            self.name.text().strip(),
            self.folder.text().strip(),
            **self.preferences,
        )

    def _browse(self) -> None:
        # Settings already runs modally. On macOS, showing an application-modal
        # QFileDialog here can leave Qt blocking input on an invisible NSOpenPanel.
        folder = QFileDialog.getExistingDirectory(
            self, "Choose project folder", self.folder.text()
        )
        if folder:
            self.folder.setText(folder)
            if not self.name.text().strip():
                self.name.setText(Path(folder).name)

    def _agent_changed(self) -> None:
        self.preferences = dict.fromkeys(self.selectors, "")
        self._refresh_adapter()

    def _reset_options(self, valid_folder: bool = False) -> None:
        for key, combo in self.selectors.items():
            combo.hide()
            self.option_labels[key].hide()
        if self.agent.currentData() == "roomkit-code":
            self.selectors["mode"].setEnabled(True)
            self._fill_option(
                "mode", SessionChoice(None, "", CODE_MODES), self.preferences["mode"]
            )
        self.option_labels["mode"].setText("Mode")
        self.choose_model.hide()
        saved = " · ".join(
            f"{self.option_labels[key].text()} {v}" for key, v in self.preferences.items() if v
        )
        hint = f"Saved · {saved}" if saved else ""
        if not valid_folder:
            hint = "Choose an existing working folder to see the agent’s settings."
        self.options_hint.setText(hint)
        self.options_hint.setVisible(bool(hint))

    def _show_options(
        self, settings: SessionSettings, project: ACPProject, changing: bool
    ) -> None:
        self.option_labels["mode"].setText(
            "Access mode" if "collaboration_mode" in settings.choices else "Mode"
        )
        for key in self.selectors:
            if key == "mode" and project.agent == "roomkit-code":
                continue  # This launch option can be changed while discovery is running.
            option = settings.choices.get(key)
            unavailable = key in settings.unavailable
            value = (
                ""
                if changing and unavailable and key in ("model", "effort")
                else getattr(project, key)
            )
            self.preferences[key] = value
            self._fill_option(key, option, value)
        missing = [
            label.text().lower()
            for key, label in self.option_labels.items()
            if key != "collaboration_mode" and key not in settings.choices
        ]
        self.options_hint.setText(
            f"The agent manages {' and '.join(missing)} itself." if missing else ""
        )
        self.options_hint.setVisible(bool(missing))
        self.choose_model.setVisible(
            project.agent == "roomkit-code" and "model" not in settings.choices
        )

    def _fill_option(self, key: str, option: SessionChoice | None, value: str) -> None:
        combo = self.selectors[key]
        combo.clear()
        default = "Agent default"
        if option and not value and option.current and option.current != "default":
            default += f" ({option.values.get(option.current, option.current)})"
        combo.addItem(default, "")
        if option:
            for option_id, name in option.values.items():
                combo.addItem(name, option_id)
        if value and combo.findData(value) < 0:
            combo.addItem(f"{value} (unavailable)", value)
        combo.setCurrentIndex(max(0, combo.findData(value)))
        combo.setVisible(bool(option or value))
        self.option_labels[key].setVisible(bool(option or value))

    def _select(self, key: str) -> None:
        value = self.selectors[key].currentData()
        if key == "mode" and self.agent.currentData() == "roomkit-code":
            self.preferences[key] = value
        elif value != self.preferences[key]:
            self._start_probe(replace(self.project(), **{key: value}))

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802
        super().showEvent(event)
        self._refresh_adapter()

    def changeEvent(self, event: QEvent) -> None:  # noqa: N802
        super().changeEvent(event)
        if (
            event.type() == QEvent.ActivationChange
            and self.isActiveWindow()
            and hasattr(self, "_load_timer")
        ):
            if self._refresh_on_return:
                self._refresh_on_return = False
                self._discovery_context = None
            self._refresh_adapter()

    def _refresh_adapter(self) -> None:
        agent = self.agent.currentData()
        runner = installer()
        installing = runner.busy and runner.current == agent
        available = not installing and bool(agent_command(agent))
        self._schedule_discovery(available)
        if agent not in ADAPTER_PACKAGES:
            self.adapter_status.set_status(
                "" if available else "Install RoomKit Code to use this agent."
            )
            self.adapter_action.hide()
            return
        title = AGENTS[agent][0]
        self.adapter_action.setVisible(not available and not installing)
        if available:
            self.adapter_status.set_status(f"{title} adapter installed.", "success")
        elif installing:
            self.adapter_status.set_status(f"Installing the {title} adapter…")
        else:
            plan = adapter_install_plan(agent)
            text = f"RoomKit needs an adapter to send tasks to {title}."
            needs_node = plan.how is Installer.NONE
            self.adapter_status.set_status(f"{text} {plan.note}" if needs_node else text)
            self.adapter_action.setText("Get Node.js…" if needs_node else "Install adapter")
            self.adapter_action.setToolTip(plan.command)
            self.adapter_action.setEnabled(needs_node or not runner.busy)

    def _setup_adapter(self) -> None:
        agent = self.agent.currentData()
        if agent_command(agent):
            self._refresh_adapter()
        elif adapter_install_plan(agent).how is Installer.NONE:
            if not QDesktopServices.openUrl(QUrl("https://nodejs.org/en/download")):
                self.feedback.set_status("Download Node.js with npm from nodejs.org.", "error")
        else:
            self.feedback.setText("")
            installer().install_adapter(agent)

    def _install_finished(self, agent: str, ok: bool, message: str) -> None:
        self._refresh_adapter()
        if agent == self.agent.currentData() and not ok:
            self.feedback.set_status(message, "error")

    def _choose_model(self) -> None:
        project = self.project()
        try:
            binary = project.command()[0]
        except ValueError as exc:
            self.feedback.set_status(str(exc), "error")
            return
        started, _pid = QProcess.startDetached(binary, ["--gui", project.folder], project.folder)
        if started:
            self._refresh_on_return = True
            self.feedback.set_status(
                "In RoomKit Code, open Settings → Agents and save the model on the profile "
                "for this project. Return here to see the updated model.",
                "neutral",
            )
        else:
            self.feedback.set_status(
                "Open roomkit-code in the working folder and use /agents.", "error"
            )

    def _cancel_test(self) -> None:
        self._load_timer.stop()
        if self.task is not None:
            self.task.cancel()
            self.task = None

    def _schedule_discovery(self, available: bool) -> None:
        folder = self.folder.text().strip()
        path = Path(folder)
        valid_folder = path.is_absolute() and path.is_dir()
        ready = available and valid_folder
        context = (self.agent.currentData(), folder, ready)
        if self.isVisible() and context != self._discovery_context:
            self._discovery_context = context
            self._cancel_test()
            self._reset_options(valid_folder)
            self.feedback.setText("")
            self.save_button.setEnabled(True)
            if ready:
                self._load_timer.start()
        self.test.setEnabled(ready and self.task is None)

    def _test(self) -> None:
        self._start_probe(self.project())

    def _start_probe(self, project: ACPProject) -> None:
        self._load_timer.stop()
        self.test.setEnabled(False)
        # Discovery can finish in the background. Only a user-selected change
        # needs the agent's confirmation before it can be saved.
        changing = project != self.project()
        self.save_button.setEnabled(not changing)
        for key, combo in self.selectors.items():
            combo.setEnabled(key == "mode" and project.agent == "roomkit-code")
        self.feedback.set_status("Loading agent settings…", "neutral")
        self.task = asyncio.create_task(test_connection(project))
        self.task.add_done_callback(partial(self._probe_finished, project, changing))

    def _probe_finished(
        self, project: ACPProject, changing: bool, task: asyncio.Task[SessionSettings]
    ) -> None:
        if task.cancelled():
            return
        error = task.exception()
        if task is not self.task or not isValid(self):
            return  # The folder changed or the dialog closed while the agent was stopping.
        self.task = None
        if error is not None:
            for key, combo in self.selectors.items():
                combo.setCurrentIndex(combo.findData(self.preferences[key]))
            if project.agent == "roomkit-code" and self.selectors["model"].isHidden():
                self.choose_model.show()
            self.feedback.set_status(str(error) or "Connection timed out.", "error")
        else:
            settings = task.result()
            self._show_options(settings, project, changing)
            detail = f"Model · {settings.model.label}" if settings.model else "Model not reported."
            if settings.agent_version:
                detail = f"{AGENTS[project.agent][0]} · {settings.agent_version}. {detail}"
            if settings.unavailable:
                reset = [key for key in settings.unavailable if not self.preferences[key]]
                kept = [key for key in settings.unavailable if self.preferences[key]]
                if reset:
                    names = " and ".join(reset)
                    detail += f" Using the agent default for {names}. Review before saving."
                if kept:
                    names = " and ".join(self.option_labels[key].text().lower() for key in kept)
                    detail += f" Saved {names} unavailable. Choose a replacement or Agent default."
            self.feedback.set_status(
                f"Connected. {detail}", "neutral" if settings.unavailable else "success"
            )
        for combo in self.selectors.values():
            combo.setEnabled(True)
        self.save_button.setEnabled(True)
        self.test.setEnabled(True)
