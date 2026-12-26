"""Unit tests cho config, state_store, models, video_assembler và install_antigravity_mcp."""

from __future__ import annotations

import json
from pathlib import Path

from flow_mcp.config import FlowConfig, SelectorRegistry
from flow_mcp.models import JobRecord, JobStatus, ProjectRecord, StoryboardSpec
from flow_mcp.session_handoff import build_google_signin_url, normalize_cookies_for_playwright
from flow_mcp.state_store import StateStore
from flow_mcp.video_assembler import assemble_video, probe_media
from scripts.install_antigravity_mcp import register_mcp_server
from tests.mock_flow_server import create_fixture_media


def test_selector_registry_load_and_calibrate(tmp_path: Path) -> None:
    sel_file = tmp_path / "selectors.json"
    sel_file.write_text('{"new_project_button": [{"by": "testid", "value": "new-project"}]}', encoding="utf-8")

    reg = SelectorRegistry(sel_file)
    assert reg.get("new_project_button")[0]["value"] == "new-project"

    reg.update("generate_button", [{"by": "css", "value": "#gen"}])
    reloaded = SelectorRegistry(sel_file)
    assert reloaded.get("generate_button") == [{"by": "css", "value": "#gen"}]


def test_state_store_atomic_persistence_and_checkpoint(tmp_path: Path) -> None:
    state_file = tmp_path / "state.json"
    store = StateStore(state_file)
    store.upsert_project(ProjectRecord(project_id="p1", name="Demo", url="http://localhost/project/p1"))
    store.upsert_job(JobRecord(job_id="j1", job_type="video", status=JobStatus.COMPLETED, media_urls=["http://a/v.mp4"]))

    sb = StoryboardSpec.model_validate(
        {
            "storyboard_id": "sb1",
            "scenes": [{"scene_id": "s1", "prompt": "cinematic drone shot"}],
        }
    )
    store.save_storyboard(sb)
    store.update_scene_progress("sb1", "s1", status="completed", clip_path="c:/tmp/s1.mp4")

    reloaded = StateStore(state_file)
    assert reloaded.get_job("j1") is not None
    assert reloaded.get_job("j1").status == JobStatus.COMPLETED
    assert len(reloaded.list_projects()) == 1
    assert reloaded.get_storyboard_progress("sb1")["scenes"]["s1"]["status"] == "completed"


def test_video_assembler_handles_silent_and_mismatched_clips(tmp_path: Path) -> None:
    fixtures = create_fixture_media(tmp_path / "fixtures")
    out_mp4 = tmp_path / "out" / "assembled_edge_v1.0.mp4"

    # Ca biên: ghép 1 clip 1280x720 có tiếng + 1 clip 720x1280 CÂM + BGM
    res = assemble_video(
        clip_paths=[str(fixtures["clip_audio"]), str(fixtures["clip_silent"])],
        output_path=str(out_mp4),
        bgm_path=str(fixtures["bgm_audio"]),
        bgm_volume=0.15,
        crossfade_sec=0.3,
        target_width=1280,
        target_height=720,
        target_fps=24,
    )

    assert out_mp4.exists()
    probe = probe_media(out_mp4)
    assert probe.exists
    assert probe.has_video
    assert probe.has_audio
    assert probe.width == 1280
    assert probe.height == 720
    assert probe.duration_sec > 3.0
    assert res["clip_count"] == 2


def test_install_antigravity_mcp_preserves_existing_and_creates_backup(tmp_path: Path) -> None:
    cfg = tmp_path / "mcp_config.json"
    cfg.write_text(
        json.dumps({"mcpServers": {"gemini-web": {"command": "python", "args": ["run.py"]}}}, indent=2),
        encoding="utf-8",
    )

    res = register_mcp_server(config_path=cfg, dry_run=False)
    assert res["backup_path"] is not None
    assert Path(res["backup_path"]).exists()

    parsed = json.loads(cfg.read_text(encoding="utf-8"))
    assert "gemini-web" in parsed["mcpServers"]
    assert "google-flow" in parsed["mcpServers"]


def test_normalize_cookies_supports_storage_state_and_cookie_editor() -> None:
    storage_state = {
        "cookies": [
            {
                "name": "SID",
                "value": "abc",
                "domain": ".google.com",
                "path": "/",
                "secure": True,
                "httpOnly": True,
                "sameSite": "Lax",
                "expires": 1893456000,
            }
        ]
    }
    res1 = normalize_cookies_for_playwright(storage_state)
    assert len(res1) == 1
    assert res1[0]["name"] == "SID"
    assert res1[0]["sameSite"] == "Lax"

    cookie_editor = [
        {
            "name": "flow_session",
            "value": "xyz",
            "domain": "127.0.0.1",
            "path": "/",
            "sameSite": "no_restriction",
            "expirationDate": 1893456000.5,
        },
        {
            "name": "ignored_empty",
            "value": None,
        },
    ]
    res2 = normalize_cookies_for_playwright(cookie_editor)
    assert len(res2) == 1
    assert res2[0]["sameSite"] == "None"
    assert res2[0]["expires"] == 1893456000.5


def test_build_google_signin_url() -> None:
    url_legacy = build_google_signin_url("https://labs.google/fx/tools/flow")
    url_default = build_google_signin_url()
    assert url_legacy == "https://accounts.google.com/ServiceLogin?continue=https%3A%2F%2Fflow.google.com%2F"
    assert url_default == url_legacy


def test_default_config_points_to_edge_and_flow_google_com() -> None:
    cfg = FlowConfig()
    assert cfg.flow_url == "https://flow.google.com/"
    assert cfg.chrome_executable.lower().endswith("msedge.exe")


def test_detect_page_gate_treats_about_landing_as_login_required(tmp_path: Path) -> None:
    import asyncio

    from playwright.async_api import async_playwright

    from flow_mcp.browser_driver import FlowBrowserDriver
    from flow_mcp.config import FlowConfig, SelectorRegistry
    from flow_mcp.models import AuthState
    from tests.mock_flow_server import MockFlowServer

    async def run() -> tuple[AuthState, AuthState]:
        server = MockFlowServer(tmp_path / "fixtures")
        base = await server.start()
        config = FlowConfig(data_dir=tmp_path / "data", output_dir=tmp_path / "out")
        driver = FlowBrowserDriver(config, SelectorRegistry(config.selectors_path))
        try:
            async with async_playwright() as pw:
                browser = await pw.chromium.launch(headless=True)
                page = await browser.new_page()
                await page.goto(f"{base}/about")
                about_state, _ = await driver.detect_page_gate(page)
                await page.goto(f"{base}/")
                dashboard_state, _ = await driver.detect_page_gate(page)
                await browser.close()
                return about_state, dashboard_state
        finally:
            await server.stop()

    about_state, dashboard_state = asyncio.run(run())
    assert about_state == AuthState.LOGIN_REQUIRED
    assert dashboard_state == AuthState.AUTHENTICATED
