#!/usr/bin/env python3
"""
pro_tools.py - Additive Pro Workflow Suite for Editor Lo v2.5 (Windows & macOS).

Contains 7+1 standalone, non-destructive tools:
  1. clean_audio_file_lufs()         -> Voice cleanup (highpass 80Hz + compressor + YouTube -14 LUFS)
  2. build_beat_sync_plan()          -> Beat-Sync Auto Cut snapping clean B-Roll to music beats
  3. format_whisper_dict_prompt()    -> Persistent custom Vietnamese/brand dictionary formatter
  4. learn_from_capcut_draft()       -> Diff-based & standalone learning from manually edited CapCut drafts
  5. extract_highlights_16_to_916()  -> Split long 16:9 plan into 2-3 vertical 9:16 highlight plans
  6. generate_youtube_package()      -> Chapters (00:00), titles, description & hashtags from final timeline
  7. sync_multicam_audio()           -> FFT envelope cross-correlation sync for 2 cameras / external mic
  8. export_premiere_xml()           -> xmeml v4 export for DaVinci Resolve / Premiere Pro
"""

from __future__ import annotations

import json
import os
import re
import shutil
import statistics
import subprocess
import sys
import urllib.parse
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from xml.sax.saxutils import escape as xml_escape

_ENGINE_DIR = Path(__file__).resolve().parent
if str(_ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(_ENGINE_DIR))

try:
    import numpy as np  # type: ignore
except ImportError:
    np = None  # type: ignore


def _win_flags() -> int:
    return getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0


def _find_tool(name: str) -> Optional[str]:
    app_root = _ENGINE_DIR.parent
    exe = f"{name}.exe" if sys.platform == "win32" else name
    for cand in (app_root / "bin" / exe, Path("/opt/homebrew/bin") / name, Path("/usr/local/bin") / name):
        if cand.is_file():
            return str(cand)
    return shutil.which(name) or shutil.which(exe)


def _fmt_mmss(ms: int) -> str:
    sec = max(0, int(round(ms / 1000.0)))
    h = sec // 3600
    m = (sec % 3600) // 60
    s = sec % 60
    return f"{h}:{m:02d}:{s:02d}" if h > 0 else f"{m:02d}:{s:02d}"


def _probe_duration_ms(media_path: Path) -> int:
    ffprobe = _find_tool("ffprobe")
    if not ffprobe:
        return 0
    try:
        out = subprocess.check_output(
            [
                ffprobe, "-v", "error", "-show_entries", "format=duration",
                "-of", "default=noprint_wrappers=1:nokey=1", str(media_path),
            ],
            text=True,
            stderr=subprocess.DEVNULL,
            timeout=15,
            creationflags=_win_flags(),
        )
        return max(0, int(round(float(out.strip() or 0.0) * 1000.0)))
    except Exception:
        return 0


def clean_audio_file_lufs(
    input_path: str,
    output_path: Optional[str] = None,
    target_lufs: float = -14.0,
    highpass_hz: int = 80,
) -> Dict[str, Any]:
    src = Path(str(input_path or "").strip())
    if not src.is_file():
        return {"ok": False, "error": f"Không tìm thấy file: {src}"}
    ffmpeg = _find_tool("ffmpeg")
    if not ffmpeg:
        return {"ok": False, "error": "Chưa tìm thấy FFmpeg trên máy."}

    is_video = src.suffix.lower() in {".mp4", ".mov", ".m4v", ".mkv", ".avi", ".webm", ".mts"}
    if output_path:
        out_p = Path(output_path)
    else:
        ext = ".mp4" if is_video else ".wav"
        out_p = src.with_name(f"{src.stem}_Clean_14LUFS{ext}")
    out_p.parent.mkdir(parents=True, exist_ok=True)

    lr_note = ""
    lr_prefix = ""
    try:
        from editorial_judge import detect_lr_channel_mismatch
        lr_res = detect_lr_channel_mismatch(str(src), probe_sec=18.0)
        if lr_res.get("fix_filter"):
            lr_prefix = str(lr_res["fix_filter"]) + ","
            lr_note = str(lr_res.get("note") or "")
    except Exception:
        pass
    # v3.3: 5-step Broadcast Voice Polish (Highpass 80Hz -> FFT Denoise -> EQ 180Hz/3.2kHz -> Compressor -> 2-pass -14 LUFS)
    measured = None
    try:
        from editorial_qc import build_broadcast_voice_filter
        pre_chain = build_broadcast_voice_filter(
            denoise=True, highpass_hz=int(highpass_hz), target_lufs=float(target_lufs), measured=None, lr_prefix=lr_prefix
        ) + ":print_format=json"
        probe_res = subprocess.run(
            [ffmpeg, "-hide_banner", "-nostats", "-i", str(src), "-vn", "-af", pre_chain, "-f", "null", "-"],
            capture_output=True, text=True, check=False, creationflags=_win_flags(),
        )
        m_json = re.search(r"\{\s*\"input_i\"[\s\S]*?\}", probe_res.stderr or "")
        if m_json:
            measured = json.loads(m_json.group(0))
        af = build_broadcast_voice_filter(
            denoise=True, highpass_hz=int(highpass_hz), target_lufs=float(target_lufs), measured=measured, lr_prefix=lr_prefix
        )
    except Exception:
        af = (
            lr_prefix
            + f"highpass=f={int(highpass_hz)},"
            "afftdn=nf=-25:tn=1,"
            "equalizer=f=180:t=q:w=1.2:g=1.5,"
            "equalizer=f=3200:t=q:w=1.4:g=2.0,"
            "acompressor=threshold=-20dB:ratio=2.5:attack=10:release=120:makeup=1,"
            f"loudnorm=I={float(target_lufs):.1f}:TP=-1.5:LRA=11"
        )
    if is_video:
        cmd = [
            ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
            "-i", str(src), "-c:v", "copy", "-af", af,
            "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "192k",
            "-movflags", "+faststart", str(out_p),
        ]
    else:
        cmd = [
            ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
            "-i", str(src), "-af", af, "-ar", "48000", "-ac", "2", str(out_p),
        ]
    try:
        subprocess.run(cmd, check=True, creationflags=_win_flags())
        return {
            "ok": True,
            "output_path": str(out_p),
            "target_lufs": target_lufs,
            "lr_fix_note": lr_note,
            "two_pass": bool(measured),
            "chain": "5-Step Broadcast Polish (80Hz + FFT Denoise + EQ + Compressor + 2-pass -14 LUFS)",
        }
    except Exception as exc:
        return {"ok": False, "error": f"Lỗi lọc âm thanh: {exc}"}


