#!/usr/bin/env python3
"""
Editor Lo Smart Edit Engine (Deterministic Story-Driven Editor & Logical Guardrail)
===================================================================================
Replaces random/modulo cutting with explainable editorial logic:
  1. Best-Take Selection: groups repeat takes (>=55% similarity), keeps cleanest complete take.
  2. Greeting Strip & Story Beats: assigns hook / context / value / proof / cta roles.
  3. Cold-Open Hook Policy: allows <=3.5s cold-open ONLY for Review / Am thuc; Vlog stays chronological.
  4. Word-Boundary Cuts + Breath Padding (80ms lead / 120ms tail) + Gap Merge (<=250ms).
  5. Punch-In Jump-Cut Zoom: 1.08x ONLY when consecutive cuts are jump cuts on the same clip.
  6. Semantic B-Roll Matching: matches B-roll metadata/filename/shot-log to spoken keywords,
     uses verified smooth windows, protects Hook / CTA / Live-Demo windows.
  7. Event-Based Transitions & SFX: section boundaries & callout events only, >=3.8s SFX cooldown.
  8. Explainable Editorial Receipt: per-cut reason, dropped-take log, and 0-100 logic score.
"""

from __future__ import annotations

import copy
import json
import re
import unicodedata
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from editorial_qc import (
    HARD_FILLERS,
    _jaccard_prefix_similarity,
    _norm_word,
    _tokenize_norm,
    apply_dead_weight_trim_to_plan,
    auto_fix_timeline_qc,
    clean_vietnamese_fillers_text,
    enrich_karaoke_keywords_and_key_layout,
    extract_vietnamese_keywords,
    run_timeline_auto_qc,
)


# ---------------------------------------------------------------------------
# TEXT & SEMANTIC HELPERS
# ---------------------------------------------------------------------------

def _strip_accents(s: str) -> str:
    s = str(s or "").replace("đ", "d").replace("Đ", "D")
    nfd = unicodedata.normalize("NFD", s)
    return "".join(ch for ch in nfd if unicodedata.category(ch) != "Mn")


def _norm_tokens_no_accent(text: str) -> List[str]:
    clean = re.sub(r"[^a-z0-9]+", " ", _strip_accents(text).lower())
    return [t for t in clean.split() if len(t) >= 2]


def _split_identifier_tokens(name: str) -> List[str]:
    """Split filenames like 'B01_PourOver_Smooth.mp4' into ['pourover', 'pour', 'over', 'smooth']."""
    stem = Path(str(name or "")).stem
    # Split camelCase before lowering
    spaced = re.sub(r"([a-z])([A-Z])", r"\1 \2", stem)
    spaced = re.sub(r"[_\-\.\d]+", " ", spaced)
    toks = _norm_tokens_no_accent(spaced)
    # Also include compound chunks without spaces if useful
    return [t for t in toks if t not in {"mp4", "mov", "mkv", "clip", "vid", "img", "dsc", "mvi", "rec"}]


# Bilingual concept map so English filenames/VLM tags match Vietnamese speech (and vice versa)
CONCEPT_SYNONYMS: Dict[str, Set[str]] = {
    "coffee": {"ca", "phe", "cafe", "coffee", "espresso", "latte", "pourover", "pour", "pha", "phin", "tra", "quan"},
    "matcha": {"matcha", "tra", "xanh", "tea", "latte", "bot", "uong", "ly", "coc"},
    "food": {"mon", "an", "food", "dish", "eat", "ngon", "bep", "nau", "cook", "nuong", "chien", "soup", "pho", "banh"},
    "space": {"quan", "khong", "gian", "view", "goc", "ban", "ghe", "decor", "interior", "space", "room", "shop", "store", "cafe"},
    "detail": {"chi", "tiet", "detail", "closeup", "close", "can", "canh", "chat", "lieu", "texture", "hoan", "thien"},
    "unbox": {"mo", "hop", "unbox", "unboxing", "box", "phu", "kien", "dong", "goi"},
    "screen": {"man", "hinh", "screen", "display", "oled", "amoled", "hdr", "sang", "net"},
    "camera": {"camera", "cam", "chup", "anh", "quay", "video", "lens", "ong", "kinh", "zoom"},
    "battery": {"pin", "battery", "sac", "charge", "mah", "trau", "lau"},
    "audio": {"loa", "speaker", "tai", "nghe", "headphone", "mic", "am", "thanh", "bass"},
    "hair": {"toc", "hair", "salon", "uon", "nhuom", "cat", "duoi", "goidau", "tao", "kieu"},
    "travel": {"di", "duong", "pho", "bien", "nui", "xe", "bay", "travel", "trip", "vlog", "sai", "gon", "ha", "noi"},
    "price": {"gia", "tien", "re", "dat", "vnd", "dong", "price", "cost", "sale", "giam", "mua"},
}

# Build reverse lookup: token -> concept group IDs
_TOKEN_TO_CONCEPTS: Dict[str, Set[str]] = {}
for _cid, _words in CONCEPT_SYNONYMS.items():
    for _w in _words:
        _TOKEN_TO_CONCEPTS.setdefault(_w, set()).add(_cid)

_STOPWORDS_VI = {
    "la", "va", "cua", "cho", "voi", "nhung", "cac", "mot", "nay", "kia", "day",
    "thi", "ma", "de", "khi", "luc", "nhu", "rat", "qua", "lam", "duoc", "khong",
    "minh", "ban", "toi", "em", "anh", "chi", "nguoi", "day", "roi", "nhe", "nha",
    "cung", "con", "da", "dang", "se", "ve", "tu", "tai", "den", "len", "xuong",
    "smooth", "clean", "good", "shot", "broll", "aroll", "hook", "review",
}

GREETING_PATTERNS = (
    "xin chao", "chao cac ban", "chao moi nguoi", "hello moi nguoi", "hello cac ban",
    "hi moi nguoi", "hi cac ban", "hom nay minh se", "hom nay em se", "chao mung cac ban",
    "quay tro lai kenh", "den voi kenh", "ok bat dau", "bat dau nha", "1 2 3", "mot hai ba",
)

ABORT_TAKE_MARKERS = (
    "noi lai", "lam lai", "quay lai", "quen mat", "nham roi", "sai roi",
    "tu tu", "khoan da", "1 2 3", "mot hai ba", "cat di", "bo doan nay",
)

CTA_MARKERS = (
    "dang ky", "subscribe", "follow", "theo doi", "binh luan", "comment",
    "gio hang", "link ben duoi", "link o", "mua ngay", "thu ngay", "luu ngay",
    "chia se", "share", "hen gap lai", "cam on cac ban", "cam on moi nguoi",
    "nhan vao", "bam vao", "de lai y kien",
)

PROOF_MARKERS = (
    "nhin nay", "nhin ky", "cho cac ban xem", "xem thu", "test thu", "thuc te",
    "can canh", "chi tiet", "ben trong", "thanh qua", "ket qua", "trai nghiem",
    "cam tren tay", "dung thu",
)

HOOK_QUESTION_MARKERS = (
    "tai sao", "vi sao", "co biet", "co dang", "co nen", "bi quyet", "su that",
    "sai lam", "dung bao gio", "khong ngo", "bat ngo", "top ", "ly do", "meo ",
    "an minh", "it ai biet", "chua ai noi",
)

_NUM_RE = re.compile(r"\b\d+(?:[.,]\d+)?\s*(?:%|k|tr|trieu|nghin|d|vnd|s|giay|phut|h|gio|gb|mb|fps|x|nam|ngay)?\b", re.IGNORECASE)


def _expand_concepts(tokens: List[str]) -> Tuple[Set[str], Set[str]]:
    """Return (content_tokens, concept_ids) for semantic matching."""
    content = {t for t in tokens if t not in _STOPWORDS_VI and len(t) >= 2}
    concepts: Set[str] = set()
    for t in content:
        if t in _TOKEN_TO_CONCEPTS:
            concepts.update(_TOKEN_TO_CONCEPTS[t])
    return content, concepts


def _is_greeting_boilerplate(text: str) -> bool:
    no_acc = " ".join(_norm_tokens_no_accent(text))
    if not no_acc:
        return True
    # Only consider pure boilerplate if it contains greeting phrase AND has no strong hook/value data
    if any(gp in no_acc for gp in GREETING_PATTERNS):
        has_num = bool(_NUM_RE.search(no_acc))
        has_hook = any(hm in no_acc for hm in HOOK_QUESTION_MARKERS) or ("?" in text)
        if not has_num and not has_hook and len(no_acc.split()) <= 16:
            return True
    return False


def _has_abort_marker(text: str) -> bool:
    no_acc = " ".join(_norm_tokens_no_accent(text))
    return any(am in no_acc for am in ABORT_TAKE_MARKERS)


def _score_hook_potential(text: str, dur_ms: int, emphasis: str = "normal") -> int:
    no_acc = " ".join(_norm_tokens_no_accent(text))
    if not no_acc:
        return 0
    score = 10
    wc = len(text.split())
    if "?" in text or any(hm in no_acc for hm in HOOK_QUESTION_MARKERS):
        score += 30
    if _NUM_RE.search(no_acc):
        score += 22
    kws = extract_vietnamese_keywords(text, max_keywords=3)
    if kws:
        score += min(22, 11 * len(kws))
    if str(emphasis).lower() == "high":
        score += 15
    # Viral Vietnamese formula: crisp 6-14 word hook spoken under 3.2s grabs viewers immediately
    if 6 <= wc <= 14 and 1200 <= dur_ms <= 3200:
        score += 14
    elif 1300 <= dur_ms <= 3600:
        score += 10
    elif dur_ms > 5500:
        score -= 8
    if _is_greeting_boilerplate(text):
        score -= 35
    if any(cm in no_acc for cm in CTA_MARKERS):
        score -= 30
    return max(0, min(100, score))


