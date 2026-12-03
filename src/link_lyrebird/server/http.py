"""The HTTP server: loopback only, and read only but for the settings (decisions 0024, 0025).

- It binds to 127.0.0.1 and refuses any other address.
- A request must name this server in its ``Host`` header. Otherwise a web page
  elsewhere could point its own host name at 127.0.0.1 and read the run
  through the user's browser (DNS rebinding).
- Only GET and HEAD are answered, and files only from inside the viewer bundle
  and the tile folder. The one exception is ``PUT /api/settings``, which must also
  come from this server's own pages (its ``Origin`` header) and be JSON.
"""

from __future__ import annotations

import json
import socketserver
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from link_lyrebird.server.policy import content_security_policy, online_hosts
from link_lyrebird.server.settings import MAX_BYTES, Settings, SettingsError

LOOPBACK = "127.0.0.1"
_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json",
    ".png": "image/png",
    ".svg": "image/svg+xml",
    ".wasm": "application/wasm",
    ".woff2": "font/woff2",
    ".terrain": "application/vnd.quantized-mesh",
}


class ServerError(ValueError):
    """The server cannot be started as asked."""


@dataclass(frozen=True)
class Response:
    body: bytes
    content_type: str = "application/json"
    status: int = HTTPStatus.OK
    headers: dict[str, str] = field(default_factory=dict)


Api = Callable[[str, dict[str, list[str]]], Response]
"""(path below /api/, query) -> response."""


def error(status: int, message: str) -> Response:
    return Response((json.dumps({"error": message}) + "\n").encode(), status=status)


def file_below(root: Path, relative: str) -> Path | None:
    """The file ``relative`` names inside ``root``, or None."""
    parts = relative.split("/")
    if any(p in ("", ".", "..") or any(c in p for c in "\\:\0") for p in parts):
        return None
    path = root.joinpath(*parts).resolve()
    return path if path.is_relative_to(root.resolve()) and path.is_file() else None


def _settings_reply(settings: dict[str, object]) -> Response:
    return Response((json.dumps(settings, sort_keys=True) + "\n").encode())


class LocalServer(ThreadingHTTPServer):
    """Serves ``api``, the viewer ``bundle`` and, if given, a ``tiles`` folder.

    ``port`` 0 takes a free port; :attr:`url` says which.
    """

    daemon_threads = True
    # On Windows this option would let a second program share the port.
    allow_reuse_address = sys.platform != "win32"

    def __init__(
        self,
        api: Api,
        bundle: Path,
        tiles: Path | None = None,
        *,
        host: str = LOOPBACK,
        port: int = 0,
        settings: Settings | None = None,
    ) -> None:
        if host != LOOPBACK:
            raise ServerError(f"the server binds to {LOOPBACK} only, not {host!r}")
        self.api = api
        self.bundle = bundle
        self.tiles = tiles
        self.settings = settings
        self.policy = content_security_policy(online_hosts(bundle))
        try:
            super().__init__((host, port), _Handler)
        except (OSError, OverflowError) as exc:
            raise ServerError(f"cannot listen on {host}:{port}: {exc}") from exc

    def server_bind(self) -> None:
        # HTTPServer.server_bind also looks up the host's name, which can ask a DNS server.
        socketserver.TCPServer.server_bind(self)
        self.server_name = LOOPBACK
        self.server_port = int(self.server_address[1])

    @property
    def url(self) -> str:
        return f"http://{LOOPBACK}:{self.server_port}/"

    def _names_us(self, host: str | None) -> bool:
        return host in (f"{LOOPBACK}:{self.server_port}", f"localhost:{self.server_port}")

    def store(
        self, target: str, host: str | None, origin: str | None, kind: str | None, body: bytes
    ) -> Response:
        """Answer a PUT: only the settings, and only from a page of this server."""
        if not self._names_us(host) or origin != f"http://{host}":
            return error(HTTPStatus.FORBIDDEN, "the request does not come from this server's page")
        if target != "/api/settings" or self.settings is None:
            return error(HTTPStatus.METHOD_NOT_ALLOWED, "only the settings can be written")
        if kind != "application/json":
            return error(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, "settings must be application/json")
        try:
            return _settings_reply(self.settings.write(body))
        except SettingsError as exc:
            return error(HTTPStatus.BAD_REQUEST, str(exc))

    def respond(self, target: str, host: str | None) -> Response:
        if not self._names_us(host):
            return error(HTTPStatus.FORBIDDEN, "the Host header does not name this server")
        parts = urlsplit(target)
        path = unquote(parts.path)
        if path == "/api/settings":
            return _settings_reply({} if self.settings is None else self.settings.read())
        if path.startswith("/api/"):
            query = parse_qs(parts.query, keep_blank_values=True)
            return self.api(path.removeprefix("/api/"), query)
        root, relative = self.bundle, path.removeprefix("/") or "index.html"
        if path.startswith("/tiles/"):
            if self.tiles is None:
                return error(HTTPStatus.NOT_FOUND, "the server was started without tiles")
            root, relative = self.tiles, path.removeprefix("/tiles/")
        found = file_below(root, relative)
        if found is None:
            return error(HTTPStatus.NOT_FOUND, f"no such file: {path}")
        headers = {"Content-Encoding": "gzip"} if found.suffix == ".terrain" else {}
        kind = _TYPES.get(found.suffix.lower(), "application/octet-stream")
        return Response(found.read_bytes(), kind, headers=headers)


class _Handler(BaseHTTPRequestHandler):
    server: LocalServer
    protocol_version = "HTTP/1.1"
    server_version = "lyrebird"
    sys_version = ""

    def _answer(self, with_body: bool) -> None:
        try:
            response = self.server.respond(self.path, self.headers.get("Host"))
        except Exception as exc:  # a failed request must not stop the server
            message = f"{type(exc).__name__}: {exc}"
            response = error(HTTPStatus.INTERNAL_SERVER_ERROR, message)
        self._send(response, with_body)

    def do_PUT(self) -> None:
        try:
            size = int(self.headers.get("Content-Length") or "")
        except ValueError:
            size = -1
        if not 0 <= size <= MAX_BYTES:
            self.close_connection = True  # the body is not read
            self._send(error(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "invalid size"), True)
            return
        body = self.rfile.read(size)
        headers = self.headers
        try:
            response = self.server.store(
                self.path,
                headers.get("Host"),
                headers.get("Origin"),
                headers.get("Content-Type"),
                body,
            )
        except Exception as exc:  # a full disk, for example
            response = error(HTTPStatus.INTERNAL_SERVER_ERROR, f"{type(exc).__name__}: {exc}")
        self._send(response, True)

    def _send(self, response: Response, with_body: bool) -> None:
        self.send_response(response.status)
        for name, value in {
            "Content-Type": response.content_type,
            "Content-Length": str(len(response.body)),
            "Content-Security-Policy": self.server.policy,
            "X-Content-Type-Options": "nosniff",
            "Cross-Origin-Resource-Policy": "same-origin",
            "Referrer-Policy": "no-referrer",
            "Cache-Control": "no-cache",
            **response.headers,
        }.items():
            self.send_header(name, value)
        self.end_headers()
        if with_body:
            self.wfile.write(response.body)

    def do_GET(self) -> None:
        self._answer(True)

    def do_HEAD(self) -> None:
        self._answer(False)

    def log_message(self, format: str, *args: object) -> None:
        """Requests are not logged."""
