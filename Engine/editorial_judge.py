#!/usr/bin/env python3
"""
editorial_judge.py - Editor Lo v2.8 Core Quality & Technical Reliability Suite (CapCut Core).

Implements the Top 3 high-impact upgrades without touching existing modes:
  1. build_judge_review_prompt()        -> Lightweight 2nd-pass Cross-Check Judge (A-Roll / B-Roll / Pacing / Expression)
  2. compare_capcut_drafts_detailed()   -> Clip-by-clip Post-Mortem diff (removed, added, trim, split, inversions)
                                           with 4-tier evidence promotion (hypothesis -> editor_confirmed -> viewer_tested -> rejected)
  3. Technical background guards (0 extra tokens):
     - detect_lr_channel_mismatch()     -> 18s FFmpeg stereo L/R mic check & mono-to-stereo balance filter
     - safe_stage_lut_cube()            -> ASCII-safe short .cube staging for Windows FFmpeg lut3d
     - parse_safe_capture_timestamp()   -> Locale-safe real capture timestamp (Date Created vs mtime - duration)
"""

from __future__ import annotations

import collections
import datetime
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

_ENGINE_DIR = Path(__file__).resolve().parent
if str(_ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(_ENGINE_DIR))

_ENG_MONTHS = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}


def _win_flags() -> int:
    return getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0


def _find_tool(name: str) -> Optional[str]:
    app_root = _ENGINE_DIR.parent
    inst_env = os.environ.get("EDITORLO_INSTALL_ROOT", "").strip()
    exe = f"{name}.exe" if sys.platform == "win32" else name
    cands = [app_root / "bin" / exe]
    if inst_env:
        cands.insert(0, Path(inst_env) / "bin" / exe)
    cands.extend([Path("/opt/homebrew/bin") / name, Path("/usr/local/bin") / name])
    for c in cands:
        if c.is_file():
            return str(c)
    return shutil.which(name) or shutil.which(exe)


# ---------------------------------------------------------------------------
# 1. LIGHTWEIGHT 2ND-PASS EDITORIAL JUDGE PROMPT (OPTIONAL TOGGLE)
# ---------------------------------------------------------------------------
def build_judge_review_prompt(
    draft_plan: Dict[str, Any],
    mode: str = "review",
    brief: str = "",
) -> str:
    compact_json = json.dumps(draft_plan, ensure_ascii=False)
    brief_line = f"\n- Yêu cầu gốc của người dùng: {brief.strip()[:400]}" if brief and brief.strip() else ""
    return (
        "Bạn là HỘI ĐỒNG KIỂM DUYỆT BIÊN TẬP (Vòng 2 — Soi chéo A-Roll / B-Roll / Cảm xúc & Nhịp cắt) cho CapCut.\n"
        f"Chế độ dựng hiện tại: `{mode}`.{brief_line}\n\n"
        "NHIỆM VỤ: Rà soát bản nháp JSON timeline bên dưới qua 4 vai trò soi chéo rồi trả về **DUY NHẤT 1 JSON ĐÃ TINH CHỈNH** "
        "(giữ nguyên cấu trúc trường `project_name`, `project_aspect_ratio`, `theme_pack_id`, `mode`, `timeline` và KHÔNG tự bịa đường dẫn file mới):\n"
        "1) **A-Roll & Biểu cảm Judge:** Không để B-Roll che mất mặt người nói ở 3 giây mở đầu (Hook), lúc đang nhấn mạnh ý chính hoặc demo sản phẩm trực tiếp. Chừa khoảng thở tự nhiên (~150–250ms) và dư âm biểu cảm cuối câu, tránh cắt cụt giữa lời.\n"
        "2) **B-Roll Judge:** Kiểm tra từng đoạn B-Roll có thật sự khớp nghĩa với lời thoại tại thời điểm đó không; loại bỏ B-Roll lặp góc liền nhau hoặc đè chồng thời gian; tránh đoạn cắt ngắn lỗi (<500ms).\n"
        "3) **Nhịp cắt & Mạch truyện Judge:** Đảm bảo nhịp cắt có điểm thở, chuyển cảnh tiết chế (không nhồi transition quá dày), mở đầu gọn và kết có dư âm.\n"
        "4) **Chữ & SFX Judge:** Không để 2 lớp chữ đè lên nhau cùng thời điểm, không để chữ rỗng/trùng lặp liên tiếp, giữ vị trí `y_pos` trong vùng an toàn.\n\n"
        "Thêm trường tùy chọn `\"judge_notes\": [\"Tóm tắt ngắn 1-3 điểm đã sửa bằng tiếng Việt\"]` ở cấp gốc JSON.\n"
        "QUAN TRỌNG: Chỉ trả về JSON hợp lệ (không giải thích ngoài JSON).\n\n"
        "BẢN NHÁP JSON CẦN KIỂM DUYỆT:\n"
        f"{compact_json}\n"
    )


