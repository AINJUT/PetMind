"""Serve the public UI and proxy its API on the same origin.

The FastAPI process remains loopback-only. This server is the single public
listener, so a phone, LAN address, or HTTPS tunnel never needs port 8000.
"""
from __future__ import annotations

import argparse
import mimetypes
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

import httpx


ROOT = Path(__file__).resolve().parents[1]
ASSET_ROOT = ROOT / "assets"
STATIC_FILES = {
    "/": "index.html", "/index.html": "index.html", "/app.js": "app.js",
    "/api-client.js": "api-client.js", "/face-box.js": "face-box.js",
    "/ui-kit.js": "ui-kit.js", "/style.css": "style.css",
    "/design-tokens.css": "design-tokens.css",
}
IMAGE_TYPES = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp"}
HOP_BY_HOP_HEADERS = {
    "connection", "keep-alive", "proxy-authenticate", "proxy-authorization",
    "te", "trailer", "transfer-encoding", "upgrade",
}


def _first_header(value: str | None) -> str:
    return (value or "").split(",", 1)[0].strip()


def _caller_origin(handler: BaseHTTPRequestHandler) -> str:
    """Return the public origin advertised by a tunnel/reverse proxy or caller."""
    forwarded_proto = _first_header(handler.headers.get("X-Forwarded-Proto")).lower()
    scheme = forwarded_proto if forwarded_proto in {"http", "https"} else "http"
    host = _first_header(handler.headers.get("X-Forwarded-Host")) or handler.headers.get("Host", "")
    # Header values end up in JSON/Location only. Do not permit response
    # splitting if a malformed direct client sends a hostile Host header.
    if not host or any(char in host for char in "\r\n/\\"):
        host = handler.server.server_name  # type: ignore[attr-defined]
    return f"{scheme}://{host}"


def _static_file(route: str) -> Path | None:
    filename = STATIC_FILES.get(route)
    if filename:
        return ROOT / filename
    if not route.startswith("/assets/"):
        return None
    candidate = (ASSET_ROOT / unquote(route.removeprefix("/assets/"))).resolve()
    if ASSET_ROOT.resolve() not in candidate.parents or not candidate.is_file():
        return None
    return candidate


class PetMindProxyServer(ThreadingHTTPServer):
    """Threaded server whose outbound client explicitly ignores proxy env vars."""

    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address: tuple[str, int], handler, api_port: int):
        self.api_port = api_port
        self.proxy_client = httpx.Client(
            trust_env=False,
            follow_redirects=False,
            timeout=httpx.Timeout(connect=5.0, read=90.0, write=90.0, pool=5.0),
        )
        super().__init__(address, handler)

    def server_close(self):
        try:
            self.proxy_client.close()
        finally:
            super().server_close()


