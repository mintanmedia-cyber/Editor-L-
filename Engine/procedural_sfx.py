#!/usr/bin/env python3
"""
procedural_sfx.py - Zero-dependency Procedural Studio SFX Synthesizer (Editor Lo v3.7).

Generates crisp 48kHz stereo 16-bit PCM WAV sound effects on demand using pure Python
math + array (zero external packages, zero third-party audio copyright).
Cached permanently under Documents/CAedit_Data/SFX_Cache_Procedural/ so CapCut,
Final Cut Pro, and FFmpeg MP4 export always have real local WAV files even when
the user's SFX_Library is empty!
"""

from __future__ import annotations

import array
import math
import random
import wave
from pathlib import Path
from typing import Dict, List, Optional, Tuple

SR = 48000

SUPPORTED_PROCEDURAL_SFX: Tuple[str, ...] = (
    "pop",
    "tick",
    "whoosh",
    "impact",
    "ding",
    "riser",
    "stamp",
    "camera",
    "glitch",
    "cash",
    "success",
    "fail",
    "heartbeat",
    "paper",
)

# Map 29-cue taxonomy & common aliases -> procedural generator preset
CUE_TO_PROCEDURAL: Dict[str, str] = {
    "pop": "pop",
    "popup": "pop",
    "appear": "pop",
    "bubble": "pop",
    "blip": "pop",
    "boop": "pop",
    "word": "pop",
    "bounce": "pop",
    "tick": "tick",
    "click": "tick",
    "clock": "tick",
    "timer": "tick",
    "countdown": "tick",
    "typing": "tick",
    "keyboard": "tick",
    "count": "tick",
    "whoosh": "whoosh",
    "swish": "whoosh",
    "swoosh": "whoosh",
    "swipe": "whoosh",
    "wipe": "whoosh",
    "transition": "whoosh",
    "flick": "whoosh",
    "zoom": "whoosh",
    "wind": "whoosh",
    "impact": "impact",
    "hit": "impact",
    "punch": "impact",
    "boom": "impact",
    "thud": "impact",
    "bass_drop": "impact",
    "explosion": "impact",
    "thunder": "impact",
    "gong": "impact",
    "cinematic": "impact",
    "dramatic": "impact",
    "stamp": "stamp",
    "slam": "stamp",
    "knock": "stamp",
    "door": "stamp",
    "ding": "ding",
    "bell": "ding",
    "chime": "ding",
    "notification": "ding",
    "alert": "ding",
    "magic": "ding",
    "sparkle": "ding",
    "shine": "ding",
    "spark": "ding",
    "riser": "riser",
    "rise": "riser",
    "buildup": "riser",
    "tension": "riser",
    "drum_roll": "riser",
    "camera": "camera",
    "shutter": "camera",
    "photo": "camera",
    "mechanical": "camera",
    "glitch": "glitch",
    "digital": "glitch",
    "tech": "glitch",
    "comedy_stop": "glitch",
    "scratch": "glitch",
    "cash": "cash",
    "money": "cash",
    "coin": "cash",
    "kaching": "cash",
    "success": "success",
    "correct": "success",
    "win": "success",
    "level_up": "success",
    "end": "success",
    "fail": "fail",
    "wrong": "fail",
    "error": "fail",
    "buzzer": "fail",
    "wrong_soft": "fail",
    "heartbeat": "heartbeat",
    "pulse": "heartbeat",
    "paper": "paper",
    "flip": "paper",
    "page": "paper",
    "newspaper": "paper",
}


def resolve_procedural_kind(sfx_type: str) -> str:
    raw = str(sfx_type or "pop").strip().lower().replace("-", "_").replace(" ", "_")
    if raw in SUPPORTED_PROCEDURAL_SFX:
        return raw
    if raw in CUE_TO_PROCEDURAL:
        return CUE_TO_PROCEDURAL[raw]
    for k, v in CUE_TO_PROCEDURAL.items():
        if k in raw or raw in k:
            return v
    return "pop"


