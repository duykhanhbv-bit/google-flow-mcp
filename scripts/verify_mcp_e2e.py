"""Kiểm thử E2E thật qua MCP stdio (`run_mcp.py`) + Playwright + Mock Flow + FFmpeg."""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from flow_mcp.console_utf8 import setup_windows_console_utf8  # noqa: E402
from tests.mock_flow_server import MockFlowServer  # noqa: E402


async def run_e2e_verification(work_dir: Path | None = None) -> dict[str, Any]:
    from mcp import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client

    base_tmp = work_dir or (PROJECT_ROOT / "data" / "e2e_verify")
    base_tmp.mkdir(parents=True, exist_ok=True)
    fixture_dir = base_tmp / "fixtures"
    data_dir = base_tmp / "runtime_data"
    output_dir = base_tmp / "runtime_output"

    server = MockFlowServer(fixture_dir=fixture_dir)
    base_url = await server.start()

    try:
        env = dict(os.environ)
        env.update(
            {
                "PYTHONUTF8": "1",
                "PYTHONIOENCODING": "utf-8",
                "FLOW_MCP_LAUNCH_MODE": "playwright_headless",
                "FLOW_MCP_URL": base_url,
                "FLOW_MCP_DATA_DIR": str(data_dir),
                "FLOW_MCP_OUTPUT_DIR": str(output_dir),
                "FLOW_MCP_DISABLE_CLIPBOARD": "1",
            }
        )

        params = StdioServerParameters(
            command=sys.executable,
            args=[str(PROJECT_ROOT / "run_mcp.py")],
            env=env,
        )

        async with stdio_client(params) as (read_stream, write_stream):
            async with ClientSession(read_stream, write_stream) as session:
                await asyncio.wait_for(session.initialize(), timeout=20.0)
                tools_resp = await asyncio.wait_for(session.list_tools(), timeout=15.0)
                tool_names = sorted(t.name for t in tools_resp.tools)
                assert len(tool_names) == 21, f"Kỳ vọng 21 tools, nhận {len(tool_names)}: {tool_names}"

                async def call(name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
                    res = await asyncio.wait_for(session.call_tool(name, arguments or {}), timeout=60.0)
                    raw_text = "".join(
                        getattr(block, "text", "") for block in res.content if getattr(block, "type", "") == "text"
                    )
                    return json.loads(raw_text)

                # 1. Mở trình duyệt & kiểm tra trạng thái
                launch_res = await call("flow_launch_browser")
                assert launch_res["ok"] is True

                status_res = await call("flow_status")
                assert status_res["ok"] is True
                assert status_res["auth_state"] == "authenticated"

                # 2. Nội soi UI & tạo dự án
                inspect_res = await call("flow_inspect_ui", {"max_elements": 30, "save_screenshot": True})
                assert inspect_res["ok"] is True
                assert inspect_res["data"]["element_count"] > 0

                proj_res = await call("flow_create_project", {"name": "DuAnTestFlow"})
                assert proj_res["ok"] is True

                # 3. Tải lên tài nguyên ảnh nhân vật
                ref_img = str(server.fixtures["ref_image"])
                up_res = await call("flow_upload_asset", {"file_path": ref_img, "asset_role": "ingredient"})
                assert up_res["ok"] is True

                # 4. Lưu & chạy storyboard 2 cảnh (gồm 1 clip có tiếng + 1 clip câm lệch tỷ lệ) -> FFmpeg ghép
                storyboard = {
                    "storyboard_id": "e2e_demo",
                    "title": "E2E Demo Film",
                    "project_url": proj_res["data"]["project"]["url"],
                    "scenes": [
                        {
                            "scene_id": "canh_01",
                            "prompt": "Wide shot of a robot architect sketching in sunlight",
                            "mode": "text_to_video",
                            "aspect_ratio": "16:9",
                            "add_to_scene": True,
                        },
                        {
                            "scene_id": "canh_02",
                            "prompt": "Close up of glowing holographic city model",
                            "mode": "ingredients_to_video",
                            "ingredient_paths": [ref_img],
                            "aspect_ratio": "9:16",
                        },
                    ],
                    "audio_mix": {
                        "bgm_path": str(server.fixtures["bgm_audio"]),
                        "bgm_volume": 0.15,
                        "crossfade_sec": 0.3,
                        "target_width": 1280,
                        "target_height": 720,
                        "target_fps": 24,
                    },
                }

                save_sb = await call("flow_save_storyboard", {"storyboard_json": json.dumps(storyboard)})
                assert save_sb["ok"] is True

                run_sb = await call("flow_run_storyboard", {"storyboard_id": "e2e_demo", "auto_assemble": True})
                assert run_sb["ok"] is True, f"run_storyboard thất bại: {run_sb}"
                final_mp4 = run_sb["data"]["assembly"]["output_path"]

                probe_res = await call("flow_probe_media", {"file_path": final_mp4})
                assert probe_res["ok"] is True
                probe_data = probe_res["data"]
                assert probe_data["has_video"] is True
                assert probe_data["has_audio"] is True
                assert probe_data["width"] == 1280
                assert probe_data["height"] == 720
                assert probe_data["duration_sec"] > 2.5

                # 5. Kiểm tra Scene Builder extend & export
                ext_res = await call("flow_scene_action", {"action": "extend", "prompt": "Zoom out slowly"})
                assert ext_res["ok"] is True
                exp_res = await call(
                    "flow_download_media",
                    {"target": "export_scene", "output_dir": str(output_dir), "filename": "scene_exported.mp4"},
                )
                assert exp_res["ok"] is True
                assert Path(exp_res["data"]["saved_path"]).exists()

                # 6. Ca biên bắt buộc: trang dính CAPTCHA phải trả về status="action_required", KHÔNG tự vượt
                open_captcha = await call("flow_open_url", {"url": f"{base_url}/captcha-gate"})
                assert open_captcha["auth_state"] == "captcha_required"
                blocked_gen = await call("flow_generate_video", {"prompt": "Should stop on captcha"})
                assert blocked_gen["ok"] is False
                assert blocked_gen["status"] == "action_required"
                assert blocked_gen["auth_state"] == "captcha_required"

                # 7. Luồng Copy Sign-In Link + nạp phiên cookie + kiểm tra connect_cdp khi cổng chưa mở
                open_login = await call("flow_open_url", {"url": f"{base_url}/login-gate"})
                assert open_login["auth_state"] == "login_required"
                assert "/auth/google?continue=/" in open_login["data"].get("sign_in_url", "")

                signin_res = await call("flow_get_signin_link", {"copy_to_clipboard": False})
                assert signin_res["ok"] is True
                assert "/auth/google?continue=/" in signin_res["data"]["sign_in_url"]
                assert len(signin_res["data"]["handoff_options"]) >= 2

                cookie_file = base_tmp / "exported_cookies.json"
                cookie_file.write_text(
                    json.dumps(
                        [
                            {
                                "name": "flow_session",
                                "value": "valid_user",
                                "domain": "127.0.0.1",
                                "path": "/",
                            }
                        ]
                    ),
                    encoding="utf-8",
                )
                imp_res = await call(
                    "flow_import_session",
                    {
                        "session_path": str(cookie_file),
                        "navigate_after": True,
                        "target_url": f"{base_url}/login-gate",
                    },
                )
                assert imp_res["ok"] is True, f"import_session thất bại: {imp_res}"
                assert imp_res["auth_state"] == "authenticated"

                bad_cdp = await call("flow_connect_cdp", {"cdp_url": "http://127.0.0.1:1"})
                assert bad_cdp["ok"] is False

                return {
                    "ok": True,
                    "tool_count": len(tool_names),
                    "tools": tool_names,
                    "final_video_path": final_mp4,
                    "final_probe": probe_data,
                    "exported_scene_path": exp_res["data"]["saved_path"],
                    "captcha_guardrail": blocked_gen["auth_state"],
                    "signin_link_extracted": signin_res["data"]["sign_in_url"],
                    "session_import_auth_state": imp_res["auth_state"],
                }
    finally:
        await server.stop()


def main() -> int:
    setup_windows_console_utf8()
    result = asyncio.run(run_e2e_verification())
    print("[OK] Kiểm chứng E2E MCP `google-flow` thành công:")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
