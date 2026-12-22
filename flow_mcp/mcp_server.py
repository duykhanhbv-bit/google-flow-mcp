"""MCP Server điều khiển Google Flow qua Playwright Chrome CDP và hậu kỳ FFmpeg."""

from __future__ import annotations

import json
import logging
import sys
from contextlib import asynccontextmanager
from typing import Any, Optional

try:
    from mcp.server.mcpserver import MCPServer
except (ImportError, ModuleNotFoundError):
    from mcp.server.fastmcp import FastMCP as MCPServer  # type: ignore

from flow_mcp.browser_driver import FlowBrowserDriver
from flow_mcp.config import FlowConfig, SelectorRegistry
from flow_mcp.flow_controller import FlowController
from flow_mcp.models import ToolResult
from flow_mcp.orchestrator import StoryboardOrchestrator
from flow_mcp.state_store import StateStore
from flow_mcp.video_assembler import assemble_video, probe_media


def _configure_logging(config: FlowConfig) -> logging.Logger:
    config.ensure_dirs()
    log_file = config.logs_dir / "mcp_server.log"
    root_logger = logging.getLogger("GoogleFlowMCP")
    root_logger.setLevel(logging.INFO)
    if not root_logger.handlers:
        fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")
        err_handler = logging.StreamHandler(sys.stderr)
        err_handler.setFormatter(fmt)
        file_handler = logging.FileHandler(log_file, encoding="utf-8")
        file_handler.setFormatter(fmt)
        root_logger.addHandler(err_handler)
        root_logger.addHandler(file_handler)
    return root_logger


config = FlowConfig()
logger = _configure_logging(config)
selectors = SelectorRegistry(config.selectors_path)
store = StateStore(config.state_path)
driver = FlowBrowserDriver(config=config, selectors=selectors)
controller = FlowController(config=config, selectors=selectors, driver=driver, store=store)
orchestrator = StoryboardOrchestrator(config=config, controller=controller, store=store)


@asynccontextmanager
async def _lifespan(_server: Any):
    try:
        yield
    finally:
        await driver.close()


mcp = MCPServer(
    name="google-flow",
    instructions=(
        "MCP Server kết nối Antigravity với Google Flow (labs.google/fx/tools/flow) qua Chrome CDP "
        "và bộ ghép video FFmpeg/FFprobe. Luôn kiểm tra flow_status trước; nếu gặp action_required "
        "(login/CAPTCHA), yêu cầu người dùng xác minh trực tiếp trên cửa sổ Chrome."
    ),
    version="1.0.0",
    lifespan=_lifespan,
)


def _err(exc: Exception) -> str:
    logger.exception("Lỗi thực thi MCP tool: %s", exc)
    return ToolResult(ok=False, status="error", message=str(exc)).to_json()


@mcp.tool()
async def flow_status() -> str:
    """Kiểm tra trạng thái kết nối Chrome CDP, trang Google Flow hiện tại và trạng thái đăng nhập/CAPTCHA."""
    try:
        return (await controller.get_status()).to_json()
    except Exception as exc:
        return _err(exc)


@mcp.tool()
async def flow_launch_browser(target_url: Optional[str] = None) -> str:
    """Mở hoặc gắn vào cửa sổ Chrome với remote-debugging-port và điều hướng đến Google Flow."""
    try:
        return (await controller.launch_browser(target_url=target_url)).to_json()
    except Exception as exc:
        return _err(exc)


@mcp.tool()
async def flow_get_signin_link(copy_to_clipboard: bool = True, flow_url: Optional[str] = None) -> str:
    """Trích xuất link Sign-In Google Flow và tùy chọn copy vào clipboard để dán sang trình duyệt đã đăng nhập sẵn."""
    try:
        return (await controller.get_signin_link(copy_to_clipboard=copy_to_clipboard, flow_url=flow_url)).to_json()
    except Exception as exc:
        return _err(exc)


@mcp.tool()
async def flow_connect_cdp(cdp_url: str) -> str:
    """Gắn MCP sang một trình duyệt Chrome/Edge khác đang mở cổng remote-debugging CDP (ví dụ http://127.0.0.1:9223)."""
    try:
        return (await controller.connect_cdp(cdp_url=cdp_url)).to_json()
    except Exception as exc:
        return _err(exc)


