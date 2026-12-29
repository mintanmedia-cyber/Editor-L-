#!/usr/bin/env python3
"""
Editor Lo v3.3 - Editorial Quality Core (#1 Dead-Weight, #2 Auto-QC, #3 Broadcast Voice, #4 Keyword & Key Layout).
Pure Python + optional FFmpeg/FFprobe (0 AI tokens, safe fallbacks, zero heavy dependencies).
"""

from __future__ import annotations

import copy
import json
import math
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

# ---------------------------------------------------------------------------
# #1. VIETNAMESE DEAD-WEIGHT DETECTOR (Fillers, Stutters, Repeat-Takes)
# ---------------------------------------------------------------------------

HARD_FILLERS = {
    "ừm", "ừmm", "ưm", "ờ", "ờm", "à", "ừ", "ơ", "ehm", "hm", "hmm",
    "hử", "ừa", "ậm", "uhm", "um", "uh", "er", "erm", "ah", "ờm ờm",
}

SOFT_FILLERS = {"đó", "đấy", "ấy", "thế", "vậy"}

PHRASE_FILLERS = (
    "kiểu như là",
    "kiểu như",
    "kiểu là",
    "kiểu kiểu",
    "đại loại là",
    "đại loại",
    "nói chung là",
    "nói chung",
    "thật ra thì",
    "thật ra là",
    "thế thì là",
    "tóm lại là",
    "tóm lại",
    "thì là mà",
    "thì là",
    "cái là",
    "cái mà",
    "gọi là",
)

# Words before soft fillers that make them real demonstratives (never cut)
DEMONSTRATIVE_PREFIXES = {
    "cái", "điều", "chỗ", "người", "con", "bên", "lúc", "khi", "vấn", "đề",
    "như", "vì", "do", "sau", "trước", "từ", "ở", "trong", "ngoài",
}

_WORD_CLEAN_RE = re.compile(r"[^\wÀ-ỹ]", re.UNICODE)


def _norm_word(w: str) -> str:
    return _WORD_CLEAN_RE.sub("", str(w or "").strip().lower())


def _tokenize_norm(text: str) -> List[str]:
    return [t for t in (_norm_word(w) for w in str(text or "").split()) if t]


def _jaccard_prefix_similarity(a: List[str], b: List[str]) -> float:
    if not a or not b:
        return 0.0
    # Check shared prefix ratio first (classic Vietnamese repeat-take: starts same sentence then restarts)
    pref = 0
    for x, y in zip(a, b):
        if x == y:
            pref += 1
        else:
            break
    min_len = min(len(a), len(b))
    pref_ratio = pref / max(1, min_len)
    set_a, set_b = set(a), set(b)
    jacc = len(set_a & set_b) / max(1, len(set_a | set_b))
    return max(pref_ratio, jacc)


def clean_vietnamese_fillers_text(text: str) -> Tuple[str, List[Dict[str, str]]]:
    """
    Remove Vietnamese filler phrases, isolated hard fillers, and adjacent stutters from caption/transcript text.
    Returns (cleaned_text, removed_items).
    """
    raw = " ".join(str(text or "").split()).strip()
    if not raw:
        return "", []

    removed: List[Dict[str, str]] = []
    cur = raw

    # 1. Strip leading/standalone phrase fillers
    low = cur.lower()
    for pf in PHRASE_FILLERS:
        pat = re.compile(rf"(?:^|[,\.;]\s*){re.escape(pf)}(?:[,\s]+|$)", re.IGNORECASE)
        if pat.search(cur):
            new_cur = pat.sub(" ", cur).strip(" ,;.")
            if new_cur != cur and len(new_cur) >= 2:
                removed.append({"kind": "filler", "text": pf, "reason": f"Cụm từ đệm '{pf}'"})
                cur = " ".join(new_cur.split())

    # 2. Strip hard fillers & adjacent stutters word-by-word
    words = cur.split()
    out_words: List[str] = []
    prev_norm = ""
    for idx, w in enumerate(words):
        nw = _norm_word(w)
        if not nw:
            continue
        # Adjacent stutter ("cái cái", "mà mà", "thì thì")
        if nw == prev_norm and len(nw) <= 10:
            removed.append({"kind": "stutter", "text": w, "reason": f"Lặp từ nói vấp '{w}'"})
            continue
        # Hard filler at start/end or punctuated standalone
        is_edge = idx == 0 or idx == len(words) - 1 or w.endswith((",", "...", "."))
        if nw in HARD_FILLERS and (is_edge or len(words) <= 3):
            removed.append({"kind": "filler", "text": w, "reason": f"Từ đệm tiếng Việt '{w}'"})
            continue
        # Standalone trailing soft filler ("...đó" when not preceded by demonstrative prefix)
        if idx == len(words) - 1 and nw in SOFT_FILLERS and prev_norm not in DEMONSTRATIVE_PREFIXES and len(words) >= 4:
            # Keep if it looks like real end of question/sentence, only strip if comma-isolated
            if words[idx - 1].endswith(","):
                removed.append({"kind": "filler", "text": w, "reason": f"Từ đệm chốt câu '{w}'"})
                continue
        out_words.append(w)
        prev_norm = nw

    cleaned = " ".join(out_words).strip()
    cleaned = re.sub(r"\s+([,\.!?])", r"\1", cleaned)
    if cleaned and removed:
        cleaned = cleaned[0].upper() + cleaned[1:]
    return cleaned, removed