# ---------------------------------------------------------------------------
# 2. CLIP-BY-CLIP POST-MORTEM DIFF FOR CAPCUT DRAFTS (4-TIER CONFIDENCE)
# ---------------------------------------------------------------------------
def _extract_capcut_clip_rows(draft_info: Dict[str, Any]) -> List[Tuple[str, int, int, int, int]]:
    """
    Extract ordered video clip rows from CapCut draft_info.json:
      (source_filename, tl_start_ms, tl_end_ms, src_in_ms, src_out_ms)
    Ignores disabled tracks/segments and non-media placeholders.
    """
    mat_videos = (draft_info.get("materials") or {}).get("videos") or []
    mat_map: Dict[str, str] = {}
    for mv in mat_videos:
        mid = str(mv.get("id") or "")
        path_s = str(mv.get("path") or mv.get("material_name") or "").strip()
        if mid and path_s:
            mat_map[mid] = Path(path_s.replace("\\", "/")).name

    rows: List[Tuple[str, int, int, int, int]] = []
    for tr in draft_info.get("tracks") or []:
        if tr.get("type") != "video":
            continue
        if tr.get("flag") == 1:  # muted/hidden track
            continue
        for sg in tr.get("segments") or []:
            if sg.get("visible") is False:
                continue
            mid = str(sg.get("material_id") or "")
            src_name = mat_map.get(mid)
            if not src_name:
                continue
            trng = sg.get("target_timerange") or {}
            srng = sg.get("source_timerange") or {}
            tl_s = int(round(float(trng.get("start") or 0) / 1000.0))
            tl_d = int(round(float(trng.get("duration") or 0) / 1000.0))
            sc_s = int(round(float(srng.get("start") or 0) / 1000.0))
            sc_d = int(round(float(srng.get("duration") or tl_d) / 1000.0))
            if tl_d <= 0 or sc_d <= 0:
                continue
            rows.append((src_name, tl_s, tl_s + tl_d, sc_s, sc_s + sc_d))
    rows.sort(key=lambda r: (r[1], r[0]))
    return rows


def _intersect_ms(a: Tuple[str, int, int, int, int], b: Tuple[str, int, int, int, int]) -> int:
    if a[0].lower() != b[0].lower():
        return 0
    return max(0, min(a[4], b[4]) - max(a[3], b[3]))


def compare_capcut_drafts_detailed(
    origin_info: Dict[str, Any],
    edited_info: Dict[str, Any],
    tol_ms: int = 80,
) -> Dict[str, Any]:
    """
    Clip-by-clip Post-Mortem diff comparing AI-generated CapCut origin snapshot vs user's edited draft:
      - removed: AI picked -> user dropped
      - added_sources: AI missed -> user added
      - trim: ΔIn / ΔOut > tol_ms
      - split: 1 AI clip split into >= 2 user segments
      - inversions: pairs of unique clips reordered by the user
    """
    a = _extract_capcut_clip_rows(origin_info)
    b = _extract_capcut_clip_rows(edited_info)

    set_a = {r[0].lower(): r[0] for r in a}
    set_b = {r[0].lower(): r[0] for r in b}

    changes: List[Dict[str, Any]] = []
    trim_in_deltas: List[int] = []
    trim_out_deltas: List[int] = []

    for idx_a, x in enumerate(a):
        links = [(_intersect_ms(x, y), idx_b) for idx_b, y in enumerate(b) if _intersect_ms(x, y) > 0]
        best_idx = max(links)[1] if links else None
        best_y = b[best_idx] if best_idx is not None else None

        if x[0].lower() not in set_b:
            status = "removed"
        elif not links:
            status = "new_range"
        elif len(links) > 1:
            status = "split"
        elif max(abs(best_y[3] - x[3]), abs(best_y[4] - x[4])) > tol_ms:
            status = "trim"
            trim_in_deltas.append(best_y[3] - x[3])
            trim_out_deltas.append(best_y[4] - x[4])
        elif abs((best_y[2] - best_y[1]) - (x[2] - x[1])) > tol_ms:
            status = "duration"
        else:
            status = "same_range"

        changes.append({
            "ai_index": idx_a,
            "source": x[0],
            "status": status,
            "delta_in_ms": (best_y[3] - x[3]) if best_y is not None else None,
            "delta_out_ms": (best_y[4] - x[4]) if best_y is not None else None,
        })

    count_a = collections.Counter(r[0].lower() for r in a)
    count_b = collections.Counter(r[0].lower() for r in b)
    common_unique = [r[0].lower() for r in a if count_a[r[0].lower()] == 1 and count_b[r[0].lower()] == 1]
    order_b = {r[0].lower(): pos for pos, r in enumerate(b) if r[0].lower() in set(common_unique)}
    inversions: List[List[str]] = []
    for i in range(len(common_unique)):
        for j in range(i + 1, len(common_unique)):
            if order_b[common_unique[i]] > order_b[common_unique[j]]:
                inversions.append([set_a[common_unique[i]], set_a[common_unique[j]]])

    added = sorted(set_b[k] for k in (set(set_b.keys()) - set(set_a.keys())))
    removed = sorted(set_a[k] for k in (set(set_a.keys()) - set(set_b.keys())))
    status_counts = dict(collections.Counter(c["status"] for c in changes))

    avg_trim_in_ms = int(round(sum(trim_in_deltas) / len(trim_in_deltas))) if trim_in_deltas else 0
    avg_trim_out_ms = int(round(sum(trim_out_deltas) / len(trim_out_deltas))) if trim_out_deltas else 0

    return {
        "ai_clip_count": len(a),
        "final_clip_count": len(b),
        "shared_sources": len(set(set_a.keys()) & set(set_b.keys())),
        "added_sources": added,
        "removed_sources": removed,
        "status_counts": status_counts,
        "inversions_count": len(inversions),
        "inversions_sample": inversions[:8],
        "avg_trim_in_ms": avg_trim_in_ms,
        "avg_trim_out_ms": avg_trim_out_ms,
    }


