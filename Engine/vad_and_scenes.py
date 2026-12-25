#!/usr/bin/env python3
"""
vad_and_scenes.py - Editor Lo v3.1 Core Intelligence Helpers (Zero Extra Pip Dependencies).

Provides 4 silent core upgrades using only Python stdlib + bundled OpenCV/NumPy:
  1. detect_scene_cuts_opencv()          -> PySceneDetect-style shot boundary detection for long (>30s) clips
  2. detect_active_face_crop_x()         -> Smooth Face-Tracked 9:16 Auto-Reframe (clipsmith/shortrizz style)
  3. apply_auto_editor_breath_margins()  -> Auto-Editor style 160ms/180ms breath padding & filler word detection
  4. expand_karaoke_text_segments()      -> CapCut/Hormozi 2-4 word Karaoke caption chunking
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

VI_FILLER_TOKENS = {
    "à", "ờ", "ờm", "ừ", "ừm", "ưm", "ơ", "ơ...", "uh", "um", "uhm", "er", "erm",
}


def detect_scene_cuts_opencv(
    video_path: str,
    min_scene_sec: float = 2.0,
    threshold: float = 27.0,
    max_shots: int = 24,
) -> List[Dict[str, int]]:
    """
    Fast PySceneDetect-style shot boundary detector on long clips (>30s) using bundled OpenCV.
    Samples at ~2 fps on 160x90 HSV frames so a 3-minute clip scans in <1.5s on CPU.
    Returns list of {"in_ms": int, "out_ms": int, "score": int}.
    """
    try:
        import cv2  # type: ignore
        import numpy as np  # type: ignore
    except Exception:
        return []

    p = Path(str(video_path or ""))
    if not p.is_file():
        return []

    cap = cv2.VideoCapture(str(p))
    if not cap.isOpened():
        return []

    try:
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 30.0)
        total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        if fps <= 0 or total_frames <= 0:
            return []
        total_ms = int(round((total_frames / fps) * 1000.0))
        if total_ms < 28_000:
            return []

        step_frames = max(1, int(round(fps * 0.5)))  # ~2 fps scan
        cuts_ms: List[int] = [0]
        prev_hsv = None
        last_cut_ms = 0
        min_gap_ms = int(round(min_scene_sec * 1000.0))

        frame_idx = 0
        while frame_idx < total_frames and len(cuts_ms) < max_shots:
            cap.set(cv2.CAP_PROP_POS_FRAMES, frame_idx)
            ok, frame = cap.read()
            if not ok or frame is None:
                break
            small = cv2.resize(frame, (160, 90), interpolation=cv2.INTER_AREA)
            hsv = cv2.cvtColor(small, cv2.COLOR_BGR2HSV).astype(np.float32)
            cur_ms = int(round((frame_idx / fps) * 1000.0))
            if prev_hsv is not None and (cur_ms - last_cut_ms) >= min_gap_ms:
                diff = float(np.mean(np.abs(hsv - prev_hsv)))
                if diff >= threshold:
                    cuts_ms.append(cur_ms)
                    last_cut_ms = cur_ms
            prev_hsv = hsv
            frame_idx += step_frames

        if total_ms - cuts_ms[-1] >= 1200:
            cuts_ms.append(total_ms)
        elif len(cuts_ms) > 1:
            cuts_ms[-1] = total_ms

        shots: List[Dict[str, int]] = []
        for i in range(len(cuts_ms) - 1):
            s0, s1 = cuts_ms[i], cuts_ms[i + 1]
            if s1 - s0 >= 1000:
                shots.append({"in_ms": s0, "out_ms": s1, "dur_ms": s1 - s0})
        return shots if len(shots) >= 2 else []
    except Exception:
        return []
    finally:
        cap.release()


def detect_active_face_crop_x(
    video_path: str,
    in_ms: int = 0,
    out_ms: int = 0,
    sample_count: int = 5,
) -> Dict[str, Any]:
    """
    Detect dominant speaker horizontal center (0.0..1.0) inside [in_ms, out_ms]
    using OpenCV bundled Haar cascade for smooth 16:9 -> 9:16 Auto-Reframe.
    Returns {"found": bool, "crop_x_norm": float, "capcut_transform_x": float}.
    """
    default_res = {"found": False, "crop_x_norm": 0.5, "capcut_transform_x": 0.0}
    try:
        import cv2  # type: ignore
    except Exception:
        return default_res

    p = Path(str(video_path or ""))
    if not p.is_file():
        return default_res

    cascade_path = ""
    try:
        cascade_path = str(Path(cv2.data.haarcascades) / "haarcascade_frontalface_default.xml")
    except Exception:
        return default_res
    if not os.path.isfile(cascade_path):
        return default_res

    detector = cv2.CascadeClassifier(cascade_path)
    if detector.empty():
        return default_res

    cap = cv2.VideoCapture(str(p))
    if not cap.isOpened():
        return default_res

    try:
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 30.0)
        total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        vid_w = float(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 1920.0)
        vid_h = float(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 1080.0)
        if fps <= 0 or total_frames <= 0 or vid_w <= vid_h:
            # Already vertical/square — no horizontal reframe needed
            return default_res

        total_ms = int(round((total_frames / fps) * 1000.0))
        s_ms = max(0, min(total_ms - 200, int(in_ms)))
        e_ms = max(s_ms + 200, min(total_ms, int(out_ms) if out_ms > s_ms else total_ms))
        n = max(2, min(7, int(sample_count)))
        face_xs: List[float] = []

        for i in range(n):
            frac = (i + 0.5) / n
            t_ms = s_ms + int(round((e_ms - s_ms) * frac))
            cap.set(cv2.CAP_PROP_POS_MSEC, float(t_ms))
            ok, frame = cap.read()
            if not ok or frame is None:
                continue
            h, w = frame.shape[:2]
            scale = min(1.0, 480.0 / max(1, w))
            small = cv2.resize(frame, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA)
            gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
            faces = detector.detectMultiScale(gray, scaleFactor=1.15, minNeighbors=4, minSize=(28, 28))
            if len(faces) > 0:
                # Pick largest (closest/primary) face
                best = max(faces, key=lambda r: int(r[2]) * int(r[3]))
                cx = (float(best[0]) + float(best[2]) * 0.5) / max(1.0, float(small.shape[1]))
                face_xs.append(max(0.18, min(0.82, cx)))

        if not face_xs:
            return default_res

        face_xs.sort()
        median_x = face_xs[len(face_xs) // 2]
        # CapCut transform.x shifts frame opposite to face offset (positive shifts right, negative shifts left)
        # Clamp inside safe crop bounds so black bars never appear on 16:9 -> 9:16 fill!
        capcut_tx = round(max(-0.42, min(0.42, (0.5 - median_x) * 1.45)), 3)
        return {
            "found": True,
            "crop_x_norm": round(median_x, 3),
            "capcut_transform_x": capcut_tx,
        }
    except Exception:
        return default_res
    finally:
        cap.release()


def apply_auto_editor_breath_margins(
    speech_segments: List[Dict[str, Any]],
    total_dur_ms: int = 0,
    pre_margin_ms: int = 160,
    post_margin_ms: int = 180,
    merge_gap_ms: int = 420,
) -> List[Dict[str, Any]]:
    """
    Auto-Editor style breath padding & filler word tagging on Whisper speech segments.
    Prevents choppy word-end clipping while merging tiny micro-pauses (<420ms).
    """
    if not speech_segments:
        return []
    out: List[Dict[str, Any]] = []
    for raw in speech_segments:
        if not isinstance(raw, dict):
            continue
        seg = dict(raw)
        st = max(0, int(seg.get("start_ms") or seg.get("in_ms") or 0) - pre_margin_ms)
        ed = int(seg.get("end_ms") or seg.get("out_ms") or st + 500) + post_margin_ms
        if total_dur_ms > 0:
            ed = min(total_dur_ms, ed)
        if ed <= st:
            continue

        # Detect Vietnamese filler words so AI Director can skip/trim stumbles cleanly
        txt = str(seg.get("text") or "").strip()
        tokens = [re.sub(r"[^\wÀ-ỹ]", "", w.lower()) for w in txt.split()]
        filler_hits = [w for w in tokens if w in VI_FILLER_TOKENS]
        if filler_hits:
            seg["filler_words_detected"] = filler_hits
            seg["is_pure_filler"] = len(filler_hits) >= max(1, len([t for t in tokens if t]))

        seg["breath_in_ms"] = st
        seg["breath_out_ms"] = ed
        if out and st - int(out[-1].get("breath_out_ms") or 0) < merge_gap_ms:
            seg["breath_in_ms"] = int(out[-1].get("breath_out_ms") or st)
        out.append(seg)
    return out


def expand_karaoke_text_segments(
    text_segments: List[Dict[str, Any]],
    words_per_chunk: int = 3,
) -> List[Dict[str, Any]]:
    """
    Expand long caption text segments into crisp 2-4 word Karaoke chunks
    when text segment requests karaoke_word / 2word style.
    """
    out: List[Dict[str, Any]] = []
    for ts in (text_segments or []):
        if not isinstance(ts, dict):
            continue
        arch = str(ts.get("archetype") or ts.get("role") or "").lower()
        txt = " ".join(str(ts.get("text") or "").split()).strip()
        st = int(ts.get("start_ms") or ts.get("timeline_start_ms") or 0)
        ed = int(ts.get("end_ms") or (st + int(ts.get("duration_ms") or 1800)))
        dur = max(400, ed - st)
        words = txt.split()
        if arch in ("karaoke_word", "karaoke", "word_pop") and len(words) > words_per_chunk and dur >= 900:
            chunks = [words[i : i + words_per_chunk] for i in range(0, len(words), words_per_chunk)]
            step = dur / len(chunks)
            for idx, ck in enumerate(chunks):
                c_st = int(round(st + idx * step))
                c_ed = int(round(st + (idx + 1) * step))
                cp = dict(ts)
                cp["text"] = " ".join(ck).upper()
                cp["start_ms"] = c_st
                cp["end_ms"] = max(c_st + 250, c_ed)
                if "duration_ms" in cp:
                    cp["duration_ms"] = cp["end_ms"] - c_st
                out.append(cp)
        else:
            out.append(ts)
    return out
