#!/usr/bin/env python3
"""
smart_workflow.py - Editor Lo v2.7 Smart Workflow Engine (Direction 1 + Direction 2).

Additive, non-destructive utilities:
  1. parse_voice_command()         -> Natural Vietnamese/English command parser (Voice & Quick Command Bar)
  2. format_ref_roles_prompt()     -> Role-tagged reference assets (Color ref image / Subject ref image / Pacing video)
  3. scan_broll_candidates()       -> Thumbnail-backed Top B-Roll picker reading Analysis_Cache or raw folder
  4. load/save_broll_selection()   -> Per-folder pinned/excluded B-Roll persistence (Analysis_Cache/broll_selection.json)
  5. tidy_plan_segments()          -> Deterministic "Tidy up" Storyboard cleaner (dedup, glitch drop, continuity fix)
  6. build_skydive_playbook()      -> Exact Skydive computer-use playbook for Editor Lo + CapCut + DaVinci
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

_ENGINE_DIR = Path(__file__).resolve().parent
if str(_ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(_ENGINE_DIR))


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
# 1. NATURAL VOICE & QUICK COMMAND PARSER (VIETNAMESE + ENGLISH)
# ---------------------------------------------------------------------------
def parse_voice_command(raw_text: str) -> Dict[str, Any]:
    s = " ".join(str(raw_text or "").strip().lower().split())
    if not s:
        return {"ok": False, "error": "Chưa có câu lệnh nào."}

    changes: Dict[str, Any] = {}
    actions: List[str] = []
    notes: List[str] = []

    # Mode detection
    if any(k in s for k in ("salon", "làm đẹp", "lam dep", "tóc", "toc", "spa", "nail")):
        changes["mode"] = "salon"
        notes.append("Chế độ: Làm đẹp & Salon")
    elif any(k in s for k in ("ẩm thực", "am thuc", "đồ ăn", "do an", "food", "asmr")):
        changes["mode"] = "food_silent"
        notes.append("Chế độ: Ẩm thực")
    elif any(k in s for k in ("recap", "sự kiện", "su kien", "cưới", "cuoi", "event", "highlight")):
        if "tách" not in s and "tach" not in s:
            changes["mode"] = "recap"
            notes.append("Chế độ: Recap")
    elif any(k in s for k in ("vlog", "đời sống", "doi song", "nhật ký", "nhat ky")):
        changes["mode"] = "vlog"
        notes.append("Chế độ: Vlog")
    elif any(k in s for k in ("review", "đánh giá", "danh gia", "công nghệ", "cong nghe")):
        changes["mode"] = "review"
        notes.append("Chế độ: Review")

    # Aspect ratio detection
    if any(k in s for k in ("9:16", "9x16", "dọc", "doc", "tiktok", "reels", "shorts")):
        changes["aspect_ratio"] = "9:16"
        notes.append("Khung hình: 9:16 Dọc")
    elif any(k in s for k in ("16:9", "16x9", "ngang", "youtube dài", "clip dài", "video dài")):
        changes["aspect_ratio"] = "16:9"
        notes.append("Khung hình: 16:9 Ngang")
    elif any(k in s for k in ("1:1", "vuông", "vuong")):
        changes["aspect_ratio"] = "1:1"
        notes.append("Khung hình: 1:1 Vuông")

    # SFX toggle
    if any(k in s for k in ("tắt sfx", "tat sfx", "không sfx", "khong sfx", "bỏ sfx", "bo sfx", "mute sfx", "no sfx")):
        changes["sfx_mode"] = "off"
        notes.append("SFX: Tắt")
    elif any(k in s for k in ("bật sfx", "bat sfx", "tự động sfx", "auto sfx")):
        changes["sfx_mode"] = "auto"
        notes.append("SFX: Tự động")

    # Voice clean -14 LUFS
    if any(k in s for k in ("tắt lọc", "tat loc", "tắt -14", "không lọc ồn")):
        changes["voice_clean"] = False
        notes.append("Lọc giọng -14 LUFS: Tắt")
    elif any(k in s for k in ("-14", "14 lufs", "lufs", "lọc ồn", "loc on", "lọc giọng", "loc giong", "sạch giọng", "sach giong")):
        changes["voice_clean"] = True
        notes.append("Lọc giọng -14 LUFS: Bật")

    # Script mode
    if any(k in s for k in ("không kịch bản", "khong kich ban", "tự do", "tu do", "no script")):
        changes["no_script_mode"] = True
        notes.append("Kịch bản: Tự do (AI tự biên tập)")
    elif any(k in s for k in ("có kịch bản", "theo kịch bản")):
        changes["no_script_mode"] = False
        notes.append("Kịch bản: Theo brief")

    # Explicit actions (ordered safely)
    if any(k in s for k in ("chạy chuỗi", "chay chuoi", "auto chain", "trọn gói", "tron goi", "full quy trình", "chạy hết")):
        actions.append("auto_chain")
        notes.append("Chạy chuỗi 1 chạm (Auto Chain)")
    else:
        if any(k in s for k in ("beat sync", "beat-sync", "khớp nhịp", "khop nhac", "nhịp nhạc")):
            actions.append("beat_sync")
            notes.append("Mở Beat-Sync")
        if any(k in s for k in ("dọn gọn", "don gon", "tidy", "bỏ trùng", "bo trung", "lọc trùng")):
            actions.append("tidy_plan")
            notes.append("Dọn gọn Storyboard (Tidy up)")
        if any(k in s for k in ("chọn b-roll", "chon b-roll", "top b-roll", "chọn cảnh", "duyệt cảnh")):
            actions.append("open_broll_picker")
            notes.append("Mở bảng chọn Top B-Roll")
        if any(k in s for k in ("tách highlight", "tach highlight", "tách 9:16", "tach 9:16", "cắt dọc")):
            actions.append("extract_highlights")
            notes.append("Tách Highlight 9:16")
        if any(k in s for k in ("gói youtube", "goi youtube", "chapters", "mô tả youtube", "tiêu đề youtube")):
            actions.append("youtube_package")
            notes.append("Xuất gói YouTube")
        if any(k in s for k in ("xuất xml", "xuat xml", "davinci", "premiere")):
            actions.append("export_xml")
            notes.append("Xuất timeline .XML")
        if any(k in s for k in ("xuất capcut", "xuat capcut")) and not any(k in s for k in ("tự động dựng", "dựng ai", "dựng video")):
            actions.append("export_capcut")
            notes.append("Xuất dự án CapCut")
        elif any(k in s for k in ("dựng", "dung", "chạy ai", "chay ai", "tự động ai", "bắt đầu", "bat dau")):
            actions.append("run_gemini")
            notes.append("Chạy Tự động AI (Gemini)")

    if not changes and not actions:
        return {
            "ok": False,
            "error": "Chưa nhận diện được lệnh cụ thể. Thử ví dụ: 'dựng salon 9:16 tắt sfx bật -14 lufs' hoặc 'chạy chuỗi trọn gói'.",
        }

    return {
        "ok": True,
        "raw": raw_text,
        "changes": changes,
        "actions": actions,
        "summary": " · ".join(notes),
    }


# ---------------------------------------------------------------------------
# 2. MULTI-ROLE REFERENCE ASSETS (COLOR IMAGE + SUBJECT IMAGE + PACING VIDEO)
# ---------------------------------------------------------------------------
def format_ref_roles_prompt(ref_roles: Optional[Dict[str, Any]]) -> str:
    if not isinstance(ref_roles, dict):
        return ""
    color_img = str(ref_roles.get("color_image") or "").strip()
    subj_img = str(ref_roles.get("subject_image") or "").strip()
    role_note = str(ref_roles.get("note") or "").strip()
    lines: List[str] = []
    if color_img and Path(color_img).is_file():
        lines.append(
            f"- **Image Ref 1 — TÔNG MÀU & ÁNH SÁNG MẪU (`{Path(color_img).name}`):** "
            "Học đúng sắc độ, độ tương phản và bảng màu chữ sao cho hòa hợp, KHÔNG sao chép vật thể của ảnh này."
        )
    if subj_img and Path(subj_img).is_file():
        lines.append(
            f"- **Image Ref 2 — CHỦ THỂ & BỐ CỤC MẪU (`{Path(subj_img).name}`):** "
            "Ưu tiên chọn góc máy, vị trí đặt chủ thể và tỷ lệ khoảng trống tương đồng ảnh này."
        )
    if role_note:
        lines.append(f"- **Ghi chú phân vai tham chiếu từ người dùng:** {role_note}")
    if not lines:
        return ""
    return "## TÀI LIỆU THAM CHIẾU GẮN VAI TRÒ (MULTI-ROLE REFERENCES)\n" + "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# 3. TOP B-ROLL PICKER & PER-FOLDER SELECTION PERSISTENCE
# ---------------------------------------------------------------------------
def _selection_file(folder_path: str) -> Path:
    return Path(folder_path) / "Analysis_Cache" / "broll_selection.json"


def load_broll_selection(folder_path: str) -> Dict[str, List[str]]:
    if not folder_path:
        return {"pinned": [], "excluded": []}
    sf = _selection_file(folder_path)
    if not sf.is_file():
        return {"pinned": [], "excluded": []}
    try:
        data = json.loads(sf.read_text(encoding="utf-8"))
        return {
            "pinned": [str(x) for x in (data.get("pinned") or []) if x],
            "excluded": [str(x) for x in (data.get("excluded") or []) if x],
        }
    except Exception:
        return {"pinned": [], "excluded": []}


def save_broll_selection(folder_path: str, pinned: List[str], excluded: List[str]) -> Dict[str, Any]:
    if not folder_path or not Path(folder_path).is_dir():
        return {"ok": False, "error": "Chưa chọn thư mục footage hợp lệ."}
    sf = _selection_file(folder_path)
    sf.parent.mkdir(parents=True, exist_ok=True)
    pin_clean = list(dict.fromkeys(str(x).strip() for x in (pinned or []) if str(x).strip()))
    exc_clean = list(dict.fromkeys(str(x).strip() for x in (excluded or []) if str(x).strip() and str(x).strip() not in pin_clean))
    payload = {"pinned": pin_clean, "excluded": exc_clean}
    sf.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"ok": True, "pinned": pin_clean, "excluded": exc_clean, "path": str(sf)}


def format_broll_selection_prompt(folder_path: str) -> str:
    sel = load_broll_selection(folder_path)
    lines: List[str] = []
    if sel["pinned"]:
        lines.append("- **ƯU TIÊN DÙNG CÁC CẢNH ĐÃ GHIM (TOP PICK):** " + ", ".join(sel["pinned"][:20]))
    if sel["excluded"]:
        lines.append("- **TUYỆT ĐỐI BỎ QUA (KHÔNG ĐƯA VÀO TIMELINE):** " + ", ".join(sel["excluded"][:40]))
    if not lines:
        return ""
    return "## LỰA CHỌN CẢNH B-ROLL THỦ CÔNG CỦA NGƯỜI DÙNG\n" + "\n".join(lines) + "\n"


def _make_thumb_data_url(video_path: Path, t_sec: float, thumbs_dir: Path) -> str:
    thumbs_dir.mkdir(parents=True, exist_ok=True)
    key = hashlib.md5(f"{video_path.name}:{video_path.stat().st_size if video_path.is_file() else 0}:{t_sec:.1f}".encode("utf-8")).hexdigest()[:12]
    thumb_jpg = thumbs_dir / f"{key}.jpg"
    if not thumb_jpg.is_file():
        ffmpeg = _find_tool("ffmpeg")
        if not ffmpeg:
            return ""
        cmd = [
            ffmpeg, "-y", "-nostdin", "-v", "error",
            "-ss", f"{max(0.0, t_sec):.2f}",
            "-i", str(video_path),
            "-an", "-sn", "-dn",
            "-frames:v", "1",
            "-vf", "scale=240:136:force_original_aspect_ratio=decrease,pad=240:136:(ow-iw)/2:(oh-ih)/2:black",
            "-q:v", "6",
            str(thumb_jpg),
        ]
        try:
            subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5, check=False, creationflags=_win_flags())
        except Exception:
            return ""
    if thumb_jpg.is_file() and thumb_jpg.stat().st_size > 100:
        b64 = base64.b64encode(thumb_jpg.read_bytes()).decode("ascii")
        return f"data:image/jpeg;base64,{b64}"
    return ""


def scan_broll_candidates(folder_path: str, mode: str = "review", max_items: int = 36) -> Dict[str, Any]:
    src = Path(str(folder_path or "").strip())
    if not src.is_dir():
        return {"ok": False, "error": "Chưa chọn thư mục footage hợp lệ."}

    cache_dir = src / "Analysis_Cache"
    thumbs_dir = cache_dir / ".thumbs"
    sel = load_broll_selection(str(src))
    pin_set = set(sel["pinned"])
    exc_set = set(sel["excluded"])

    items: List[Dict[str, Any]] = []
    # Prefer existing analysis_<mode>.json (or any analysis_*.json)
    a_file = cache_dir / f"analysis_{mode}.json"
    if not a_file.is_file() and cache_dir.is_dir():
        cands = sorted(cache_dir.glob("analysis_*.json"))
        if cands:
            a_file = cands[0]

    if a_file.is_file():
        try:
            adata = json.loads(a_file.read_text(encoding="utf-8"))
            for cl in adata.get("clips") or []:
                meta = cl.get("metadata") or {}
                fp = Path(str(cl.get("file_path") or meta.get("path") or ""))
                fn = str(meta.get("filename") or fp.name)
                roll = str(cl.get("roll_type") or "b_roll")
                us = cl.get("usable_segment") or {}
                rec = str(us.get("recommended_use") or ("A_ROLL" if roll == "a_roll" else "USABLE"))
                q = round(float(us.get("visual_quality_score") or 70.0), 1)
                dur_ms = int(meta.get("duration_ms") or 0)
                bw = us.get("best_window_ms") or {}
                t_mid = ((int(bw.get("in_ms") or 0) + int(bw.get("out_ms") or dur_ms or 2000)) / 2000.0) if dur_ms else 1.0
                thumb = _make_thumb_data_url(fp, t_mid, thumbs_dir) if fp.is_file() else ""
                items.append({
                    "filename": fn,
                    "file_path": str(fp),
                    "roll_type": roll,
                    "recommended_use": rec,
                    "quality_score": q,
                    "duration_sec": round(dur_ms / 1000.0, 1),
                    "best_window": f"{int(bw.get('in_ms') or 0)/1000:.1f}s–{int(bw.get('out_ms') or dur_ms)/1000:.1f}s" if dur_ms else "",
                    "motion": str(us.get("camera_motion") or ""),
                    "thumb": thumb,
                    "pinned": fn in pin_set or str(fp) in pin_set,
                    "excluded": fn in exc_set or str(fp) in exc_set,
                })
        except Exception:
            items = []

    if not items:
        vid_exts = {".mp4", ".mov", ".m4v", ".mkv", ".avi", ".mts"}
        raw_clips = sorted(
            [p for p in src.iterdir() if p.is_file() and not p.name.startswith(".") and p.suffix.lower() in vid_exts],
            key=lambda x: x.name.lower(),
        )[:max_items]
        for fp in raw_clips:
            thumb = _make_thumb_data_url(fp, 1.0, thumbs_dir)
            items.append({
                "filename": fp.name,
                "file_path": str(fp),
                "roll_type": "video",
                "recommended_use": "UNSCANNED",
                "quality_score": 0.0,
                "duration_sec": 0.0,
                "best_window": "",
                "motion": "",
                "thumb": thumb,
                "pinned": fp.name in pin_set or str(fp) in pin_set,
                "excluded": fp.name in exc_set or str(fp) in exc_set,
            })

    rank_map = {"TOP_PICK": 0, "USABLE": 1, "A_ROLL": 2, "UNSCANNED": 3, "DUPLICATE_ANGLE": 4, "LOW_QUALITY": 5}
    items.sort(key=lambda x: (0 if x["pinned"] else 1, rank_map.get(x["recommended_use"], 3), -x["quality_score"], x["filename"].lower()))
    return {
        "ok": True,
        "count": len(items),
        "analyzed": a_file.is_file(),
        "items": items[:max_items],
        "pinned": sel["pinned"],
        "excluded": sel["excluded"],
    }


# ---------------------------------------------------------------------------
# 4. STORYBOARD "TIDY UP" ENGINE (DEDUP + GLITCH DROP + TIMELINE FIX)
# ---------------------------------------------------------------------------
def tidy_plan_segments(plan: Dict[str, Any], excluded_files: Optional[List[str]] = None) -> Dict[str, Any]:
    if not isinstance(plan, dict) or not isinstance(plan.get("timeline"), dict):
        return {"ok": False, "error": "Kịch bản JSON không hợp lệ hoặc thiếu mục 'timeline'."}

    clean = json.loads(json.dumps(plan))
    tl = clean["timeline"]
    vsegs = list(tl.get("video_segments") or [])
    tsegs = list(tl.get("text_segments") or [])
    sfxs = list(tl.get("sfx_events") or [])

    exc_norm: Set[str] = set()
    for x in (excluded_files or []):
        s = str(x or "").strip().lower()
        if s:
            exc_norm.add(s)
            exc_norm.add(Path(s).name.lower())

    removed_excluded = 0
    removed_glitch = 0
    removed_dup_broll = 0
    removed_empty_text = 0

    arolls: List[Dict[str, Any]] = []
    brolls: List[Dict[str, Any]] = []

    for seg in vsegs:
        if not isinstance(seg, dict):
            continue
        if seg.get("locked"):
            if (seg.get("track") or "a_roll") == "b_roll":
                brolls.append(seg)
            else:
                arolls.append(seg)
            continue
        fp = str(seg.get("file_path") or "").strip()
        fn_low = Path(fp).name.lower() if fp else ""
        if exc_norm and (fp.lower() in exc_norm or fn_low in exc_norm):
            removed_excluded += 1
            continue
        in_ms = max(0, int(seg.get("in_ms") or 0))
        out_ms = max(in_ms, int(seg.get("out_ms") or in_ms))
        spd = max(0.25, float(seg.get("speed") or 1.0))
        eff_dur = int(round((out_ms - in_ms) / spd))
        if eff_dur < 350:
            removed_glitch += 1
            continue
        seg["in_ms"] = in_ms
        seg["out_ms"] = out_ms
        if (seg.get("track") or "a_roll") == "b_roll":
            brolls.append(seg)
        else:
            arolls.append(seg)

    # Fix A-Roll contiguous timeline_start_ms
    cursor = 0
    for seg in arolls:
        spd = max(0.25, float(seg.get("speed") or 1.0))
        eff_dur = max(350, int(round((seg["out_ms"] - seg["in_ms"]) / spd)))
        seg["timeline_start_ms"] = cursor
        cursor += eff_dur
    total_ms = cursor

    # Deduplicate B-Roll: drop overlapping B-Roll or exact duplicate file+window within 2s (keep locked!)
    brolls.sort(key=lambda x: int(x.get("timeline_start_ms") or 0))
    clean_brolls: List[Dict[str, Any]] = []
    seen_windows: List[Tuple[str, int, int]] = []
    last_broll_end = -1

    for b in brolls:
        st = max(0, int(b.get("timeline_start_ms") or 0))
        spd = max(0.25, float(b.get("speed") or 1.0))
        eff_dur = max(350, int(round((b["out_ms"] - b["in_ms"]) / spd)))
        if b.get("locked"):
            b["timeline_start_ms"] = st
            clean_brolls.append(b)
            last_broll_end = max(last_broll_end, st + eff_dur)
            continue
        if total_ms > 0 and st >= total_ms - 250:
            removed_glitch += 1
            continue
        fp_key = Path(str(b.get("file_path") or "")).name.lower()
        is_dup_win = any(
            k == fp_key and not (b["out_ms"] <= s0 + 500 or b["in_ms"] >= s1 - 500)
            for k, s0, s1 in seen_windows
        )
        if is_dup_win or st < last_broll_end - 150:
            removed_dup_broll += 1
            continue
        b["timeline_start_ms"] = st
        clean_brolls.append(b)
        seen_windows.append((fp_key, b["in_ms"], b["out_ms"]))
        last_broll_end = st + eff_dur

    # Clean empty or duplicate consecutive text overlays
    clean_texts: List[Dict[str, Any]] = []
    last_txt_sig = ("", -9999)
    for ts in sorted(tsegs, key=lambda x: int(x.get("start_ms") or x.get("timeline_start_ms") or 0)):
        txt = " ".join(str(ts.get("text") or "").split()).strip()
        if not txt:
            removed_empty_text += 1
            continue
        t_ms = max(0, int(ts.get("start_ms") or ts.get("timeline_start_ms") or 0))
        if txt.lower() == last_txt_sig[0] and abs(t_ms - last_txt_sig[1]) < 1200:
            removed_empty_text += 1
            continue
        ts["text"] = txt
        ts["start_ms"] = t_ms
        clean_texts.append(ts)
        last_txt_sig = (txt.lower(), t_ms)

    # Clamp SFX inside timeline bounds
    clean_sfxs = [
        sx for sx in sfxs
        if total_ms == 0 or int(sx.get("start_ms") or sx.get("timeline_start_ms") or 0) <= total_ms
    ]

    tl["video_segments"] = arolls + clean_brolls
    tl["text_segments"] = clean_texts
    tl["sfx_events"] = clean_sfxs

    total_removed = removed_excluded + removed_glitch + removed_dup_broll + removed_empty_text
    parts = []
    if removed_excluded:
        parts.append(f"bỏ {removed_excluded} cảnh đã loại")
    if removed_dup_broll:
        parts.append(f"gộp/bỏ {removed_dup_broll} B-Roll trùng")
    if removed_glitch:
        parts.append(f"xóa {removed_glitch} đoạn lỗi <0.35s")
    if removed_empty_text:
        parts.append(f"xóa {removed_empty_text} chữ rỗng/trùng")
    summary = (
        f"Đã dọn gọn Storyboard: {', '.join(parts)}."
        if parts
        else "Storyboard đã sạch gọn, không phát hiện cảnh trùng hay đoạn lỗi!"
    )

    return {
        "ok": True,
        "plan": clean,
        "plan_json": json.dumps(clean, ensure_ascii=False, indent=2),
        "total_removed": total_removed,
        "stats": {
            "aroll": len(arolls),
            "broll": len(clean_brolls),
            "text": len(clean_texts),
            "sfx": len(clean_sfxs),
            "duration_sec": round(total_ms / 1000.0, 1),
        },
        "summary": summary,
    }


# ---------------------------------------------------------------------------
# 5. SKYDIVE COMPUTER-USE PLAYBOOK (DIRECTION 1)
# ---------------------------------------------------------------------------
def build_skydive_playbook(app_version: str = "2.7.0") -> str:
    return f"""====================================================================
  SKYDIVE PLAYBOOK — PHỐI HỢP SKYDIVE VỚI EDITOR LỎ v{app_version}
