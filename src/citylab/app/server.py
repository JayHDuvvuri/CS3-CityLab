"""HTTP server for the app. Local use only: it binds to 127.0.0.1, and
rejects requests whose Host or Origin is another site."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from citylab.adapters.sumo_inputs import SumoSpecError
from citylab.app.corridors import CORRIDORS, Corridor, CorridorError, load_corridor
from citylab.app.runner import TestStore, run_test

STATIC = Path(__file__).parent / "static"
FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.css": ("app.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/overpass.woff2": ("overpass.woff2", "font/woff2"),
}
MAX_BODY = 64 * 1024


class CorridorCache:
    def __init__(self, load=load_corridor):
        self._load, self._lock, self._items = load, threading.Lock(), {}

    def __call__(self, cid: str) -> Corridor:
        with self._lock:
            if cid not in self._items:
                self._items[cid] = self._load(cid)
            return self._items[cid]


def make_server(port: int, folder: Path, load=load_corridor, run=run_test) -> ThreadingHTTPServer:
    corridors = CorridorCache(load)
    store = TestStore(folder, corridors, run)

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):
            pass

        def _send(self, status: int, body: bytes, ctype="application/json", **headers):
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; "
                                                        "img-src 'self' data:; frame-ancestors 'none'")
            for k, v in headers.items():
                self.send_header(k.replace("_", "-"), v)
            self.end_headers()
            self.wfile.write(body)

        def _json(self, obj, status=200):
            self._send(status, json.dumps(obj).encode())

        def _error(self, status, message):
            self.close_connection = True  # the body may be unread
            self._send(status, json.dumps({"error": message}).encode(), Connection="close")

        def _local(self) -> bool:
            port = self.server.server_address[1]
            hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
            origin = self.headers.get("Origin")
            return self.headers.get("Host") in hosts and (origin is None or urlsplit(origin).netloc in hosts)

        def _handle(self, fn):
            if not self._local():
                return self._error(403, "This app only answers on this computer.")
            try:
                fn(urlsplit(self.path).path)
            except (CorridorError, SumoSpecError) as exc:
                self._error(400, str(exc))
            except BrokenPipeError:
                pass

        def do_GET(self):
            self._handle(self._get)

        def do_POST(self):
            self._handle(self._post)

        def _get(self, path):
            if path in FILES:
                name, ctype = FILES[path]
                return self._send(200, (STATIC / name).read_bytes(), ctype)
            parts = path.strip("/").split("/")
            if parts == ["api", "corridors"]:
                return self._json([{"id": k, **v} for k, v in CORRIDORS.items()])
            if parts[:2] == ["api", "corridors"] and len(parts) == 3:
                return self._json(corridors(parts[2]).payload())
            if parts == ["api", "tests"]:
                return self._json(store.list())
            if parts[:2] == ["api", "tests"] and len(parts) == 3:
                test = store.get(parts[2])
                return self._json(test) if test else self._error(404, "That test was not found.")
            if parts[:2] == ["api", "tests"] and len(parts) == 4 and parts[3] == "replay":
                data = store.replay(parts[2])
                if data is None:
                    return self._error(404, "This test has no replay.")
                return self._send(200, data, Content_Encoding="gzip")
            self._error(404, "Not found.")

        def _post(self, path):
            if self.headers.get_content_type() != "application/json":
                return self._error(415, "Send JSON.")
            try:
                size = int(self.headers.get("Content-Length", ""))
            except ValueError:
                return self._error(411, "Content-Length is required.")
            if not 0 <= size <= MAX_BODY:
                return self._error(413, "The request is too large.")
            try:
                body = json.loads(self.rfile.read(size) or b"{}")
            except ValueError:
                return self._error(400, "The request is not valid JSON.")
            if not isinstance(body, dict):
                return self._error(400, "The request must be a JSON object.")
            parts = path.strip("/").split("/")
            if parts == ["api", "tests"]:
                return self._json({"id": store.submit(body)}, 201)
            if parts[:2] == ["api", "tests"] and len(parts) == 4 and parts[3] == "cancel":
                return self._json({"cancelled": store.cancel(parts[2])})
            self._error(404, "Not found.")

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.daemon_threads = True
    server.store = store
    return server
