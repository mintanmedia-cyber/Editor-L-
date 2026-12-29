#!/usr/bin/env python3
"""
sfx_engine.py - Peak-Aligned Smart SFX Engine & Personal Library Manager for Editor Lo v2.9+.

Inspired by sample-accurate peak-aligned SFX placement, with ZERO bundled third-party audio:
  1. Personal SFX Library (`Documents/CAedit_Data/SFX_Library/`):
     - Imports any user folder or audio file (WAV, MP3, M4A, FLAC, AAC, OGG, AIFF, Opus, WMA)
     - Streams via FFmpeg in 10ms blocks, auto-splits on >=360ms silence, skips >8s music/voice
     - Deduplicates by SHA-256 PCM hash & measures peak sample, duration, bursts, brightness, crest
     - Auto-classifies motion categories (`word`, `whoosh`, `impact`, `mechanical`, `buildup`,
       `cinematic`, `bounce`, `typing`, `count`, `clock`, `spark`, `shine`, `zoom`, `wipe`, `flick`, `end`)
  2. External `.zip` SFX Packs (`Documents/CAedit_Data/SFX_Packs/`):
     - Auto-discovers user-dropped `.zip` SFX packs without cluttering or leaking copyright into repo
     - Supports structured manifest packs (e.g. `Auto-SFX-AMANFX-01.zip` or nested `Auto-SFX-60.zip`)
       as well as any generic `.zip` containing `.wav` files
     - Materializes only the selected WAVs on demand into `SFX_Library/.pack_cache/` so CapCut &
       Final Cut Pro always get valid permanent local file paths!
  3. Peak-Aligned Anchor + Context Matching + Anti-Repetition + Soft-Limiter WAV Stem Mixer:
     - Computes `aligned_start_ms = max(0, target_t_ms - peak_ms)` (respecting `lead_ms` & `end_ms`)
     - Mixes a clean 44.1kHz PCM16 `SFX.wav` stem with edge fades & `tanh` soft limiter for MP4 export
"""

from __future__ import annotations

import array
import hashlib
import io
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata
import wave
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

_ENGINE_DIR = Path(__file__).resolve().parent
if str(_ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(_ENGINE_DIR))

SAMPLE_RATE = 44100
AUDIO_EXTS = {".wav", ".mp3", ".m4a", ".aac", ".flac", ".ogg", ".opus", ".aiff", ".aif", ".wma"}

MOTION_PATTERNS: Dict[str, str] = {
    "typing": "typing|keyboard|typewriter|ban phim|go chu|pencil|writing|scribble",
    "word": "click|tap|tick|key|pop|plop|bubble|snap|go nhe|cham chu|tach|nhan chu|cutlin|ui_hint|ding|bell|chime|notification|alert|blip|boop",
    "shine": "sparkle|shine|glitter|shimmer|lap lanh|anh kim|magic|twinkle|kalimba|harp",
    "mechanical": "shutter|camera|may anh|man trap|lay net|mechanical|co khi|lens|focus|photo|flash|projector|filmstrip",
    "spark": "spark|flash|tia lua|chớp|chop",
    "bounce": "bounce|boing|spring|lo xo|nay",
    "whoosh": "whoosh|woosh|swoosh|swipe|swish|slide|luot|vuot|quet gio|transition|chuyen canh|whip|flick|zoom|wipe|flyby|fly by",
    "clock": "clock|timer|dong ho|dem nguoc|ticking|tick tock|countdown",
    "count": "count|counter|dem so|tang so|cash|register|coin|money|kaching|ka-ching|jackpot",
    "buildup": "rise|riser|rising|buildup|build up|bay len|dang am|swell|tension|suspense|uplifter|drum roll|drumroll|snare roll",
    "impact": "impact|slam|hit|boom|punch|lock|khoa|thud|drop|bass hit|bass drop|sub|stamp|smack|kick|explosion|blast|thunder|dramatic|stinger|gong|cymbal|crash",
    "cinematic": "cinematic|dien anh|epic|reveal|open|mo tieu de|intro|ambient hit|heartbeat|heart beat|pulse",
    "blur": "blur|mo dan",
    "roll": "roll|cuon|paper|newspaper|page|book|flip",
    "end": "confirm|success|correct|level up|win|achievement|chot|done|end|outro|wrong|fail|error|buzzer|deny|mistake|sad trombone|soft",
    "glitch": "glitch|digital|data|computer|beep|interface|hologram|record scratch|scratch|vinyl|rewind|comedy",
    "ambience": "wind|ambience|ambient|atmosphere|room tone|nature|crowd|cheer|applause|clap|laugh|gasp|footsteps|knock|door|vehicle|car|horn",
}

BLOCK_VOICE_MUSIC = "speech|music|voice|vocal|song|nhac|giong|hat|narration|dialogue|podcast|bgm|acapella|lyrics|loi thoai"

# VO-relative SFX auto-leveling offsets (dB relative to voiceover median, capped at PEAK_CEIL_DB)
VO_LEVEL_OFFSETS: Dict[str, float] = {
    "hit": -0.5,
    "accent": -3.5,
    "soft": -6.5,
    "bed": -10.0,
    "low": -13.0,
}
PEAK_CEIL_DB = -4.0
MAX_ONESHOT_TAIL_MS = 1600

