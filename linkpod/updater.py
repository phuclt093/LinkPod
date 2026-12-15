"""Bộ tự động kiểm tra & cập nhật 1 chạm cho LinkPod (GitHub Releases + Cloudflare Pages fallback)."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

GITHUB_REPO = "phuclt093/LinkPod"
LATEST_API_URL = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
FALLBACK_MANIFEST_URL = "https://linkpod.pages.dev/update.json"
DOWNLOAD_PAGE = "https://linkpod.pages.dev/download.html"


def parse_version(v: str) -> Tuple[int, ...]:
    nums = [int(x) for x in re.findall(r"\d+", str(v or ""))]
    return tuple(nums) if nums else (0,)


def compare_versions(a: str, b: str) -> int:
    pa, pb = list(parse_version(a)), list(parse_version(b))
    n = max(len(pa), len(pb))
    pa += [0] * (n - len(pa))
    pb += [0] * (n - len(pb))
    return (pa > pb) - (pa < pb)


def select_linux_deb_asset(assets: List[Dict[str, Any]], arch: str = "amd64") -> Optional[Dict[str, Any]]:
    debs = [a for a in (assets or []) if str(a.get("name", "")).lower().endswith(".deb")]
    for a in debs:
        if arch in str(a.get("name", "")).lower():
            return a
    return debs[0] if debs else None


def _fetch_json(url: str, timeout: float = 8.0) -> Dict[str, Any]:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "LinkPod-Updater/1.0",
            "Accept": "application/vnd.github+json, application/json",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def fetch_latest_release(current_version: str, arch: str = "amd64") -> Dict[str, Any]:
    data: Optional[Dict[str, Any]] = None
    for url in (LATEST_API_URL, FALLBACK_MANIFEST_URL):
        try:
            data = _fetch_json(url)
            if isinstance(data, dict) and (data.get("tag_name") or data.get("version")):
                break
        except Exception:
            continue
    if not data:
        raise RuntimeError("Không kết nối được tới máy chủ cập nhật LinkPod.")

    latest = str(data.get("version") or data.get("tag_name") or "").lstrip("vV").strip()
    asset = select_linux_deb_asset(data.get("assets") or [], arch=arch)
    return {
        "current_version": current_version,
        "latest_version": latest,
        "update_available": bool(latest) and compare_versions(latest, current_version) > 0,
        "notes": str(data.get("notes") or data.get("body") or ""),
        "html_url": str(data.get("html_url") or DOWNLOAD_PAGE),
        "asset": asset,
    }


def download_deb(
    url: str,
    filename: str,
    on_progress: Optional[Callable[[int, int], None]] = None,
) -> Path:
    dest = Path(tempfile.gettempdir()) / (os.path.basename(filename) or "linkpod-update.deb")
    req = urllib.request.Request(url, headers={"User-Agent": "LinkPod-Updater/1.0"})
    with urllib.request.urlopen(req, timeout=60) as resp, open(dest, "wb") as out:
        total = int(resp.headers.get("Content-Length") or 0)
        done = 0
        while True:
            chunk = resp.read(65536)
            if not chunk:
                break
            out.write(chunk)
            done += len(chunk)
            if on_progress:
                on_progress(done, total)
    return dest


def install_deb(deb_path: Path) -> Tuple[bool, str]:
    if shutil.which("pkexec"):
        r = subprocess.run(
            ["pkexec", "apt-get", "install", "-y", str(deb_path)],
            capture_output=True,
            text=True,
        )
        if r.returncode == 0:
            return True, "Đã cài đặt LinkPod phiên bản mới thành công!"
        return False, (r.stderr or r.stdout or "Cài đặt bị hủy hoặc thất bại.").strip()[:240]
    subprocess.Popen(["xdg-open", str(deb_path)])
    return False, "Đã mở tệp .deb bằng trình cài gói hệ thống."
