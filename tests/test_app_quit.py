"""Quitting again while the app closes its session: the close goes on to its end."""

from __future__ import annotations

import os
import subprocess
import sys

import pytest

# Its own process: the app's QApplication and its loop's two runs, as in main().
_QUIT_TWICE = """
import asyncio, os, signal, sys
from qasync import QEventLoop
from roomkit_assistant import app as app_module

app = app_module._create_app()
loop = QEventLoop(app)
asyncio.set_event_loop(loop)
timer = app_module._quit_on_sigint(app)
again = {"sigint": lambda: os.kill(os.getpid(), signal.SIGINT), "quit": app.quit}[sys.argv[1]]


class Closing:
    async def shutdown(self):
        again()
        await asyncio.sleep(0.5)
        asyncio.get_running_loop()
        print("closed", flush=True)


loop.call_later(0.1, app.quit)
with loop:
    loop.run_forever()
    app_module._close(app, loop, Closing(), Closing())
print("left", flush=True)
"""


@pytest.mark.parametrize(
    "again",
    [
        pytest.param(
            "sigint",
            marks=pytest.mark.skipif(sys.platform == "win32", reason="os.kill ends the process"),
        ),
        "quit",
    ],
)
def test_quitting_again_does_not_cut_the_close(again):
    # A second Ctrl+C stopped the loop under the session being closed: "no
    # running event loop" from each of its tasks, then a traceback.
    done = subprocess.run(
        [sys.executable, "-c", _QUIT_TWICE, again],
        env={**os.environ, "QT_QPA_PLATFORM": "offscreen"},
        capture_output=True,
        text=True,
        timeout=60,
    )

    assert done.stdout.split() == ["closed", "closed", "left"], done.stderr
    assert "Traceback" not in done.stderr
    assert done.returncode == 0
