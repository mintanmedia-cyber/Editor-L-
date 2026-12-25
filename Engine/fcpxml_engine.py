#!/usr/bin/env python3
"""
fcpxml_engine.py - Native Final Cut Pro (FCPXML v1.10) Magnetic Timeline Engine for Editor Lo v2.8 FCP Edition.

Features:
  - 100% frame-aligned rational timestamps (`{frames}/{fps}s` or `0s`) -> ZERO frame-boundary errors in Final Cut Pro 10.6 - 11.x!
  - Native Magnetic Timeline structure:
      * Primary Storyline (<spine>): A-Roll clips with dialogue role, volume/mute, scale/transform, speed <timeMap>
      * Safe <transition> (Cross Dissolve) inserted ONLY when both adjacent clips have sufficient media handles
      * Connected B-Roll (lane="1") accurately anchored in parent clip's local start coordinate (`parent_start + delta_tl`)
      * Connected Titles / Subtitles (lane="2") using built-in Apple Basic Title.moti with Vietnamese font & anti-sink stroke/shadow
      * Connected BGM (lane="-1", role="music") & Audio/SFX (lane="-2", role="effects") with dB volume mapping
      * Timeline <marker> pins for Chapters & editorial cues
  - Automatic `.origin.fcpxml` snapshot saving for clip-by-clip Post-Mortem Learning from edited FCPXML exports!
"""

from __future__ import annotations

import argparse
import collections
import json
import math
import os
import re
import shutil
import statistics
import subprocess
import sys
import urllib.parse
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from xml.sax.saxutils import escape as xml_escape

_ENGINE_DIR = Path(__file__).resolve().parent
if str(_ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(_ENGINE_DIR))


def log(tag: str, msg: str) -> None:
    print(f"[{tag}] {msg}", flush=True)


def get_fcp_projects_root() -> Path:
    env_dir = os.environ.get("EDITORLO_FCP_PROJECTS_DIR", "").strip()
    if env_dir:
        return Path(env_dir).expanduser()
    return Path.home() / "Movies" / "EditorLo_FCP_Projects"


def _find_tool(name: str) -> Optional[str]:
    inst_env = os.environ.get("EDITORLO_INSTALL_ROOT", "").strip()
    cands = [_ENGINE_DIR.parent / "bin" / name]
    if inst_env:
        cands.insert(0, Path(inst_env) / "bin" / name)
    cands.extend([Path("/opt/homebrew/bin") / name, Path("/usr/local/bin") / name])
    for c in cands:
        if c.is_file():
            return str(c)
    return shutil.which(name)


