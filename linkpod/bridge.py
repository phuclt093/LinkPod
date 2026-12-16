"""Cầu nối HTTP cục bộ (127.0.0.1:17890) giúp Web LinkPod & Browser Extension giao tiếp trực tiếp với LinkPod Desktop."""

from __future__ import annotations

import json
import re
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable, Dict, List, Optional

from . import __version__
from .engine import find_ytdlp, has_ffmpeg, probe_video_info

BRIDGE_HOST = "127.0.0.1"
BRIDGE_PORT = 17890

_ALLOWED_ORIGIN_RE = re.compile(
    r"^(https://([a-z0-9-]+\.)?linkpod\.pages\.dev"
    r"|https?://(localhost|127\.0\.0\.1)(:\d+)?"
    r"|(chrome|moz|edge|safari-web)-extension://.+)$",
    re.IGNORECASE,
)


def is_allowed_origin(origin: str) -> bool:
    if not origin:
        return True
    return bool(_ALLOWED_ORIGIN_RE.match(origin.strip()))


class LinkPodBridgeServer:
    """Máy chủ HTTP siêu nhẹ chỉ lắng nghe loopback 127.0.0.1 cho Web & Extension."""

    def __init__(
        self,
        on_enqueue: Callable[[str, str, bool, bool, str], Dict[str, Any]],
        on_list_tasks: Callable[[], List[Dict[str, Any]]],
        on_open_folder: Callable[[str], bool],
        on_cancel: Callable[[str], bool],
        host: str = BRIDGE_HOST,
        port: int = BRIDGE_PORT,
    ) -> None:
        self.on_enqueue = on_enqueue
        self.on_list_tasks = on_list_tasks
        self.on_open_folder = on_open_folder
        self.on_cancel = on_cancel
        self.host = host
        self.port = port
        self._httpd: Optional[ThreadingHTTPServer] = None
        self._thread: Optional[threading.Thread] = None

    @property
    def bound_port(self) -> int:
        if self._httpd is not None:
            return int(self._httpd.server_address[1])
        return self.port

    def start(self) -> bool:
        if self._httpd is not None:
            return True
        bridge = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                return

            def _send_cors(self) -> bool:
                origin = (self.headers.get("Origin") or "").strip()
                if origin and not is_allowed_origin(origin):
                    return False
                if origin:
                    self.send_header("Access-Control-Allow-Origin", origin)
                    self.send_header("Vary", "Origin")
                else:
                    self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
                self.send_header("Access-Control-Allow-Headers", "Content-Type, X-LinkPod-Key")
                self.send_header("Access-Control-Allow-Private-Network", "true")
                return True

            def _send_json(self, code: int, payload: Dict[str, Any]) -> None:
                body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                self.send_response(code)
                self._send_cors()
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def _read_json_body(self) -> Dict[str, Any]:
                try:
                    length = int(self.headers.get("Content-Length") or 0)
                except ValueError:
                    length = 0
                if length <= 0 or length > 2 * 1024 * 1024:
                    return {}
                raw = self.rfile.read(length)
                try:
                    obj = json.loads(raw.decode("utf-8", errors="replace"))
                    return obj if isinstance(obj, dict) else {}
                except Exception:
                    return {}

            def do_OPTIONS(self) -> None:  # noqa: N802
                origin = (self.headers.get("Origin") or "").strip()
                if origin and not is_allowed_origin(origin):
                    self.send_response(403)
                    self.end_headers()
                    return
                self.send_response(204)
                self._send_cors()
                self.send_header("Content-Length", "0")
                self.end_headers()

            def do_GET(self) -> None:  # noqa: N802
                origin = (self.headers.get("Origin") or "").strip()
                if origin and not is_allowed_origin(origin):
                    self._send_json(403, {"ok": False, "error": "Origin không được phép."})
                    return

                path = urllib.parse.urlparse(self.path).path.rstrip("/") or "/"
                if path == "/api/ping":
                    self._send_json(
                        200,
                        {
                            "ok": True,
                            "app": "LinkPod",
                            "mode": "local",
                            "version": __version__,
                            "has_ytdlp": bool(find_ytdlp()),
                            "has_ffmpeg": bool(has_ffmpeg()),
                        },
                    )
                    return

                if path == "/api/tasks":
                    self._send_json(200, {"ok": True, "mode": "local", "tasks": bridge.on_list_tasks()})
                    return

                self._send_json(404, {"ok": False, "error": "Không tìm thấy endpoint."})

            def do_POST(self) -> None:  # noqa: N802
                origin = (self.headers.get("Origin") or "").strip()
                if origin and not is_allowed_origin(origin):
                    self._send_json(403, {"ok": False, "error": "Origin không được phép."})
                    return

                path = urllib.parse.urlparse(self.path).path.rstrip("/") or "/"
                data = self._read_json_body()

                if path == "/api/probe":
                    url = str(data.get("url") or "").strip()
                    if not url.startswith(("http://", "https://")):
                        self._send_json(400, {"ok": False, "error": "Liên kết không hợp lệ."})
                        return
                    cookies = str(data.get("cookies_browser") or "none")
                    ok, info = probe_video_info(url, cookies_browser=cookies)
                    self._send_json(200 if ok else 422, {"ok": ok, **info})
                    return

                if path == "/api/download":
                    url = str(data.get("url") or "").strip()
                    if not url.startswith(("http://", "https://")):
                        self._send_json(400, {"ok": False, "error": "Liên kết không hợp lệ."})
                        return
                    quality = str(data.get("quality") or "best_mp4")
                    subs = bool(data.get("subtitles", False))
                    playlist = bool(data.get("playlist", False))
                    cookies = str(data.get("cookies_browser") or "none")
                    res = bridge.on_enqueue(url, quality, subs, playlist, cookies)
                    self._send_json(200, {"ok": True, "mode": "local", **res})
                    return

                if path.startswith("/api/open-folder/"):
                    tid = path.rsplit("/", 1)[-1]
                    ok = bridge.on_open_folder(tid)
                    self._send_json(200 if ok else 404, {"ok": ok})
                    return

                if path.startswith("/api/cancel/"):
                    tid = path.rsplit("/", 1)[-1]
                    ok = bridge.on_cancel(tid)
                    self._send_json(200 if ok else 404, {"ok": ok})
                    return

                self._send_json(404, {"ok": False, "error": "Không tìm thấy endpoint."})

        try:
            ThreadingHTTPServer.allow_reuse_address = True
            self._httpd = ThreadingHTTPServer((self.host, self.port), Handler)
            self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
            self._thread.start()
            return True
        except OSError:
            self._httpd = None
            return False

    def stop(self) -> None:
        httpd = self._httpd
        self._httpd = None
        if httpd is not None:
            try:
                httpd.shutdown()
                httpd.server_close()
            except Exception:
                pass
