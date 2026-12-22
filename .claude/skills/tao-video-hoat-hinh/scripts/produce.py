"""Ghép video theo timeline từng cảnh của output/<slug>/scenes.json và kiểm lỗi tự động.

python produce.py --work output/<slug> [--plan]
Đầu vào: scenes.json (clip đã chọn + clip_in), voice/<id>.wav, bgm_kids.wav (tự tạo nếu thiếu).
Đầu ra: output/<video_id>.mp4, phu_de_<video_id>.srt, qa/qa_report.json.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

from common import PROJECT_ROOT, SKILL_DIR, load, work_dir
from flow_mcp.video_assembler import probe_media
try:
    import watermark_unblend as wm  # module cục bộ, không phát hành kèm bản công khai
except ImportError:
    wm = None

WORK = Path()  # gán trong main()
W, H, FPS = 1280, 720, 24
XFADE = 0.4
LEAD = 0.45  # lời kể bắt đầu sau khi chuyển cảnh xong
TAIL = 0.85
LOGO_MODEL = SKILL_DIR / "assets" / "logo_model.npz"  # logo nằm cố định góc phải dưới
LOGO_SCORE_MAX = 0.15  # tương quan hình logo; clip gốc 0.4-0.7, clip đã sạch quanh 0
LINE_MAX = 42  # ~1100px với Arial đậm cỡ 19 ở 720p
TRANSITIONS = ["fade", "circleopen", "smoothleft", "fade", "wiperight", "circleclose", "fade", "smoothup", "dissolve", "fade"]
SUB_STYLE = (
    "FontName=Arial,FontSize=19,Bold=1,PrimaryColour=&H00FFFFFF,OutlineColour=&H00402000,"
    "BackColour=&H00000000,BorderStyle=1,Outline=2.2,Shadow=0.8,MarginV=22"
)


def run(cmd: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)


def build_timeline(scenes: list[dict]) -> list[dict]:
    t = 0.0
    out = []
    for i, s in enumerate(scenes):
        vo = probe_media(WORK / "voice" / f"{s['id']}.wav").duration_sec
        tail = 2.2 if i == len(scenes) - 1 else TAIL
        dur = round(max(4.6, LEAD + vo + tail), 3)
        clip_len = probe_media(WORK / s["clip"]).duration_sec
        if s["clip_in"] + dur > clip_len - 0.05:
            raise ValueError(f"{s['id']}: lời kể {vo:.2f}s cần {dur:.2f}s hình, clip chỉ còn {clip_len - s['clip_in']:.2f}s")
        out.append({**s, "start": round(t, 3), "dur": dur, "vo_dur": vo, "vo_start": round(t + LEAD + (XFADE / 2 if i else 0), 3)})
        t += dur - XFADE
    return out


def delogo(scenes: list[dict]) -> dict[str, float]:
    """Thay clip gốc bằng bản đã gỡ logo (tạo khi thiếu hoặc cũ hơn nguồn); trả điểm tồn dư logo."""
    scores = {}
    for s in scenes:
        src = WORK / s["clip"]
        dst = WORK / "clean" / src.name
        if not dst.exists() or dst.stat().st_mtime < max(src.stat().st_mtime, LOGO_MODEL.stat().st_mtime):
            dst.parent.mkdir(exist_ok=True)
            wm.clean(src, LOGO_MODEL, dst)
        s["clip"] = dst.relative_to(WORK).as_posix()
        scores[s["id"]] = round(wm.logo_score(dst, LOGO_MODEL), 3)
    return scores


def split_cues(text: str, start: float, dur: float) -> list[tuple[float, float, str]]:
    """Chia lời kể thành các cue ≤ 2 dòng; thời gian chia theo số ký tự."""
    clauses = [p.strip() for p in re.split(r"(?<=[.!?,:])\s+", text) if p.strip()]
    n = len(clauses)

    def cost(i: int, j: int) -> float:
        cue = " ".join(clauses[i:j])
        if len(cue) > 2 * LINE_MAX - 4 and j - i > 1:
            return float("inf")
        mid_sentence = 4.0 if clauses[j - 1][-1] not in ".!?" else 0.0
        too_short = 30.0 if len(cue) < 24 and n > 1 else 0.0
        lines = wrap(cue).split("\n")
        awkward_break = 0.5 if len(lines) > 1 and lines[0][-1] not in ",.!?:" else 0.0
        dense = 1.0 if len(cue) > 70 else 0.0  # cue dài đọc không kịp với trẻ nhỏ
        return 1.0 + mid_sentence + too_short + awkward_break + dense

    best = [0.0] + [float("inf")] * n
    back = [0] * (n + 1)
    for j in range(1, n + 1):
        for i in range(j):
            c = best[i] + cost(i, j)
            if c < best[j]:
                best[j], back[j] = c, i
    merged, j = [], n
    while j > 0:
        merged.insert(0, " ".join(clauses[back[j]:j]))
        j = back[j]
    total = sum(len(p) for p in merged)
    cues, t = [], start
    for p in merged:
        d = dur * len(p) / total
        cues.append((t, t + d, wrap(p)))
        t += d
    return cues


KEEP_TOGETHER = ["vitamin A", "Vitamin C", "vi khuẩn", "súp lơ", "Súp Lơ", "Siêu Nhân", "cà rốt", "Cà Rốt", "Cà rốt",
                 "ớt chuông", "rau ngót", "cải bó xôi", "chất xơ", "chất sắt", "bật dậy", "áo choàng", "rau xanh",
                 "lá xanh", "nhanh nhẹn", "vệ sinh", "cơ thể", "bàn ăn", "bữa ăn", "đôi mắt", "các bạn", "Các bạn", "chạy nhảy", "máu khỏe"]


def wrap(p: str, limit: int = LINE_MAX) -> str:
    """Xuống dòng cân đối, ưu tiên sau dấu câu; không tách các cụm trong KEEP_TOGETHER, không dòng nào quá limit."""
    for phrase in KEEP_TOGETHER:
        p = p.replace(phrase, phrase.replace(" ", "\u00a0"))
    if len(p) <= limit:
        return p
    words = p.split(" ")

    def cost(k: int) -> float:
        left, right = " ".join(words[:k]), " ".join(words[k:])
        over = 100 * (max(0, len(left) - limit) + max(0, len(right) - limit))
        return over + abs(len(left) - len(p) / 2) - (8 if left[-1] in ",.!?:" else 0)

    best = min(range(1, len(words)), key=cost)
    return " ".join(words[:best]) + "\n" + " ".join(words[best:])


def srt_time(x: float) -> str:
    ms = int(round(x * 1000))
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


def write_srt(tl: list[dict], path: Path) -> list[tuple[float, float, str]]:
    cues = []
    for s in tl:
        cues += split_cues(s["narration"], s["vo_start"], s["vo_dur"] + 0.25)
    lines = []
    for i, (a, b, txt) in enumerate(cues, 1):
        lines += [str(i), f"{srt_time(a)} --> {srt_time(b)}", txt, ""]
    path.write_text("\n".join(lines), encoding="utf-8")
    return cues


def assemble(tl: list[dict], srt: Path, bgm: Path, out: Path) -> None:
    total = tl[-1]["start"] + tl[-1]["dur"]
    cmd = ["ffmpeg", "-y"]
    for s in tl:
        cmd += ["-ss", f"{s['clip_in']:.3f}", "-t", f"{s['dur']:.3f}", "-i", str(WORK / s["clip"])]
    for s in tl:
        cmd += ["-i", str(WORK / "voice" / f"{s['id']}.wav")]
    cmd += ["-i", str(bgm)]
    n = len(tl)
    f = []
    for i in range(n):
        f.append(f"[{i}:v]scale={W}:{H}:force_original_aspect_ratio=decrease,pad={W}:{H}:(ow-iw)/2:(oh-ih)/2,"
                 f"setsar=1,fps={FPS},format=yuv420p,setpts=PTS-STARTPTS[v{i}]")
    cur, acc = "[v0]", tl[0]["dur"]
    for i in range(1, n):
        f.append(f"{cur}[v{i}]xfade=transition={TRANSITIONS[(i - 1) % len(TRANSITIONS)]}:duration={XFADE}:offset={acc - XFADE:.3f}[x{i}]")
        cur, acc = f"[x{i}]", acc + tl[i]["dur"] - XFADE
    esc = str(srt).replace("\\", "/").replace(":", "\\:")
    f.append(f"{cur}subtitles='{esc}':force_style='{SUB_STYLE}',fade=t=in:st=0:d=0.6,fade=t=out:st={total - 1.2:.3f}:d=1.2,format=yuv420p[vout]")
    for i, s in enumerate(tl):
        ms = int(round(s["vo_start"] * 1000))
        f.append(f"[{n + i}:a]aresample=48000,aformat=channel_layouts=stereo,adelay={ms}|{ms},apad=whole_dur={total:.3f}[vo{i}]")
    f.append("".join(f"[vo{i}]" for i in range(n)) + f"amix=inputs={n}:normalize=0:duration=longest,atrim=0:{total:.3f}[voice]")
    f.append("[voice]asplit=2[voice_mix][voice_key]")
    f.append(f"[{2 * n}:a]aresample=48000,aformat=channel_layouts=stereo,atrim=0:{total:.3f},volume=0.42[bgm_raw]")
    f.append("[bgm_raw][voice_key]sidechaincompress=threshold=0.03:ratio=6:attack=20:release=350:makeup=1[bgm_duck]")
    f.append("[voice_mix][bgm_duck]amix=inputs=2:normalize=0:duration=first,"
             f"afade=t=out:st={total - 1.5:.3f}:d=1.5,loudnorm=I=-16:TP=-1.5:LRA=11,aresample=48000[aout]")
    cmd += ["-filter_complex", ";".join(f), "-map", "[vout]", "-map", "[aout]",
            "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-movflags", "+faststart", "-t", f"{total:.3f}", str(out)]
    r = run(cmd)
    if r.returncode != 0:
        raise RuntimeError(r.stderr[-2500:])


def verify(tl: list[dict], cues: list, out: Path) -> dict:
    total = tl[-1]["start"] + tl[-1]["dur"]
    pr = probe_media(out)
    rep: dict = {"file": str(out), "probe": pr.model_dump(), "expected_duration": round(total, 3), "errors": []}
    errs = rep["errors"]
    if (pr.width, pr.height) != (W, H) or not pr.has_audio or not pr.has_video:
        errs.append("Sai độ phân giải hoặc thiếu luồng hình/tiếng")
    if abs(pr.duration_sec - total) > 0.15:
        errs.append(f"Thời lượng {pr.duration_sec} lệch kỳ vọng {total:.2f}")
    # Màn hình đen giữa video (bỏ qua 0.6s fade đầu và 1.2s fade cuối)
    r = run(["ffmpeg", "-i", str(out), "-vf", "blackdetect=d=0.25:pix_th=0.08", "-an", "-f", "null", "-"])
    blacks = [(float(a), float(b)) for a, b in re.findall(r"black_start:([\d.]+) black_end:([\d.]+)", r.stderr)]
    rep["black_segments"] = blacks
    errs += [f"Khung đen {a:.2f}-{b:.2f}s" for a, b in blacks if a > 0.7 and b < total - 1.3]
    # Hình đứng yên (đơ) > 1.5s
    r = run(["ffmpeg", "-i", str(out), "-vf", "freezedetect=n=0.002:d=1.5", "-an", "-f", "null", "-"])
    freezes = re.findall(r"freeze_start: ([\d.]+)", r.stderr)
    rep["freeze_starts"] = freezes
    errs += [f"Hình đơ từ {x}s" for x in freezes if float(x) < total - 1.6]
    # Âm lượng / clipping / loudness
    r = run(["ffmpeg", "-i", str(out), "-af", "volumedetect,ebur128=peak=true", "-vn", "-f", "null", "-"])
    mx = float(re.search(r"max_volume: ([-\d.]+)", r.stderr).group(1))
    lufs = float(re.findall(r"I:\s+([-\d.]+) LUFS", r.stderr)[-1])
    tp = float(re.findall(r"Peak:\s+([-\d.]+) dBFS", r.stderr)[-1])
    rep.update(max_volume_db=mx, integrated_lufs=lufs, true_peak_dbfs=tp)
    if tp > -1.0:
        errs.append(f"True peak {tp} dBFS > -1 (nguy cơ vỡ tiếng)")
    if not -18.0 <= lufs <= -14.0:
        errs.append(f"Loudness {lufs} LUFS ngoài -18..-14")
    # Khoảng lặng hoàn toàn > 1.2s (nhạc nền phải phủ suốt video)
    r = run(["ffmpeg", "-i", str(out), "-af", "silencedetect=n=-45dB:d=1.2", "-vn", "-f", "null", "-"])
    sil = re.findall(r"silence_start: ([\d.]+)", r.stderr)
    rep["silences"] = sil
    errs += [f"Khoảng lặng từ {x}s" for x in sil if 0.5 < float(x) < total - 2.0]
    # Lời kể không chồng lên nhau và nằm gọn trong cảnh của mình
    for a, b in zip(tl, tl[1:]):
        if a["vo_start"] + a["vo_dur"] + 0.2 > b["vo_start"]:
            errs.append(f"Lời kể {a['id']} chồng lên {b['id']}")
    for s in tl:
        if s["vo_start"] + s["vo_dur"] > s["start"] + s["dur"] - XFADE + 0.05:
            errs.append(f"Lời kể {s['id']} tràn sang cảnh sau")
    for i, (a, b, txt) in enumerate(cues):
        if b <= a or (i and a < cues[i - 1][1] - 0.001):
            errs.append(f"Cue phụ đề {i + 1} sai thời gian")
        if b - a < 1.0:
            errs.append(f"Cue phụ đề {i + 1} hiện quá ngắn ({b - a:.2f}s)")
        lines = txt.split("\n")
        if len(lines) > 2 or max(len(x) for x in lines) > LINE_MAX:
            errs.append(f"Cue phụ đề {i + 1} quá dài: {txt!r}")
    rep["timeline"] = [{k: s[k] for k in ("id", "clip", "clip_in", "start", "dur", "vo_start", "vo_dur")} for s in tl]
    rep["status"] = "PASS" if not errs else "FAIL"
    return rep


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True, help="Thư mục output/<slug>")
    ap.add_argument("--plan", action="store_true", help="Chỉ in timeline")
    args = ap.parse_args()
    global WORK
    WORK = work_dir(args.work)
    data = load(WORK)
    KEEP_TOGETHER.extend(data.get("keep_together", []))
    final = PROJECT_ROOT / "output" / f"{data['video_id']}.mp4"
    remove = data.get("remove_logo", False) and wm is not None and LOGO_MODEL.exists()
    logo_scores = delogo(data["scenes"]) if remove and not args.plan else {}
    tl = build_timeline(data["scenes"])
    total = tl[-1]["start"] + tl[-1]["dur"]
    for s in tl:
        print(f"{s['id']:<26} start={s['start']:6.2f} dur={s['dur']:5.2f} vo={s['vo_start']:6.2f}+{s['vo_dur']:.2f}")
    print(f"[*] Tổng thời lượng: {total:.2f}s")
    if args.plan:
        return 0
    bgm = WORK / "bgm_kids.wav"
    if not bgm.exists() or probe_media(bgm).duration_sec < total:
        r = run([sys.executable, str(SKILL_DIR / "scripts" / "compose_kids_bgm.py"), "--duration", f"{total + 0.5:.2f}", "--out", str(bgm)])
        if r.returncode != 0:
            raise RuntimeError(f"Không tạo được nhạc nền: {r.stderr[-800:]}")
    srt = WORK / f"phu_de_{data['video_id']}.srt"
    cues = write_srt(tl, srt)
    assemble(tl, srt, bgm, final)
    rep = verify(tl, cues, final)
    rep["logo_scores"] = logo_scores
    dirty = [k for k, v in logo_scores.items() if v > LOGO_SCORE_MAX]
    if dirty:
        rep["errors"].append(f"Còn dấu logo ở cảnh: {', '.join(dirty)}")
        rep["status"] = "FAIL"
    (WORK / "qa").mkdir(exist_ok=True)
    (WORK / "qa" / "qa_report.json").write_text(json.dumps(rep, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: rep[k] for k in ("status", "errors", "logo_scores", "integrated_lufs", "true_peak_dbfs", "max_volume_db", "freeze_starts", "black_segments", "silences")}, ensure_ascii=False, indent=2))
    print(f"[{'OK' if rep['status'] == 'PASS' else 'X'}] {final} ({rep['probe']['duration_sec']}s, {rep['probe']['width']}x{rep['probe']['height']})")
    return 0 if rep["status"] == "PASS" else 2


if __name__ == "__main__":
    raise SystemExit(main())
