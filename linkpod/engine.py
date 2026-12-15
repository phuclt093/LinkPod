"""Lõi phân tích link & tải video đa nền tảng cho LinkPod (dùng yt-dlp + ffmpeg)."""

from __future__ import annotations

import json
import os
import re
import shutil
import stat
import subprocess
import threading
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from .config import data_dir

YTDLP_LINUX_RELEASE_URL = "https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp"

QUALITY_PRESETS: List[Tuple[str, str]] = [
    ("best_mp4", "Tốt nhất (MP4 tự động)"),
    ("2160", "4K Ultra HD (2160p)"),
    ("1080", "Full HD (1080p)"),
    ("720", "HD (720p)"),
    ("480", "SD gọn nhẹ (480p)"),
    ("mp3", "Chỉ âm thanh (MP3 320kbps)"),
    ("m4a", "Chỉ âm thanh gốc (M4A)"),
]

COOKIES_BROWSERS: List[Tuple[str, str]] = [
    ("none", "Không dùng cookie"),
    ("firefox", "Firefox"),
    ("chrome", "Google Chrome"),
    ("chromium", "Chromium"),
    ("edge", "Microsoft Edge"),
]

_URL_RE = re.compile(r"https?://[^\s<>'\"`]+", re.IGNORECASE)
_PCT_RE = re.compile(r"(\d+(?:\.\d+)?)%")


@dataclass
class DownloadTask:
    task_id: str
    url: str
    title: str = ""
    platform: str = "Web"
    quality: str = "best_mp4"
    status: str = "queued"      # queued | downloading | merging | done | failed | cancelled
    progress: float = 0.0
    speed: str = ""
    eta: str = ""
    size_text: str = ""
    filepath: str = ""
    error: str = ""
    created_at: float = field(default_factory=time.time)


def extract_urls(raw_text: str) -> List[str]:
    """Tách danh sách URL hợp lệ, loại bỏ trùng lặp và giữ nguyên thứ tự."""
    if not raw_text:
        return []
    seen = set()
    out: List[str] = []
    for m in _URL_RE.finditer(raw_text):
        u = m.group(0).rstrip(".,);]")
        if u and u not in seen:
            seen.add(u)
            out.append(u)
    return out


def detect_platform(url: str) -> str:
    """Nhận diện nền tảng video từ URL để hiển thị nhãn trực quan."""
    try:
        host = (urllib.parse.urlparse(url).hostname or "").lower()
    except Exception:
        host = ""
    if any(k in host for k in ("youtube.com", "youtu.be", "music.youtube.com")):
        return "YouTube"
    if any(k in host for k in ("facebook.com", "fb.watch", "fb.com")):
        return "Facebook"
    if "tiktok.com" in host:
        return "TikTok"
    if "instagram.com" in host:
        return "Instagram"
    if any(k in host for k in ("x.com", "twitter.com")):
        return "X / Twitter"
    if "bilibili.com" in host:
        return "Bilibili"
    if "vimeo.com" in host:
        return "Vimeo"
    if "dailymotion.com" in host:
        return "Dailymotion"
    if any(url.lower().split("?", 1)[0].endswith(ext) for ext in (".mp4", ".webm", ".mkv", ".m3u8", ".mp3")):
        return "Link trực tiếp"
    return host.replace("www.", "") or "Web"


def format_duration(seconds: Any) -> str:
    try:
        sec = int(float(seconds))
    except (TypeError, ValueError):
        return ""
    if sec <= 0:
        return ""
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def managed_ytdlp_path() -> Path:
    return data_dir() / "yt-dlp"


def find_ytdlp() -> Optional[str]:
    """Tìm binary `yt-dlp` (ưu tiên bản tự quản lý mới nhất của LinkPod, rồi tới PATH hệ thống)."""
    local = managed_ytdlp_path()
    if local.is_file() and os.access(local, os.X_OK):
        return str(local)
    sys_bin = shutil.which("yt-dlp")
    if sys_bin:
        return sys_bin
    return None


def has_ffmpeg() -> bool:
    return bool(shutil.which("ffmpeg"))


