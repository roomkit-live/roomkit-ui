"""An MCP endpoint behind OAuth, with its authorization server, on 127.0.0.1."""

from __future__ import annotations

import json
import threading
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlencode, urlparse


class AuthServer:
    """``protected=False``: the MCP endpoint answers without a token.

    ``iss`` is the issuer named in the redirect (RFC 9207), its own by default.
    """

    def __init__(self, *, protected: bool = True, iss: str | None = None) -> None:
        self.protected = protected
        self.opened: list[str] = []
        self.redirects: list[str] = []  # redirect URIs, as registered
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args) -> None:
                pass

            def _answer(self, status: int, body: dict | None = None, **headers: str) -> None:
                raw = json.dumps(body or {}).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                for name, value in headers.items():
                    self.send_header(name.replace("_", "-"), value)
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self) -> None:  # noqa: N802
                if self.path.startswith("/.well-known/oauth-protected-resource"):
                    self._answer(
                        200, {"resource": outer.url, "authorization_servers": [outer.base]}
                    )
                elif self.path.startswith("/.well-known/oauth-authorization-server"):
                    self._answer(200, outer.metadata)
                elif self.path == "/mcp":
                    self._mcp()
                else:
                    self._answer(404)

            def do_POST(self) -> None:  # noqa: N802
                body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
                if self.path == "/register":
                    client = json.loads(body)
                    outer.redirects += client["redirect_uris"]
                    self._answer(201, {**client, "client_id": "registered"})
                elif self.path == "/token":
                    self._answer(200, {"access_token": "granted", "token_type": "Bearer"})
                elif self.path == "/mcp":
                    self._mcp()
                else:
                    self._answer(404)

            def _mcp(self) -> None:
                if not outer.protected or self.headers.get("Authorization") == "Bearer granted":
                    self._answer(405)  # authorized; no MCP server behind it
                else:
                    self._answer(401, WWW_Authenticate="Bearer")

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.base = f"http://127.0.0.1:{self._server.server_address[1]}"
        self.url = f"{self.base}/mcp"
        self._iss = iss
        self.metadata = {
            "issuer": self.base,
            "authorization_endpoint": f"{self.base}/authorize",
            "token_endpoint": f"{self.base}/token",
            "registration_endpoint": f"{self.base}/register",
            "response_types_supported": ["code"],
            "code_challenge_methods_supported": ["S256"],
            "authorization_response_iss_parameter_supported": True,
        }

    def __enter__(self) -> AuthServer:
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *_exc) -> None:
        self._server.shutdown()
        self._server.server_close()

    def consent(self, url: str) -> None:
        """The user's browser: agrees at once, and follows the redirect."""
        self.opened.append(url)
        query = parse_qs(urlparse(url).query)
        answer = {
            "code": "a-code",
            "state": query["state"][0],
            "iss": self._iss or self.metadata["issuer"],
        }
        target = f"{query['redirect_uri'][0]}?{urlencode(answer)}"
        threading.Thread(target=lambda: urllib.request.urlopen(target, timeout=5)).start()