====================================================================

1) QUY TẮC AN TOÀN BẮT BUỘC (Đọc / dán cho Skydive trước khi giao việc)
- KHÔNG BAO GIỜ tự xóa video gốc, không xóa thư mục dự án CapCut cũ.
- Khi cửa sổ Editor Lỏ hiện nhãn trạng thái [ĐANG CHẠY], hãy chờ yên (không bấm chèn).
- Chỉ chuyển sang bước tiếp theo (CapCut hoặc DaVinci Resolve) khi nhãn trạng thái trên thanh trên cùng đổi sang [HOÀN TẤT].
- Nếu nhãn hiện [CẦN KIỂM TRA] (ví dụ thiếu LUT .cube hoặc lỗi API), DỪNG LẠI và báo cho người dùng.

2) CÁCH DÙNG NHANH NHẤT (1 NÚT DUY NHẤT — AUTO CHAIN)
- Bước 1: Mở cửa sổ Editor Lỏ v{app_version} (phóng to rõ màn hình).
- Bước 2: Chọn thư mục footage (ô "Chọn thư mục chứa video quay" ở tab Studio) hoặc gõ lệnh vào ô "Lệnh nhanh / Giọng nói" trên thanh đầu app.
- Bước 3: Chuyển sang tab "Công cụ Pro" -> mục "Chạy chuỗi 1 chạm (Auto Chain)" -> tích các bước muốn chạy -> bấm nút "CHẠY CHUỖI 1 CHẠM".
- Bước 4: Quan sát nhãn trạng thái góc trên: [ĐANG CHẠY] -> chờ chuyển xanh [HOÀN TẤT].
- Bước 5: Đọc đường dẫn file đầu ra ngay trong khung kết quả Auto Chain / Log để bàn giao sang CapCut Desktop hoặc DaVinci Resolve.

