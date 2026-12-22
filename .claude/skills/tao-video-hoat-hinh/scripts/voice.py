"""Giọng đọc K_TTS cho từng cảnh + nghe lại bằng Whisper, tự thu lại câu đọc sai.

python voice.py --work output/<slug> [--retake 05,07]
python voice.py --work output/<slug> --final output/<video_id>.mp4   # ASR bản ghép cuối
"""

from __future__ import annotations

import argparse
import difflib
import json
import os
import re
import shutil
import socket
import subprocess
import time
from pathlib import Path

import numpy as np

from common import K_TTS, load, work_dir

PORT = 8099
CUDA = K_TTS / "bin" / "cuda"
PASS = 0.999


def port_open() -> bool:
    with socket.socket() as s:
        s.settimeout(1)
        return s.connect_ex(("127.0.0.1", PORT)) == 0


def start_server() -> subprocess.Popen | None:
    """Chỉ bản bin/cuda có CUDA; trả tiến trình do script này mở để tắt sau khi xong."""
    if port_open():
        return None
    proc = subprocess.Popen([str(CUDA / "audiocpp_server.exe"), "--config", "../../configs/server_auto.json", "--port", str(PORT)],
                            cwd=CUDA, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(120):
        if port_open():
            return proc
        if proc.poll() is not None:
            break
        time.sleep(1)
    proc.kill()
    raise SystemExit("[X] Không khởi động được server K_TTS")


def whisper():
    os.add_dll_directory(str(CUDA))
    os.environ["PATH"] = f"{CUDA};{os.environ['PATH']}"
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    from faster_whisper import WhisperModel
    return WhisperModel("mobiuslabsgmbh/faster-whisper-large-v3-turbo", device="cuda", compute_type="float16")


def words(text: str) -> list[str]:
    # ASR hay nhầm s/x, ch/tr ở giọng Bắc: quy về một dạng trước khi so
    return [re.sub(r"^x", "s", re.sub(r"^tr", "ch", t)) for t in re.sub(r"[^\w\s]", " ", text.lower()).split()]


def transcribe(model, path: Path) -> str:
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-vn", "-ac", "1", "-ar", "16000", "-f", "f32le", "-"],
                         capture_output=True, check=True).stdout
    segments, _ = model.transcribe(np.frombuffer(raw, np.float32).copy(), language="vi", beam_size=5)
    return " ".join(s.text for s in segments).strip()


def ratio(ref: str, hyp: str) -> float:
    return difflib.SequenceMatcher(None, words(ref), words(hyp)).ratio()


def synth(data: dict, text: str, out: Path) -> None:
    r = subprocess.run(["node", str(K_TTS / "scripts" / "synthesize.js"), "-t", text, "-v", data.get("voice", "ngoc_huyen"),
                        "-s", str(data.get("speed", 0.92)), "-o", str(out)], capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0 or not out.exists():
        raise SystemExit(f"[X] TTS lỗi: {(r.stderr or r.stdout)[-600:]}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    ap.add_argument("--retake", default="", help="Tiền tố cảnh cần thu lại, vd 05,07")
    ap.add_argument("--final", help="Video cuối cần nghe lại")
    a = ap.parse_args()
    work = work_dir(a.work)
    data = load(work)
    (work / "qa").mkdir(exist_ok=True)

    if a.final:
        hyp = transcribe(whisper(), Path(a.final).resolve())
        ref = " ".join(s["narration"] for s in data["scenes"])
        r, h = words(ref), words(hyp)
        ops = difflib.SequenceMatcher(None, r, h).get_opcodes()
        diffs = [f"{op}: {' '.join(r[i:j])} -> {' '.join(h[k:m])}" for op, i, j, k, m in ops if op != "equal"]
        print(f"ratio={ratio(ref, hyp):.3f} ref_words={len(r)} hyp_words={len(h)}")
        print("\n".join(diffs))
        return 0 if not diffs else 2

    takes = work / "voice" / "takes"
    takes.mkdir(parents=True, exist_ok=True)
    retake = [x for x in a.retake.split(",") if x]
    server = None
    model = whisper()
    report = []
    try:
        for s in data["scenes"]:
            out = work / "voice" / f"{s['id']}.wav"
            best = (ratio(s["narration"], transcribe(model, out)), out) if out.exists() else (-1.0, None)
            forced = any(s["id"].startswith(x) for x in retake)
            for k in range(4):
                if best[0] >= PASS and not (forced and k == 0):
                    break
                server = server or start_server()
                take = takes / f"{s['id']}_{int(time.time())}_t{k}.wav"
                synth(data, s["narration"], take)
                score = ratio(s["narration"], transcribe(model, take))
                if score > best[0] or (forced and k == 0):
                    best = (score, take)
            if best[1] != out:
                shutil.copy2(best[1], out)
            text = transcribe(model, out)
            report.append({"id": s["id"], "ratio": round(best[0], 3), "asr": text, "ref": s["narration"]})
            print(f"{s['id']}: {best[0]:.3f} | {text}")
    finally:
        if server:
            server.terminate()
    (work / "qa" / "asr_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    bad = [r["id"] for r in report if r["ratio"] < PASS]
    print(f"[!] Cần xem lại (đổi từ khó đọc trong narration): {', '.join(bad)}" if bad else "[OK] Mọi câu đọc đúng")
    return 2 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