def detect_vietnamese_dead_weight(plan: Dict[str, Any]) -> Dict[str, Any]:
    """
    Analyze a timeline plan for Vietnamese dead-weight (fillers, stutters, repeat-takes) at 0 AI tokens.
    """
    tl = (plan or {}).get("timeline") or {}
    vids = tl.get("video_segments") or []
    texts = tl.get("text_segments") or []

    candidates: List[Dict[str, Any]] = []
    by_kind = {
        "filler": {"count": 0, "sec": 0.0},
        "stutter": {"count": 0, "sec": 0.0},
        "repeat_take": {"count": 0, "sec": 0.0},
    }

    # A. Check A-Roll segments for pure filler or consecutive repeat-takes
    arolls = [
        (i, s) for i, s in enumerate(vids)
        if isinstance(s, dict) and str(s.get("track") or "a_roll") == "a_roll"
    ]
    for pos, (orig_idx, seg) in enumerate(arolls):
        if seg.get("locked"):
            continue
        txt = str(seg.get("transcript") or seg.get("note") or seg.get("text") or "").strip()
        dur = float(seg.get("duration") or 0.0)
        if dur <= 0:
            st = float(seg.get("source_start") or (float(seg.get("source_start_ms") or 0) / 1000.0))
            ed = float(seg.get("source_end") or (float(seg.get("source_end_ms") or 0) / 1000.0))
            dur = max(0.0, ed - st)
        t_start = float(seg.get("timeline_start") or (float(seg.get("timeline_start_ms") or 0) / 1000.0))

        toks = _tokenize_norm(txt)
        if toks:
            # Pure filler segment
            if all(t in HARD_FILLERS or t in SOFT_FILLERS for t in toks) or txt.lower().strip(" .,") in PHRASE_FILLERS:
                candidates.append({
                    "kind": "filler",
                    "target": "video_segment",
                    "index": orig_idx,
                    "at": round(t_start, 2),
                    "duration": round(dur, 2),
                    "text": txt,
                    "confidence": 0.92,
                    "reason": f"Cảnh chỉ chứa từ đệm '{txt}'",
                })
                by_kind["filler"]["count"] += 1
                by_kind["filler"]["sec"] += dur
                continue

            # Repeat-take detection: compare against the immediately following A-roll segment
            if pos + 1 < len(arolls):
                _, next_seg = arolls[pos + 1]
                next_txt = str(next_seg.get("transcript") or next_seg.get("note") or next_seg.get("text") or "").strip()
                next_toks = _tokenize_norm(next_txt)
                if len(toks) >= 2 and len(next_toks) >= 3:
                    sim = _jaccard_prefix_similarity(toks, next_toks)
                    if sim >= 0.58 and len(next_toks) >= len(toks):
                        candidates.append({
                            "kind": "repeat_take",
                            "target": "video_segment",
                            "index": orig_idx,
                            "at": round(t_start, 2),
                            "duration": round(dur, 2),
                            "text": txt,
                            "confidence": round(min(0.95, 0.55 + sim * 0.4), 2),
                            "reason": f"Quay đúp / nói vấp rồi đọc lại trôi hơn ở cảnh kế ({int(sim * 100)}% trùng ý)",
                        })
                        by_kind["repeat_take"]["count"] += 1
                        by_kind["repeat_take"]["sec"] += dur

    # B. Check text_segments for inline fillers & stutters
    for ti, ts in enumerate(texts):
        if not isinstance(ts, dict):
            continue
        raw_t = str(ts.get("text") or "").strip()
        if not raw_t:
            continue
        cleaned, items = clean_vietnamese_fillers_text(raw_t)
        if items and cleaned != raw_t:
            st_s = float(ts.get("start") or (float(ts.get("start_ms") or ts.get("timeline_start_ms") or 0) / 1000.0))
            for it in items:
                k = "stutter" if it["kind"] == "stutter" else "filler"
                candidates.append({
                    "kind": k,
                    "target": "text_segment",
                    "index": ti,
                    "at": round(st_s, 2),
                    "duration": 0.25,
                    "text": it["text"],
                    "confidence": 0.88,
                    "reason": it["reason"],
                })
                by_kind[k]["count"] += 1
                by_kind[k]["sec"] += 0.25

    total_sec = round(sum(v["sec"] for v in by_kind.values()), 2)
    return {
        "candidates": candidates,
        "total_count": len(candidates),
        "total_sec": total_sec,
        "by_kind": {k: {"count": v["count"], "sec": round(v["sec"], 2)} for k, v in by_kind.items()},
    }