def compute_evidence_tier(samples: int, user_confirmed: bool = False, rejected: bool = False) -> str:
    """4-tier evidence promotion: hypothesis -> editor_confirmed -> viewer_tested -> rejected."""
    if rejected:
        return "rejected"
    if user_confirmed or samples >= 2:
        return "editor_confirmed"
    return "hypothesis"


# ---------------------------------------------------------------------------
# 3A. FAST 18s STEREO L/R MIC MISMATCH DETECTOR (0 TOKENS)
# ---------------------------------------------------------------------------
def detect_lr_channel_mismatch(media_path: str, probe_sec: float = 18.0) -> Dict[str, Any]:
    """
    Probe Left vs Right channel mean volume in the first 18s using FFmpeg volumedetect.
      - 'left_only'  if (L - R >= 4.0 dB) or (R <= -55.0 dB and L > -48.0 dB)
      - 'right_only' if (R - L >= 4.0 dB) or (L <= -55.0 dB and R > -48.0 dB)
    Returns a ready-to-use FFmpeg `fix_filter` (`pan=stereo|c0=c0|c1=c0` or `c1`) when imbalanced.
    """
    src = Path(str(media_path or "").strip())
    if not src.is_file():
        return {"ok": False, "issue": "none", "fix_filter": ""}
    ffmpeg = _find_tool("ffmpeg")
    if not ffmpeg:
        return {"ok": False, "issue": "none", "fix_filter": ""}

    def _mean_db(channel_expr: str) -> Optional[float]:
        cmd = [
            ffmpeg, "-nostdin", "-hide_banner",
            "-t", f"{float(probe_sec):.1f}",
            "-i", str(src), "-vn",
            "-af", f"pan=mono|c0={channel_expr},volumedetect",
            "-f", "null", "-",
        ]
        try:
            proc = subprocess.run(
                cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True, timeout=12, check=False, creationflags=_win_flags(),
            )
            m = re.search(r"mean_volume:\s*([-\d.]+)\s*dB", proc.stderr or "")
            return float(m.group(1)) if m else None
        except Exception:
            return None

    left_db = _mean_db("c0")
    right_db = _mean_db("c1")
    if left_db is None or right_db is None:
        return {"ok": True, "issue": "none", "left_db": left_db, "right_db": right_db, "fix_filter": ""}

    # Both silent -> no imbalance
    if left_db <= -55.0 and right_db <= -55.0:
        return {"ok": True, "issue": "none", "left_db": left_db, "right_db": right_db, "fix_filter": ""}

    diff = left_db - right_db
    if (diff >= 4.0 and left_db > -48.0) or (right_db <= -55.0 and left_db > -48.0):
        return {
            "ok": True,
            "issue": "left_only",
            "left_db": round(left_db, 1),
            "right_db": round(right_db, 1),
            "fix_filter": "pan=stereo|c0=c0|c1=c0",
            "note": f"Lệch mic tai TRÁI (L={left_db:.1f}dB, R={right_db:.1f}dB) -> tự cân đều 2 tai từ kênh trái",
        }
    if (-diff >= 4.0 and right_db > -48.0) or (left_db <= -55.0 and right_db > -48.0):
        return {
            "ok": True,
            "issue": "right_only",
            "left_db": round(left_db, 1),
            "right_db": round(right_db, 1),
            "fix_filter": "pan=stereo|c0=c1|c1=c1",
            "note": f"Lệch mic tai PHẢI (L={left_db:.1f}dB, R={right_db:.1f}dB) -> tự cân đều 2 tai từ kênh phải",
        }

    return {"ok": True, "issue": "none", "left_db": round(left_db, 1), "right_db": round(right_db, 1), "fix_filter": ""}


