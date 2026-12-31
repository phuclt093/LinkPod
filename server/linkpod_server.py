#!/usr/bin/env python3
"""LinkPod Remote Server — Backend API độc lập cho VPS / Docker (Oracle Free Tier, Ubuntu...).

Triển khai cùng bộ API với LinkPod Local Bridge để Web (linkpod.pages.dev) và Extension
có thể tải video 4K/1080p/MP3 trực tiếp mà không cần cài ứng dụng desktop.
"""

from __future__ import annotations

import json
import mimetypes
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import uuid
from dataclasses import asdict, dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional

# Cho phép chạy trực tiếp hoặc trong container không cần cài package ngoài
ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from linkpod import __version__  # noqa: E402
from linkpod.engine import (  # noqa: E402
    build_ytdlp_args,
    detect_platform,
    ensure_ytdlp,
    find_ytdlp,
    has_ffmpeg,
    parse_progress_line,
    probe_video_info,
)

HOST = os.environ.get("LINKPOD_HOST", "0.0.0.0")
PORT = int(os.environ.get("LINKPOD_PORT", "17890"))
API_KEY = os.environ.get("LINKPOD_API_KEY", "").strip()
COOKIES_FILE = os.environ.get("LINKPOD_COOKIES_FILE", "").strip()
ALLOWED_ORIGINS = os.environ.get("LINKPOD_ALLOWED_ORIGINS", "*").strip()
MAX_CONCURRENT = max(1, int(os.environ.get("LINKPOD_MAX_CONCURRENT", "2")))
FILE_TTL_SEC = max(120, int(os.environ.get("LINKPOD_FILE_TTL", "1800")))
WORK_DIR = Path(os.environ.get("LINKPOD_WORK_DIR", str(Path(tempfile.gettempdir()) / "linkpod-server")))
WORK_DIR.mkdir(parents=True, exist_ok=True)


@dataclass
class ServerTask:
    task_id: str
    url: str
    title: str = ""
    platform: str = "Web"
    quality: str = "best_mp4"
    status: str = "queued"
    progress: float = 0.0
    speed: str = ""
    eta: str = ""
    size_text: str = ""
    filepath: str = ""
    filename: str = ""
    error: str = ""
    created_at: float = field(default_factory=time.time)
    finished_at: float = 0.0


