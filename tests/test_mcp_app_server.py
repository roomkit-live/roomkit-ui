"""The local server behind MCP Apps serves one app while another holds a connection."""

from __future__ import annotations

import socket
import threading
import urllib.request

from roomkit_assistant.widgets.mcp_app_server import AppHTTPServer


def test_an_idle_connection_does_not_hold_up_another_app():
    # Chromium opens connections ahead of any request: one thread for all of
    # them waited on the first, and the next app stayed blank.
    server = AppHTTPServer()
    server.content_map["/token/app.html"] = "<p>Dice</p>"
    threading.Thread(target=server.serve_forever, daemon=True).start()
    host, port = server.server_address[:2]
    try:
        with (
            socket.create_connection((host, port)),
            urllib.request.urlopen(f"http://{host}:{port}/token/app.html", timeout=3) as page,
        ):
            assert page.read() == b"<p>Dice</p>"
    finally:
        server.shutdown()
        server.server_close()