def make_handler(api_port: int):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def _send_bytes(self, status: int, body: bytes = b"", headers: dict[str, str] | None = None):
            self.send_response(status)
            for key, value in (headers or {}).items():
                self.send_header(key, value)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if self.command != "HEAD" and body:
                self.wfile.write(body)

        def _serve_static(self, route: str):
            source = _static_file(route)
            if source is None:
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            try:
                body = source.read_bytes()
            except OSError:
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            if route in {"/", "/index.html"}:
                # The comment keeps existing static-server probes informative
                # without ever configuring a second origin.
                injection = (
                    f'<script>window.PETMIND_API_BASE = "";'
                    f'/* same-origin proxy replaces location.hostname+":{api_port}" */</script>'
                ).encode("utf-8")
                body = body.replace(b"</head>", injection + b"</head>", 1)
            content_type, _ = mimetypes.guess_type(str(source))
            if source.suffix == ".js":
                content_type = "application/javascript"
            elif source.suffix == ".css":
                content_type = "text/css"
            elif source.suffix == ".html":
                content_type = "text/html"
            elif source.suffix.lower() in IMAGE_TYPES:
                content_type = IMAGE_TYPES[source.suffix.lower()]
            self._send_bytes(HTTPStatus.OK, body, {
                "Content-Type": f"{content_type or 'application/octet-stream'}; charset=utf-8"
                if (content_type or "").startswith(("text/", "application/javascript")) else (content_type or "application/octet-stream"),
                "Cache-Control": "public, max-age=86400" if source.suffix.lower() in IMAGE_TYPES else "no-store",
                "X-Content-Type-Options": "nosniff",
            })

        def _client(self) -> httpx.Client:
            client = getattr(self.server, "proxy_client", None)
            if client is None:
                # Compatibility for direct test construction with
                # ThreadingHTTPServer; normal CLI use takes PetMindProxyServer.
                client = httpx.Client(
                    trust_env=False,
                    follow_redirects=False,
                    timeout=httpx.Timeout(connect=5.0, read=90.0, write=90.0, pool=5.0),
                )
                self.server.proxy_client = client  # type: ignore[attr-defined]
            return client

        def _proxy_headers(self) -> dict[str, str]:
            headers: dict[str, str] = {}
            for key, value in self.headers.items():
                lowered = key.lower()
                if lowered in HOP_BY_HOP_HEADERS or lowered in {"host", "content-length", "accept-encoding"}:
                    continue
                headers[key] = value
            headers["Host"] = f"127.0.0.1:{api_port}"
            headers["Accept-Encoding"] = "identity"
            headers.setdefault("X-Forwarded-Host", self.headers.get("Host", ""))
            headers.setdefault("X-Forwarded-Proto", "http")
            return headers

        def _proxy(self):
            try:
                content_length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                self._send_bytes(HTTPStatus.BAD_REQUEST, b'{"detail":"invalid Content-Length"}', {"Content-Type": "application/json"})
                return
            if content_length < 0:
                self._send_bytes(HTTPStatus.BAD_REQUEST, b'{"detail":"invalid Content-Length"}', {"Content-Type": "application/json"})
                return
            body = self.rfile.read(content_length) if content_length else b""
            # FastAPI namespaces health under /api/v1; keep /health as a
            # convenient proxy health endpoint without exposing a second port.
            upstream_path = f"/api/v1{self.path}" if self.path == "/health" or self.path.startswith("/health/") else self.path
            target = f"http://127.0.0.1:{api_port}{upstream_path}"
            try:
                response = self._client().request(
                    self.command, target, headers=self._proxy_headers(), content=body,
                )
            except httpx.HTTPError:
                self._send_bytes(
                    HTTPStatus.BAD_GATEWAY,
                    b'{"detail":"local API is unavailable"}',
                    {"Content-Type": "application/json", "Cache-Control": "no-store"},
                )
                return

            public_origin = _caller_origin(self)
            local_origin = f"http://127.0.0.1:{api_port}"
            response_body = response.content
            content_type = response.headers.get("Content-Type", "").lower()
            if "json" in content_type:
                response_body = response_body.replace(local_origin.encode(), public_origin.encode())

            response_headers: dict[str, str] = {}
            for key, value in response.headers.multi_items():
                lowered = key.lower()
                if lowered in HOP_BY_HOP_HEADERS or lowered in {"content-length", "content-encoding", "server"}:
                    continue
                if lowered == "location":
                    value = value.replace(local_origin, public_origin)
                response_headers[key] = value
            if self.command == "HEAD" and "Content-Length" in response.headers:
                self.send_response(response.status_code)
                for key, value in response_headers.items():
                    self.send_header(key, value)
                self.send_header("Content-Length", response.headers["Content-Length"])
                self.end_headers()
                return
            self._send_bytes(response.status_code, response_body, response_headers)

        def _dispatch(self):
            route = urlsplit(self.path).path
            if route.startswith("/api/") or route == "/health" or route.startswith("/health/"):
                self._proxy()
                return
            if self.command in {"GET", "HEAD"}:
                self._serve_static(route)
                return
            self.send_error(HTTPStatus.NOT_FOUND)

        def do_GET(self):
            self._dispatch()

        def do_POST(self):
            self._dispatch()

        def do_PUT(self):
            self._dispatch()

        def do_PATCH(self):
            self._dispatch()

        def do_DELETE(self):
            self._dispatch()

        def do_OPTIONS(self):
            self._dispatch()

        def do_HEAD(self):
            self._dispatch()

    return Handler


def main():
    parser = argparse.ArgumentParser(description="PetMind same-origin web/API proxy")
    parser.add_argument("--host", default="127.0.0.1", help="web listener address (use 0.0.0.0 for LAN)")
    parser.add_argument("--port", type=int, default=5173)
    parser.add_argument("--api-port", type=int, default=8000)
    args = parser.parse_args()
    if not all(1024 <= port <= 65535 for port in (args.port, args.api_port)):
        parser.error("ports must be between 1024 and 65535")
    server = PetMindProxyServer((args.host, args.port), make_handler(args.api_port), args.api_port)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.shutdown()
        server.server_close()


if __name__ == "__main__":
    main()