@mcp.tool()
async def flow_import_session(
    session_path: str,
    navigate_after: bool = True,
    target_url: Optional[str] = None,
) -> str:
    """Nạp tệp cookie JSON (Playwright storage_state hoặc Cookie-Editor) từ trình duyệt khác vào phiên Chrome của MCP."""
    try:
        return (
            await controller.import_session(
                session_path=session_path, navigate_after=navigate_after, target_url=target_url
            )
        ).to_json()
    except Exception as exc:
        return _err(exc)


@mcp.tool()
async def flow_inspect_ui(max_elements: int = 60, save_screenshot: bool = True) -> str:
    """Nội soi các phần tử UI tương tác trên trang hiện tại và chụp ảnh màn hình để kiểm tra/hiệu chỉnh selector."""
    try:
        return (await controller.inspect_ui(max_elements=max_elements, save_screenshot=save_screenshot)).to_json()
    except Exception as exc:
        return _err(exc)


@mcp.tool()
async def flow_calibrate_selector(
    action_key: str,
    strategies_json: str,
    test_now: bool = True,
) -> str:
    """Cập nhật danh sách chiến lược định vị (JSON array) cho một action_key trong config/selectors.json."""
    try:
        strategies = json.loads(strategies_json)
        if not isinstance(strategies, list):
            return ToolResult(ok=False, status="error", message="strategies_json phải là mảng JSON.").to_json()
        return (await controller.calibrate_selector(action_key=action_key, strategies=strategies, test_now=test_now)).to_json()
    except Exception as exc:
        return _err(exc)


@mcp.tool()
async def flow_open_url(url: str) -> str:
    """Điều hướng tab Google Flow hiện tại đến một URL cụ thể."""
    try:
        return (await controller.open_url(url=url)).to_json()
    except Exception as exc:
        return _err(exc)


@mcp.tool()
async def flow_create_project(name: Optional[str] = None) -> str:
    """Tạo một dự án mới trên Google Flow và lưu vào bộ nhớ cục bộ."""
    try:
        return (await controller.create_project(name=name)).to_json()
    except Exception as exc:
        return _err(exc)


@mcp.tool()
async def flow_list_projects() -> str:
    """Liệt kê các dự án trên trang Google Flow hiện tại và trong state.json."""
    try:
        return (await controller.list_projects()).to_json()
    except Exception as exc:
        return _err(exc)


@mcp.tool()
async def flow_upload_asset(file_path: str, asset_role: str = "ingredient") -> str:
    """Tải tệp ảnh/tham chiếu từ máy lên Google Flow (vai trò: ingredient, first_frame, last_frame)."""
    try:
        return (await controller.upload_asset(file_path=file_path, asset_role=asset_role)).to_json()
    except Exception as exc:
        return _err(exc)


@mcp.tool()
async def flow_generate_image(
    prompt: str,
    aspect_ratio: str = "16:9",
    wait: bool = True,
    timeout_sec: int = 180,
) -> str:
    """Tạo ảnh nhân vật/bối cảnh trên Google Flow và tùy chọn chờ hoàn tất."""
    try:
        return (
            await controller.generate_image(
                prompt=prompt, aspect_ratio=aspect_ratio, wait=wait, timeout_sec=timeout_sec
            )
        ).to_json()
    except Exception as exc:
        return _err(exc)


@mcp.tool()
async def flow_generate_video(
    prompt: str,
    mode: str = "text_to_video",
    model: Optional[str] = None,
    aspect_ratio: str = "16:9",
    first_frame_path: Optional[str] = None,
    last_frame_path: Optional[str] = None,
    ingredient_paths: Optional[list[str]] = None,
    wait: bool = True,
    timeout_sec: int = 300,
) -> str:
    """Sinh clip video Veo trên Google Flow theo chế độ text_to_video, frames_to_video hoặc ingredients_to_video."""
    try:
        return (
            await controller.generate_video(
                prompt=prompt,
                mode=mode,
                model=model,
                aspect_ratio=aspect_ratio,
                first_frame_path=first_frame_path,
                last_frame_path=last_frame_path,
                ingredient_paths=ingredient_paths,
                wait=wait,
                timeout_sec=timeout_sec,
            )
        ).to_json()
    except Exception as exc:
        return _err(exc)


@mcp.tool()
async def flow_wait_generation(job_id: str, timeout_sec: int = 300) -> str:
    """Chờ một job sinh ảnh/video hoàn tất và trả về URL media mới tạo."""
    try:
        return (await controller.wait_for_generation(job_id=job_id, timeout_sec=timeout_sec)).to_json()
    except Exception as exc:
        return _err(exc)