3) 3 MẪU LỆNH ĐỌC/DÁN SẴN CHO SKYDIVE

[Mẫu A — Dựng Review / Vlog + Tinh chỉnh trên CapCut]
"Mở Editor Lỏ, chọn thư mục footage [tên thư mục], gõ vào ô Lệnh nhanh 'dựng review 16:9 bật -14 lufs', sau đó qua tab Công cụ Pro bấm nút 'CHẠY CHUỖI 1 CHẠM'. Chờ nhãn trạng thái góc trên chuyển thành HOÀN TẤT rồi bấm 'Mở CapCut' để mở dự án vừa tạo và kiểm tra lại xem chữ có đè mặt không. Không tự xóa file nào."

[Mẫu B — Dựng & Kéo màu trong DaVinci Resolve]
"Mở Editor Lỏ, chọn thư mục footage [tên thư mục], vào tab Công cụ Pro tích chọn 'Xuất Timeline .XML (DaVinci / Premiere)' trong mục Auto Chain rồi bấm 'CHẠY CHUỖI 1 CHẠM'. Chờ trạng thái chuyển HOÀN TẤT, lấy file *_timeline.xml trong thư mục Analysis_Cache, mở DaVinci Resolve -> File -> Import -> Timeline rồi mở sang tab Color chờ tôi duyệt."

[Mẫu C — Clip dọc Salon / Recap khớp nhịp nhạc]
"Mở Editor Lỏ, chọn thư mục footage [tên thư mục], chọn chế độ Làm đẹp & Salon (hoặc Recap) khung 9:16. Nếu có nhạc nền thì qua tab Công cụ Pro chạy Beat-Sync Auto Cut, sau đó bấm 'Dọn gọn (Tidy up)' trên Storyboard rồi bấm 'Xuất Dự Án CapCut'."
"""
