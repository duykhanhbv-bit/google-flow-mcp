"""Đóng gói bản phát hành .zip từ các file git theo dõi hoặc không bị .gitignore chặn."""

from __future__ import annotations

import hashlib
import re
import subprocess
import sys
import tomllib
import zipfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from flow_mcp.console_utf8 import setup_windows_console_utf8  # noqa: E402

PACKAGE_DIR = "google-flow-mcp"
TEXT_SUFFIXES = {".py", ".md", ".json", ".toml", ".txt", ".bat", ".ps1", ".cfg", ".ini", ".yml", ".yaml", ""}
# Mẫu lộ thông tin: thư mục người dùng thật, email, token Google/OAuth, khoá API dạng phổ biến.
LEAK_PATTERNS = [
    re.compile(r"[A-Za-z]:\\Users\\(?!<)[A-Za-z0-9_.-]+", re.IGNORECASE),
    re.compile(r"/Users/(?!<)[A-Za-z0-9_.-]+/"),
    re.compile(r"[A-Za-z0-9._%+-]+@(?!users\.noreply\.github\.com)[A-Za-z0-9.-]+\.[A-Za-z]{2,}"),
    re.compile(r"ya29\.[A-Za-z0-9_-]{20,}"),
    re.compile(r"\b(?:sk|ovr|ghp|gho)_[A-Za-z0-9]{16,}"),
    re.compile(r"__Secure-[0-9A-Z]+PSID"),
    re.compile(r"flow\.google\.com/project/[A-Za-z0-9-]{8,}"),
]
FORBIDDEN_PREFIXES = ("data/", "output/", ".venv/", "dist/", ".agent/")


def release_files() -> list[str]:
    out = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard"],
        cwd=PROJECT_ROOT, capture_output=True, text=True, encoding="utf-8", check=True,
    ).stdout
    files = sorted({f for f in out.splitlines() if f and (PROJECT_ROOT / f).is_file()})
    bad = [f for f in files if f.startswith(FORBIDDEN_PREFIXES)]
    if bad:
        raise SystemExit(f"[X] File cá nhân lọt vào danh sách: {bad[:5]}")
    return files


def scan_leaks(files: list[str]) -> list[str]:
    hits = []
    for rel in files:
        path = PROJECT_ROOT / rel
        if path.suffix.lower() not in TEXT_SUFFIXES:
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        for pattern in LEAK_PATTERNS:
            for m in pattern.finditer(text):
                line = text.count("\n", 0, m.start()) + 1
                hits.append(f"{rel}:{line}: {m.group(0)}")
    return hits


def main() -> int:
    setup_windows_console_utf8()
    version = tomllib.loads((PROJECT_ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    files = release_files()
    hits = scan_leaks(files)
    if hits:
        print("[X] Có chuỗi giống thông tin cá nhân, chưa đóng gói:")
        for h in hits:
            print("   ", h)
        return 1

    dist = PROJECT_ROOT / "dist"
    dist.mkdir(exist_ok=True)
    zip_path = dist / f"{PACKAGE_DIR}_v{version}.zip"
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for rel in files:
            zf.write(PROJECT_ROOT / rel, f"{PACKAGE_DIR}/{rel}")

    digest = hashlib.sha256(zip_path.read_bytes()).hexdigest()
    print(f"[OK] {zip_path} ({len(files)} file, {zip_path.stat().st_size / 1024:.0f} KB)")
    print(f"[OK] SHA256 {digest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
