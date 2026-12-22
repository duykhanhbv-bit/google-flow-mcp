"""Bộ đo thông số (ffprobe) và ghép dựng video hậu kỳ hoàn chỉnh bằng FFmpeg."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any, Optional

from flow_mcp.models import MediaProbeResult


def _find_binary(name: str) -> str:
    found = shutil.which(name)
    if found:
        return found
    raise FileNotFoundError(f"Không tìm thấy '{name}' trong PATH. Vui lòng cài FFmpeg.")


def _parse_fps(raw_rate: str) -> float:
    if not raw_rate or raw_rate == "0/0":
        return 0.0
    if "/" in raw_rate:
        num, den = raw_rate.split("/", 1)
        try:
            d = float(den)
            return round(float(num) / d, 3) if d != 0 else 0.0
        except ValueError:
            return 0.0
    try:
        return round(float(raw_rate), 3)
    except ValueError:
        return 0.0


def probe_media(file_path: str | Path) -> MediaProbeResult:
    """Đo thông số thật của file video/audio bằng ffprobe."""
    path = Path(file_path)
    if not path.exists() or not path.is_file():
        return MediaProbeResult(file_path=str(path), exists=False)

    ffprobe = _find_binary("ffprobe")
    cmd = [
        ffprobe,
        "-v",
        "quiet",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        str(path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
    if proc.returncode != 0:
        return MediaProbeResult(file_path=str(path), exists=True, size_bytes=path.stat().st_size)

    data = json.loads(proc.stdout or "{}")
    fmt = data.get("format") or {}
    streams = data.get("streams") or []

    v_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    a_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)

    duration = 0.0
    try:
        duration = float(fmt.get("duration") or (v_stream or a_stream or {}).get("duration") or 0.0)
    except (TypeError, ValueError):
        duration = 0.0

    return MediaProbeResult(
        file_path=str(path),
        exists=True,
        size_bytes=path.stat().st_size,
        duration_sec=round(duration, 3),
        width=int((v_stream or {}).get("width") or 0),
        height=int((v_stream or {}).get("height") or 0),
        fps=_parse_fps(str((v_stream or {}).get("r_frame_rate") or "0/1")),
        video_codec=(v_stream or {}).get("codec_name"),
        audio_codec=(a_stream or {}).get("codec_name"),
        has_video=v_stream is not None,
        has_audio=a_stream is not None,
    )


def _escape_ffmpeg_filter_path(path: Path) -> str:
    # Escape ký tự đặc biệt cho filter subtitles của FFmpeg trên Windows
    posix = path.resolve().as_posix()
    return posix.replace(":", r"\:").replace("'", r"\'")


def assemble_video(
    clip_paths: list[str],
    output_path: str,
    voiceover_path: Optional[str] = None,
    bgm_path: Optional[str] = None,
    bgm_volume: float = 0.18,
    subtitles_srt_path: Optional[str] = None,
    crossfade_sec: float = 0.4,
    target_width: int = 1280,
    target_height: int = 720,
    target_fps: int = 24,
    transitions: Optional[list[str]] = None,
    clip_max_duration: Optional[float] = None,
) -> dict[str, Any]:
    """Ghép nhiều clip (kể cả khác tỷ lệ hoặc thiếu audio) thành một file MP4 hoàn chỉnh."""
    if not clip_paths:
        raise ValueError("Danh sách clip_paths không được rỗng.")

    ffmpeg = _find_binary("ffmpeg")
    probes: list[MediaProbeResult] = []
    for cp in clip_paths:
        p = Path(cp)
        if not p.exists():
            raise FileNotFoundError(f"Không tìm thấy clip đầu vào: {cp}")
        info = probe_media(p)
        if not info.has_video or info.duration_sec <= 0:
            raise ValueError(f"Clip không hợp lệ hoặc không có luồng video: {cp}")
        probes.append(info)

    vo_probe: Optional[MediaProbeResult] = None
    if voiceover_path:
        if not Path(voiceover_path).exists():
            raise FileNotFoundError(f"Không tìm thấy file voiceover: {voiceover_path}")
        vo_probe = probe_media(voiceover_path)
        if not vo_probe.has_audio:
            raise ValueError(f"File voiceover không có luồng audio: {voiceover_path}")

    if bgm_path and not Path(bgm_path).exists():
        raise FileNotFoundError(f"Không tìm thấy file nhạc nền: {bgm_path}")

    if subtitles_srt_path and not Path(subtitles_srt_path).exists():
        raise FileNotFoundError(f"Không tìm thấy file phụ đề SRT: {subtitles_srt_path}")

    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp_out = out.with_name(f".{out.stem}_tmp{out.suffix}")

    cmd: list[str] = [ffmpeg, "-y"]
    for cp in clip_paths:
        cmd.extend(["-i", str(Path(cp))])

    vo_idx: Optional[int] = None
    bgm_idx: Optional[int] = None
    next_idx = len(clip_paths)
    if voiceover_path:
        cmd.extend(["-i", str(Path(voiceover_path))])
        vo_idx = next_idx
        next_idx += 1
    if bgm_path:
        cmd.extend(["-stream_loop", "-1", "-i", str(Path(bgm_path))])
        bgm_idx = next_idx
        next_idx += 1

    filters: list[str] = []
    clip_durations: list[float] = [
        min(p.duration_sec, clip_max_duration) if (clip_max_duration and clip_max_duration > 0.5) else p.duration_sec
        for p in probes
    ]
    min_dur = min(clip_durations)
    effective_fade = crossfade_sec if (len(probes) >= 2 and crossfade_sec > 0) else 0.0
    if effective_fade > 0:
        effective_fade = min(effective_fade, round(min_dur * 0.4, 3))
        if effective_fade < 0.05:
            effective_fade = 0.0

    # 1. Chuẩn hóa từng luồng video & audio (sinh anullsrc cho clip câm)
    for idx, info in enumerate(probes):
        eff_dur = clip_durations[idx]
        v_trim = f",trim=0:{eff_dur:.3f}" if (clip_max_duration and info.duration_sec > eff_dur + 0.02) else ""
        filters.append(
            f"[{idx}:v]scale={target_width}:{target_height}:force_original_aspect_ratio=decrease,"
            f"pad={target_width}:{target_height}:(ow-iw)/2:(oh-ih)/2,setsar=1,"
            f"fps={target_fps},format=yuv420p{v_trim},setpts=PTS-STARTPTS[v{idx}]"
        )
        if info.has_audio:
            a_trim = f",atrim=0:{eff_dur:.3f}" if (clip_max_duration and info.duration_sec > eff_dur + 0.02) else ""
            filters.append(
                f"[{idx}:a]aresample=48000,aformat=channel_layouts=stereo{a_trim},asetpts=PTS-STARTPTS[a{idx}]"
            )
        else:
            filters.append(
                f"anullsrc=channel_layout=stereo:sample_rate=48000,"
                f"atrim=0:{eff_dur:.3f},asetpts=PTS-STARTPTS[a{idx}]"
            )

    # 2. Nối chuỗi clip bằng xfade/acrossfade hoặc concat
    trans_list = [t for t in (transitions or ["fade"]) if t] or ["fade"]
    if len(probes) == 1:
        v_cur = "[v0]"
        a_cur = "[a0]"
        timeline_dur = clip_durations[0]
    elif effective_fade > 0:
        v_cur = "[v0]"
        a_cur = "[a0]"
        timeline_dur = clip_durations[0]
        for idx in range(1, len(probes)):
            offset = max(0.0, timeline_dur - effective_fade)
            v_next = f"[vx{idx}]"
            a_next = f"[ax{idx}]"
            trans = trans_list[(idx - 1) % len(trans_list)]
            filters.append(
                f"{v_cur}[v{idx}]xfade=transition={trans}:duration={effective_fade:.3f}:offset={offset:.3f}{v_next}"
            )
            filters.append(f"{a_cur}[a{idx}]acrossfade=d={effective_fade:.3f}{a_next}")
            v_cur = v_next
            a_cur = a_next
            timeline_dur = timeline_dur + clip_durations[idx] - effective_fade
    else:
        pair_inputs = "".join(f"[v{i}][a{i}]" for i in range(len(probes)))
        filters.append(f"{pair_inputs}concat=n={len(probes)}:v=1:a=1[vcat][acat]")
        v_cur = "[vcat]"
        a_cur = "[acat]"
        timeline_dur = sum(clip_durations)

    # 3. Kéo dài khung hình cuối nếu voiceover dài hơn video tổng
    if vo_probe is not None and vo_probe.duration_sec > timeline_dur + 0.05:
        extra = vo_probe.duration_sec - timeline_dur
        filters.append(f"{v_cur}tpad=stop_mode=clone:stop_duration={extra:.3f}[vpad]")
        v_cur = "[vpad]"
        timeline_dur = vo_probe.duration_sec

    # 4. Đốt phụ đề nếu có
    if subtitles_srt_path:
        esc = _escape_ffmpeg_filter_path(Path(subtitles_srt_path))
        sub_style = (
            "FontName=Arial,FontSize=20,PrimaryColour=&H00FFFFFF,"
            "OutlineColour=&H80000000,BackColour=&H64000000,"
            "BorderStyle=3,Outline=1.5,Shadow=0,MarginV=24"
        )
        filters.append(f"{v_cur}subtitles='{esc}':force_style='{sub_style}'[vsub]")
        v_cur = "[vsub]"

    # 5. Trộn audio: clip audio + voiceover + bgm
    if vo_idx is not None:
        filters.append(f"{a_cur}volume=0.12[aclip_ducked]")
        mix_inputs: list[str] = ["[aclip_ducked]"]
    else:
        mix_inputs = [f"{a_cur}"]
    if vo_idx is not None:
        filters.append(
            f"[{vo_idx}:a]aresample=48000,aformat=channel_layouts=stereo,volume=1.0,asetpts=PTS-STARTPTS[avo]"
        )
        mix_inputs.append("[avo]")
    if bgm_idx is not None:
        filters.append(
            f"[{bgm_idx}:a]aresample=48000,aformat=channel_layouts=stereo,"
            f"atrim=0:{timeline_dur:.3f},volume={bgm_volume:.3f},asetpts=PTS-STARTPTS[abgm]"
        )
        mix_inputs.append("[abgm]")

    if len(mix_inputs) == 1:
        a_final = mix_inputs[0]
    else:
        joined = "".join(mix_inputs)
        filters.append(
            f"{joined}amix=inputs={len(mix_inputs)}:duration=longest:dropout_transition=2:normalize=0[amixed]"
        )
        a_final = "[amixed]"

    # Chuẩn hóa đầu ra cuối
    filters.append(f"{v_cur}format=yuv420p[vout]")
    filters.append(f"{a_final}atrim=0:{timeline_dur:.3f},asetpts=PTS-STARTPTS[aout]")

    filter_complex = ";".join(filters)
    cmd.extend(
        [
            "-filter_complex",
            filter_complex,
            "-map",
            "[vout]",
            "-map",
            "[aout]",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "20",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-movflags",
            "+faststart",
            str(tmp_out),
        ]
    )

    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
    if proc.returncode != 0:
        if tmp_out.exists():
            tmp_out.unlink(missing_ok=True)
        raise RuntimeError(f"FFmpeg ghép video thất bại (code={proc.returncode}): {proc.stderr[-1500:]}")

    os.replace(tmp_out, out)
    final_probe = probe_media(out)
    return {
        "output_path": str(out),
        "clip_count": len(clip_paths),
        "crossfade_sec": effective_fade,
        "has_voiceover": vo_idx is not None,
        "has_bgm": bgm_idx is not None,
        "has_subtitles": bool(subtitles_srt_path),
        "probe": final_probe.model_dump(),
    }