def build_beat_sync_plan(
    footage_folder: str,
    bgm_path: str,
    mode: str = "recap",
    aspect_ratio: str = "9:16",
    beats_per_cut: int = 2,
    max_duration_sec: float = 45.0,
    theme_pack_id: str = "auto",
) -> Dict[str, Any]:
    src_dir = Path(str(footage_folder or "").strip())
    bgm = Path(str(bgm_path or "").strip())
    if not src_dir.is_dir():
        return {"ok": False, "error": "Chưa chọn thư mục footage hợp lệ."}
    if not bgm.is_file():
        return {"ok": False, "error": "Chưa chọn file nhạc nền (MP3/WAV/M4A) hợp lệ."}

    from audio_vad import extract_beat_grid

    bgm_dur_ms = _probe_duration_ms(bgm) or int(max_duration_sec * 1000)
    grid = extract_beat_grid(str(bgm), bgm_dur_ms)
    raw_beats: List[int] = [int(b) for b in (grid.get("beat_grid_ms") or [])]
    bpm = float(grid.get("bpm") or 120.0)
    source_tag = str(grid.get("source") or "numpy")

    bpc = max(1, min(8, int(beats_per_cut or 2)))
    max_ms = int(max(5.0, float(max_duration_sec or 45.0)) * 1000)

    if len(raw_beats) >= 2:
        cut_points = raw_beats[::bpc]
    else:
        step = int(round((60000.0 / max(70.0, bpm)) * bpc))
        cut_points = list(range(0, max_ms + step, step))
    if not cut_points or cut_points[0] > 350:
        cut_points = [0] + cut_points
    cut_points = [t for t in cut_points if t <= max_ms]
    if len(cut_points) < 2:
        step = int(round((60000.0 / max(70.0, bpm)) * bpc))
        cut_points = list(range(0, max_ms, max(600, step)))

    vid_exts = {".mp4", ".mov", ".m4v", ".mkv", ".avi", ".mts"}
    analysis_map: Dict[str, Dict[str, Any]] = {}
    cache_dir = src_dir / "Analysis_Cache"
    for cand in sorted(cache_dir.glob("analysis_*.json")) if cache_dir.is_dir() else []:
        try:
            adata = json.loads(cand.read_text(encoding="utf-8"))
            for cl in adata.get("clips") or []:
                meta = cl.get("metadata") or {}
                fp_s = str(cl.get("file_path") or meta.get("path") or "")
                if fp_s:
                    analysis_map[fp_s] = cl
                    analysis_map[Path(fp_s).name.lower()] = cl
        except Exception:
            continue

    from smart_workflow import load_broll_selection
    _bsel = load_broll_selection(str(src_dir))
    _pin_set = {x.lower() for x in _bsel.get("pinned") or []}
    _exc_set = {x.lower() for x in _bsel.get("excluded") or []}

    clips = sorted(
        [
            p for p in src_dir.iterdir()
            if p.is_file() and not p.name.startswith(".") and p.suffix.lower() in vid_exts
            and p.name.lower() not in _exc_set and str(p).lower() not in _exc_set
        ],
        key=lambda x: x.name.lower(),
    )
    if not clips:
        return {"ok": False, "error": "Thư mục footage không có file video nào (hoặc bạn đã loại hết trong B-Roll Picker)."}

    def _clip_rank(p: Path) -> Tuple[int, int, float, str]:
        is_pin = 0 if (p.name.lower() in _pin_set or str(p).lower() in _pin_set) else 1
        cl = analysis_map.get(str(p)) or analysis_map.get(p.name.lower()) or {}
        us = cl.get("usable_segment") or {}
        q = float(us.get("visual_quality_score") or 65.0)
        rec = str(us.get("recommended_use") or "USABLE")
        r_ord = 0 if rec == "TOP_PICK" else (1 if rec == "USABLE" else 2)
        return (is_pin, r_ord, -q, p.name.lower())

    clips.sort(key=_clip_rank)

    win_cursor: Dict[str, int] = {}
    video_segments: List[Dict[str, Any]] = []
    timeline_ms = 0

    for idx in range(len(cut_points) - 1):
        seg_dur = max(550, cut_points[idx + 1] - cut_points[idx])
        if timeline_ms + seg_dur > max_ms and timeline_ms >= 4000:
            break
        clip_p = clips[idx % len(clips)]
        cl = analysis_map.get(str(clip_p)) or analysis_map.get(clip_p.name.lower()) or {}
        meta = cl.get("metadata") or {}
        full_ms = int(meta.get("duration_ms") or 0) or _probe_duration_ms(clip_p) or 5000
        us = cl.get("usable_segment") or {}
        clean_wins = us.get("clean_windows_ms") or []
        bw = us.get("best_window_ms") or {}
        if not clean_wins and isinstance(bw, dict) and int(bw.get("out_ms", 0)) > int(bw.get("in_ms", 0)):
            clean_wins = [bw]

        if clean_wins:
            wi = win_cursor.get(str(clip_p), 0) % len(clean_wins)
            win_cursor[str(clip_p)] = wi + 1
            chosen = clean_wins[wi]
            in_ms = max(0, int(chosen.get("in_ms", 0)))
        else:
            in_ms = 500 if full_ms >= seg_dur + 1200 else 0

        if in_ms + seg_dur > full_ms:
            in_ms = max(0, full_ms - seg_dur)
        out_ms = min(full_ms, in_ms + seg_dur)
        if out_ms - in_ms < 350:
            continue
        actual_dur = out_ms - in_ms
        trans = "mix" if (idx > 0 and idx % 2 == 0) else ("pull_in" if (idx > 0 and idx % 4 == 1) else None)
        video_segments.append({
            "file_path": str(clip_p.resolve()),
            "track": "a_roll",
            "in_ms": int(in_ms),
            "out_ms": int(out_ms),
            "timeline_start_ms": int(timeline_ms),
            "speed": 1.0,
            "scale": 1.05 if idx % 2 == 1 else 1.0,
            "motion_feel": "slow_push_in" if actual_dur >= 1500 else None,
            "mute": True,
            "is_asmr": False,
            "volume": 0.0,
            "transition": trans,
            "pre_lut_id": None,
        })
        timeline_ms += actual_dur

    if not video_segments:
        return {"ok": False, "error": "Không dựng được đoạn cắt Beat-Sync nào."}

    safe_name = re.sub(r"[^A-Za-z0-9_\-]+", "_", src_dir.name).strip("_") or "BeatSync"
    plan = {
        "project_name": f"{safe_name}_BeatSync_{int(round(bpm))}BPM",
        "project_aspect_ratio": aspect_ratio if aspect_ratio in ("9:16", "16:9", "1:1") else "9:16",
        "theme_pack_id": mode if theme_pack_id in ("auto", "none") else theme_pack_id,
        "mode": mode,
        "timeline": {
            "video_segments": video_segments,
            "audio_segments": [{
                "file_path": str(bgm.resolve()),
                "in_ms": 0,
                "out_ms": min(bgm_dur_ms, timeline_ms),
                "timeline_start_ms": 0,
                "volume": 0.85,
                "track": "bgm",
            }],
            "sfx_events": [],
            "text_segments": [],
        },
    }
    if cache_dir.parent.is_dir():
        cache_dir.mkdir(parents=True, exist_ok=True)
        (cache_dir / "director_plan_beatsync.json").write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")

    return {
        "ok": True,
        "bpm": round(bpm, 1),
        "detector": source_tag,
        "cut_count": len(video_segments),
        "duration_sec": round(timeline_ms / 1000.0, 1),
        "plan": plan,
        "plan_json": json.dumps(plan, ensure_ascii=False, indent=2),
    }


