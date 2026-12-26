"""Driver trình duyệt Playwright (Chrome CDP + chế độ headless test) cho Google Flow."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urljoin, urlparse

from playwright.async_api import (
    Browser,
    BrowserContext,
    Locator,
    Page,
    Playwright,
    Response,
    async_playwright,
)

from flow_mcp.config import FlowConfig, SelectorRegistry
from flow_mcp.models import AuthState
from flow_mcp.session_handoff import build_google_signin_url

logger = logging.getLogger("GoogleFlowMCP.Driver")


class ActionRequiredError(RuntimeError):
    """Ngoại lệ khi trang cần người dùng tự đăng nhập, xác minh CAPTCHA hoặc nạp credit."""

    def __init__(
        self,
        auth_state: AuthState,
        message: str,
        screenshot_path: Optional[str] = None,
        sign_in_url: Optional[str] = None,
    ) -> None:
        super().__init__(message)
        self.auth_state = auth_state
        self.message = message
        self.screenshot_path = screenshot_path
        self.sign_in_url = sign_in_url


class FlowBrowserDriver:
    """Quản lý kết nối trình duyệt, locator đa tầng, passive media observer và guardrail."""

    def __init__(self, config: FlowConfig, selectors: SelectorRegistry) -> None:
        self.config = config
        self.selectors = selectors
        self._lock = asyncio.Lock()
        self._playwright: Optional[Playwright] = None
        self._browser: Optional[Browser] = None
        self._context: Optional[BrowserContext] = None
        self._page: Optional[Page] = None
        self._observed_media: list[dict[str, Any]] = []
        self._attached_pages: set[int] = set()

    @property
    def lock(self) -> asyncio.Lock:
        return self._lock

    def is_cdp_reachable(self) -> bool:
        """Kiểm tra cổng CDP có đang mở hay không."""
        version_url = self.config.cdp_url.rstrip("/") + "/json/version"
        try:
            with urllib.request.urlopen(version_url, timeout=2.0) as resp:
                return resp.status == 200
        except (urllib.error.URLError, TimeoutError, OSError):
            return False

    def _cdp_port(self) -> int:
        parsed = urlparse(self.config.cdp_url)
        return parsed.port or 9222

    async def _ensure_playwright(self) -> Playwright:
        if self._playwright is None:
            self._playwright = await async_playwright().start()
        return self._playwright

    def _attach_page_observers(self, page: Page) -> None:
        pid = id(page)
        if pid in self._attached_pages:
            return
        self._attached_pages.add(pid)

        def _on_response(response: Response) -> None:
            try:
                headers = response.headers
                ctype = (headers.get("content-type") or "").lower()
                url = response.url
                if (
                    ctype.startswith("video/")
                    or ctype.startswith("image/")
                    or any(ext in url.lower() for ext in (".mp4", ".webm", ".mov"))
                ):
                    self._observed_media.append(
                        {
                            "url": url,
                            "content_type": ctype,
                            "status": response.status,
                            "ts": time.time(),
                        }
                    )
                    if len(self._observed_media) > 200:
                        self._observed_media = self._observed_media[-100:]
            except Exception:
                pass

        page.on("response", _on_response)

    def _pick_existing_flow_page(self, context: BrowserContext) -> Optional[Page]:
        target_host = (urlparse(self.config.flow_url).hostname or "").lower()
        pages = [p for p in context.pages if not p.is_closed()]
        for page in pages:
            cur = page.url.lower()
            if "labs.google" in cur or "flow.google" in cur or (target_host and target_host in cur):
                return page
        return pages[0] if pages else None

    async def connect(self, auto_launch: bool = False) -> Page:
        """Kết nối vào Chrome qua CDP hoặc khởi chạy Playwright headless nếu được cấu hình."""
        self.config.ensure_dirs()
        pw = await self._ensure_playwright()

        if self._page is not None and not self._page.is_closed():
            return self._page

        if self.config.launch_mode == "playwright_headless":
            if self._browser is None or not self._browser.is_connected():
                self._browser = await pw.chromium.launch(headless=True)
                self._context = await self._browser.new_context(accept_downloads=True)
            if self._context is None:
                self._context = await self._browser.new_context(accept_downloads=True)
            page = self._pick_existing_flow_page(self._context) or await self._context.new_page()
            self._attach_page_observers(page)
            if page.url == "about:blank":
                await page.goto(self.config.flow_url, wait_until="domcontentloaded", timeout=30000)
            self._page = page
            return page

        # Chế độ CDP mặc định
        if not self.is_cdp_reachable():
            if not auto_launch:
                raise ConnectionError(
                    f"Không kết nối được Chrome CDP tại {self.config.cdp_url}. "
                    "Hãy chạy launch_flow_chrome.bat hoặc gọi tool flow_launch_browser."
                )
            await self.launch_chrome_cdp()

        if self._browser is None or not self._browser.is_connected():
            self._browser = await pw.chromium.connect_over_cdp(self.config.cdp_url)

        contexts = self._browser.contexts
        self._context = contexts[0] if contexts else await self._browser.new_context(accept_downloads=True)
        page = self._pick_existing_flow_page(self._context)
        if page is None:
            page = await self._context.new_page()
        self._attach_page_observers(page)
        if page.url in ("", "about:blank", "chrome://newtab/", "edge://newtab/"):
            await page.goto(self.config.flow_url, wait_until="domcontentloaded", timeout=45000)
        self._page = page
        return page

    async def launch_chrome_cdp(self, target_url: Optional[str] = None) -> dict[str, Any]:
        """Khởi chạy Chrome thật với remote debugging port và hồ sơ riêng."""
        self.config.ensure_dirs()
        url = target_url or self.config.flow_url

        if self.config.launch_mode == "playwright_headless":
            page = await self.connect(auto_launch=True)
            if target_url:
                await page.goto(url, wait_until="domcontentloaded", timeout=30000)
            return {"mode": "playwright_headless", "url": page.url, "cdp_reachable": False}

        if not self.is_cdp_reachable():
            exe = self.config.chrome_executable
            browser_label = Path(exe).name
            if not Path(exe).exists():
                raise FileNotFoundError(f"Không tìm thấy trình duyệt tại: {exe}")
            port = self._cdp_port()
            args = [
                exe,
                f"--remote-debugging-port={port}",
                f"--user-data-dir={str(self.config.chrome_profile_dir)}",
                "--no-first-run",
                "--no-default-browser-check",
                url,
            ]
            creation_flags = 0
            if os.name == "nt":
                creation_flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(
                    subprocess, "CREATE_NEW_PROCESS_GROUP", 0
                )
            subprocess.Popen(
                args,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=creation_flags,
            )

            deadline = time.time() + 20.0
            while time.time() < deadline:
                if self.is_cdp_reachable():
                    break
                await asyncio.sleep(0.5)
            else:
                raise TimeoutError(
                    f"Trình duyệt ({browser_label}) đã mở nhưng cổng CDP {self.config.cdp_url} chưa phản hồi sau 20s."
                )

        page = await self.connect(auto_launch=False)
        if target_url and page.url != target_url:
            await page.goto(url, wait_until="domcontentloaded", timeout=45000)
        return {"mode": "cdp", "cdp_url": self.config.cdp_url, "url": page.url, "cdp_reachable": True}

    async def get_active_page(self) -> Optional[Page]:
        if self._page is not None and not self._page.is_closed():
            return self._page
        if self.config.launch_mode == "cdp" and self.is_cdp_reachable():
            return await self.connect(auto_launch=False)
        return None

    async def open_url(self, url: str) -> Page:
        page = await self.connect(auto_launch=False)
        await page.goto(url, wait_until="domcontentloaded", timeout=45000)
        return page

    async def take_screenshot(self, prefix: str = "flow") -> Optional[str]:
        self.config.ensure_dirs()
        page = await self.connect(auto_launch=False)
        ts = time.strftime("%Y%m%d_%H%M%S")
        out_path = self.config.screenshots_dir / f"{prefix}_{ts}.png"
        try:
            await page.screenshot(
                path=str(out_path),
                full_page=False,
                timeout=6000,
                animations="disabled",
            )
            return str(out_path)
        except Exception as exc:
            logger.warning("Không thể chụp ảnh màn hình (%s): %s", prefix, exc)
            return None

    async def detect_page_gate(self, page: Optional[Page] = None) -> tuple[AuthState, str]:
        """Phát hiện trang đăng nhập, CAPTCHA hoặc hết credit. Không bao giờ tự vượt CAPTCHA."""
        pg = page or await self.get_active_page()
        if pg is None:
            return AuthState.NOT_CONNECTED, "Trình duyệt chưa kết nối."

        url = (pg.url or "").lower()
        try:
            body_text = (await pg.evaluate("() => (document.body && document.body.innerText) || ''")) or ""
        except Exception:
            body_text = ""
        low_text = body_text.lower()

        # 1. CAPTCHA / anti-bot gate (bỏ qua reCAPTCHA v3/Enterprise invisible badge)
        try:
            has_visible_captcha_iframe = await pg.evaluate(
                """() => {
                    const frames = Array.from(document.querySelectorAll(
                        "iframe[src*='recaptcha'], iframe[src*='hcaptcha'], iframe[src*='turnstile']"
                    ));
                    for (const f of frames) {
                        const src = (f.getAttribute('src') || '').toLowerCase();
                        if (src.includes('size=invisible') && !src.includes('bframe')) continue;
                        const rect = f.getBoundingClientRect();
                        const st = window.getComputedStyle(f);
                        const isVis = st.display !== 'none' && st.visibility !== 'hidden' && parseFloat(st.opacity || '1') > 0;
                        if (isVis && rect.width > 40 && rect.height > 40) return true;
                    }
                    return false;
                }"""
            )
            if has_visible_captcha_iframe:
                return (
                    AuthState.CAPTCHA_REQUIRED,
                    "Phát hiện cổng xác minh CAPTCHA/anti-bot. Vui lòng tự xác minh trên cửa sổ trình duyệt rồi gọi lại tool.",
                )
        except Exception:
            pass

        for sel in ("[data-captcha-gate]", "#cf-turnstile"):
            try:
                if await pg.locator(sel).count() > 0:
                    return (
                        AuthState.CAPTCHA_REQUIRED,
                        "Phát hiện cổng xác minh CAPTCHA/anti-bot. Vui lòng tự xác minh trên cửa sổ trình duyệt rồi gọi lại tool.",
                    )
            except Exception:
                pass

        captcha_phrases = (
            "verify you are human",
            "i'm not a robot",
            "unusual traffic",
            "xác minh bạn không phải rô-bốt",
            "xác minh bạn là con người",
        )
        if "/captcha" in url or any(p in low_text for p in captcha_phrases):
            return (
                AuthState.CAPTCHA_REQUIRED,
                "Phát hiện cổng xác minh CAPTCHA/anti-bot. Vui lòng tự xác minh trên cửa sổ Chrome rồi gọi lại tool.",
            )

        # 2. Login gate
        if "accounts.google.com" in url:
            return (
                AuthState.LOGIN_REQUIRED,
                "Cần đăng nhập tài khoản Google trên cửa sổ Chrome rồi thử lại.",
            )

        try:
            has_flow_ui = (
                await pg.locator(
                    "textarea, [contenteditable='true'], [data-testid='new-project'], [data-testid='prompt-input']"
                ).count()
                > 0
            )
        except Exception:
            has_flow_ui = False

        if "/login" in url and not has_flow_ui:
            return (
                AuthState.LOGIN_REQUIRED,
                "Cần đăng nhập tài khoản Google trên cửa sổ Chrome rồi thử lại.",
            )

        # Chưa đăng nhập, Flow chuyển sang trang giới thiệu /about (nút "Create with Google Flow").
        landing_path = urlparse(url).path.rstrip("/")
        if not has_flow_ui and (landing_path.endswith("/about") or "create with google flow" in low_text):
            return (
                AuthState.LOGIN_REQUIRED,
                "Chưa đăng nhập Google Flow: trang đang hiện phần giới thiệu. "
                "Bấm 'Create with Google Flow' và đăng nhập Google trên cửa sổ trình duyệt, rồi gọi lại tool.",
            )

        try:
            has_signin_gate = await pg.locator("[data-login-gate]").count() > 0
            if has_signin_gate:
                return (
                    AuthState.LOGIN_REQUIRED,
                    "Cần đăng nhập tài khoản Google trên cửa sổ Chrome rồi thử lại.",
                )
        except Exception:
            pass

        if ("sign in" in low_text or "đăng nhập" in low_text) and not has_flow_ui:
            return (
                AuthState.LOGIN_REQUIRED,
                "Trang đang hiển thị màn hình đăng nhập. Vui lòng đăng nhập thủ công trên Chrome.",
            )

        # 3. Credit gate
        credit_phrases = ("out of credits", "not enough credits", "hết tín dụng", "insufficient credits")
        if any(p in low_text for p in credit_phrases):
            return (
                AuthState.CREDIT_EXHAUSTED,
                "Tài khoản Google Flow báo hết credit tạo video.",
            )

        return AuthState.AUTHENTICATED, "Đã sẵn sàng thao tác trên Google Flow."

    async def extract_signin_url(self, page: Optional[Page] = None) -> str:
        """Trích xuất URL đăng nhập hiện có trên trang hoặc tạo URL đăng nhập Google chuẩn."""
        pg = page or await self.get_active_page()
        if pg is not None:
            cur = pg.url or ""
            low = cur.lower()
            if "accounts.google.com" in low or "/auth/" in low:
                return cur
            try:
                found = await pg.evaluate(
                    """() => {
                        const selectors = [
                            '[data-testid="signin-link"]',
                            '[data-signin-url]',
                            'a[href*="accounts.google.com"]',
                            'a[href*="ServiceLogin"]',
                            'a[href*="/auth/"]',
                            'a[href*="signin" i]'
                        ];
                        for (const sel of selectors) {
                            const el = document.querySelector(sel);
                            if (el) {
                                return el.getAttribute('data-signin-url') || el.getAttribute('href') || '';
                            }
                        }
                        return '';
                    }"""
                )
                if found:
                    return urljoin(cur, str(found))
            except Exception:
                pass
        return build_google_signin_url(self.config.flow_url)

    async def switch_cdp_url(self, new_cdp_url: str) -> dict[str, Any]:
        """Chuyển kết nối sang một trình duyệt khác đang mở remote-debugging-port."""
        target = new_cdp_url.strip().rstrip("/")
        version_url = f"{target}/json/version"
        try:
            with urllib.request.urlopen(version_url, timeout=2.5) as resp:
                if resp.status != 200:
                    raise ConnectionError(f"Cổng CDP {target} trả về HTTP {resp.status}.")
                version_info = json.loads(resp.read().decode("utf-8", errors="replace"))
        except Exception as exc:
            raise ConnectionError(
                f"Không kết nối được cổng CDP '{target}'. Hãy mở trình duyệt đích với "
                f"--remote-debugging-port=<port> rồi thử lại. Chi tiết: {exc}"
            ) from exc

        # Ngắt tham chiếu tới phiên Playwright cũ mà không đóng cửa sổ Chrome cũ
        if self._browser is not None and self.config.launch_mode == "playwright_headless":
            try:
                await self._browser.close()
            except Exception:
                pass
        self._browser = None
        self._context = None
        self._page = None
        self._attached_pages.clear()

        self.config.cdp_url = target
        self.config.launch_mode = "cdp"
        page = await self.connect(auto_launch=False)
        return {
            "cdp_url": target,
            "browser": version_info.get("Browser", ""),
            "current_url": page.url,
        }

    async def import_cookies(
        self,
        cookies: list[dict[str, Any]],
        navigate_url: Optional[str] = None,
    ) -> Page:
        """Nạp cookies phiên đăng nhập hợp lệ vào context hiện tại."""
        page = await self.connect(auto_launch=False)
        await page.context.add_cookies(cookies)
        if navigate_url:
            await page.goto(navigate_url, wait_until="domcontentloaded", timeout=45000)
        return page

    async def ensure_ready_or_raise(self) -> Page:
        page = await self.connect(auto_launch=False)
        state, msg = await self.detect_page_gate(page)
        if state in (AuthState.LOGIN_REQUIRED, AuthState.CAPTCHA_REQUIRED, AuthState.CREDIT_EXHAUSTED):
            shot = await self.take_screenshot(prefix=state.value)
            sign_in_url = await self.extract_signin_url(page) if state == AuthState.LOGIN_REQUIRED else None
            raise ActionRequiredError(state, msg, screenshot_path=shot, sign_in_url=sign_in_url)
        return page

    def _build_locator(self, page: Page, strategy: dict[str, Any]) -> Optional[Locator]:
        by = (strategy.get("by") or "").lower()
        value = str(strategy.get("value") or "")
        exact = bool(strategy.get("exact", False))
        if not value:
            return None

        if by == "testid":
            return page.get_by_test_id(value)
        if by == "role":
            name = strategy.get("name")
            if name:
                pattern = str(name) if exact else re.compile(str(name), re.I)
                return page.get_by_role(value, name=pattern, exact=exact)
            return page.get_by_role(value)
        if by == "label":
            pattern = value if exact else re.compile(value, re.I)
            return page.get_by_label(pattern, exact=exact)
        if by == "placeholder":
            pattern = value if exact else re.compile(value, re.I)
            return page.get_by_placeholder(pattern, exact=exact)
        if by == "text":
            pattern = value if exact else re.compile(value, re.I)
            return page.get_by_text(pattern, exact=exact)
        if by == "css":
            return page.locator(value)
        return None

    async def resolve_locator(
        self,
        action_key: str,
        page: Optional[Page] = None,
        require_visible: bool = True,
        timeout_ms: int = 3500,
    ) -> tuple[Locator, dict[str, Any]]:
        """Tìm phần tử theo thứ tự ưu tiên chiến lược trong config/selectors.json."""
        pg = page or await self.connect(auto_launch=False)
        strategies = self.selectors.get(action_key)
        if not strategies:
            raise LookupError(f"Chưa có cấu hình selector cho action_key='{action_key}'.")

        deadline = time.time() + max(timeout_ms / 1000.0, 0.5)
        last_err = ""
        while time.time() < deadline:
            for strat in strategies:
                try:
                    loc = self._build_locator(pg, strat)
                    if loc is None:
                        continue
                    count = await loc.count()
                    if count == 0:
                        continue
                    candidate = loc.first
                    if require_visible:
                        if await candidate.is_visible():
                            return candidate, strat
                    else:
                        return candidate, strat
                except Exception as exc:
                    last_err = str(exc)
            await asyncio.sleep(0.2)

        raise LookupError(
            f"Không tìm thấy phần tử cho '{action_key}' sau {timeout_ms}ms. "
            f"Hãy chạy flow_inspect_ui và flow_calibrate_selector. Chi tiết: {last_err}"
        )

    async def resolve_optional_locator(
        self,
        action_key: str,
        page: Optional[Page] = None,
        require_visible: bool = True,
        timeout_ms: int = 800,
    ) -> Optional[tuple[Locator, dict[str, Any]]]:
        try:
            return await self.resolve_locator(
                action_key, page=page, require_visible=require_visible, timeout_ms=timeout_ms
            )
        except LookupError:
            return None

    async def inspect_ui(self, max_elements: int = 60, save_screenshot: bool = True) -> dict[str, Any]:
        """Nội soi các phần tử tương tác và thẻ media trên trang hiện tại để hỗ trợ hiệu chỉnh selector."""
        page = await self.connect(auto_launch=False)
        auth_state, gate_msg = await self.detect_page_gate(page)
        title = ""
        try:
            title = await page.title()
        except Exception:
            pass

        elements = await page.evaluate(
            """(limit) => {
                const nodes = Array.from(document.querySelectorAll(
                    'button, a, textarea, input, select, [role="button"], [role="textbox"], [role="tab"], [role="combobox"], [contenteditable="true"], video, img'
                ));
                const out = [];
                for (const el of nodes) {
                    if (out.length >= limit) break;
                    const rect = el.getBoundingClientRect();
                    const style = window.getComputedStyle(el);
                    const visible = style.display !== 'none' && style.visibility !== 'hidden' && (rect.width > 0 || rect.height > 0 || el.tagName === 'INPUT');
                    out.push({
                        tag: el.tagName.toLowerCase(),
                        type: el.getAttribute('type') || '',
                        role: el.getAttribute('role') || '',
                        dataTestId: el.getAttribute('data-testid') || '',
                        ariaLabel: el.getAttribute('aria-label') || '',
                        placeholder: el.getAttribute('placeholder') || '',
                        name: el.getAttribute('name') || '',
                        id: el.id || '',
                        text: (el.innerText || el.value || '').trim().slice(0, 100),
                        src: el.getAttribute('src') || '',
                        visible: visible
                    });
                }
                return out;
            }""",
            max_elements,
        )

        shot_path = await self.take_screenshot("inspect") if save_screenshot else None
        return {
            "url": page.url,
            "title": title,
            "auth_state": auth_state.value,
            "gate_message": gate_msg,
            "screenshot_path": shot_path,
            "element_count": len(elements),
            "elements": elements,
            "observed_media_count": len(self._observed_media),
            "recent_observed_media": self._observed_media[-10:],
        }

    def recent_media_since(self, since_ts: float) -> list[dict[str, Any]]:
        return [m for m in self._observed_media if m.get("ts", 0) >= since_ts]

    async def close(self) -> None:
        if self._browser is not None:
            try:
                if self.config.launch_mode == "playwright_headless":
                    await self._browser.close()
            except Exception:
                pass
            self._browser = None
        if self._playwright is not None:
            try:
                await self._playwright.stop()
            except Exception:
                pass
            self._playwright = None
        self._page = None
        self._context = None
