"""Đăng ký và kiểm chứng cấu hình MCP Server `google-flow` trong Antigravity."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import shutil
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from flow_mcp.console_utf8 import setup_windows_console_utf8  # noqa: E402

DEFAULT_CONFIG_PATH = Path.home() / ".gemini" / "config" / "mcp_config.json"
VENV_PYTHON_EXE = PROJECT_ROOT / ".venv" / "Scripts" / "python.exe"


def build_server_entry(python_exe: str | None = None) -> dict[str, Any]:
    py = python_exe or (str(VENV_PYTHON_EXE) if VENV_PYTHON_EXE.exists() else sys.executable)
    run_mcp_path = str(PROJECT_ROOT / "run_mcp.py")
    return {
        "command": py,
        "args": [run_mcp_path],
        "env": {
            "PYTHONIOENCODING": "utf-8",
            "PYTHONUTF8": "1",
        },
    }


def register_mcp_server(
    config_path: Path = DEFAULT_CONFIG_PATH,
    python_exe: str | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Sao lưu mcp_config.json và thêm/cập nhật mục `google-flow` mà không làm mất server khác."""
    config_path = Path(config_path)
    config_path.parent.mkdir(parents=True, exist_ok=True)

    backup_path: Path | None = None
    data: dict[str, Any] = {"mcpServers": {}}

    if config_path.exists():
        raw = config_path.read_text(encoding="utf-8")
        if raw.strip():
            parsed = json.loads(raw)
            if not isinstance(parsed, dict):
                raise ValueError(f"Tệp cấu hình không phải JSON object: {config_path}")
            data = parsed
        if not isinstance(data.get("mcpServers"), dict):
            data["mcpServers"] = {}

        if not dry_run:
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            backup_path = config_path.with_name(f"{config_path.name}.bak-{stamp}")
            shutil.copy2(config_path, backup_path)

    entry = build_server_entry(python_exe=python_exe)
    data["mcpServers"]["google-flow"] = entry
    rendered = json.dumps(data, ensure_ascii=False, indent=4) + "\n"

    if not dry_run:
        tmp_path = config_path.with_suffix(".json.tmp")
        tmp_path.write_text(rendered, encoding="utf-8")
        os.replace(tmp_path, config_path)
        # Xác nhận đọc lại hợp lệ
        reloaded = json.loads(config_path.read_text(encoding="utf-8"))
        if "google-flow" not in reloaded.get("mcpServers", {}):
            raise RuntimeError("Không tìm thấy 'google-flow' sau khi ghi mcp_config.json.")

    return {
        "config_path": str(config_path),
        "backup_path": str(backup_path) if backup_path else None,
        "server_count": len(data["mcpServers"]),
        "entry": entry,
        "dry_run": dry_run,
    }


async def verify_stdio_handshake(entry: dict[str, Any]) -> list[str]:
    """Khởi chạy thật `run_mcp.py` bằng `mcp.client.stdio` và kiểm tra danh sách tool."""
    from mcp import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client

    env = dict(os.environ)
    env.update({str(k): str(v) for k, v in (entry.get("env") or {}).items()})

    server_params = StdioServerParameters(
        command=str(entry["command"]),
        args=[str(a) for a in entry.get("args", [])],
        env=env,
    )
    async with stdio_client(server_params) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            await asyncio.wait_for(session.initialize(), timeout=15.0)
            tools_res = await asyncio.wait_for(session.list_tools(), timeout=15.0)
            return sorted(t.name for t in tools_res.tools)


def verify_registered_config(config_path: Path = DEFAULT_CONFIG_PATH) -> dict[str, Any]:
    if not config_path.exists():
        raise FileNotFoundError(f"Không tìm thấy mcp_config.json tại: {config_path}")
    data = json.loads(config_path.read_text(encoding="utf-8"))
    servers = data.get("mcpServers") or {}
    if "google-flow" not in servers:
        raise KeyError("Thiếu mục 'google-flow' trong mcp_config.json.")
    entry = servers["google-flow"]
    tool_names = asyncio.run(verify_stdio_handshake(entry))
    if len(tool_names) != 21:
        raise AssertionError(f"Kỳ vọng 21 tools nhưng nhận được {len(tool_names)}: {tool_names}")
    return {
        "config_path": str(config_path),
        "entry": entry,
        "tool_count": len(tool_names),
        "tools": tool_names,
    }


def main() -> int:
    setup_windows_console_utf8()
    parser = argparse.ArgumentParser(description="Đăng ký Google Flow MCP vào Antigravity")
    parser.add_argument("--config-path", type=Path, default=DEFAULT_CONFIG_PATH)
    parser.add_argument("--python-exe", default=None)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--verify-only", action="store_true")
    args = parser.parse_args()

    try:
        if args.verify_only:
            res = verify_registered_config(args.config_path)
            print(f"[OK] Cấu hình hợp lệ tại: {res['config_path']}")
            print(f"[OK] Handshake MCP stdio thành công với {res['tool_count']} tools.")
            return 0

        res = register_mcp_server(
            config_path=args.config_path, python_exe=args.python_exe, dry_run=args.dry_run
        )
        print(f"[OK] Đã cập nhật mục 'google-flow' tại: {res['config_path']}")
        if res["backup_path"]:
            print(f"[+] Đã sao lưu bản cũ tại: {res['backup_path']}")
        if not args.dry_run:
            ver = verify_registered_config(args.config_path)
            print(f"[OK] Kiểm chứng handshake MCP stdio thành công ({ver['tool_count']} tools).")
        return 0
    except Exception as exc:
        print(f"[X] Lỗi: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