# Map Editor Lo's SFX aliases & 29-cue taxonomy -> canonical motion family
ALIAS_TO_MOTION: Dict[str, str] = {
    "pop": "word",
    "popup": "word",
    "appear": "word",
    "ding": "word",
    "bell": "word",
    "chime": "word",
    "cutlin": "word",
    "click": "word",
    "tick": "word",
    "ui_hint": "word",
    "wrong_soft": "end",
    "fail": "end",
    "wrong": "end",
    "buzzer": "end",
    "success": "end",
    "correct": "end",
    "swish": "whoosh",
    "whoosh": "whoosh",
    "swoosh": "whoosh",
    "swipe": "whoosh",
    "wipe": "whoosh",
    "flick": "whoosh",
    "zoom": "whoosh",
    "transition": "whoosh",
    "riser": "buildup",
    "rise": "buildup",
    "tension": "buildup",
    "drum_roll": "buildup",
    "buildup": "buildup",
    "hit": "impact",
    "impact": "impact",
    "stamp": "impact",
    "slam": "impact",
    "punch": "impact",
    "thud": "impact",
    "boom": "impact",
    "bass_drop": "impact",
    "thunder": "impact",
    "gong": "impact",
    "lock": "impact",
    "sub": "impact",
    "camera": "mechanical",
    "shutter": "mechanical",
    "photo": "mechanical",
    "mechanical": "mechanical",
    "spark": "spark",
    "shine": "shine",
    "magic": "shine",
    "sparkle": "shine",
    "typing": "typing",
    "keyboard": "typing",
    "count": "count",
    "cash": "count",
    "money": "count",
    "coin": "count",
    "clock": "clock",
    "timer": "clock",
    "bounce": "bounce",
    "cinematic": "cinematic",
    "heartbeat": "cinematic",
    "open": "cinematic",
    "intro": "cinematic",
    "paper": "roll",
    "flip": "roll",
    "glitch": "glitch",
    "comedy_stop": "glitch",
    "scratch": "glitch",
    "crowd": "ambience",
    "laugh": "ambience",
    "wind": "ambience",
    "ambience": "ambience",
    "next": "word",
    "end": "end",
}

MOTION_FALLBACKS: Dict[str, List[str]] = {
    "whoosh": ["whoosh", "buildup", "word"],
    "impact": ["impact", "cinematic", "end", "word"],
    "buildup": ["buildup", "whoosh", "cinematic"],
    "mechanical": ["mechanical", "spark", "word"],
    "clock": ["clock", "count", "word"],
    "count": ["count", "word", "shine"],
    "cinematic": ["cinematic", "impact", "buildup"],
    "word": ["word", "end", "spark"],
    "shine": ["shine", "spark", "word"],
    "glitch": ["glitch", "mechanical", "word"],
    "roll": ["roll", "whoosh", "word"],
    "ambience": ["ambience", "whoosh", "cinematic"],
    "end": ["end", "word", "impact"],
}


def _win_flags() -> int:
    return getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0


def _find_tool(name: str) -> Optional[str]:
    inst_env = os.environ.get("EDITORLO_INSTALL_ROOT", "").strip()
    exe = f"{name}.exe" if sys.platform == "win32" else name
    cands = [_ENGINE_DIR.parent / "bin" / exe]
    if inst_env:
        cands.insert(0, Path(inst_env) / "bin" / exe)
    cands.extend([Path("/opt/homebrew/bin") / name, Path("/usr/local/bin") / name])
    for c in cands:
        if c.is_file():
            return str(c)
    return shutil.which(name) or shutil.which(exe)


def _norm_text(s: str) -> str:
    t = unicodedata.normalize("NFD", str(s or "").lower().replace("đ", "d"))
    return " ".join(re.findall(r"[a-z0-9]+", "".join(c for c in t if not unicodedata.combining(c))))


def _matches_pattern(text: str, pattern: str) -> bool:
    return bool(re.search(r"\b(?:" + pattern + r")\b", text))


def get_sfx_library_dir() -> Path:
    env_d = os.environ.get("EDITORLO_SFX_HOME", "").strip()
    if env_d:
        return Path(env_d).expanduser()
    try:
        from platform_compat import get_caedit_data_root
        return get_caedit_data_root() / "SFX_Library"
    except Exception:
        return Path.home() / "Documents" / "CAedit_Data" / "SFX_Library"


def get_sfx_packs_dir() -> Path:
    env_d = os.environ.get("EDITORLO_SFX_PACKS_DIR", "").strip()
    if env_d:
        return Path(env_d).expanduser()
    try:
        from platform_compat import get_caedit_data_root
        return get_caedit_data_root() / "SFX_Packs"
    except Exception:
        return Path.home() / "Documents" / "CAedit_Data" / "SFX_Packs"


def _catalog_path() -> Path:
    return get_sfx_library_dir() / "catalog.json"


def _read_catalog() -> Dict[str, Any]:
    cp = _catalog_path()
    if cp.is_file():
        try:
            d = json.loads(cp.read_text(encoding="utf-8"))
            if isinstance(d, dict):
                d.setdefault("version", 1)
                d.setdefault("items", {})
                d.setdefault("sources", {})
                return d
        except Exception:
            pass
    return {"version": 1, "items": {}, "sources": {}}