def _probe_media_info(media_path: Path) -> Dict[str, Any]:
    """Probe duration_ms, fps, width, height, has_video, has_audio, audio_channels, audio_rate via ffprobe."""
    ext = media_path.suffix.lower()
    is_audio_ext = ext in {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg", ".aiff"}
    fallback = {
        "duration_ms": 10000,
        "fps": 30,
        "width": 0 if is_audio_ext else 1920,
        "height": 0 if is_audio_ext else 1080,
        "has_video": not is_audio_ext,
        "has_audio": True,
        "audio_channels": 2,
        "audio_rate": 48000,
    }
    if not media_path.is_file():
        return fallback
    ffprobe = _find_tool("ffprobe")
    if not ffprobe:
        return fallback
    try:
        out = subprocess.check_output(
            [
                ffprobe, "-v", "error", "-print_format", "json",
                "-show_format", "-show_streams", str(media_path),
            ],
            text=True,
            stderr=subprocess.DEVNULL,
            timeout=12,
        )
        data = json.loads(out)
        fmt = data.get("format") or {}
        dur_s = float(fmt.get("duration") or 0.0)
        streams = data.get("streams") or []
        v_st = next((s for s in streams if s.get("codec_type") == "video" and s.get("codec_name") != "mjpeg"), None)
        a_st = next((s for s in streams if s.get("codec_type") == "audio"), None)
        fps_val = 30
        if v_st:
            r_rate = str(v_st.get("avg_frame_rate") or v_st.get("r_frame_rate") or "30/1")
            if "/" in r_rate:
                n_s, d_s = r_rate.split("/", 1)
                if float(d_s) > 0:
                    fps_val = max(24, min(60, int(round(float(n_s) / float(d_s)))))
        return {
            "duration_ms": max(500, int(round(dur_s * 1000.0))) if dur_s > 0 else fallback["duration_ms"],
            "fps": fps_val,
            "width": int(v_st.get("width") or 1920) if v_st else 0,
            "height": int(v_st.get("height") or 1080) if v_st else 0,
            "has_video": v_st is not None,
            "has_audio": a_st is not None,
            "audio_channels": max(1, int(a_st.get("channels") or 2)) if a_st else 0,
            "audio_rate": int(a_st.get("sample_rate") or 48000) if a_st else 48000,
        }
    except Exception:
        return fallback


def _ms_to_frames(ms: int, fps: int) -> int:
    return max(0, int(round((float(ms) / 1000.0) * float(fps))))


def _fmt_rat(frames: int, fps: int) -> str:
    f = int(frames)
    if f == 0:
        return "0s"
    return f"{f}/{int(fps)}s"


def _parse_rat_to_ms(rat_str: str) -> int:
    s = str(rat_str or "0s").strip().rstrip("s")
    if not s:
        return 0
    try:
        if "/" in s:
            n_s, d_s = s.split("/", 1)
            return int(round((float(n_s) / max(1e-9, float(d_s))) * 1000.0))
        return int(round(float(s) * 1000.0))
    except Exception:
        return 0


def _to_file_url(fp: Path) -> str:
    norm = str(fp.resolve() if fp.exists() else fp).replace("\\", "/")
    if not norm.startswith("/"):
        norm = "/" + norm
    return "file://" + urllib.parse.quote(norm, safe="/:@")


def _vol_to_db(vol: float, muted: bool = False) -> str:
    if muted or vol <= 0.001:
        return "-96dB"
    db = 20.0 * math.log10(max(0.001, float(vol)))
    db = max(-96.0, min(12.0, db))
    return f"{db:.1f}dB"


def _resolve_fcp_font(font_override: str, archetype: str) -> Tuple[str, str]:
    fo = str(font_override or "auto").strip()
    if fo and fo.lower() != "auto":
        # Clean font family name for macOS CoreText / Final Cut Pro
        clean = re.sub(r"\.(ttf|otf)$", "", fo, flags=re.IGNORECASE).strip()
        if "oswald" in clean.lower():
            return ("Oswald", "Bold")
        if "panton" in clean.lower():
            return ("iCiel Panton", "Black" if "black" in clean.lower() else "Bold")
        return (clean, "Bold")
    if archetype in ("hook_title", "chapter_title", "price_highlight", "compare_label", "stat_metric"):
        return ("Oswald", "Bold")
    return ("Helvetica Neue", "Bold")


def _format_name_for(w: int, h: int, fps: int) -> str:
    if w == 1920 and h == 1080 and fps in (24, 25, 30, 50, 60):
        return f"FFVideoFormat1080p{fps}"
    if w == 3840 and h == 2160 and fps in (24, 25, 30, 50, 60):
        return f"FFVideoFormat3840x2160p{fps}"
    return "FFVideoFormatRateUndefined"


def build_fcpxml_project(
    plan: Dict[str, Any],
    output_root: Path,
    fps_override: Optional[int] = None,
    font_override: str = "auto",
    text_contrast: str = "high_box",
    save_snapshot: bool = True,
) -> Dict[str, Any]:
    """Compile an Editor Lo Director JSON plan into a valid Apple FCPXML v1.10 bundle."""
    tl = plan.get("timeline") or {}
    vsegs = list(tl.get("video_segments") or [])
    asegs = list(tl.get("audio_segments") or [])
    tsegs = list(tl.get("text_segments") or [])
    try:
        from vad_and_scenes import expand_karaoke_text_segments
        tsegs = expand_karaoke_text_segments(tsegs)
    except Exception:
        pass
    sfxs = list(tl.get("sfx_events") or [])

    arolls = [dict(v) for v in vsegs if (v.get("track") or "a_roll") == "a_roll"]
    brolls = [dict(v) for v in vsegs if v.get("track") == "b_roll"]
    if not arolls and brolls:
        # Promote B-Roll to Primary Storyline if plan has no A-Roll (e.g. silent recap/food)
        arolls = brolls
        brolls = []
    if not arolls:
        raise ValueError("Kịch bản JSON không có đoạn video nào để xuất sang Final Cut Pro.")

    aspect = str(plan.get("project_aspect_ratio") or "9:16").strip()
    if aspect == "16:9":
        seq_w, seq_h = 1920, 1080
    elif aspect == "1:1":
        seq_w, seq_h = 1080, 1080
    else:
        seq_w, seq_h = 1080, 1920

    raw_proj = str(plan.get("project_name") or "EditorLo_FCP_Project").strip()
    safe_proj = re.sub(r'[:&/\\*?"<>|]+', "_", raw_proj)
    safe_proj = re.sub(r"\s+", "_", safe_proj).strip("_") or "EditorLo_FCP_Project"

    # Collect unique media files and probe metadata
    asset_infos: Dict[str, Dict[str, Any]] = {}
    max_used_out_ms: Dict[str, int] = {}

    def _register_file(fp_str: str, out_ms: int) -> Optional[str]:
        s = str(fp_str or "").strip()
        if not s:
            return None
        p = Path(s)
        key = str(p.resolve() if p.exists() else p)
        if key not in asset_infos:
            info = _probe_media_info(p)
            info["path"] = p
            info["key"] = key
            asset_infos[key] = info
        max_used_out_ms[key] = max(max_used_out_ms.get(key, 0), int(out_ms or 0))
        return key

    for seg in arolls + brolls:
        _register_file(seg.get("file_path", ""), int(seg.get("out_ms") or 3000))
    for aseg in asegs:
        _register_file(aseg.get("file_path", ""), int(aseg.get("out_ms") or 5000))

    # v2.9 Resolve real Peak-Aligned WAV SFX from Personal SFX Library / external SFX_Packs BEFORE building <resources>!
    _sfx_mode_env = str(os.environ.get("EDITORLO_SFX_MODE", "auto")).strip().lower()
    _sfx_peak_env = str(os.environ.get("EDITORLO_SFX_PEAK_ALIGN", "1")).strip().lower() not in ("0", "false", "no")
    resolved_sfx_cues: List[Tuple[Dict[str, Any], Optional[Dict[str, Any]]]] = []
    if sfxs and _sfx_mode_env != "off":
        _used_sfx: Dict[str, int] = {}
        try:
            import sfx_engine as _sfx_eng
        except Exception:
            _sfx_eng = None
        for sx in sfxs:
            res_sx: Optional[Dict[str, Any]] = None
            if _sfx_eng is not None:
                try:
                    res_sx = _sfx_eng.resolve_sfx_for_event(
                        sx,
                        used_counts=_used_sfx,
                        timeline_duration_ms=600000,
                        prefer_peak_align=_sfx_peak_env,
                    )
                except Exception:
                    res_sx = None
            if res_sx and Path(res_sx["file_path"]).is_file():
                _register_file(res_sx["file_path"], int(res_sx.get("trim_in_ms", 0)) + int(res_sx.get("duration_ms", 1000)))
            resolved_sfx_cues.append((sx, res_sx))

    # Choose sequence FPS cleanly (default 30fps, or 25fps if primary A-Roll is 25fps/50fps!)
    if fps_override and fps_override in (24, 25, 30, 50, 60):
        fps = int(fps_override)
    else:
        first_key = next(iter(asset_infos.keys()), "")
        src_fps = int(asset_infos[first_key]["fps"]) if first_key else 30
        fps = 25 if src_fps in (25, 50) else (24 if src_fps == 24 else 30)

    # Assign resource IDs: r1=seq format, r2=Basic Title, r3=Cross Dissolve, r10+=assets
    asset_id_map: Dict[str, str] = {}
    asset_dur_frames_map: Dict[str, int] = {}
    res_lines: List[str] = [
        f'    <format id="r1" name="{_format_name_for(seq_w, seq_h, fps)}" frameDuration="1/{fps}s" width="{seq_w}" height="{seq_h}" colorSpace="1-1-1 (Rec. 709)"/>',
        '    <effect id="r2" name="Basic Title" uid=".../Titles.localized/Bumper:Opener.localized/Basic Title.localized/Basic Title.moti"/>',
        '    <effect id="r3" name="Cross Dissolve" uid="FxPlug:4731E73A-8DAC-4113-9A30-AE85B1761265"/>',
    ]

    rid_num = 10
    for key, info in asset_infos.items():
        rid = f"r{rid_num}"
        rid_num += 1
        asset_id_map[key] = rid
        probed_f = _ms_to_frames(int(info["duration_ms"]), fps)
        used_f = _ms_to_frames(int(max_used_out_ms.get(key, 0)), fps)
        asset_f = max(probed_f, used_f + fps, fps)  # always >= max used out + 1s buffer!
        asset_dur_frames_map[key] = asset_f
        p: Path = info["path"]
        nm = xml_escape(p.name or rid)
        src_url = xml_escape(_to_file_url(p))
        attrs = [
            f'id="{rid}"',
            f'name="{nm}"',
            'start="0s"',
            f'duration="{_fmt_rat(asset_f, fps)}"',
        ]
        if info["has_video"]:
            attrs.append('hasVideo="1"')
        else:
            attrs.append('hasVideo="0"')
        if info["has_audio"]:
            attrs.append('hasAudio="1"')
            attrs.append('audioSources="1"')
            attrs.append(f'audioChannels="{max(1, int(info["audio_channels"] or 2))}"')
            attrs.append(f'audioRate="{int(info["audio_rate"] or 48000)}"')
        res_lines.append(
            f'    <asset {" ".join(attrs)}>\n'
            f'      <media-rep kind="original-media" src="{src_url}"/>\n'
            f'    </asset>'
        )

    # Build Primary Storyline layout (frame-exact!)
    spine_clips: List[Dict[str, Any]] = []
    cur_tl_f = 0
    for idx, seg in enumerate(arolls):
        fp = Path(str(seg.get("file_path") or "").strip())
        key = str(fp.resolve() if fp.exists() else fp)
        rid = asset_id_map.get(key)
        if not rid:
            continue
        in_f = _ms_to_frames(int(seg.get("in_ms") or 0), fps)
        out_f = _ms_to_frames(int(seg.get("out_ms") or 3000), fps)
        src_dur_f = max(1, out_f - in_f)
        speed = max(0.25, min(4.0, float(seg.get("speed") or 1.0)))
        eff_dur_f = max(1, int(round(src_dur_f / speed)))
        spine_clips.append({
            "index": idx,
            "rid": rid,
            "key": key,
            "name": fp.name or f"clip_{idx+1}",
            "tl_offset_f": cur_tl_f,
            "tl_end_f": cur_tl_f + eff_dur_f,
            "src_start_f": in_f,
            "src_dur_f": src_dur_f,
            "eff_dur_f": eff_dur_f,
            "speed": speed,
            "scale": float(seg.get("scale") or 1.0),
            "mute": bool(seg.get("mute", False)),
            "volume": float(seg.get("volume", 1.0)),
            "transition": seg.get("transition"),
            "has_audio": bool(asset_infos[key]["has_audio"]),
            "children": [],
            "markers": [],
        })
        cur_tl_f += eff_dur_f

    total_seq_f = max(1, cur_tl_f)

    def _find_host_clip(tl_f: int) -> Dict[str, Any]:
        for sc in spine_clips:
            if sc["tl_offset_f"] <= tl_f < sc["tl_end_f"]:
                return sc
        return spine_clips[-1]

    def _local_offset_f(host: Dict[str, Any], target_tl_f: int) -> int:
        # FCPXML Golden Rule: connected child offset is relative to host clip's local `start`!
        clamped = max(host["tl_offset_f"], min(host["tl_end_f"] - 1, target_tl_f))
        return host["src_start_f"] + (clamped - host["tl_offset_f"])

    # Attach Connected B-Roll (lane="1")
    broll_attached = 0
    for b_idx, bseg in enumerate(brolls):
        fp = Path(str(bseg.get("file_path") or "").strip())
        key = str(fp.resolve() if fp.exists() else fp)
        rid = asset_id_map.get(key)
        if not rid:
            continue
        b_tl_f = _ms_to_frames(int(bseg.get("timeline_start_ms") or 0), fps)
        if b_tl_f >= total_seq_f:
            continue
        in_f = _ms_to_frames(int(bseg.get("in_ms") or 0), fps)
        out_f = _ms_to_frames(int(bseg.get("out_ms") or 3000), fps)
        src_dur_f = max(1, out_f - in_f)
        speed = max(0.25, min(4.0, float(bseg.get("speed") or 1.0)))
        eff_dur_f = max(1, min(total_seq_f - b_tl_f, int(round(src_dur_f / speed))))
        host = _find_host_clip(b_tl_f)
        loc_off = _local_offset_f(host, b_tl_f)

        scale_v = float(bseg.get("scale") or 1.0)
        b_mute = bool(bseg.get("mute", True))
        b_vol = float(bseg.get("volume", 0.0 if b_mute else 1.0))
        sub_nodes: List[str] = []
        if abs(scale_v - 1.0) > 0.01:
            sub_nodes.append(f'            <adjust-transform scale="{scale_v:.3f} {scale_v:.3f}"/>')
        if asset_infos[key]["has_audio"]:
            sub_nodes.append(f'            <adjust-volume amount="{_vol_to_db(b_vol, muted=b_mute)}"/>')
        if abs(speed - 1.0) > 0.01:
            sub_nodes.append(
                '            <timeMap>\n'
                '              <timept time="0s" value="0s" interp="linear"/>\n'
                f'              <timept time="{_fmt_rat(eff_dur_f, fps)}" value="{_fmt_rat(src_dur_f, fps)}" interp="linear"/>\n'
                '            </timeMap>'
            )
        inner = ("\n" + "\n".join(sub_nodes) + "\n          ") if sub_nodes else ""
        host["children"].append(
            f'          <asset-clip ref="{rid}" lane="1" offset="{_fmt_rat(loc_off, fps)}" '
            f'name="{xml_escape(fp.name or f"broll_{b_idx+1}")}" '
            f'start="{_fmt_rat(in_f, fps)}" duration="{_fmt_rat(eff_dur_f, fps)}" '
            f'audioRole="effects">{inner}</asset-clip>'
        )
        broll_attached += 1

    # Attach Connected Titles / Subtitles (lane="2") using Apple Basic Title.moti
    title_attached = 0
    ts_counter = 1
    for tseg in tsegs:
        txt = " ".join(str(tseg.get("text") or "").split()).strip()
        if not txt:
            continue
        t_tl_f = _ms_to_frames(int(tseg.get("start_ms") or tseg.get("timeline_start_ms") or 0), fps)
        if t_tl_f >= total_seq_f:
            continue
        dur_ms = int(tseg.get("duration_ms") or 2200)
        dur_f = max(max(6, fps // 2), min(total_seq_f - t_tl_f, _ms_to_frames(dur_ms, fps)))
        host = _find_host_clip(t_tl_f)
        loc_off = _local_offset_f(host, t_tl_f)

        arch = str(tseg.get("archetype") or "emphasis_caption").lower()
        font_family, font_face = _resolve_fcp_font(font_override, arch)
        is_big = arch in ("hook_title", "chapter_title", "price_highlight", "compare_label")
        font_size = 76 if is_big else 58
        if seq_w > seq_h:  # 16:9 horizontal -> slightly more compact
            font_size = int(round(font_size * 0.86))

        # Map normalized y_pos (-1..+1, where -0.4 is lower third) into FCP Basic Title pixel Y
        raw_y = float(tseg.get("y_pos") if tseg.get("y_pos") is not None else (-0.42 if not is_big else 0.22))
        y_px = int(round(raw_y * (seq_h * 0.42)))

        # Contrast styling (matching user's Anti-Sink preference)
        tc = str(text_contrast or "high_box").lower()
        stroke_w = "-5" if tc in ("thick_stroke", "high_box") else "-2"
        shadow_op = "0.92" if tc in ("high_box", "thick_stroke") else "0.65"
        color_rgba = "1 0.86 0.25 1" if arch in ("price_highlight", "hook_title", "stat_metric") else "1 1 1 1"

        ts_id = f"ts{ts_counter}"
        ts_counter += 1
        safe_txt = xml_escape(txt)
        host["children"].append(
            f'          <title ref="r2" lane="2" offset="{_fmt_rat(loc_off, fps)}" '
            f'name="{safe_txt[:36]}" duration="{_fmt_rat(dur_f, fps)}" start="3600s">\n'
            f'            <param name="Position" key="9999/999166631/999166633/1/100/101" value="0 {y_px}"/>\n'
            f'            <text><text-style ref="{ts_id}">{safe_txt}</text-style></text>\n'
            f'            <text-style-def id="{ts_id}">\n'
            f'              <text-style font="{xml_escape(font_family)}" fontSize="{font_size}" fontFace="{xml_escape(font_face)}" '
            f'fontColor="{color_rgba}" strokeColor="0 0 0 1" strokeWidth="{stroke_w}" '
            f'shadowColor="0 0 0 {shadow_op}" shadowOffset="4 315" shadowBlurRadius="6" alignment="center"/>\n'
            f'            </text-style-def>\n'
            f'          </title>'
        )
        title_attached += 1

        # Also drop a helpful Chapter Marker on the Primary Storyline for major titles
        if arch in ("chapter_title", "hook_title", "price_highlight", "compare_label"):
            host["markers"].append(
                f'          <marker start="{_fmt_rat(loc_off, fps)}" duration="1/{fps}s" value="{safe_txt[:48]}"/>'
            )

    # Attach Connected BGM / Audio tracks (lane="-1")
    audio_attached = 0
    for a_idx, aseg in enumerate(asegs):
        fp = Path(str(aseg.get("file_path") or "").strip())
        key = str(fp.resolve() if fp.exists() else fp)
        rid = asset_id_map.get(key)
        if not rid:
            continue
        a_tl_f = _ms_to_frames(int(aseg.get("timeline_start_ms") or 0), fps)
        if a_tl_f >= total_seq_f:
            continue
        in_f = _ms_to_frames(int(aseg.get("in_ms") or 0), fps)
        out_f = _ms_to_frames(int(aseg.get("out_ms") or 10000), fps)
        dur_f = max(1, min(total_seq_f - a_tl_f, max(1, out_f - in_f)))
        host = _find_host_clip(a_tl_f)
        loc_off = _local_offset_f(host, a_tl_f)
        vol = float(aseg.get("volume", 0.35))
        role = "music" if str(aseg.get("track") or "bgm") == "bgm" else "effects"
        lane = "-1" if role == "music" else "-2"
        host["children"].append(
            f'          <asset-clip ref="{rid}" lane="{lane}" offset="{_fmt_rat(loc_off, fps)}" '
            f'name="{xml_escape(fp.name or f"audio_{a_idx+1}")}" '
            f'start="{_fmt_rat(in_f, fps)}" duration="{_fmt_rat(dur_f, fps)}" '
            f'audioRole="{role}">\n'
            f'            <adjust-volume amount="{_vol_to_db(vol)}"/>\n'
            f'          </asset-clip>'
        )
        audio_attached += 1

    # Attach real Peak-Aligned WAV SFX clips on Connected Lane -2 (audioRole="effects") when available, else fallback to <marker>
    sfx_audio_attached = 0
    for sx, res_sx in resolved_sfx_cues:
        if res_sx and Path(res_sx["file_path"]).is_file():
            fp = Path(res_sx["file_path"])
            key = str(fp.resolve())
            rid = asset_id_map.get(key)
            if rid:
                s_tl_f = _ms_to_frames(int(res_sx["aligned_start_ms"]), fps)
                if s_tl_f >= total_seq_f:
                    continue
                in_f = _ms_to_frames(int(res_sx.get("trim_in_ms", 0)), fps)
                dur_f = max(1, min(total_seq_f - s_tl_f, _ms_to_frames(int(res_sx.get("duration_ms", 500)), fps)))
                host = _find_host_clip(s_tl_f)
                loc_off = _local_offset_f(host, s_tl_f)
                db_str = f"{float(res_sx.get('db', -10.0)):.1f}dB"
                host["children"].append(
                    f'          <asset-clip ref="{rid}" lane="-2" offset="{_fmt_rat(loc_off, fps)}" '
                    f'name="{xml_escape(res_sx.get("name") or fp.stem)}" '
                    f'start="{_fmt_rat(in_f, fps)}" duration="{_fmt_rat(dur_f, fps)}" '
                    f'audioRole="effects">\n'
                    f'            <adjust-volume amount="{db_str}"/>\n'
                    f'          </asset-clip>'
                )
                sfx_audio_attached += 1
                audio_attached += 1
                continue
        s_tl_f = _ms_to_frames(int(sx.get("start_ms") or sx.get("timeline_start_ms") or 0), fps)
        if s_tl_f >= total_seq_f:
            continue
        s_name = str(sx.get("sfx_type") or sx.get("name") or "SFX").strip()
        host = _find_host_clip(s_tl_f)
        loc_off = _local_offset_f(host, s_tl_f)
        host["markers"].append(
            f'          <marker start="{_fmt_rat(loc_off, fps)}" duration="1/{fps}s" value="SFX: {xml_escape(s_name[:36])}"/>'
        )

    # Render <spine> XML with safe handle-checked transitions
    spine_xml_parts: List[str] = []
    trans_dur_f = max(6, fps // 3)  # ~0.33s Cross Dissolve
    half_trans = trans_dur_f // 2
    trans_count = 0

    for i, sc in enumerate(spine_clips):
        sub_nodes: List[str] = []
        if abs(sc["scale"] - 1.0) > 0.01:
            sub_nodes.append(f'          <adjust-transform scale="{sc["scale"]:.3f} {sc["scale"]:.3f}"/>')
        if sc["has_audio"] and (sc["mute"] or abs(sc["volume"] - 1.0) > 0.02):
            sub_nodes.append(f'          <adjust-volume amount="{_vol_to_db(sc["volume"], muted=sc["mute"])}"/>')
        if abs(sc["speed"] - 1.0) > 0.01:
            sub_nodes.append(
                '          <timeMap>\n'
                '            <timept time="0s" value="0s" interp="linear"/>\n'
                f'            <timept time="{_fmt_rat(sc["eff_dur_f"], fps)}" value="{_fmt_rat(sc["src_dur_f"], fps)}" interp="linear"/>\n'
                '          </timeMap>'
            )
        sub_nodes.extend(sc["children"])
        sub_nodes.extend(sc["markers"])

        inner = ("\n" + "\n".join(sub_nodes) + "\n        ") if sub_nodes else ""
        spine_xml_parts.append(
            f'        <asset-clip ref="{sc["rid"]}" offset="{_fmt_rat(sc["tl_offset_f"], fps)}" '
            f'name="{xml_escape(sc["name"])}" start="{_fmt_rat(sc["src_start_f"], fps)}" '
            f'duration="{_fmt_rat(sc["eff_dur_f"], fps)}" audioRole="dialogue">{inner}</asset-clip>'
        )

        # Optional handle-safe Cross Dissolve transition between adjacent clips
        if i + 1 < len(spine_clips):
            nxt = spine_clips[i + 1]
            wants_tr = bool(nxt.get("transition") or sc.get("transition"))
            prev_asset_f = asset_dur_frames_map.get(sc["key"], 0)
            prev_has_handle = (sc["src_start_f"] + sc["src_dur_f"] + half_trans) <= prev_asset_f and sc["eff_dur_f"] > trans_dur_f
            next_has_handle = nxt["src_start_f"] >= half_trans and nxt["eff_dur_f"] > trans_dur_f
            if wants_tr and prev_has_handle and next_has_handle:
                tr_off = max(0, nxt["tl_offset_f"] - half_trans)
                spine_xml_parts.append(
                    f'        <transition name="Cross Dissolve" offset="{_fmt_rat(tr_off, fps)}" duration="{_fmt_rat(trans_dur_f, fps)}">\n'
                    f'          <filter-video ref="r3" name="Cross Dissolve"/>\n'
                    f'        </transition>'
                )
                trans_count += 1

    fcpxml_str = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<!DOCTYPE fcpxml>\n'
        '<fcpxml version="1.10">\n'
        '  <resources>\n'
        + "\n".join(res_lines) + '\n'
        '  </resources>\n'
        '  <library>\n'
        f'    <event name="EditorLo_{xml_escape(safe_proj)}">\n'
        f'      <project name="{xml_escape(safe_proj)}">\n'
        f'        <sequence format="r1" duration="{_fmt_rat(total_seq_f, fps)}" tcStart="0s" tcFormat="NDF" audioLayout="stereo" audioRate="48k">\n'
        '          <spine>\n'
        + "\n".join(spine_xml_parts) + '\n'
        '          </spine>\n'
        '        </sequence>\n'
        '      </project>\n'
        '    </event>\n'
        '  </library>\n'
        '</fcpxml>\n'
    )

    # Validate XML well-formedness BEFORE writing to disk!
    ET.fromstring(fcpxml_str.encode("utf-8"))

    proj_dir = output_root / safe_proj
    proj_dir.mkdir(parents=True, exist_ok=True)
    out_fcpxml = proj_dir / f"{safe_proj}.fcpxml"
    out_fcpxml.write_text(fcpxml_str, encoding="utf-8")

    # Save origin snapshot for clip-by-clip FCPXML Post-Mortem Learning!
    if save_snapshot:
        try:
            from platform_compat import get_style_profiles_dir
            snap_dir = get_style_profiles_dir() / ".snapshots"
            snap_dir.mkdir(parents=True, exist_ok=True)
            (snap_dir / f"{safe_proj}.origin.fcpxml").write_text(fcpxml_str, encoding="utf-8")
        except Exception:
            pass

    log(
        "FCPXML",
        f"Đã xuất Final Cut Pro FCPXML v1.10 -> {out_fcpxml} "
        f"({len(spine_clips)} A-Roll, {broll_attached} B-Roll, {title_attached} Title, {audio_attached} Audio, {trans_count} Transition, {fps}fps)",
    )
    return {
        "ok": True,
        "fcpxml_path": str(out_fcpxml),
        "project_name": safe_proj,
        "fps": fps,
        "aroll_count": len(spine_clips),
        "broll_count": broll_attached,
        "title_count": title_attached,
        "audio_count": audio_attached,
        "sfx_audio_count": sfx_audio_attached,
        "duration_sec": round(total_seq_f / float(fps), 1),
    }


# ---------------------------------------------------------------------------
# POST-MORTEM LEARNING DIRECTLY FROM EDITED FINAL CUT PRO .FCPXML EXPORTS!
# ---------------------------------------------------------------------------
def _extract_fcpxml_clip_rows(xml_path: Path) -> Tuple[List[Tuple[str, int, int, int, int]], Dict[str, Any]]:
    tree = ET.parse(str(xml_path))
    root = tree.getroot()
    # Map asset id -> filename
    res_map: Dict[str, str] = {}
    for asset in root.findall(".//resources/asset"):
        aid = str(asset.attrib.get("id") or "")
        nm = str(asset.attrib.get("name") or "")
        mrep = asset.find("media-rep")
        if mrep is not None and mrep.attrib.get("src"):
            src_name = Path(urllib.parse.unquote(mrep.attrib["src"]).replace("file://", "")).name
            if src_name:
                nm = src_name
        if aid and nm:
            res_map[aid] = nm

    rows: List[Tuple[str, int, int, int, int]] = []
    aroll_durs: List[float] = []
    broll_durs: List[float] = []
    text_sizes: List[float] = []

    spine = root.find(".//sequence/spine")
    if spine is not None:
        for ac in spine.findall("asset-clip"):
            ref = str(ac.attrib.get("ref") or "")
            src_name = res_map.get(ref) or str(ac.attrib.get("name") or ref)
            tl_s = _parse_rat_to_ms(ac.attrib.get("offset", "0s"))
            dur = _parse_rat_to_ms(ac.attrib.get("duration", "0s"))
            sc_s = _parse_rat_to_ms(ac.attrib.get("start", "0s"))
            if dur > 0 and src_name:
                rows.append((src_name, tl_s, tl_s + dur, sc_s, sc_s + dur))
                aroll_durs.append(dur / 1000.0)
            # Connected B-Roll children on positive lanes
            for child in ac.findall("asset-clip"):
                lane = int(str(child.attrib.get("lane") or "0") or 0)
                if lane <= 0:
                    continue
                cref = str(child.attrib.get("ref") or "")
                cname = res_map.get(cref) or str(child.attrib.get("name") or cref)
                cdur = _parse_rat_to_ms(child.attrib.get("duration", "0s"))
                csc_s = _parse_rat_to_ms(child.attrib.get("start", "0s"))
                c_loc_off = _parse_rat_to_ms(child.attrib.get("offset", "0s"))
                c_tl_s = max(0, tl_s + (c_loc_off - sc_s))
                if cdur > 0 and cname:
                    rows.append((cname, c_tl_s, c_tl_s + cdur, csc_s, csc_s + cdur))
                    broll_durs.append(cdur / 1000.0)
            for ts_el in ac.findall(".//text-style"):
                fs = ts_el.attrib.get("fontSize")
                if fs:
                    try:
                        text_sizes.append(float(fs))
                    except Exception:
                        pass

    rows.sort(key=lambda r: (r[1], r[0]))
    metrics = {
        "aroll_avg_sec": round(statistics.mean(aroll_durs), 2) if aroll_durs else None,
        "broll_avg_sec": round(statistics.mean(broll_durs), 2) if broll_durs else None,
        "text_avg_size": round(statistics.mean(text_sizes), 1) if text_sizes else None,
    }
    return rows, metrics


def _intersect_ms(a: Tuple[str, int, int, int, int], b: Tuple[str, int, int, int, int]) -> int:
    if a[0].lower() != b[0].lower():
        return 0
    return max(0, min(a[4], b[4]) - max(a[3], b[3]))


def learn_from_fcp_xml(edited_xml_path: str, mode: str = "review", profiles_dir: Optional[Path] = None) -> Dict[str, Any]:
    """Learn user's Final Cut Pro manual editing habits from an exported .fcpxml file (with 4-tier evidence promotion >= 2 projects)."""
    ep = Path(str(edited_xml_path or "").strip())
    if ep.is_dir():
        cands = sorted(ep.glob("*.fcpxml"))
        if cands:
            ep = cands[0]
    if not ep.is_file():
        return {"ok": False, "error": "Không tìm thấy file .fcpxml hợp lệ (trong Final Cut Pro chọn File -> Export XML...)."}

    if profiles_dir is None:
        from platform_compat import get_style_profiles_dir
        profiles_dir = get_style_profiles_dir()
    profiles_dir.mkdir(parents=True, exist_ok=True)
    memory_path = profiles_dir / "eros_edit_memory.json"
    snap_path = profiles_dir / ".snapshots" / f"{ep.stem}.origin.fcpxml"

    try:
        edited_rows, edit_m = _extract_fcpxml_clip_rows(ep)
    except Exception as exc:
        return {"ok": False, "error": f"Không đọc được cấu trúc .fcpxml: {exc}"}
    if not edited_rows:
        return {"ok": False, "error": "File .fcpxml không có clip video nào trong <spine>."}

    diff_detail: Dict[str, Any] = {}
    method = "standalone_fcpxml_metrics"
    if snap_path.is_file():
        try:
            orig_rows, _ = _extract_fcpxml_clip_rows(snap_path)
            set_a = {r[0].lower(): r[0] for r in orig_rows}
            set_b = {r[0].lower(): r[0] for r in edited_rows}
            statuses = []
            for x in orig_rows:
                links = [(_intersect_ms(x, y), y) for y in edited_rows if _intersect_ms(x, y) > 0]
                best_y = max(links, key=lambda t: t[0])[1] if links else None
                if x[0].lower() not in set_b:
                    statuses.append("removed")
                elif not links:
                    statuses.append("new_range")
                elif len(links) > 1:
                    statuses.append("split")
                elif max(abs(best_y[3] - x[3]), abs(best_y[4] - x[4])) > 80:
                    statuses.append("trim")
                else:
                    statuses.append("same_range")
            count_a = collections.Counter(r[0].lower() for r in orig_rows)
            count_b = collections.Counter(r[0].lower() for r in edited_rows)
            common_u = [r[0].lower() for r in orig_rows if count_a[r[0].lower()] == 1 and count_b[r[0].lower()] == 1]
            ord_b = {r[0].lower(): idx for idx, r in enumerate(edited_rows) if r[0].lower() in set(common_u)}
            inv = sum(1 for i in range(len(common_u)) for j in range(i + 1, len(common_u)) if ord_b[common_u[i]] > ord_b[common_u[j]])
            diff_detail = {
                "ai_clip_count": len(orig_rows),
                "final_clip_count": len(edited_rows),
                "added_sources": sorted(set_b[k] for k in (set(set_b.keys()) - set(set_a.keys()))),
                "removed_sources": sorted(set_a[k] for k in (set(set_a.keys()) - set(set_b.keys()))),
                "status_counts": dict(collections.Counter(statuses)),
                "inversions_count": inv,
            }
            method = "diff_vs_origin"
        except Exception:
            diff_detail = {}

    mem = json.loads(memory_path.read_text(encoding="utf-8")) if memory_path.exists() else {"sessions": [], "by_mode": {}}
    by_mode = mem.setdefault("by_mode", {})
    m_entry = by_mode.setdefault(mode, {
        "samples": 0, "preferred_broll_sec": None, "preferred_aroll_sec": None,
        "preferred_text_y": None, "preferred_text_size": None, "notes": [],
    })
    n = int(m_entry.get("samples", 0))

    def _blend(old_v: Optional[float], new_v: Optional[float]) -> Optional[float]:
        if new_v is None:
            return old_v
        if old_v is None or n == 0:
            return round(new_v, 3)
        return round((old_v * n + new_v) / (n + 1), 3)

    m_entry["preferred_aroll_sec"] = _blend(m_entry.get("preferred_aroll_sec"), edit_m.get("aroll_avg_sec"))
    m_entry["preferred_broll_sec"] = _blend(m_entry.get("preferred_broll_sec"), edit_m.get("broll_avg_sec"))
    m_entry["preferred_text_size"] = _blend(m_entry.get("preferred_text_size"), edit_m.get("text_avg_size"))
    m_entry["samples"] = n + 1
    m_entry["evidence_tier"] = "editor_confirmed" if (n + 1) >= 2 else "hypothesis"
    if diff_detail:
        m_entry["last_diff"] = diff_detail
    m_entry["notes"] = (m_entry.get("notes", []) + [f"Học từ FCPXML '{ep.name}': A-Roll ~{m_entry['preferred_aroll_sec']}s, B-Roll ~{m_entry['preferred_broll_sec']}s"])[-6:]
    memory_path.write_text(json.dumps(mem, ensure_ascii=False, indent=2), encoding="utf-8")

    return {
        "ok": True,
        "method": method,
        "project": ep.name,
        "mode": mode,
        "preferences": m_entry,
        "diff_detail": diff_detail,
        "evidence_tier": m_entry["evidence_tier"],
        "memory_path": str(memory_path),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Editor Lo v2.8 — Final Cut Pro FCPXML v1.10 Builder")
    parser.add_argument("--plan", required=True, help="Director JSON timeline plan")
    parser.add_argument("--output-root", default="", help="Output directory for FCPXML projects")
    parser.add_argument("--fps", type=int, default=0, help="Optional FPS override (24/25/30/50/60)")
    args = parser.parse_args()

    plan_path = Path(args.plan)
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    out_root = Path(args.output_root) if args.output_root.strip() else get_fcp_projects_root()
    font_ov = os.environ.get("EDITORLO_FONT_OVERRIDE", "auto")
    text_ct = os.environ.get("EDITORLO_TEXT_CONTRAST", "high_box")

    build_fcpxml_project(
        plan=plan,
        output_root=out_root,
        fps_override=args.fps if args.fps > 0 else None,
        font_override=font_ov,
        text_contrast=text_ct,
    )


if __name__ == "__main__":
    main()