_TWIST_MARKERS: Tuple[str, ...] = (
    "hoa ra", "that ra", "von di", "chung to", "bat ngo", "su that la", "ai ngo", "tuong la",
)


def _classify_story_role(text: str, idx: int, total: int, is_live_demo: bool = False) -> str:
    no_acc = " ".join(_norm_tokens_no_accent(text))
    if idx == 0:
        return "hook"
    # CTA near end (loop-back 1-2 sentences)
    if total >= 3 and idx >= max(1, total - max(1, total // 4)):
        if any(cm in no_acc for cm in CTA_MARKERS) or idx == total - 1:
            return "cta"
    # Viral twist / reveal at ~60-90% of timeline (triggers comic BGM dropout + accent SFX!)
    pos_ratio = idx / float(max(1, total - 1))
    if total >= 4 and 0.55 <= pos_ratio <= 0.90 and any(tm in no_acc for tm in _TWIST_MARKERS):
        return "twist"
    if is_live_demo or any(pm in no_acc for pm in PROOF_MARKERS):
        return "proof"
    if _NUM_RE.search(no_acc) or extract_vietnamese_keywords(text, max_keywords=2):
        return "value"
    if idx == 1 and total >= 4:
        return "context"
    return "value"


# ---------------------------------------------------------------------------
# WORD-LEVEL TRIMMING & REPEAT-TAKE DEDUPLICATION
# ---------------------------------------------------------------------------

def _parse_words(raw_words: Any) -> List[Tuple[int, int, str]]:
    out: List[Tuple[int, int, str]] = []
    if not isinstance(raw_words, list):
        return out
    for w in raw_words:
        if isinstance(w, (list, tuple)) and len(w) >= 3:
            ws, we, wt = int(w[0] or 0), int(w[1] or 0), str(w[2] or "").strip()
        elif isinstance(w, dict):
            ws = int(w.get("start_ms") or round(float(w.get("start") or 0) * 1000))
            we = int(w.get("end_ms") or round(float(w.get("end") or 0) * 1000))
            wt = str(w.get("word") or w.get("text") or "").strip()
        else:
            continue
        if wt and we >= ws:
            out.append((ws, max(ws + 40, we), wt))
    out.sort(key=lambda x: x[0])
    return out


def _trim_segment_edges_by_words(
    in_ms: int,
    out_ms: int,
    words: List[Tuple[int, int, str]],
    clip_dur_ms: int,
    lead_pad_ms: int = 80,
    tail_pad_ms: int = 120,
) -> Tuple[int, int, int]:
    """
    Trim leading/trailing hard filler words using word timestamps, and pad cleanly around spoken words.
    Returns (new_in_ms, new_out_ms, trimmed_edge_fillers).
    """
    if not words:
        s = max(0, in_ms)
        e = min(clip_dur_ms, out_ms) if clip_dur_ms > 0 else out_ms
        return s, max(s + 350, e), 0

    lo = 0
    hi = len(words) - 1
    trimmed = 0
    while lo < hi and _norm_word(words[lo][2]) in HARD_FILLERS:
        lo += 1
        trimmed += 1
    while hi > lo and _norm_word(words[hi][2]) in HARD_FILLERS:
        hi -= 1
        trimmed += 1

    new_in = max(0, words[lo][0] - lead_pad_ms)
    new_out = words[hi][1] + tail_pad_ms
    if clip_dur_ms > 0:
        new_out = min(clip_dur_ms, new_out)
    if new_out <= new_in + 300:
        new_in = max(0, in_ms)
        new_out = min(clip_dur_ms, out_ms) if clip_dur_ms > 0 else out_ms
    return int(new_in), int(new_out), trimmed


def _sentence_similarity(a_text: str, b_text: str) -> float:
    tok_a = _tokenize_norm(a_text)
    tok_b = _tokenize_norm(b_text)
    sim1 = _jaccard_prefix_similarity(tok_a, tok_b)
    na = _norm_tokens_no_accent(a_text)
    nb = _norm_tokens_no_accent(b_text)
    sim2 = _jaccard_prefix_similarity(na, nb)
    return max(sim1, sim2)


def _select_best_takes(
    candidates: List[Dict[str, Any]],
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """
    Group adjacent/nearby repeat takes (>=55% similarity) and keep only the cleanest,
    most complete take. Returns (kept, dropped).
    """
    if not candidates:
        return [], []

    kept: List[Dict[str, Any]] = []
    dropped: List[Dict[str, Any]] = []

    i = 0
    n = len(candidates)
    while i < n:
        cur = candidates[i]
        # Immediately drop explicit aborted takes ("nói lại", "1 2 3", etc.)
        if _has_abort_marker(cur["raw_text"]):
            dropped.append({
                "clip": cur["filename"],
                "text": cur["raw_text"][:90],
                "reason": "Bỏ đoạn nói lại / đếm nhịp (take lỗi)",
            })
            i += 1
            continue

        # Collect cluster of consecutive similar takes (lookahead up to 3 segments)
        cluster = [cur]
        j = i + 1
        while j < n and (j - i) <= 3:
            nxt = candidates[j]
            if _has_abort_marker(nxt["raw_text"]):
                dropped.append({
                    "clip": nxt["filename"],
                    "text": nxt["raw_text"][:90],
                    "reason": "Bỏ đoạn nói lại / đếm nhịp (take lỗi)",
                })
                j += 1
                continue
            sim = max(_sentence_similarity(c["clean_text"], nxt["clean_text"]) for c in cluster)
            if sim >= 0.55 and min(len(nxt["clean_text"].split()), len(cluster[-1]["clean_text"].split())) >= 2:
                cluster.append(nxt)
                j += 1
            else:
                break

        if len(cluster) == 1:
            kept.append(cur)
        else:
            # Score every take in cluster: prefer complete, fewer fillers, higher emphasis, later take
            best_idx = 0
            best_score = -10_000
            for ci, item in enumerate(cluster):
                wc = len(item["clean_text"].split())
                complete = 1 if (wc >= 5 or item["clean_text"].endswith((".", "!", "?"))) else 0
                sc = (
                    complete * 25
                    + min(20, wc * 2)
                    + ci * 14  # prefer later take (creator redid until satisfied)
                    - item["filler_count"] * 12
                    + (10 if item["emphasis"] == "high" else 0)
                )
                if sc > best_score:
                    best_score = sc
                    best_idx = ci

            winner = cluster[best_idx]
            winner["reason_tags"].append(f"Chọn take tốt nhất #{best_idx + 1}/{len(cluster)}")
            kept.append(winner)
            for ci, item in enumerate(cluster):
                if ci != best_idx:
                    sim_pct = int(round(_sentence_similarity(item["clean_text"], winner["clean_text"]) * 100))
                    dropped.append({
                        "clip": item["filename"],
                        "text": item["raw_text"][:90],
                        "reason": f"Bỏ take lặp (giống {sim_pct}% take #{best_idx + 1} hoàn chỉnh hơn)",
                    })
        i = j

    return kept, dropped


# ---------------------------------------------------------------------------
# B-ROLL POOL, WINDOW PICKER & SEMANTIC MATCHING
# ---------------------------------------------------------------------------

def _extract_broll_windows(clip: Dict[str, Any]) -> List[Tuple[int, int, float]]:
    """Return list of clean windows [(in_ms, out_ms, score)] sorted best-first, avoiding fail zones."""
    meta = clip.get("metadata") or {}
    dur_ms = int(meta.get("duration_ms") or 0)
    usable = clip.get("usable_segment") or {}
    q_base = float(usable.get("visual_quality_score") or 72.0)

    windows: List[Tuple[int, int, float]] = []
    # 1. Explicit clean_windows_ms from vision_inmemory
    for cw in usable.get("clean_windows_ms") or []:
        if isinstance(cw, dict):
            w0 = max(0, int(cw.get("in_ms") or 0))
            w1 = int(cw.get("out_ms") or 0)
            if dur_ms > 0:
                w1 = min(dur_ms, w1)
            if w1 - w0 >= 1000:
                windows.append((w0, w1, float(cw.get("score") or q_base)))

    # 2. best_window_ms
    bw = usable.get("best_window_ms")
    if isinstance(bw, dict):
        w0 = max(0, int(bw.get("in_ms") or 0))
        w1 = int(bw.get("out_ms") or 0)
        if dur_ms > 0:
            w1 = min(dur_ms, w1)
        if w1 - w0 >= 1000 and not any(abs(w0 - x[0]) < 300 for x in windows):
            windows.insert(0, (w0, w1, q_base + 5.0))

    # 3. Fallback usable_segment.in_ms..out_ms avoiding fail_zones_ms
    if not windows:
        u0 = max(0, int(usable.get("in_ms") or 0))
        u1 = int(usable.get("out_ms") or dur_ms or 4000)
        if dur_ms > 0:
            u1 = min(dur_ms, u1)
        # Skip typical shaky 450ms head/tail if clip is long enough and u0 == 0
        if u0 == 0 and u1 - u0 >= 3200:
            u0 = 450
            u1 = max(u0 + 1400, u1 - 350)
        fail_zones = usable.get("fail_zones_ms") or []
        if fail_zones and u1 - u0 >= 1400:
            # Find first gap outside fail zones
            bad = sorted(
                [(int(f.get("in_ms") or 0), int(f.get("out_ms") or 0)) for f in fail_zones if isinstance(f, dict)]
            )
            cur = u0
            for b0, b1 in bad:
                if b0 - cur >= 1200:
                    windows.append((cur, b0, q_base))
                cur = max(cur, b1)
            if u1 - cur >= 1200:
                windows.append((cur, u1, q_base))
        if not windows and u1 > u0:
            windows.append((u0, u1, q_base))

    windows.sort(key=lambda x: x[2], reverse=True)
    return windows


def _build_broll_catalog(
    clips: List[Dict[str, Any]],
    shot_log_map: Optional[Dict[str, Dict[str, Any]]] = None,
    broll_selection: Optional[Dict[str, List[str]]] = None,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Build scored B-roll candidates + rejected log."""
    pinned_set = {Path(p).name.lower() for p in ((broll_selection or {}).get("pinned") or [])}
    excluded_set = {Path(p).name.lower() for p in ((broll_selection or {}).get("excluded") or [])}

    pool: List[Dict[str, Any]] = []
    rejected: List[Dict[str, Any]] = []

    for c in clips:
        if str(c.get("roll_type") or "") == "a_roll":
            continue
        meta = c.get("metadata") or {}
        fp = str(meta.get("path") or meta.get("file_path") or c.get("file_path") or "")
        fn = str(meta.get("filename") or (Path(fp).name if fp else ""))
        fn_l = fn.lower()
        dur_ms = int(meta.get("duration_ms") or 0)
        usable = c.get("usable_segment") or {}
        rec = str(usable.get("recommended_use") or "USABLE").upper()
        q_score = float(usable.get("visual_quality_score") or 72.0)
        is_pinned = fn_l in pinned_set

        if fn_l in excluded_set and not is_pinned:
            rejected.append({"clip": fn, "text": "", "reason": "B-roll bị người dùng loại"})
            continue

        s_entry = (shot_log_map or {}).get(fn_l) or {}
        if (rec == "LOW_QUALITY" or s_entry.get("avoid") or q_score < 42.0) and not is_pinned:
            rejected.append({
                "clip": fn,
                "text": str(usable.get("visual_description") or "")[:80],
                "reason": f"Loại B-roll mờ/rung/tối (chất lượng {int(round(q_score))}/100)",
            })
            continue

        # Build semantic keywords from filename + VLM description + action_timeline + shot_log
        desc_parts = [
            " ".join(_split_identifier_tokens(fn)),
            str(usable.get("visual_description") or ""),
            " ".join(str(t) for t in (usable.get("tags") or [])),
            " ".join(str(t) for t in (usable.get("detected_text") or [])),
            " ".join(str(t) for t in (usable.get("matched_topics") or [])),
            " ".join(str(a.get("desc") or "") for a in (usable.get("action_timeline") or []) if isinstance(a, dict)),
            str(s_entry.get("subject") or ""),
            str(s_entry.get("shot_type") or ""),
        ]
        all_toks = _norm_tokens_no_accent(" ".join(desc_parts))
        content_toks, concepts = _expand_concepts(all_toks)
        windows = _extract_broll_windows(c)
        if not windows:
            continue

        # Respect shot_log best window if valid
        if s_entry.get("best_out_ms") and int(s_entry["best_out_ms"]) - int(s_entry.get("best_in_ms") or 0) >= 1200:
            sb0 = max(0, int(s_entry.get("best_in_ms") or 0))
            sb1 = min(dur_ms, int(s_entry["best_out_ms"])) if dur_ms > 0 else int(s_entry["best_out_ms"])
            if sb1 - sb0 >= 1200:
                windows.insert(0, (sb0, sb1, q_score + 8.0))

        pool.append({
            "file_path": fp,
            "filename": fn,
            "fn_l": fn_l,
            "duration_ms": dur_ms,
            "quality": q_score,
            "rec": rec,
            "pinned": is_pinned,
            "energy": str(usable.get("energy_level") or s_entry.get("energy") or "medium").lower(),
            "camera_motion": usable.get("camera_motion") or {},
            "capture_ts": float(meta.get("real_capture_ts") or 0.0),
            "content_tokens": content_toks,
            "concepts": concepts,
            "description": str(s_entry.get("subject") or usable.get("visual_description") or fn),
            "windows": windows,
            "asmr_peaks_ms": c.get("asmr_peaks_ms") or [],
            "times_used": 0,
            "used_ranges": [],
        })

    return pool, rejected


def _match_best_broll(
    speech_text: str,
    pool: List[Dict[str, Any]],
    last_used_fn: str = "",
    require_semantic: bool = False,
) -> Tuple[Optional[Dict[str, Any]], float, List[str]]:
    """
    Score every B-roll candidate semantically against spoken text + visual quality + freshness.
    When require_semantic=True, skips zero-relevance non-pinned clips so unrelated B-roll is never forced.
    Returns (best_item, score, matched_keywords).
    """
    if not pool:
        return None, 0.0, []

    sp_toks = _norm_tokens_no_accent(speech_text)
    sp_content, sp_concepts = _expand_concepts(sp_toks)

    best_item: Optional[Dict[str, Any]] = None
    best_score = -999.0
    best_hits: List[str] = []

    for item in pool:
        # Never repeat same B-roll back-to-back if any alternative exists
        if item["fn_l"] == last_used_fn and len(pool) > 1:
            continue

        direct_hits = sorted(sp_content & item["content_tokens"])
        concept_hits = sorted(sp_concepts & item["concepts"])
        if require_semantic and not direct_hits and not concept_hits and not item.get("pinned"):
            continue

        sem_score = min(45.0, len(direct_hits) * 20.0 + len(concept_hits) * 14.0)
        qual_score = (item["quality"] / 100.0) * 26.0
        rec_bonus = 14.0 if item["rec"] == "TOP_PICK" else (-12.0 if item["rec"] == "DUPLICATE_ANGLE" else 4.0)
        pin_bonus = 18.0 if item["pinned"] else 0.0
        freshness_pen = item["times_used"] * 38.0

        total = sem_score + qual_score + rec_bonus + pin_bonus - freshness_pen
        if total > best_score:
            best_score = total
            best_item = item
            best_hits = direct_hits[:3] if direct_hits else concept_hits[:2]

    return best_item, round(best_score, 1), best_hits


def _pick_window_for_broll(
    item: Dict[str, Any],
    target_dur_ms: int,
    min_fresh_ms: int = 1200,
    allow_overlap: bool = False,
) -> Optional[Tuple[int, int]]:
    """
    Pick a clean window from item['windows'] that does not replay frames already used in item['used_ranges'].
    Returns (in_ms, out_ms) or None if no non-overlapping sub-window >= min_fresh_ms remains.
    """
    wins = item.get("windows") or []
    used = list(item.get("used_ranges") or [])
    if not wins:
        return None

    for w0, w1, _ in wins:
        if w1 <= w0:
            continue
        # Subtract already-used intervals from [w0, w1]
        free_spans: List[Tuple[int, int]] = [(int(w0), int(w1))]
        for u0, u1 in used:
            nxt_free: List[Tuple[int, int]] = []
            for f0, f1 in free_spans:
                if u1 <= f0 or u0 >= f1:
                    nxt_free.append((f0, f1))
                else:
                    if u0 > f0:
                        nxt_free.append((f0, u0))
                    if u1 < f1:
                        nxt_free.append((u1, f1))
            free_spans = nxt_free
        # Pick longest free sub-span >= min_fresh_ms
        best_span = max(free_spans, key=lambda sp: sp[1] - sp[0]) if free_spans else None
        if best_span and (best_span[1] - best_span[0]) >= min_fresh_ms:
            s0, s1 = best_span
            dur = min(target_dur_ms, s1 - s0)
            return int(s0), int(s0 + dur)

    if allow_overlap:
        w0, w1, _ = wins[0]
        dur = min(target_dur_ms, max(600, w1 - w0))
        return int(w0), int(w0 + dur)
    return None


# ---------------------------------------------------------------------------
# EDITORIAL LOGIC SCORE & RECEIPT
# ---------------------------------------------------------------------------

def compute_editorial_receipt(
    plan: Dict[str, Any],
    mode: str,
    cuts_log: List[Dict[str, Any]],
    dropped_log: List[Dict[str, Any]],
    engine_label: str = "smart_editor_v1",
    qc_report: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    tl = plan.get("timeline") or {}
    vsegs = tl.get("video_segments") or []
    arolls = [s for s in vsegs if str(s.get("track") or "a_roll").lower() != "b_roll"]
    brolls = [s for s in vsegs if str(s.get("track") or "a_roll").lower() == "b_roll"]
    sfxs = tl.get("sfx_events") or []

    # 1. Hook score
    hook_score = 88
    if arolls:
        h_dur = int(arolls[0].get("out_ms", 0)) - int(arolls[0].get("in_ms", 0))
        if h_dur > 4800:
            hook_score -= 12
        # Check no B-roll covers first 2.2s in talking modes
        early_b = [b for b in brolls if int(b.get("timeline_start_ms") or 0) < 2200]
        if mode != "food_silent" and early_b:
            hook_score -= 18
        if arolls[0].get("cold_open"):
            hook_score = min(100, hook_score + 8)
    else:
        hook_score = 75

    # 2. Pacing score (no micro-cuts, balanced durations, no flat monotony)
    durs = [max(1, int(s.get("out_ms", 0)) - int(s.get("in_ms", 0))) for s in arolls]
    micro_cuts = sum(1 for d in durs if d < 450)
    too_long = sum(1 for d in durs if d > 9500)
    pacing_score = max(40, 96 - micro_cuts * 15 - too_long * 8)

    # 3. B-roll semantic match score
    if brolls:
        matched_cnt = sum(1 for b in brolls if b.get("_semantic_hits"))
        broll_score = int(round(72 + (matched_cnt / max(1, len(brolls))) * 26))
    else:
        broll_score = 82 if mode == "vlog" else 74

    # 4. Audio / QC hygiene score
    qc_score = int((qc_report or {}).get("score", 95))
    sfx_ok = True
    sfx_times = sorted(int(e.get("start_ms") or e.get("timeline_start_ms") or 0) for e in sfxs)
    for k in range(1, len(sfx_times)):
        if sfx_times[k] - sfx_times[k - 1] < 2500:
            sfx_ok = False
    audio_score = max(50, qc_score - (0 if sfx_ok else 8))

    # 5. Story structure score
    roles = {str(c.get("role") or "") for c in cuts_log}
    struct_score = 76
    if "hook" in roles:
        struct_score += 8
    if "value" in roles or "proof" in roles:
        struct_score += 8
    if "cta" in roles or "ending" in roles:
        struct_score += 8
    struct_score = min(100, struct_score)

    overall = int(round(
        hook_score * 0.22
        + pacing_score * 0.22
        + broll_score * 0.20
        + audio_score * 0.20
        + struct_score * 0.16
    ))

    summary = (
        f"Điểm logic {overall}/100 · {len(arolls)} đoạn A-roll, {len(brolls)} B-roll khớp ý, "
        f"{len(dropped_log)} đoạn thừa/take lặp đã loại, {len(sfxs)} SFX theo sự kiện."
    )

    return {
        "engine": engine_label,
        "logic_score": overall,
        "breakdown": {
            "hook": hook_score,
            "pacing": pacing_score,
            "broll_match": broll_score,
            "audio_hygiene": audio_score,
            "structure": struct_score,
        },
        "summary_vi": summary,
        "cuts": cuts_log[:60],
        "dropped": dropped_log[:40],
    }


# ---------------------------------------------------------------------------
# MAIN OFFLINE SMART BUILDER (TALKING + VISUAL MONTAGE)
# ---------------------------------------------------------------------------

def _mode_pacing_profile(mode: str) -> Dict[str, Any]:
    m = (mode or "review").lower()
    if m in ("food_silent", "am_thuc"):
        return {
            "allow_cold_open": True,
            "target_broll_ms": 2200,
            "min_broll_ms": 1300,
            "max_broll_ms": 3000,
            "chapter_trans": "film_blur",
            "sfx_cooldown_ms": 4000,
            "theme_default": "am_thuc",
        }
    if m == "vlog":
        return {
            "allow_cold_open": False,  # Strictly chronological per user rule!
            "target_broll_ms": 3000,
            "min_broll_ms": 1800,
            "max_broll_ms": 4000,
            "chapter_trans": "mix",
            "sfx_cooldown_ms": 5000,
            "theme_default": "vlog",
        }
    if m == "recap":
        return {
            "allow_cold_open": False,
            "target_broll_ms": 1800,
            "min_broll_ms": 1000,
            "max_broll_ms": 2600,
            "chapter_trans": "pull_in",
            "sfx_cooldown_ms": 3800,
            "theme_default": "recap",
        }
    if m == "salon":
        return {
            "allow_cold_open": False,
            "target_broll_ms": 2400,
            "min_broll_ms": 1400,
            "max_broll_ms": 3200,
            "chapter_trans": "mix",
            "sfx_cooldown_ms": 4200,
            "theme_default": "salon",
        }
    # Default: review
    return {
        "allow_cold_open": True,
        "target_broll_ms": 2500,
        "min_broll_ms": 1400,
        "max_broll_ms": 3500,
        "chapter_trans": "pull_in",
        "sfx_cooldown_ms": 3800,
        "theme_default": "review",
    }


def _build_visual_montage_plan(
    clips: List[Dict[str, Any]],
    analysis_data: Dict[str, Any],
    mode: str,
    theme_pack_id: str,
    sfx_mode: str,
    broll_selection: Optional[Dict[str, List[str]]],
    shot_log_map: Dict[str, Dict[str, Any]],
    project_name: str,
    enable_key_layout: bool,
    main_key: str,
) -> Dict[str, Any]:
    """Story-driven visual montage (food_silent or footage without speech): chronological + hero hook + energy pacing."""
    prof = _mode_pacing_profile(mode)
    # Treat all video clips as visual pool
    pseudo_clips = [dict(c, roll_type="b_roll") for c in clips]
    pool, dropped_log = _build_broll_catalog(pseudo_clips, shot_log_map=shot_log_map, broll_selection=broll_selection)
    if not pool and clips:
        # Fallback: pick single highest quality clip so timeline is never empty
        best_c = max(clips, key=lambda x: float((x.get("usable_segment") or {}).get("visual_quality_score") or 0))
        meta = best_c.get("metadata") or {}
        dur = max(1500, int(meta.get("duration_ms") or 3000))
        pool = [{
            "file_path": str(meta.get("path") or meta.get("file_path") or ""),
            "filename": str(meta.get("filename") or "clip.mp4"),
            "fn_l": str(meta.get("filename") or "clip.mp4").lower(),
            "duration_ms": dur,
            "quality": 50.0,
            "rec": "USABLE",
            "pinned": False,
            "energy": "medium",
            "capture_ts": 0.0,
            "description": str(meta.get("filename") or ""),
            "windows": [(0, min(dur, 3000), 50.0)],
            "times_used": 0,
        }]

    # Chronological order by capture timestamp, then filename
    ordered = sorted(pool, key=lambda x: (x["capture_ts"], x["fn_l"]))

    # Cold-open hero shot ONLY for food_silent/review (user rule A2)
    story_items: List[Tuple[Dict[str, Any], str, str]] = []
    if prof["allow_cold_open"] and len(ordered) >= 2:
        hero = max(ordered, key=lambda x: (1 if x["pinned"] else 0, x["quality"], 1 if x["energy"] == "high" else 0))
        if hero["fn_l"] != ordered[0]["fn_l"]:
            story_items.append((hero, "hook", f"Cold-open cảnh đẹp nhất (Q={int(hero['quality'])}, {hero['energy']})"))
            for it in ordered:
                if it["fn_l"] != hero["fn_l"]:
                    story_items.append((it, "value", f"Theo thứ tự quay · chất lượng {int(it['quality'])}/100"))
        else:
            for idx, it in enumerate(ordered):
                role = "hook" if idx == 0 else ("ending" if idx == len(ordered) - 1 else "value")
                story_items.append((it, role, "Cảnh mở đầu đẹp nhất" if idx == 0 else f"Mạch thời gian · Q={int(it['quality'])}"))
    else:
        for idx, it in enumerate(ordered):
            role = "hook" if idx == 0 else ("ending" if idx == len(ordered) - 1 else "value")
            story_items.append((it, role, "Giữ đúng thứ tự thời gian quay"))

    # Optional beat grid intervals
    beat_grid = analysis_data.get("beat_grid") or {}
    beat_times_ms: List[int] = [int(round(float(b) * 1000)) for b in (beat_grid.get("beats_sec") or []) if b is not None]
    beat_durs: List[int] = []
    if len(beat_times_ms) >= 5:
        for k in range(0, len(beat_times_ms) - 4, 4):
            d = beat_times_ms[k + 4] - beat_times_ms[k]
            if 1000 <= d <= 3800:
                beat_durs.append(d)

    video_segments: List[Dict[str, Any]] = []
    sfx_events: List[Dict[str, Any]] = []
    cuts_log: List[Dict[str, Any]] = []
    cursor_ms = 0
    last_sfx_ms = -10_000

    for idx, (item, role, why) in enumerate(story_items):
        is_last = idx == len(story_items) - 1 and len(story_items) > 1
        if is_last:
            role = "ending"
        if beat_durs:
            target = beat_durs[idx % len(beat_durs)]
        elif role == "hook":
            target = 1800 if item["energy"] == "high" else 2200
        elif role == "ending":
            target = 2900
        elif item["energy"] == "high":
            target = 1650
        elif item["energy"] == "low":
            target = 2700
        else:
            target = prof["target_broll_ms"]

        picked_win = _pick_window_for_broll(item, target, allow_overlap=True)
        if not picked_win:
            continue
        in_ms, out_ms = picked_win
        dur_ms = max(900, out_ms - in_ms)
        trans = prof["chapter_trans"] if (idx == 1 and story_items[0][1] == "hook") else None

        seg = {
            "file_path": item["file_path"],
            "track": "a_roll",
            "in_ms": in_ms,
            "out_ms": out_ms,
            "timeline_start_ms": cursor_ms,
            "speed": 1.0,
            "scale": 1.0,
            "motion_feel": "slow_push_in" if role in ("hook", "ending") else None,
            "mute": (mode == "food_silent"),
            "is_asmr": bool(item.get("asmr_peaks_ms")),
            "volume": 0.0 if mode == "food_silent" else 0.7,
            "transition": trans,
            "story_role": role,
            "cold_open": bool(idx == 0 and "Cold-open" in why),
            "edit_reason": why,
        }
        video_segments.append(seg)
        cuts_log.append({
            "index": idx + 1,
            "track": "a_roll",
            "clip": item["filename"],
            "start_s": round(cursor_ms / 1000.0, 2),
            "dur_s": round(dur_ms / 1000.0, 2),
            "role": role,
            "reason": why,
        })

        if sfx_mode != "none" and trans and (cursor_ms - last_sfx_ms >= prof["sfx_cooldown_ms"]):
            sfx_events.append({"sfx_type": "swish", "start_ms": cursor_ms, "timeline_start_ms": cursor_ms, "volume": 0.45})
            last_sfx_ms = cursor_ms

        item["times_used"] += 1
        item.setdefault("used_ranges", []).append((in_ms, out_ms))
        cursor_ms += dur_ms

    resolved_pack = prof["theme_default"] if theme_pack_id in ("auto", "", None) else theme_pack_id
    plan = {
        "project_name": project_name or "EditorLo_Smart_Montage",
        "project_aspect_ratio": str(analysis_data.get("project_aspect_ratio") or "9:16"),
        "theme_pack_id": resolved_pack,
        "mode": mode,
        "timeline": {
            "video_segments": video_segments,
            "audio_segments": [],
            "sfx_events": sfx_events,
            "text_segments": [],
        },
    }
    if enable_key_layout and main_key:
        plan, _ = enrich_karaoke_keywords_and_key_layout(plan, enable_keyword_hl=True, enable_key_layout=True, main_key=main_key)
    qc_rep = run_timeline_auto_qc(plan, source_dir="")
    plan["editorial_receipt"] = compute_editorial_receipt(
        plan, mode=mode, cuts_log=cuts_log, dropped_log=dropped_log, engine_label="smart_editor_v1_montage", qc_report=qc_rep
    )
    return plan


def build_smart_plan(
    analysis_data: Dict[str, Any],
    mode: str = "review",
    theme_pack_id: str = "auto",
    brief: str = "",
    sfx_mode: str = "auto",
    custom_sfx: str = "",
    broll_selection: Optional[Dict[str, List[str]]] = None,
    shot_log_obj: Optional[Dict[str, Any]] = None,
    project_name: str = "",
    enable_key_layout: bool = False,
    main_key: str = "",
) -> Dict[str, Any]:
    """
    Build a complete, logical, story-driven timeline plan deterministically from pipeline analysis_data.
    Works 100% offline with zero Gemini API key.
    """
    clips = list(analysis_data.get("clips") or [])
    prof = _mode_pacing_profile(mode)
    if not project_name:
        hints = analysis_data.get("product_hints") or {}
        raw_pn = str(hints.get("extracted_product_name") or hints.get("source_folder_name") or "EditorLo_Smart")
        project_name = re.sub(r"[^A-Za-z0-9_\-]+", "_", raw_pn).strip("_") or "EditorLo_Smart"

    # Build shot_log lookup if available
    shot_log_map: Dict[str, Dict[str, Any]] = {}
    if isinstance(shot_log_obj, dict):
        for row in shot_log_obj.get("shot_log") or []:
            if isinstance(row, dict) and row.get("clip"):
                shot_log_map[Path(str(row["clip"])).name.lower()] = row

    # Collect A-roll speech sentences
    aroll_clips = [c for c in clips if str(c.get("roll_type") or "") == "a_roll"]
    if mode == "food_silent" or not aroll_clips:
        return _build_visual_montage_plan(
            clips=clips,
            analysis_data=analysis_data,
            mode=mode,
            theme_pack_id=theme_pack_id,
            sfx_mode=sfx_mode,
            broll_selection=broll_selection,
            shot_log_map=shot_log_map,
            project_name=project_name,
            enable_key_layout=enable_key_layout,
            main_key=main_key,
        )

    # Sort A-roll clips chronologically
    aroll_clips.sort(key=lambda c: (
        float((c.get("metadata") or {}).get("real_capture_ts") or 0.0),
        str((c.get("metadata") or {}).get("filename") or "").lower(),
    ))

    raw_candidates: List[Dict[str, Any]] = []
    dropped_log: List[Dict[str, Any]] = []
    cue_counter = 0

    for c in aroll_clips:
        meta = c.get("metadata") or {}
        fp = str(meta.get("path") or meta.get("file_path") or c.get("file_path") or "")
        fn = str(meta.get("filename") or (Path(fp).name if fp else "aroll.mp4"))
        clip_dur_ms = int(meta.get("duration_ms") or 0)
        live_demos = [
            (int(w.get("in_ms") or 0), int(w.get("out_ms") or 0))
            for w in (c.get("live_demo_windows_ms") or [])
            if isinstance(w, dict)
        ]

        for sp in c.get("speech_segments") or []:
            if str(sp.get("take_status") or "KEEP").upper() == "DROP_BAD_TAKE":
                dropped_log.append({
                    "clip": fn,
                    "text": str(sp.get("text") or "")[:90],
                    "reason": "Whisper VAD gắn nhãn take hỏng (DROP_BAD_TAKE)",
                })
                continue
            cue_counter += 1
            raw_text = " ".join(str(sp.get("text") or "").split()).strip()
            s0 = max(0, int(sp.get("start_ms") or 0))
            s1 = int(sp.get("end_ms") or 0)
            if clip_dur_ms > 0:
                s1 = min(clip_dur_ms, s1)
            if not raw_text or s1 - s0 < 350:
                continue

            clean_text, removed_fillers = clean_vietnamese_fillers_text(raw_text)
            if not clean_text or len(clean_text.strip()) < 2:
                dropped_log.append({
                    "clip": fn,
                    "text": raw_text[:90],
                    "reason": "Chỉ chứa từ đệm ừ/à/ờm không mang nội dung",
                })
                continue

            words = _parse_words(sp.get("words"))
            in_ms, out_ms, edge_trimmed = _trim_segment_edges_by_words(s0, s1, words, clip_dur_ms)
            if out_ms - in_ms < 400:
                continue

            is_demo = any(not (out_ms < d0 or in_ms > d1) for d0, d1 in live_demos)
            emph = str(sp.get("emphasis_level") or "normal").lower()
            raw_candidates.append({
                "cue_id": cue_counter,
                "file_path": fp,
                "filename": fn,
                "clip_dur_ms": clip_dur_ms,
                "in_ms": in_ms,
                "out_ms": out_ms,
                "raw_text": raw_text,
                "clean_text": clean_text,
                "filler_count": len(removed_fillers) + edge_trimmed,
                "emphasis": emph,
                "words": words,
                "is_live_demo": is_demo,
                "hook_score": _score_hook_potential(clean_text, out_ms - in_ms, emph),
                "reason_tags": (["Cắt gọn từ đệm đầu/cuối"] if edge_trimmed else []),
            })

    if not raw_candidates:
        return _build_visual_montage_plan(
            clips=clips,
            analysis_data=analysis_data,
            mode=mode,
            theme_pack_id=theme_pack_id,
            sfx_mode=sfx_mode,
            broll_selection=broll_selection,
            shot_log_map=shot_log_map,
            project_name=project_name,
            enable_key_layout=enable_key_layout,
            main_key=main_key,
        )

    # Step 1: Select best take among repeat takes
    kept_sents, repeat_drops = _select_best_takes(raw_candidates)
    dropped_log.extend(repeat_drops)

    # Step 2: Strip pure greeting boilerplate at start if >=3 sentences remain
    while len(kept_sents) >= 3 and _is_greeting_boilerplate(kept_sents[0]["clean_text"]):
        g = kept_sents.pop(0)
        dropped_log.append({
            "clip": g["filename"],
            "text": g["raw_text"][:90],
            "reason": "Bỏ câu chào hỏi rườm mở đầu để vào thẳng Hook",
        })

    # Step 3: Assign story roles (hook / context / value / proof / cta)
    total_s = len(kept_sents)
    for idx, sent in enumerate(kept_sents):
        sent["story_role"] = _classify_story_role(sent["clean_text"], idx, total_s, sent["is_live_demo"])

    # Step 4: Cold-Open Hook (ONLY for Review / Am thuc; Vlog stays strictly chronological!)
    _VI_CLAUSE_BREAKERS = {"va", "nhung", "ma", "vi", "de", "khi", "nen", "roi", "hay", "hoac", "lai", "khien"}
    if prof["allow_cold_open"] and len(kept_sents) >= 3:
        first_score = kept_sents[0]["hook_score"]
        best_mid_idx = -1
        best_mid_score = first_score + 14
        for idx in range(1, len(kept_sents)):
            if kept_sents[idx]["story_role"] == "cta":
                continue
            sc = kept_sents[idx]["hook_score"]
            if sc >= 42 and sc > best_mid_score:
                best_mid_score = sc
                best_mid_idx = idx

        should_cold_open = (
            best_mid_idx > 0
            and ((first_score < 35 and best_mid_score >= 48) or (first_score < 60 and best_mid_score >= 70 and best_mid_score >= first_score + 15))
        )
        if should_cold_open:
            est_total_ms = sum(max(400, int(s["out_ms"]) - int(s["in_ms"])) for s in kept_sents)
            is_short_video = est_total_ms < 35_000
            src_s = copy.deepcopy(kept_sents[best_mid_idx])
            co_in = src_s["in_ms"]
            co_out = src_s["out_ms"]
            # Snap Cold-Open end to a natural clause/punctuation boundary within 1.8s..3.8s so it never cuts mid-clause
            if co_out - co_in > 3800:
                if src_s["words"]:
                    in_win = [w for w in src_s["words"] if w[0] >= co_in and w[1] <= co_in + 3720]
                    clause_idx = -1
                    # 1) Prefer punctuation boundary (.,?!;:) or natural pause >= 180ms inside 1.8s..3.8s
                    for wi, w in enumerate(in_win):
                        rel_end = w[1] - co_in
                        if rel_end < 1800:
                            continue
                        nxt_gap = (in_win[wi + 1][0] - w[1]) if (wi + 1 < len(in_win)) else 0
                        if w[2].endswith((",", ".", "?", "!", ";", ":")) or nxt_gap >= 180:
                            clause_idx = wi
                    # 2) If no punctuation/pause, break right before a Vietnamese clause conjunction inside 1.8s..3.6s
                    if clause_idx == -1:
                        for wi in range(len(in_win) - 1, 0, -1):
                            rel_end = in_win[wi - 1][1] - co_in
                            if 1800 <= rel_end <= 3600 and _strip_accents(in_win[wi][2]).lower().strip(".,?!;:") in _VI_CLAUSE_BREAKERS:
                                clause_idx = wi - 1
                                break
                    if clause_idx >= 0:
                        picked = in_win[: clause_idx + 1]
                        co_out = min(src_s["clip_dur_ms"] or (co_in + 3800), picked[-1][1] + 90)
                        src_s["clean_text"] = " ".join(w[2] for w in picked).strip()
                        src_s["words"] = picked
                    elif co_out - co_in <= 4500:
                        # Keep complete sentence intact (<=4.5s) rather than chopping mid-clause!
                        pass
                    elif in_win:
                        co_out = min(src_s["clip_dur_ms"] or (co_in + 3800), in_win[-1][1] + 90)
                        src_s["clean_text"] = " ".join(w[2] for w in in_win).strip()
                        src_s["words"] = in_win
                elif co_out - co_in > 4500:
                    co_out = co_in + 3600

            src_s["in_ms"] = co_in
            src_s["out_ms"] = co_out
            src_s["story_role"] = "hook"
            src_s["cold_open"] = True
            if is_short_video:
                # On short videos (<35s), MOVE the hook instead of repeating it verbatim seconds later
                kept_sents.pop(best_mid_idx)
                src_s["reason_tags"] = [f"Cold-open Hook ({best_mid_score}đ) đưa lên mở đầu trọn câu (không lặp lại)"]
            else:
                src_s["reason_tags"] = [f"Cold-open Hook ({best_mid_score}đ) kéo lên đầu theo ranh giới mệnh đề"]
            kept_sents[0]["story_role"] = "context"
            kept_sents.insert(0, src_s)

    # Step 5: Resolve breath-padding source overlaps & merge tiny gaps <=250ms within same clip/section
    for k in range(1, len(kept_sents)):
        prev_s = kept_sents[k - 1]
        cur_s = kept_sents[k]
        if (
            not prev_s.get("cold_open")
            and not cur_s.get("cold_open")
            and prev_s["file_path"] == cur_s["file_path"]
            and cur_s["in_ms"] < prev_s["out_ms"]
            and cur_s["out_ms"] > prev_s["in_ms"]
        ):
            # Split padded overlap cleanly at midpoint so neither syllable plays twice!
            mid = (int(prev_s["out_ms"]) + int(cur_s["in_ms"])) // 2
            min_prev_out = int(prev_s["in_ms"]) + 350
            max_cur_in = int(cur_s["out_ms"]) - 350
            split_pt = max(min_prev_out, min(max_cur_in, mid))
            prev_s["out_ms"] = split_pt
            cur_s["in_ms"] = split_pt

    merged_aroll: List[Dict[str, Any]] = []
    for sent in kept_sents:
        if (
            merged_aroll
            and not sent.get("cold_open")
            and not merged_aroll[-1].get("cold_open")
            and merged_aroll[-1]["file_path"] == sent["file_path"]
            and merged_aroll[-1]["story_role"] == sent["story_role"]
            and bool(merged_aroll[-1]["is_live_demo"]) == bool(sent["is_live_demo"])
            and (merged_aroll[-1]["out_ms"] - merged_aroll[-1]["in_ms"]) < 4200
            and 0 <= (sent["in_ms"] - merged_aroll[-1]["out_ms"]) <= 250
        ):
            prev = merged_aroll[-1]
            prev["out_ms"] = max(prev["out_ms"], sent["out_ms"])
            prev["clean_text"] = (prev["clean_text"] + " " + sent["clean_text"]).strip()
            prev["srt_to"] = sent["cue_id"]
            prev["words"] = prev["words"] + sent["words"]
        else:
            item = dict(sent)
            item["srt_from"] = sent["cue_id"]
            item["srt_to"] = sent["cue_id"]
            merged_aroll.append(item)

    # Step 6: Pack A-roll timeline + Jump-Cut Punch-In Zoom + Event-Based Section Transitions
    video_segments: List[Dict[str, Any]] = []
    text_segments: List[Dict[str, Any]] = []
    sfx_events: List[Dict[str, Any]] = []
    cuts_log: List[Dict[str, Any]] = []

    cursor_ms = 0
    prev_fp = ""
    prev_role = ""
    prev_scale = 1.0
    last_sfx_ms = -10_000
    custom_sfx_list = [x.strip().lower() for x in re.split(r"[,;\n]+", custom_sfx or "") if x.strip()]

    def _pick_sfx(wanted: str) -> Optional[str]:
        if sfx_mode == "none" or not wanted:
            return None
        if sfx_mode == "custom" and custom_sfx_list:
            for c in custom_sfx_list:
                if wanted in c or c in wanted:
                    return c
            return custom_sfx_list[0]
        return wanted

    aroll_timeline_spans: List[Dict[str, Any]] = []

    for idx, seg in enumerate(merged_aroll):
        dur_ms = max(450, int(seg["out_ms"]) - int(seg["in_ms"]))
        role = seg["story_role"]

        # Jump-cut punch-in zoom ONLY when consecutive cuts are same-clip jump cuts!
        is_jump_cut = bool(idx > 0 and seg["file_path"] == prev_fp and not seg.get("cold_open"))
        if is_jump_cut:
            scale = 1.08 if prev_scale <= 1.01 else 1.0
        else:
            scale = 1.0

        # Section transition ONLY at cold-open -> body or major role shift (hook -> context/value, value -> cta)
        trans = None
        if idx == 1 and merged_aroll[0].get("cold_open"):
            trans = prof["chapter_trans"]
        elif idx > 0 and role != prev_role and role in ("value", "cta") and not is_jump_cut:
            trans = prof["chapter_trans"]

        reason_bits = list(seg.get("reason_tags") or [])
        reason_bits.append(f"Vai trò {role.upper()} · cắt đúng ranh giới câu")
        if is_jump_cut and scale > 1.01:
            reason_bits.append("Zoom 108% che jump-cut")
        if seg.get("is_live_demo"):
            reason_bits.append("Giữ mặt Host (đang demo trực tiếp)")
        reason_str = " · ".join(reason_bits)

        vseg = {
            "file_path": seg["file_path"],
            "track": "a_roll",
            "srt_from": seg["srt_from"],
            "srt_to": seg["srt_to"],
            "in_ms": seg["in_ms"],
            "out_ms": seg["out_ms"],
            "timeline_start_ms": cursor_ms,
            "speed": 1.0,
            "scale": scale,
            "motion_feel": "slow_push_in" if (role in ("cta", "twist") and dur_ms >= 2000) else None,
            "mute": False,
            "is_asmr": False,
            "volume": 1.0,
            "transition": trans,
            "transcript": seg["clean_text"],
            "story_role": role,
            "bgm_dropout": bool(role == "twist"),
            "cold_open": bool(seg.get("cold_open")),
            "edit_reason": reason_str,
        }
        video_segments.append(vseg)
        aroll_timeline_spans.append({
            "seg": vseg,
            "meta": seg,
            "tl_start": cursor_ms,
            "tl_end": cursor_ms + dur_ms,
            "dur_ms": dur_ms,
        })
        cuts_log.append({
            "index": len(cuts_log) + 1,
            "track": "a_roll",
            "clip": seg["filename"],
            "start_s": round(cursor_ms / 1000.0, 2),
            "dur_s": round(dur_ms / 1000.0, 2),
            "role": role,
            "reason": reason_str,
        })

        # Captions + event-based SFX (cooldown >= 3.8s)
        kws = extract_vietnamese_keywords(seg["clean_text"], max_keywords=2)
        archetype = (
            "hook_title" if role == "hook"
            else ("cta_badge" if role == "cta"
                  else ("stat_metric" if (role == "twist" or (_NUM_RE.search(seg["clean_text"]) and kws)) else "emphasis_caption"))
        )
        tseg: Dict[str, Any] = {
            "text": seg["clean_text"],
            "archetype": archetype,
            "role": archetype,
            "srt_from": seg["srt_from"],
            "srt_to": seg["srt_to"],
            "start_ms": cursor_ms,
            "end_ms": cursor_ms + dur_ms,
            "duration_ms": dur_ms,
            "x_pos": 0.0,
            "y_pos": -0.58 if archetype == "emphasis_caption" else 0.52,
            "animate": True,
        }
        if kws:
            tseg["keywords"] = kws
            tseg["highlight_color"] = "#FFD60A"
        if seg.get("words"):
            tl_w = []
            for ws, we, wt in seg["words"]:
                if we >= seg["in_ms"] and ws <= seg["out_ms"]:
                    tl_w.append([
                        max(cursor_ms, cursor_ms + (ws - seg["in_ms"])),
                        min(cursor_ms + dur_ms, cursor_ms + (we - seg["in_ms"])),
                        wt,
                    ])
            if tl_w:
                tseg["words"] = tl_w
        text_segments.append(tseg)

        wanted_sfx = None
        sfx_level = "accent"
        if role == "hook" and idx == 0:
            wanted_sfx = "pop"
            sfx_level = "accent"
        elif role == "twist":
            wanted_sfx = "impact"
            sfx_level = "hit"
        elif idx == 1 and merged_aroll[0].get("cold_open"):
            wanted_sfx = "whoosh"
            sfx_level = "soft"
        elif archetype == "stat_metric":
            wanted_sfx = "ding"
            sfx_level = "accent"
        elif role == "cta":
            wanted_sfx = "pop"
            sfx_level = "soft"
        chosen_sfx = _pick_sfx(wanted_sfx or "")
        if chosen_sfx and (cursor_ms - last_sfx_ms >= prof["sfx_cooldown_ms"]):
            sfx_events.append({
                "sfx_type": chosen_sfx,
                "type": chosen_sfx,
                "level": sfx_level,
                "start_ms": cursor_ms,
                "timeline_start_ms": cursor_ms,
                "volume": 0.55,
                "reason": f"Sự kiện {role if role == 'twist' else archetype}",
            })
            last_sfx_ms = cursor_ms

        cursor_ms += dur_ms
        prev_fp = seg["file_path"]
        prev_role = role
        prev_scale = scale

    total_timeline_ms = cursor_ms

    # Step 7: Semantic B-Roll Placement (protects Hook 2.5s, CTA 2.2s, Live-Demo, no zero-relevance fallback & no duplicate frames!)
    broll_pool, broll_drops = _build_broll_catalog(clips, shot_log_map=shot_log_map, broll_selection=broll_selection)
    dropped_log.extend(broll_drops)

    broll_segments: List[Dict[str, Any]] = []
    last_broll_end_ms = -1
    last_broll_fn = ""
    for sp_info in aroll_timeline_spans:
        if not broll_pool:
            break
        tl_s = sp_info["tl_start"]
        tl_e = sp_info["tl_end"]
        dur_ms = sp_info["dur_ms"]
        meta = sp_info["meta"]
        role = meta["story_role"]

        # Strict protection rules
        if role in ("hook", "cta"):
            continue
        if meta.get("is_live_demo"):
            continue
        if tl_e <= 2500:
            continue
        if total_timeline_ms > 6000 and tl_s >= total_timeline_ms - 2200:
            continue
        if dur_ms < 1450:
            continue

        ov_start = max(tl_s, 2500)
        # Keep breathing gap >= 1.2s between consecutive B-roll overlays so speaker remains present
        if last_broll_end_ms > 0 and ov_start < last_broll_end_ms + 1100:
            ov_start = last_broll_end_ms + 1100
        avail_span = min(tl_e, max(ov_start, total_timeline_ms - 2000)) - ov_start
        if avail_span < prof["min_broll_ms"]:
            continue

        target_ov = min(avail_span, prof["max_broll_ms"], max(prof["min_broll_ms"], prof["target_broll_ms"]))
        # Only consider B-roll clips that still have a fresh non-overlapping window >= 1100ms
        fresh_pool = [
            it for it in broll_pool
            if _pick_window_for_broll(it, int(target_ov), min_fresh_ms=1100, allow_overlap=False) is not None
        ]
        if not fresh_pool:
            continue

        matched_b, match_score, hit_words = _match_best_broll(
            meta["clean_text"],
            fresh_pool,
            last_used_fn=last_broll_fn,
            require_semantic=True,
        )
        if not matched_b:
            continue

        picked_win = _pick_window_for_broll(matched_b, int(target_ov), min_fresh_ms=1100, allow_overlap=False)
        if not picked_win:
            continue
        b_in, b_out = picked_win
        actual_dur = min(int(target_ov), max(0, b_out - b_in))
        if actual_dur < 1100:
            continue
        b_out = b_in + actual_dur

        # If A-roll had a transition right underneath this B-roll, clear the hidden transition!
        if abs(ov_start - tl_s) < 200 and sp_info["seg"].get("transition"):
            sp_info["seg"]["transition"] = None

        hit_txt = f"khớp từ khóa '{', '.join(hit_words)}'" if hit_words else f"ghim ưu tiên Q={int(matched_b['quality'])}"
        b_reason = f"B-roll {hit_txt} (điểm {match_score}, đoạn mượt {b_in/1000:.1f}-{b_out/1000:.1f}s)"

        bseg = {
            "file_path": matched_b["file_path"],
            "track": "b_roll",
            "srt_from": meta["srt_from"],
            "in_ms": b_in,
            "out_ms": b_out,
            "timeline_start_ms": ov_start,
            "speed": 1.0,
            "scale": 1.0,
            "motion_feel": "slow_push_in",
            "mute": True,
            "is_asmr": False,
            "volume": 0.0,
            "transition": None,
            "story_role": "broll_overlay",
            "_semantic_hits": hit_words,
            "edit_reason": b_reason,
        }
        broll_segments.append(bseg)
        cuts_log.append({
            "index": len(cuts_log) + 1,
            "track": "b_roll",
            "clip": matched_b["filename"],
            "start_s": round(ov_start / 1000.0, 2),
            "dur_s": round(actual_dur / 1000.0, 2),
            "role": "broll",
            "reason": b_reason,
        })

        # Event SFX when entering first B-roll or section shift (respecting cooldown)
        sw_sfx = _pick_sfx("swish")
        if sw_sfx and (ov_start - last_sfx_ms >= prof["sfx_cooldown_ms"]):
            sfx_events.append({
                "sfx_type": sw_sfx,
                "type": sw_sfx,
                "start_ms": ov_start,
                "timeline_start_ms": ov_start,
                "volume": 0.45,
                "reason": "Vào B-roll minh họa",
            })
            last_sfx_ms = ov_start

        matched_b["times_used"] += 1
        matched_b.setdefault("used_ranges", []).append((b_in, b_out))
        last_broll_end_ms = ov_start + actual_dur
        last_broll_fn = matched_b["fn_l"]

    resolved_pack = prof["theme_default"] if theme_pack_id in ("auto", "", None) else theme_pack_id
    plan: Dict[str, Any] = {
        "project_name": project_name,
        "project_aspect_ratio": str(analysis_data.get("project_aspect_ratio") or "9:16"),
        "theme_pack_id": resolved_pack,
        "mode": mode,
        "timeline": {
            "video_segments": video_segments + broll_segments,
            "audio_segments": [],
            "sfx_events": sfx_events,
            "text_segments": text_segments,
        },
    }

    # Step 8: Enrich keywords / Key Layout + Auto-QC check + Editorial Receipt
    plan, _ = enrich_karaoke_keywords_and_key_layout(
        plan,
        enable_keyword_hl=True,
        enable_key_layout=enable_key_layout,
        main_key=main_key,
    )
    qc_rep = run_timeline_auto_qc(plan, source_dir="")
    plan["editorial_receipt"] = compute_editorial_receipt(
        plan, mode=mode, cuts_log=cuts_log, dropped_log=dropped_log, engine_label="smart_editor_v1", qc_report=qc_rep
    )
    return plan


# ---------------------------------------------------------------------------
# POST-GEMINI LOGICAL GUARDRAIL (Refines Gemini or external JSON plans)
# ---------------------------------------------------------------------------

def refine_director_plan(
    plan_obj: Dict[str, Any],
    analysis_data: Optional[Dict[str, Any]] = None,
    mode: str = "review",
    sfx_mode: str = "auto",
    broll_selection: Optional[Dict[str, List[str]]] = None,
    source_dir: str = "",
    enable_key_layout: bool = False,
    main_key: str = "",
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """
    Logical editorial guardrail run AFTER Gemini Director (or any JSON plan):
      - Removes dead-weight fillers & repeat takes via editorial_qc.
      - Snaps A-roll cuts away from mid-word boundaries using analysis_data word timestamps.
      - Protects Hook (2.5s), CTA (2.0s), and Live-Demo windows from B-roll covering speaker face.
      - Enforces B-roll clean windows (avoids LOW_QUALITY / excluded / fail_zones_ms).
      - Applies punch-in zoom ONLY on same-clip jump cuts, clears hidden transitions, enforces SFX cooldown.
      - Runs Auto-QC fix & attaches explainable `editorial_receipt`.
    """
    plan = copy.deepcopy(plan_obj or {})
    notes: List[str] = []
    dropped_log: List[Dict[str, Any]] = []

    # 1. Dead-weight filler + repeat-take cleanup
    plan, dw_rep = apply_dead_weight_trim_to_plan(plan)
    if dw_rep.get("removed_segments"):
        notes.append(f"loại {dw_rep['removed_segments']} take lặp/đoạn đệm")
        dropped_log.append({"clip": "Timeline", "text": "", "reason": f"Loại {dw_rep['removed_segments']} take lặp / đoạn đệm"})
    if dw_rep.get("cleaned_captions"):
        notes.append(f"lọc {dw_rep['cleaned_captions']} câu từ đệm")

    # Build lookup tables from analysis_data
    clips = list((analysis_data or {}).get("clips") or [])
    clip_by_fn: Dict[str, Dict[str, Any]] = {}
    clip_words: Dict[str, List[Tuple[int, int, str]]] = {}
    live_demo_by_fn: Dict[str, List[Tuple[int, int]]] = {}
    for c in clips:
        meta = c.get("metadata") or {}
        fp = str(meta.get("path") or meta.get("file_path") or "")
        fn_l = str(meta.get("filename") or Path(fp).name).lower()
        if not fn_l:
            continue
        clip_by_fn[fn_l] = c
        ws_all: List[Tuple[int, int, str]] = []
        for sp in c.get("speech_segments") or []:
            ws_all.extend(_parse_words(sp.get("words")))
        ws_all.sort(key=lambda x: x[0])
        clip_words[fn_l] = ws_all
        live_demo_by_fn[fn_l] = [
            (int(w.get("in_ms") or 0), int(w.get("out_ms") or 0))
            for w in (c.get("live_demo_windows_ms") or [])
            if isinstance(w, dict)
        ]

    tl = plan.setdefault("timeline", {})
    vsegs = list(tl.get("video_segments") or [])
    arolls = [s for s in vsegs if str(s.get("track") or "a_roll").lower() != "b_roll"]
    brolls = [s for s in vsegs if str(s.get("track") or "a_roll").lower() == "b_roll"]

    # 2. Snap A-roll cuts away from mid-word slices + repack + jump-cut punch-in zoom
    snapped_words = 0
    cursor = 0
    prev_fp = ""
    prev_scale = 1.0
    demo_tl_windows: List[Tuple[int, int]] = []

    for idx, a in enumerate(arolls):
        fp = str(a.get("file_path") or "")
        fn_l = Path(fp).name.lower() if fp else ""
        in_ms = max(0, int(a.get("in_ms") or 0))
        out_ms = max(in_ms + 300, int(a.get("out_ms") or in_ms + 1000))
        c_meta = (clip_by_fn.get(fn_l) or {}).get("metadata") or {}
        full_dur = int(c_meta.get("duration_ms") or 0)
        cwords = clip_words.get(fn_l) or []
        if cwords:
            for ws, we, _ in cwords:
                if ws + 25 < in_ms < we - 25:
                    in_ms = max(0, ws - 70)
                    snapped_words += 1
                    break
            for ws, we, _ in cwords:
                if ws + 25 < out_ms < we - 25:
                    out_ms = min(full_dur, we + 110) if full_dur > 0 else (we + 110)
                    snapped_words += 1
                    break
        if full_dur > 0:
            out_ms = min(full_dur, out_ms)
        a["in_ms"] = in_ms
        a["out_ms"] = max(in_ms + 350, out_ms)
        spd = max(0.25, min(4.0, float(a.get("speed") or 1.0)))
        eff_dur = max(350, int(round((a["out_ms"] - a["in_ms"]) / spd)))
        a["timeline_start_ms"] = cursor

        # Project live-demo windows onto timeline
        for d0, d1 in live_demo_by_fn.get(fn_l) or []:
            ov0 = max(in_ms, d0)
            ov1 = min(a["out_ms"], d1)
            if ov1 > ov0 + 200:
                demo_tl_windows.append((cursor + int((ov0 - in_ms) / spd), cursor + int((ov1 - in_ms) / spd)))

        # Jump-cut zoom hygiene if not locked
        if idx > 0 and fp and fp == prev_fp and float(a.get("scale") or 1.0) == 1.0 and not a.get("locked"):
            a["scale"] = 1.08 if prev_scale <= 1.01 else 1.0
        prev_scale = float(a.get("scale") or 1.0)
        prev_fp = fp
        cursor += eff_dur

    total_ms = cursor
    if snapped_words:
        notes.append(f"căn lại {snapped_words} mốc cắt tránh đứt chữ")

    # 3. Validate B-roll against excluded/low-quality/fail-zones/Hook/CTA/Live-Demo
    excluded_set = {Path(p).name.lower() for p in ((broll_selection or {}).get("excluded") or [])}
    pinned_set = {Path(p).name.lower() for p in ((broll_selection or {}).get("pinned") or [])}
    clean_brolls: List[Dict[str, Any]] = []
    broll_fixed = 0
    demo_protected = 0
    last_b_end = -1
    last_b_fn = ""

    for b in sorted(brolls, key=lambda x: int(x.get("timeline_start_ms") or 0)):
        fp = str(b.get("file_path") or "")
        fn_l = Path(fp).name.lower() if fp else ""
        st = max(0, int(b.get("timeline_start_ms") or 0))
        in_ms = max(0, int(b.get("in_ms") or 0))
        out_ms = max(in_ms + 450, int(b.get("out_ms") or in_ms + 2000))
        spd = max(0.25, min(4.0, float(b.get("speed") or 1.0)))
        eff_dur = max(450, int(round((out_ms - in_ms) / spd)))

        if not b.get("locked"):
            if fn_l in excluded_set and fn_l not in pinned_set:
                dropped_log.append({"clip": Path(fp).name, "text": "", "reason": "B-roll trong danh sách loại"})
                broll_fixed += 1
                continue
            # Protect Hook 2.5s & CTA 2.0s in talking modes
            if arolls and mode != "food_silent":
                if st < 2500 and total_ms > 5000:
                    dropped_log.append({"clip": Path(fp).name, "text": "", "reason": "Gỡ B-roll che mặt ở 2.5s Hook"})
                    broll_fixed += 1
                    continue
                if total_ms > 7000 and st >= total_ms - 2000:
                    dropped_log.append({"clip": Path(fp).name, "text": "", "reason": "Gỡ B-roll che mặt ở CTA cuối"})
                    broll_fixed += 1
                    continue
                # Protect live-demo windows
                if any(not (st + eff_dur < d0 or st > d1) for d0, d1 in demo_tl_windows):
                    dropped_log.append({"clip": Path(fp).name, "text": "", "reason": "Gỡ B-roll che lúc Host đang demo sản phẩm"})
                    demo_protected += 1
                    continue
            # Snap away from fail_zones_ms if clip exists in analysis
            c_info = clip_by_fn.get(fn_l)
            if c_info:
                usable = c_info.get("usable_segment") or {}
                if str(usable.get("recommended_use") or "").upper() == "LOW_QUALITY" and fn_l not in pinned_set:
                    dropped_log.append({"clip": Path(fp).name, "text": "", "reason": "Gỡ B-roll mờ/rung (LOW_QUALITY)"})
                    broll_fixed += 1
                    continue
                fzs = usable.get("fail_zones_ms") or []
                hits_fail = any(
                    isinstance(fz, dict) and not (out_ms <= int(fz.get("in_ms") or 0) or in_ms >= int(fz.get("out_ms") or 0))
                    for fz in fzs
                )
                if hits_fail:
                    wins = _extract_broll_windows(c_info)
                    if wins:
                        w0, w1, _ = wins[0]
                        b["in_ms"] = w0
                        b["out_ms"] = min(w1, w0 + max(1200, out_ms - in_ms))
                        broll_fixed += 1

            # Clamp B-roll max duration (4.2s) & no overlap / back-to-back duplicate
            eff_dur = int(round((int(b["out_ms"]) - int(b["in_ms"])) / spd))
            if eff_dur > 4200:
                b["out_ms"] = int(b["in_ms"]) + int(round(3600 * spd))
                eff_dur = 3600
            if st < last_b_end - 100 or (fn_l == last_b_fn and st - last_b_end < 1500):
                broll_fixed += 1
                continue

        clean_brolls.append(b)
        last_b_end = st + eff_dur
        last_b_fn = fn_l

    if broll_fixed:
        notes.append(f"tối ưu {broll_fixed} B-roll (loại mờ/trùng/che Hook)")
    if demo_protected:
        notes.append(f"bảo vệ {demo_protected} đoạn Host demo")

    tl["video_segments"] = arolls + clean_brolls

    # 4. Enforce SFX cooldown (>= 3.5s) and sfx_mode == "none"
    if sfx_mode == "none":
        tl["sfx_events"] = []
    else:
        raw_sfxs = sorted(
            [e for e in (tl.get("sfx_events") or []) if isinstance(e, dict)],
            key=lambda x: int(x.get("start_ms") or x.get("timeline_start_ms") or 0),
        )
        kept_sfxs: List[Dict[str, Any]] = []
        last_s = -10_000
        for ev in raw_sfxs:
            t_ms = int(ev.get("start_ms") or ev.get("timeline_start_ms") or 0)
            if t_ms - last_s >= 3500:
                kept_sfxs.append(ev)
                last_s = t_ms
        if len(kept_sfxs) < len(raw_sfxs):
            notes.append(f"giảm {len(raw_sfxs) - len(kept_sfxs)} SFX quá dày (<3.5s)")
        tl["sfx_events"] = kept_sfxs

    # 5. Enrich karaoke keywords + optional Key Layout + Auto-QC fix
    plan, _ = enrich_karaoke_keywords_and_key_layout(
        plan,
        enable_keyword_hl=True,
        enable_key_layout=enable_key_layout,
        main_key=main_key,
    )
    plan, qc_rep = auto_fix_timeline_qc(plan, source_dir=source_dir)

    # Build cuts log for receipt from the updated post-QC plan timeline
    tl_final = plan.get("timeline") or {}
    cuts_log: List[Dict[str, Any]] = []
    for idx, seg in enumerate(tl_final.get("video_segments") or [], start=1):
        d_ms = max(0, int(seg.get("out_ms") or 0) - int(seg.get("in_ms") or 0))
        cuts_log.append({
            "index": idx,
            "track": str(seg.get("track") or "a_roll"),
            "clip": Path(str(seg.get("file_path") or "")).name,
            "start_s": round(int(seg.get("timeline_start_ms") or 0) / 1000.0, 2),
            "dur_s": round(d_ms / 1000.0, 2),
            "role": str(seg.get("story_role") or seg.get("track") or "a_roll"),
            "reason": str(seg.get("edit_reason") or "Đạo diễn AI + đã kiểm luật Smart Editor"),
        })

    receipt = compute_editorial_receipt(
        plan,
        mode=mode,
        cuts_log=cuts_log,
        dropped_log=dropped_log,
        engine_label="gemini_v3+smart_editor_v1",
        qc_report=qc_rep,
    )
    plan["editorial_receipt"] = receipt
    return plan, {"notes": notes, "qc_report": qc_rep, "receipt": receipt}
