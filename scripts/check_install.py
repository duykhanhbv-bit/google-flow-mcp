"""Kiểm tra nhanh bản cài: MCP server khởi động, đủ tool, Edge CDP và FFmpeg."""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import sys
import urllib.request
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from flow_mcp.console_utf8 import setup_windows_console_utf8  # noqa: E402

EXPECTED_TOOLS = 21
CDP_PORT = 9222


async def probe_server() -> tuple[list[str], dict]:
    from mcp import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client

    params = StdioServerParameters(
        command=sys.executable,
        args=[str(PROJECT_ROOT / "run_mcp.py")],
        env={**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"},
    )
    async with stdio_client(params) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            await asyncio.wait_for(session.initialize(), timeout=30.0)
            tools = await asyncio.wait_for(session.list_tools(), timeout=30.0)
            result = await asyncio.wait_for(session.call_tool("flow_status", {}), timeout=30.0)
            status = json.loads(result.content[0].text)
            return sorted(t.name for t in tools.tools), status


def cdp_browser() -> str | None:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{CDP_PORT}/json/version", timeout=2) as resp:
            return json.loads(resp.read().decode("utf-8")).get("Browser", "?")
    except Exception:
        return None


def main() -> int:
    setup_windows_console_utf8()
    try:
        tools, status = asyncio.run(probe_server())
    except Exception as exc:
        print(f"[X] MCP server không khởi động được: {exc}")
        return 1

    if len(tools) != EXPECTED_TOOLS:
        print(f"[X] MCP server có {len(tools)} tool, kỳ vọng {EXPECTED_TOOLS}.")
        return 1
    print(f"[OK] MCP server google-flow chạy được, đủ {len(tools)} tool flow_*.")
    auth_state = status.get("auth_state")
    mark = "[OK]" if auth_state in ("authenticated", "not_connected") else "[!]"
    print(f"{mark} flow_status: {status.get('message')} (auth_state={auth_state})")

    browser = cdp_browser()
    if browser:
        print(f"[OK] Edge CDP đang mở ở cổng {CDP_PORT} ({browser}).")
    else:
        print(f"[!] Chưa có trình duyệt ở cổng {CDP_PORT}: chạy 2_MO_EDGE_FLOW.bat rồi đăng nhập Google Flow.")

    if shutil.which("ffmpeg") and shutil.which("ffprobe"):
        print("[OK] Có FFmpeg và FFprobe.")
    else:
        print("[!] Chưa có FFmpeg/FFprobe: chỉ cần khi ghép video (winget install Gyan.FFmpeg).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