def _write_catalog(db: Dict[str, Any]) -> None:
    lib_dir = get_sfx_library_dir()
    lib_dir.mkdir(parents=True, exist_ok=True)
    cp = _catalog_path()
    tmp = lib_dir / f".catalog_{os.getpid()}.tmp"
    tmp.write_text(json.dumps(db, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, cp)


def _pcm_to_bytes(samples: array.array) -> bytes:
    b = array.array("h", samples)
    if sys.byteorder != "little":
        b.byteswap()
    return b.tobytes()


def measure_pcm_features(samples: array.array, sr: int = SAMPLE_RATE) -> Dict[str, Any]:
    n = len(samples)
    if n == 0:
        return {"peak": 0, "peak_ms": 0.0, "duration_ms": 0.0, "attack_ms": 0.0, "bursts": 0, "brightness": 0.0, "crest": 1.0}
    max_abs = 0
    peak_idx = 0
    sum_sq = 0.0
    zcr_cnt = 0
    prev = samples[0]
    for i, v in enumerate(samples):
        av = -v if v < 0 else v
        if av > max_abs:
            max_abs = av
            peak_idx = i
        sum_sq += v * v
        if i > 0 and ((v < 0) != (prev < 0)):
            zcr_cnt += 1
        prev = v
    rms = math.sqrt(sum_sq / n) if n else 1.0
    step = max(1, sr // 100)  # 10ms bins
    thresh = max_abs * 0.34
    bursts = 0
    last_b = -9
    for b_idx, pos in enumerate(range(0, n, step)):
        chunk = samples[pos : pos + step]
        if chunk and max(abs(x) for x in chunk) >= thresh:
            if b_idx - last_b >= 5:
                bursts += 1
            last_b = b_idx
    peak_ms = round((peak_idx / float(sr)) * 1000.0, 2)
    return {
        "peak": int(peak_idx),
        "peak_ms": peak_ms,
        "duration_ms": round((n / float(sr)) * 1000.0, 2),
        "attack_ms": peak_ms,
        "bursts": bursts,
        "brightness": round(zcr_cnt / float(n), 4),
        "crest": round(max_abs / max(rms, 1.0), 2),
    }


def classify_sfx_sample(label: str, feat: Dict[str, Any]) -> Tuple[str, str, str]:
    t = _norm_text(label)
    ms = float(feat.get("duration_ms") or 0.0)
    n = int(feat.get("bursts") or 0)
    if _matches_pattern(t, BLOCK_VOICE_MUSIC):
        return "unknown", "review", "Tên gợi ý có giọng nói hoặc nhạc nền"
    motion = next((k for k, pat in MOTION_PATTERNS.items() if _matches_pattern(t, pat)), None)
    if not motion:
        if ms < 240 and n <= 1:
            motion = "word"
        elif ms < 1500 and n <= 3:
            motion = "whoosh" if float(feat.get("brightness") or 0.0) > 0.06 else "buildup"
        elif n > 4:
            motion = "typing"
        return motion or "unknown", "review", "Suy đoán tự động từ dạng sóng (nên nghe kiểm tra)"
    if ms > 4500 or (motion == "word" and (ms > 420 or n > 2)) or (motion in ("whoosh", "buildup", "typing", "count") and ms < 70):
        return motion, "review", "Độ dài hoặc số nhịp cần kiểm tra"
    return motion, "ready", "Tên và đặc tính sóng âm phù hợp"


def _decode_and_split_audio(path: Path) -> List[Tuple[int, Optional[array.array]]]:
    """Decode any audio file via FFmpeg to 44.1kHz mono PCM16 and split on >=360ms silence (skipping >8s continuous tracks)."""
    # Fast native WAV path if ffmpeg unavailable and file is already 44.1kHz PCM16
    ffmpeg = _find_tool("ffmpeg")
    out_chunks: List[Tuple[int, Optional[array.array]]] = []

    if ffmpeg:
        cmd = [
            ffmpeg, "-nostdin", "-v", "error", "-protocol_whitelist", "file,pipe",
            "-i", str(path), "-map", "0:a:0", "-vn",
            "-ac", "1", "-ar", str(SAMPLE_RATE), "-f", "s16le", "-",
        ]
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=_win_flags())
        assert proc.stdout is not None
        buf = bytearray()
        pre: List[bytes] = []
        silent = 0
        pos = 0
        start: Optional[int] = None
        is_long = False
        block_bytes = (SAMPLE_RATE // 100) * 2  # 10ms = 441 samples * 2 bytes = 882B

        while True:
            b = proc.stdout.read(block_bytes)
            if b:
                a = array.array("h")
                a.frombytes(b[: (len(b) // 2) * 2])
                if sys.byteorder != "little":
                    a.byteswap()
                active = bool(a) and max(abs(x) for x in a) > 105
                if active and start is None:
                    start = max(0, pos - len(pre) * (SAMPLE_RATE // 100))
                    buf = bytearray(b"".join(pre))
                    pre = []
                if start is None:
                    pre = (pre + [b])[-3:]
                else:
                    if not is_long:
                        buf.extend(b)
                    if len(buf) > SAMPLE_RATE * 16:  # > 8 seconds continuous
                        is_long = True
                    silent = 0 if active else silent + 1
                pos += len(a)
            if start is not None and (not b or silent >= 36):
                if is_long:
                    out_chunks.append((start, None))
                else:
                    x = array.array("h")
                    x.frombytes(bytes(buf[: (len(buf) // 2) * 2]))
                    if sys.byteorder != "little":
                        x.byteswap()
                    if silent > 6:
                        trim_n = (silent - 6) * (SAMPLE_RATE // 100)
                        if trim_n < len(x):
                            x = x[:-trim_n]
                    if len(x) >= 440:
                        out_chunks.append((start, x))
                buf = bytearray()
                start = None
                silent = 0
                is_long = False
            if not b:
                break
        if proc.wait() != 0 and not out_chunks:
            raise ValueError("FFmpeg không giải mã được file âm thanh này.")
        return out_chunks

    # Fallback pure-Python WAV reader when FFmpeg isn't installed
    if path.suffix.lower() != ".wav":
        raise ValueError("Cần FFmpeg để nhập file không phải WAV.")
    with wave.open(str(path), "rb") as w:
        ch, sw, sr = w.getnchannels(), w.getsampwidth(), w.getframerate()
        if sw != 2:
            raise ValueError("Chỉ hỗ trợ WAV 16-bit khi thiếu FFmpeg.")
        raw = w.readframes(w.getnframes())
    a = array.array("h")
    a.frombytes(raw)
    if sys.byteorder != "little":
        a.byteswap()
    if ch == 2:
        a = array.array("h", ((l + r) // 2 for l, r in zip(a[::2], a[1::2])))
    if len(a) > sr * 8:
        return [(0, None)]
    # Simple silence split on 10ms bins
    step = max(1, sr // 100)
    chunks: List[Tuple[int, Optional[array.array]]] = []
    st_i: Optional[int] = None
    sil = 0
    for idx in range(0, len(a), step):
        seg = a[idx : idx + step]
        act = bool(seg) and max(abs(v) for v in seg) > 105
        if act and st_i is None:
            st_i = max(0, idx - step * 2)
        if st_i is not None:
            sil = 0 if act else sil + 1
            if sil >= 36 or idx + step >= len(a):
                end_i = max(st_i + 1, idx - max(0, sil - 6) * step)
                piece = a[st_i:end_i]
                if len(piece) >= 440:
                    chunks.append((st_i, piece))
                st_i = None
                sil = 0
    return chunks


def import_sfx_source(source_path: str) -> Dict[str, Any]:
    """Import a user folder or single audio file into the local Personal SFX Library."""
    root = Path(str(source_path or "").strip()).expanduser()
    if not root.exists():
        return {"ok": False, "error": f"Không tìm thấy đường dẫn: {root}"}
    root = root.resolve()
    lib_dir = get_sfx_library_dir().resolve()
    if root == lib_dir or lib_dir in root.parents:
        return {"ok": False, "error": "Hãy chọn thư mục nguồn nằm ngoài thư mục SFX_Library."}

    lib_dir.mkdir(parents=True, exist_ok=True)
    db = _read_catalog()
    summary: Dict[str, Any] = {
        "ok": True, "files": 0, "added": 0, "ready": 0, "review": 0,
        "duplicates": 0, "unchanged": 0, "long_skipped": 0, "errors": [],
    }

    paths = [root] if root.is_file() else sorted(root.rglob("*"))
    for p in paths:
        if not p.is_file() or p.is_symlink() or p.name.startswith("."):
            continue
        if p.suffix.lower() not in AUDIO_EXTS:
            continue
        summary["files"] += 1
        try:
            st = p.stat()
            stamp = [st.st_size, st.st_mtime_ns]
            src_key = str(p)
            old = db["sources"].get(src_key) or {}
            if old.get("stamp") == stamp and all((lib_dir / f"{k}.wav").is_file() for k in (old.get("ids") or [])):
                summary["unchanged"] += 1
                continue

            ids: List[str] = []
            for offset_samp, samples in _decode_and_split_audio(p):
                if samples is None:
                    summary["long_skipped"] += 1
                    continue
                pcm_bytes = _pcm_to_bytes(samples)
                key = "U" + hashlib.sha256(pcm_bytes).hexdigest()[:16]
                ids.append(key)
                target = lib_dir / f"{key}.wav"
                if key in db["items"] and target.is_file():
                    summary["duplicates"] += 1
                    continue
                feat = measure_pcm_features(samples, SAMPLE_RATE)
                label = p.stem
                if p != root and p.parent != root:
                    label += " " + p.parent.name
                motion, status, reason = classify_sfx_sample(label, feat)
                if p != root and _matches_pattern(_norm_text(str(p.relative_to(root))), BLOCK_VOICE_MUSIC):
                    status = "review"
                    reason = "Đường dẫn gợi ý có giọng nói hoặc nhạc nền"
                with wave.open(str(target), "wb") as w:
                    w.setparams((1, 2, SAMPLE_RATE, 0, "NONE", "not compressed"))
                    w.writeframes(pcm_bytes)
                db["items"][key] = {
                    **feat,
                    "id": key,
                    "name": p.stem,
                    "context": label,
                    "file": target.name,
                    "offset_sec": round(offset_samp / float(SAMPLE_RATE), 4),
                    "motion": motion,
                    "status": status,
                    "reason": reason,
                    "sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
                }
                summary["added"] += 1
                if status == "ready":
                    summary["ready"] += 1
                else:
                    summary["review"] += 1
            db["sources"][src_key] = {"stamp": stamp, "ids": ids}
        except Exception as exc:
            summary["errors"].append(f"{p.name}: {exc}")

    _write_catalog(db)
    summary["library_dir"] = str(lib_dir)
    return summary


def tag_personal_sfx(sfx_id: str, motion: str, status: str = "ready", context: str = "") -> Dict[str, Any]:
    db = _read_catalog()
    item = (db.get("items") or {}).get(sfx_id)
    if not item:
        return {"ok": False, "error": f"Không tìm thấy mã SFX '{sfx_id}'."}
    if status not in ("ready", "review", "off"):
        return {"ok": False, "error": "Trạng thái chỉ nhận ready / review / off."}
    item["motion"] = str(motion or item.get("motion") or "word").strip().lower()
    item["status"] = status
    item["reason"] = "Người dùng phân loại lại"
    if context.strip():
        item["context"] = context.strip()
    _write_catalog(db)
    return {"ok": True, "item": item}


# ---------------------------------------------------------------------------
# EXTERNAL .ZIP SFX PACK AUTO-DISCOVERY (ZERO-EXTRACT UNTIL NEEDED)
# ---------------------------------------------------------------------------
_PACK_CACHE_MEM: Optional[Dict[str, Any]] = None


def _read_wav_bytes_to_mono(buf: bytes) -> Tuple[array.array, int]:
    with wave.open(io.BytesIO(buf), "rb") as w:
        ch, sw, sr = w.getnchannels(), w.getsampwidth(), w.getframerate()
        if sw != 2:
            raise ValueError("Unsupported sample width")
        raw = w.readframes(w.getnframes())
    a = array.array("h")
    a.frombytes(raw)
    if sys.byteorder != "little":
        a.byteswap()
    if ch == 2:
        a = array.array("h", ((l + r) // 2 for l, r in zip(a[::2], a[1::2])))
    elif ch > 2:
        a = array.array("h", (a[i] for i in range(0, len(a), ch)))
    return a, sr


def discover_external_packs(force_reload: bool = False) -> Dict[str, Any]:
    """Scan Documents/CAedit_Data/SFX_Packs/*.zip (supports manifest packs, nested packs & generic WAV zips)."""
    global _PACK_CACHE_MEM
    if _PACK_CACHE_MEM is not None and not force_reload:
        return _PACK_CACHE_MEM

    packs_dir = get_sfx_packs_dir()
    packs_info: List[Dict[str, Any]] = []
    pack_items: Dict[str, Dict[str, Any]] = {}

    if packs_dir.is_dir():
        for zp in sorted(packs_dir.glob("*.zip")):
            try:
                _index_one_zip(zp, packs_info, pack_items)
            except Exception:
                continue

    _PACK_CACHE_MEM = {"packs": packs_info, "items": pack_items, "packs_dir": str(packs_dir)}
    return _PACK_CACHE_MEM


def _index_one_zip(
    zip_path: Path,
    packs_info: List[Dict[str, Any]],
    pack_items: Dict[str, Dict[str, Any]],
    nested_member: str = "",
    zip_bytes: Optional[bytes] = None,
) -> None:
    zf = zipfile.ZipFile(io.BytesIO(zip_bytes), "r") if zip_bytes is not None else zipfile.ZipFile(zip_path, "r")
    with zf:
        names = zf.namelist()
        pack_tag = f"{zip_path.stem}" + (f":{Path(nested_member).stem}" if nested_member else "")
        pack_hash = hashlib.md5(f"{zip_path.name}:{nested_member}:{zip_path.stat().st_size}".encode("utf-8")).hexdigest()[:10]
        added_here = 0

        # Case A: Structured manifest.json (e.g. Auto-SFX-AMANFX-01.zip)
        if "manifest.json" in names and zf.getinfo("manifest.json").file_size <= 250_000:
            man = json.loads(zf.read("manifest.json").decode("utf-8", errors="replace"))
            for s in man.get("sounds") or []:
                sid = f"P_{pack_hash}_{s.get('id')}"
                sr = int(s.get("rate") or SAMPLE_RATE)
                frames = int(s.get("frames") or 0)
                anchor = int(s.get("anchor") if s.get("anchor") is not None else (s.get("peak") or 0))
                raw_m = str(s.get("motion") or "whoosh").lower()
                motion = ALIAS_TO_MOTION.get(raw_m, raw_m)
                tags = [str(t) for t in (s.get("tags") or [])]
                pack_items[sid] = {
                    "id": sid,
                    "orig_id": str(s.get("id") or ""),
                    "name": str(s.get("name") or s.get("id") or sid),
                    "motion": motion,
                    "tags": tags,
                    "context": " ".join([str(s.get("name") or ""), str(s.get("use") or "")] + tags),
                    "peak": anchor,
                    "peak_ms": round((anchor / float(sr)) * 1000.0, 2),
                    "duration_ms": round((frames / float(sr)) * 1000.0, 2) if frames else 1000.0,
                    "sample_rate": sr,
                    "zip_path": str(zip_path),
                    "nested_member": nested_member,
                    "wav_member": str(s.get("file") or ""),
                    "pack_hash": pack_hash,
                    "pack_name": str(man.get("pack") or pack_tag),
                }
                added_here += 1

        # Case B: Nested catalog.json (e.g. Auto-SFX-60.zip containing assets/catalog.json + extensions/*.zip)
        cat_members = [n for n in names if n.endswith("assets/catalog.json")]
        for cm in cat_members:
            cat_prefix = cm[: -len("catalog.json")]
            cat = json.loads(zf.read(cm).decode("utf-8", errors="replace"))
            sr = int(cat.get("sample_rate") or SAMPLE_RATE)
            for k, s in (cat.get("sounds") or {}).items():
                wav_m = cat_prefix + str(s.get("file") or "")
                if wav_m not in names:
                    continue
                sid = f"P_{pack_hash}_{k}"
                raw_m = str(s.get("motion") or "word").lower()
                motion = ALIAS_TO_MOTION.get(raw_m, raw_m)
                peak = int(s.get("peak") or 0)
                beats = s.get("beats_ms") or []
                peak_ms = float(beats[0]) if beats else round((peak / float(sr)) * 1000.0, 2)
                pack_items[sid] = {
                    "id": sid,
                    "orig_id": k,
                    "name": str(s.get("name") or k),
                    "motion": motion,
                    "tags": [str(s.get("example") or ""), raw_m],
                    "context": f"{s.get('name', '')} {s.get('example', '')} {raw_m}",
                    "peak": peak,
                    "peak_ms": peak_ms,
                    "duration_ms": float(s.get("duration_ms") or 500.0),
                    "sample_rate": sr,
                    "zip_path": str(zip_path),
                    "nested_member": nested_member,
                    "wav_member": wav_m,
                    "pack_hash": pack_hash,
                    "pack_name": pack_tag,
                }
                added_here += 1
        # Also recursively inspect nested extension zips inside e.g. Auto-SFX-60.zip (1 level only!)
        if not nested_member:
            for nm in names:
                if nm.lower().endswith(".zip") and "extension" in nm.lower():
                    try:
                        _index_one_zip(zip_path, packs_info, pack_items, nested_member=nm, zip_bytes=zf.read(nm))
                    except Exception:
                        continue

        # Case C: Generic ZIP of WAV files (no manifest.json / catalog.json)
        if added_here == 0 and not cat_members:
            for nm in names:
                if not nm.lower().endswith(".wav") or "__MACOSX" in nm or Path(nm).name.startswith("."):
                    continue
                if zf.getinfo(nm).file_size > 2_500_000:
                    continue
                try:
                    samples, sr = _read_wav_bytes_to_mono(zf.read(nm))
                    feat = measure_pcm_features(samples, sr)
                    motion, _st, _rs = classify_sfx_sample(Path(nm).stem, feat)
                    sid = f"P_{pack_hash}_{hashlib.md5(nm.encode('utf-8')).hexdigest()[:8]}"
                    pack_items[sid] = {
                        "id": sid,
                        "orig_id": Path(nm).stem,
                        "name": Path(nm).stem,
                        "motion": motion if motion != "unknown" else "word",
                        "tags": [Path(nm).parent.name],
                        "context": f"{Path(nm).stem} {Path(nm).parent.name}",
                        "peak": feat["peak"],
                        "peak_ms": feat["peak_ms"],
                        "duration_ms": feat["duration_ms"],
                        "sample_rate": sr,
                        "zip_path": str(zip_path),
                        "nested_member": nested_member,
                        "wav_member": nm,
                        "pack_hash": pack_hash,
                        "pack_name": pack_tag,
                    }
                    added_here += 1
                except Exception:
                    continue

        if added_here > 0:
            packs_info.append({"name": pack_tag, "file": zip_path.name, "count": added_here})


def _materialize_pack_wav(item: Dict[str, Any]) -> Optional[Path]:
    """Lazily extract a single mono 44.1kHz WAV from an external zip pack into SFX_Library/.pack_cache/."""
    cache_dir = get_sfx_library_dir() / ".pack_cache" / str(item.get("pack_hash") or "ext")
    safe_id = re.sub(r"[^A-Za-z0-9_.\-]+", "_", str(item.get("orig_id") or item.get("id") or "sfx"))
    out_wav = cache_dir / f"{safe_id}.wav"
    if out_wav.is_file() and out_wav.stat().st_size > 100:
        return out_wav
    try:
        zp = Path(str(item["zip_path"]))
        if not zp.is_file():
            return None
        with zipfile.ZipFile(zp, "r") as zf:
            if item.get("nested_member"):
                raw_nested = zf.read(str(item["nested_member"]))
                with zipfile.ZipFile(io.BytesIO(raw_nested), "r") as nzf:
                    wav_bytes = nzf.read(str(item["wav_member"]))
            else:
                wav_bytes = zf.read(str(item["wav_member"]))
        samples, sr = _read_wav_bytes_to_mono(wav_bytes)
        cache_dir.mkdir(parents=True, exist_ok=True)
        with wave.open(str(out_wav), "wb") as w:
            w.setparams((1, 2, sr, 0, "NONE", "not compressed"))
            w.writeframes(_pcm_to_bytes(samples))
        return out_wav
    except Exception:
        return None


# ---------------------------------------------------------------------------
# SMART CONTEXTUAL SELECTION + PEAK-ALIGNED ANCHOR RESOLVER
# ---------------------------------------------------------------------------
def resolve_sfx_for_event(
    event: Dict[str, Any],
    used_counts: Optional[Dict[str, int]] = None,
    timeline_duration_ms: int = 600000,
    prefer_peak_align: bool = True,
) -> Optional[Dict[str, Any]]:
    """
    Resolve an SFX event to a real local WAV file from:
      1. Explicit `id`
      2. Personal SFX Library (`ready` items)
      3. External `.zip` SFX Packs in `Documents/CAedit_Data/SFX_Packs/`
    Returns None if user has no personal SFX or external packs -> caller falls back cleanly to built-in/CapCut SFX!
    """
    if used_counts is None:
        used_counts = {}
    if event.get("skip"):
        return None

    raw_alias = str(event.get("motion") or event.get("sfx_type") or event.get("name") or "").strip().lower()
    if raw_alias in ("", "none", "off", "static", "hold"):
        return None

    # Determine target timestamp (ms)
    raw_t = event.get("start_ms")
    if raw_t is None:
        raw_t = event.get("timeline_start_ms")
    if raw_t is None:
        raw_t = event.get("time_ms")
    if raw_t is None and event.get("t") is not None:
        raw_t = int(round(float(event["t"]) * 1000.0))
    target_ms = max(0, int(raw_t or 0))
    end_ms = int(event["end_ms"]) if event.get("end_ms") is not None else (
        int(round(float(event["end"]) * 1000.0)) if event.get("end") is not None else None
    )
    tail_avail_ms = (end_ms - target_ms) if (end_ms is not None and end_ms > target_ms) else max(250, timeline_duration_ms - target_ms)

    motion = ALIAS_TO_MOTION.get(raw_alias, raw_alias)
    ctx_str = _norm_text(f"{raw_alias} {event.get('context', '')} {event.get('text', '')}")
    ctx_tokens = set(ctx_str.split())

    # Smart context refinements (camera shutter -> mechanical, timer -> clock)
    if motion in ("spark", "word") and any(w in ctx_tokens for w in ("camera", "shutter", "anh", "chup", "trap")):
        motion = "mechanical"
    if motion == "count" and any(w in ctx_tokens for w in ("clock", "timer", "dong", "ho", "nguoc")):
        motion = "clock"

    db = _read_catalog()
    lib_dir = get_sfx_library_dir()
    personal_ready: Dict[str, Dict[str, Any]] = {
        k: v for k, v in (db.get("items") or {}).items()
        if v.get("status") == "ready" and (lib_dir / str(v.get("file") or "")).is_file()
    }
    ext_pack = discover_external_packs()
    ext_items: Dict[str, Dict[str, Any]] = ext_pack.get("items") or {}

    def _score_pool(pool: Dict[str, Dict[str, Any]], wanted_motion: str, source_tag: str) -> Optional[Tuple[float, str, Dict[str, Any]]]:
        best: Optional[Tuple[float, str, Dict[str, Any]]] = None
        for k, m in pool.items():
            if str(m.get("motion") or "") != wanted_motion:
                continue
            dur_ms = float(m.get("duration_ms") or 500.0)
            peak_ms = float(m.get("peak_ms") or 0.0)
            if prefer_peak_align and peak_ms > target_ms + 45.0:
                continue
            if wanted_motion == "word" and dur_ms > 450.0:
                continue
            item_tokens = set(_norm_text(f"{m.get('name', '')} {m.get('context', '')} {' '.join(m.get('tags') or [])}").split())
            overlap = len(ctx_tokens & item_tokens)
            score = 3.0 * overlap - min(2.4, used_counts.get(k, 0) * 0.55)
            # Prefer exact alias name match
            if raw_alias and raw_alias in item_tokens:
                score += 4.0
            # Penalize clips way longer than available tail
            tail_ms = max(10.0, dur_ms - peak_ms)
            if end_ms is not None and tail_ms > tail_avail_ms * 1.45 + 60.0:
                score -= abs(tail_ms - tail_avail_ms) / max(100.0, float(tail_avail_ms)) * 2.0
            if best is None or score > best[0]:
                best = (score, k, m)
        return best

    chosen_key: Optional[str] = None
    chosen_item: Optional[Dict[str, Any]] = None
    chosen_source = ""

    # 1. Explicit ID
    req_id = str(event.get("id") or "").strip()
    if req_id:
        if req_id in personal_ready:
            chosen_key, chosen_item, chosen_source = req_id, personal_ready[req_id], "personal"
        else:
            for k, m in ext_items.items():
                if k == req_id or m.get("orig_id") == req_id:
                    chosen_key, chosen_item, chosen_source = k, m, str(m.get("pack_name") or "pack")
                    break

    # 2. Personal ready library -> 3. External packs (using fallback chain)
    if chosen_item is None:
        chain = MOTION_FALLBACKS.get(motion, [motion, "word"])
        for cand_m in chain:
            hit = _score_pool(personal_ready, cand_m, "personal")
            if hit:
                _, chosen_key, chosen_item = hit
                chosen_source = "personal"
                break
        if chosen_item is None:
            for cand_m in chain:
                hit = _score_pool(ext_items, cand_m, "pack")
                if hit:
                    _, chosen_key, chosen_item = hit
                    chosen_source = str(chosen_item.get("pack_name") or "pack")
                    break

    # 3. Automatic zero-dependency Procedural SFX fallback so Desktop NEVER outputs 0 SFX!
    if chosen_item is None or chosen_key is None:
        try:
            from procedural_sfx import get_procedural_sfx_path, resolve_procedural_kind
            p_kind = resolve_procedural_kind(raw_alias or motion)
            wav_path = get_procedural_sfx_path(p_kind)
            if wav_path and wav_path.is_file():
                chosen_key = f"proc_{p_kind}"
                chosen_source = "procedural"
                # Quick duration / peak lookup for procedural WAV
                with wave.open(str(wav_path), "rb") as wf:
                    p_sr = wf.getframerate() or 48000
                    p_n = wf.getnframes()
                chosen_item = {
                    "name": f"Procedural {p_kind}",
                    "duration_ms": int(round((p_n / float(p_sr)) * 1000.0)),
                    "peak_ms": 180.0 if p_kind == "whoosh" else (850.0 if p_kind == "riser" else 20.0),
                }
            else:
                return None
        except Exception:
            return None
    else:
        # Resolve concrete local WAV path
        if chosen_source == "personal":
            wav_path = lib_dir / str(chosen_item["file"])
        else:
            wav_path = _materialize_pack_wav(chosen_item)

    if not wav_path or not wav_path.is_file():
        return None

    used_counts[chosen_key] = used_counts.get(chosen_key, 0) + 1
    peak_ms = float(chosen_item.get("peak_ms") or 0.0)
    dur_ms = int(round(float(chosen_item.get("duration_ms") or 500.0)))

    # Peak-Aligned Anchor calculation!
    if prefer_peak_align:
        lead_cap_ms = float(event.get("lead_ms")) if event.get("lead_ms") is not None else min(peak_ms, 850.0)
        eff_lead_ms = min(peak_ms, max(0.0, lead_cap_ms))
        aligned_start_ms = max(0, int(round(target_ms - eff_lead_ms)))
        trim_in_ms = max(0, int(round(peak_ms - (target_ms - aligned_start_ms))))
    else:
        aligned_start_ms = target_ms
        trim_in_ms = 0

    eff_dur_ms = max(80, dur_ms - trim_in_ms)
    # Auto-trim long one-shot ring-out tails (<= peak + 1.6s) unless bed/low ambience
    level_name = str(event.get("level") or ("hit" if event.get("strong") else ("soft" if motion == "word" else "accent"))).lower()
    if level_name in ("hit", "accent", "soft"):
        cue_off_ms = max(0, int(round(peak_ms - trim_in_ms))) if prefer_peak_align else 0
        eff_dur_ms = min(eff_dur_ms, cue_off_ms + MAX_ONESHOT_TAIL_MS)
    if end_ms is not None and aligned_start_ms + eff_dur_ms > end_ms:
        eff_dur_ms = max(80, end_ms - aligned_start_ms)

    # VO-relative auto-leveling (capped at PEAK_CEIL_DB = -4.0 dBFS!)
    vo_ref_db = float(event.get("vo_med_db") if event.get("vo_med_db") is not None else -14.0)
    if event.get("db") is not None:
        db_val = min(PEAK_CEIL_DB, float(event["db"]))
    elif level_name in VO_LEVEL_OFFSETS:
        db_val = min(PEAK_CEIL_DB, max(-24.0, vo_ref_db + VO_LEVEL_OFFSETS[level_name]))
    else:
        default_db = -7.0 if event.get("strong") else (-10.0 if motion == "word" else -12.0)
        db_val = min(PEAK_CEIL_DB, default_db)
    vol_linear = float(event.get("volume")) if event.get("volume") is not None else round(min(0.85, max(0.06, 10.0 ** (db_val / 20.0))), 3)

    return {
        "id": chosen_key,
        "name": str(chosen_item.get("name") or wav_path.stem),
        "source": chosen_source,
        "motion": motion,
        "level": level_name,
        "file_path": str(wav_path.resolve()),
        "target_ms": target_ms,
        "peak_ms": round(peak_ms, 1),
        "aligned_start_ms": aligned_start_ms,
        "trim_in_ms": trim_in_ms,
        "duration_ms": eff_dur_ms,
        "db": round(db_val, 2),
        "volume": vol_linear,
    }


def _resample_mono_pcm(samples: array.array, src_sr: int, dst_sr: int) -> array.array:
    """Fast linear resampler so 48kHz procedural WAVs mix cleanly at 44.1kHz SAMPLE_RATE."""
    if src_sr == dst_sr or not samples or src_sr <= 0:
        return samples
    ratio = src_sr / float(dst_sr)
    out_len = max(1, int(round(len(samples) / ratio)))
    n = len(samples)
    out = array.array("h")
    for i in range(out_len):
        pos = i * ratio
        idx = int(pos)
        frac = pos - idx
        s0 = samples[idx] if idx < n else samples[-1]
        s1 = samples[idx + 1] if (idx + 1) < n else s0
        out.append(max(-32767, min(32767, int(round(s0 + (s1 - s0) * frac)))))
    return out


# ---------------------------------------------------------------------------
# PURE-PYTHON SAMPLE-ALIGNED SFX STEM MIXER (WITH FADES & TANH SOFT LIMITER)
# ---------------------------------------------------------------------------
def mix_plan_sfx_to_wav(
    sfx_events: List[Dict[str, Any]],
    total_duration_ms: int,
    out_wav_path: Path,
    prefer_peak_align: bool = True,
    vo_med_db: float = -14.0,
) -> Dict[str, Any]:
    """Mix resolved SFX events (library/pack/procedural fallback) into a clean 44.1kHz PCM16 WAV stem."""
    if not sfx_events or total_duration_ms <= 0:
        return {"ok": False, "placed": 0, "reason": "no_events"}

    used: Dict[str, int] = {}
    cues: List[Tuple[int, array.array, float, Dict[str, Any]]] = []
    wav_cache: Dict[str, Tuple[array.array, int]] = {}

    for ev in sfx_events:
        ev_in = dict(ev) if isinstance(ev, dict) else {}
        if ev_in.get("vo_med_db") is None:
            ev_in["vo_med_db"] = vo_med_db
        resolved = resolve_sfx_for_event(ev_in, used_counts=used, timeline_duration_ms=total_duration_ms, prefer_peak_align=prefer_peak_align)
        if not resolved:
            continue
        fp = resolved["file_path"]
        if fp not in wav_cache:
            try:
                raw_s, raw_sr = _read_wav_bytes_to_mono(Path(fp).read_bytes())
                if raw_sr != SAMPLE_RATE and raw_s:
                    raw_s = _resample_mono_pcm(raw_s, raw_sr, SAMPLE_RATE)
                    raw_sr = SAMPLE_RATE
                wav_cache[fp] = (raw_s, raw_sr)
            except Exception:
                continue
        samples, sr = wav_cache[fp]
        if sr != SAMPLE_RATE or not samples:
            continue
        a_idx = max(0, int(round((resolved["trim_in_ms"] / 1000.0) * SAMPLE_RATE)))
        b_idx = min(len(samples), a_idx + int(round((resolved["duration_ms"] / 1000.0) * SAMPLE_RATE)))
        if b_idx <= a_idx + 10:
            continue
        part = samples[a_idx:b_idx]
        part_peak = max((abs(v) for v in part), default=1) / 32768.0
        # Enforce -4.0 dBFS peak ceiling per SFX clip
        target_lin = min(10.0 ** (PEAK_CEIL_DB / 20.0), 10.0 ** (resolved["db"] / 20.0))
        gain = target_lin * 0.85 / max(0.10, part_peak)
        start_samp = max(0, int(round((resolved["aligned_start_ms"] / 1000.0) * SAMPLE_RATE)))
        cues.append((start_samp, part, gain, resolved))

    if not cues:
        return {"ok": False, "placed": 0, "reason": "no_local_sfx_library_or_packs"}

    cues.sort(key=lambda c: c[0])
    total_samples = max(1, int(round((total_duration_ms / 1000.0) * SAMPLE_RATE)))
    out_wav_path.parent.mkdir(parents=True, exist_ok=True)

    idx = 0
    active: List[Tuple[int, array.array, float, Dict[str, Any]]] = []
    with wave.open(str(out_wav_path), "wb") as w:
        w.setparams((1, 2, SAMPLE_RATE, 0, "NONE", "not compressed"))
        for base in range(0, total_samples, SAMPLE_RATE):
            size = min(SAMPLE_RATE, total_samples - base)
            buf = [0.0] * size
            while idx < len(cues) and cues[idx][0] < base + size:
                active.append(cues[idx])
                idx += 1
            active = [v for v in active if v[0] + len(v[1]) > base]
            for off_s, part, gain, _meta in active:
                rel = off_s - base
                j0 = max(0, -rel)
                j1 = min(len(part), size - rel)
                plen = len(part)
                for j in range(j0, j1):
                    fade = min(1.0, j / 28.0, (plen - 1 - j) / 135.0)
                    buf[rel + j] += part[j] * fade * gain
            # Smooth tanh soft limiter prevents digital clipping when overlapping SFX stack
            peak_v = max((abs(v) for v in buf), default=0.0)
            if peak_v > 29200.0:
                buf = [
                    math.copysign(29200.0 + 2400.0 * math.tanh((abs(v) - 29200.0) / 2400.0), v) if abs(v) > 29200.0 else v
                    for v in buf
                ]
            pcm = array.array("h", (max(-32767, min(32767, int(round(v)))) for v in buf))
            if sys.byteorder != "little":
                pcm.byteswap()
            w.writeframesraw(pcm.tobytes())

    placements_p = out_wav_path.with_name("sfx_placements.json")
    placements_p.write_text(
        json.dumps({"sample_rate": SAMPLE_RATE, "duration_ms": total_duration_ms, "placements": [c[3] for c in cues]}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return {"ok": True, "placed": len(cues), "wav_path": str(out_wav_path), "placements_path": str(placements_p)}


def get_sfx_library_summary(force_reload: bool = False) -> Dict[str, Any]:
    db = _read_catalog()
    items = db.get("items") or {}
    ready_c = sum(1 for v in items.values() if v.get("status") == "ready")
    review_c = sum(1 for v in items.values() if v.get("status") == "review")
    off_c = sum(1 for v in items.values() if v.get("status") == "off")

    ext = discover_external_packs(force_reload=force_reload)
    packs = ext.get("packs") or []
    ext_total = len(ext.get("items") or {})

    lib_dir = get_sfx_library_dir()
    packs_dir = get_sfx_packs_dir()
    lib_dir.mkdir(parents=True, exist_ok=True)
    packs_dir.mkdir(parents=True, exist_ok=True)

    return {
        "ok": True,
        "personal_total": len(items),
        "personal_ready": ready_c,
        "personal_review": review_c,
        "personal_off": off_c,
        "packs_count": len(packs),
        "packs_sounds": ext_total,
        "packs": packs,
        "library_dir": str(lib_dir),
        "packs_dir": str(packs_dir),
    }
