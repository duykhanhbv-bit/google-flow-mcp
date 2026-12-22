"""Pytest wrapper cho kiểm thử E2E MCP stdio đầy đủ."""

from __future__ import annotations

import asyncio
from pathlib import Path

from scripts.verify_mcp_e2e import run_e2e_verification


def test_full_mcp_stdio_e2e_pipeline(tmp_path: Path) -> None:
    res = asyncio.run(run_e2e_verification(work_dir=tmp_path))
    assert res["ok"] is True
    assert res["tool_count"] == 21
    assert res["final_probe"]["width"] == 1280
    assert res["final_probe"]["height"] == 720
    assert res["final_probe"]["has_audio"] is True
    assert res["final_probe"]["duration_sec"] > 2.5
    assert res["captcha_guardrail"] == "captcha_required"
    assert "/auth/google?continue=/" in res["signin_link_extracted"]
    assert res["session_import_auth_state"] == "authenticated"
