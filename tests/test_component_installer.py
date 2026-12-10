"""Installing a component while the app runs: one at a time, for the whole app.

The install runs the plan's argv as a child process; here a Python one-liner
stands in for uv or pip.
"""

import sys

import pytest
import shiboken6
from PySide6.QtWidgets import QApplication

from roomkit_assistant import component_installer as ci
from roomkit_assistant.components import Installer, InstallPlan, component_of
from roomkit_assistant.widgets.settings import components_page


def _plan(code: str) -> InstallPlan:
    argv = (sys.executable, "-c", code)
    return InstallPlan(Installer.APP, argv=argv, command="pip install 'roomkit-assistant[x]'")


@pytest.fixture
def runner(qapp, monkeypatch):
    """A fresh installer, as the app's one, running *code* for any component."""
    fresh = ci.ComponentInstaller()
    monkeypatch.setattr(ci, "_installer", fresh)
    script = {"code": "print('Collecting anthropic')\nprint('Installed 3 packages')"}

    def plan(_component):
        return _plan(script["code"])

    monkeypatch.setattr(ci, "install_plan", plan)
    monkeypatch.setattr(components_page, "install_plan", plan)
    fresh.script = script
    return fresh


def test_an_install_reports_its_output_and_success(runner, qtbot):
    lines: list[str] = []
    runner.output.connect(lines.append)

    with qtbot.waitSignal(runner.finished, timeout=10000) as done:
        assert runner.install(component_of("anthropic"))

    assert done.args == ["anthropic", True, "Anthropic (Claude) is installed."]
    assert lines == [
        "$ pip install 'roomkit-assistant[x]'",
        "Collecting anthropic",
        "Installed 3 packages",
    ]
    assert runner.running is None
    assert runner.log() == lines


def test_an_install_forgets_what_was_looked_up_of_the_environment(runner, qtbot, monkeypatch):
    # An update moves the version every component is pinned to.
    forgotten: list[bool] = []
    monkeypatch.setattr(ci.components, "refresh", lambda: forgotten.append(True))

    with qtbot.waitSignal(runner.finished, timeout=10000):
        runner.install(component_of("anthropic"))

    assert forgotten == [True]


def test_a_failed_install_says_why(runner, qtbot):
    runner.script["code"] = "import sys; print('No matching distribution'); sys.exit(3)"

    with qtbot.waitSignal(runner.finished, timeout=10000) as done:
        runner.install(component_of("gemini"))

    assert done.args == [
        "gemini",
        False,
        "Could not install Google Gemini (exit 3): No matching distribution",
    ]


def test_one_install_at_a_time(runner, qtbot):
    runner.script["code"] = "import time; time.sleep(0.5)"

    with qtbot.waitSignal(runner.finished, timeout=10000):
        assert runner.install(component_of("gemini"))
        assert runner.running == component_of("gemini")
        assert not runner.install(component_of("anthropic"))


def test_a_cancelled_install_says_so(runner, qtbot):
    runner.script["code"] = "import time; time.sleep(30)"

    with qtbot.waitSignal(runner.finished, timeout=10000) as done:
        runner.install(component_of("gemini"))
        runner.cancel()

    assert done.args == ["gemini", False, "Google Gemini: installation cancelled."]


def test_an_installer_that_cannot_run_says_so(runner, qtbot, monkeypatch):
    plan = InstallPlan(Installer.APP, argv=("/nonexistent/uv", "pip"), command="uv pip")
    monkeypatch.setattr(ci, "install_plan", lambda _c: plan)

    with qtbot.waitSignal(runner.finished, timeout=10000) as done:
        runner.install(component_of("gemini"))

    assert done.args[1] is False
    assert any("Could not run the installer" in line for line in runner.log())


def test_a_component_the_app_does_not_install_here_is_not_started(runner, monkeypatch):
    plan = InstallPlan(Installer.COMMAND, command="uv sync --inexact --extra gemini")
    monkeypatch.setattr(ci, "install_plan", lambda _c: plan)

    assert not runner.install(component_of("gemini"))
    assert runner.running is None


def test_a_component_needing_a_restart_says_so(runner, qtbot):
    with qtbot.waitSignal(runner.finished, timeout=10000) as done:
        runner.install(component_of("mcp-apps"))

    assert done.args[2].endswith("restart roomkit assistant to use it.")


