"""Локальний HTTP-сервер лише для цього вікна: віддає інтерфейс і аудіо з підтримкою Range
(без Range плеєр не вміє перемотувати). Слухає тільки 127.0.0.1, шлях захищено випадковим токеном."""
from __future__ import annotations

import logging
import mimetypes
import secrets
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable

log = logging.getLogger(__name__)

TYPES = {
    ".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8", ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml", ".png": "image/png", ".ico": "image/x-icon",
    ".txt": "text/plain; charset=utf-8", ".wav": "audio/wav", ".flac": "audio/flac",
    ".mp3": "audio/mpeg", ".ogg": "audio/ogg", ".m4a": "audio/mp4", ".woff2": "font/woff2",
}
CHUNK = 256 * 1024
# Браузер тримає ≤ 6 з'єднань на сервер, а <audio> не відпускає з'єднання, поки буферизує.
# Віддаючи аудіо порціями, ми звільняємо з'єднання — інакше 7-ма й 8-ма доріжки не завантажаться.
MEDIA_SLICE = 3 * 1024 * 1024
MEDIA_EXT = {".wav", ".flac", ".mp3", ".ogg", ".m4a"}


def _inside(base: Path, rel: str) -> Path | None:
    try:
        target = (base / rel).resolve()
        base = base.resolve()
    except (OSError, ValueError):
        return None
    if target != base and base not in target.parents:
        return None
    return target if target.is_file() else None


class MediaServer:
    def __init__(self, ui_dir: Path, library_dir: Callable[[], Path]) -> None:
        self.ui_dir = ui_dir
        self.library_dir = library_dir
        self.token = secrets.token_urlsafe(18)
        self.httpd: ThreadingHTTPServer | None = None
        self.dev_api = None  # лише для режиму розробки --serve: HTTP-міст до методів Api

    @property
    def base(self) -> str:
        assert self.httpd is not None
        return f"http://127.0.0.1:{self.httpd.server_address[1]}/{self.token}"

    def start(self) -> None:
        server = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, fmt, *args):  # тиша в консолі
                pass

            def do_HEAD(self):
                self._serve(head=True)

            def do_GET(self):
                self._serve(head=False)

            def do_POST(self):
                import json

                parts = urllib.parse.urlsplit(self.path).path.lstrip("/").split("/")
                api = server.dev_api
                if (api is None or len(parts) != 3 or parts[1] != "api" or parts[2].startswith("_")
                        or not secrets.compare_digest(parts[0], server.token)):
                    self.send_error(404)
                    return
                fn = getattr(api, parts[2], None)
                if not callable(fn):
                    self.send_error(404)
                    return
                length = int(self.headers.get("Content-Length") or 0)
                try:
                    args = json.loads(self.rfile.read(length) or b"[]")
                    result = fn(*args)
                except Exception as exc:  # noqa: BLE001
                    result = {"error": str(exc)}
                body = json.dumps(result, ensure_ascii=False).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def _resolve(self) -> Path | None:
                path = urllib.parse.urlsplit(self.path).path
                parts = path.lstrip("/").split("/", 2)
                if len(parts) < 3 or not secrets.compare_digest(parts[0], server.token):
                    return None
                area, rest = parts[1], urllib.parse.unquote(parts[2])
                if area == "ui":
                    return _inside(server.ui_dir, rest or "index.html")
                if area == "lib":
                    return _inside(server.library_dir(), rest)
                return None

            def _serve(self, head: bool) -> None:
                target = self._resolve()
                if target is None:
                    self.send_error(404)
                    return
                size = target.stat().st_size
                ctype = TYPES.get(target.suffix.lower()) or mimetypes.guess_type(target.name)[0] or "application/octet-stream"
                start, end = 0, size - 1
                rng = self.headers.get("Range")
                status = 200
                if rng and rng.startswith("bytes="):
                    a, _, b = rng[6:].split(",")[0].partition("-")
                    try:
                        if a:
                            start = int(a)
                            end = int(b) if b else size - 1
                        else:  # останні N байт
                            start = max(0, size - int(b))
                        end = min(end, size - 1)
                    except ValueError:
                        start, end = 0, size - 1
                    if start > end or start >= size:
                        self.send_response(416)
                        self.send_header("Content-Range", f"bytes */{size}")
                        self.send_header("Content-Length", "0")
                        self.end_headers()
                        return
                    status = 206
                    if target.suffix.lower() in MEDIA_EXT:
                        end = min(end, start + MEDIA_SLICE - 1)
                self.send_response(status)
                self.send_header("Content-Type", ctype)
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Length", str(end - start + 1))
                self.send_header("Cache-Control", "no-cache")
                if status == 206:
                    self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
                self.end_headers()
                if head:
                    return
                try:
                    with open(target, "rb") as f:
                        f.seek(start)
                        remaining = end - start + 1
                        while remaining > 0:
                            chunk = f.read(min(CHUNK, remaining))
                            if not chunk:
                                break
                            self.wfile.write(chunk)
                            remaining -= len(chunk)
                except (ConnectionError, OSError):
                    pass  # плеєр перервав завантаження (перемотування) — це нормально

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.httpd.daemon_threads = True
        threading.Thread(target=self.httpd.serve_forever, name="media-server", daemon=True).start()
        log.info("Локальний сервер: %s", self.base.rsplit("/", 1)[0])

    def stop(self) -> None:
        if self.httpd:
            self.httpd.shutdown()