@mcp.tool()
async def flow_scene_action(
    action: str,
    clip_index: int = -1,
    prompt: Optional[str] = None,
    timeout_sec: int = 300,
) -> str:
    """Điều khiển Scene Builder: open_scene_builder, add_to_scene, extend, hoặc jump_to."""
    try:
        return (
            await controller.scene_action(
                action=action, clip_index=clip_index, prompt=prompt, timeout_sec=timeout_sec
            )
        ).to_json()
    except Exception as exc:
        return _err(exc)


@mcp.tool()
async def flow_download_media(
    target: str = "latest_clip",
    clip_index: int = -1,
    output_dir: Optional[str] = None,
    filename: Optional[str] = None,
) -> str:
    """Tải clip, ảnh hoặc scene đã export từ Google Flow về máy và đo thông số bằng ffprobe."""
    try:
        return (
            await controller.download_media(
                target=target, clip_index=clip_index, output_dir=output_dir, filename=filename
            )
        ).to_json()
    except Exception as exc:
        return _err(exc)


@mcp.tool()
async def flow_get_job(job_id: str) -> str:
    """Tra cứu trạng thái và kết quả của một job sinh media đã lưu trong state.json."""
    try:
        return controller.get_job(job_id=job_id).to_json()
    except Exception as exc:
        return _err(exc)


@mcp.tool()
def flow_save_storyboard(storyboard_json: str) -> str:
    """Lưu và kiểm tra hợp lệ kịch bản phân cảnh Storyboard JSON trước khi chạy tự động."""
    try:
        return orchestrator.save_storyboard(storyboard_json=storyboard_json).to_json()
    except Exception as exc:
        return _err(exc)


@mcp.tool()
async def flow_run_storyboard(
    storyboard_id: str,
    start_scene: int = 0,
    end_scene: Optional[int] = None,
    auto_assemble: bool = True,
    stop_on_error: bool = True,
) -> str:
    """Chạy tuần tự các cảnh trong storyboard (tự resume cảnh chưa xong) và ghép thành MP4 hoàn chỉnh."""
    try:
        return (
            await orchestrator.run_storyboard(
                storyboard_id=storyboard_id,
                start_scene=start_scene,
                end_scene=end_scene,
                auto_assemble=auto_assemble,
                stop_on_error=stop_on_error,
            )
        ).to_json()
    except Exception as exc:
        return _err(exc)


@mcp.tool()
def flow_assemble_final_video(
    clip_paths: list[str],
    output_path: str,
    voiceover_path: Optional[str] = None,
    bgm_path: Optional[str] = None,
    bgm_volume: float = 0.18,
    subtitles_srt_path: Optional[str] = None,
    crossfade_sec: float = 0.4,
    target_width: int = 1280,
    target_height: int = 720,
    target_fps: int = 24,
) -> str:
    """Ghép nhiều clip thành video MP4 hoàn chỉnh bằng FFmpeg (tự chuẩn hóa tỷ lệ, bù audio clip câm, trộn thoại/BGM/phụ đề)."""
    try:
        res = assemble_video(
            clip_paths=clip_paths,
            output_path=output_path,
            voiceover_path=voiceover_path,
            bgm_path=bgm_path,
            bgm_volume=bgm_volume,
            subtitles_srt_path=subtitles_srt_path,
            crossfade_sec=crossfade_sec,
            target_width=target_width,
            target_height=target_height,
            target_fps=target_fps,
        )
        return ToolResult(
            ok=True,
            status="completed",
            message=f"Đã ghép xong video tại '{res['output_path']}'.",
            data=res,
        ).to_json()
    except Exception as exc:
        return _err(exc)


@mcp.tool()
def flow_probe_media(file_path: str) -> str:
    """Đo thông số kỹ thuật thật (thời lượng, độ phân giải, fps, codec, luồng audio) bằng ffprobe."""
    try:
        probe = probe_media(file_path)
        return ToolResult(
            ok=probe.exists,
            status="ok" if probe.exists else "not_found",
            message="Đã đo thông số media." if probe.exists else f"Không tìm thấy tệp: {file_path}",
            data=probe.model_dump(),
        ).to_json()
    except Exception as exc:
        return _err(exc)


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
