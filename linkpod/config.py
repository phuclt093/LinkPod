"""Quản lý cấu hình & lịch sử tải xuống cục bộ cho LinkPod."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional

DEFAULT_CONFIG: Dict[str, Any] = {
    "download_dir": str(Path.home() / "Downloads" / "LinkPod"),
    "quality": "best_mp4",          # best_mp4 | 2160 | 1080 | 720 | 480 | mp3 | m4a
    "download_subtitles": False,
    "allow_playlist": False,
    "cookies_browser": "none",      # none | firefox | chrome | chromium | edge
    "max_concurrent": 3,
    "dark_mode": True,
}


def config_dir() -> Path:
    d = Path(os.environ.get("XDG_CONFIG_HOME", str(Path.home() / ".config"))) / "linkpod"
    d.mkdir(parents=True, exist_ok=True)
    return d


def data_dir() -> Path:
    d = Path(os.environ.get("XDG_DATA_HOME", str(Path.home() / ".local" / "share"))) / "linkpod"
    d.mkdir(parents=True, exist_ok=True)
    return d


def load_config(custom_dir: Optional[Path] = None) -> Dict[str, Any]:
    cfg = dict(DEFAULT_CONFIG)
    root = custom_dir or config_dir()
    p = root / "config.json"
    if p.is_file():
        try:
            loaded = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                cfg.update(loaded)
        except Exception:
            pass
    return cfg


def save_config(cfg: Dict[str, Any], custom_dir: Optional[Path] = None) -> Path:
    root = custom_dir or config_dir()
    root.mkdir(parents=True, exist_ok=True)
    p = root / "config.json"
    merged = dict(DEFAULT_CONFIG)
    merged.update(cfg)
    p.write_text(json.dumps(merged, indent=2, ensure_ascii=False), encoding="utf-8")
    return p


def load_history(custom_dir: Optional[Path] = None) -> List[Dict[str, Any]]:
    root = custom_dir or data_dir()
    p = root / "history.json"
    if not p.is_file():
        return []
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def save_history(items: List[Dict[str, Any]], custom_dir: Optional[Path] = None) -> Path:
    root = custom_dir or data_dir()
    root.mkdir(parents=True, exist_ok=True)
    p = root / "history.json"
    p.write_text(json.dumps(items[:80], indent=2, ensure_ascii=False), encoding="utf-8")
    return p