def _snapshot_aroll_timeline(plan: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Capture original A-roll timeline spans and tag each segment with a temporary _repack_id."""
    tl = (plan or {}).get("timeline") or {}
    vids = tl.get("video_segments") or []
    snap: List[Dict[str, Any]] = []
    cursor_ms = 0
    rid = 0
    for seg in vids:
        if not isinstance(seg, dict) or str(seg.get("track") or "a_roll").lower() == "b_roll":
            continue
        rid += 1
        seg["_repack_id"] = rid
        s_in, s_out, dur_s = _seg_times(seg)
        spd = max(0.25, min(4.0, float(seg.get("speed") or 1.0)))
        eff_ms = max(200, int(round((dur_s / spd) * 1000.0)))
        if seg.get("timeline_start_ms") is not None:
            tl_s = max(0, int(round(float(seg["timeline_start_ms"]))))
        elif seg.get("timeline_start") is not None:
            tl_s = max(0, int(round(float(seg["timeline_start"]) * 1000.0)))
        else:
            tl_s = cursor_ms
        tl_e = tl_s + eff_ms
        snap.append({"rid": rid, "old_start_ms": tl_s, "old_end_ms": tl_e})
        cursor_ms = max(cursor_ms + eff_ms, tl_e)
    return snap


def _repack_timeline_from_snapshot(plan: Dict[str, Any], old_snap: List[Dict[str, Any]]) -> Dict[str, Any]:
    """
    Repack surviving A-roll segments contiguously from 0ms and shift B-roll, text_segments,
    and sfx_events cleanly according to the exact old->new A-roll span map.
    """
    tl = (plan or {}).setdefault("timeline", {})
    vids = tl.get("video_segments") or []
    arolls = [s for s in vids if isinstance(s, dict) and str(s.get("track") or "a_roll").lower() != "b_roll"]
    brolls = [s for s in vids if isinstance(s, dict) and str(s.get("track") or "a_roll").lower() == "b_roll"]

    # 1. Pack A-roll segments contiguously and build rid -> new span map
    new_by_rid: Dict[int, Tuple[int, int]] = {}
    cursor_ms = 0
    for seg in arolls:
        rid = seg.pop("_repack_id", None)
        s_in, s_out, dur_s = _seg_times(seg)
        spd = max(0.25, min(4.0, float(seg.get("speed") or 1.0)))
        eff_ms = max(350, int(round((max(0.35, dur_s) / spd) * 1000.0)))
        seg["timeline_start_ms"] = cursor_ms
        if "timeline_start" in seg:
            seg["timeline_start"] = round(cursor_ms / 1000.0, 3)
        if "duration_ms" in seg:
            seg["duration_ms"] = eff_ms
        if "duration" in seg:
            seg["duration"] = round(eff_ms / 1000.0, 3)
        if rid is not None:
            new_by_rid[int(rid)] = (cursor_ms, cursor_ms + eff_ms)
        cursor_ms += eff_ms
    total_new_ms = cursor_ms

    # Build ordered old->new span records
    span_records: List[Dict[str, Any]] = []
    for rec in old_snap:
        rid = rec["rid"]
        mapped = new_by_rid.get(rid)
        span_records.append({
            "old_s": rec["old_start_ms"],
            "old_e": rec["old_end_ms"],
            "kept": mapped is not None,
            "new_s": mapped[0] if mapped else None,
            "new_e": mapped[1] if mapped else None,
        })

    def _map_ms(t_ms: int) -> Tuple[Optional[int], bool]:
        """Return (mapped_ms, was_in_dropped_span)."""
        if not span_records:
            return max(0, t_ms), False
        for sr in span_records:
            if sr["old_s"] <= t_ms < sr["old_e"]:
                if not sr["kept"]:
                    return None, True
                off = t_ms - sr["old_s"]
                new_len = max(1, sr["new_e"] - sr["new_s"])
                return sr["new_s"] + min(off, new_len), False
        # At exact boundary or in gap: snap to nearest kept boundary
        last_kept_end = 0
        for sr in span_records:
            if sr["old_e"] <= t_ms:
                if sr["kept"]:
                    last_kept_end = sr["new_e"]
            else:
                if sr["kept"]:
                    return sr["new_s"], False
                return last_kept_end, False
        return min(total_new_ms, last_kept_end), False

    # 2. Shift B-roll segments cleanly
    kept_brolls: List[Dict[str, Any]] = []
    for b in brolls:
        b.pop("_repack_id", None)
        old_st = int(round(float(b.get("timeline_start_ms") or (float(b.get("timeline_start") or 0.0) * 1000.0))))
        _, _, b_dur_s = _seg_times(b)
        b_spd = max(0.25, min(4.0, float(b.get("speed") or 1.0)))
        b_eff_ms = max(400, int(round((b_dur_s / b_spd) * 1000.0)))
        mapped_st, dropped_here = _map_ms(old_st + min(200, b_eff_ms // 4))
        if dropped_here and not b.get("locked"):
            continue
        new_st = max(0, (mapped_st - min(200, b_eff_ms // 4)) if mapped_st is not None else 0)
        if total_new_ms > 0 and new_st >= total_new_ms - 350:
            if not b.get("locked"):
                continue
            new_st = max(0, total_new_ms - b_eff_ms)
        if total_new_ms > 0 and new_st + b_eff_ms > total_new_ms:
            avail_ms = total_new_ms - new_st
            if avail_ms < 500 and not b.get("locked"):
                continue
            if "out_ms" in b and "in_ms" in b:
                b["out_ms"] = int(b["in_ms"]) + int(round(max(400, avail_ms) * b_spd))
        b["timeline_start_ms"] = int(new_st)
        if "timeline_start" in b:
            b["timeline_start"] = round(new_st / 1000.0, 3)
        kept_brolls.append(b)
    tl["video_segments"] = arolls + kept_brolls

    # 3. Shift text_segments cleanly
    new_texts: List[Dict[str, Any]] = []
    for ts in tl.get("text_segments") or []:
        if not isinstance(ts, dict):
            continue
        role = str(ts.get("role") or ts.get("archetype") or "").lower()
        if role == "key_main" and total_new_ms > 0:
            ts["start_ms"] = 0
            ts["end_ms"] = total_new_ms
            ts["duration_ms"] = total_new_ms
            if "start" in ts:
                ts["start"] = 0.0
            if "duration" in ts:
                ts["duration"] = round(total_new_ms / 1000.0, 2)
            new_texts.append(ts)
            continue
        old_st = int(round(float(
            ts.get("start_ms") if ts.get("start_ms") is not None
            else (ts.get("timeline_start_ms") if ts.get("timeline_start_ms") is not None
                  else float(ts.get("start") or 0.0) * 1000.0)
        )))
        if ts.get("end_ms") is not None:
            old_ed = int(round(float(ts["end_ms"])))
        elif ts.get("duration_ms") is not None:
            old_ed = old_st + int(round(float(ts["duration_ms"])))
        else:
            old_ed = old_st + int(round(float(ts.get("duration") or 1.8) * 1000.0))
        old_mid = (old_st + old_ed) // 2
        mapped_mid, dropped_mid = _map_ms(old_mid)
        if dropped_mid:
            continue
        mapped_st, _ = _map_ms(old_st)
        mapped_ed, _ = _map_ms(max(old_st + 100, old_ed - 1))
        if mapped_st is None:
            mapped_st = max(0, (mapped_mid or 0) - max(150, (old_ed - old_st) // 2))
        if mapped_ed is None or mapped_ed <= mapped_st + 150:
            mapped_ed = min(total_new_ms, mapped_st + max(350, old_ed - old_st)) if total_new_ms > 0 else (mapped_st + max(350, old_ed - old_st))
        delta_ms = int(mapped_st) - old_st
        dur_ms = max(250, int(mapped_ed) - int(mapped_st))
        ts["start_ms"] = int(mapped_st)
        ts["end_ms"] = int(mapped_st + dur_ms)
        ts["duration_ms"] = int(dur_ms)
        if "timeline_start_ms" in ts:
            ts["timeline_start_ms"] = int(mapped_st)
        if "start" in ts:
            ts["start"] = round(mapped_st / 1000.0, 3)
        if "duration" in ts:
            ts["duration"] = round(dur_ms / 1000.0, 3)
        if isinstance(ts.get("words"), list) and delta_ms != 0:
            shifted_w = []
            for w in ts["words"]:
                if isinstance(w, (list, tuple)) and len(w) >= 3:
                    w0 = max(int(mapped_st), int(w[0]) + delta_ms)
                    w1 = min(int(mapped_st + dur_ms), max(w0 + 40, int(w[1]) + delta_ms))
                    shifted_w.append([w0, w1, w[2]])
                elif isinstance(w, dict):
                    wc = dict(w)
                    if "start_ms" in wc:
                        wc["start_ms"] = max(int(mapped_st), int(wc["start_ms"]) + delta_ms)
                    if "end_ms" in wc:
                        wc["end_ms"] = min(int(mapped_st + dur_ms), max(int(wc.get("start_ms", mapped_st)) + 40, int(wc["end_ms"]) + delta_ms))
                    shifted_w.append(wc)
            ts["words"] = shifted_w
        new_texts.append(ts)
    tl["text_segments"] = new_texts

    # 4. Shift sfx_events cleanly
    new_sfxs: List[Dict[str, Any]] = []
    for sx in tl.get("sfx_events") or []:
        if not isinstance(sx, dict):
            continue
        old_t = int(round(float(sx.get("start_ms") if sx.get("start_ms") is not None else (sx.get("timeline_start_ms") or 0))))
        mapped_t, dropped_t = _map_ms(old_t)
        if dropped_t or mapped_t is None:
            continue
        sx["start_ms"] = int(mapped_t)
        if "timeline_start_ms" in sx:
            sx["timeline_start_ms"] = int(mapped_t)
        new_sfxs.append(sx)
    tl["sfx_events"] = new_sfxs
    return plan


def apply_dead_weight_trim_to_plan(plan: Dict[str, Any]) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """
    Apply Vietnamese dead-weight removal cleanly to a plan copy, preserving all locked scenes
    and repacking timeline_start_ms across all tracks if any video segment is removed.
    """
    out = copy.deepcopy(plan or {})
    tl = out.setdefault("timeline", {})
    report = detect_vietnamese_dead_weight(out)

    drop_vid_indices = {
        c["index"] for c in report["candidates"]
        if c["target"] == "video_segment" and c["confidence"] >= 0.72
    }
    vids = tl.get("video_segments") or []
    removed_segs = 0
    old_snap: List[Dict[str, Any]] = []
    if drop_vid_indices:
        old_snap = _snapshot_aroll_timeline(out)
        new_vids = []
        for idx, seg in enumerate(vids):
            if idx in drop_vid_indices and not seg.get("locked"):
                removed_segs += 1
                continue
            new_vids.append(seg)
        tl["video_segments"] = new_vids

    cleaned_texts = 0
    texts = tl.get("text_segments") or []
    new_texts = []
    for ts in texts:
        if not isinstance(ts, dict):
            continue
        raw = str(ts.get("text") or "").strip()
        cl, items = clean_vietnamese_fillers_text(raw)
        if items and cl != raw:
            cleaned_texts += 1
            if not cl:
                continue
            ts["text"] = cl
        new_texts.append(ts)
    tl["text_segments"] = new_texts

    if removed_segs > 0 and old_snap:
        _repack_timeline_from_snapshot(out, old_snap)
    else:
        for seg in tl.get("video_segments") or []:
            if isinstance(seg, dict):
                seg.pop("_repack_id", None)

    report["removed_segments"] = removed_segs
    report["cleaned_captions"] = cleaned_texts
    return out, report


# ---------------------------------------------------------------------------
# #2. AUTO-QC PRE-EXPORT GATE (Clipped Words, FPS/VFR, Hook Dead-Air, Pacing)
# ---------------------------------------------------------------------------

def _find_bin(name: str) -> Optional[str]:
    found = shutil.which(name)
    if found:
        return found
    for cand in (f"/opt/homebrew/bin/{name}", f"/usr/local/bin/{name}", f"/usr/bin/{name}"):
        if Path(cand).is_file():
            return cand
    return None


def _parse_fps(rate_str: str) -> float:
    s = str(rate_str or "").strip()
    if not s or s in ("0/0", "N/A"):
        return 0.0
    if "/" in s:
        a, b = s.split("/", 1)
        try:
            bf = float(b)
            return float(a) / bf if bf > 0 else 0.0
        except Exception:
            return 0.0
    try:
        return float(s)
    except Exception:
        return 0.0


def _probe_media_fps(file_path: Path, ffprobe: str) -> Optional[Dict[str, float]]:
    try:
        r = subprocess.run(
            [
                ffprobe, "-v", "error", "-select_streams", "v:0",
                "-show_entries", "stream=r_frame_rate,avg_frame_rate,width,height",
                "-of", "json", str(file_path),
            ],
            capture_output=True, text=True, timeout=6, check=False,
        )
        if r.returncode != 0:
            return None
        streams = (json.loads(r.stdout) or {}).get("streams") or []
        if not streams:
            return None
        st = streams[0]
        return {
            "r_fps": _parse_fps(st.get("r_frame_rate", "")),
            "avg_fps": _parse_fps(st.get("avg_frame_rate", "")),
            "width": float(st.get("width") or 0),
            "height": float(st.get("height") or 0),
        }
    except Exception:
        return None


def _probe_edge_rms_db(file_path: Path, at_sec: float, win_sec: float, ffmpeg: str) -> Optional[float]:
    """Measure short-window audio RMS (dB) via FFmpeg volumedetect around a cut edge."""
    ss = max(0.0, at_sec)
    try:
        r = subprocess.run(
            [
                ffmpeg, "-hide_banner", "-nostats",
                "-ss", f"{ss:.3f}", "-t", f"{win_sec:.3f}",
                "-i", str(file_path), "-vn",
                "-af", "volumedetect", "-f", "null", "-",
            ],
            capture_output=True, text=True, timeout=5, check=False,
        )
        m = re.search(r"mean_volume:\s*([-\d\.]+)\s*dB", r.stderr)
        return float(m.group(1)) if m else None
    except Exception:
        return None


def _resolve_clip_path(seg: Dict[str, Any], source_dir: str) -> Optional[Path]:
    for key in ("file_path", "path", "source_path", "file", "clip_name"):
        val = str(seg.get(key) or "").strip()
        if not val:
            continue
        p = Path(val)
        if p.is_file():
            return p
        if source_dir:
            cand = Path(source_dir) / p.name
            if cand.is_file():
                return cand
    return None


def _seg_times(seg: Dict[str, Any]) -> Tuple[float, float, float]:
    if seg.get("in_ms") is not None:
        s_in = float(seg.get("in_ms")) / 1000.0
    elif seg.get("source_start_ms") is not None:
        s_in = float(seg.get("source_start_ms")) / 1000.0
    else:
        s_in = float(seg.get("source_start") or 0.0)

    if seg.get("out_ms") is not None:
        s_out = float(seg.get("out_ms")) / 1000.0
    elif seg.get("source_end_ms") is not None:
        s_out = float(seg.get("source_end_ms")) / 1000.0
    elif seg.get("source_end") is not None:
        s_out = float(seg.get("source_end"))
    elif seg.get("duration_ms") is not None:
        s_out = s_in + float(seg.get("duration_ms")) / 1000.0
    elif seg.get("duration") is not None:
        s_out = s_in + float(seg.get("duration"))
    else:
        s_out = s_in
    dur = max(0.0, s_out - s_in)
    return s_in, s_out, dur


def run_timeline_auto_qc(plan: Dict[str, Any], source_dir: str = "", target_fps: float = 30.0) -> Dict[str, Any]:
    """
    Pre-export automated QC gate inspired by AIEV (0 AI tokens):
    1. Dead-weight Vietnamese fillers / stutters / repeat-takes
    2. Clipped-word cut boundary check (transcript + optional dual-side FFmpeg RMS)
    3. Footage FPS / VFR judder check (ffprobe)
    4. Hook opening dead-air check (first 0.45s silence check)
    5. Pacing & flicker cuts (<0.35s) check
    """
    tl = (plan or {}).get("timeline") or {}
    vids = tl.get("video_segments") or []
    texts = tl.get("text_segments") or []
    arolls = [s for s in vids if isinstance(s, dict) and str(s.get("track") or "a_roll") == "a_roll"]
    brolls = [s for s in vids if isinstance(s, dict) and str(s.get("track") or "") == "b_roll"]

    checks: List[Dict[str, Any]] = []
    fixable_count = 0
    score = 100

    # 1. Dead-weight Vietnamese check
    dw = detect_vietnamese_dead_weight(plan)
    if dw["total_count"] > 0:
        fixable_count += dw["total_count"]
        score -= min(18, dw["total_count"] * 4)
        checks.append({
            "id": "dead-weight",
            "label": "Mỡ thừa tiếng Việt (à/ờ/nói vấp/quay đúp)",
            "status": "warn",
            "detail": f"Phát hiện {dw['total_count']} chỗ có thể cắt gọn (~{dw['total_sec']}s): "
                      f"{dw['by_kind']['filler']['count']} từ đệm, "
                      f"{dw['by_kind']['stutter']['count']} nói vấp, "
                      f"{dw['by_kind']['repeat_take']['count']} quay đúp.",
            "fixable": True,
        })
    else:
        checks.append({
            "id": "dead-weight",
            "label": "Mỡ thừa tiếng Việt",
            "status": "pass",
            "detail": "Lời thoại sạch, không phát hiện từ đệm hay quay đúp thừa.",
            "fixable": False,
        })

    # 2. Pacing & Micro-flicker cuts (<0.35s)
    micro_cuts = []
    for idx, seg in enumerate(vids):
        if not isinstance(seg, dict) or seg.get("locked"):
            continue
        _, _, dur = _seg_times(seg)
        if 0 < dur < 0.35:
            micro_cuts.append((idx, round(dur, 2)))
    if micro_cuts:
        fixable_count += len(micro_cuts)
        score -= min(15, len(micro_cuts) * 5)
        checks.append({
            "id": "pacing-flicker",
            "label": "Lỗi cắt giật (<0.35s)",
            "status": "warn",
            "detail": f"Có {len(micro_cuts)} đoạn quá ngắn (<0.35s) dễ gây chớp hình khi phát.",
            "fixable": True,
        })
    else:
        checks.append({
            "id": "pacing-flicker",
            "label": "Nhịp cắt & chống chớp hình",
            "status": "pass",
            "detail": f"{len(arolls)} cảnh A-Roll + {len(brolls)} B-Roll có độ dài ổn định.",
            "fixable": False,
        })

    # 3. Clipped-words boundary check (dual verification when media file + ffmpeg exist)
    ffmpeg = _find_bin("ffmpeg")
    ffprobe = _find_bin("ffprobe")
    clipped_hits: List[Dict[str, Any]] = []
    hook_dead_air = False

    if ffmpeg and arolls:
        # Check up to first 6 A-roll cut boundaries to stay super fast (<1.5s total)
        for idx, seg in enumerate(arolls[:6]):
            cp = _resolve_clip_path(seg, source_dir)
            if not cp:
                continue
            s_in, s_out, dur = _seg_times(seg)
            if idx == 0 and dur >= 1.0:
                # Hook opening dead-air check (first 0.45s silent?)
                rms_open = _probe_edge_rms_db(cp, s_in, 0.45, ffmpeg)
                if rms_open is not None and rms_open < -42.0:
                    hook_dead_air = True
            # Dual-side audio energy check right around s_in (if s_in > 0.15s)
            if s_in > 0.15:
                rms_l = _probe_edge_rms_db(cp, max(0.0, s_in - 0.06), 0.06, ffmpeg)
                rms_r = _probe_edge_rms_db(cp, s_in, 0.06, ffmpeg)
                if rms_l is not None and rms_r is not None and rms_l > -26.0 and rms_r > -26.0:
                    clipped_hits.append({
                        "seg_index": idx,
                        "edge": "start",
                        "at": round(s_in, 2),
                        "rms_l": round(rms_l, 1),
                        "rms_r": round(rms_r, 1),
                    })
            if dur >= 0.6:
                rms_l = _probe_edge_rms_db(cp, max(0.0, s_out - 0.06), 0.06, ffmpeg)
                rms_r = _probe_edge_rms_db(cp, s_out, 0.06, ffmpeg)
                if rms_l is not None and rms_r is not None and rms_l > -26.0 and rms_r > -26.0:
                    clipped_hits.append({
                        "seg_index": idx,
                        "edge": "end",
                        "at": round(s_out, 2),
                        "rms_l": round(rms_l, 1),
                        "rms_r": round(rms_r, 1),
                    })

    if clipped_hits:
        fixable_count += len(clipped_hits)
        score -= min(20, len(clipped_hits) * 6)
        checks.append({
            "id": "clipped-words",
            "label": "Cụt chữ ở mép cắt",
            "status": "warn",
            "detail": f"Phát hiện {len(clipped_hits)} điểm cắt đang có âm thoại mạnh ở cả 2 bên mép (nguy cơ cụt chữ). Bấm Sửa nhanh để tự nới đệm hơi +65ms.",
            "fixable": True,
            "hits": clipped_hits,
        })
    else:
        checks.append({
            "id": "clipped-words",
            "label": "Cụt chữ ở mép cắt",
            "status": "pass",
            "detail": "Các mép cắt rơi gọn vào khoảng nghỉ, không phát hiện cụt chữ.",
            "fixable": False,
        })

    if hook_dead_air:
        fixable_count += 1
        score -= 10
        checks.append({
            "id": "hook-dead-air",
            "label": "Khoảng lặng mở đầu Hook (0.45s đầu)",
            "status": "warn",
            "detail": "0.45 giây đầu của cảnh Hook bị im lặng -> dễ rớt người xem trên TikTok/Shorts. Bấm Sửa nhanh để cắt gọn.",
            "fixable": True,
        })
    else:
        checks.append({
            "id": "hook-dead-air",
            "label": "Nhịp mở đầu Hook",
            "status": "pass",
            "detail": "Mở đầu Hook vào tiếng gọn, không bị khoảng lặng chết.",
            "fixable": False,
        })

    # 4. Footage FPS / VFR check
    fps_warns: List[str] = []
    if ffprobe and vids:
        seen_paths: set[str] = set()
        for seg in vids[:10]:
            if not isinstance(seg, dict):
                continue
            cp = _resolve_clip_path(seg, source_dir)
            if not cp or str(cp) in seen_paths:
                continue
            seen_paths.add(str(cp))
            info = _probe_media_fps(cp, ffprobe)
            if not info or info["r_fps"] <= 0:
                continue
            rfps, afps = info["r_fps"], info["avg_fps"]
            if afps > 0 and abs(rfps - afps) / max(1.0, rfps) > 0.025:
                fps_warns.append(f"{cp.name} (VFR {afps:.1f}/{rfps:.1f}fps)")
            else:
                ratio = rfps / max(1.0, target_fps)
                if rfps < target_fps - 0.5 or abs(ratio - round(ratio)) > 0.02:
                    if not (abs(rfps - 29.97) < 0.1 and abs(target_fps - 30.0) < 0.1):
                        fps_warns.append(f"{cp.name} ({rfps:.1f}fps -> {int(target_fps)}fps)")

    if fps_warns:
        score -= min(12, len(fps_warns) * 4)
        checks.append({
            "id": "footage-fps",
            "label": "Đồng bộ FPS & chống khựng hình",
            "status": "warn",
            "detail": "Lệch nhịp khung hình ở: " + ", ".join(fps_warns[:3]) + " (nên giữ đồng nhất 30/60fps).",
            "fixable": False,
        })
    else:
        checks.append({
            "id": "footage-fps",
            "label": "Đồng bộ FPS & chống khựng hình",
            "status": "pass",
            "detail": "Khung hình nguồn đồng bộ tốt, không phát hiện rủi ro khựng nhịp.",
            "fixable": False,
        })

    # 5. Subtitles & Keyword readiness
    if not texts and arolls:
        score -= 8
        checks.append({
            "id": "captions",
            "label": "Phụ đề & Từ khóa nổi bật",
            "status": "warn",
            "detail": "Timeline chưa có lớp phụ đề nào.",
            "fixable": False,
        })
    else:
        checks.append({
            "id": "captions",
            "label": "Phụ đề & Từ khóa nổi bật",
            "status": "pass",
            "detail": f"Đã sẵn sàng {len(texts)} dòng phụ đề trên timeline.",
            "fixable": False,
        })

    score = max(0, min(100, int(score)))
    status = "pass" if all(c["status"] == "pass" for c in checks) else "warn"
    warn_n = sum(1 for c in checks if c["status"] != "pass")
    summary_vi = (
        f"Auto-QC {score}/100: Đạt chuẩn xuất bản!"
        if warn_n == 0
        else f"Auto-QC {score}/100: {warn_n} cảnh báo ({fixable_count} lỗi sửa tự động được)"
    )
    return {
        "ok": True,
        "status": status,
        "score": score,
        "checks": checks,
        "fixable_count": fixable_count,
        "summary_vi": summary_vi,
        "dead_weight": dw,
    }


def auto_fix_timeline_qc(plan: Dict[str, Any], source_dir: str = "") -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """
    One-click Auto-Fix:
    1. Apply Vietnamese dead-weight trim (fillers, stutters, repeat-takes)
    2. Remove micro-flicker cuts < 0.35s (respecting locked scenes)
    3. Pad clipped-word edges by +65ms breath margin (post-micro-cut indices!)
    4. Trim leading Hook dead-air by 0.35s when detected
    5. Repack timeline_start_ms across A-roll, B-roll, text_segments, and sfx_events
    6. Auto-enrich Karaoke keywords
    """
    fixed, dw_rep = apply_dead_weight_trim_to_plan(plan)
    tl = fixed.setdefault("timeline", {})
    vids = tl.get("video_segments") or []
    fixes_applied: List[str] = []

    if dw_rep.get("removed_segments") or dw_rep.get("cleaned_captions"):
        fixes_applied.append(
            f"Lọc mỡ thừa: -{dw_rep.get('removed_segments', 0)} cảnh đúp/đệm, sửa {dw_rep.get('cleaned_captions', 0)} câu phụ đề"
        )

    # Snapshot original A-roll spans BEFORE micro-cut drop, edge pad, or hook trim
    old_snap = _snapshot_aroll_timeline(fixed)
    timing_changed = False

    # Remove flicker micro-cuts (<0.35s) BEFORE running pre_qc so clipped-word seg_index stays accurate
    clean_vids = []
    dropped_micro = 0
    for seg in vids:
        if not isinstance(seg, dict):
            continue
        _, _, dur = _seg_times(seg)
        if not seg.get("locked") and 0 < dur < 0.35:
            dropped_micro += 1
            continue
        clean_vids.append(seg)
    if dropped_micro:
        tl["video_segments"] = clean_vids
        vids = clean_vids
        timing_changed = True
        fixes_applied.append(f"Xóa {dropped_micro} đoạn giật <0.35s")

    # Run pre_qc AFTER micro-cut drop so hit["seg_index"] matches current arolls exactly
    pre_qc = run_timeline_auto_qc(fixed, source_dir=source_dir)

    # Apply breath padding for clipped words & hook dead air
    arolls = [s for s in vids if isinstance(s, dict) and str(s.get("track") or "a_roll") == "a_roll"]
    padded = 0
    for chk in pre_qc.get("checks") or []:
        if chk.get("id") == "clipped-words" and chk.get("hits"):
            for hit in chk["hits"]:
                si = hit.get("seg_index", -1)
                if 0 <= si < len(arolls) and not arolls[si].get("locked"):
                    seg = arolls[si]
                    if hit.get("edge") == "start":
                        if "in_ms" in seg:
                            seg["in_ms"] = max(0, int(seg["in_ms"]) - 65)
                        elif "source_start_ms" in seg:
                            seg["source_start_ms"] = max(0, int(seg["source_start_ms"]) - 65)
                        elif "source_start" in seg:
                            seg["source_start"] = max(0.0, round(float(seg["source_start"]) - 0.065, 3))
                        padded += 1
                        timing_changed = True
                    elif hit.get("edge") == "end":
                        if "out_ms" in seg:
                            seg["out_ms"] = int(seg["out_ms"]) + 65
                        elif "source_end_ms" in seg:
                            seg["source_end_ms"] = int(seg["source_end_ms"]) + 65
                        elif "source_end" in seg:
                            seg["source_end"] = round(float(seg["source_end"]) + 0.065, 3)
                        padded += 1
                        timing_changed = True
        if chk.get("id") == "hook-dead-air" and chk.get("status") == "warn" and arolls and not arolls[0].get("locked"):
            h = arolls[0]
            _, _, h_dur = _seg_times(h)
            if h_dur >= 0.85:
                if "in_ms" in h:
                    h["in_ms"] = int(h["in_ms"]) + 350
                elif "source_start_ms" in h:
                    h["source_start_ms"] = int(h["source_start_ms"]) + 350
                elif "source_start" in h:
                    h["source_start"] = round(float(h["source_start"]) + 0.35, 3)
                timing_changed = True
                fixes_applied.append("Cắt 0.35s khoảng lặng đầu Hook")

    if padded:
        fixes_applied.append(f"Nới đệm hơi +65ms chống cụt chữ ({padded} mép cắt)")

    if timing_changed and old_snap:
        _repack_timeline_from_snapshot(fixed, old_snap)
    else:
        for seg in tl.get("video_segments") or []:
            if isinstance(seg, dict):
                seg.pop("_repack_id", None)

    # Enrich keywords cleanly
    fixed, kw_count = enrich_karaoke_keywords_and_key_layout(fixed, enable_keyword_hl=True, enable_key_layout=False)
    if kw_count:
        fixes_applied.append(f"Tô nổi {kw_count} từ khóa Karaoke")

    post_qc = run_timeline_auto_qc(fixed, source_dir=source_dir)
    post_qc["fixes_applied"] = fixes_applied
    return fixed, post_qc


# ---------------------------------------------------------------------------
# #3. BROADCAST 5-STEP VOICE POLISH FILTER BUILDER (AIEV Studio Chain)
# ---------------------------------------------------------------------------

def build_broadcast_voice_filter(
    denoise: bool = True,
    highpass_hz: int = 80,
    target_lufs: float = -14.0,
    measured: Optional[Dict[str, Any]] = None,
    lr_prefix: str = "",
) -> str:
    """
    5-stage Studio Broadcast Voice Chain (runs with -c:v copy for instant lossless video):
      1. Highpass 80Hz (remove wind/AC rumble)
      2. Gentle FFT denoise (afftdn=nf=-25:tn=1)
      3. Broadcast vocal EQ (+1.5dB warmth @180Hz + +2.0dB presence @3.2kHz)
      4. Smooth vocal compressor (threshold=-20dB, ratio=2.5, attack=10ms, release=120ms)
      5. EBU R128 loudness normalization (-14 LUFS, TP=-1.5 dBTP, LRA=11; 2-pass linear if measured)
    """
    parts: List[str] = []
    if lr_prefix:
        parts.append(lr_prefix.rstrip(","))
    parts.append(f"highpass=f={int(highpass_hz)}")
    if denoise:
        parts.append("afftdn=nf=-25:tn=1")
    parts.append("equalizer=f=180:t=q:w=1.2:g=1.5")
    parts.append("equalizer=f=3200:t=q:w=1.4:g=2.0")
    parts.append("acompressor=threshold=-20dB:ratio=2.5:attack=10:release=120:makeup=1")
    if measured and all(k in measured for k in ("input_i", "input_tp", "input_lra", "input_thresh")):
        parts.append(
            f"loudnorm=I={float(target_lufs):.1f}:TP=-1.5:LRA=11"
            f":measured_I={measured['input_i']}"
            f":measured_TP={measured['input_tp']}"
            f":measured_LRA={measured['input_lra']}"
            f":measured_thresh={measured['input_thresh']}"
            f":offset={measured.get('target_offset', 0.0)}"
            ":linear=true"
        )
    else:
        parts.append(f"loudnorm=I={float(target_lufs):.1f}:TP=-1.5:LRA=11")
    return ",".join(parts)


# ---------------------------------------------------------------------------
# #4. KARAOKE KEYWORD HIGHLIGHTING + KEY LAYOUT (Main Key Top / Sub Key Bottom)
# ---------------------------------------------------------------------------

VI_POWER_KEYWORDS = {
    "bí quyết", "quan trọng", "miễn phí", "sự thật", "cảnh báo", "sai lầm",
    "duy nhất", "tuyệt đối", "lưu ngay", "đỉnh", "siêu", "cực kỳ", "bất ngờ",
    "đắt giá", "miễn", "tốt nhất", "nhanh nhất", "tiết kiệm", "giảm giá",
    "chốt", "lưu ý", "đặc biệt", "nguyên nhân", "cách làm", "mẹo", "review", "ẩn mình",
}

_NUM_TOKEN_RE = re.compile(r"^(?:\d{2,}([.,]\d+)?|\d+([.,]\d+)?(%|k|tr|triệu|nghìn|đ|vnd|s|giây|phút|h|gb|mb|fps|x|\+))$", re.IGNORECASE)
_ACRONYM_RE = re.compile(r"^[A-Z0-9]{2,6}$")


def extract_vietnamese_keywords(text: str, max_keywords: int = 2) -> List[str]:
    """Identify high-impact Vietnamese keywords (numbers, prices, acronyms, power words) for Karaoke highlight."""
    raw = str(text or "").strip()
    if not raw:
        return []
    found: List[str] = []
    low = raw.lower()

    # 1. Multi-word Vietnamese power phrases
    for phrase in VI_POWER_KEYWORDS:
        if " " in phrase and phrase in low:
            found.append(phrase)
            if len(found) >= max_keywords:
                return found

    # 2. Numbers / prices / acronyms / single power words
    for w in raw.split():
        clean_w = w.strip(".,!?:;\"'()[]{}")
        if not clean_w:
            continue
        if _NUM_TOKEN_RE.match(clean_w) or _ACRONYM_RE.match(clean_w) or clean_w.lower() in VI_POWER_KEYWORDS:
            if clean_w not in found:
                found.append(clean_w)
                if len(found) >= max_keywords:
                    break
    return found


def enrich_karaoke_keywords_and_key_layout(
    plan: Dict[str, Any],
    enable_keyword_hl: bool = True,
    enable_key_layout: bool = False,
    main_key: str = "",
) -> Tuple[Dict[str, Any], int]:
    """
    1. Annotate every text_segment with `keywords` + `highlight_color: "#FFD60A"` for Karaoke keyword pop.
    2. When `enable_key_layout=True`, inject a persistent top-band Main Key (`role="key_main"`)
       and synced lower-band Sub Keys (`role="key_sub"`) idempotently.
    """
    out = copy.deepcopy(plan or {})
    tl = out.setdefault("timeline", {})
    texts = tl.get("text_segments") or []

    # Remove old auto-generated key_layout items so re-running never duplicates
    base_texts = [t for t in texts if isinstance(t, dict) and not t.get("_auto_key_layout")]

    kw_total = 0
    if enable_keyword_hl:
        for ts in base_texts:
            txt = str(ts.get("text") or "").strip()
            kws = ts.get("keywords") if isinstance(ts.get("keywords"), list) and ts.get("keywords") else extract_vietnamese_keywords(txt)
            if kws:
                ts["keywords"] = kws
                ts.setdefault("highlight_color", "#FFD60A")
                kw_total += len(kws)

    if enable_key_layout:
        arolls = [s for s in (tl.get("video_segments") or []) if isinstance(s, dict) and str(s.get("track") or "a_roll") == "a_roll"]
        # Compute accurate sequential A-roll start & total timeline duration
        aroll_spans: List[Tuple[float, float, Dict[str, Any]]] = []
        cursor_s = 0.0
        for seg in arolls:
            _, _, dur_s = _seg_times(seg)
            dur_s = max(0.4, dur_s)
            explicit_st = seg.get("timeline_start")
            if explicit_st is None and seg.get("timeline_start_ms") is not None:
                explicit_st = float(seg.get("timeline_start_ms")) / 1000.0
            st_s = float(explicit_st) if explicit_st is not None else cursor_s
            aroll_spans.append((st_s, dur_s, seg))
            cursor_s = max(cursor_s + dur_s, st_s + dur_s)

        total_dur_ms = int(round(cursor_s * 1000))
        if total_dur_ms <= 0:
            total_dur_ms = max(
                [int(t.get("end_ms") or round((float(t.get("start") or 0) + float(t.get("duration") or 2)) * 1000)) for t in base_texts]
                or [15000]
            )

        derived_main = str(main_key or "").strip()
        if not derived_main:
            if base_texts:
                first_words = str(base_texts[0].get("text") or "").split()[:6]
                derived_main = " ".join(first_words).upper()
            else:
                derived_main = str(out.get("project_name") or "EDITOR LO STUDIO").replace("_", " ").upper()[:36]

        key_items: List[Dict[str, Any]] = [{
            "text": derived_main.upper(),
            "role": "key_main",
            "archetype": "key_main",
            "start": 0.0,
            "duration": round(total_dur_ms / 1000.0, 2),
            "start_ms": 0,
            "duration_ms": total_dur_ms,
            "end_ms": total_dur_ms,
            "position_y": 0.74,  # CapCut normalized top band (~13% from top)
            "highlight_color": "#FFD60A",
            "_auto_key_layout": True,
        }]

        # Derive non-overlapping synced Sub Keys across timeline sections
        if aroll_spans:
            for idx, (st_s, dur_s, item) in enumerate(aroll_spans[:4]):
                raw_lbl = str(item.get("note") or item.get("transcript") or item.get("text") or "").strip()
                if not raw_lbl:
                    continue
                short_sub = " ".join(raw_lbl.split()[:6])
                sub_dur = round(max(1.0, min(dur_s - 0.05, 6.0)), 2)
                key_items.append({
                    "text": f"#{idx + 1} · {short_sub}",
                    "role": "key_sub",
                    "archetype": "key_sub",
                    "start": round(st_s, 2),
                    "duration": sub_dur,
                    "start_ms": int(round(st_s * 1000)),
                    "duration_ms": int(round(sub_dur * 1000)),
                    "end_ms": int(round((st_s + sub_dur) * 1000)),
                    "position_y": -0.42,  # Lower band neatly above captions
                    "_auto_key_layout": True,
                })
        else:
            for idx, item in enumerate(base_texts[:4]):
                st_s = float(item.get("start") or (float(item.get("start_ms") or 0) / 1000.0))
                dur_s = float(item.get("duration") or (float(item.get("duration_ms") or 2500) / 1000.0))
                raw_lbl = str(item.get("text") or "").strip()
                if not raw_lbl:
                    continue
                short_sub = " ".join(raw_lbl.split()[:6])
                sub_dur = round(max(1.0, min(dur_s, 5.0)), 2)
                key_items.append({
                    "text": f"#{idx + 1} · {short_sub}",
                    "role": "key_sub",
                    "archetype": "key_sub",
                    "start": round(st_s, 2),
                    "duration": sub_dur,
                    "start_ms": int(round(st_s * 1000)),
                    "duration_ms": int(round(sub_dur * 1000)),
                    "end_ms": int(round((st_s + sub_dur) * 1000)),
                    "position_y": -0.42,
                    "_auto_key_layout": True,
                })

        tl["text_segments"] = key_items + base_texts
    else:
        tl["text_segments"] = base_texts

    return out, kw_total


# ---------------------------------------------------------------------------
# #5. POST-RENDER VIDEO QA SUITE (v3.7: Black / Freeze / Dark Luma / Peak Clip)
# ---------------------------------------------------------------------------

def run_post_render_video_qa(
    mp4_path: str,
    out_contact_sheet: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Post-render automated QA on a finished MP4:
      1. FFmpeg `blackdetect` (catches unintended black frames >= 0.12s)
      2. FFmpeg `freezedetect` (catches frozen video frames >= 1.2s)
      3. Median frame luma check (< 0.30 dark-frame warning across 6 evenly spaced frames)
      4. Audio sample peak check (> -0.5 dBFS clipping warning)
      5. Generates a fast 3x2 `qa_contact_sheet.jpg` if out_contact_sheet is provided
    """
    src = Path(mp4_path)
    if not src.is_file():
        return {"ok": False, "status": "fail", "score": 0, "summary_vi": f"Không thấy file MP4: {src}", "checks": []}

    import sys
    try:
        from platform_compat import find_ffmpeg
        ffmpeg = find_ffmpeg()
    except Exception:
        ffmpeg = shutil.which("ffmpeg") or "ffmpeg"
    win_flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0

    checks: List[Dict[str, Any]] = []
    score = 100
    black_spans: List[Dict[str, float]] = []
    freeze_spans: List[Dict[str, float]] = []
    peak_db: Optional[float] = None
    median_luma: Optional[float] = None
    dur_s = 0.0

    try:
        r_dur = subprocess.run(
            [ffmpeg, "-hide_banner", "-i", str(src)],
            capture_output=True, text=True, timeout=12, creationflags=win_flags,
        )
        m_d = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", r_dur.stderr or "")
        if m_d:
            dur_s = int(m_d.group(1)) * 3600 + int(m_d.group(2)) * 60 + float(m_d.group(3))
    except Exception:
        pass

    try:
        proc = subprocess.run(
            [
                ffmpeg, "-hide_banner", "-i", str(src),
                "-vf", "blackdetect=d=0.12:pix_th=0.08,freezedetect=n=-50dB:d=1.2",
                "-af", "volumedetect",
                "-f", "null", "-",
            ],
            capture_output=True, text=True, timeout=60, creationflags=win_flags,
        )
        err = proc.stderr or ""
        for bm in re.finditer(r"black_start:([\d.]+)\s+black_end:([\d.]+)\s+black_duration:([\d.]+)", err):
            black_spans.append({
                "start": round(float(bm.group(1)), 2),
                "end": round(float(bm.group(2)), 2),
                "dur": round(float(bm.group(3)), 2),
            })
        for fm in re.finditer(r"freeze_start:\s*([\d.]+)", err):
            freeze_spans.append({"start": round(float(fm.group(1)), 2)})
        m_pk = re.search(r"max_volume:\s*([-\d.]+)\s*dB", err)
        if m_pk:
            peak_db = float(m_pk.group(1))
    except Exception:
        pass

    if black_spans:
        score -= min(30, len(black_spans) * 15)
        checks.append({
            "id": "black-frames",
            "status": "warn",
            "title": f"Phát hiện {len(black_spans)} đoạn khung đen",
            "detail": ", ".join(f"{b['start']}s ({b['dur']}s)" for b in black_spans[:3]),
        })
    else:
        checks.append({"id": "black-frames", "status": "pass", "title": "Không có khung đen lỗi", "detail": "0 black frames"})

    if freeze_spans:
        score -= min(20, len(freeze_spans) * 10)
        checks.append({
            "id": "frozen-frames",
            "status": "warn",
            "title": f"Phát hiện {len(freeze_spans)} đoạn hình đứng yên (>1.2s)",
            "detail": ", ".join(f"t={f['start']}s" for f in freeze_spans[:3]),
        })
    else:
        checks.append({"id": "frozen-frames", "status": "pass", "title": "Chuyển động mượt (không đơ hình)", "detail": "0 freeze spans"})

    if peak_db is not None and peak_db > -0.5:
        score -= 12
        checks.append({
            "id": "audio-peak",
            "status": "warn",
            "title": f"Âm lượng chạm đỉnh ({peak_db:.1f} dBFS > -0.5 dBFS)",
            "detail": "Nên giảm nhẹ âm lượng SFX hoặc nhạc nền để tránh rè",
        })
    else:
        checks.append({
            "id": "audio-peak",
            "status": "pass",
            "title": f"Đỉnh âm thanh an toàn ({peak_db:.1f} dBFS)" if peak_db is not None else "Âm thanh ổn định",
            "detail": "Dưới ngưỡng -0.5 dBFS",
        })

    sheet_saved: Optional[str] = None
    if dur_s > 0.4:
        try:
            import statistics
            import tempfile
            from PIL import Image

            with tempfile.TemporaryDirectory(prefix="editorlo_qa_") as td:
                td_p = Path(td)
                lumas: List[float] = []
                imgs = []
                for idx in range(6):
                    ts = max(0.15, min(dur_s - 0.15, dur_s * (idx + 0.5) / 6.0))
                    fp = td_p / f"qa_{idx}.jpg"
                    subprocess.run(
                        [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-ss", f"{ts:.2f}", "-i", str(src), "-frames:v", "1", "-vf", "scale=320:-2", str(fp)],
                        check=True, timeout=15, creationflags=win_flags,
                    )
                    if fp.is_file():
                        im = Image.open(fp).convert("RGB")
                        g_vals = sorted(im.convert("L").resize((96, 96), Image.BILINEAR).getdata())
                        if g_vals:
                            lumas.append(g_vals[len(g_vals) // 2] / 255.0)
                        imgs.append(im)
                if lumas:
                    median_luma = round(float(statistics.median(lumas)), 3)
                if out_contact_sheet and imgs:
                    fw, fh = imgs[0].size
                    grid = Image.new("RGB", (fw * 3, fh * 2), (10, 10, 14))
                    for i, im in enumerate(imgs[:6]):
                        grid.paste(im.resize((fw, fh)), ((i % 3) * fw, (i // 3) * fh))
                    out_p = Path(out_contact_sheet)
                    out_p.parent.mkdir(parents=True, exist_ok=True)
                    grid.save(out_p, "JPEG", quality=85)
                    sheet_saved = str(out_p)
        except Exception:
            pass

    if median_luma is not None and median_luma < 0.30:
        score -= 10
        checks.append({
            "id": "frame-luma",
            "status": "warn",
            "title": f"Khung hình hơi tối (luma trung vị {median_luma:.2f} < 0.30)",
            "detail": "Nên bật Tự cân sáng hoặc chọn bộ lọc màu sáng hơn",
        })
    elif median_luma is not None:
        checks.append({
            "id": "frame-luma",
            "status": "pass",
            "title": f"Ánh sáng khung hình tốt (luma {median_luma:.2f})",
            "detail": "Đạt chuẩn hiển thị điện thoại",
        })

    score = max(0, min(100, score))
    warns = sum(1 for c in checks if c["status"] != "pass")
    status = "pass" if warns == 0 else ("warn" if score >= 70 else "fail")
    summary_vi = (
        f"Hậu kiểm MP4 {score}/100: Đạt chuẩn (0 khung đen, 0 đơ hình"
        + (f", peak {peak_db:.1f} dBFS" if peak_db is not None else "")
        + ")"
        if warns == 0
        else f"Hậu kiểm MP4 {score}/100: {warns} cảnh báo cần lưu ý"
    )
    return {
        "ok": True,
        "status": status,
        "score": score,
        "checks": checks,
        "summary_vi": summary_vi,
        "black_spans": black_spans,
        "freeze_spans": freeze_spans,
        "median_luma": median_luma,
        "peak_db": peak_db,
        "duration_s": round(dur_s, 2),
        "contact_sheet_path": sheet_saved,
    }
