"""Điều khiển các nghiệp vụ trên UI Google Flow qua FlowBrowserDriver."""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import time
import uuid
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urljoin

from playwright.async_api import Locator, Page

from flow_mcp.browser_driver import ActionRequiredError, FlowBrowserDriver
from flow_mcp.config import FlowConfig, SelectorRegistry
from flow_mcp.models import AuthState, JobRecord, JobStatus, ProjectRecord, ToolResult
from flow_mcp.session_handoff import (
    build_google_signin_url,
    copy_to_windows_clipboard,
    normalize_cookies_for_playwright,
)
from flow_mcp.state_store import StateStore
from flow_mcp.video_assembler import probe_media

logger = logging.getLogger("GoogleFlowMCP.Controller")


class FlowController:
    """Thực thi các thao tác trên Google Flow: dự án, upload, sinh ảnh/video, Scene Builder, tải file."""

    def __init__(
        self,
        config: FlowConfig,
        selectors: SelectorRegistry,
        driver: FlowBrowserDriver,
        store: StateStore,
    ) -> None:
        self.config = config
        self.selectors = selectors
        self.driver = driver
        self.store = store

    def _action_required_result(self, exc: ActionRequiredError) -> ToolResult:
        payload: dict[str, Any] = {
            "auth_state": exc.auth_state.value,
            "screenshot_path": exc.screenshot_path,
        }
        msg = exc.message
        if exc.sign_in_url:
            payload["sign_in_url"] = exc.sign_in_url
            msg += " Có thể gọi flow_get_signin_link để copy link đăng nhập."
        return ToolResult(
            ok=False,
            status="action_required",
            auth_state=exc.auth_state.value,
            screenshot_path=exc.screenshot_path,
            message=msg,
            data=payload,
        )

    async def _fill_prompt(self, loc: Locator, prompt: str) -> None:
        tag = await loc.evaluate("el => el.tagName.toLowerCase()")
        if tag in ("textarea", "input"):
            await loc.click()
            await loc.fill(prompt)
        else:
            await loc.click()
            await loc.press("Control+A")
            await loc.press("Backspace")
            await loc.page.keyboard.insert_text(prompt)

    async def _collect_media_urls(self, page: Page, kind: str = "video") -> list[str]:
        if kind == "video":
            urls = await page.evaluate(
                """() => {
                    const out = [];
                    for (const v of document.querySelectorAll('video')) {
                        const s = v.currentSrc || v.getAttribute('src') || (v.querySelector('source') && v.querySelector('source').getAttribute('src')) || '';
                        if (s && !s.includes('gstatic.com/aitestkitchen/website/flow/quick_actions/')) out.push(s);
                    }
                    for (const t of document.querySelectorAll("img[alt*='Hình thu nhỏ' i], img[alt*='thumbnail' i]")) {
                        const s = t.currentSrc || t.getAttribute('src') || '';
                        if (s) out.push(s);
                    }
                    return out;
                }"""
            )
            return [str(u) for u in urls if u]

        urls = await page.evaluate(
            """() => {
                const out = [];
                for (const img of document.querySelectorAll('[data-testid="generated-image"] img, img[data-flow-result="image"], img')) {
                    const s = img.currentSrc || img.getAttribute('src') || '';
                    if (s && !s.startsWith('data:image/svg')) out.push(s);
                }
                return out;
            }"""
        )
        return [str(u) for u in urls if u]

    async def _switch_mode(self, page: Page, mode: str) -> None:
        mode_map = {
            "text_to_video": "mode_text_to_video",
            "frames_to_video": "mode_frames_to_video",
            "ingredients_to_video": "mode_ingredients_to_video",
            "image": "mode_image",
        }
        key = mode_map.get(mode)
        if key:
            found = await self.driver.resolve_optional_locator(key, page=page, timeout_ms=700)
            if found:
                await found[0].click()
                return

        select_found = await self.driver.resolve_optional_locator("mode_selector", page=page, timeout_ms=700)
        if select_found:
            try:
                await select_found[0].select_option(value=mode)
            except Exception:
                pass

    async def _select_optional_dropdown(self, page: Page, action_key: str, value: Optional[str]) -> None:
        if not value:
            return
        found = await self.driver.resolve_optional_locator(action_key, page=page, timeout_ms=600)
        if not found:
            return
        loc = found[0]
        tag = await loc.evaluate("el => el.tagName.toLowerCase()")
        if tag == "select":
            try:
                await loc.select_option(value=value)
            except Exception:
                try:
                    await loc.select_option(label=value)
                except Exception:
                    pass

    async def get_status(self) -> ToolResult:
        async with self.driver.lock:
            cdp_ok = self.driver.is_cdp_reachable() if self.config.launch_mode == "cdp" else False
            page = await self.driver.get_active_page()
            if page is None:
                return ToolResult(
                    ok=True,
                    status="ok",
                    auth_state=AuthState.NOT_CONNECTED.value,
                    message="Chưa kết nối với trình duyệt Google Flow.",
                    data={
                        "launch_mode": self.config.launch_mode,
                        "cdp_url": self.config.cdp_url,
                        "cdp_reachable": cdp_ok,
                        "flow_url": self.config.flow_url,
                        "projects_cached": len(self.store.list_projects()),
                    },
                )
            auth_state, gate_msg = await self.driver.detect_page_gate(page)
            data: dict[str, Any] = {
                "launch_mode": self.config.launch_mode,
                "cdp_url": self.config.cdp_url,
                "cdp_reachable": cdp_ok,
                "current_url": page.url,
                "auth_state": auth_state.value,
                "projects_cached": len(self.store.list_projects()),
            }
            if auth_state == AuthState.LOGIN_REQUIRED:
                data["sign_in_url"] = await self.driver.extract_signin_url(page)
            return ToolResult(
                ok=True,
                status="ok",
                auth_state=auth_state.value,
                message=gate_msg,
                data=data,
            )

    async def launch_browser(self, target_url: Optional[str] = None) -> ToolResult:
        async with self.driver.lock:
            info = await self.driver.launch_chrome_cdp(target_url=target_url)
            page = await self.driver.connect(auto_launch=False)
            auth_state, gate_msg = await self.driver.detect_page_gate(page)
            data = {**info, "auth_state": auth_state.value}
            if auth_state == AuthState.LOGIN_REQUIRED:
                data["sign_in_url"] = await self.driver.extract_signin_url(page)
            return ToolResult(
                ok=True,
                status="ok" if auth_state == AuthState.AUTHENTICATED else "action_required",
                auth_state=auth_state.value,
                message=gate_msg,
                data=data,
            )

    async def open_url(self, url: str) -> ToolResult:
        async with self.driver.lock:
            page = await self.driver.open_url(url)
            auth_state, gate_msg = await self.driver.detect_page_gate(page)
            data: dict[str, Any] = {"url": page.url, "auth_state": auth_state.value}
            if auth_state == AuthState.LOGIN_REQUIRED:
                data["sign_in_url"] = await self.driver.extract_signin_url(page)
            return ToolResult(
                ok=True,
                status="ok" if auth_state == AuthState.AUTHENTICATED else "action_required",
                auth_state=auth_state.value,
                message=gate_msg,
                data=data,
            )

    async def get_signin_link(
        self,
        copy_to_clipboard: bool = True,
        flow_url: Optional[str] = None,
    ) -> ToolResult:
        """Lấy link Sign-In và copy vào clipboard để mở ở trình duyệt đã đăng nhập sẵn."""
        async with self.driver.lock:
            page = await self.driver.get_active_page()
            if page is not None and not flow_url:
                sign_in_url = await self.driver.extract_signin_url(page)
            else:
                sign_in_url = build_google_signin_url(flow_url or self.config.flow_url)

        copied = False
        clipboard_note = "Không yêu cầu copy vào clipboard."
        if copy_to_clipboard:
            copied, clipboard_note = copy_to_windows_clipboard(sign_in_url)

        handoff_options = [
            "Cách 1 (Khuyên dùng khi trình duyệt kia đang bật CDP): dán link vào trình duyệt đã đăng nhập sẵn để mở Google Flow, sau đó gọi flow_connect_cdp(cdp_url='http://127.0.0.1:<port>') để MCP gắn trực tiếp vào trình duyệt đó.",
            "Cách 2 (Trình duyệt thường không mở CDP): dán link vào trình duyệt đã đăng nhập sẵn, vào Google Flow rồi xuất cookie JSON (Cookie-Editor hoặc Playwright storage_state) và nạp bằng flow_import_session(session_path=...).",
            "Cách 3 (Nhanh tại chỗ): dán link vào cửa sổ Chrome CDP của MCP (hồ sơ data/chrome_profile), đăng nhập một lần để lưu phiên lâu dài.",
        ]
        return ToolResult(
            ok=True,
            status="ok",
            message=f"Đã lấy link Sign-In. {clipboard_note}",
            data={
                "sign_in_url": sign_in_url,
                "copied_to_clipboard": copied,
                "clipboard_note": clipboard_note,
                "handoff_options": handoff_options,
            },
        )

    async def connect_cdp(self, cdp_url: str) -> ToolResult:
        """Gắn MCP sang trình duyệt Chrome/Edge khác đang mở cổng CDP."""
        async with self.driver.lock:
            info = await self.driver.switch_cdp_url(cdp_url)
            page = await self.driver.get_active_page()
            auth_state, gate_msg = await self.driver.detect_page_gate(page)
            data = {**info, "auth_state": auth_state.value}
            if auth_state == AuthState.LOGIN_REQUIRED and page is not None:
                data["sign_in_url"] = await self.driver.extract_signin_url(page)
            return ToolResult(
                ok=True,
                status="ok" if auth_state == AuthState.AUTHENTICATED else "action_required",
                auth_state=auth_state.value,
                message=gate_msg,
                data=data,
            )

    async def import_session(
        self,
        session_path: str,
        navigate_after: bool = True,
        target_url: Optional[str] = None,
    ) -> ToolResult:
        """Nạp tệp cookie JSON (Cookie-Editor hoặc Playwright storage_state) vào phiên Chrome MCP."""
        src = Path(session_path)
        if not src.exists() or not src.is_file():
            return ToolResult(ok=False, status="error", message=f"Không tìm thấy tệp phiên: {session_path}")

        try:
            raw_json = json.loads(src.read_text(encoding="utf-8"))
        except Exception as exc:
            return ToolResult(ok=False, status="error", message=f"Tệp phiên không phải JSON hợp lệ: {exc}")

        async with self.driver.lock:
            active_page = await self.driver.get_active_page()
            fallback_url = target_url or (active_page.url if active_page is not None else "") or self.config.flow_url
            cookies = normalize_cookies_for_playwright(raw_json, fallback_url=fallback_url)
            nav_target = (target_url or self.config.flow_url) if navigate_after else None
            page = await self.driver.import_cookies(cookies, navigate_url=nav_target)
            auth_state, gate_msg = await self.driver.detect_page_gate(page)
            data: dict[str, Any] = {
                "cookies_imported": len(cookies),
                "current_url": page.url,
                "auth_state": auth_state.value,
            }
            if auth_state == AuthState.LOGIN_REQUIRED:
                data["sign_in_url"] = await self.driver.extract_signin_url(page)
            return ToolResult(
                ok=auth_state == AuthState.AUTHENTICATED,
                status="ok" if auth_state == AuthState.AUTHENTICATED else "action_required",
                auth_state=auth_state.value,
                message=f"Đã nạp {len(cookies)} cookie. {gate_msg}",
                data=data,
            )

    async def inspect_ui(self, max_elements: int = 60, save_screenshot: bool = True) -> ToolResult:
        async with self.driver.lock:
            info = await self.driver.inspect_ui(max_elements=max_elements, save_screenshot=save_screenshot)
            return ToolResult(
                ok=True,
                status="ok",
                auth_state=info.get("auth_state"),
                screenshot_path=info.get("screenshot_path"),
                message=f"Đã thu thập {info.get('element_count', 0)} phần tử UI.",
                data=info,
            )

    async def calibrate_selector(
        self, action_key: str, strategies: list[dict[str, Any]], test_now: bool = True
    ) -> ToolResult:
        if not strategies:
            return ToolResult(ok=False, status="error", message="Danh sách strategies không được rỗng.")
        self.selectors.update(action_key, strategies)
        matched_strategy = None
        if test_now:
            async with self.driver.lock:
                page = await self.driver.get_active_page()
                if page is not None:
                    try:
                        _, matched_strategy = await self.driver.resolve_locator(
                            action_key, page=page, require_visible=False, timeout_ms=1500
                        )
                    except LookupError:
                        matched_strategy = None
        return ToolResult(
            ok=True,
            status="ok",
            message=f"Đã cập nhật selector cho '{action_key}'.",
            data={
                "action_key": action_key,
                "strategies_count": len(strategies),
                "matched_on_current_page": matched_strategy,
            },
        )

    async def create_project(self, name: Optional[str] = None) -> ToolResult:
        async with self.driver.lock:
            try:
                page = await self.driver.ensure_ready_or_raise()
            except ActionRequiredError as exc:
                return self._action_required_result(exc)

            btn, strat = await self.driver.resolve_locator("new_project_button", page=page)
            await btn.click()
            await asyncio.sleep(0.4)

            if name:
                title_loc = await self.driver.resolve_optional_locator("project_title_input", page=page, timeout_ms=1200)
                if title_loc:
                    await self._fill_prompt(title_loc[0], name)

            project_id = f"proj_{uuid.uuid4().hex[:8]}"
            record = ProjectRecord(
                project_id=project_id,
                name=name or f"Flow Project {project_id}",
                url=page.url,
            )
            self.store.upsert_project(record)
            return ToolResult(
                ok=True,
                status="ok",
                auth_state=AuthState.AUTHENTICATED.value,
                message=f"Đã tạo dự án '{record.name}'.",
                data={"project": record.model_dump(), "matched_strategy": strat},
            )

    async def list_projects(self) -> ToolResult:
        async with self.driver.lock:
            page_projects: list[dict[str, str]] = []
            page = await self.driver.get_active_page()
            if page is not None:
                try:
                    page_projects = await page.evaluate(
                        """() => {
                            const out = [];
                            for (const el of document.querySelectorAll('[data-testid="project-card"], [data-project-id], a[href*="/project/"]')) {
                                out.push({
                                    text: (el.innerText || '').trim().slice(0, 120),
                                    href: el.getAttribute('href') || '',
                                    projectId: el.getAttribute('data-project-id') || ''
                                });
                            }
                            return out;
                        }"""
                    )
                except Exception:
                    page_projects = []

            return ToolResult(
                ok=True,
                status="ok",
                message=f"Có {len(self.store.list_projects())} dự án đã lưu cục bộ.",
                data={
                    "cached_projects": self.store.list_projects(),
                    "page_projects": page_projects,
                },
            )

    async def upload_asset(self, file_path: str, asset_role: str = "ingredient") -> ToolResult:
        src = Path(file_path)
        if not src.exists() or not src.is_file():
            return ToolResult(ok=False, status="error", message=f"Không tìm thấy tệp tải lên: {file_path}")

        async with self.driver.lock:
            try:
                page = await self.driver.ensure_ready_or_raise()
            except ActionRequiredError as exc:
                return self._action_required_result(exc)

            input_found = await self.driver.resolve_optional_locator(
                "upload_file_input", page=page, require_visible=False, timeout_ms=1200
            )
            if input_found:
                await input_found[0].set_input_files(str(src))
            else:
                trigger, _ = await self.driver.resolve_locator("upload_trigger_button", page=page)
                async with page.expect_file_chooser(timeout=5000) as fc_info:
                    await trigger.click()
                fc = await fc_info.value
                await fc.set_files(str(src))

            await asyncio.sleep(0.3)
            return ToolResult(
                ok=True,
                status="ok",
                auth_state=AuthState.AUTHENTICATED.value,
                message=f"Đã tải lên tài nguyên '{src.name}' (vai trò: {asset_role}).",
                data={"file_path": str(src), "asset_role": asset_role},
            )

    async def generate_image(
        self,
        prompt: str,
        aspect_ratio: str = "16:9",
        wait: bool = True,
        timeout_sec: int = 180,
    ) -> ToolResult:
        async with self.driver.lock:
            try:
                page = await self.driver.ensure_ready_or_raise()
            except ActionRequiredError as exc:
                return self._action_required_result(exc)

            await self._switch_mode(page, "image")
            await self._select_optional_dropdown(page, "aspect_ratio_selector", aspect_ratio)

            before_urls = set(await self._collect_media_urls(page, kind="image"))
            prompt_loc, _ = await self.driver.resolve_locator("prompt_input", page=page)
            await self._fill_prompt(prompt_loc, prompt)

            gen_btn, _ = await self.driver.resolve_locator("generate_button", page=page)
            started_ts = time.time()
            await gen_btn.click()

            job_id = f"job_{uuid.uuid4().hex[:10]}"
            job = JobRecord(
                job_id=job_id,
                job_type="image",
                status=JobStatus.RUNNING,
                prompt=prompt,
                mode="image",
                project_url=page.url,
            )
            self.store.upsert_job(job)

        if wait:
            return await self.wait_for_generation(
                job_id=job_id,
                timeout_sec=timeout_sec,
                previous_urls=before_urls,
                started_ts=started_ts,
            )
        return ToolResult(
            ok=True,
            status="queued",
            message=f"Đã gửi yêu cầu tạo ảnh (job_id={job_id}).",
            data={"job": job.model_dump()},
        )

    async def generate_video(
        self,
        prompt: str,
        mode: str = "text_to_video",
        model: Optional[str] = None,
        aspect_ratio: str = "16:9",
        first_frame_path: Optional[str] = None,
        last_frame_path: Optional[str] = None,
        ingredient_paths: Optional[list[str]] = None,
        wait: bool = True,
        timeout_sec: int = 300,
    ) -> ToolResult:
        for check_path in [first_frame_path, last_frame_path, *(ingredient_paths or [])]:
            if check_path and not Path(check_path).exists():
                return ToolResult(ok=False, status="error", message=f"Không tìm thấy tệp tham chiếu: {check_path}")

        if first_frame_path:
            up_res = await self.upload_asset(first_frame_path, asset_role="first_frame")
            if not up_res.ok:
                return up_res
        if last_frame_path:
            up_res = await self.upload_asset(last_frame_path, asset_role="last_frame")
            if not up_res.ok:
                return up_res
        for ing in ingredient_paths or []:
            up_res = await self.upload_asset(ing, asset_role="ingredient")
            if not up_res.ok:
                return up_res

        async with self.driver.lock:
            try:
                page = await self.driver.ensure_ready_or_raise()
            except ActionRequiredError as exc:
                return self._action_required_result(exc)

            await self._switch_mode(page, mode)
            await self._select_optional_dropdown(page, "model_selector", model)
            await self._select_optional_dropdown(page, "aspect_ratio_selector", aspect_ratio)

            before_urls = set(await self._collect_media_urls(page, kind="video"))
            prompt_loc, _ = await self.driver.resolve_locator("prompt_input", page=page)
            await self._fill_prompt(prompt_loc, prompt)

            gen_btn, _ = await self.driver.resolve_locator("generate_button", page=page)
            started_ts = time.time()
            await gen_btn.click()

            job_id = f"job_{uuid.uuid4().hex[:10]}"
            job = JobRecord(
                job_id=job_id,
                job_type="video",
                status=JobStatus.RUNNING,
                prompt=prompt,
                mode=mode,
                project_url=page.url,
            )
            self.store.upsert_job(job)

        if wait:
            return await self.wait_for_generation(
                job_id=job_id,
                timeout_sec=timeout_sec,
                previous_urls=before_urls,
                started_ts=started_ts,
            )
        return ToolResult(
            ok=True,
            status="queued",
            message=f"Đã gửi yêu cầu tạo video (job_id={job_id}).",
            data={"job": job.model_dump()},
        )

    async def wait_for_generation(
        self,
        job_id: str,
        timeout_sec: int = 300,
        previous_urls: Optional[set[str]] = None,
        started_ts: Optional[float] = None,
    ) -> ToolResult:
        job = self.store.get_job(job_id)
        if job is None:
            return ToolResult(ok=False, status="error", message=f"Không tìm thấy job_id='{job_id}'.")

        kind = "image" if job.job_type == "image" else "video"
        known = set(previous_urls or set())
        since_ts = started_ts or time.time() - 5.0
        deadline = time.time() + max(timeout_sec, 5)

        while time.time() < deadline:
            async with self.driver.lock:
                try:
                    page = await self.driver.ensure_ready_or_raise()
                except ActionRequiredError as exc:
                    job.status = JobStatus.ACTION_REQUIRED
                    job.auth_state = exc.auth_state.value
                    job.error = exc.message
                    self.store.upsert_job(job)
                    return self._action_required_result(exc)

                err_banner = await self.driver.resolve_optional_locator(
                    "generation_error_banner", page=page, timeout_ms=200
                )
                if err_banner:
                    err_text = (await err_banner[0].inner_text()).strip()
                    if err_text:
                        job.status = JobStatus.FAILED
                        job.error = err_text
                        self.store.upsert_job(job)
                        return ToolResult(ok=False, status="failed", message=err_text, data={"job": job.model_dump()})

                current_urls = await self._collect_media_urls(page, kind=kind)
                new_dom_urls = [u for u in current_urls if u not in known]
                net_urls = [
                    m["url"]
                    for m in self.driver.recent_media_since(since_ts)
                    if m.get("content_type", "").startswith(f"{kind}/") or kind == "video"
                ]
                combined = list(dict.fromkeys([*new_dom_urls, *net_urls]))
                if new_dom_urls or (combined and len(current_urls) > len(known)):
                    resolved_urls = [urljoin(page.url, u) for u in (new_dom_urls or combined)]
                    job.status = JobStatus.COMPLETED
                    job.media_urls = resolved_urls
                    self.store.upsert_job(job)
                    return ToolResult(
                        ok=True,
                        status="completed",
                        auth_state=AuthState.AUTHENTICATED.value,
                        message=f"Đã tạo xong {kind} cho job '{job_id}'.",
                        data={"job": job.model_dump(), "media_urls": resolved_urls},
                    )
            await asyncio.sleep(0.8)

        job.status = JobStatus.FAILED
        job.error = f"Quá thời gian chờ {timeout_sec}s."
        self.store.upsert_job(job)
        return ToolResult(
            ok=False,
            status="timeout",
            message=f"Quá thời gian chờ {timeout_sec}s cho job '{job_id}'.",
            data={"job": job.model_dump()},
        )

    async def scene_action(
        self,
        action: str,
        clip_index: int = -1,
        prompt: Optional[str] = None,
        timeout_sec: int = 300,
    ) -> ToolResult:
        """Thao tác với Scene Builder: open_scene_builder, add_to_scene, extend, jump_to."""
        act = action.lower().strip()
        async with self.driver.lock:
            try:
                page = await self.driver.ensure_ready_or_raise()
            except ActionRequiredError as exc:
                return self._action_required_result(exc)

            if act == "open_scene_builder":
                tab, _ = await self.driver.resolve_locator("scene_builder_tab", page=page)
                await tab.click()
                await asyncio.sleep(0.3)
                return ToolResult(ok=True, status="ok", message="Đã mở Scene Builder.", data={"url": page.url})

            if act == "add_to_scene":
                btn, _ = await self.driver.resolve_locator("add_to_scene_button", page=page)
                await btn.click()
                await asyncio.sleep(0.3)
                return ToolResult(
                    ok=True,
                    status="ok",
                    message=f"Đã thêm clip (index={clip_index}) vào Scene Builder.",
                    data={"action": act, "clip_index": clip_index},
                )

            if act in ("extend", "jump_to"):
                tab_opt = await self.driver.resolve_optional_locator("scene_builder_tab", page=page, timeout_ms=700)
                if tab_opt:
                    await tab_opt[0].click()
                    await asyncio.sleep(0.2)

                before_urls = set(await self._collect_media_urls(page, kind="video"))
                if prompt:
                    prompt_opt = await self.driver.resolve_optional_locator("prompt_input", page=page, timeout_ms=900)
                    if prompt_opt:
                        await self._fill_prompt(prompt_opt[0], prompt)

                btn_key = "extend_clip_button" if act == "extend" else "jump_to_button"
                btn, _ = await self.driver.resolve_locator(btn_key, page=page)
                started_ts = time.time()
                await btn.click()

                job_id = f"job_{uuid.uuid4().hex[:10]}"
                job = JobRecord(
                    job_id=job_id,
                    job_type=f"scene_{act}",
                    status=JobStatus.RUNNING,
                    prompt=prompt or "",
                    mode=act,
                    project_url=page.url,
                )
                self.store.upsert_job(job)
            else:
                return ToolResult(
                    ok=False,
                    status="error",
                    message=f"Hành động Scene Builder không hợp lệ: '{action}'. Chọn open_scene_builder, add_to_scene, extend, hoặc jump_to.",
                )

        return await self.wait_for_generation(
            job_id=job_id,
            timeout_sec=timeout_sec,
            previous_urls=before_urls,
            started_ts=started_ts,
        )

    async def download_media(
        self,
        target: str = "latest_clip",
        clip_index: int = -1,
        output_dir: Optional[str] = None,
        filename: Optional[str] = None,
    ) -> ToolResult:
        """Tải clip/ảnh/scene từ Google Flow về máy và kiểm tra thông số bằng ffprobe."""
        dest_dir = Path(output_dir) if output_dir else self.config.output_dir
        dest_dir.mkdir(parents=True, exist_ok=True)
        out_name = filename or f"flow_{target}_{int(time.time())}.mp4"
        dest_path = dest_dir / out_name

        async with self.driver.lock:
            try:
                page = await self.driver.ensure_ready_or_raise()
            except ActionRequiredError as exc:
                return self._action_required_result(exc)

            saved = False
            if target != "export_scene":
                thumbs = page.locator("img[alt*='Hình thu nhỏ' i], img[alt*='thumbnail' i]")
                t_count = await thumbs.count()
                if t_count > 0:
                    # Google Flow chèn clip mới nhất ở đầu lưới (index 0)
                    t_idx = 0 if clip_index < 0 else (clip_index if clip_index < t_count else t_count - 1)
                    target_thumb = thumbs.nth(t_idx)
                    try:
                        await target_thumb.scroll_into_view_if_needed()
                        box = await target_thumb.bounding_box()
                        if box:
                            await page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
                            await asyncio.sleep(0.6)
                        card_scope = target_thumb.locator(
                            "xpath=ancestor::*[count(.//button[@aria-label='Tải xuống' or @aria-label='Download'])=1][1]"
                        ).first
                        card_video = card_scope.locator("video").first
                        vid_src = ""
                        if await card_video.count() > 0:
                            vid_src = await card_video.evaluate("v => v.currentSrc || v.getAttribute('src') || ''")
                        if vid_src.startswith("http"):
                            resp = await page.context.request.get(vid_src, timeout=30000)
                            if resp.status == 200:
                                body = await resp.body()
                                if len(body) > 50000:
                                    dest_path.write_bytes(body)
                                    saved = True
                        if not saved:
                            card_dl = card_scope.locator(
                                "button[aria-label='Tải xuống'], button[aria-label='Download']"
                            ).first
                            if await card_dl.count() > 0:
                                async with page.expect_download(timeout=15000) as dl_info:
                                    await card_dl.click(force=True)
                                dl = await dl_info.value
                                await dl.save_as(str(dest_path))
                                saved = True
                    except Exception as exc:
                        logger.info("Card-scoped download fallback: %s", exc)

            if not saved:
                btn_key = "export_scene_button" if target == "export_scene" else "download_clip_button"
                btn_opt = await self.driver.resolve_optional_locator(btn_key, page=page, timeout_ms=1200)
                if not btn_opt:
                    btn_opt = await self.driver.resolve_optional_locator(
                        btn_key, page=page, require_visible=False, timeout_ms=800
                    )
                if btn_opt:
                    try:
                        async with page.expect_download(timeout=8000) as dl_info:
                            await btn_opt[0].click(force=True)
                        dl = await dl_info.value
                        await dl.save_as(str(dest_path))
                        saved = True
                    except Exception as exc:
                        logger.info("Download event fallback sang fetch trong trang: %s", exc)

            if not saved:
                kind = "image" if target == "latest_image" else "video"
                urls = await self._collect_media_urls(page, kind=kind)
                if not urls:
                    return ToolResult(
                        ok=False,
                        status="error",
                        message=f"Không tìm thấy URL media để tải cho target='{target}'.",
                    )
                chosen_url = urls[clip_index] if (-len(urls) <= clip_index < len(urls)) else urls[-1]
                abs_url = urljoin(page.url, chosen_url)
                b64_data = await page.evaluate(
                    """async (url) => {
                        const resp = await fetch(url);
                        if (!resp.ok) throw new Error('HTTP ' + resp.status);
                        const buf = await resp.arrayBuffer();
                        const bytes = new Uint8Array(buf);
                        let binary = '';
                        const chunk = 0x8000;
                        for (let i = 0; i < bytes.length; i += chunk) {
                            binary += String.fromCharCode.apply(null, bytes.subarray(i, i + chunk));
                        }
                        return btoa(binary);
                    }""",
                    abs_url,
                )
                dest_path.write_bytes(base64.b64decode(b64_data))

        probe = probe_media(dest_path)
        self.store.record_download({"target": target, "path": str(dest_path), "probe": probe.model_dump()})
        return ToolResult(
            ok=True,
            status="ok",
            auth_state=AuthState.AUTHENTICATED.value,
            message=f"Đã tải media về '{dest_path}'.",
            data={"saved_path": str(dest_path), "probe": probe.model_dump()},
        )

    def get_job(self, job_id: str) -> ToolResult:
        job = self.store.get_job(job_id)
        if not job:
            return ToolResult(ok=False, status="not_found", message=f"Không tìm thấy job '{job_id}'.")
        return ToolResult(ok=True, status="ok", message="Đã lấy thông tin job.", data={"job": job.model_dump()})