def test_a_restart_starts_the_same_command_once_this_one_quit(monkeypatch):
    # On aboutToQuit, which the app emits once per event loop run, the second
    # one closing its sessions, two copies started.
    started: list[tuple[str, list[str]]] = []
    quits: list[bool] = []

    class _App:
        @staticmethod
        def quit():
            quits.append(True)

    monkeypatch.setattr(
        ci.QProcess, "startDetached", staticmethod(lambda p, a: started.append((p, a)))
    )
    monkeypatch.setattr(ci.sys, "orig_argv", ["/usr/bin/python3", "-m", "roomkit_assistant"])

    ci.restart_app(_App)
    assert quits == [True] and started == []
    ci.relaunch_if_asked()  # main()'s last call
    ci.relaunch_if_asked()

    assert started == [("/usr/bin/python3", ["-m", "roomkit_assistant"])]


def test_no_restart_while_a_job_runs(runner, qtbot, monkeypatch):
    """Quitting would kill the install midway: a cut uv tool install leaves
    the environment half built."""
    quits: list[bool] = []
    monkeypatch.setattr(ci, "_relaunch", None)

    class _App:
        @staticmethod
        def quit():
            quits.append(True)

    runner.script["code"] = "import time; time.sleep(0.5)"
    with qtbot.waitSignal(runner.finished, timeout=10000):
        assert runner.install(component_of("gemini"))
        ci.restart_app(_App)
        assert quits == []
        assert ci.busy_reason().startswith("A component is being installed")
    assert ci.busy_reason() == ""
    ci.restart_app(_App)
    assert quits == [True]


def test_quit_waits_for_a_running_job_to_finish(runner, qtbot):
    """Before: the tray's Quit killed uv midway, which can leave the
    environment half built."""
    quits: list[bool] = []

    class _App:
        @staticmethod
        def quit():
            quits.append(True)

    runner.script["code"] = "import time; time.sleep(0.5)"
    with qtbot.waitSignal(runner.finished, timeout=10000):
        assert runner.install(component_of("gemini"))
        assert ci.quit_app(_App) is False
        assert quits == []
    assert quits == [True]
    assert ci.quit_app(_App) is True


def test_no_session_starts_while_the_app_updates(runner, qtbot, monkeypatch):
    """An update replaces the code a new session would import: Live and a
    first typed message wait, the draft is kept, and the chat says why."""
    from roomkit_assistant.widgets.main_window import MainWindow

    window = MainWindow()
    qtbot.addWidget(window)
    starts: list[dict] = []

    async def start(settings, *_args, **_kwargs):
        starts.append(settings)

    monkeypatch.setattr(window._engine, "start", start)
    told: list[str] = []
    monkeypatch.setattr(window._chat, "add_info", told.append)
    monkeypatch.setattr(runner, "_process", object())  # a job runs
    monkeypatch.setattr(runner, "_key", ci.UPDATE)

    window._on_start()
    window._controls._input.setPlainText("Bonjour")
    window._on_send("Bonjour")

    assert starts == [] and window._request_task is None
    assert window._controls._input.toPlainText() == "Bonjour"
    assert len(told) == 2 and all("roomkit assistant is updating" in line for line in told)


# -- the Components tab -----------------------------------------------------------------


def _row(page, extra):
    return next(r for r in page._rows if r.component.extra == extra)


def test_the_tab_installs_and_shows_the_install_running_then_done(runner, qtbot, monkeypatch):
    monkeypatch.setattr(
        type(component_of("gemini")), "installed", lambda self: self.extra != "gemini"
    )
    page = components_page._ComponentsPage({})
    try:
        row = _row(page, "gemini")
        assert row.status.text() == "Not installed"
        assert row.action.text() == "Install"

        with qtbot.waitSignal(runner.finished, timeout=10000):
            row.action.click()
            assert row.status.text() == "Installing…"
            assert page._cancel.isVisibleTo(page)

        assert "Collecting anthropic" in page._log.toPlainText()
        assert page._progress.text() == (
            "Google Gemini is installed: restart roomkit assistant to use it."
        )
        assert page._restart.isVisibleTo(page)  # still not importable: a restart helps
    finally:
        shiboken6.delete(page)


