"""Installing an agent from the project dialog and using it in project sessions."""

import json
import sys
from dataclasses import asdict
from unittest.mock import AsyncMock, Mock

from roomkit_assistant import acp_adapters, component_installer
from roomkit_assistant.acp_model import AgentModel, SessionSettings
from roomkit_assistant.acp_projects import ACPProject
from roomkit_assistant.components import Installer, InstallPlan
from roomkit_assistant.widgets.settings import acp_page


def test_missing_node_offers_download_and_detects_an_external_install(
    qtbot, monkeypatch, tmp_path
):
    executables = {}
    monkeypatch.setattr(acp_adapters, "resolve_command", executables.get)
    monkeypatch.setattr(acp_adapters, "data_dir", lambda: tmp_path)
    opened = Mock(return_value=True)
    monkeypatch.setattr(acp_page.QDesktopServices, "openUrl", opened)
    page = acp_page.ACPPage({})
    qtbot.addWidget(page)
    editor = acp_page._ProjectDialog(None, page)
    qtbot.addWidget(editor)
    editor.agent.setCurrentIndex(editor.agent.findData("codex"))
    assert editor.adapter_action.text() == "Get Node.js…"
    assert not editor.test.isEnabled()
    editor.adapter_action.click()
    assert opened.call_args.args[0].host() == "nodejs.org"
    editor.agent.setCurrentIndex(editor.agent.findData("roomkit-code"))
    assert editor.adapter_action.isHidden()
    executables["codex-acp"] = ["/somewhere/codex-acp"]
    editor.agent.setCurrentIndex(editor.agent.findData("codex"))
    assert editor.adapter_action.isHidden()
    assert editor.adapter_status.text() == "Codex adapter installed."
    assert not editor.test.isEnabled()
    editor.folder.setText(str(tmp_path))
    assert editor.test.isEnabled()


async def test_install_failure_retry_and_reopen_while_installing(qtbot, monkeypatch, tmp_path):
    discover = AsyncMock(
        return_value=SessionSettings(AgentModel("installed-model"), {}, agent_version="2.13.0")
    )
    monkeypatch.setattr(acp_page, "test_connection", discover)
    runner = component_installer.ComponentInstaller()
    monkeypatch.setattr(component_installer, "_installer", runner)
    monkeypatch.setattr(acp_adapters, "data_dir", lambda: tmp_path)
    monkeypatch.setattr(acp_adapters, "resolve_command", lambda _command: None)
    project = ACPProject("codex", "dev", str(tmp_path))
    page = acp_page.ACPPage({"acp_projects": json.dumps([asdict(project)])})
    qtbot.addWidget(page)
    bin_dir = tmp_path / "acp-adapters"
    binary = bin_dir / "codex-acp.cmd" if sys.platform == "win32" else bin_dir / "bin/codex-acp"
    script = "import sys; print('Network unavailable'); sys.exit(1)"

    def plan(_agent):
        return InstallPlan(Installer.APP, argv=(sys.executable, "-c", script))

    monkeypatch.setattr(component_installer, "adapter_install_plan", plan)
    monkeypatch.setattr(acp_page, "adapter_install_plan", plan)
    editor = acp_page._ProjectDialog(project, page)
    editor.show()
    assert editor.adapter_action.text() == "Install adapter"
    with qtbot.waitSignal(runner.finished) as failed:
        editor.adapter_action.click()
        assert "Installing" in editor.adapter_status.text()
        assert not component_installer.busy_reason()
    assert not failed.args[1]
    assert "Network unavailable" in editor.feedback.text()
    assert editor.adapter_action.isEnabled()

    script = (
        f"from pathlib import Path; p = Path({str(binary)!r}); "
        "p.parent.mkdir(parents=True); p.touch(); p.chmod(0o755)"
    )
    with qtbot.waitSignal(runner.finished) as finished:
        editor.adapter_action.click()
        editor.reject()
        page._edit(0)
    assert finished.args == ["codex", True, "Codex adapter installed."]
    replacement = next(d for d in page.findChildren(acp_page._ProjectDialog) if d.isVisible())
    assert replacement.adapter_action.isHidden()
    assert replacement.test.isEnabled()
    assert page.catalog.rows[0].description.text() == str(tmp_path)
    assert project.command() == [str(binary)]
    qtbot.waitUntil(lambda: replacement.task is not None)
    await replacement.task
    discover.assert_awaited_once_with(project)
    assert "installed-model" in replacement.feedback.text()
    assert "2.13.0" in replacement.feedback.text()


def test_each_adapter_install_uses_the_roomkit_data_folder(monkeypatch, tmp_path):
    npm_dir = tmp_path / "npm"
    npm_entry = npm_dir / "node_modules/npm/bin/npm-cli.js"
    npm_entry.parent.mkdir(parents=True)
    npm_entry.touch()
    executables = {"npm": [str(npm_dir / "npm")], "node": [str(npm_dir / "node")]}
    monkeypatch.setattr(acp_adapters, "resolve_command", executables.get)
    monkeypatch.setattr(acp_adapters, "data_dir", lambda: tmp_path / "App Data")
    for agent, package in (
        ("codex", "@agentclientprotocol/codex-acp@2.13.0"),
        ("claude-code", "@agentclientprotocol/claude-agent-acp@0.117.0"),
    ):
        plan = acp_adapters.adapter_install_plan(agent)
        assert plan.how is Installer.APP
        assert plan.argv[-5:] == (
            "install",
            "--global",
            "--prefix",
            str(tmp_path / "App Data/acp-adapters"),
            package,
        )
