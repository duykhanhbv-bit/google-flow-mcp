"""Kiểm file SEO: giới hạn ký tự của khối tiêu đề/mô tả/thẻ và mốc chương so với thời lượng video."""

from __future__ import annotations

import argparse
import json
import re

from common import load, work_dir


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    work = work_dir(ap.parse_args().work)
    vid = load(work)["video_id"]
    text = (work / f"seo_youtube_{vid}.md").read_text(encoding="utf-8")
    total = json.loads((work / "qa" / "qa_report.json").read_text(encoding="utf-8"))["expected_duration"]
    blocks = re.findall(r"```text\n(.*?)\n```", text, re.S)
    if len(blocks) != 3:
        raise SystemExit(f"[X] Cần đúng 3 khối ```text (tiêu đề, mô tả, thẻ), có {len(blocks)}")
    errs = [f"{n}: {len(b)} > {lim}" for n, b, lim in zip(("Tiêu đề", "Mô tả", "Thẻ"), blocks, (100, 5000, 500)) if len(b) > lim]
    marks = [int(m) * 60 + int(s) for m, s in re.findall(r"^(\d+):(\d\d) ", blocks[1], re.M)]
    if len(marks) < 3 or marks[0] != 0 or any(b - a < 10 for a, b in zip(marks, marks[1:] + [total])):
        errs.append(f"Chương phải ≥3, bắt đầu 0:00, mỗi chương ≥10s: {marks}, video {total}s")
    print("\n".join(f"[X] {e}" for e in errs) or f"[OK] Tiêu đề {len(blocks[0])}, mô tả {len(blocks[1])}, thẻ {len(blocks[2])}, chương {marks}")
    return 2 if errs else 0


if __name__ == "__main__":
    raise SystemExit(main())
