#!/usr/bin/env python3
"""
videouse_render.py - Editor Lo v2.0 Direct MP4 Renderer (powered by video-use 6 Hard Rules).

Takes a CAedit director_plan_*.json (from Gemini 1-Click, Antigravity, Claude Code, or AI Chat)
and renders a production-ready final.mp4 via FFmpeg obeying every video-use Hard Rule:
  1. Per-segment extract with mathematical auto-grade (+-8%) or named preset
  2. 30ms audio fades at EVERY cut boundary (afade=t=in:st=0:d=0.03,afade=t=out:st={dur-0.03}:d=0.03)
  3. Lossless `-c copy` concat into base.mp4 (never double-encoding)
  4. Output-timeline aligned SRT (supports both clean Vietnamese sentences & 2-word UPPERCASE punchy chunks)
  5. Subtitles burned LAST with platform safe-zone MarginV=90 for 9:16 vertical (or MarginV=35 for 16:9)
  6. Writes persistent session memory `project.md` alongside the rendered output.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

_ENGINE_DIR = Path(__file__).resolve().parent
if str(_ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(_ENGINE_DIR))

from videouse_grade import auto_grade_for_clip, get_preset  # noqa: E402


def _win_flags() -> int:
    return getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0


def find_ffmpeg() -> str:
    app_root = _ENGINE_DIR.parent
    bundled = app_root / "bin" / ("ffmpeg.exe" if sys.platform == "win32" else "ffmpeg")
    if bundled.is_file():
        return str(bundled)
    return shutil.which("ffmpeg") or "ffmpeg"


def find_ffprobe() -> str:
    app_root = _ENGINE_DIR.parent
    bundled = app_root / "bin" / ("ffprobe.exe" if sys.platform == "win32" else "ffprobe")
    if bundled.is_file():
        return str(bundled)
    return shutil.which("ffprobe") or "ffprobe"


def log(tag: str, msg: str) -> None:
    print(f"[{tag}] {msg}", flush=True)


def _fmt_srt_time(sec: float) -> str:
    ms_total = max(0, int(round(sec * 1000.0)))
    h = ms_total // 3600000
    m = (ms_total % 3600000) // 60000
    s = (ms_total % 60000) // 1000
    ms = ms_total % 1000
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def _chunk_2word_upper(text: str, start_s: float, dur_s: float) -> List[Tuple[float, float, str]]:
    words = [w for w in text.strip().split() if w]
    if len(words) <= 2:
        return [(start_s, start_s + max(0.25, dur_s), " ".join(words).upper())]
    chunks = [" ".join(words[i : i + 2]).upper() for i in range(0, len(words), 2)]
    step = max(0.2, dur_s / len(chunks))
    out: List[Tuple[float, float, str]] = []
    for idx, ch in enumerate(chunks):
        t0 = start_s + idx * step
        t1 = start_s + (idx + 1) * step
        out.append((t0, t1, ch))
    return out


def _escape_ffmpeg_sub_path(p: Path) -> str:
    """Escape Windows path for FFmpeg libass subtitles filter (drive colon + backslashes)."""
    s = str(p.resolve()).replace("\\", "/")
    s = s.replace(":", "\\:")
    s = s.replace("'", "\\'")
    return s


def _probe_has_audio(video_path: Path) -> bool:
    try:
        cmd = [
            find_ffprobe(), "-v", "error", "-select_streams", "a",
            "-show_entries", "stream=codec_type", "-of", "csv=p=0", str(video_path),
        ]
        out = subprocess.check_output(cmd, text=True, stderr=subprocess.DEVNULL, creationflags=_win_flags())
        return bool(out.strip())
    except Exception:
        return True


def write_project_md(
    out_md: Path,
    plan: Dict[str, Any],
    output_mp4: Optional[Path] = None,
    capcut_draft_name: Optional[str] = None,
    grade_mode: str = "auto",
    caption_style: str = "2word_upper",
) -> None:
    tl = plan.get("timeline") or {}
    vsegs = tl.get("video_segments") or []
    tsegs = tl.get("text_segments") or []
    sfxs = tl.get("sfx_events") or []
    arolls = [v for v in vsegs if (v.get("track") or "a_roll") == "a_roll"]
    brolls = [v for v in vsegs if v.get("track") == "b_roll"]
    total_ms = sum(max(0, int(v.get("out_ms", 0)) - int(v.get("in_ms", 0))) for v in arolls)

    lines = [
        f"# {plan.get('project_name', 'EditorLo_Project')} - Session Memory (Editor Lỏ v3.6)",
        "",
        f"- **Cập nhật:** {time.strftime('%Y-%m-%d %H:%M:%S')}",
        f"- **Chế độ / Theme Pack:** `{plan.get('mode', 'review')}` · `{plan.get('theme_pack_id', 'auto')}`",
        f"- **Khung hình:** `{plan.get('project_aspect_ratio', '9:16')}`",
        f"- **Thống kê:** {len(arolls)} A-Roll · {len(brolls)} B-Roll · {len(tsegs)} Text/Callout · {len(sfxs)} SFX (~{total_ms / 1000.0:.1f}s)",
        f"- **Video-Use Grade / Caption:** `{grade_mode}` · `{caption_style}` (30ms audio fade · Subtitles LAST)",
    ]
    if capcut_draft_name:
        lines.append(f"- **CapCut Draft:** `{capcut_draft_name}`")
    if output_mp4:
        lines.append(f"- **Rendered MP4:** `{output_mp4}`")
    lines.extend(["", "## Danh sách A-Roll Segments (EDL)"])
    for idx, seg in enumerate(arolls, 1):
        fp = Path(str(seg.get("file_path") or "")).name
        in_s = float(seg.get("in_ms", 0)) / 1000.0
        out_s = float(seg.get("out_ms", 0)) / 1000.0
        lines.append(f"{idx}. `{fp}` [{in_s:.2f}s -> {out_s:.2f}s] (dur {max(0.0, out_s - in_s):.2f}s)")
    if tsegs:
        lines.extend(["", "## Chữ & Phụ đề nổi bật"])
        for t in tsegs:
            st = float(t.get("start_ms", 0)) / 1000.0
            lines.append(f"- [{st:.2f}s] `({t.get('archetype', 'caption')})` {t.get('text', '')}")
    out_md.parent.mkdir(parents=True, exist_ok=True)
    out_md.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _build_atempo_chain(speed: float) -> List[str]:
    """Chain FFmpeg atempo filters cleanly for any speed in [0.25, 4.0] so A/V never desyncs."""
    s = max(0.25, min(4.0, float(speed)))
    if abs(s - 1.0) < 0.001:
        return []
    parts: List[str] = []
    while s > 2.0:
        parts.append("atempo=2.0")
        s /= 2.0
    while s < 0.5:
        parts.append("atempo=0.5")
        s *= 2.0
    if abs(s - 1.0) >= 0.001:
        parts.append(f"atempo={s:.4f}")
    return parts


def _extract_seg_bounds(seg: Dict[str, Any]) -> Tuple[float, float, float]:
    if seg.get("in_ms") is not None:
        in_s = max(0.0, float(seg.get("in_ms")) / 1000.0)
    elif seg.get("source_start_ms") is not None:
        in_s = max(0.0, float(seg.get("source_start_ms")) / 1000.0)
    else:
        in_s = max(0.0, float(seg.get("source_start") or 0.0))

    if seg.get("out_ms") is not None:
        out_s = float(seg.get("out_ms")) / 1000.0
    elif seg.get("source_end_ms") is not None:
        out_s = float(seg.get("source_end_ms")) / 1000.0
    elif seg.get("source_end") is not None:
        out_s = float(seg.get("source_end"))
    elif seg.get("duration_ms") is not None:
        out_s = in_s + float(seg.get("duration_ms")) / 1000.0
    elif seg.get("duration") is not None:
        out_s = in_s + float(seg.get("duration"))
    else:
        out_s = in_s + 2.0
    dur_s = max(0.25, out_s - in_s)
    return in_s, out_s, dur_s


def _resolve_bundled_vi_font() -> Tuple[str, Optional[Path]]:
    """Prefer bundled SIL OFL BeVietnamPro-Bold.ttf (full Vietnamese diacritics) if present."""
    candidates = [
        Path(__file__).resolve().parent.parent / "Assets" / "Fonts" / "BeVietnamPro-Bold.ttf",
        Path.home() / "Documents" / "CAedit_Data" / "Fonts" / "BeVietnamPro-Bold.ttf",
    ]
    for cand in candidates:
        if cand.is_file():
            return "Be Vietnam Pro", cand.parent
    return "DejaVu Sans", None


def balance_caption_2line_no_orphan(text: str, max_line_chars: int = 26) -> str:
    """Wrap caption into max 2 balanced lines, strictly preventing a lone 1-word orphan on line 2."""
    clean = " ".join(str(text or "").strip().split())
    if not clean or len(clean) <= max_line_chars:
        return clean
    words = clean.split(" ")
    if len(words) <= 2:
        return clean
    # Find split index i (2 <= len(words)-i so line 2 ALWAYS has >=2 words!) minimizing width imbalance
    best_i = -1
    best_diff = 10_000
    for i in range(1, len(words) - 1):
        l1 = " ".join(words[:i])
        l2 = " ".join(words[i:])
        if len(words) - i < 2:
            continue
        diff = abs(len(l1) - len(l2))
        if diff < best_diff:
            best_diff = diff
            best_i = i
    if best_i > 0:
        return " ".join(words[:best_i]) + "\n" + " ".join(words[best_i:])
    return clean


def compute_safe_callout_y(base_mp4: Path, t_sec: float, w: int, h: int, is_port: bool) -> int:
    """
    Lightweight foreground-busyness check (inspired by textfit.py):
    Compares top-safe band vs upper-mid band on a sample frame so TitleCard avoids busy faces/subjects.
    """
    default_y = int(h * (0.16 if is_port else 0.13))
    alt_y = int(h * (0.26 if is_port else 0.21))
    try:
        from PIL import Image, ImageFilter, ImageStat

        ffmpeg = find_ffmpeg()
        with tempfile.TemporaryDirectory(prefix="editorlo_busy_") as td:
            fp = Path(td) / "f.jpg"
            subprocess.run(
                [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-ss", f"{max(0.0, t_sec):.2f}", "-i", str(base_mp4), "-frames:v", "1", "-vf", "scale=270:-2", str(fp)],
                check=True, timeout=10, creationflags=_win_flags(),
            )
            if not fp.is_file():
                return default_y
            ed = Image.open(fp).convert("L").filter(ImageFilter.FIND_EDGES)
            iw, ih = ed.size
            b1 = ImageStat.Stat(ed.crop((0, int(ih * 0.10), iw, int(ih * 0.22)))).mean[0] / 255.0
            b2 = ImageStat.Stat(ed.crop((0, int(ih * 0.22), iw, int(ih * 0.34)))).mean[0] / 255.0
            return alt_y if (b2 + 0.03 < b1) else default_y
    except Exception:
        return default_y


def render_plan_to_mp4(
    plan_path: Path,
    output_mp4: Path,
    grade_mode: str = "auto",
    caption_style: str = "2word_upper",
    fps: int = 30,
    voice_clean: Optional[bool] = None,
    dual_no_sfx: Optional[bool] = None,
    layout_mode: Optional[str] = None,
    skin_smooth: Optional[bool] = None,
    custom_grade_vf: str = "",
) -> Path:
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    tl = plan.get("timeline") or {}
    vsegs = tl.get("video_segments") or []
    tsegs = tl.get("text_segments") or []
    asegs = tl.get("audio_segments") or []

    arolls = [v for v in vsegs if (v.get("track") or "a_roll").lower() != "b_roll"]
    brolls = [v for v in vsegs if (v.get("track") or "").lower() == "b_roll"]
    if not arolls:
        arolls = list(vsegs)
        brolls = []
    if not arolls:
        raise RuntimeError("Kịch bản JSON không có video_segments nào để xuất MP4.")

    aspect = str(plan.get("project_aspect_ratio") or "9:16").strip()
    if aspect == "16:9":
        w, h = 1920, 1080
    elif aspect == "1:1":
        w, h = 1080, 1080
    else:
        w, h = 1080, 1920

    is_2word = caption_style in ("2word_upper", "2word_auto", "2word_169", "2word_916")
    sub_is_port = h > w
    if caption_style in ("2word_169", "clean_169"):
        sub_is_port = False
    elif caption_style in ("2word_916", "clean_916"):
        sub_is_port = True

    _do_vc_global = (
        bool(voice_clean)
        if voice_clean is not None
        else (str(os.environ.get("EDITORLO_VOICE_CLEAN", "0")).strip().lower() in ("1", "true", "yes"))
    )
    _dual_no_sfx = (
        bool(dual_no_sfx)
        if dual_no_sfx is not None
        else (str(os.environ.get("EDITORLO_DUAL_NO_SFX", "0")).strip().lower() in ("1", "true", "yes"))
    )
    _layout_mode = str(
        layout_mode
        or plan.get("layout_mode")
        or os.environ.get("EDITORLO_LAYOUT_MODE")
        or "fullscreen"
    ).strip().lower()
    _skin_smooth = (
        bool(skin_smooth)
        if skin_smooth is not None
        else (
            bool(plan.get("skin_smooth"))
            or str(os.environ.get("EDITORLO_SKIN_SMOOTH", "0")).strip().lower() in ("1", "true", "yes")
        )
    )
    _custom_grade = str(custom_grade_vf or plan.get("matched_color_vf") or os.environ.get("EDITORLO_CUSTOM_GRADE_VF") or "").strip()

    ffmpeg = find_ffmpeg()
    output_mp4.parent.mkdir(parents=True, exist_ok=True)
    work_dir = Path(tempfile.mkdtemp(prefix="editorlo_vrender_"))
    segs_dir = work_dir / "segs"
    segs_dir.mkdir(parents=True, exist_ok=True)

    try:
        concat_lines: List[str] = []
        valid_segments: List[Dict[str, Any]] = []
        dropout_windows: List[Tuple[float, float]] = []
        out_cursor_s = 0.0

        log("PHASE", "video-use FFmpeg · Cắt từng đoạn + Cân màu + Zoom + 30ms Audio Fade")
        total = len(arolls)

        for idx, seg in enumerate(arolls, 1):
            src = Path(str(seg.get("file_path") or ""))
            if not src.is_file():
                log("WARN", f"Bỏ qua segment #{idx} (không thấy file: {src})")
                continue
            in_s, out_s, dur_s = _extract_seg_bounds(seg)
            speed = max(0.25, min(4.0, float(seg.get("speed") or 1.0)))
            seg_scale = max(1.0, min(1.35, float(seg.get("scale") or 1.0)))

            log("PROGRESS", f"{idx}/{total} Đoạn {idx}/{total}: {src.name} ({in_s:.1f}s..{out_s:.1f}s)")

            # Resolve color grade filter (supports LUT-free ref_match!)
            grade_vf = ""
            if grade_mode == "ref_match" and _custom_grade:
                grade_vf = _custom_grade
            elif grade_mode == "auto":
                try:
                    grade_vf, _stats = auto_grade_for_clip(src, start=in_s, duration=min(dur_s, 15.0))
                except Exception:
                    grade_vf = "eq=contrast=1.03:saturation=0.98"
            elif grade_mode and grade_mode != "none":
                try:
                    grade_vf = get_preset(grade_mode)
                except Exception:
                    grade_vf = ""

            vf_parts = [
                f"scale={w}:{h}:force_original_aspect_ratio=decrease",
                f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:black",
            ]
            if seg_scale > 1.01:
                zw = int(round((w * seg_scale) / 2.0)) * 2
                zh = int(round((h * seg_scale) / 2.0)) * 2
                vf_parts.append(f"scale={zw}:{zh}:flags=lanczos")
                vf_parts.append(f"crop={w}:{h}:(iw-{w})/2:(ih-{h})/2")
            vf_parts.extend([
                "setsar=1",
                f"fps={fps}",
            ])
            if speed != 1.0:
                vf_parts.append(f"setpts=PTS/{speed:.4f}")
            lut_raw = str(seg.get("lut_file_path") or "").strip()
            if lut_raw and Path(lut_raw).is_file():
                try:
                    from editorial_judge import safe_stage_lut_cube
                    staged = safe_stage_lut_cube(lut_raw, segs_dir, short_name=f"lut_{idx:03d}.cube")
                    if staged:
                        vf_parts.append(staged[1])
                except Exception:
                    pass
            if grade_vf:
                vf_parts.append(grade_vf)
            # Natural skin-preserving subtle smoothing (never plastic/blurry!)
            if _skin_smooth:
                vf_parts.append("hqdn3d=1.8:1.5:3.0:2.5,unsharp=5:5:0.35:3:3:0.0")
            vf_parts.append("format=yuv420p")
            vf_chain = ",".join(vf_parts)

            eff_dur = dur_s / speed
            if seg.get("bgm_dropout") or str(seg.get("story_role") or "").lower() == "twist":
                dropout_windows.append((max(0.0, out_cursor_s - 0.08), min(out_cursor_s + eff_dur, out_cursor_s + 0.48)))

            fade_d = min(0.03, eff_dur / 3.0)
            fade_out_st = max(0.0, eff_dur - fade_d)
            has_audio = _probe_has_audio(src) and not bool(seg.get("mute", False))

            seg_out = segs_dir / f"seg_{idx:04d}.mp4"
            cmd = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-ss", f"{in_s:.3f}", "-i", str(src), "-t", f"{dur_s:.3f}"]

            if has_audio:
                vol = float(seg.get("volume", 1.0))
                af_parts = [f"volume={vol:.3f}"]
                if _do_vc_global or str(seg.get("track") or "a_roll") == "a_roll":
                    try:
                        from editorial_judge import detect_lr_channel_mismatch
                        lr_chk = detect_lr_channel_mismatch(str(src), probe_sec=18.0)
                        if lr_chk.get("fix_filter"):
                            af_parts.insert(0, str(lr_chk["fix_filter"]))
                            log("Audio L/R", f"{src.name}: {lr_chk.get('note')}")
                    except Exception:
                        pass
                if _do_vc_global:
                    af_parts.extend([
                        "highpass=f=80",
                        "afftdn=nf=-25:tn=1",
                        "equalizer=f=180:t=q:w=1.2:g=1.5",
                        "equalizer=f=3200:t=q:w=1.4:g=2.0",
                        "acompressor=threshold=-20dB:ratio=2.5:attack=10:release=120:makeup=1",
                        "loudnorm=I=-14:TP=-1.5:LRA=11",
                    ])
                if speed != 1.0:
                    af_parts.extend(_build_atempo_chain(speed))
                af_parts.append(f"afade=t=in:st=0:d={fade_d:.3f}")
                af_parts.append(f"afade=t=out:st={fade_out_st:.3f}:d={fade_d:.3f}")
                af_chain = ",".join(af_parts)
                cmd.extend([
                    "-vf", vf_chain,
                    "-af", af_chain,
                    "-c:v", "libx264", "-crf", "18", "-preset", "veryfast",
                    "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "192k",
                    "-movflags", "+faststart",
                    str(seg_out),
                ])
            else:
                cmd.extend([
                    "-f", "lavfi", "-t", f"{eff_dur:.3f}", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000",
                    "-map", "0:v:0", "-map", "1:a:0",
                    "-vf", vf_chain,
                    "-c:v", "libx264", "-crf", "18", "-preset", "veryfast",
                    "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "192k",
                    "-shortest", "-movflags", "+faststart",
                    str(seg_out),
                ])

            subprocess.run(cmd, check=True, cwd=str(segs_dir), creationflags=_win_flags())
            concat_lines.append(f"file '{seg_out.name}'")
            valid_segments.append({"out_start": out_cursor_s, "dur": eff_dur})
            out_cursor_s += eff_dur

        if not concat_lines:
            raise RuntimeError("Không có đoạn video nào xuất thành công (kiểm tra đường dẫn file gốc).")

        log("PHASE", "video-use FFmpeg · Ghép lossless (-c copy)")
        list_file = segs_dir / "concat_list.txt"
        list_file.write_text("\n".join(concat_lines) + "\n", encoding="utf-8")
        base_mp4 = work_dir / "base.mp4"
        subprocess.run(
            [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(list_file), "-c", "copy", str(base_mp4)],
            check=True,
            creationflags=_win_flags(),
        )

        # v3.7 Composite B-Roll Overlays (supports both fullscreen & 9:16 split-screen top/bottom layout!)
        use_split_916 = (_layout_mode == "split_916" and h > w)
        b_target_h = (h // 2) if use_split_916 else h
        prepared_brolls: List[Tuple[Path, float, float]] = []
        if brolls and out_cursor_s > 0.4:
            for bi, bseg in enumerate(brolls, 1):
                bsrc = Path(str(bseg.get("file_path") or ""))
                if not bsrc.is_file():
                    continue
                b_in, b_out, b_dur = _extract_seg_bounds(bseg)
                b_spd = max(0.25, min(4.0, float(bseg.get("speed") or 1.0)))
                b_tl_s = max(0.0, float(bseg.get("timeline_start_ms") or (float(bseg.get("timeline_start") or 0.0) * 1000.0)) / 1000.0)
                if b_tl_s >= out_cursor_s - 0.15:
                    continue
                b_eff = min(b_dur / b_spd, max(0.25, out_cursor_s - b_tl_s))
                b_read_dur = b_eff * b_spd
                b_grade = ""
                if grade_mode == "ref_match" and _custom_grade:
                    b_grade = _custom_grade
                elif grade_mode == "auto":
                    try:
                        b_grade, _ = auto_grade_for_clip(bsrc, start=b_in, duration=min(b_read_dur, 10.0))
                    except Exception:
                        b_grade = "eq=contrast=1.03:saturation=0.98"
                elif grade_mode and grade_mode != "none":
                    try:
                        b_grade = get_preset(grade_mode)
                    except Exception:
                        b_grade = ""
                b_vf = [
                    f"scale={w}:{b_target_h}:force_original_aspect_ratio=increase",
                    f"crop={w}:{b_target_h}",
                    "setsar=1",
                    f"fps={fps}",
                ]
                if b_spd != 1.0:
                    b_vf.append(f"setpts=PTS/{b_spd:.4f}")
                if b_grade:
                    b_vf.append(b_grade)
                b_vf.append("format=yuv420p")
                b_clip = segs_dir / f"broll_{bi:04d}.mp4"
                subprocess.run(
                    [
                        ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                        "-ss", f"{b_in:.3f}", "-i", str(bsrc), "-t", f"{b_read_dur:.3f}",
                        "-an", "-vf", ",".join(b_vf),
                        "-c:v", "libx264", "-crf", "18", "-preset", "veryfast",
                        str(b_clip),
                    ],
                    check=True,
                    cwd=str(segs_dir),
                    creationflags=_win_flags(),
                )
                prepared_brolls.append((b_clip, b_tl_s, b_tl_s + b_eff))

        if prepared_brolls:
            mode_lbl = "chia đôi 9:16 (B-Roll trên + Host dưới)" if use_split_916 else "toàn màn hình"
            log("PHASE", f"video-use FFmpeg · Ghép phủ {len(prepared_brolls)} lớp B-Roll {mode_lbl}")
            ov_mp4 = work_dir / "base_broll.mp4"
            ov_cmd = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-i", str(base_mp4)]
            fc_parts: List[str] = []
            if use_split_916:
                # Overlay centered bottom-half A-Roll stream (1080x960) ONCE across all B-roll intervals!
                all_en = "+".join(f"between(t,{t0:.3f},{t1:.3f})" for _, t0, t1 in prepared_brolls)
                fc_parts.append("[0:v]split=2[a_full][a_for_bot]")
                fc_parts.append(f"[a_for_bot]crop={w}:{b_target_h}:0:(ih-{b_target_h})/2[a_bot]")
                fc_parts.append(f"[a_full][a_bot]overlay=0:{b_target_h}:enable='{all_en}'[base_split]")
                cur_v = "base_split"
                for bi, (b_clip, t0, t1) in enumerate(prepared_brolls, 1):
                    ov_cmd.extend(["-i", str(b_clip)])
                    bv_lbl = f"bv{bi}"
                    out_lbl = f"ov{bi}"
                    fc_parts.append(f"[{bi}:v]setpts=PTS-STARTPTS+{t0:.3f}/TB[{bv_lbl}]")
                    fc_parts.append(f"[{cur_v}][{bv_lbl}]overlay=0:0:enable='between(t,{t0:.3f},{t1:.3f})':eof_action=pass,drawbox=x=0:y={b_target_h - 2}:w={w}:h=4:color=black@0.85:t=fill:enable='between(t,{t0:.3f},{t1:.3f})'[{out_lbl}]")
                    cur_v = out_lbl
            else:
                cur_v = "0:v"
                for bi, (b_clip, t0, t1) in enumerate(prepared_brolls, 1):
                    ov_cmd.extend(["-i", str(b_clip)])
                    bv_lbl = f"bv{bi}"
                    out_lbl = f"ov{bi}"
                    fc_parts.append(f"[{bi}:v]setpts=PTS-STARTPTS+{t0:.3f}/TB[{bv_lbl}]")
                    fc_parts.append(f"[{cur_v}][{bv_lbl}]overlay=0:0:enable='between(t,{t0:.3f},{t1:.3f})':eof_action=pass[{out_lbl}]")
                    cur_v = out_lbl
            ov_cmd.extend([
                "-filter_complex", ";".join(fc_parts),
                "-map", f"[{cur_v}]", "-map", "0:a:0",
                "-c:v", "libx264", "-crf", "18", "-preset", "veryfast",
                "-c:a", "copy", "-movflags", "+faststart",
                str(ov_mp4),
            ])
            subprocess.run(ov_cmd, check=True, creationflags=_win_flags())
            base_mp4 = ov_mp4

        # v3.7 Mix BGM ducked under voiceover + Comic Dropout on Twist + Outro Lift (+4 dB)
        valid_bgms = [
            a for a in asegs
            if isinstance(a, dict) and str(a.get("file_path") or "").strip() and Path(str(a.get("file_path"))).is_file()
        ]
        if valid_bgms and out_cursor_s > 0.4:
            try:
                bgm0 = valid_bgms[0]
                bgm_path = Path(str(bgm0["file_path"]))
                bgm_in = max(0.0, float(bgm0.get("in_ms") or 0) / 1000.0)
                bgm_vol = max(0.04, min(0.65, float(bgm0.get("volume") if bgm0.get("volume") is not None else 0.16)))
                bgm_fade_out = max(0.0, out_cursor_s - 0.8)
                bgm_mp4 = work_dir / "base_bgm.mp4"
                outro_lift_t = max(0.5, out_cursor_s - 2.4)
                # Build dynamic volume expression: comic dropouts at twist + +4dB (1.58x) outro lift!
                dyn_expr = f"if(gte(t,{outro_lift_t:.2f}),1.58,1.0)"
                for d0, d1 in dropout_windows[:3]:
                    dyn_expr = f"if(between(t,{d0:.2f},{d1:.2f}),0.05,{dyn_expr})"
                log("BGM", f"Trộn nhạc nền {bgm_path.name} (vol={bgm_vol:.2f}, ducked + outro lift +4dB)...")
                bgm_fc = (
                    f"[0:a:0]aresample=48000,aformat=channel_layouts=stereo[voice];"
                    f"[1:a:0]atrim=start={bgm_in:.3f}:duration={out_cursor_s:.3f},asetpts=PTS-STARTPTS,"
                    f"aresample=48000,aformat=channel_layouts=stereo,volume={bgm_vol:.3f},"
                    f"volume='{dyn_expr}':eval=frame,"
                    f"afade=t=in:st=0:d=0.4,afade=t=out:st={bgm_fade_out:.3f}:d=0.8[bgm_raw];"
                    f"[voice]asplit=2[v_mix][v_sc];"
                    f"[bgm_raw][v_sc]sidechaincompress=threshold=0.04:ratio=4:attack=25:release=260:makeup=1[bgm_duck];"
                    f"[v_mix][bgm_duck]amix=inputs=2:duration=first:normalize=0,"
                    + ("loudnorm=I=-14:TP=-1.5:LRA=11[aout]" if _do_vc_global else "alimiter=limit=0.95:latency=1:level=0[aout]")
                )
                subprocess.run(
                    [
                        ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                        "-i", str(base_mp4), "-stream_loop", "-1", "-i", str(bgm_path),
                        "-map", "0:v:0", "-filter_complex", bgm_fc, "-map", "[aout]",
                        "-c:v", "copy", "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "224k",
                        "-movflags", "+faststart", str(bgm_mp4),
                    ],
                    check=True,
                    creationflags=_win_flags(),
                )
                base_mp4 = bgm_mp4
            except Exception as _bgm_exc:
                log("BGM", f"Bỏ qua trộn nhạc nền ({_bgm_exc})")

        # Preserve pre-SFX master for instant Dual Export (<name>_no_sfx.mp4)
        pre_sfx_mp4 = base_mp4

        # v3.7 Peak-Aligned + VO-Relative SFX Stem Mixing (now with automatic Procedural SFX fallback!)
        _sfx_mode_env = str(os.environ.get("EDITORLO_SFX_MODE", "auto")).strip().lower()
        _sfx_peak_env = str(os.environ.get("EDITORLO_SFX_PEAK_ALIGN", "1")).strip().lower() not in ("0", "false", "no")
        _sfx_list = list(tl.get("sfx_events") or [])
        if _sfx_list and _sfx_mode_env not in ("off", "none"):
            try:
                from sfx_engine import mix_plan_sfx_to_wav
                sfx_wav = work_dir / "SFX.wav"
                mix_r = mix_plan_sfx_to_wav(
                    _sfx_list,
                    total_duration_ms=int(round(out_cursor_s * 1000.0)),
                    out_wav_path=sfx_wav,
                    prefer_peak_align=_sfx_peak_env,
                    vo_med_db=-14.0,
                )
                if mix_r.get("ok") and mix_r.get("placed", 0) > 0 and sfx_wav.is_file():
                    mixed_mp4 = work_dir / "base_sfx.mp4"
                    log("SFX", f"Đang trộn {mix_r['placed']} hiệu ứng SFX canh đỉnh + cân mức theo thoại...")
                    subprocess.run(
                        [
                            ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                            "-i", str(base_mp4), "-i", str(sfx_wav),
                            "-map", "0:v:0",
                            "-filter_complex", "[0:a:0]aresample=48000[a0];[1:a:0]aresample=48000,aformat=channel_layouts=stereo[a1];[a0][a1]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.93:latency=1:level=0[amix]",
                            "-map", "[amix]",
                            "-c:v", "copy", "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "224k",
                            "-movflags", "+faststart", str(mixed_mp4),
                        ],
                        check=True,
                        creationflags=_win_flags(),
                    )
                    base_mp4 = mixed_mp4
            except Exception as _sfx_exc:
                log("SFX", f"Bỏ qua trộn SFX MP4 ({_sfx_exc})")

        # Build aligned master ASS from text_segments:
        try:
            from editorial_qc import extract_vietnamese_keywords
        except Exception:
            extract_vietnamese_keywords = None

        def _fmt_ass_time(sec: float) -> str:
            sec = max(0.0, float(sec))
            hh = int(sec // 3600)
            mm = int((sec % 3600) // 60)
            ss = int(sec % 60)
            cs = int(round((sec - int(sec)) * 100))
            if cs >= 100:
                cs = 99
            return f"{hh}:{mm:02d}:{ss:02d}.{cs:02d}"

        def _ass_escape(s: str) -> str:
            return str(s or "").replace("\\", "\\\\").replace("{", "\\{").replace("}", "\\}").replace("\n", "\\N")

        def _is_kw_token(tok: str, kws_lower: List[str]) -> bool:
            clean = re.sub(r"[^\wÀ-ỹ%+]", "", tok.lower())
            if not clean:
                return False
            return any(clean == k or (len(k) >= 3 and k in clean) for k in kws_lower)

        def _norm_tok(tok: str) -> str:
            return re.sub(r"[^\wÀ-ỹ]", "", str(tok or "").strip().lower())

        def _align_raw_words_to_clean(raw_words: Any, clean_words: List[str], start_s: float) -> List[Tuple[float, float, str]]:
            if not isinstance(raw_words, list) or not raw_words or not clean_words:
                return []
            parsed: List[Tuple[float, float, str]] = []
            for rw in raw_words:
                if isinstance(rw, (list, tuple)) and len(rw) >= 2:
                    wt0, wt1 = float(rw[0]) / 1000.0, float(rw[1]) / 1000.0
                    wtxt = str(rw[2]) if len(rw) >= 3 else ""
                elif isinstance(rw, dict):
                    wt0 = float(rw.get("start_ms") or (float(rw.get("start") or 0) * 1000.0)) / 1000.0
                    wt1 = float(rw.get("end_ms") or (float(rw.get("end") or 0) * 1000.0)) / 1000.0
                    wtxt = str(rw.get("word") or rw.get("text") or "")
                else:
                    continue
                parsed.append((max(start_s, wt0), max(wt0 + 0.06, wt1), wtxt))
            if len(parsed) == len(clean_words):
                return [(p[0], p[1], cw) for p, cw in zip(parsed, clean_words)]
            if len(parsed) > len(clean_words):
                matched: List[Tuple[float, float, str]] = []
                ri = 0
                for cw in clean_words:
                    ncw = _norm_tok(cw)
                    found = -1
                    for look in range(ri, min(len(parsed), ri + 5)):
                        if _norm_tok(parsed[look][2]) == ncw and ncw:
                            found = look
                            break
                    if found == -1:
                        return []
                    matched.append((parsed[found][0], parsed[found][1], cw))
                    ri = found + 1
                if len(matched) == len(clean_words):
                    return matched
            return []

        def _build_word_karaoke_events(
            raw_text: str,
            start_s: float,
            dur_s: float,
            explicit_kws: Any = None,
            raw_words: Any = None,
            words_per_page: int = 3,
        ) -> List[Tuple[float, float, str, str]]:
            words = [w for w in str(raw_text or "").strip().split() if w]
            if not words:
                return []
            kws = list(explicit_kws) if isinstance(explicit_kws, list) and explicit_kws else (
                extract_vietnamese_keywords(raw_text) if extract_vietnamese_keywords else []
            )
            kws_lower = [str(k).strip().lower() for k in kws if str(k).strip()]

            timed_words = _align_raw_words_to_clean(raw_words, words, start_s)
            if not timed_words:
                weights = [max(2, len(re.sub(r"[^\wÀ-ỹ]", "", w))) for w in words]
                tot_w = float(sum(weights) or 1)
                cur = start_s
                for wtxt, wt in zip(words, weights):
                    wd = max(0.09, dur_s * (wt / tot_w))
                    timed_words.append((cur, min(start_s + dur_s, cur + wd), wtxt))
                    cur += wd
                if timed_words:
                    timed_words[-1] = (timed_words[-1][0], max(timed_words[-1][0] + 0.08, start_s + dur_s), timed_words[-1][2])

            bridged: List[Tuple[float, float, str]] = []
            for idx_w, (wt0, wt1, wtxt) in enumerate(timed_words):
                if idx_w + 1 < len(timed_words):
                    nxt_t0 = timed_words[idx_w + 1][0]
                    if 0.0 <= (nxt_t0 - wt1) <= 0.15:
                        wt1 = nxt_t0
                    elif wt1 > nxt_t0:
                        wt1 = max(wt0 + 0.02, nxt_t0)
                bridged.append((wt0, wt1, wtxt))

            page_sz = words_per_page if is_2word else max(6, len(bridged))
            # Avoid lone 1-word orphan last page in 2-3 word karaoke too!
            pages: List[List[Tuple[float, float, str]]] = []
            for p_start in range(0, len(bridged), page_sz):
                pages.append(bridged[p_start : p_start + page_sz])
            if len(pages) >= 2 and len(pages[-1]) == 1 and len(pages[-2]) >= 3:
                pages[-1].insert(0, pages[-2].pop())

            events: List[Tuple[float, float, str, str]] = []
            for page in pages:
                # For multi-word sentence mode, balance into 2 lines with zero orphan word on line 2
                split_at = -1
                if not is_2word and len(page) >= 5:
                    joined = " ".join(w[2] for w in page)
                    balanced = balance_caption_2line_no_orphan(joined, max_line_chars=24 if sub_is_port else 38)
                    if "\n" in balanced:
                        split_at = len(balanced.split("\n")[0].split())
                for active_i, (wt0, wt1, _) in enumerate(page):
                    if wt1 <= wt0 + 0.01:
                        continue
                    parts: List[str] = []
                    for j, (_, _, wtxt) in enumerate(page):
                        disp = _ass_escape(wtxt.upper() if is_2word else wtxt)
                        is_kw = _is_kw_token(wtxt, kws_lower)
                        if j == active_i:
                            col = "&H000AD6FF&" if is_kw else "&H00F8BD38&"
                            tok_s = f"{{\\c{col}\\fscx106\\fscy106}}{disp}{{\\c&H00FFFFFF&\\fscx100\\fscy100}}"
                        elif is_kw:
                            tok_s = f"{{\\c&H000AD6FF&}}{disp}{{\\c&H00FFFFFF&}}"
                        else:
                            tok_s = disp
                        if split_at > 0 and j == split_at:
                            parts.append("\\N" + tok_s)
                        else:
                            parts.append((" " if parts else "") + tok_s)
                    events.append((wt0, wt1, "Caption", "".join(parts)))
            return events

        ass_entries: List[Tuple[float, float, str, str]] = []
        is_port = sub_is_port
        has_key_main = any(str(t.get("role") or t.get("archetype") or "").lower() == "key_main" for t in tsegs)
        title_safe_y = compute_safe_callout_y(base_mp4, 0.6, w, h, is_port) if (tsegs and not has_key_main) else int(h * (0.17 if is_port else 0.13))

        for ts in tsegs:
            txt = str(ts.get("text") or "").strip()
            if not txt:
                continue
            st_s = max(0.0, float(ts.get("start_ms", 0) or (float(ts.get("start", 0)) * 1000.0)) / 1000.0)
            dur_s = max(0.5, float(ts.get("duration_ms", 0) or (float(ts.get("duration", 2.0)) * 1000.0)) / 1000.0)
            if st_s >= out_cursor_s:
                continue
            dur_s = min(dur_s, max(0.3, out_cursor_s - st_s))
            role = str(ts.get("role") or ts.get("archetype") or "").lower()
            if role == "key_main":
                km_txt = balance_caption_2line_no_orphan(txt.upper(), max_line_chars=24 if is_port else 38)
                ass_entries.append((st_s, st_s + dur_s, "KeyMain", f"{{\\fad(200,200)}}{_ass_escape(km_txt)}"))
            elif role == "key_sub":
                ks_txt = balance_caption_2line_no_orphan(txt, max_line_chars=28 if is_port else 42)
                ass_entries.append((st_s, st_s + dur_s, "KeySub", f"{{\\fad(160,160)}}{_ass_escape(ks_txt)}"))
            else:
                ass_entries.extend(
                    _build_word_karaoke_events(
                        txt,
                        st_s,
                        dur_s,
                        explicit_kws=ts.get("keywords"),
                        raw_words=ts.get("words"),
                        words_per_page=3,
                    )
                )
                if role == "hook_title" and not has_key_main and st_s < 1.0 and dur_s >= 1.2:
                    card_dur = min(3.2, max(1.4, dur_s))
                    short_title = balance_caption_2line_no_orphan(" ".join(txt.split()[:7]).upper(), max_line_chars=22 if is_port else 36)
                    cx = int(w * (0.475 if is_port else 0.50))
                    y_end = title_safe_y
                    y_start = y_end + int(h * 0.03)
                    anim = f"{{\\an8\\fad(220,240)\\move({cx},{y_start},{cx},{y_end},0,260)}}"
                    ass_entries.append((st_s, min(out_cursor_s, st_s + card_dur), "TitleCard", f"{anim}{_ass_escape(short_title)}"))
                elif role in ("chapter_title", "stat_metric", "price_highlight", "cta_badge") and dur_s >= 1.1:
                    badge_txt = balance_caption_2line_no_orphan(" ".join(txt.split()[:6]), max_line_chars=24 if is_port else 36)
                    prefix = "⚡ " if role in ("stat_metric", "price_highlight") else ("▶ " if role == "cta_badge" else "▪ ")
                    ass_entries.append((st_s, min(out_cursor_s, st_s + min(2.8, dur_s)), "LowerThird", f"{{\\fad(180,220)}}{_ass_escape(prefix + badge_txt)}"))

        ass_entries.sort(key=lambda x: x[0])

        cap_indices = [i for i, e in enumerate(ass_entries) if e[2] == "Caption"]
        for ci in range(len(cap_indices) - 1):
            i0, i1 = cap_indices[ci], cap_indices[ci + 1]
            e0, e1 = ass_entries[i0], ass_entries[i1]
            if 0.0 < (e1[0] - e0[1]) <= 0.15:
                ass_entries[i0] = (e0[0], e1[0], e0[2], e0[3])

        # Hard Rule #1: Subtitles burned LAST in filter chain (bundled Be Vietnam Pro + 11% right TikTok safe zone!)
        if ass_entries and caption_style != "none":
            font_name, fonts_dir = _resolve_bundled_vi_font()
            log("PHASE", f"video-use FFmpeg · Đốt karaoke {font_name} & thẻ tiêu đề ASS ({len(ass_entries)} lớp, {w}x{h})")
            ass_path = output_mp4.with_suffix(".ass")
            cap_fs = int(round(w * 0.056)) if is_port else int(round(h * 0.054))
            km_fs = int(round(w * 0.044)) if is_port else int(round(h * 0.044))
            ks_fs = int(round(w * 0.036)) if is_port else int(round(h * 0.036))
            tc_fs = int(round(w * 0.046)) if is_port else int(round(h * 0.048))
            lt_fs = int(round(w * 0.034)) if is_port else int(round(h * 0.034))
            # 9:16 Safe Area: 8% top, 22% bottom, 6% left, 11% right (clears TikTok/Reels buttons!)
            cap_mv = int(round(h * 0.22)) if is_port else int(round(h * 0.08))
            ks_mv = int(round(h * 0.31)) if is_port else int(round(h * 0.17))
            lt_mv = int(round(h * 0.37)) if is_port else int(round(h * 0.22))
            km_mv = int(round(h * 0.085)) if is_port else int(round(h * 0.055))
            margin_l = int(round(w * 0.06)) if is_port else int(round(w * 0.05))
            margin_r = int(round(w * 0.11)) if is_port else int(round(w * 0.05))

            _c_mode = str(os.environ.get("EDITORLO_TEXT_CONTRAST") or "high_box").strip().lower()
            border_style = 3 if _c_mode == "high_box" else 1
            out_w = 14 if border_style == 3 else 4
            back_col = "&H55090B10" if border_style == 3 else "&H80000000"
            out_col = "&H55090B10" if border_style == 3 else "&H00000000"

            ass_lines = [
                "[Script Info]",
                "ScriptType: v4.00+",
                f"PlayResX: {w}",
                f"PlayResY: {h}",
                "WrapStyle: 2",
                "ScaledBorderAndShadow: yes",
                "",
                "[V4+ Styles]",
                "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
                f"Style: Caption,{font_name},{cap_fs},&H00FFFFFF,&H00F8BD38,{out_col},{back_col},-1,0,0,0,100,100,0,0,{border_style},{out_w},0,2,{margin_l},{margin_r},{cap_mv},1",
                f"Style: KeyMain,{font_name},{km_fs},&H000AD6FF,&H000000FF,&H55090B10,&H55090B10,-1,0,0,0,100,100,0,0,3,14,0,8,{margin_l},{margin_r},{km_mv},1",
                f"Style: KeySub,{font_name},{ks_fs},&H00FFD264,&H000000FF,&H660A1424,&H660A1424,-1,0,0,0,100,100,0,0,3,11,0,2,{margin_l},{margin_r},{ks_mv},1",
                f"Style: TitleCard,{font_name},{tc_fs},&H00FFFFFF,&H000AD6FF,&H35101828,&H35101828,-1,0,0,0,100,100,1,0,3,16,0,8,{margin_l},{margin_r},{km_mv},1",
                f"Style: LowerThird,{font_name},{lt_fs},&H000AD6FF,&H00FFFFFF,&H450E1624,&H450E1624,-1,0,0,0,100,100,0,0,3,12,0,2,{margin_l},{margin_r},{lt_mv},1",
                "",
                "[Events]",
                "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
            ]
            layer_map = {"Caption": 0, "KeySub": 1, "LowerThird": 1, "TitleCard": 2, "KeyMain": 3}
            for t0, t1, st_name, a_txt in ass_entries:
                layer = layer_map.get(st_name, 0)
                ass_lines.append(f"Dialogue: {layer},{_fmt_ass_time(t0)},{_fmt_ass_time(t1)},{st_name},,0,0,0,,{a_txt}")
            ass_path.write_text("\n".join(ass_lines) + "\n", encoding="utf-8")

            esc_ass = _escape_ffmpeg_sub_path(ass_path)
            ass_vf = f"ass='{esc_ass}'"
            if fonts_dir and fonts_dir.is_dir():
                esc_fd = _escape_ffmpeg_sub_path(fonts_dir)
                ass_vf = f"ass='{esc_ass}':fontsdir='{esc_fd}'"
            subprocess.run(
                [
                    ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                    "-i", str(base_mp4),
                    "-vf", ass_vf,
                    "-c:v", "libx264", "-crf", "18", "-preset", "veryfast",
                    "-c:a", "copy", "-movflags", "+faststart",
                    str(output_mp4),
                ],
                check=True,
                creationflags=_win_flags(),
            )
        else:
            shutil.copy2(base_mp4, output_mp4)

        # v3.7 Dual Export: instant lossless <name>_no_sfx.mp4 via -c copy muxing pre-SFX audio!
        if _dual_no_sfx:
            no_sfx_mp4 = output_mp4.with_name(f"{output_mp4.stem}_no_sfx{output_mp4.suffix}")
            try:
                subprocess.run(
                    [
                        ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                        "-i", str(output_mp4), "-i", str(pre_sfx_mp4),
                        "-map", "0:v:0", "-map", "1:a:0",
                        "-c", "copy", "-movflags", "+faststart",
                        str(no_sfx_mp4),
                    ],
                    check=True,
                    creationflags=_win_flags(),
                )
                log("OK", f"Đã xuất kèm bản không SFX: {no_sfx_mp4}")
            except Exception as _ds_exc:
                log("WARN", f"Không thể xuất bản không SFX ({_ds_exc})")

        write_project_md(
            output_mp4.parent / "project.md",
            plan,
            output_mp4=output_mp4,
            grade_mode=grade_mode,
            caption_style=caption_style,
        )
        log("OK", f"Đã xuất MP4 hoàn chỉnh: {output_mp4}")
        return output_mp4
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


def export_hook_gif(
    source_mp4: Path,
    out_gif: Path,
    start_s: float = 0.0,
    duration_s: float = 3.8,
    max_bytes: int = 1_950_000,
    width: int = 420,
    fps: int = 12,
) -> Dict[str, Any]:
    """
    Export a crisp, lightweight animated GIF (<2MB) from the Hook of a rendered MP4 or clip
    using FFmpeg 2-pass palettegen/paletteuse (Slack/Zalo/GitHub optimized).
    """
    src = Path(source_mp4)
    if not src.is_file():
        return {"ok": False, "error": f"Không tìm thấy video nguồn: {src}"}
    out = Path(out_gif)
    out.parent.mkdir(parents=True, exist_ok=True)
    ffmpeg = find_ffmpeg()
    work_dir = Path(tempfile.mkdtemp(prefix="editorlo_gif_"))
    try:
        presets = [
            (width, fps, 256),
            (min(360, width), min(10, fps), 160),
            (300, 9, 96),
        ]
        last_sz = 0
        used_cfg = presets[0]
        for w_px, f_rate, max_col in presets:
            pal = work_dir / f"pal_{w_px}.png"
            vf_pal = f"fps={f_rate},scale={w_px}:-1:flags=lanczos,palettegen=max_colors={max_col}:stats_mode=diff"
            vf_use = f"fps={f_rate},scale={w_px}:-1:flags=lanczos[x];[x][1:v]paletteuse=dither=bayer:bayer_scale=5:diff_mode=rectangle"
            subprocess.run(
                [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-ss", f"{max(0.0, start_s):.3f}", "-t", f"{max(1.0, min(6.0, duration_s)):.3f}", "-i", str(src), "-vf", vf_pal, str(pal)],
                check=True,
                creationflags=_win_flags(),
            )
            subprocess.run(
                [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-ss", f"{max(0.0, start_s):.3f}", "-t", f"{max(1.0, min(6.0, duration_s)):.3f}", "-i", str(src), "-i", str(pal), "-lavfi", vf_use, str(out)],
                check=True,
                creationflags=_win_flags(),
            )
            last_sz = out.stat().st_size if out.is_file() else 0
            used_cfg = (w_px, f_rate, max_col)
            if 0 < last_sz <= max_bytes:
                break
        return {
            "ok": out.is_file() and last_sz > 0,
            "output_path": str(out),
            "size_kb": round(last_sz / 1024.0, 1),
            "width": used_cfg[0],
            "fps": used_cfg[1],
            "under_2mb": last_sz <= max_bytes,
        }
    except Exception as exc:
        return {"ok": False, "error": f"Lỗi xuất GIF Hook: {exc}"}
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="Editor Lo v3.7 Direct MP4 & Hook GIF Renderer")
    parser.add_argument("--plan", required=True, help="Path to CAedit director_plan_*.json")
    parser.add_argument("--out", required=True, help="Output final.mp4 path")
    parser.add_argument("--grade", default="auto", choices=["auto", "salon_glow", "subtle", "neutral_punch", "warm_cinematic", "ref_match", "none"])
    parser.add_argument("--captions", default="2word_auto", choices=["2word_auto", "2word_upper", "2word_169", "2word_916", "clean_sentence", "clean_169", "clean_916", "none"])
    parser.add_argument("--fps", type=int, default=30)
    parser.add_argument("--voice-clean", action="store_true", help="Highpass 80Hz + compression + YouTube -14 LUFS")
    parser.add_argument("--dual-no-sfx", action="store_true", help="Also output <stem>_no_sfx.mp4 via fast -c copy")
    parser.add_argument("--layout-mode", default="", choices=["", "fullscreen", "split_916"])
    parser.add_argument("--skin-smooth", action="store_true", help="Apply subtle skin-preserving smoothing on A-Roll")
    parser.add_argument("--custom-grade-vf", default="", help="Custom FFmpeg eq+colorbalance filter for ref_match")
    parser.add_argument("--gif-out", default="", help="Optional output path for <2MB Hook GIF")
    args = parser.parse_args()

    out_mp4 = render_plan_to_mp4(
        Path(args.plan),
        Path(args.out),
        grade_mode=args.grade,
        caption_style=args.captions,
        fps=args.fps,
        voice_clean=True if args.voice_clean else None,
        dual_no_sfx=True if args.dual_no_sfx else None,
        layout_mode=args.layout_mode or None,
        skin_smooth=True if args.skin_smooth else None,
        custom_grade_vf=args.custom_grade_vf,
    )
    if args.gif_out:
        res = export_hook_gif(out_mp4, Path(args.gif_out))
        log("GIF", f"Hook GIF -> {res}")


if __name__ == "__main__":
    main()
