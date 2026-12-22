"""Sáng tác nhạc nền thiếu nhi vui tươi (ukulele + glockenspiel + bass, 116 BPM) bằng NumPy, không bản quyền."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
from scipy.io import wavfile
from scipy.signal import butter, sosfilt

from common import setup_windows_console_utf8

SR = 48000
BPM = 116.0
BEAT = 60.0 / BPM
# Vòng hợp âm C - G - Am - F (I-V-vi-IV), mỗi hợp âm 1 ô nhịp 4/4
CHORDS = [[60, 64, 67], [55, 59, 62], [57, 60, 64], [53, 57, 60]]
BASS = [36, 43, 45, 41]
# Giai điệu 4 ô nhịp (nốt MIDI, số phách); None = nghỉ
MELODY = [
    [(72, 1), (76, 1), (79, 1.5), (76, 0.5)],
    [(74, 1), (71, 1), (74, 2)],
    [(72, 1), (76, 0.5), (74, 0.5), (72, 1), (69, 1)],
    [(65, 1), (69, 1), (72, 1.5), (None, 0.5)],
]


def hz(midi: float) -> float:
    return 440.0 * 2.0 ** ((midi - 69.0) / 12.0)


def pluck(freq: float, dur: float, rng: np.random.Generator) -> np.ndarray:
    """Dây gảy Karplus-Strong (âm sắc ukulele)."""
    n = int(dur * SR)
    period = max(2, int(SR / freq))
    buf = rng.uniform(-1, 1, period)
    out = np.empty(n)
    for i in range(n):
        out[i] = buf[i % period]
        buf[i % period] = 0.497 * (buf[i % period] + buf[(i + 1) % period])
    return out * np.exp(-np.linspace(0, 3.0, n))


def bell(freq: float, dur: float) -> np.ndarray:
    """Chuông glockenspiel: các họa âm không nguyên tắt dần nhanh."""
    t = np.arange(int(dur * SR)) / SR
    tone = sum(a * np.sin(2 * np.pi * freq * m * t) * np.exp(-t * d) for m, a, d in ((1, 1.0, 3.5), (2.76, 0.35, 7), (5.4, 0.12, 12)))
    return tone * np.minimum(1.0, t * 400)


def add(track: np.ndarray, sig: np.ndarray, start: float, gain: float) -> None:
    i = int(start * SR)
    j = min(len(track), i + len(sig))
    if i < j:
        track[i:j] += gain * sig[: j - i]


def compose(duration: float, out: Path) -> Path:
    rng = np.random.default_rng(7)
    n = int(duration * SR) + SR
    uke = np.zeros(n)
    mel = np.zeros(n)
    bass = np.zeros(n)
    perc = np.zeros(n)
    bar = 4 * BEAT
    n_bars = int(np.ceil(duration / bar))
    pluck_cache: dict[int, np.ndarray] = {}
    strum = [0, 1, 1.5, 2.5, 3]  # nhịp đệm "đập - lên"
    for b in range(n_bars):
        t0 = b * bar
        k = b % 4
        for s_beat in strum:
            for idx, note in enumerate(CHORDS[k]):
                key = note + 12
                if key not in pluck_cache:
                    pluck_cache[key] = pluck(hz(key), 1.2, rng)
                add(uke, pluck_cache[key], t0 + s_beat * BEAT + idx * 0.012, 0.22)
        bt = np.arange(int(bar * SR)) / SR
        add(bass, np.sin(2 * np.pi * hz(BASS[k]) * bt) * np.exp(-bt * 1.2), t0, 0.35)
        add(bass, np.sin(2 * np.pi * hz(BASS[k] + 7) * bt[: int(2 * BEAT * SR)]) * np.exp(-bt[: int(2 * BEAT * SR)] * 2), t0 + 2 * BEAT, 0.22)
        # Giai điệu vào từ ô nhịp thứ 3, nghỉ mỗi vòng 8 ô thứ 5-6 để giọng đọc thoáng
        if b >= 2 and (b % 8) not in (4, 5):
            pos = t0
            for note, beats in MELODY[k]:
                if note is not None:
                    add(mel, bell(hz(note), min(1.6, beats * BEAT + 0.6)), pos, 0.16)
                pos += beats * BEAT
        for e in range(8):
            noise = rng.uniform(-1, 1, int(0.05 * SR)) * np.exp(-np.linspace(0, 8, int(0.05 * SR)))
            add(perc, noise, t0 + e * BEAT / 2, 0.05 if e % 2 else 0.08)
    hp = butter(2, 5000, btype="highpass", fs=SR, output="sos")
    perc = sosfilt(hp, perc)
    # Khoét nhẹ dải 1-3 kHz của nhạc để lời kể nổi rõ
    notch = butter(2, [900, 3200], btype="bandstop", fs=SR, output="sos")
    music = sosfilt(notch, uke + bass) + 0.7 * mel + perc
    left = music + 0.15 * np.roll(mel, int(0.011 * SR))
    right = music + 0.15 * np.roll(uke, int(0.017 * SR))
    stereo = np.stack([left, right], axis=1)[: int(duration * SR)]
    fade_in, fade_out = int(1.0 * SR), int(3.0 * SR)
    stereo[:fade_in] *= np.linspace(0, 1, fade_in)[:, None]
    stereo[-fade_out:] *= np.linspace(1, 0, fade_out)[:, None]
    stereo = stereo / np.max(np.abs(stereo)) * 0.6
    out.parent.mkdir(parents=True, exist_ok=True)
    wavfile.write(str(out), SR, (stereo * 32767).astype(np.int16))
    return out


def main() -> int:
    setup_windows_console_utf8()
    ap = argparse.ArgumentParser()
    ap.add_argument("--duration", type=float, required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    p = compose(a.duration, Path(a.out))
    print(f"[OK] Đã tạo nhạc nền {p} ({a.duration:.1f}s, {BPM:.0f} BPM)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
