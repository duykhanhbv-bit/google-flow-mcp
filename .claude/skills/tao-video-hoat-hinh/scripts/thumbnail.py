"""Thumbnail 1280x720 từ khối "thumbnail" trong scenes.json: khung hình cảnh đã chọn + chữ tự co cho vừa."""

from __future__ import annotations

import argparse
import io
import subprocess

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

from common import load, pick_scene, work_dir

FONT = "C:/Windows/Fonts/ariblk.ttf"
COLORS = [(255, 255, 255), (255, 222, 40)]
MAX_WIDTH, TOP, GAP, STROKE = 400, 70, 14, 12


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    work = work_dir(ap.parse_args().work)
    data = load(work)
    cfg = data["thumbnail"]
    clip = work / pick_scene(data, cfg["scene"])["clip"]
    cleaned = work / "clean" / clip.name
    png = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(cfg["time"]), "-i", str(cleaned if cleaned.exists() else clip),
                          "-frames:v", "1", "-vf", "scale=1280:720", "-f", "image2pipe", "-vcodec", "png", "-"],
                         capture_output=True, check=True).stdout
    img = Image.open(io.BytesIO(png)).convert("RGB")
    img = ImageEnhance.Color(img).enhance(1.15)
    img = ImageEnhance.Contrast(img).enhance(1.05)
    img = img.filter(ImageFilter.UnsharpMask(radius=1.5, percent=70))

    center = 1057 if cfg.get("side", "right") == "right" else 223
    text = Image.new("RGBA", img.size)
    draw = ImageDraw.Draw(text)
    y = TOP
    for i, line in enumerate(cfg["lines"]):
        size = 110
        while True:
            font = ImageFont.truetype(FONT, size)
            box = draw.textbbox((0, 0), line, font=font, stroke_width=STROKE)
            if box[2] - box[0] <= MAX_WIDTH or size <= 40:
                break
            size -= 2
        draw.text((center - (box[2] - box[0]) // 2 - box[0], y - box[1]), line, font=font,
                  fill=COLORS[i % 2], stroke_width=STROKE, stroke_fill=(18, 74, 30))
        y += box[3] - box[1] + GAP
    text = text.rotate(4, resample=Image.BICUBIC, center=(center, (TOP + y) // 2))
    left, top, right, bottom = text.getbbox()
    if left <= 0 or right >= 1280 or top <= 0:
        raise SystemExit(f"[X] Chữ bị cắt mép: {(left, top, right, bottom)}")

    shadow = Image.new("RGBA", img.size, (0, 0, 0, 0))
    shadow.paste((0, 0, 0, 150), (8, 10), text.getchannel("A"))
    canvas = img.convert("RGBA")
    canvas.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(7)))
    canvas.alpha_composite(text)
    out = work / f"thumbnail_{data['video_id']}.jpg"
    canvas.convert("RGB").save(out, quality=92, optimize=True)
    print(f"[OK] {out} ({out.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
