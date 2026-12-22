"""Chuẩn hóa UTF-8 & font Consolas cho các CLI script chạy trên console Windows."""

from __future__ import annotations

import ctypes
import os
import sys


def _ensure_windows_consolas_font() -> None:
    """Đổi font conhost sang Consolas nếu cửa sổ đang dùng Raster font hoặc Lucida Console."""
    if os.name != "nt":
        return
    try:
        kernel32 = ctypes.windll.kernel32
        STD_OUTPUT_HANDLE = -11
        handle = kernel32.GetStdHandle(STD_OUTPUT_HANDLE)
        if not handle or handle == ctypes.c_void_p(-1).value:
            return

        class COORD(ctypes.Structure):
            _fields_ = [("X", ctypes.c_short), ("Y", ctypes.c_short)]

        class CONSOLE_FONT_INFOEX(ctypes.Structure):
            _fields_ = [
                ("cbSize", ctypes.c_ulong),
                ("nFont", ctypes.c_ulong),
                ("dwFontSize", COORD),
                ("FontFamily", ctypes.c_uint),
                ("FontWeight", ctypes.c_uint),
                ("FaceName", ctypes.c_wchar * 32),
            ]

        font_info = CONSOLE_FONT_INFOEX()
        font_info.cbSize = ctypes.sizeof(CONSOLE_FONT_INFOEX)
        ok = kernel32.GetCurrentConsoleFontEx(handle, False, ctypes.byref(font_info))
        if not ok:
            return

        is_raster = (font_info.FontFamily & 0x04) == 0
        face = (font_info.FaceName or "").strip()
        if is_raster or face in ("Terminal", "Lucida Console"):
            font_info.FaceName = "Consolas"
            font_info.FontFamily = 54
            font_info.FontWeight = 400
            font_info.dwFontSize.X = 0
            font_info.dwFontSize.Y = max(int(font_info.dwFontSize.Y), 16)
            kernel32.SetCurrentConsoleFontEx(handle, False, ctypes.byref(font_info))
    except Exception:
        pass


def setup_windows_console_utf8() -> None:
    """Thiết lập UTF-8 cho Python CLI trên Windows (KHÔNG dùng trong tiến trình MCP stdio)."""
    os.environ.setdefault("PYTHONUTF8", "1")
    os.environ.setdefault("PYTHONIOENCODING", "utf-8")

    if os.name == "nt":
        try:
            kernel32 = ctypes.windll.kernel32
            kernel32.SetConsoleCP(65001)
            kernel32.SetConsoleOutputCP(65001)
            handle = kernel32.GetStdHandle(-11)
            mode = ctypes.c_uint()
            if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
                kernel32.SetConsoleMode(handle, mode.value | 0x0004)
        except Exception:
            pass
        _ensure_windows_consolas_font()

    for stream_name in ("stdin", "stdout", "stderr"):
        stream = getattr(sys, stream_name, None)
        if stream is not None and hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass
