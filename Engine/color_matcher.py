#!/usr/bin/env python3
"""
color_matcher.py - LUT-Free 3-Option Color Reference Matcher (Editor Lo v3.7).

Analyzes a user's reference color image (or video frame) and a sample clip from the
current footage folder, then computes 3 instant pure-FFmpeg grade options:
  1. Nhe (Subtle - 45% match strength)
  2. Can bang (Balanced - 75% match strength)
  3. Dam (Bold - 100% match strength)
Generates 3 crisp JPEG preview thumbnails (zero .cube LUT file needed!).
"""

from __future__ import annotations

import base64
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from PIL import Image


def _win_flags() -> int:
    return subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0


def _find_ffmpeg() -> str:
    try:
        from platform_compat import find_ffmpeg
        return find_ffmpeg()
    except Exception:
        return "ffmpeg"


def _extract_still(media_path: Path, out_jpg: Path, t_sec: float = 0.8, max_w: int = 480) -> Path:
    ext = media_path.suffix.lower()
    if ext in (".jpg", ".jpeg", ".png", ".webp", ".bmp"):
        with Image.open(media_path) as im:
            im = im.convert("RGB")
            im.thumbnail((max_w, max_w), Image.LANCZOS)
            im.save(out_jpg, "JPEG", quality=88)
        return out_jpg
    ffmpeg = _find_ffmpeg()
    subprocess.run(
        [
            ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
            "-ss", f"{max(0.0, t_sec):.2f}", "-i", str(media_path),
            "-frames:v", "1", "-vf", f"scale='min({max_w},iw)':-2",
            str(out_jpg),
        ],
        check=True,
        creationflags=_win_flags(),
    )
    return out_jpg


def _analyze_rgb_stats(img_path: Path) -> Dict[str, Any]:
    """Compute luma mean/std, saturation mean, and shadow/mid/highlight RGB offsets in [0, 1] using pure PIL."""
    with Image.open(img_path) as im:
        pixels = list(im.convert("RGB").resize((120, 120), Image.BILINEAR).getdata())

    n = max(1, len(pixels))
    luma_sum = 0.0
    luma_sq = 0.0
    sat_sum = 0.0
    zones = {
        "sh": [0.0, 0.0, 0.0, 0],
        "md": [0.0, 0.0, 0.0, 0],
        "hi": [0.0, 0.0, 0.0, 0],
    }
    inv255 = 1.0 / 255.0
    for r8, g8, b8 in pixels:
        r = r8 * inv255
        g = g8 * inv255
        b = b8 * inv255
        y = 0.2126 * r + 0.7152 * g + 0.0722 * b
        luma_sum += y
        luma_sq += y * y
        cmax = r if r >= g and r >= b else (g if g >= b else b)
        cmin = r if r <= g and r <= b else (g if g <= b else b)
        if cmax > 1e-4:
            sat_sum += (cmax - cmin) / cmax
        z = zones["sh"] if y < 0.35 else (zones["hi"] if y > 0.70 else zones["md"])
        z[0] += r
        z[1] += g
        z[2] += b
        z[3] += 1

    luma_mean = luma_sum / n
    luma_var = max(0.0, (luma_sq / n) - (luma_mean * luma_mean))
    luma_std = luma_var ** 0.5
    sat_mean = sat_sum / n

    def _zone_tint(z: List[Any]) -> Tuple[float, float, float]:
        cnt = z[3]
        if cnt < 20:
            return (0.0, 0.0, 0.0)
        mr, mg, mb = z[0] / cnt, z[1] / cnt, z[2] / cnt
        avg = (mr + mg + mb) / 3.0
        return (mr - avg, mg - avg, mb - avg)

    return {
        "luma_mean": luma_mean,
        "luma_std": luma_std,
        "sat_mean": sat_mean,
        "sh_tint": _zone_tint(zones["sh"]),
        "md_tint": _zone_tint(zones["md"]),
        "hi_tint": _zone_tint(zones["hi"]),
    }


def _clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, float(v)))