def ensure_ytdlp(on_progress: Optional[Callable[[str], None]] = None, force_update: bool = False) -> Tuple[bool, str]:
    """Tự tải hoặc cập nhật binary `yt-dlp` chính chủ từ GitHub Releases (không cần sudo / pip)."""
    if not force_update:
        existing = find_ytdlp()
        if existing:
            return True, existing

    dest = managed_ytdlp_path()
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(".tmp")
    if on_progress:
        on_progress("Đang tải lõi yt-dlp mới nhất từ GitHub Releases…")
    try:
        req = urllib.request.Request(
            YTDLP_LINUX_RELEASE_URL,
            headers={"User-Agent": "LinkPod/1.0"},
        )
        with urllib.request.urlopen(req, timeout=45) as resp, open(tmp, "wb") as out:
            while True:
                chunk = resp.read(65536)
                if not chunk:
                    break
                out.write(chunk)
        os.chmod(tmp, os.stat(tmp).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        tmp.replace(dest)
        return True, str(dest)
    except Exception as exc:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
        return False, f"Không tải được yt-dlp: {exc}"


def build_ytdlp_args(
    ytdlp_bin: str,
    url: str,
    output_dir: Path,
    quality: str = "best_mp4",
    download_subtitles: bool = False,
    allow_playlist: bool = False,
    cookies_browser: str = "none",
    ffmpeg_available: Optional[bool] = None,
) -> List[str]:
    """Sinh danh sách tham số chuẩn tối ưu cho yt-dlp theo chất lượng & tùy chọn người dùng."""
    ff = has_ffmpeg() if ffmpeg_available is None else bool(ffmpeg_available)
    out_tpl = str(output_dir / "%(title).140B [%(id)s].%(ext)s")

    args = [
        ytdlp_bin,
        "--newline",
        "--no-color",
        "--ignore-errors",
        "--concurrent-fragments", "4",
        "--progress-template",
        "download:__LP__|%(progress._percent_str)s|%(progress._speed_str)s|%(progress._eta_str)s|%(progress._total_bytes_estimate_str)s",
        "--print", "after_move:__LP_FILE__|%(filepath)s",
        "-o", out_tpl,
    ]

    if not allow_playlist:
        args.append("--no-playlist")

    if quality == "mp3":
        args.extend(["-f", "bestaudio/best", "-x", "--audio-format", "mp3", "--audio-quality", "0"])
    elif quality == "m4a":
        args.extend(["-f", "bestaudio[ext=m4a]/bestaudio/best", "-x", "--audio-format", "m4a"])
    elif quality in ("2160", "1080", "720", "480"):
        h = int(quality)
        if ff:
            fmt = f"bestvideo[height<={h}][ext=mp4]+bestaudio[ext=m4a]/bestvideo[height<={h}]+bestaudio/best[height<={h}]/best"
            args.extend(["-f", fmt, "--merge-output-format", "mp4"])
        else:
            args.extend(["-f", f"best[height<={h}][ext=mp4]/best[height<={h}]/best"])
    else:
        if ff:
            args.extend(["-f", "bestvideo[ext=mp4]+bestaudio[ext=m4a]/bestvideo+bestaudio/best", "--merge-output-format", "mp4"])
        else:
            args.extend(["-f", "best[ext=mp4]/best"])

    if download_subtitles and quality not in ("mp3", "m4a"):
        args.extend(["--write-subs", "--write-auto-subs", "--sub-langs", "vi,en", "--convert-subs", "srt"])

    if cookies_browser and cookies_browser != "none":
        args.extend(["--cookies-from-browser", cookies_browser])

    args.append(url)
    return args


def parse_progress_line(line: str) -> Optional[Dict[str, Any]]:
    """Phân tích dòng tiến trình `__LP__|pct|speed|eta|size` hoặc đường dẫn kết quả `__LP_FILE__|...`."""
    s = (line or "").strip()
    if not s:
        return None
    if s.startswith("__LP_FILE__|"):
        fp = s.split("|", 1)[1].strip()
        return {"type": "file", "filepath": fp}
    if s.startswith("__LP__|"):
        parts = s.split("|")
        if len(parts) >= 5:
            pct_str = parts[1].strip()
            m = _PCT_RE.search(pct_str)
            pct = max(0.0, min(1.0, float(m.group(1)) / 100.0)) if m else 0.0
            def _clean(v: str) -> str:
                x = v.strip()
                return "" if x in ("NA", "N/A", "Unknown", "None") else x
            return {
                "type": "progress",
                "progress": pct,
                "speed": _clean(parts[2]),
                "eta": _clean(parts[3]),
                "size": _clean(parts[4]),
            }
    if "[Merger]" in s or "[ExtractAudio]" in s or "[ffmpeg]" in s:
        return {"type": "merging"}
    return None


def probe_video_info(url: str, cookies_browser: str = "none", timeout: float = 25.0) -> Tuple[bool, Dict[str, Any]]:
    """Lấy nhanh thông tin video (tiêu đề, kênh, thời lượng, các độ phân giải có sẵn)."""
    ok, ytdlp = ensure_ytdlp()
    if not ok:
        return False, {"error": ytdlp}

    cmd = [ytdlp, "--dump-single-json", "--no-playlist", "--no-warnings", "--skip-download"]
    if cookies_browser and cookies_browser != "none":
        cmd.extend(["--cookies-from-browser", cookies_browser])
    cmd.append(url)
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        if r.returncode != 0 or not r.stdout.strip():
            err = (r.stderr or r.stdout or "Không phân tích được liên kết này.").strip()
            return False, {"error": err.splitlines()[-1][:220]}
        info = json.loads(r.stdout)
        heights = sorted(
            {
                int(f.get("height") or 0)
                for f in (info.get("formats") or [])
                if isinstance(f, dict) and int(f.get("height") or 0) >= 240
            },
            reverse=True,
        )
        return True, {
            "title": str(info.get("title") or url),
            "uploader": str(info.get("uploader") or info.get("channel") or ""),
            "duration": format_duration(info.get("duration")),
            "platform": detect_platform(url),
            "heights": heights[:6],
            "is_playlist": info.get("_type") == "playlist",
            "entry_count": len(info.get("entries") or []) if info.get("_type") == "playlist" else 1,
        }
    except subprocess.TimeoutExpired:
        return False, {"error": "Hết thời gian phân tích liên kết (timeout)."}
    except Exception as exc:
        return False, {"error": str(exc)}
