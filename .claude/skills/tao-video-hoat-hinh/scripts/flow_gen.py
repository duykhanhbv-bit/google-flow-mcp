"""Điều khiển giao diện Google Flow (CDP, Edge) cho từng bước sinh tư liệu. Mỗi lần chạy 1 việc.

python flow_gen.py --work output/<slug> open                 # kiểm đăng nhập
python flow_gen.py --work output/<slug> new-project          # tạo dự án, lưu URL vào scenes.json
python flow_gen.py --work output/<slug> ref --character NA   # ảnh nhân vật tham chiếu (0 tín dụng)
python flow_gen.py --work output/<slug> assets               # tên ảnh trong ô "Thành phần"
python flow_gen.py --work output/<slug> video --scene 01 [--dry-run]   # tạo x2, chờ, tải về candidates/
Mã thoát: 3 = action_required (đăng nhập/CAPTCHA): dừng, nhờ người dùng.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import time
from pathlib import Path

from common import load, pick_scene, save, work_dir
from flow_mcp.browser_driver import FlowBrowserDriver
from flow_mcp.config import FlowConfig, SelectorRegistry

THUMB = 'img[alt="Hình thu nhỏ của video đã tạo"]'
PLUS = "Thêm thành phần vào ô nhập câu lệnh"


async def click_button(page, name: str, **kw) -> None:
    await page.get_by_role("button", name=name, **kw).first.click()
    await asyncio.sleep(1.2)


async def set_mode(page, mode: str, count: str) -> None:
    await click_button(page, "Điều kiện kích hoạt cài đặt")
    ov = page.locator(".cdk-overlay-pane").last
    await ov.get_by_text(mode, exact=True).click()
    await asyncio.sleep(0.8)
    await ov.get_by_text(count, exact=True).click()
    await asyncio.sleep(0.5)
    if mode == "Video" and await ov.get_by_text("720p", exact=True).count():
        await ov.get_by_text("720p", exact=True).click()
        await asyncio.sleep(0.5)
    print("[*] Cài đặt:", (await ov.inner_text()).replace("\n", " "))
    await page.keyboard.press("Escape")
    await asyncio.sleep(0.5)


async def clear_prompt(page) -> None:
    await page.keyboard.press("Escape")
    for _ in range(6):
        chip = page.get_by_role("button", name="Thành phần", exact=True)
        if await chip.count() == 0:
            break
        await chip.first.click()
        await asyncio.sleep(0.5)
    box = page.get_by_role("textbox").last
    await box.click()
    await box.press("Control+A")
    await box.press("Backspace")


async def attach(page, label: str) -> None:
    plus = page.get_by_role("button", name=PLUS).first
    await plus.click()
    await asyncio.sleep(1.5)
    ov = page.locator(".cdk-overlay-pane").last
    await ov.get_by_placeholder("Tìm kiếm thành phần").fill(label)  # danh sách ảo: phải tìm
    await asyncio.sleep(2)
    await ov.locator("button", has_text=label).filter(has_text="Hình ảnh").first.click(timeout=8000)
    await asyncio.sleep(0.8)
    add = ov.get_by_text("Thêm vào câu lệnh", exact=True)
    if await add.count() and await add.first.is_visible():
        await add.first.click()
        await asyncio.sleep(1)
    if await plus.get_attribute("aria-expanded") == "true":
        await page.keyboard.press("Escape")
        await asyncio.sleep(0.5)


async def video_srcs(page) -> list[str]:
    return await page.evaluate(
        "sel => Array.from(document.querySelectorAll(sel)).map(e => {const r = e.getBoundingClientRect();"
        " return {src: (e.currentSrc || e.src).split('=')[0], y: r.top, x: r.left}})"
        ".sort((a, b) => a.y - b.y || a.x - b.x).map(i => i.src)", THUMB)


def full_prompt(data: dict, scene: dict) -> str:
    text = scene["prompt"]
    for key, desc in data.get("characters", {}).items():
        text = text.replace("{" + key + "}", desc)
    return f"{text} {data['style']}"


async def make_video(page, work: Path, data: dict, scene: dict, dry_run: bool) -> int:
    await set_mode(page, "Video", "x2")
    await clear_prompt(page)
    refs = scene.get("refs", [])
    for label in refs:
        await attach(page, label)
    chips = await page.get_by_role("button", name="Thành phần", exact=True).count()
    if chips != len(refs):
        raise SystemExit(f"[X] Gắn được {chips}/{len(refs)} thành phần, không bấm tạo")
    await page.get_by_role("textbox").last.click()
    await page.keyboard.insert_text(full_prompt(data, scene))
    (work / "qa").mkdir(exist_ok=True)
    await page.screenshot(path=str(work / "qa" / f"pre_{scene['id']}.png"), timeout=15000)
    if dry_run:
        print(f"[OK] Chạy thử: đã gắn {chips} thành phần và nhập câu lệnh, KHÔNG bấm tạo")
        await clear_prompt(page)
        return 0

    before = set(await video_srcs(page))
    await click_button(page, "Bắt đầu tạo")
    deadline, new = time.time() + 540, []
    while time.time() < deadline and len(new) < 2:
        await asyncio.sleep(25)
        await page.reload(wait_until="domcontentloaded")
        await asyncio.sleep(5)
        new = [s for s in await video_srcs(page) if s not in before]
        print(f"[*] Video mới: {len(new)}/2")

    cand = work / "candidates"
    cand.mkdir(exist_ok=True)
    seen = {hashlib.sha256(p.read_bytes()).hexdigest() for p in cand.glob("*.mp4")}
    tags = [t for t in "abcdefgh" if not (cand / f"{scene['id']}_{t}.mp4").exists()]
    saved = []
    for src in new[:2]:
        r = await page.context.request.get(src + "=mm,22,18,15", timeout=90000)
        body = await r.body()
        digest = hashlib.sha256(body).hexdigest()
        if "video" not in r.headers.get("content-type", "") or digest in seen:
            continue
        path = cand / f"{scene['id']}_{tags[len(saved)]}.mp4"
        path.write_bytes(body)
        seen.add(digest)
        saved.append(path.name)
    print(f"[{'OK' if saved else 'X'}] Đã tải: {saved}. Nếu thiếu: mở Flow kiểm tra, KHÔNG bấm tạo lại khi còn đang chạy")
    return 0 if saved else 2


async def run(a) -> int:
    work = work_dir(a.work)
    data = load(work)
    cfg = FlowConfig()
    drv = FlowBrowserDriver(cfg, SelectorRegistry(cfg.selectors_path))
    if a.cmd == "open":
        await drv.launch_chrome_cdp()
    page = await drv.connect(auto_launch=False)
    try:
        await asyncio.sleep(3)
        state, msg = await drv.detect_page_gate(page)
        state = getattr(state, "value", str(state))
        print(f"[*] {state}: {msg} | {page.url}")
        if "captcha" in state.lower() or "login" in state.lower():
            print("[!] action_required: người dùng tự đăng nhập/xác minh trên cửa sổ Edge rồi chạy lại")
            return 3
        if a.cmd == "open":
            return 0
        if a.cmd == "new-project":
            await page.goto(cfg.base_url if hasattr(cfg, "base_url") else "https://flow.google.com/", wait_until="domcontentloaded")
            await asyncio.sleep(5)
            if await page.get_by_text("Dự án", exact=True).count():
                await page.get_by_text("Dự án", exact=True).first.click()
                await asyncio.sleep(2.5)
            await page.get_by_text("Dự án mới").first.click()
            await asyncio.sleep(6)
            if "/project/" not in page.url:
                raise SystemExit(f"[X] Chưa vào được dự án mới: {page.url}")
            data["flow_project"] = page.url
            save(work, data)
            agent = page.get_by_role("button", name="Tác nhân Flow")
            print(f"[OK] {page.url}. Nếu nút 'Tác nhân Flow' đang bật ({await agent.count()} nút), tắt để tạo trực tiếp")
            return 0
        url = data.get("flow_project")
        if not url:
            raise SystemExit("[X] scenes.json chưa có flow_project (chạy new-project)")
        if url not in page.url:
            await page.goto(url, wait_until="domcontentloaded")
            await asyncio.sleep(5)
        if a.cmd == "ref":
            await set_mode(page, "Hình ảnh", "x1")
            await clear_prompt(page)
            desc = data["characters"][a.character]
            await page.keyboard.insert_text(
                "Single character reference image, bright colorful 3D animated children's cartoon style, plain white "
                f"background, full body front view, friendly pose. No text, no letters. Character: {desc}")
            await click_button(page, "Bắt đầu tạo")
            await asyncio.sleep(45)
            print("[OK] Đã gửi. Chạy 'assets' để lấy tên ảnh, ghi vào refs của các cảnh")
            return 0
        if a.cmd == "assets":
            await click_button(page, PLUS)
            items = await page.evaluate("() => Array.from(document.querySelectorAll('.cdk-overlay-pane button'))"
                                        ".map(b => (b.innerText || '').trim().replace(/\\s+/g, ' ').slice(0, 80)).filter(Boolean)")
            print("\n".join(items))
            await page.keyboard.press("Escape")
            return 0
        return await make_video(page, work, data, pick_scene(data, a.scene), a.dry_run)
    finally:
        await drv.close()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("open", "new-project", "assets"):
        sub.add_parser(name)
    sub.add_parser("ref").add_argument("--character", required=True)
    v = sub.add_parser("video")
    v.add_argument("--scene", required=True)
    v.add_argument("--dry-run", action="store_true")
    return asyncio.run(run(ap.parse_args()))


if __name__ == "__main__":
    raise SystemExit(main())
