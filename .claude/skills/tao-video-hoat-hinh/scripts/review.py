"""Contact sheet để duyệt clip: qa/review_<cảnh>.jpg (mỗi phương án một hàng, 4 khung)."""

from __future__ import annotations

import argparse
import subprocess

from common import load, work_dir


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    work = work_dir(ap.parse_args().work)
    (work / "qa").mkdir(exist_ok=True)
    for s in load(work)["scenes"]:
        clips = sorted((work / "candidates").glob(f"{s['id']}_*.mp4"))
        if not clips:
            print(f"[!] {s['id']}: chưa có clip")
            continue
        cmd, graph = ["ffmpeg", "-v", "error", "-y"], []
        for i, c in enumerate(clips):
            cmd += ["-i", str(c)]
            graph.append(f"[{i}:v]fps=1/2,scale=320:180,tile=4x1:nb_frames=4[r{i}]")
        rows = "".join(f"[r{i}]" for i in range(len(clips)))
        graph.append(f"{rows}vstack=inputs={len(clips)}[out]" if len(clips) > 1 else f"{rows}null[out]")
        out = work / "qa" / f"review_{s['id']}.jpg"
        subprocess.run(cmd + ["-filter_complex", ";".join(graph), "-map", "[out]", "-frames:v", "1", str(out)], check=True)
        print(f"[OK] {out.name}: " + ", ".join(c.stem.rsplit('_', 1)[1] for c in clips) + " (trên xuống)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
