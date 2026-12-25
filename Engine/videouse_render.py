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
        f"# {plan.get('project_name', 'EditorLo_Project')} — Session Memory (Editor Lỏ v2.0)",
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


def render_plan_to_mp4(
    plan_path: Path,
    output_mp4: Path,
    grade_mode: str = "auto",
    caption_style: str = "2word_upper",
    fps: int = 30,
    voice_clean: Optional[bool] = None,
) -> Path:
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    tl = plan.get("timeline") or {}
    vsegs = tl.get("video_segments") or []
    tsegs = tl.get("text_segments") or []

    arolls = [v for v in vsegs if (v.get("track") or "a_roll") == "a_roll"]
    if not arolls:
        arolls = list(vsegs)
    if not arolls:
        raise RuntimeError("Kịch bản JSON không có video_segments nào để xuất MP4.")

    aspect = str(plan.get("project_aspect_ratio") or "9:16").strip()
    if aspect == "16:9":
        w, h, margin_v, sub_size = 1920, 1080, 34, 17
    elif aspect == "1:1":
        w, h, margin_v, sub_size = 1080, 1080, 48, 17
    else:
        # Platform safe-zone rule: MarginV=90 clears bottom ~30% TikTok/Reels/Shorts UI
        w, h, margin_v, sub_size = 1080, 1920, 90, 18

    # Explicit 16:9 or 9:16 subtitle override chosen by user
    is_2word = caption_style in ("2word_upper", "2word_auto", "2word_169", "2word_916")
    if caption_style in ("2word_169", "clean_169"):
        margin_v, sub_size = 34, 17
    elif caption_style in ("2word_916", "clean_916"):
        margin_v, sub_size = 90, 18

    ffmpeg = find_ffmpeg()
    output_mp4.parent.mkdir(parents=True, exist_ok=True)
    work_dir = Path(tempfile.mkdtemp(prefix="editorlo_vrender_"))
    segs_dir = work_dir / "segs"
    segs_dir.mkdir(parents=True, exist_ok=True)

    try:
        concat_lines: List[str] = []
        valid_segments: List[Dict[str, Any]] = []
        out_cursor_s = 0.0

        log("PHASE", "video-use FFmpeg · Cắt từng đoạn + Cân màu + 30ms Audio Fade")
        total = len(arolls)

        for idx, seg in enumerate(arolls, 1):
            src = Path(str(seg.get("file_path") or ""))
            if not src.is_file():
                log("WARN", f"Bỏ qua segment #{idx} (không thấy file: {src})")
                continue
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
            speed = max(0.25, min(4.0, float(seg.get("speed") or 1.0)))

            log("PROGRESS", f"{idx}/{total} Đoạn {idx}/{total}: {src.name} ({in_s:.1f}s..{out_s:.1f}s)")

            # Resolve video-use color grade filter
            grade_vf = ""
            if grade_mode == "auto":
                try:
                    grade_vf, _stats = auto_grade_for_clip(src, start=in_s, duration=min(dur_s, 15.0))
                except Exception:
                    grade_vf = "eq=contrast=1.03:saturation=0.98"
            elif grade_mode and grade_mode != "none":
                try:
                    grade_vf = get_preset(grade_mode)
                except Exception:
                    grade_vf = ""

            # Scale & pad cleanly to uniform output resolution & SAR so lossless -c copy concat NEVER breaks
            vf_parts = [
                f"scale={w}:{h}:force_original_aspect_ratio=decrease",
                f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:black",
                "setsar=1",
                f"fps={fps}",
            ]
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
            vf_parts.append("format=yuv420p")
            vf_chain = ",".join(vf_parts)

            eff_dur = dur_s / speed
            fade_d = min(0.03, eff_dur / 3.0)
            fade_out_st = max(0.0, eff_dur - fade_d)
            has_audio = _probe_has_audio(src) and not bool(seg.get("mute", False))

            seg_out = segs_dir / f"seg_{idx:04d}.mp4"
            cmd = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-ss", f"{in_s:.3f}", "-i", str(src), "-t", f"{dur_s:.3f}"]

            if has_audio:
                vol = float(seg.get("volume", 1.0))
                af_parts = [f"volume={vol:.3f}"]
                _do_vc = (
                    bool(voice_clean)
                    if voice_clean is not None
                    else (str(os.environ.get("EDITORLO_VOICE_CLEAN", "0")).strip().lower() in ("1", "true", "yes"))
                )
                # Auto-fix stereo L/R mic imbalance if detected (or when Voice Clean is ON)
                if _do_vc or str(seg.get("track") or "a_roll") == "a_roll":
                    try:
                        from editorial_judge import detect_lr_channel_mismatch
                        lr_chk = detect_lr_channel_mismatch(str(src), probe_sec=18.0)
                        if lr_chk.get("fix_filter"):
                            af_parts.insert(0, str(lr_chk["fix_filter"]))
                            log("Audio L/R", f"{src.name}: {lr_chk.get('note')}")
                    except Exception:
                        pass
                if _do_vc:
                    af_parts.extend([
                        "highpass=f=80",
                        "afftdn=nf=-25:tn=1",
                        "equalizer=f=180:t=q:w=1.2:g=1.5",
                        "equalizer=f=3200:t=q:w=1.4:g=2.0",
                        "acompressor=threshold=-20dB:ratio=2.5:attack=10:release=120:makeup=1",
                        "loudnorm=I=-14:TP=-1.5:LRA=11",
                    ])
                if speed != 1.0 and 0.5 <= speed <= 2.0:
                    af_parts.append(f"atempo={speed:.4f}")
                # video-use Hard Rule #3: 30ms audio fades at every cut boundary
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
                # Generate clean silent 48kHz stereo track so concat audio streams match identically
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

        # Hard Rule #2: Lossless -c copy concat into base.mp4
        log("PHASE", "video-use FFmpeg · Ghép lossless (-c copy)")
        list_file = segs_dir / "concat_list.txt"
        list_file.write_text("\n".join(concat_lines) + "\n", encoding="utf-8")
        base_mp4 = work_dir / "base.mp4"
        subprocess.run(
            [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(list_file), "-c", "copy", str(base_mp4)],
            check=True,
            creationflags=_win_flags(),
        )

        # v2.9 Peak-Aligned Smart SFX Stem Mixing (only activates if user has Personal SFX or SFX_Packs & SFX != off)
        _sfx_mode_env = str(os.environ.get("EDITORLO_SFX_MODE", "auto")).strip().lower()
        _sfx_peak_env = str(os.environ.get("EDITORLO_SFX_PEAK_ALIGN", "1")).strip().lower() not in ("0", "false", "no")
        _sfx_list = list(tl.get("sfx_events") or [])
        if _sfx_list and _sfx_mode_env != "off":
            try:
                from sfx_engine import mix_plan_sfx_to_wav
                sfx_wav = work_dir / "SFX.wav"
                mix_r = mix_plan_sfx_to_wav(
                    _sfx_list,
                    total_duration_ms=int(round(out_cursor_s * 1000.0)),
                    out_wav_path=sfx_wav,
                    prefer_peak_align=_sfx_peak_env,
                )
                if mix_r.get("ok") and mix_r.get("placed", 0) > 0 and sfx_wav.is_file():
                    mixed_mp4 = work_dir / "base_sfx.mp4"
                    log("SFX", f"Đang trộn {mix_r['placed']} hiệu ứng SFX canh đỉnh sóng âm (soft limiter)...")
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

        # Build aligned master ASS from text_segments (non-overlapping KeyMain top / KeySub mid / Caption bottom + Keyword Highlight)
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

        def _apply_kw_highlight_ass(raw_text: str, explicit_kws: Any = None) -> str:
            esc = _ass_escape(raw_text)
            kws = list(explicit_kws) if isinstance(explicit_kws, list) and explicit_kws else (
                extract_vietnamese_keywords(raw_text) if extract_vietnamese_keywords else []
            )
            res = esc
            for kw in kws[:2]:
                k = str(kw or "").strip()
                if not k:
                    continue
                res = re.sub(
                    rf"(?i)\b({re.escape(k)})\b",
                    r"{\\c&H000AD6FF&}\1{\\c&H00FFFFFF&}",
                    res,
                    count=1,
                )
            return res

        # Each entry: (start_s, end_s, style_name, ass_text)
        ass_entries: List[Tuple[float, float, str, str]] = []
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
                ass_entries.append((st_s, st_s + dur_s, "KeyMain", _ass_escape(txt.upper())))
            elif role == "key_sub":
                ass_entries.append((st_s, st_s + dur_s, "KeySub", _ass_escape(txt)))
            elif is_2word:
                for t0, t1, ck in _chunk_2word_upper(txt, st_s, dur_s):
                    ass_entries.append((t0, t1, "Caption", _apply_kw_highlight_ass(ck, ts.get("keywords"))))
            else:
                ass_entries.append((st_s, st_s + dur_s, "Caption", _apply_kw_highlight_ass(txt, ts.get("keywords"))))

        ass_entries.sort(key=lambda x: x[0])

        # Hard Rule #1: Subtitles burned LAST in filter chain (with exact pixel PlayResX/PlayResY -> ZERO overlap!)
        if ass_entries and caption_style != "none":
            log("PHASE", f"video-use FFmpeg · Đốt phụ đề ASS chuẩn vị trí ({len(ass_entries)} dòng, {w}x{h})")
            ass_path = output_mp4.with_suffix(".ass")
            is_port = h > w
            cap_fs = int(round(w * 0.056)) if is_port else int(round(h * 0.060))
            km_fs = int(round(w * 0.044)) if is_port else int(round(h * 0.046))
            ks_fs = int(round(w * 0.036)) if is_port else int(round(h * 0.038))
            cap_mv = int(round(h * 0.19)) if is_port else int(round(h * 0.08))
            ks_mv = int(round(h * 0.30)) if is_port else int(round(h * 0.17))
            km_mv = int(round(h * 0.095)) if is_port else int(round(h * 0.06))
            side_m = int(round(w * 0.07))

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
                f"Style: Caption,DejaVu Sans,{cap_fs},&H00FFFFFF,&H000000FF,{out_col},{back_col},-1,0,0,0,100,100,0,0,{border_style},{out_w},0,2,{side_m},{side_m},{cap_mv},1",
                f"Style: KeyMain,DejaVu Sans,{km_fs},&H000AD6FF,&H000000FF,&H55090B10,&H55090B10,-1,0,0,0,100,100,0,0,3,14,0,8,{side_m},{side_m},{km_mv},1",
                f"Style: KeySub,DejaVu Sans,{ks_fs},&H00FFD264,&H000000FF,&H660A1424,&H660A1424,-1,0,0,0,100,100,0,0,3,11,0,2,{side_m},{side_m},{ks_mv},1",
                "",
                "[Events]",
                "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
            ]
            for t0, t1, st_name, a_txt in ass_entries:
                layer = 2 if st_name == "KeyMain" else (1 if st_name == "KeySub" else 0)
                ass_lines.append(f"Dialogue: {layer},{_fmt_ass_time(t0)},{_fmt_ass_time(t1)},{st_name},,0,0,0,,{a_txt}")
            ass_path.write_text("\n".join(ass_lines) + "\n", encoding="utf-8")

            esc_ass = _escape_ffmpeg_sub_path(ass_path)
            subprocess.run(
                [
                    ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                    "-i", str(base_mp4),
                    "-vf", f"ass='{esc_ass}'",
                    "-c:v", "libx264", "-crf", "18", "-preset", "veryfast",
                    "-c:a", "copy", "-movflags", "+faststart",
                    str(output_mp4),
                ],
                check=True,
                creationflags=_win_flags(),
            )
        else:
            shutil.copy2(base_mp4, output_mp4)

        # Write persistent session memory project.md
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


def main() -> None:
    parser = argparse.ArgumentParser(description="Editor Lo v2.0 Direct MP4 Renderer (video-use 6 Hard Rules)")
    parser.add_argument("--plan", required=True, help="Path to CAedit director_plan_*.json")
    parser.add_argument("--out", required=True, help="Output final.mp4 path")
    parser.add_argument("--grade", default="auto", choices=["auto", "salon_glow", "subtle", "neutral_punch", "warm_cinematic", "none"])
    parser.add_argument("--captions", default="2word_auto", choices=["2word_auto", "2word_upper", "2word_169", "2word_916", "clean_sentence", "clean_169", "clean_916", "none"])
    parser.add_argument("--fps", type=int, default=30)
    parser.add_argument("--voice-clean", action="store_true", help="Highpass 80Hz + compression + YouTube -14 LUFS")
    args = parser.parse_args()

    render_plan_to_mp4(
        Path(args.plan),
        Path(args.out),
        grade_mode=args.grade,
        caption_style=args.captions,
        fps=args.fps,
        voice_clean=True if args.voice_clean else None,
    )


if __name__ == "__main__":
    main()
