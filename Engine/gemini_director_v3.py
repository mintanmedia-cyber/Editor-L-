#!/usr/bin/env python3
"""
gemini_director_v3.py - Editor Lo v3.0 2-Pass Multimodal Director, 480p Video Proxy & Editorial QC Gate.

Works cleanly with both CapCut Desktop (main) and Final Cut Pro (finalcut) using only Python stdlib,
optional Pillow, and bundled FFmpeg (zero new pip dependencies).

Upgrades (Phase 1 + Phase 2):
  1. Real Gemini model ranking & automatic migration away from deprecated/fictional codenames.
  2. Pass 1 Source Shot Logger (fast Gemini Flash pass over up to 6 Contact Sheets, cached per folder).
  3. Phase 2 Compact 480p 3fps Video Proxy via FFmpeg + Gemini File API Resumable Upload
     so Gemini watches real motion and hears real speech, with automatic cleanup & seamless fallback.
  4. Visual & Context-Aware Judge V2 helper + Deterministic Editorial QC Gate (clamps real clip bounds,
     removes <450ms glitches, protects 2.5s A-Roll Hook, deduplicates B-Roll, resolves text overlaps).
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

_ENGINE_DIR = Path(__file__).resolve().parent

DEFAULT_GEMINI_MODEL = "gemini-2.5-pro"
FAST_LOGGER_MODEL = "gemini-2.5-flash"

FAKE_OR_DEPRECATED_MODELS = {
    "",
    "gemini-3.8-flash",
    "gemini-3.6-flash",
    "gemini-3.5-flash-lite",
    "gemini-4-hydrogen",
    "gemini-4-neon",
    "gemini-4-argon",
    "gemini-4-carbon",
    "gemini-helium",
    "gemini-2.0-flash",
    "gemini-2.0-flash-001",
    "gemini-2.0-pro",
    "gemini-1.5-pro",
    "gemini-1.5-flash",
}


def _win_flags() -> int:
    return getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0


def find_ffmpeg_bin() -> Optional[str]:
    app_root = _ENGINE_DIR.parent
    inst_env = os.environ.get("EDITORLO_INSTALL_ROOT", "").strip()
    exe = "ffmpeg.exe" if sys.platform == "win32" else "ffmpeg"
    cands = [app_root / "bin" / exe]
    if inst_env:
        cands.insert(0, Path(inst_env) / "bin" / exe)
    cands.extend([Path("/opt/homebrew/bin/ffmpeg"), Path("/usr/local/bin/ffmpeg")])
    for c in cands:
        if c.is_file():
            return str(c)
    return shutil.which("ffmpeg") or shutil.which(exe)


# ---------------------------------------------------------------------------
# 1. REAL GEMINI MODEL MIGRATION & RANKING
# ---------------------------------------------------------------------------
def migrate_deprecated_model(model_id: str) -> str:
    m = str(model_id or "").strip()
    if not m or m.lower() in FAKE_OR_DEPRECATED_MODELS:
        return DEFAULT_GEMINI_MODEL
    return m


def _model_sort_key(model_id: str) -> Tuple[int, int, int, int, str]:
    low = model_id.lower()
    m_ver = re.search(r"gemini-(\d+)(?:\.(\d+))?", low)
    major = int(m_ver.group(1)) if m_ver else 0
    minor = int(m_ver.group(2) or 0) if m_ver else 0
    if "pro" in low or "ultra" in low:
        cap = 3
    elif "flash-lite" in low or "lite" in low:
        cap = 1
    elif "flash" in low:
        cap = 2
    else:
        cap = 2
    # Prefer stable releases slightly over exp/preview within the same version+tier
    stability = 0 if any(k in low for k in ("exp", "preview", "thinking")) else 1
    return (-major, -minor, -cap, -stability, low)


def rank_live_gemini_models(models_out: List[Dict[str, str]]) -> List[Dict[str, str]]:
    return sorted(models_out, key=lambda item: _model_sort_key(str(item.get("id") or "")))


def build_model_fallback_order(primary_model: str, live_models: Optional[List[str]] = None) -> List[str]:
    primary = migrate_deprecated_model(primary_model)
    ordered: List[str] = []
    candidates: List[str] = [primary]
    if live_models:
        ranked_live = sorted(
            [m.strip() for m in live_models if m and m.strip().lower() not in FAKE_OR_DEPRECATED_MODELS],
            key=_model_sort_key,
        )
        candidates.extend(ranked_live[:4])
    candidates.extend([DEFAULT_GEMINI_MODEL, "gemini-2.5-flash", "gemini-2.5-flash-lite"])
    for cand in candidates:
        if cand and cand not in ordered:
            ordered.append(cand)
    return ordered


def load_image_part_b64(image_path: Path, max_dim: int = 1024, quality: int = 78) -> Optional[Dict[str, Any]]:
    if not image_path.is_file():
        return None
    try:
        from PIL import Image  # type: ignore
        with Image.open(image_path) as im:
            im = im.convert("RGB")
            im.thumbnail((max_dim, max_dim))
            buf = io.BytesIO()
            im.save(buf, format="JPEG", quality=quality)
            b64 = base64.b64encode(buf.getvalue()).decode("ascii")
        return {"inline_data": {"mime_type": "image/jpeg", "data": b64}}
    except Exception:
        try:
            raw = image_path.read_bytes()
            if len(raw) > 2_800_000:
                return None
            return {"inline_data": {"mime_type": "image/jpeg", "data": base64.b64encode(raw).decode("ascii")}}
        except Exception:
            return None


# ---------------------------------------------------------------------------
# 2. PASS 1: FAST SHOT LOGGER (UP TO 6 CONTACT SHEETS -> CACHED SHOT LOG)
# ---------------------------------------------------------------------------
def _compute_shot_log_signature(analysis_data: Dict[str, Any], sheet_paths: List[str], mode: str) -> str:
    clips = analysis_data.get("clips") or []
    sig_items = [mode, str(len(clips))]
    for c in clips[:60]:
        meta = c.get("metadata") or {}
        sig_items.append(f"{meta.get('filename', '')}:{meta.get('duration_ms', 0)}:{c.get('roll_type', '')}")
    for sp in sheet_paths[:6]:
        p = Path(sp)
        if p.is_file():
            sig_items.append(f"{p.name}:{int(p.stat().st_mtime)}")
    return hashlib.sha256("|".join(sig_items).encode("utf-8", errors="ignore")).hexdigest()[:16]


def run_pass1_shot_logger(
    api_key: str,
    analysis_data: Dict[str, Any],
    sheet_paths: List[str],
    cache_dir: Path,
    mode: str = "review",
    log_fn: Optional[Callable[[str], None]] = None,
    cancel_check: Optional[Callable[[], bool]] = None,
) -> Optional[Dict[str, Any]]:
    """Run a fast Gemini Flash visual scan over up to 6 Contact Sheets to catalog every clip."""
    if not api_key or not sheet_paths:
        return None
    if cancel_check and cancel_check():
        return None

    sig = _compute_shot_log_signature(analysis_data, sheet_paths, mode)
    cache_file = cache_dir / "shot_log_v3.json"
    if cache_file.is_file():
        try:
            cached = json.loads(cache_file.read_text(encoding="utf-8"))
            if isinstance(cached, dict) and cached.get("signature") == sig and cached.get("shot_log"):
                if log_fn:
                    log_fn(f"[PASS 1] Dùng lại Shot Log đã phân tích ({len(cached['shot_log'])} cảnh).")
                return cached
        except Exception:
            pass

    clips = analysis_data.get("clips") or []
    clip_lines: List[str] = []
    for idx, c in enumerate(clips[:45], start=1):
        meta = c.get("metadata") or {}
        fn = str(meta.get("filename") or f"clip_{idx}")
        dur_ms = int(meta.get("duration_ms") or 0)
        roll = str(c.get("roll_type") or "b_roll")
        usable = c.get("usable_segment") or {}
        u_in = int(usable.get("in_ms") or 0)
        u_out = int(usable.get("out_ms") or dur_ms)
        clip_lines.append(f"  - #{idx} `{fn}` | roll={roll} | dur={dur_ms}ms | usable={u_in}-{u_out}ms")

    parts: List[Dict[str, Any]] = []
    attached = 0
    for sp in sheet_paths[:6]:
        pt = load_image_part_b64(Path(sp), max_dim=1024, quality=76)
        if pt:
            parts.append(pt)
            attached += 1
    if not attached:
        return None

    prompt = (
        "Bạn là Trợ lý Biên tập (Pass 1 Source Shot Logger) chuyên đọc Contact Sheet để lập sổ cảnh quay cho Đạo diễn dựng phim.\n"
        f"Chế độ dựng: `{mode}`. Đính kèm {attached} tờ Contact Sheet chứa các khung hình của từng clip.\n\n"
        "DANH SÁCH CLIP NGUỒN:\n"
        + "\n".join(clip_lines)
        + "\n\nNHIỆM VỤ: Với MỖI clip bạn nhìn thấy trên Contact Sheet, hãy phân loại ngắn gọn bằng tiếng Việt và trả về DUY NHẤT 1 JSON hợp lệ theo mẫu:\n"
        '{\n'
        '  "shot_log": [\n'
        '    {\n'
        '      "clip": "TEN_FILE_CHINH_XAC.MP4",\n'
        '      "roll": "a_roll hoặc b_roll",\n'
        '      "shot_type": "close_up | medium | wide | pov | detail | product",\n'
        '      "subject": "Mô tả ngắn 5-12 chữ những gì diễn ra trong khung hình",\n'
        '      "energy": "high | medium | low",\n'
        '      "best_in_ms": 500,\n'
        '      "best_out_ms": 3200,\n'
        '      "avoid": false\n'
        '    }\n'
        '  ],\n'
        '  "editorial_hook_idea": "Gợi ý 1 câu ngắn nên mở đầu bằng cảnh nào để giữ chân 2 giây đầu"\n'
        '}\n'
        "Lưu ý: Chỉ ghi `avoid: true` nếu ảnh mờ/out-net/tối đen hoàn toàn. KHÔNG bịa tên file mới."
    )
    parts.append({"text": prompt})

    body = json.dumps({
        "contents": [{"parts": parts}],
        "generationConfig": {"responseMimeType": "application/json"},
    }).encode("utf-8")

    for model in (FAST_LOGGER_MODEL, "gemini-2.5-flash-lite", DEFAULT_GEMINI_MODEL):
        if cancel_check and cancel_check():
            return None
        try:
            if log_fn:
                log_fn(f"[PASS 1] {model} đang lập Shot Log từ {attached} tờ Contact Sheet...")
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
            req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"}, method="POST")
            with urllib.request.urlopen(req, timeout=75) as resp:
                resp_data = json.loads(resp.read().decode("utf-8", errors="replace"))
            cands = resp_data.get("candidates") or []
            if not cands:
                continue
            c_parts = (cands[0].get("content") or {}).get("parts") or []
            raw_txt = "\n".join(str(pt.get("text") or "") for pt in c_parts if pt.get("text")).strip()
            m_json = re.search(r"\{[\s\S]*\}", raw_txt)
            if not m_json:
                continue
            parsed = json.loads(m_json.group(0))
            if isinstance(parsed, dict) and isinstance(parsed.get("shot_log"), list) and parsed["shot_log"]:
                parsed["signature"] = sig
                parsed["model"] = model
                try:
                    cache_dir.mkdir(parents=True, exist_ok=True)
                    cache_file.write_text(json.dumps(parsed, ensure_ascii=False, indent=2), encoding="utf-8")
                except Exception:
                    pass
                if log_fn:
                    log_fn(f"[PASS 1] Hoàn tất Shot Log ({len(parsed['shot_log'])} cảnh quay được nhận diện ngữ nghĩa).")
                return parsed
        except Exception as exc:
            if log_fn:
                log_fn(f"[PASS 1] {model} tạm lỗi ({str(exc)[:80]}), thử dự phòng...")
            continue
    return None


def format_shot_log_for_prompt(shot_log_obj: Optional[Dict[str, Any]]) -> str:
    if not isinstance(shot_log_obj, dict):
        return ""
    items = shot_log_obj.get("shot_log") or []
    if not items:
        return ""
    lines = ["=== SỔ CẢNH QUAY PASS 1 (SHOT LOG NGỮ NGHĨA — DÙNG ĐỂ CHỌN B-ROLL KHỚP LỜI THOẠI) ==="]
    hook_idea = str(shot_log_obj.get("editorial_hook_idea") or "").strip()
    if hook_idea:
        lines.append(f"- Gợi ý Hook: {hook_idea}")
    for row in items[:45]:
        if not isinstance(row, dict):
            continue
        clip = str(row.get("clip") or "").strip()
        if not clip:
            continue
        roll = str(row.get("roll") or "b_roll")
        stype = str(row.get("shot_type") or "medium")
        subj = str(row.get("subject") or "").strip()
        energy = str(row.get("energy") or "medium")
        bi = int(row.get("best_in_ms") or 0)
        bo = int(row.get("best_out_ms") or 0)
        avoid = " [TRÁNH/MỜ]" if row.get("avoid") else ""
        win = f" | đoạn đẹp {bi}-{bo}ms" if bo > bi else ""
        lines.append(f"  - `{clip}` ({roll}, {stype}, {energy}){win}: {subj}{avoid}")
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# 3. PHASE 2: COMPACT 480P VIDEO PROXY + GEMINI FILE API RESUMABLE UPLOAD
# ---------------------------------------------------------------------------
def _upload_file_resumable_to_gemini(
    file_path: Path,
    mime_type: str,
    api_key: str,
) -> Tuple[str, str]:
    file_size = file_path.stat().st_size
    init_url = f"https://generativelanguage.googleapis.com/upload/v1beta/files?key={api_key}"
    meta_body = json.dumps({"file": {"display_name": file_path.name}}).encode("utf-8")
    init_req = urllib.request.Request(
        init_url,
        data=meta_body,
        headers={
            "X-Goog-Upload-Protocol": "resumable",
            "X-Goog-Upload-Command": "start",
            "X-Goog-Upload-Header-Content-Length": str(file_size),
            "X-Goog-Upload-Header-Content-Type": mime_type,
            "Content-Type": "application/json",
        },
        method="POST",
    )
    with urllib.request.urlopen(init_req, timeout=30) as resp:
        upload_url = resp.headers.get("X-Goog-Upload-URL") or resp.headers.get("x-goog-upload-url")
    if not upload_url:
        raise RuntimeError("Không nhận được X-Goog-Upload-URL từ Gemini File API.")

    raw_bytes = file_path.read_bytes()
    up_req = urllib.request.Request(
        upload_url,
        data=raw_bytes,
        headers={
            "Content-Length": str(file_size),
            "X-Goog-Upload-Offset": "0",
            "X-Goog-Upload-Command": "upload, finalize",
            "Content-Type": mime_type,
        },
        method="POST",
    )
    with urllib.request.urlopen(up_req, timeout=120) as resp:
        res_json = json.loads(resp.read().decode("utf-8", errors="replace"))
    f_obj = res_json.get("file") if isinstance(res_json, dict) else None
    if not isinstance(f_obj, dict):
        f_obj = res_json if isinstance(res_json, dict) else {}
    file_uri = str(f_obj.get("uri") or "").strip()
    file_name = str(f_obj.get("name") or "").strip()
    if not file_uri or not file_name:
        raise RuntimeError("Gemini File API không trả về file uri/name.")
    return file_uri, file_name


def _poll_gemini_file_active(
    file_name: str,
    api_key: str,
    timeout_sec: float = 35.0,
    cancel_check: Optional[Callable[[], bool]] = None,
) -> bool:
    deadline = time.time() + timeout_sec
    clean_name = file_name.lstrip("/")
    url = f"https://generativelanguage.googleapis.com/v1beta/{clean_name}?key={api_key}"
    while time.time() < deadline:
        if cancel_check and cancel_check():
            return False
        try:
            req = urllib.request.Request(url, method="GET")
            with urllib.request.urlopen(req, timeout=15) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
            state = str(data.get("state") or "").upper()
            if state == "ACTIVE":
                return True
            if state == "FAILED":
                return False
        except Exception:
            pass
        time.sleep(1.5)
    return False


def delete_gemini_file(file_name: str, api_key: str) -> None:
    if not file_name or not api_key:
        return
    try:
        clean_name = file_name.lstrip("/")
        url = f"https://generativelanguage.googleapis.com/v1beta/{clean_name}?key={api_key}"
        req = urllib.request.Request(url, method="DELETE")
        with urllib.request.urlopen(req, timeout=15):
            pass
    except Exception:
        pass


def build_and_upload_video_proxy(
    analysis_data: Dict[str, Any],
    api_key: str,
    cache_dir: Path,
    max_total_sec: float = 84.0,
    max_per_clip_sec: float = 12.0,
    max_clips: int = 12,
    max_size_mb: float = 24.0,
    log_fn: Optional[Callable[[str], None]] = None,
    cancel_check: Optional[Callable[[], bool]] = None,
) -> Optional[Dict[str, Any]]:
    """
    Build a compact 480p 3fps H.264 proxy MP4 of the top clips using bundled FFmpeg,
    upload it via Gemini File API Resumable Upload, wait until ACTIVE, and return metadata.
    Gracefully returns None on any error so Pass 2 falls back seamlessly to Contact Sheets.
    """
    ffmpeg = find_ffmpeg_bin()
    if not ffmpeg or not api_key:
        return None
    if cancel_check and cancel_check():
        return None

    clips = analysis_data.get("clips") or []
    if not clips:
        return None

    # Prioritize A-Roll clips first, then top-scored B-Roll clips
    arolls = [c for c in clips if c.get("roll_type") == "a_roll"]
    brolls = [c for c in clips if c.get("roll_type") != "a_roll"]
    selected_raw = (arolls[:5] + brolls)[:max_clips]

    valid_clips: List[Tuple[Path, str, float, float, float]] = []
    cursor_sec = 0.0
    is_portrait = False
    portrait_votes = 0

    for c in selected_raw:
        if cursor_sec >= max_total_sec:
            break
        meta = c.get("metadata") or {}
        fp_s = str(meta.get("file_path") or meta.get("path") or "").strip()
        fn = str(meta.get("filename") or Path(fp_s).name)
        fp = Path(fp_s)
        if not fp.is_file():
            continue
        dur_sec = max(0.5, float(meta.get("duration_ms") or 0) / 1000.0)
        usable = c.get("usable_segment") or {}
        start_sec = max(0.0, float(usable.get("in_ms") or 0) / 1000.0)
        if start_sec >= dur_sec - 0.6:
            start_sec = 0.0
        avail = max(0.5, dur_sec - start_sec)
        take = min(avail, max_per_clip_sec, max_total_sec - cursor_sec)
        if take < 0.7:
            continue
        if str(meta.get("orientation") or "").lower() == "portrait":
            portrait_votes += 1
        valid_clips.append((fp, fn, start_sec, take, dur_sec))
        cursor_sec += take

    if not valid_clips:
        return None
    is_portrait = portrait_votes >= (len(valid_clips) / 2.0)
    pw, ph = (360, 640) if is_portrait else (640, 360)

    tmp_dir = Path(tempfile.mkdtemp(prefix="editorlo_proxy_"))
    proxy_out = cache_dir / "_gemini_proxy_v3.mp4"
    try:
        cache_dir.mkdir(parents=True, exist_ok=True)
        seg_files: List[Path] = []
        map_lines: List[str] = [
            "=== BẢN ĐỒ VIDEO PROXY 360P/480P (GEMINI XEM CHUYỂN ĐỘNG & NGHE TIẾNG THẬT) ==="
        ]
        proxy_cursor = 0.0

        if log_fn:
            log_fn(f"[PHASE 2] Đang nén nhanh Video Proxy ({len(valid_clips)} clip, ~{cursor_sec:.0f}s) bằng FFmpeg...")

        for idx, (fp, fn, start_sec, take_sec, total_dur) in enumerate(valid_clips, start=1):
            if cancel_check and cancel_check():
                return None
            seg_path = tmp_dir / f"seg_{idx:02d}.mp4"
            vf = (
                f"scale={pw}:{ph}:force_original_aspect_ratio=decrease,"
                f"pad={pw}:{ph}:(ow-iw)/2:(oh-ih)/2:black,fps=3,format=yuv420p"
            )
            # First try with audio; if source clip has no audio stream, synthesize silent track so concat stays 100% in sync!
            cmd_with_aud = [
                ffmpeg, "-y", "-nostdin", "-hide_banner", "-loglevel", "error",
                "-ss", f"{start_sec:.2f}", "-t", f"{take_sec:.2f}", "-i", str(fp),
                "-f", "lavfi", "-t", f"{take_sec:.2f}", "-i", "anullsrc=r=16000:cl=mono",
                "-filter_complex", f"[0:v]{vf}[v];[0:a]aresample=16000,aformat=channel_layouts=mono[a]",
                "-map", "[v]", "-map", "[a]",
                "-c:v", "libx264", "-preset", "ultrafast", "-crf", "32",
                "-c:a", "aac", "-b:a", "32k", "-ar", "16000", "-ac", "1",
                "-shortest", "-movflags", "+faststart", str(seg_path),
            ]
            proc = subprocess.run(cmd_with_aud, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=_win_flags(), timeout=45)
            if proc.returncode != 0 or not seg_path.is_file() or seg_path.stat().st_size < 1000:
                cmd_no_aud = [
                    ffmpeg, "-y", "-nostdin", "-hide_banner", "-loglevel", "error",
                    "-ss", f"{start_sec:.2f}", "-t", f"{take_sec:.2f}", "-i", str(fp),
                    "-f", "lavfi", "-t", f"{take_sec:.2f}", "-i", "anullsrc=r=16000:cl=mono",
                    "-vf", vf,
                    "-map", "0:v:0", "-map", "1:a:0",
                    "-c:v", "libx264", "-preset", "ultrafast", "-crf", "32",
                    "-c:a", "aac", "-b:a", "32k", "-ar", "16000", "-ac", "1",
                    "-shortest", "-movflags", "+faststart", str(seg_path),
                ]
                proc2 = subprocess.run(cmd_no_aud, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=_win_flags(), timeout=45)
                if proc2.returncode != 0 or not seg_path.is_file() or seg_path.stat().st_size < 1000:
                    continue
            seg_files.append(seg_path)
            map_lines.append(
                f"  - Proxy [{proxy_cursor:.1f}s -> {proxy_cursor + take_sec:.1f}s] = Clip #{idx} `{fn}` "
                f"(tương ứng {start_sec:.1f}s -> {start_sec + take_sec:.1f}s của file gốc, tổng {total_dur:.1f}s)."
            )
            proxy_cursor += take_sec

        if not seg_files:
            return None

        concat_txt = tmp_dir / "concat.txt"
        concat_lines = [f"file '{str(sf).replace(chr(39), chr(39) + chr(92) + chr(39) + chr(39))}'" for sf in seg_files]
        concat_txt.write_text("\n".join(concat_lines) + "\n", encoding="utf-8")

        if proxy_out.exists():
            try:
                proxy_out.unlink()
            except Exception:
                pass

        cmd_concat = [
            ffmpeg, "-y", "-nostdin", "-hide_banner", "-loglevel", "error",
            "-f", "concat", "-safe", "0", "-i", str(concat_txt),
            "-c", "copy", "-movflags", "+faststart", str(proxy_out),
        ]
        proc_c = subprocess.run(cmd_concat, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=_win_flags(), timeout=45)
        if proc_c.returncode != 0 or not proxy_out.is_file():
            return None

        size_mb = proxy_out.stat().st_size / (1024.0 * 1024.0)
        if size_mb > max_size_mb or size_mb < 0.01:
            if log_fn:
                log_fn(f"[PHASE 2] Proxy ({size_mb:.1f}MB) vượt ngưỡng {max_size_mb:.0f}MB -> dùng Contact Sheet đa tờ.")
            return None

        if cancel_check and cancel_check():
            return None

        if log_fn:
            log_fn(f"[PHASE 2] Đang tải Video Proxy ({size_mb:.1f}MB) lên Gemini File API...")
        file_uri, file_name = _upload_file_resumable_to_gemini(proxy_out, "video/mp4", api_key)

        if log_fn:
            log_fn("[PHASE 2] Đang chờ Google kích hoạt Video Proxy...")
        if not _poll_gemini_file_active(file_name, api_key, timeout_sec=35.0, cancel_check=cancel_check):
            delete_gemini_file(file_name, api_key)
            if log_fn:
                log_fn("[PHASE 2] Video Proxy chưa ACTIVE kịp -> tự chuyển mượt sang Contact Sheet.")
            return None

        if log_fn:
            log_fn(f"[PHASE 2] Video Proxy sẵn sàng ({size_mb:.1f}MB, {len(seg_files)} clip) -> Gemini xem video thật!")
        return {
            "file_uri": file_uri,
            "file_name": file_name,
            "mime_type": "video/mp4",
            "proxy_map_text": "\n".join(map_lines) + "\n",
            "size_mb": round(size_mb, 2),
        }
    except Exception as exc:
        if log_fn:
            log_fn(f"[PHASE 2] Bỏ qua Video Proxy ({str(exc)[:80]}) -> dùng Contact Sheet đa tờ.")
        return None
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)
        try:
            if proxy_out.exists():
                proxy_out.unlink()
        except Exception:
            pass


# ---------------------------------------------------------------------------
# 4. VISUAL JUDGE V2 PROMPT ENHANCER & DETERMINISTIC EDITORIAL QC GATE
# ---------------------------------------------------------------------------
VIRAL_VI_FORMULA_BLOCK = """
=== CÔNG THỨC NHỊP DỰNG VIDEO NGẮN TIẾNG VIỆT (TỪ PHÂN TÍCH VIDEO TRIỆU VIEW) ===
1. HOOK MỞ ĐẦU (0-3s, 6-14 từ): Vào thẳng câu hỏi / nghịch lý / tình huống lạ. TUYỆT ĐỐI KHÔNG giữ lời chào ("Xin chào mọi người...").
2. NHỊP CÂU CHUYỆN (4-5 nhịp, mỗi nhịp 10-15s): Đổi hình/góc máy hoặc chèn B-Roll mỗi 2.0-3.5s (dọc 9:16) hoặc 3-7s (ngang 16:9).
3. ĐIỂM LẬT / TWIST (65-85% thời lượng): Đánh dấu `story_role: "twist"` và `bgm_dropout: true` khi câu thoại có bước ngoặt ("hóa ra", "thật ra", "vốn dĩ", "chứng tỏ", "bất ngờ") + gắn SFX nhấn `impact`/`ding`.
4. KẾT ĐÓNG VÒNG (1-2 câu cuối): Nối lại ý Hook mở đầu hoặc hỏi người xem kéo bình luận, không tóm tắt dài dòng.
"""


def enhance_judge_prompt_with_shot_log(base_judge_prompt: str, shot_log_block: str) -> str:
    prefix = f"{VIRAL_VI_FORMULA_BLOCK}\n"
    if shot_log_block and shot_log_block.strip():
        prefix += (
            f"{shot_log_block}\n"
            "HÃY ĐỐI CHIẾU bản nháp JSON với Sổ cảnh quay Pass 1 ở trên và ảnh Contact Sheet đính kèm "
            "để chắc chắn mọi đoạn B-Roll khớp 100% nội dung lời thoại, không lặp góc và không che mặt ở Hook!\n\n"
        )
    return f"{prefix}{base_judge_prompt}"


def apply_deterministic_qc_gate(
    plan_obj: Dict[str, Any],
    analysis_data: Optional[Dict[str, Any]] = None,
    mode: str = "review",
) -> Tuple[Dict[str, Any], List[str]]:
    """
    Deterministic post-AI Editorial QC Gate:
      - Clamps every video segment's in_ms/out_ms safely inside its real media duration.
      - Removes <450ms glitch cuts.
      - Protects the Hook (first 2500ms) from B-Roll covering A-Roll speaker face in talking modes.
      - Removes overlapping or consecutive duplicate B-Roll clips.
      - Resolves overlapping text_segments and drops empty captions.
    Returns (cleaned_plan, qc_notes).
    """
    if not isinstance(plan_obj, dict) or not isinstance(plan_obj.get("timeline"), dict):
        return plan_obj, []

    clean = json.loads(json.dumps(plan_obj))
    tl = clean["timeline"]
    notes: List[str] = []

    # Build filename -> real duration_ms lookup from analysis_data
    dur_lookup: Dict[str, int] = {}
    if isinstance(analysis_data, dict):
        for c in analysis_data.get("clips") or []:
            meta = c.get("metadata") or {}
            d_ms = int(meta.get("duration_ms") or 0)
            if d_ms <= 0:
                continue
            fn = str(meta.get("filename") or "").strip().lower()
            fp = str(meta.get("file_path") or meta.get("path") or "").strip().lower()
            if fn:
                dur_lookup[fn] = d_ms
            if fp:
                dur_lookup[fp] = d_ms
                dur_lookup[Path(fp).name.lower()] = d_ms

    vsegs = list(tl.get("video_segments") or [])
    arolls: List[Dict[str, Any]] = []
    brolls: List[Dict[str, Any]] = []
    clamped_cnt = 0
    dropped_glitch = 0

    for seg in vsegs:
        if not isinstance(seg, dict):
            continue
        fp = str(seg.get("file_path") or "").strip()
        fn_key = Path(fp).name.lower() if fp else ""
        real_dur = dur_lookup.get(fp.lower()) or dur_lookup.get(fn_key) or 0

        in_ms = max(0, int(seg.get("in_ms") or 0))
        out_ms = max(in_ms, int(seg.get("out_ms") or in_ms))
        if real_dur > 600:
            if in_ms >= real_dur - 450:
                in_ms = max(0, real_dur - 1500)
                clamped_cnt += 1
            if out_ms > real_dur:
                out_ms = real_dur
                clamped_cnt += 1
            if out_ms <= in_ms:
                out_ms = min(real_dur, in_ms + 1500)
                clamped_cnt += 1

        spd = max(0.25, min(4.0, float(seg.get("speed") or 1.0)))
        eff_dur = int(round((out_ms - in_ms) / spd))
        if eff_dur < 450 and not seg.get("locked"):
            dropped_glitch += 1
            continue

        seg["in_ms"] = in_ms
        seg["out_ms"] = out_ms
        seg["speed"] = spd
        if str(seg.get("track") or "a_roll").lower() == "b_roll":
            brolls.append(seg)
        else:
            arolls.append(seg)

    # Repack contiguous A-Roll timeline_start_ms
    cursor = 0
    for a in arolls:
        spd = float(a.get("speed") or 1.0)
        eff_dur = max(450, int(round((a["out_ms"] - a["in_ms"]) / spd)))
        a["timeline_start_ms"] = cursor
        cursor += eff_dur
    total_ms = cursor

    # Clean B-Roll: protect 2.5s Hook in talking modes, remove overlap & back-to-back duplicates (keep locked!)
    brolls.sort(key=lambda x: int(x.get("timeline_start_ms") or 0))
    clean_brolls: List[Dict[str, Any]] = []
    last_b_end = -1
    last_b_fn = ""
    hook_protected = 0
    dup_broll = 0

    for b in brolls:
        st = max(0, int(b.get("timeline_start_ms") or 0))
        spd = float(b.get("speed") or 1.0)
        eff_dur = max(450, int(round((b["out_ms"] - b["in_ms"]) / spd)))
        fn_key = Path(str(b.get("file_path") or "")).name.lower()

        if b.get("locked"):
            b["timeline_start_ms"] = st
            clean_brolls.append(b)
            last_b_end = max(last_b_end, st + eff_dur)
            last_b_fn = fn_key
            continue

        # Protect speaker face in first 2.5s Hook when A-Roll exists and mode is not silent food
        if arolls and mode != "food_silent" and st < 2500 and total_ms > 5000:
            hook_protected += 1
            continue
        if total_ms > 0 and st >= total_ms - 350:
            dropped_glitch += 1
            continue
        if st < last_b_end - 120:
            dup_broll += 1
            continue
        if fn_key and fn_key == last_b_fn and st - last_b_end < 1500:
            dup_broll += 1
            continue

        if total_ms > 0 and st + eff_dur > total_ms:
            trim_eff = total_ms - st
            if trim_eff < 450:
                dropped_glitch += 1
                continue
            b["out_ms"] = b["in_ms"] + int(round(trim_eff * spd))
            eff_dur = trim_eff

        b["timeline_start_ms"] = st
        clean_brolls.append(b)
        last_b_end = st + eff_dur
        last_b_fn = fn_key

    # Resolve overlapping text_segments
    raw_texts = list(tl.get("text_segments") or [])
    clean_texts: List[Dict[str, Any]] = []
    text_fixed = 0
    for ts in sorted(raw_texts, key=lambda x: int(x.get("start_ms") or x.get("timeline_start_ms") or 0)):
        if not isinstance(ts, dict):
            continue
        txt = " ".join(str(ts.get("text") or "").split()).strip()
        if not txt:
            continue
        st = max(0, int(ts.get("start_ms") or ts.get("timeline_start_ms") or 0))
        ed = int(ts.get("end_ms") or (st + int(ts.get("duration_ms") or 1800)))
        if ed < st + 600:
            ed = st + 1200
        if total_ms > 0 and st >= total_ms - 200:
            continue
        if total_ms > 0 and ed > total_ms:
            ed = total_ms
        if clean_texts:
            prev = clean_texts[-1]
            prev_ed = int(prev.get("end_ms") or 0)
            if st < prev_ed:
                prev["end_ms"] = max(int(prev.get("start_ms") or 0) + 400, st - 40)
                if "duration_ms" in prev:
                    prev["duration_ms"] = max(400, prev["end_ms"] - int(prev.get("start_ms") or 0))
                text_fixed += 1
        ts["text"] = txt
        ts["start_ms"] = st
        ts["end_ms"] = max(st + 400, ed)
        if "duration_ms" in ts:
            ts["duration_ms"] = ts["end_ms"] - st
        clean_texts.append(ts)

    if arolls or clean_brolls:
        tl["video_segments"] = arolls + clean_brolls
    if raw_texts:
        tl["text_segments"] = clean_texts

    if clamped_cnt:
        notes.append(f"kẹp {clamped_cnt} mốc cắt quá thời lượng gốc")
    if dropped_glitch:
        notes.append(f"loại {dropped_glitch} đoạn chớp lỗi <0.45s")
    if hook_protected:
        notes.append(f"giữ mặt người nói ở Hook 2.5s (gỡ {hook_protected} B-Roll sớm)")
    if dup_broll:
        notes.append(f"gỡ {dup_broll} B-Roll chồng/lặp liên tiếp")
    if text_fixed:
        notes.append(f"tách {text_fixed} lớp chữ đè nhau")

    return clean, notes