def _write_stereo_wav(path: Path, samples_lr: List[Tuple[float, float]]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    pcm = array.array("h")
    for l_val, r_val in samples_lr:
        # Soft tanh saturation + -2 dBFS headroom ceiling
        ls = math.tanh(l_val * 1.15) * 0.78
        rs = math.tanh(r_val * 1.15) * 0.78
        pcm.append(max(-32767, min(32767, int(ls * 32767.0))))
        pcm.append(max(-32767, min(32767, int(rs * 32767.0))))
    tmp = path.with_suffix(".tmp.wav")
    with wave.open(str(tmp), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes(pcm.tobytes())
    tmp.replace(path)
    return path


def _synth_samples(kind: str) -> List[Tuple[float, float]]:
    rng = random.Random(42 + sum(ord(c) for c in kind))
    out: List[Tuple[float, float]] = []

    if kind == "pop":
        dur = 0.16
        n = int(SR * dur)
        phase = 0.0
        for i in range(n):
            t = i / SR
            env = math.sin(min(1.0, t / 0.008) * math.pi * 0.5) * math.exp(-t * 28.0)
            freq = 320.0 + 480.0 * math.exp(-t * 45.0)
            phase += 2.0 * math.pi * freq / SR
            s = (math.sin(phase) + 0.25 * math.sin(phase * 2.0)) * env * 0.9
            out.append((s, s))

    elif kind == "tick":
        dur = 0.09
        n = int(SR * dur)
        for i in range(n):
            t = i / SR
            env = math.exp(-t * 85.0)
            click = math.sin(2.0 * math.pi * 2400.0 * t) * 0.65 + (rng.uniform(-1.0, 1.0) * 0.35)
            s = click * env * 0.95
            out.append((s, s))

    elif kind == "whoosh":
        dur = 0.42
        n = int(SR * dur)
        lp_l = 0.0
        lp_r = 0.0
        for i in range(n):
            t = i / SR
            u = t / dur
            # Bell envelope peaking around 0.48
            env = math.sin(math.pi * (u ** 0.85)) ** 1.6
            # Sweeping low-pass cutoff (250Hz -> 2400Hz -> 300Hz)
            cutoff = 250.0 + 2200.0 * math.sin(math.pi * u)
            alpha = min(0.85, (2.0 * math.pi * cutoff) / (2.0 * math.pi * cutoff + SR))
            nl = rng.uniform(-1.0, 1.0)
            nr = rng.uniform(-1.0, 1.0)
            lp_l += alpha * (nl - lp_l)
            lp_r += alpha * (nr - lp_r)
            # Subtle stereo pan sweep L -> R
            pan_l = math.cos(u * math.pi * 0.5) * 0.5 + 0.5
            pan_r = math.sin(u * math.pi * 0.5) * 0.5 + 0.5
            body = math.sin(2.0 * math.pi * (110.0 + 180.0 * u) * t) * 0.16
            out.append(((lp_l * 1.35 + body) * env * pan_l, (lp_r * 1.35 + body) * env * pan_r))

    elif kind == "impact":
        dur = 0.72
        n = int(SR * dur)
        phase = 0.0
        lp = 0.0
        for i in range(n):
            t = i / SR
            sub_env = math.sin(min(1.0, t / 0.005) * math.pi * 0.5) * math.exp(-t * 5.2)
            freq = 44.0 + 125.0 * math.exp(-t * 22.0)
            phase += 2.0 * math.pi * freq / SR
            sub = math.sin(phase) * sub_env * 0.95
            crack_env = math.exp(-t * 42.0)
            lp += 0.35 * (rng.uniform(-1.0, 1.0) - lp)
            crack = lp * crack_env * 0.55
            s = sub + crack
            out.append((s, s))

    elif kind == "stamp":
        dur = 0.32
        n = int(SR * dur)
        phase = 0.0
        for i in range(n):
            t = i / SR
            env = math.sin(min(1.0, t / 0.003) * math.pi * 0.5) * math.exp(-t * 16.0)
            freq = 75.0 + 210.0 * math.exp(-t * 40.0)
            phase += 2.0 * math.pi * freq / SR
            slap = rng.uniform(-1.0, 1.0) * math.exp(-t * 65.0) * 0.5
            s = (math.sin(phase) * 0.85 + slap) * env
            out.append((s, s))

    elif kind == "ding":
        dur = 0.65
        n = int(SR * dur)
        for i in range(n):
            t = i / SR
            atk = min(1.0, t / 0.004)
            s = (
                0.65 * math.sin(2.0 * math.pi * 1046.5 * t) * math.exp(-t * 6.5)
                + 0.32 * math.sin(2.0 * math.pi * 2093.0 * t) * math.exp(-t * 9.5)
                + 0.16 * math.sin(2.0 * math.pi * 3135.9 * t) * math.exp(-t * 14.0)
            ) * atk
            out.append((s, s))

    elif kind == "riser":
        dur = 1.15
        n = int(SR * dur)
        phase = 0.0
        lp = 0.0
        for i in range(n):
            t = i / SR
            u = t / dur
            env = (u ** 1.8) * (1.0 if u < 0.96 else max(0.0, (1.0 - u) / 0.04))
            freq = 140.0 * (2.0 ** (u * 2.8))
            phase += 2.0 * math.pi * freq / SR
            lp += (0.04 + 0.45 * u) * (rng.uniform(-1.0, 1.0) - lp)
            s = (0.45 * math.sin(phase) + 0.55 * lp) * env * 0.85
            out.append((s, s))

    elif kind == "camera":
        dur = 0.24
        n = int(SR * dur)
        for i in range(n):
            t = i / SR
            # Double mechanical shutter click at t=0.0s and t=0.075s
            e1 = math.exp(-t * 95.0)
            e2 = math.exp(-max(0.0, t - 0.075) * 80.0) if t >= 0.075 else 0.0
            noise = rng.uniform(-1.0, 1.0)
            tone = math.sin(2.0 * math.pi * 1650.0 * t) * 0.35
            s = (noise * 0.75 + tone) * (e1 + 0.75 * e2)
            out.append((s, s))

    elif kind == "glitch":
        dur = 0.26
        n = int(SR * dur)
        for i in range(n):
            t = i / SR
            step = int(t * 55.0)
            f = [420.0, 1380.0, 260.0, 1920.0, 680.0][step % 5]
            gate = 1.0 if (step % 3 != 2) else 0.15
            env = min(1.0, t / 0.004) * math.exp(-t * 7.5) * gate
            sq = 0.6 if math.sin(2.0 * math.pi * f * t) >= 0 else -0.6
            s = (sq * 0.55 + rng.uniform(-0.35, 0.35)) * env
            out.append((s, s * (0.85 if step % 2 == 0 else 1.0)))

    elif kind == "cash":
        dur = 0.62
        n = int(SR * dur)
        for i in range(n):
            t = i / SR
            # Mechanical drawer rattle (0..0.09s) + bright metallic bell (0.08..0.62s)
            rattle = rng.uniform(-0.6, 0.6) * math.exp(-t * 32.0) if t < 0.11 else 0.0
            tb = max(0.0, t - 0.075)
            bell = 0.0
            if t >= 0.075:
                bell = (
                    0.6 * math.sin(2.0 * math.pi * 1975.5 * tb) * math.exp(-tb * 7.0)
                    + 0.38 * math.sin(2.0 * math.pi * 2637.0 * tb) * math.exp(-tb * 9.0)
                    + 0.22 * math.sin(2.0 * math.pi * 3951.0 * tb) * math.exp(-tb * 13.0)
                )
            s = rattle + bell
            out.append((s, s))

    elif kind == "success":
        dur = 0.52
        n = int(SR * dur)
        notes = [(0.0, 523.25), (0.09, 659.25), (0.18, 783.99)]
        for i in range(n):
            t = i / SR
            s = 0.0
            for ns, nf in notes:
                if t >= ns:
                    dt = t - ns
                    env = min(1.0, dt / 0.005) * math.exp(-dt * 9.0)
                    s += 0.45 * (math.sin(2.0 * math.pi * nf * dt) + 0.25 * math.sin(4.0 * math.pi * nf * dt)) * env
            out.append((s, s))

    elif kind == "fail":
        dur = 0.48
        n = int(SR * dur)
        phase = 0.0
        for i in range(n):
            t = i / SR
            freq = 285.0 if t < 0.2 else 210.0 - 45.0 * (t - 0.2)
            phase += 2.0 * math.pi * freq / SR
            env = min(1.0, t / 0.01) * math.exp(-t * 4.8)
            s = (0.65 * math.sin(phase) + 0.25 * math.sin(phase * 3.0)) * env * 0.8
            out.append((s, s))

    elif kind == "heartbeat":
        dur = 0.70
        n = int(SR * dur)
        for i in range(n):
            t = i / SR
            b1 = math.sin(2.0 * math.pi * 58.0 * t) * math.exp(-t * 16.0)
            tb2 = max(0.0, t - 0.22)
            b2 = (math.sin(2.0 * math.pi * 52.0 * tb2) * math.exp(-tb2 * 14.0) * 0.85) if t >= 0.22 else 0.0
            s = (b1 + b2) * 0.95
            out.append((s, s))

    elif kind == "paper":
        dur = 0.28
        n = int(SR * dur)
        prev_n = 0.0
        for i in range(n):
            t = i / SR
            u = t / dur
            env = math.sin(math.pi * u) ** 1.2 * (1.0 + 0.35 * math.sin(2.0 * math.pi * 16.0 * t))
            raw_n = rng.uniform(-1.0, 1.0)
            hp = raw_n - 0.72 * prev_n
            prev_n = raw_n
            s = hp * env * 0.55
            out.append((s, s * 0.92))

    else:
        return _synth_samples("pop")

    return out


def get_procedural_sfx_path(sfx_type: str, cache_dir: Optional[Path] = None) -> Path:
    """Return path to cached 48kHz stereo WAV for the requested SFX type, synthesizing if missing."""
    kind = resolve_procedural_kind(sfx_type)
    if cache_dir is None:
        try:
            from platform_compat import get_caedit_data_root
            cache_dir = get_caedit_data_root() / "SFX_Cache_Procedural"
        except Exception:
            cache_dir = Path.home() / "Documents" / "CAedit_Data" / "SFX_Cache_Procedural"
    wav_path = Path(cache_dir) / f"proc_{kind}_v1.wav"
    if not wav_path.is_file() or wav_path.stat().st_size < 1024:
        samples = _synth_samples(kind)
        _write_stereo_wav(wav_path, samples)
    return wav_path


def ensure_all_procedural_sfx(cache_dir: Optional[Path] = None) -> Dict[str, str]:
    """Pre-generate all 14 procedural SFX WAVs and return kind -> path map."""
    return {k: str(get_procedural_sfx_path(k, cache_dir=cache_dir)) for k in SUPPORTED_PROCEDURAL_SFX}
