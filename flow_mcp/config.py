"""Cấu hình hệ thống và quản lý selector có thể hiệu chỉnh động."""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _default_browser_executable() -> str:
    env_override = os.environ.get("FLOW_MCP_BROWSER_PATH") or os.environ.get("FLOW_MCP_CHROME_PATH", "")
    edge_candidates = [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        shutil.which("msedge") or "",
    ]
    chrome_candidates = [
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        shutil.which("chrome") or "",
        shutil.which("google-chrome") or "",
    ]
    prefer = os.environ.get("FLOW_MCP_BROWSER", "edge").strip().lower()
    ordered = (
        [env_override, *chrome_candidates, *edge_candidates]
        if prefer == "chrome"
        else [env_override, *edge_candidates, *chrome_candidates]
    )
    for item in ordered:
        if item and Path(item).exists():
            return item
    return r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"


class FlowConfig(BaseModel):
    """Cấu hình runtime của Google Flow MCP Server."""

    project_root: Path = Field(default=PROJECT_ROOT)
    flow_url: str = Field(
        default_factory=lambda: os.environ.get("FLOW_MCP_URL", "https://flow.google.com/")
    )
    cdp_url: str = Field(
        default_factory=lambda: os.environ.get("FLOW_MCP_CDP_URL", "http://127.0.0.1:9222")
    )
    launch_mode: Literal["cdp", "playwright_headless"] = Field(
        default_factory=lambda: (
            "playwright_headless"
            if os.environ.get("FLOW_MCP_LAUNCH_MODE", "cdp").lower() == "playwright_headless"
            else "cdp"
        )
    )
    chrome_executable: str = Field(default_factory=_default_browser_executable)
    data_dir: Path = Field(
        default_factory=lambda: Path(os.environ.get("FLOW_MCP_DATA_DIR", str(PROJECT_ROOT / "data")))
    )
    output_dir: Path = Field(
        default_factory=lambda: Path(os.environ.get("FLOW_MCP_OUTPUT_DIR", str(PROJECT_ROOT / "output")))
    )
    chrome_profile_dir: Path = Field(
        default_factory=lambda: Path(
            os.environ.get("FLOW_MCP_PROFILE_DIR", str(PROJECT_ROOT / "data" / "edge_profile"))
        )
    )
    selectors_path: Path = Field(
        default_factory=lambda: Path(
            os.environ.get("FLOW_MCP_SELECTORS_PATH", str(PROJECT_ROOT / "config" / "selectors.json"))
        )
    )
    default_timeout_sec: int = Field(
        default_factory=lambda: int(os.environ.get("FLOW_MCP_TIMEOUT_SEC", "300"))
    )

    @property
    def state_path(self) -> Path:
        return self.data_dir / "state.json"

    @property
    def screenshots_dir(self) -> Path:
        return self.data_dir / "screenshots"

    @property
    def logs_dir(self) -> Path:
        return self.data_dir / "logs"

    def ensure_dirs(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.chrome_profile_dir.mkdir(parents=True, exist_ok=True)
        self.screenshots_dir.mkdir(parents=True, exist_ok=True)
        self.logs_dir.mkdir(parents=True, exist_ok=True)


class SelectorRegistry:
    """Đọc, tra cứu và lưu cấu hình selector từ JSON."""

    def __init__(self, selectors_path: Path) -> None:
        self.selectors_path = Path(selectors_path)
        self._selectors: dict[str, list[dict[str, Any]]] = {}
        self.reload()

    def reload(self) -> None:
        if self.selectors_path.exists():
            raw = self.selectors_path.read_text(encoding="utf-8")
            data = json.loads(raw) if raw.strip() else {}
            if isinstance(data, dict):
                self._selectors = {
                    str(k): list(v) if isinstance(v, list) else []
                    for k, v in data.items()
                }
                return
        self._selectors = {}

    def all_keys(self) -> list[str]:
        return sorted(self._selectors.keys())

    def get(self, action_key: str) -> list[dict[str, Any]]:
        return list(self._selectors.get(action_key, []))

    def update(self, action_key: str, strategies: list[dict[str, Any]]) -> None:
        self._selectors[action_key] = strategies
        self.selectors_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = self.selectors_path.with_suffix(".json.tmp")
        payload = json.dumps(self._selectors, ensure_ascii=False, indent=2) + "\n"
        tmp_path.write_text(payload, encoding="utf-8")
        os.replace(tmp_path, self.selectors_path)