def format_whisper_dict_prompt(whisper_dict: str) -> str:
    terms = [t.strip() for t in re.split(r"[,;\n]+", str(whisper_dict or "")) if t.strip()]
    if not terms:
        return ""
    return (
        "## TỪ ĐIỂN THUẬT NGỮ BẮT BUỘC GIỮ CHÍNH TẢ\n"
        f"- Luôn viết chính xác các tên riêng/thuật ngữ sau nếu xuất hiện: {', '.join(terms[:40])}.\n"
    )


def learn_from_capcut_draft(draft_dir: str, mode: str = "review", profiles_dir: Optional[Path] = None) -> Dict[str, Any]:
    p = Path(str(draft_dir or "").strip())
    if not p.is_dir():
        return {"ok": False, "error": "Thư mục dự án CapCut không tồn tại."}

    if profiles_dir is None:
        from platform_compat import get_style_profiles_dir
        profiles_dir = get_style_profiles_dir()
    profiles_dir.mkdir(parents=True, exist_ok=True)
    memory_path = profiles_dir / "eros_edit_memory.json"
    snap_path = profiles_dir / ".snapshots" / f"{p.name}.origin.json"

    from smart_learner import _extract_draft_metrics, learn_from_edited_eros_draft
    from text_style_learner import _load_plain_capcut_json

    if snap_path.is_file():
        mem = learn_from_edited_eros_draft(p, snap_path, mode, memory_path)
        if mem:
            # v2.8 Clip-by-clip Post-Mortem diff + 4-tier evidence promotion (hypothesis -> editor_confirmed when >= 2)
            diff_detail: Dict[str, Any] = {}
            try:
                from editorial_judge import compare_capcut_drafts_detailed, compute_evidence_tier
                origin_info = json.loads(snap_path.read_text(encoding="utf-8"))
                edited_info, _ = _load_plain_capcut_json(p)
                if edited_info:
                    diff_detail = compare_capcut_drafts_detailed(origin_info, edited_info)
                    entry = (mem.get("by_mode") or {}).get(mode) or {}
                    entry["evidence_tier"] = compute_evidence_tier(int(entry.get("samples", 0)))
                    entry["last_diff"] = diff_detail
                    hist = list(entry.get("diff_history") or [])
                    hist.append({"project": p.name, "summary": diff_detail.get("status_counts", {}), "inversions": diff_detail.get("inversions_count", 0)})
                    entry["diff_history"] = hist[-10:]
                    memory_path.write_text(json.dumps(mem, ensure_ascii=False, indent=2), encoding="utf-8")
            except Exception:
                pass
            entry = (mem.get("by_mode") or {}).get(mode) or {}
            return {
                "ok": True,
                "method": "diff_vs_origin",
                "project": p.name,
                "mode": mode,
                "preferences": entry,
                "diff_detail": diff_detail,
                "evidence_tier": entry.get("evidence_tier", "hypothesis"),
                "memory_path": str(memory_path),
            }

    d_info, _ = _load_plain_capcut_json(p)
    if not d_info:
        return {"ok": False, "error": "Không đọc được file draft_info.json hoặc draft_content.json (có thể bị mã hóa hoặc rỗng)."}
    metrics = _extract_draft_metrics(d_info)

    vols: List[float] = []
    for tr in d_info.get("tracks") or []:
        if tr.get("type") == "video":
            for sg in tr.get("segments") or []:
                v = sg.get("volume")
                if isinstance(v, (int, float)) and v > 0.01:
                    vols.append(float(v))
    avg_vol = round(statistics.mean(vols), 2) if vols else None

    mem = json.loads(memory_path.read_text(encoding="utf-8")) if memory_path.exists() else {"sessions": [], "by_mode": {}}
    by_mode = mem.setdefault("by_mode", {})
    m_entry = by_mode.setdefault(mode, {
        "samples": 0, "preferred_broll_sec": None, "preferred_aroll_sec": None,
        "preferred_text_y": None, "preferred_text_size": None, "preferred_volume": None, "notes": [],
    })
    n = int(m_entry.get("samples", 0))

    def _blend(old_v: Optional[float], new_v: Optional[float]) -> Optional[float]:
        if new_v is None:
            return old_v
        if old_v is None or n == 0:
            return round(new_v, 3)
        return round((old_v * n + new_v) / (n + 1), 3)

    m_entry["preferred_aroll_sec"] = _blend(m_entry.get("preferred_aroll_sec"), metrics.get("aroll_avg_sec"))
    m_entry["preferred_broll_sec"] = _blend(m_entry.get("preferred_broll_sec"), metrics.get("broll_avg_sec"))
    m_entry["preferred_text_y"] = _blend(m_entry.get("preferred_text_y"), metrics.get("text_avg_y"))
    m_entry["preferred_text_size"] = _blend(m_entry.get("preferred_text_size"), metrics.get("text_avg_size"))
    m_entry["preferred_volume"] = _blend(m_entry.get("preferred_volume"), avg_vol)
    m_entry["samples"] = n + 1
    m_entry["evidence_tier"] = "editor_confirmed" if (n + 1) >= 2 else "hypothesis"
    note = f"Học từ '{p.name}': A-Roll ~{m_entry['preferred_aroll_sec']}s, B-Roll ~{m_entry['preferred_broll_sec']}s, Text Y={m_entry['preferred_text_y']}, Size={m_entry['preferred_text_size']}"
    m_entry["notes"] = (m_entry.get("notes", []) + [note])[-6:]
    mem["sessions"] = (mem.get("sessions", []) + [{"project": p.name, "mode": mode, "edited": metrics, "standalone": True}])[-20:]
    memory_path.write_text(json.dumps(mem, ensure_ascii=False, indent=2), encoding="utf-8")

    return {
        "ok": True,
        "method": "standalone_draft_metrics",
        "project": p.name,
        "mode": mode,
        "preferences": m_entry,
        "memory_path": str(memory_path),
    }


