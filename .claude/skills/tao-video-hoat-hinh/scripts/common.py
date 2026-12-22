"""Đường dẫn và tiện ích dùng chung cho các script của skill."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent.parent
PROJECT_ROOT = next(p for p in SKILL_DIR.parents if (p / "flow_mcp").is_dir())
K_TTS = Path(os.environ.get("K_TTS_HOME", PROJECT_ROOT.parent / "K_TTS"))
sys.path.insert(0, str(PROJECT_ROOT))

from flow_mcp.console_utf8 import setup_windows_console_utf8  # noqa: E402

setup_windows_console_utf8()


def work_dir(arg: str) -> Path:
    p = Path(arg)
    p = p if p.is_absolute() else PROJECT_ROOT / p
    if not (p / "scenes.json").exists():
        raise SystemExit(f"[X] Không thấy {p / 'scenes.json'}")
    return p.resolve()


def load(work: Path) -> dict:
    return json.loads((work / "scenes.json").read_text(encoding="utf-8"))


def save(work: Path, data: dict) -> None:
    (work / "scenes.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def pick_scene(data: dict, key: str) -> dict:
    found = [s for s in data["scenes"] if s["id"] == key or s["id"].startswith(key + "_")]
    if len(found) != 1:
        raise SystemExit(f"[X] Cảnh '{key}' khớp {len(found)} mục")
    return found[0]