class LinkPodRemoteEngine:
    def __init__(self, work_dir: Path = WORK_DIR, max_concurrent: int = MAX_CONCURRENT) -> None:
        self.work_dir = work_dir
        self.work_dir.mkdir(parents=True, exist_ok=True)
        self._sem = threading.Semaphore(max_concurrent)
        self._capacity = max_concurrent * 3
        self._lock = threading.Lock()
        self._tasks: Dict[str, ServerTask] = {}
        self._order: List[str] = []
        self._procs: Dict[str, subprocess.Popen] = {}

    def cleanup_expired(self, ttl_sec: int = FILE_TTL_SEC) -> int:
        now = time.time()
        removed = 0
        with self._lock:
            expired_ids = [
                tid
                for tid, t in self._tasks.items()
                if t.status in ("done", "failed", "cancelled")
                and (now - (t.finished_at or t.created_at)) > ttl_sec
            ]
            for tid in expired_ids:
                self._tasks.pop(tid, None)
                if tid in self._order:
                    self._order.remove(tid)
                removed += 1
        for tid in expired_ids:
            shutil.rmtree(self.work_dir / tid, ignore_errors=True)
        return removed

    def enqueue(self, url: str, quality: str = "best_mp4", subtitles: bool = False, playlist: bool = False) -> ServerTask:
        tid = uuid.uuid4().hex[:12]
        task = ServerTask(
            task_id=tid,
            url=url,
            title=url,
            platform=detect_platform(url),
            quality=quality,
            status="queued",
        )
        with self._lock:
            if sum(t.status not in ("done", "failed", "cancelled")
                   for t in self._tasks.values()) >= self._capacity:
                raise OverflowError("Hàng đợi đã đầy. Mở LinkPod Desktop hoặc thử lại sau.")
            self._tasks[tid] = task
            self._order.insert(0, tid)
        threading.Thread(target=self._run, args=(task, subtitles, playlist), daemon=True).start()
        return task

    def _run(self, task: ServerTask, subtitles: bool, playlist: bool) -> None:
        with self._sem:
            if task.status == "cancelled":
                return
            ok, ytdlp_bin = ensure_ytdlp()
            if not ok:
                task.status = "failed"
                task.error = ytdlp_bin
                task.finished_at = time.time()
                return

            task.status = "downloading"
            out_dir = self.work_dir / task.task_id
            out_dir.mkdir(parents=True, exist_ok=True)
            cmd = build_ytdlp_args(
                ytdlp_bin=ytdlp_bin,
                url=task.url,
                output_dir=out_dir,
                quality=task.quality,
                download_subtitles=subtitles,
                allow_playlist=playlist,
                cookies_browser="none",
            )
            if COOKIES_FILE and Path(COOKIES_FILE).is_file():
                cmd[1:1] = ["--cookies", COOKIES_FILE]

            try:
                proc = subprocess.Popen(
                    cmd,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    bufsize=1,
                )
                with self._lock:
                    self._procs[task.task_id] = proc
                last_err = ""
                assert proc.stdout is not None
                for raw in proc.stdout:
                    if task.status == "cancelled":
                        break
                    line = raw.strip()
                    if not line:
                        continue
                    parsed = parse_progress_line(line)
                    if parsed:
                        pt = parsed["type"]
                        if pt == "progress":
                            task.progress = parsed["progress"]
                            task.speed = parsed["speed"]
                            task.eta = parsed["eta"]
                            if parsed["size"]:
                                task.size_text = parsed["size"]
                        elif pt == "merging":
                            task.status = "merging"
                            task.progress = 0.99
                        elif pt == "file" and parsed["filepath"]:
                            task.filepath = parsed["filepath"]
                            p = Path(task.filepath)
                            task.filename = p.name
                            task.title = p.stem
                    elif line.startswith("[download] Destination:"):
                        dp = line.split("Destination:", 1)[1].strip()
                        if dp:
                            p = Path(dp)
                            task.title = p.stem
                            if not task.filepath:
                                task.filepath = dp
                                task.filename = p.name
                    elif "ERROR:" in line:
                        last_err = line.split("ERROR:", 1)[1].strip()[:220]

                rc = proc.wait()
                with self._lock:
                    self._procs.pop(task.task_id, None)

                # Nếu chưa bắt được filepath qua --print thì quét file lớn nhất trong out_dir
                if not (task.filepath and Path(task.filepath).is_file()):
                    files = [f for f in out_dir.iterdir() if f.is_file() and not f.name.endswith(".part")]
                    if files:
                        best = max(files, key=lambda f: f.stat().st_size)
                        task.filepath = str(best)
                        task.filename = best.name
                        task.title = best.stem

                if task.status == "cancelled":
                    shutil.rmtree(out_dir, ignore_errors=True)
                elif rc == 0 or (task.filepath and Path(task.filepath).is_file()):
                    task.status = "done"
                    task.progress = 1.0
                    if task.filepath and Path(task.filepath).is_file():
                        mb = Path(task.filepath).stat().st_size / (1024 * 1024)
                        task.size_text = f"{mb:.1f} MB"
                else:
                    task.status = "failed"
                    task.error = last_err or f"Lỗi yt-dlp ({rc})"
            except Exception as exc:
                with self._lock:
                    self._procs.pop(task.task_id, None)
                if task.status != "cancelled":
                    task.status = "failed"
                    task.error = str(exc)
            task.finished_at = time.time()

    def list_tasks(self) -> List[Dict[str, Any]]:
        self.cleanup_expired()
        with self._lock:
            items = [self._tasks[tid] for tid in self._order[:30] if tid in self._tasks]
        out: List[Dict[str, Any]] = []
        for t in items:
            d = asdict(t)
            d.pop("filepath", None)
            if t.status == "done" and t.filepath and Path(t.filepath).is_file():
                d["download_url"] = f"/api/file/{t.task_id}"
            out.append(d)
        return out

    def get_file(self, task_id: str) -> Optional[Path]:
        with self._lock:
            t = self._tasks.get(task_id)
        if not t or not t.filepath:
            return None
        p = Path(t.filepath)
        return p if p.is_file() else None

    def cancel(self, task_id: str) -> bool:
        with self._lock:
            t = self._tasks.get(task_id)
            proc = self._procs.pop(task_id, None)
        if not t:
            return False
        t.status = "cancelled"
        t.finished_at = time.time()
        if proc is not None:
            try:
                proc.terminate()
            except Exception:
                pass
        return True