def test_in_a_checkout_the_tab_copies_the_command(qapp, monkeypatch):
    plan = InstallPlan(Installer.COMMAND, command="uv sync --inexact --extra gemini")
    monkeypatch.setattr(components_page, "install_plan", lambda _c: plan)
    monkeypatch.setattr(
        type(component_of("gemini")), "installed", lambda self: self.extra != "gemini"
    )
    page = components_page._ComponentsPage({})
    try:
        row = _row(page, "gemini")
        assert row.action.text() == "Copy command"

        row.action.click()

        assert QApplication.clipboard().text() == "uv sync --inexact --extra gemini"
        assert row.action.text() == "Copied"
    finally:
        shiboken6.delete(page)


def test_a_tab_opened_mid_install_shows_it_running(runner, qtbot):
    runner.script["code"] = "print('Downloading torch'); import time; time.sleep(30)"
    with qtbot.waitSignal(runner.output, timeout=10000, check_params_cb=lambda s: "torch" in s):
        runner.install(component_of("pocket-tts"))

    page = components_page._ComponentsPage({})
    try:
        assert "Downloading torch" in page._log.toPlainText()
        assert page._progress.text() == "Installing Pocket TTS (local, voice cloning)…"
        assert page._cancel.isVisibleTo(page)
    finally:
        with qtbot.waitSignal(runner.finished, timeout=10000):
            runner.cancel()
        shiboken6.delete(page)


def test_reopening_after_install_keeps_the_outcome_and_restart_action(runner, qtbot, monkeypatch):
    monkeypatch.setattr(
        type(component_of("gemini")), "installed", lambda self: self.extra != "gemini"
    )
    with qtbot.waitSignal(runner.finished, timeout=10000):
        runner.install(component_of("gemini"))
    page = components_page._ComponentsPage({})
    try:
        assert "restart roomkit assistant" in page._progress.text()
        assert page._restart.isVisibleTo(page)
        assert not page._cancel.isVisibleTo(page)
        assert page._log.toPlainText()
        page.refresh()
        assert page._restart.isVisibleTo(page)
    finally:
        shiboken6.delete(page)


def test_component_filters_survive_refresh_and_clear_to_the_same_rows(qapp, monkeypatch):
    monkeypatch.setattr(
        type(component_of("gemini")), "installed", lambda self: self.extra != "gemini"
    )
    page = components_page._ComponentsPage({})
    try:
        row = _row(page, "gemini")
        page.search.setText("gemini")
        page.availability.setCurrentIndex(1)
        assert row.isHidden() and not page.empty.isHidden()
        page.refresh()
        assert page.search.text() == "gemini"
        assert row.isHidden()
        page.availability.setCurrentIndex(2)
        assert not row.isHidden()
        page.reset.click()
        assert _row(page, "gemini") is row
        assert page.search.text() == ""
        assert not page.empty.isVisibleTo(page)
    finally:
        shiboken6.delete(page)


def test_the_plan_points_the_installer_at_this_environment(runner, qtbot, monkeypatch):
    plan = InstallPlan(
        Installer.APP,
        argv=(sys.executable, "-c", "import os; print(os.environ['UV_TOOL_DIR'])"),
        command="uv tool install x",
        env=(("UV_TOOL_DIR", "/opt/tools"),),
    )
    monkeypatch.setattr(ci, "install_plan", lambda _c: plan)

    with qtbot.waitSignal(runner.finished, timeout=10000):
        runner.install(component_of("gemini"))

    assert "/opt/tools" in runner.log()


def test_an_app_update_stays_out_of_the_components_tab(runner, qtbot, monkeypatch):
    plan = InstallPlan(Installer.APP, argv=(sys.executable, "-c", "print('Updated')"), command="u")
    monkeypatch.setattr(ci, "current_version", lambda: "0.3.1")
    page = components_page._ComponentsPage({})
    try:
        with qtbot.waitSignal(runner.finished, timeout=10000):
            assert runner.update(plan)
            assert not runner.install(component_of("gemini"))  # one job at a time

        assert "Updated" in runner.log()
        assert page._log.toPlainText() == ""
        assert not page._activity.isVisibleTo(page)
        page.refresh()
        assert page._log.toPlainText() == ""
    finally:
        shiboken6.delete(page)
