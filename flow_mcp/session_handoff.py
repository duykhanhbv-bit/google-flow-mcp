"""Hỗ trợ trích xuất Sign-In Link, copy vào clipboard Windows và chuẩn hóa cookie phiên."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import os
import subprocess
from typing import Any
from urllib.parse import quote


def normalize_flow_url(flow_url: str = "https://flow.google.com/") -> str:
    """Chuẩn hóa URL Google Flow sang https://flow.google.com/ để tránh lỗi HTTP 400 khi Sign-In."""
    raw = (flow_url or "").strip()
    if not raw or "labs.google/fx/tools/flow" in raw.lower():
        return "https://flow.google.com/"
    return raw


def build_google_signin_url(flow_url: str = "https://flow.google.com/") -> str:
    """Tạo đường dẫn đăng nhập Google dẫn thẳng về Google Flow (trả về 200 OK)."""
    normalized = normalize_flow_url(flow_url)
    return f"https://accounts.google.com/ServiceLogin?continue={quote(normalized, safe='')}"


def _win32_set_clipboard_text(text: str) -> bool:
    """Ghi chuỗi Unicode trực tiếp vào clipboard Windows bằng Win32 API (an toàn 64-bit)."""
    CF_UNICODETEXT = 13
    GMEM_MOVEABLE = 0x0002

    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32

    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.OpenClipboard.restype = wintypes.BOOL
    user32.EmptyClipboard.argtypes = []
    user32.EmptyClipboard.restype = wintypes.BOOL
    user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
    user32.SetClipboardData.restype = wintypes.HANDLE
    user32.CloseClipboard.argtypes = []
    user32.CloseClipboard.restype = wintypes.BOOL

    kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
    kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalUnlock.restype = wintypes.BOOL
    kernel32.GlobalFree.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalFree.restype = wintypes.HGLOBAL

    encoded = text.encode("utf-16-le") + b"\x00\x00"
    if not user32.OpenClipboard(None):
        return False

    h_mem = None
    transferred = False
    try:
        user32.EmptyClipboard()
        h_mem = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(encoded))
        if not h_mem:
            return False
        ptr = kernel32.GlobalLock(h_mem)
        if not ptr:
            return False
        try:
            ctypes.memmove(ptr, encoded, len(encoded))
        finally:
            kernel32.GlobalUnlock(h_mem)
        if user32.SetClipboardData(CF_UNICODETEXT, h_mem):
            transferred = True
            return True
        return False
    finally:
        if h_mem and not transferred:
            kernel32.GlobalFree(h_mem)
        user32.CloseClipboard()


def copy_to_windows_clipboard(text: str) -> tuple[bool, str]:
    """Sao chép chuỗi vào clipboard Windows một cách an toàn (hỗ trợ tắt khi chạy test)."""
    if os.environ.get("FLOW_MCP_DISABLE_CLIPBOARD") == "1":
        return False, "Clipboard tạm tắt theo cấu hình test (FLOW_MCP_DISABLE_CLIPBOARD=1)."

    if os.name != "nt":
        return False, "Chỉ hỗ trợ tự động copy clipboard trên Windows; vui lòng copy thủ công."

    try:
        if _win32_set_clipboard_text(text):
            return True, "Đã copy link Sign-In vào clipboard Windows."
    except Exception:
        pass

    try:
        proc = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-Command",
                "[Console]::InputEncoding = [System.Text.UTF8Encoding]::new($false); Set-Clipboard -Value ([Console]::In.ReadToEnd())",
            ],
            input=text,
            text=True,
            encoding="utf-8",
            capture_output=True,
            check=False,
        )
        if proc.returncode == 0:
            return True, "Đã copy link Sign-In vào clipboard Windows."
        return False, f"Set-Clipboard trả về mã lỗi {proc.returncode}."
    except Exception as exc:
        return False, f"Không ghi được vào clipboard: {exc}"


def _map_same_site(raw_val: Any) -> str | None:
    if not raw_val:
        return None
    low = str(raw_val).strip().lower()
    if low in ("no_restriction", "none"):
        return "None"
    if low == "lax":
        return "Lax"
    if low == "strict":
        return "Strict"
    return None


def normalize_cookies_for_playwright(
    raw_data: Any,
    fallback_url: str = "https://flow.google.com/",
) -> list[dict[str, Any]]:
    """Chuẩn hóa danh sách cookie từ Playwright storage_state hoặc Cookie-Editor JSON."""
    if isinstance(raw_data, dict):
        items = raw_data.get("cookies")
        if not isinstance(items, list):
            raise ValueError("JSON dạng object phải chứa mảng 'cookies'.")
    elif isinstance(raw_data, list):
        items = raw_data
    else:
        raise ValueError("Tệp phiên phải là mảng cookie JSON hoặc đối tượng storage_state có trường 'cookies'.")

    normalized: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        value = item.get("value")
        if not name or value is None:
            continue

        cookie: dict[str, Any] = {
            "name": name,
            "value": str(value),
        }

        domain = str(item.get("domain") or "").strip()
        url_field = str(item.get("url") or "").strip()
        path_field = str(item.get("path") or "/").strip() or "/"

        if domain:
            cookie["domain"] = domain
            cookie["path"] = path_field
        elif url_field:
            cookie["url"] = url_field
        else:
            cookie["url"] = fallback_url

        if "secure" in item and isinstance(item["secure"], bool):
            cookie["secure"] = item["secure"]
        if "httpOnly" in item and isinstance(item["httpOnly"], bool):
            cookie["httpOnly"] = item["httpOnly"]

        same_site = _map_same_site(item.get("sameSite"))
        if same_site:
            cookie["sameSite"] = same_site

        exp_raw = item.get("expires", item.get("expirationDate"))
        if exp_raw is not None:
            try:
                exp_val = float(exp_raw)
                if exp_val > 0:
                    cookie["expires"] = exp_val
            except (TypeError, ValueError):
                pass

        normalized.append(cookie)

    if not normalized:
        raise ValueError("Không tìm thấy cookie hợp lệ nào trong tệp phiên.")
    return normalized