def create_server(host: str = HOST, port: int = PORT, engine: Optional[LinkPodRemoteEngine] = None) -> ThreadingHTTPServer:
    eng = engine or LinkPodRemoteEngine()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            print(f"[LinkPod-Server] {self.address_string()} - {format % args}", flush=True)

        def _send_cors(self) -> None:
            origin = (self.headers.get("Origin") or "").strip()
            allow = origin if (ALLOWED_ORIGINS == "*" and origin) else ALLOWED_ORIGINS
            self.send_header("Access-Control-Allow-Origin", allow or "*")
            self.send_header("Vary", "Origin")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, X-LinkPod-Key")
            self.send_header("Access-Control-Allow-Private-Network", "true")

        def _authorized(self, query_params: Dict[str, List[str]]) -> bool:
            if not API_KEY:
                return True
            hdr = (self.headers.get("X-LinkPod-Key") or "").strip()
            q = (query_params.get("key") or [""])[0].strip()
            return hdr == API_KEY or q == API_KEY

        def _send_json(self, code: int, payload: Dict[str, Any]) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self._send_cors()
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _read_json(self) -> Dict[str, Any]:
            try:
                n = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                n = 0
            if n <= 0 or n > 1024 * 1024:
                return {}
            try:
                obj = json.loads(self.rfile.read(n).decode("utf-8", errors="replace"))
                return obj if isinstance(obj, dict) else {}
            except Exception:
                return {}

        def do_OPTIONS(self) -> None:  # noqa: N802
            self.send_response(204)
            self._send_cors()
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_GET(self) -> None:  # noqa: N802
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path.rstrip("/") or "/"
            qs = urllib.parse.parse_qs(parsed.query)

            if path == "/api/ping":
                self._send_json(
                    200,
                    {
                        "ok": True,
                        "app": "LinkPod",
                        "mode": "server",
                        "version": __version__,
                        "auth_required": bool(API_KEY),
                        "has_ytdlp": bool(find_ytdlp()),
                        "has_ffmpeg": bool(has_ffmpeg()),
                    },
                )
                return

            if not self._authorized(qs):
                self._send_json(401, {"ok": False, "error": "Thiếu hoặc sai X-LinkPod-Key."})
                return

            if path == "/api/tasks":
                self._send_json(200, {"ok": True, "mode": "server", "tasks": eng.list_tasks()})
                return

            if path.startswith("/api/file/"):
                tid = path.rsplit("/", 1)[-1]
                fp = eng.get_file(tid)
                if fp is None:
                    self._send_json(404, {"ok": False, "error": "Tệp không tồn tại hoặc đã hết hạn."})
                    return
                ctype = mimetypes.guess_type(fp.name)[0] or "application/octet-stream"
                enc_name = urllib.parse.quote(fp.name)
                ascii_fallback = fp.name.encode("ascii", "ignore").decode("ascii").replace('"', "") or f"video{fp.suffix}"
                self.send_response(200)
                self._send_cors()
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(fp.stat().st_size))
                self.send_header(
                    "Content-Disposition",
                    f'attachment; filename="{ascii_fallback}"; filename*=UTF-8\'\'{enc_name}',
                )
                self.end_headers()
                with open(fp, "rb") as f:
                    while True:
                        chunk = f.read(65536)
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                return

            self._send_json(404, {"ok": False, "error": "Không tìm thấy endpoint."})

        def do_POST(self) -> None:  # noqa: N802
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path.rstrip("/") or "/"
            qs = urllib.parse.parse_qs(parsed.query)
            if not self._authorized(qs):
                self._send_json(401, {"ok": False, "error": "Thiếu hoặc sai X-LinkPod-Key."})
                return

            data = self._read_json()
            if path == "/api/probe":
                url = str(data.get("url") or "").strip()
                if not url.startswith(("http://", "https://")):
                    self._send_json(400, {"ok": False, "error": "Liên kết không hợp lệ."})
                    return
                ok, info = probe_video_info(url)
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
                try:
                    task = eng.enqueue(url, quality=quality, subtitles=subs, playlist=playlist)
                except OverflowError as exc:
                    self._send_json(429, {"ok": False, "error": str(exc)})
                    return
                self._send_json(200, {"ok": True, "mode": "server", "task_id": task.task_id, "platform": task.platform})
                return

            if path.startswith("/api/cancel/"):
                tid = path.rsplit("/", 1)[-1]
                ok = eng.cancel(tid)
                self._send_json(200 if ok else 404, {"ok": ok})
                return

            self._send_json(404, {"ok": False, "error": "Không tìm thấy endpoint."})

    ThreadingHTTPServer.allow_reuse_address = True
    return ThreadingHTTPServer((host, port), Handler)


def main() -> None:
    httpd = create_server(HOST, PORT)
    print(f"LinkPod Remote Server v{__version__} đang chạy tại http://{HOST}:{PORT} (TTL={FILE_TTL_SEC}s)", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()


if __name__ == "__main__":
    main()