def format_edit_memory_prompt_block(mode: str, profiles_dir: Optional[Path] = None) -> str:
    try:
        if profiles_dir is None:
            from platform_compat import get_style_profiles_dir
            profiles_dir = get_style_profiles_dir()
        mem_path = profiles_dir / "eros_edit_memory.json"
        if not mem_path.is_file():
            return ""
        mem = json.loads(mem_path.read_text(encoding="utf-8"))
        entry = (mem.get("by_mode") or {}).get(mode) or {}
        samples = int(entry.get("samples", 0)) if entry else 0
        tier = str(entry.get("evidence_tier") or ("editor_confirmed" if samples >= 2 else "hypothesis")) if entry else "hypothesis"
        # Evidence gate: only inject into active Director rules once confirmed (>= 2 projects) and never if rejected!
        if not entry or samples < 2 or tier == "rejected":
            return ""
        parts = []
        if entry.get("preferred_aroll_sec"):
            parts.append(f"cắt A-Roll ~{entry['preferred_aroll_sec']}s")
        if entry.get("preferred_broll_sec"):
            parts.append(f"cắt B-Roll ~{entry['preferred_broll_sec']}s")
        if entry.get("preferred_text_y") is not None:
            parts.append(f"vị trí chữ Y≈{entry['preferred_text_y']}")
        if entry.get("preferred_text_size"):
            parts.append(f"cỡ chữ≈{entry['preferred_text_size']}")
        if not parts:
            return ""
        return (
            f"## GU DỰNG CÁ NHÂN (ĐÃ HỌC TỪ {entry['samples']} DỰ ÁN CAPCUT BẠN TỰ SỬA)\n"
            f"- Ưu tiên theo thói quen editor: {', '.join(parts)}.\n"
        )
    except Exception:
        return ""