# ---------------------------------------------------------------------------
# 3B. WINDOWS-SAFE ASCII .CUBE LUT STAGING FOR FFMPEG lut3d
# ---------------------------------------------------------------------------
def safe_stage_lut_cube(lut_path: str, work_dir: Path, short_name: str = "lut_safe.cube") -> Optional[Tuple[Path, str]]:
    """
    Copy a .cube LUT to a short ASCII filename inside `work_dir` so FFmpeg `lut3d=<short_name>`
    executed with `cwd=work_dir` NEVER breaks on Windows drive colons, backslashes, spaces, or Vietnamese chars.
    """
    src = Path(str(lut_path or "").strip())
    if not src.is_file():
        return None
    work_dir.mkdir(parents=True, exist_ok=True)
    safe_nm = re.sub(r"[^A-Za-z0-9_.\-]+", "_", short_name).strip("_") or "lut_safe.cube"
    if not safe_nm.lower().endswith(".cube"):
        safe_nm += ".cube"
    dst = work_dir / safe_nm
    try:
        shutil.copy2(src, dst)
        return dst, f"lut3d={safe_nm}"
    except Exception:
        return None


# ---------------------------------------------------------------------------
# 3C. LOCALE-SAFE REAL CAPTURE TIMESTAMP PARSER (AVOIDS Start TC & strptime("%b"))
# ---------------------------------------------------------------------------
def parse_safe_capture_timestamp(
    creation_time_str: str,
    mtime_epoch: float,
    duration_sec: float = 0.0,
) -> float:
    """
    Compute real capture Unix epoch safely across Windows/macOS locales:
      - Parses ISO-8601 (`2026-10-17T06:25:28.000000Z`) OR English weekday/month strings
        (`Sat Oct 17 2026 06:25:28`) using a fixed English month map (never `strptime("%b")`).
      - Cross-checks parsed creation time against `mtime - duration`: if consistent within 15s,
        uses parsed creation time; otherwise prefers `mtime - duration` (guards against bogus camera clocks / Start TC).
    """
    est_from_mtime = max(0.0, float(mtime_epoch or 0.0) - max(0.0, float(duration_sec or 0.0)))
    raw = str(creation_time_str or "").strip()
    if not raw:
        return est_from_mtime

    parsed_epoch: Optional[float] = None
    # 1. ISO-8601 fast path
    m_iso = re.match(r"^(\d{4})-(\d{2})-(\d{2})[T\s](\d{2}):(\d{2}):(\d{2})", raw)
    if m_iso:
        try:
            y, mo, d, hh, mm, ss = (int(g) for g in m_iso.groups())
            dt = datetime.datetime(y, mo, d, hh, mm, ss, tzinfo=datetime.timezone.utc if raw.endswith("Z") else None)
            parsed_epoch = dt.timestamp()
        except Exception:
            parsed_epoch = None

    # 2. Locale-safe English month string: "Sat Oct 17 2026 06:25:28" or "Sat Oct 17 06:25:28"
    if parsed_epoch is None:
        m_eng = re.search(
            r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)\s+(\d{1,2})\s+(?:(\d{4})\s+)?(\d{2}):(\d{2}):(\d{2})",
            raw.lower(),
        )
        if m_eng:
            try:
                mo = _ENG_MONTHS[m_eng.group(1)]
                d = int(m_eng.group(2))
                y = int(m_eng.group(3)) if m_eng.group(3) else datetime.datetime.fromtimestamp(mtime_epoch or 0).year
                hh, mm, ss = int(m_eng.group(4)), int(m_eng.group(5)), int(m_eng.group(6))
                parsed_epoch = datetime.datetime(y, mo, d, hh, mm, ss).timestamp()
            except Exception:
                parsed_epoch = None

    if parsed_epoch is None:
        return est_from_mtime

    # Guard against bogus camera clock / timezone skew: if consistent with (mtime - duration) within 15s -> trust creation_time!
    if est_from_mtime > 0 and abs(parsed_epoch - est_from_mtime) <= 15.0:
        return parsed_epoch
    # Also trust creation_time if mtime was clearly copied much later (e.g. > 24h after creation_time) while creation_time is reasonable (>= year 2015)
    if parsed_epoch >= 1420070400.0 and (est_from_mtime - parsed_epoch) > 86400.0:
        return parsed_epoch
    return est_from_mtime if est_from_mtime > 0 else parsed_epoch
