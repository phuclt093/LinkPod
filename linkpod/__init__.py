"""LinkPod — Công cụ tải video & âm thanh siêu tốc từ mọi trang web."""

from __future__ import annotations

from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent


def _read_version() -> str:
    vf = ROOT_DIR / "VERSION"
    if vf.is_file():
        return vf.read_text(encoding="utf-8").strip() or "1.0.0"
    return "1.0.0"


__version__ = _read_version()