def extract_highlights_16_to_916(
    plan: Dict[str, Any],
    max_highlights: int = 3,
    target_sec: int = 45,
) -> Dict[str, Any]:
    tl = plan.get("timeline") or {}
    vsegs = tl.get("video_segments") or []
    tsegs = tl.get("text_segments") or []
    sfxs = tl.get("sfx_events") or []

    arolls = [dict(v) for v in vsegs if (v.get("track") or "a_roll") == "a_roll"]
    if not arolls:
        return {"ok": False, "error": "Kịch bản chưa có cảnh chính (A-Roll) để tách Highlight."}

    cursor = 0
    indexed_arolls: List[Tuple[int, int, Dict[str, Any]]] = []
    for seg in arolls:
        spd = max(0.25, float(seg.get("speed") or 1.0))
        dur = max(400, int(round(max(0, int(seg.get("out_ms", 0)) - int(seg.get("in_ms", 0))) / spd)))
        indexed_arolls.append((cursor, cursor + dur, seg))
        cursor += dur
    total_ms = cursor

    if total_ms < 18000:
        return {"ok": False, "error": f"Video quá ngắn ({total_ms/1000:.1f}s) — nên dùng cho video dài từ 20s trở lên."}

    win_ms = max(18000, min(65000, int(target_sec) * 1000))
    role_weights = {
        "hook_title": 4.0, "price_highlight": 4.0, "compare_label": 3.5,
        "stat_metric": 3.2, "pro_point": 3.0, "con_warning": 3.0,
        "quote_highlight": 3.0, "chapter_title": 2.5, "popup_callout": 2.0, "spec_callout": 2.0,
    }

    cand_starts: List[int] = sorted(set(
        [st_ms for st_ms, _en_ms, _seg in indexed_arolls]
        + list(range(0, max(1, total_ms - 15000), max(12000, win_ms // 2)))
    ))
    cands: List[Tuple[float, int, int]] = []
    for st_ms in cand_starts:
        w_end = min(total_ms, st_ms + win_ms)
        if w_end - st_ms < min(15000, total_ms * 0.6):
            continue
        score = 0.0
        for ts in tsegs:
            t_ms = int(ts.get("start_ms") or ts.get("timeline_start_ms") or 0)
            if st_ms <= t_ms < w_end:
                score += role_weights.get(str(ts.get("archetype") or ""), 1.2)
        for sx in sfxs:
            s_ms = int(sx.get("start_ms") or sx.get("timeline_start_ms") or 0)
            if st_ms <= s_ms < w_end:
                score += 0.6
        if st_ms == 0:
            score += 1.5
        cands.append((score, st_ms, w_end))

    cands.sort(key=lambda x: x[0], reverse=True)
    picked: List[Tuple[int, int]] = []
    for _sc, a, b in cands:
        if len(picked) >= max(1, min(5, int(max_highlights))):
            break
        if any(not (b <= p0 + 3000 or a >= p1 - 3000) for p0, p1 in picked):
            continue
        picked.append((a, b))
    picked.sort(key=lambda x: x[0])

    if not picked:
        picked = [(0, min(total_ms, win_ms))]

    base_name = re.sub(r"[^A-Za-z0-9_\-]+", "_", str(plan.get("project_name") or "EditorLo")).strip("_") or "EditorLo"
    brolls = [v for v in vsegs if v.get("track") == "b_roll"]
    highlights_out: List[Dict[str, Any]] = []

    for h_idx, (h0, h1) in enumerate(picked, 1):
        new_vsegs: List[Dict[str, Any]] = []
        t_cur = 0
        for a0, a1, seg in indexed_arolls:
            if a1 <= h0 or a0 >= h1:
                continue
            ov_s = max(h0, a0)
            ov_e = min(h1, a1)
            spd = max(0.25, float(seg.get("speed") or 1.0))
            cp = dict(seg)
            trim_head = int(round((ov_s - a0) * spd))
            trim_dur = max(300, int(round((ov_e - ov_s) * spd)))
            cp["in_ms"] = int(seg.get("in_ms", 0)) + trim_head
            cp["out_ms"] = cp["in_ms"] + trim_dur
            cp["timeline_start_ms"] = t_cur
            try:
                from vad_and_scenes import detect_active_face_crop_x
                face_info = detect_active_face_crop_x(str(cp.get("file_path") or ""), cp["in_ms"], cp["out_ms"])
                if face_info.get("found"):
                    cp["crop_x_norm"] = face_info["crop_x_norm"]
                    cp["transform_x"] = face_info["capcut_transform_x"]
                    cp["reframe_mode"] = "face_tracked"
            except Exception:
                pass
            cp.pop("srt_from", None)
            cp.pop("srt_to", None)
            new_vsegs.append(cp)
            t_cur += max(300, ov_e - ov_s)

        for bs in brolls:
            b_st = int(bs.get("timeline_start_ms") or 0)
            if h0 <= b_st < h1 - 500:
                bcp = dict(bs)
                bcp["timeline_start_ms"] = max(0, b_st - h0)
                bcp.pop("srt_from", None)
                new_vsegs.append(bcp)

        new_tsegs: List[Dict[str, Any]] = []
        for ts in tsegs:
            t_ms = int(ts.get("start_ms") or ts.get("timeline_start_ms") or 0)
            if h0 <= t_ms < h1 - 300:
                tcp = dict(ts)
                tcp["start_ms"] = max(0, t_ms - h0)
                raw_y = float(tcp.get("y_pos") if tcp.get("y_pos") is not None else -0.35)
                tcp["y_pos"] = max(-0.46, min(0.62, raw_y))
                tcp.pop("srt_from", None)
                tcp.pop("srt_to", None)
                new_tsegs.append(tcp)

        new_sfxs: List[Dict[str, Any]] = []
        for sx in sfxs:
            s_ms = int(sx.get("start_ms") or sx.get("timeline_start_ms") or 0)
            if h0 <= s_ms < h1 - 200:
                scp = dict(sx)
                scp["start_ms"] = max(0, s_ms - h0)
                scp.pop("srt_from", None)
                new_sfxs.append(scp)

        hp = {
            "project_name": f"{base_name}_Short{h_idx}_9x16",
            "project_aspect_ratio": "9:16",
            "theme_pack_id": plan.get("theme_pack_id", "auto"),
            "mode": plan.get("mode", "review"),
            "timeline": {
                "video_segments": new_vsegs,
                "audio_segments": [],
                "sfx_events": new_sfxs,
                "text_segments": new_tsegs,
            },
        }
        highlights_out.append({
            "index": h_idx,
            "name": hp["project_name"],
            "source_range": f"{_fmt_mmss(h0)} -> {_fmt_mmss(h1)}",
            "duration_sec": round(t_cur / 1000.0, 1),
            "text_count": len(new_tsegs),
            "plan": hp,
            "plan_json": json.dumps(hp, ensure_ascii=False, indent=2),
        })

    return {"ok": True, "count": len(highlights_out), "highlights": highlights_out}


def generate_youtube_package(plan: Dict[str, Any], out_path: Optional[Path] = None) -> Dict[str, Any]:
    tl = plan.get("timeline") or {}
    vsegs = tl.get("video_segments") or []
    tsegs = sorted(tl.get("text_segments") or [], key=lambda x: int(x.get("start_ms") or x.get("timeline_start_ms") or 0))
    proj_raw = str(plan.get("project_name") or "Video Moi").replace("_", " ").strip()
    mode = str(plan.get("mode") or "review").lower()

    # Extract real hook line, numbers/prices, and duration from timeline
    arolls = [v for v in vsegs if str(v.get("track") or "a_roll").lower() != "b_roll"]
    total_sec = int(round(sum(max(0, int(v.get("out_ms") or 0) - int(v.get("in_ms") or 0)) for v in arolls) / 1000.0))
    all_texts = [str(ts.get("text") or "").strip() for ts in tsegs if str(ts.get("text") or "").strip() and not ts.get("_auto_key_layout")]
    if not all_texts:
        all_texts = [str(v.get("transcript") or "").strip() for v in arolls if str(v.get("transcript") or "").strip()]
    hook_line = all_texts[0] if all_texts else proj_raw
    joined_txt = " ".join(all_texts)
    nums_found = re.findall(r"\b\d+(?:[.,]\d+)?\s*(?:%|k|tr|triệu|nghìn|đ|vnd|s|giây|phút|h|gb|x)\b", joined_txt, flags=re.IGNORECASE)
    key_stat = nums_found[0].strip() if nums_found else ""

    chapter_roles = {"chapter_title", "hook_title", "compare_label", "price_highlight", "cta_badge"}
    chapters: List[Tuple[int, str]] = [(0, "Mở đầu")]
    for ts in tsegs:
        if ts.get("_auto_key_layout"):
            continue
        role = str(ts.get("archetype") or ts.get("role") or "").lower()
        t_ms = int(ts.get("start_ms") or ts.get("timeline_start_ms") or 0)
        txt = " ".join(str(ts.get("text") or "").split()).strip()
        if not txt or len(txt) < 2:
            continue
        if role in chapter_roles or (t_ms - chapters[-1][0] >= 35000 and len(chapters) < 12):
            if t_ms == 0:
                chapters[0] = (0, txt)
            elif t_ms - chapters[-1][0] >= 8000:
                chapters.append((t_ms, txt))

    chapter_lines = [f"{_fmt_mmss(ms)} {lbl}" for ms, lbl in chapters]

    # 3 Hook A/B variants (Marketing Psychology: Curiosity/Contrarian, Concrete Proof/Number, Loss Aversion)
    dur_hint = f"{total_sec} giây" if total_sec >= 5 else "1 phút"
    hook_a = f"Đừng vội chọn {proj_raw} trước khi xem hết {dur_hint} thực tế này!"
    hook_b = (
        f"Chỉ {key_stat} cho {proj_raw}: trải nghiệm thật có đúng như lời đồn?"
        if key_stat else f"Điểm ăn tiền nhất của {proj_raw}: {hook_line[:70]}"
    )
    hook_c = f"Nhiều người mất tiền oan với {proj_raw} vì bỏ qua đúng 1 chi tiết này."

    if mode == "salon":
        titles = [
            f"{proj_raw}: Quá trình Trước & Sau thực tế tại tiệm",
            f"Biến hình {proj_raw} | 3 lưu ý chăm sóc khách cần biết",
            f"Trải nghiệm làm {proj_raw}: Từng bước từ A-Z cho người mới",
            f"{proj_raw} có hợp với bạn? Xem ngay kết quả thực tế",
            f"Bí quyết giữ {proj_raw} bền đẹp tại nhà (Kèm hướng dẫn)",
        ]
        cta_line = "Bình luận tình trạng tóc của bạn bên dưới hoặc lưu lại video để mang ra tiệm nhé!"
        tags = "#salon #lamdep #tocdep #beforeafter #chamsoc #review"
    elif mode == "vlog":
        titles = [
            f"VLOG: {proj_raw} (Một ngày thực tế không cắt ghép màu mè)",
            f"{proj_raw} | Góc nhìn chân thật & những khoảnh khắc đáng nhớ",
            f"Trải nghiệm {proj_raw}: Có đáng để đi thử 1 lần?",
            f"Nhật ký {proj_raw}: Chia sẻ gọn gàng, thực tế",
            f"{proj_raw} Vlog | Bất ngờ hơn mình nghĩ!",
        ]
        cta_line = "Bạn muốn mình trải nghiệm địa điểm nào tiếp theo? Comment bên dưới nhé!"
        tags = "#vlog #dailyvlog #trainghiem #lifestyle #youtube"
    elif mode == "recap":
        titles = [
            f"RECAP: {proj_raw} (Tổng hợp highlight đắt giá nhất)",
            f"Toàn cảnh {proj_raw} trong {dur_hint} (Highlight Recap)",
            f"Những khoảnh khắc ấn tượng nhất tại {proj_raw}",
            f"{proj_raw} Recap: Nhịp nhanh, gọn và đủ cảm xúc",
            f"Nhìn lại {proj_raw}: Đáng xem từ đầu đến cuối",
        ]
        cta_line = "Lưu ngay video recap này và tag bạn bè đi cùng nhé!"
        tags = "#recap #highlight #sukien #event #video"
    elif mode == "food_silent":
        titles = [
            f"{proj_raw}: Trải nghiệm ẩm thực & âm thanh chân thực",
            f"Thưởng thức {proj_raw}: Cận cảnh cực cuốn mắt",
            f"{proj_raw} | ASMR Ẩm thực nhẹ nhàng dễ xem",
            f"Món này có ngon như lời đồn? ({proj_raw})",
            f"Hương vị {proj_raw} qua góc máy tối giản",
        ]
        cta_line = "Lưu ngay quán này vào danh sách cuối tuần và rủ bạn thân đi thử nhé!"
        tags = "#amthuc #food #asmr #reviewan #delicious"
    else:
        titles = [
            f"Review thật {proj_raw}: Điểm mạnh & Điểm cần cân nhắc",
            f"{proj_raw} có đáng tiền? Trải nghiệm thực tế" + (f" ({key_stat})" if key_stat else ""),
            f"Trên tay {proj_raw}: Những điều ít ai nói rõ trước khi mua",
            f"Đánh giá {proj_raw}: Ưu, nhược điểm & Lời khuyên chốt",
            f"Xem hết {dur_hint} này trước khi quyết định chọn {proj_raw}!",
        ]
        cta_line = "Lưu video để so sánh trước khi mua, và bình luận câu hỏi của bạn bên dưới nhé!"
        tags = "#review #danhgia #trainghiem #chiase #shorts"

    tiktok_caption = "\n".join([
        f"{hook_b}",
        f"Tóm gọn trong {dur_hint}: đi thẳng vào trải nghiệm thật, không nói vòng vo.",
        cta_line,
        tags,
    ])

    content = "\n".join([
        f"=== GÓI ĐĂNG ĐA KÊNH (HOOK A/B + YOUTUBE + TIKTOK/REELS): {proj_raw.upper()} ===",
        "",
        "1) 3 BIẾN THỂ HOOK A/B (TEST GIỮ CHÂN 3 GIÂY ĐẦU):",
        f"  [A - Nghịch lý/Tò mò] {hook_a}",
        f"  [B - Số liệu/Lợi ích] {hook_b}",
        f"  [C - Nỗi đau/Tránh sai lầm] {hook_c}",
        "",
        "2) CAPTION NGẮN TIKTOK / REELS / SHORTS:",
        tiktok_caption,
        "",
        "3) 5 TIÊU ĐỀ YOUTUBE CHUẨN TÌM KIẾM:",
        *[f"  - {t}" for t in titles],
        "",
        "4) MỐC CHIA CHƯƠNG (CHAPTERS - ĐÃ TÍNH SAU KHI CẮT LỖI):",
        *chapter_lines,
        "",
        "5) MÔ TẢ YOUTUBE & CTA CHỐT CHUYỂN ĐỔI:",
        f"Trong video này mình chia sẻ trải nghiệm thật về {proj_raw}: đi thẳng vào điểm mạnh, điểm cần lưu ý và kết quả thực tế.",
        cta_line,
        "",
        "⏱ Nội dung chính:",
        *chapter_lines,
        "",
        f"Hashtags: {tags}",
    ]) + "\n"

    if out_path is not None:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(content, encoding="utf-8")

    return {
        "ok": True,
        "text": content,
        "hooks_ab": [hook_a, hook_b, hook_c],
        "chapters_count": len(chapters),
        "saved_path": str(out_path) if out_path else "",
    }


def sync_multicam_audio(primary_path: str, secondary_path: str, max_analyze_sec: float = 120.0) -> Dict[str, Any]:
    p1 = Path(str(primary_path or "").strip())
    p2 = Path(str(secondary_path or "").strip())
    if not p1.is_file() or not p2.is_file():
        return {"ok": False, "error": "Cần chọn đủ 2 file video hoặc âm thanh hợp lệ."}
    if np is None:
        return {"ok": False, "error": "Thiếu thư viện numpy để tính đồng bộ sóng âm."}

    from audio_vad import extract_audio_pcm_in_memory

    sr = 8000
    a1 = extract_audio_pcm_in_memory(str(p1), sr=sr, max_seconds=int(max_analyze_sec))
    a2 = extract_audio_pcm_in_memory(str(p2), sr=sr, max_seconds=int(max_analyze_sec))
    if a1 is None or a2 is None or len(a1) < sr or len(a2) < sr:
        return {"ok": False, "error": "Không trích xuất được âm thanh từ 1 trong 2 file (file không có tiếng?)."}

    def _env(sig: Any, bin_sz: int = 40) -> Any:
        s = np.asarray(sig, dtype=np.float32)
        n = len(s) // bin_sz
        e = np.sqrt(np.mean(s[: n * bin_sz].reshape((n, bin_sz)) ** 2, axis=1) + 1e-12)
        d = np.maximum(0.0, np.diff(e, prepend=e[0]))
        d = d - float(np.mean(d))
        std = float(np.std(d)) or 1.0
        return d / std

    env1 = _env(a1)
    env2 = _env(a2)
    env_rate = sr / 40.0

    n_fft = 1 << int(np.ceil(np.log2(len(env1) + len(env2))))
    f1 = np.fft.rfft(env1, n=n_fft)
    f2 = np.fft.rfft(env2, n=n_fft)
    cc = np.fft.irfft(f1 * np.conj(f2), n=n_fft)

    max_shift = min(len(env1), len(env2), int(env_rate * 60))
    pos_part = cc[:max_shift]
    neg_part = cc[-max_shift:]
    best_pos_i = int(np.argmax(pos_part))
    best_neg_i = int(np.argmax(neg_part))
    if pos_part[best_pos_i] >= neg_part[best_neg_i]:
        lag_bins = best_pos_i
        peak_val = float(pos_part[best_pos_i])
    else:
        lag_bins = best_neg_i - max_shift
        peak_val = float(neg_part[best_neg_i])

    norm_denom = float(np.sqrt(np.sum(env1 ** 2) * np.sum(env2 ** 2))) or 1.0
    conf_pct = round(max(0.0, min(100.0, (peak_val / norm_denom) * 180.0)), 1)
    offset_ms = int(round((lag_bins / env_rate) * 1000.0))

    # v2.8 3-Point Audio Drift Check (Start / Middle / End) on recordings with >= 24s overlap
    drift_ms = 0
    drift_warning = ""
    checkpoints: Dict[str, int] = {}
    ov_start1 = max(0, lag_bins)
    ov_start2 = max(0, -lag_bins)
    ov_len = min(len(env1) - ov_start1, len(env2) - ov_start2)
    win_bins = int(env_rate * 8.0)  # 8s local window
    if ov_len >= int(env_rate * 24.0):
        def _local_fine_lag(offset_bin: int) -> int:
            s1 = env1[ov_start1 + offset_bin : ov_start1 + offset_bin + win_bins]
            s2 = env2[ov_start2 + offset_bin : ov_start2 + offset_bin + win_bins]
            if len(s1) < 200 or len(s2) < 200:
                return 0
            nf = 1 << int(np.ceil(np.log2(len(s1) + len(s2))))
            c_loc = np.fft.irfft(np.fft.rfft(s1, n=nf) * np.conj(np.fft.rfft(s2, n=nf)), n=nf)
            lim = min(60, len(s1) // 4)  # +-300ms local drift window
            p_i = int(np.argmax(c_loc[:lim]))
            n_i = int(np.argmax(c_loc[-lim:]))
            lb = p_i if c_loc[p_i] >= c_loc[-lim + n_i] else (n_i - lim)
            return int(round((lb / env_rate) * 1000.0))

        d_start = _local_fine_lag(0)
        d_mid = _local_fine_lag(max(0, (ov_len - win_bins) // 2))
        d_end = _local_fine_lag(max(0, ov_len - win_bins))
        checkpoints = {"start_ms": offset_ms + d_start, "mid_ms": offset_ms + d_mid, "end_ms": offset_ms + d_end}
        drift_ms = abs(d_end - d_start)
        if drift_ms >= 40:
            drift_warning = f"CẢNH BÁO TRÔI NHỊP (Audio Drift ~{drift_ms}ms từ đầu đến cuối clip) -> nên cắt chia đoạn hoặc chỉnh nhẹ tốc độ trên CapCut!"
        else:
            drift_warning = f"Ổn định 3 mốc Đầu–Giữa–Cuối (sai số trôi nhịp {drift_ms}ms <= 1 frame)."

    if offset_ms >= 0:
        explain = f"File phụ bắt đầu TRỄ hơn file chính {offset_ms}ms (~{offset_ms/1000:.2f}s) -> đặt file phụ tại timeline_start_ms = {offset_ms}."
    else:
        explain = f"File phụ bắt đầu SỚM hơn file chính {abs(offset_ms)}ms (~{abs(offset_ms)/1000:.2f}s) -> cắt bỏ đầu file phụ in_ms = {abs(offset_ms)}."
    if drift_warning:
        explain = explain + "\n" + drift_warning

    return {
        "ok": True,
        "primary": p1.name,
        "secondary": p2.name,
        "offset_ms": offset_ms,
        "offset_sec": round(offset_ms / 1000.0, 3),
        "confidence_pct": conf_pct,
        "drift_ms": drift_ms,
        "drift_warning": drift_warning,
        "checkpoints": checkpoints,
        "explanation": explain,
        "suggested_segment": {
            "file_path": str(p2.resolve()),
            "in_ms": max(0, -offset_ms),
            "timeline_start_ms": max(0, offset_ms),
            "track": "b_roll" if p2.suffix.lower() in {".mp4", ".mov", ".m4v", ".mkv"} else "audio",
        },
    }


def export_premiere_xml(plan: Dict[str, Any], out_xml: Path) -> Dict[str, Any]:
    tl = plan.get("timeline") or {}
    vsegs = tl.get("video_segments") or []
    arolls = [v for v in vsegs if (v.get("track") or "a_roll") == "a_roll"]
    brolls = [v for v in vsegs if v.get("track") == "b_roll"]
    if not arolls and not brolls:
        return {"ok": False, "error": "Kịch bản JSON không có đoạn video nào để xuất XML."}

    fps = 30
    aspect = str(plan.get("project_aspect_ratio") or "16:9")
    w, h = (1080, 1920) if aspect == "9:16" else ((1080, 1080) if aspect == "1:1" else (1920, 1080))
    proj = xml_escape(str(plan.get("project_name") or "EditorLo_Project"))

    def _to_pathurl(fp: str) -> str:
        norm = str(Path(fp)).replace("\\", "/")
        if not norm.startswith("/"):
            norm = "/" + norm
        return "file://localhost" + urllib.parse.quote(norm, safe="/:")

    def _make_clip_xml(seg: Dict[str, Any], idx: int, start_f: int, in_f: int, out_f: int) -> str:
        fp = str(seg.get("file_path") or "")
        nm = xml_escape(Path(fp).name or f"clip_{idx}")
        url = xml_escape(_to_pathurl(fp))
        end_f = start_f + max(1, out_f - in_f)
        dur_f = max(out_f + 30, 300)
        return (
            f'          <clipitem id="clip-{idx}">\n'
            f'            <name>{nm}</name>\n'
            f'            <duration>{dur_f}</duration>\n'
            f'            <rate><timebase>{fps}</timebase><ntsc>FALSE</ntsc></rate>\n'
            f'            <start>{start_f}</start><end>{end_f}</end>\n'
            f'            <in>{in_f}</in><out>{out_f}</out>\n'
            f'            <file id="file-{idx}"><name>{nm}</name><pathurl>{url}</pathurl>'
            f'<duration>{dur_f}</duration><rate><timebase>{fps}</timebase><ntsc>FALSE</ntsc></rate>'
            f'<media><video><samplecharacteristics><width>{w}</width><height>{h}</height></samplecharacteristics></video></media></file>\n'
            f'          </clipitem>'
        )

    v1_items: List[str] = []
    cur_f = 0
    clip_uid = 1
    for seg in arolls:
        in_f = max(0, int(round((int(seg.get("in_ms", 0)) / 1000.0) * fps)))
        out_f = max(in_f + 1, int(round((int(seg.get("out_ms", 1000)) / 1000.0) * fps)))
        v1_items.append(_make_clip_xml(seg, clip_uid, cur_f, in_f, out_f))
        cur_f += (out_f - in_f)
        clip_uid += 1

    v2_items: List[str] = []
    for seg in brolls:
        st_f = max(0, int(round((int(seg.get("timeline_start_ms", 0)) / 1000.0) * fps)))
        in_f = max(0, int(round((int(seg.get("in_ms", 0)) / 1000.0) * fps)))
        out_f = max(in_f + 1, int(round((int(seg.get("out_ms", 1000)) / 1000.0) * fps)))
        v2_items.append(_make_clip_xml(seg, clip_uid, st_f, in_f, out_f))
        clip_uid += 1

    xml_str = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<!DOCTYPE xmeml>\n'
        '<xmeml version="4">\n'
        f'  <sequence id="seq-1">\n'
        f'    <name>{proj}</name>\n'
        f'    <duration>{max(1, cur_f)}</duration>\n'
        f'    <rate><timebase>{fps}</timebase><ntsc>FALSE</ntsc></rate>\n'
        '    <media>\n'
        '      <video>\n'
        f'        <format><samplecharacteristics><width>{w}</width><height>{h}</height><pixelaspectratio>square</pixelaspectratio></samplecharacteristics></format>\n'
        '        <track>\n' + "\n".join(v1_items) + '\n        </track>\n'
        + (('        <track>\n' + "\n".join(v2_items) + '\n        </track>\n') if v2_items else '')
        + '      </video>\n'
        '    </media>\n'
        '  </sequence>\n'
        '</xmeml>\n'
    )
    out_xml.parent.mkdir(parents=True, exist_ok=True)
    out_xml.write_text(xml_str, encoding="utf-8")
    return {"ok": True, "xml_path": str(out_xml), "v1_clips": len(v1_items), "v2_clips": len(v2_items)}