def build_matched_ffmpeg_filter(
    ref_stats: Dict[str, Any],
    src_stats: Dict[str, Any],
    strength: float = 0.75,
) -> Tuple[str, Dict[str, float]]:
    """Build a safe, broadcast-grade pure FFmpeg eq+colorbalance filter matching src toward ref."""
    k = _clamp(strength, 0.2, 1.0)

    d_luma = (ref_stats["luma_mean"] - src_stats["luma_mean"]) * 0.55 * k
    brightness = _clamp(d_luma, -0.14, 0.14)

    std_ratio = ref_stats["luma_std"] / max(0.08, src_stats["luma_std"])
    contrast = _clamp(1.0 + (std_ratio - 1.0) * 0.45 * k, 0.86, 1.24)

    sat_ratio = ref_stats["sat_mean"] / max(0.08, src_stats["sat_mean"])
    saturation = _clamp(1.0 + (sat_ratio - 1.0) * 0.50 * k, 0.75, 1.38)

    gamma = _clamp(1.0 + (ref_stats["luma_mean"] - src_stats["luma_mean"]) * 0.45 * k, 0.84, 1.22)

    rs = _clamp((ref_stats["sh_tint"][0] - src_stats["sh_tint"][0]) * 1.15 * k, -0.22, 0.22)
    gs = _clamp((ref_stats["sh_tint"][1] - src_stats["sh_tint"][1]) * 1.15 * k, -0.22, 0.22)
    bs = _clamp((ref_stats["sh_tint"][2] - src_stats["sh_tint"][2]) * 1.15 * k, -0.22, 0.22)

    rm = _clamp((ref_stats["md_tint"][0] - src_stats["md_tint"][0]) * 1.15 * k, -0.22, 0.22)
    gm = _clamp((ref_stats["md_tint"][1] - src_stats["md_tint"][1]) * 1.15 * k, -0.22, 0.22)
    bm = _clamp((ref_stats["md_tint"][2] - src_stats["md_tint"][2]) * 1.15 * k, -0.22, 0.22)

    rh = _clamp((ref_stats["hi_tint"][0] - src_stats["hi_tint"][0]) * 1.05 * k, -0.20, 0.20)
    gh = _clamp((ref_stats["hi_tint"][1] - src_stats["hi_tint"][1]) * 1.05 * k, -0.20, 0.20)
    bh = _clamp((ref_stats["hi_tint"][2] - src_stats["hi_tint"][2]) * 1.05 * k, -0.20, 0.20)

    vf = (
        f"eq=brightness={brightness:.3f}:contrast={contrast:.3f}:saturation={saturation:.3f}:gamma={gamma:.3f},"
        f"colorbalance=rs={rs:.3f}:gs={gs:.3f}:bs={bs:.3f}:"
        f"rm={rm:.3f}:gm={gm:.3f}:bm={bm:.3f}:"
        f"rh={rh:.3f}:gh={gh:.3f}:bh={bh:.3f}"
    )
    meta = {
        "brightness": round(brightness, 3),
        "contrast": round(contrast, 3),
        "saturation": round(saturation, 3),
        "gamma": round(gamma, 3),
    }
    return vf, meta


def generate_color_match_options(
    ref_path: str,
    sample_clip_path: str,
    out_dir: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Generate 3 side-by-side LUT-free color match options (Nhe / Can bang / Dam)
    with base64 data URLs + saved JPEG paths + pure FFmpeg filter strings.
    """
    ref_p = Path(ref_path)
    src_p = Path(sample_clip_path)
    if not ref_p.is_file():
        return {"ok": False, "error": f"Không tìm thấy ảnh màu mẫu: {ref_p}"}
    if not src_p.is_file():
        return {"ok": False, "error": f"Không tìm thấy clip mẫu trong thư mục: {src_p}"}

    tmp_obj = None
    if out_dir:
        work = Path(out_dir)
        work.mkdir(parents=True, exist_ok=True)
    else:
        tmp_obj = tempfile.TemporaryDirectory(prefix="editorlo_colormatch_")
        work = Path(tmp_obj.name)

    try:
        ref_jpg = _extract_still(ref_p, work / "ref_still.jpg", t_sec=0.5, max_w=420)
        src_jpg = _extract_still(src_p, work / "src_still.jpg", t_sec=1.0, max_w=420)
        ref_stats = _analyze_rgb_stats(ref_jpg)
        src_stats = _analyze_rgb_stats(src_jpg)
        ffmpeg = _find_ffmpeg()

        levels = [
            ("subtle", "Nhẹ (45%)", 0.45, "Giữ nét tự nhiên, ám màu nhẹ"),
            ("balanced", "Cân bằng (75%)", 0.75, "Khớp tông màu chuẩn, an toàn da người"),
            ("bold", "Đậm (100%)", 1.00, "Đậm chất màu mẫu điện ảnh"),
        ]

        options: List[Dict[str, Any]] = []
        for lv_id, lv_label, strength, desc in levels:
            vf, params = build_matched_ffmpeg_filter(ref_stats, src_stats, strength=strength)
            prev_jpg = work / f"match_{lv_id}.jpg"
            subprocess.run(
                [
                    ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                    "-i", str(src_jpg), "-vf", vf, "-q:v", "3", str(prev_jpg),
                ],
                check=True,
                creationflags=_win_flags(),
            )
            b64 = base64.b64encode(prev_jpg.read_bytes()).decode("ascii")
            options.append({
                "id": lv_id,
                "label": lv_label,
                "desc": desc,
                "strength": strength,
                "ffmpeg_filter": vf,
                "params": params,
                "preview_path": str(prev_jpg),
                "preview_data_url": f"data:image/jpeg;base64,{b64}",
            })

        ref_b64 = base64.b64encode(ref_jpg.read_bytes()).decode("ascii")
        src_b64 = base64.b64encode(src_jpg.read_bytes()).decode("ascii")
        return {
            "ok": True,
            "ref_name": ref_p.name,
            "sample_name": src_p.name,
            "ref_data_url": f"data:image/jpeg;base64,{ref_b64}",
            "orig_data_url": f"data:image/jpeg;base64,{src_b64}",
            "options": options,
        }
    except Exception as exc:
        return {"ok": False, "error": f"Lỗi khớp màu mẫu: {exc}"}
    finally:
        if tmp_obj is not None:
            tmp_obj.cleanup()
