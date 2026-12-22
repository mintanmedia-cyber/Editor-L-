#!/usr/bin/env python3
"""
ref_video_analyzer.py - Reference Video Rhythm & Workflow Extractor for Editor Lo v2.2.

Accepts a YouTube URL (standard video or Shorts) OR a local reference video (.mp4/.mov/.mkv):
  1. For YouTube URLs: fetches official title & channel via YouTube oEmbed (no API key required).
     If `yt-dlp` is available in PATH or bundled `bin/`, downloads a lightweight 360p preview
     (first 90s) to measure REAL shot-cut timestamps via FFmpeg scene detection!
  2. For local video files: runs FFmpeg scene-cut detection (`select='gt(scene,0.28)',showinfo`)
     + ffprobe metadata directly offline.
  3. Produces a compact, actionable `reference_blueprint.json` capturing:
     - Average shot duration (s), cuts per minute, shortest/longest cut
     - Pacing & smoothness classification (Mượt chậm / Cân bằng linh hoạt / Nhanh dứt khoát)
     - Shot-length cadence pattern (first 12 cuts) + recommended transition/zoom smoothness rules
     Ready to inject into Auto Gemini, Antigravity, Claude Code, and AI Chat prompts.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional

_ENGINE_DIR = Path(__file__).resolve().parent
if str(_ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(_ENGINE_DIR))


def _win_flags() -> int:
    return getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0


def _find_tool(name: str) -> Optional[str]:
    app_root = _ENGINE_DIR.parent
    exe = f"{name}.exe" if sys.platform == "win32" else name
    bundled = app_root / "bin" / exe
    if bundled.is_file():
        return str(bundled)
    return shutil.which(name) or shutil.which(exe)


def is_youtube_url(text: str) -> bool:
    s = str(text or "").strip().lower()
    return bool(re.search(r"(youtube\.com/(watch|shorts|embed)|youtu\.be/)", s))


def fetch_youtube_oembed(url: str) -> Dict[str, Any]:
    api = "https://www.youtube.com/oembed?format=json&url=" + urllib.parse.quote(url.strip(), safe="")
    req = urllib.request.Request(api, headers={"User-Agent": "Mozilla/5.0 EditorLo/2.2"})
    try:
        with urllib.request.urlopen(req, timeout=12) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
        return {
            "ok": True,
            "title": str(data.get("title") or "").strip(),
            "author_name": str(data.get("author_name") or "").strip(),
            "thumbnail_url": str(data.get("thumbnail_url") or "").strip(),
            "width": int(data.get("width") or 0),
            "height": int(data.get("height") or 0),
        }
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def _probe_video_meta(video_path: Path) -> Dict[str, Any]:
    ffprobe = _find_tool("ffprobe")
    if not ffprobe:
        return {"duration_s": 0.0, "width": 0, "height": 0, "fps": 30.0}
    cmd = [
        ffprobe, "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=width,height,r_frame_rate:format=duration",
        "-of", "json", str(video_path),
    ]
    try:
        out = subprocess.check_output(cmd, text=True, stderr=subprocess.DEVNULL, timeout=15, creationflags=_win_flags())
        obj = json.loads(out)
        fmt = obj.get("format") or {}
        st = (obj.get("streams") or [{}])[0]
        dur = float(fmt.get("duration") or 0.0)
        w = int(st.get("width") or 0)
        h = int(st.get("height") or 0)
        fps_raw = str(st.get("r_frame_rate") or "30/1")
        if "/" in fps_raw:
            a, b = fps_raw.split("/", 1)
            fps = float(a) / max(1.0, float(b))
        else:
            fps = float(fps_raw or 30.0)
        return {"duration_s": round(dur, 2), "width": w, "height": h, "fps": round(fps, 2)}
    except Exception:
        return {"duration_s": 0.0, "width": 0, "height": 0, "fps": 30.0}


def detect_scene_pacing_ffmpeg(video_path: Path, max_analyze_sec: float = 95.0, threshold: float = 0.27) -> Dict[str, Any]:
    meta = _probe_video_meta(video_path)
    dur_s = min(max_analyze_sec, meta["duration_s"]) if meta["duration_s"] > 0 else max_analyze_sec
    ffmpeg = _find_tool("ffmpeg")
    if not ffmpeg:
        return {"measured": False, "meta": meta}

    cmd = [
        ffmpeg, "-nostdin", "-hide_banner",
        "-t", f"{dur_s:.2f}",
        "-i", str(video_path),
        "-vf", f"select='gt(scene,{threshold})',showinfo",
        "-f", "null", "-",
    ]
    try:
        proc = subprocess.run(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
            creationflags=_win_flags(),
        )
        cuts: List[float] = [0.0]
        for m in re.finditer(r"pts_time:([0-9]+\.?[0-9]*)", proc.stderr or ""):
            t = float(m.group(1))
            if t - cuts[-1] >= 0.45 and t < dur_s - 0.30:
                cuts.append(round(t, 2))
        if dur_s > cuts[-1] + 0.3:
            cuts.append(round(dur_s, 2))

        shot_durs = [round(cuts[i + 1] - cuts[i], 2) for i in range(len(cuts) - 1) if cuts[i + 1] - cuts[i] >= 0.35]
        if not shot_durs:
            shot_durs = [round(dur_s, 2)]

        avg_shot = round(statistics.mean(shot_durs), 2)
        med_shot = round(statistics.median(shot_durs), 2)
        min_shot = round(min(shot_durs), 2)
        max_shot = round(max(shot_durs), 2)
        cuts_per_min = round((max(0, len(shot_durs) - 1) / max(1.0, dur_s)) * 60.0, 1)

        if avg_shot <= 2.4:
            pacing_label = "Nhanh dứt khoát (Hook mạnh, đổi góc liên tục)"
            smoothness_hint = "Cắt sát nhịp nói, dùng jump-cut nhẹ (1.06x) và chuyển cảnh ngắn (250-350ms), tránh đứng hình lâu."
        elif avg_shot <= 4.5:
            pacing_label = "Cân bằng linh hoạt (Mượt & giữ nhịp tốt)"
            smoothness_hint = "Cắt mượt theo ý câu nói, xen kẽ B-Roll mỗi 3-4.5 giây, dùng chuyển cảnh mềm (mix / film_blur) ở điểm đổi ý."
        else:
            pacing_label = "Mượt mà, thong thả (Cinematic / Kể chuyện)"
            smoothness_hint = "Giữ cú máy dài 4.5-7 giây cho cảm giác thư thái, ưu tiên chuyển cảnh dissolve/mix dịu mắt, hạn chế giật cục."

        aspect = "9:16" if meta["height"] > meta["width"] else ("1:1" if meta["width"] == meta["height"] and meta["width"] > 0 else "16:9")
        return {
            "measured": True,
            "meta": meta,
            "aspect": aspect,
            "analyzed_sec": round(dur_s, 1),
            "total_shots": len(shot_durs),
            "avg_shot_sec": avg_shot,
            "median_shot_sec": med_shot,
            "min_shot_sec": min_shot,
            "max_shot_sec": max_shot,
            "cuts_per_min": cuts_per_min,
            "first_shots_sec": shot_durs[:12],
            "pacing_label": pacing_label,
            "smoothness_hint": smoothness_hint,
        }
    except Exception as exc:
        return {"measured": False, "meta": meta, "error": str(exc)}


def analyze_reference(
    source_input: str,
    note: str = "",
    cache_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    src = str(source_input or "").strip()
    if not src:
        return {"ok": False, "error": "Chưa nhập link YouTube hoặc chọn video tham khảo."}

    blueprint: Dict[str, Any] = {
        "source": src,
        "source_type": "youtube" if is_youtube_url(src) else "local_file",
        "title": "",
        "channel": "",
        "user_note": str(note or "").strip(),
        "measured_pacing": False,
        "avg_shot_sec": None,
        "cuts_per_min": None,
        "pacing_label": "",
        "smoothness_hint": "",
        "first_shots_sec": [],
        "updated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }

    tmp_download: Optional[Path] = None
    try:
        if blueprint["source_type"] == "youtube":
            oem = fetch_youtube_oembed(src)
            if oem.get("ok"):
                blueprint["title"] = oem.get("title", "")
                blueprint["channel"] = oem.get("author_name", "")
                blueprint["thumbnail_url"] = oem.get("thumbnail_url", "")
            is_shorts = "/shorts/" in src.lower()
            blueprint["aspect_hint"] = "9:16" if is_shorts else "16:9"

            # Optional deep rhythm measurement if yt-dlp is installed on the machine
            ytdlp = _find_tool("yt-dlp")
            if ytdlp:
                tmp_dir = Path(tempfile.mkdtemp(prefix="editorlo_refyt_"))
                out_tpl = str(tmp_dir / "ref_preview.%(ext)s")
                cmd = [
                    ytdlp, "--no-playlist", "--quiet", "--no-warnings",
                    "-f", "worst[ext=mp4]/18/best[height<=480]",
                    "--download-sections", "*0-90",
                    "-o", out_tpl, src,
                ]
                try:
                    subprocess.run(cmd, timeout=75, check=False, creationflags=_win_flags())
                    cand = next(tmp_dir.glob("ref_preview.*"), None)
                    if cand and cand.is_file() and cand.stat().st_size > 10_000:
                        tmp_download = tmp_dir
                        pacing = detect_scene_pacing_ffmpeg(cand)
                        if pacing.get("measured"):
                            blueprint.update({
                                "measured_pacing": True,
                                "avg_shot_sec": pacing["avg_shot_sec"],
                                "median_shot_sec": pacing["median_shot_sec"],
                                "min_shot_sec": pacing["min_shot_sec"],
                                "max_shot_sec": pacing["max_shot_sec"],
                                "cuts_per_min": pacing["cuts_per_min"],
                                "total_shots": pacing["total_shots"],
                                "first_shots_sec": pacing["first_shots_sec"],
                                "pacing_label": pacing["pacing_label"],
                                "smoothness_hint": pacing["smoothness_hint"],
                                "aspect_hint": pacing.get("aspect") or blueprint["aspect_hint"],
                            })
                except Exception:
                    shutil.rmtree(tmp_dir, ignore_errors=True)

            if not blueprint["measured_pacing"]:
                blueprint["pacing_label"] = "Nhịp nhanh gọn chuẩn Shorts" if is_shorts else "Nhịp cân bằng mượt chuẩn YouTube"
                blueprint["smoothness_hint"] = (
                    "Học theo phong cách biên tập, nhịp mở đầu bắt mắt và chuyển cảnh mượt của video YouTube tham khảo (cài thêm yt-dlp hoặc tải file mẫu .mp4 về để máy tự đo chính xác từng giây cắt cảnh)."
                )
        else:
            p = Path(src)
            if not p.is_file():
                return {"ok": False, "error": f"Không tìm thấy file video tham khảo: {src}"}
            blueprint["title"] = p.name
            pacing = detect_scene_pacing_ffmpeg(p)
            if pacing.get("measured"):
                blueprint.update({
                    "measured_pacing": True,
                    "avg_shot_sec": pacing["avg_shot_sec"],
                    "median_shot_sec": pacing["median_shot_sec"],
                    "min_shot_sec": pacing["min_shot_sec"],
                    "max_shot_sec": pacing["max_shot_sec"],
                    "cuts_per_min": pacing["cuts_per_min"],
                    "total_shots": pacing["total_shots"],
                    "first_shots_sec": pacing["first_shots_sec"],
                    "pacing_label": pacing["pacing_label"],
                    "smoothness_hint": pacing["smoothness_hint"],
                    "aspect_hint": pacing.get("aspect", "9:16"),
                })
            else:
                blueprint["pacing_label"] = "Tham khảo từ file video mẫu"
                blueprint["smoothness_hint"] = "Dựng nhịp cắt mượt theo phong cách video mẫu."

        if cache_dir is not None:
            cache_dir.mkdir(parents=True, exist_ok=True)
            out_bp = cache_dir / "reference_blueprint.json"
            out_bp.write_text(json.dumps(blueprint, ensure_ascii=False, indent=2), encoding="utf-8")
            blueprint["blueprint_path"] = str(out_bp)

        return {"ok": True, "blueprint": blueprint}
    finally:
        if tmp_download is not None:
            shutil.rmtree(tmp_download, ignore_errors=True)


def format_reference_prompt_block(bp: Optional[Dict[str, Any]]) -> str:
    if not bp or not isinstance(bp, dict) or not bp.get("source"):
        return ""
    lines = ["## VIDEO THAM KHẢO (HỌC NHỊP CẮT, ĐỘ MƯỢT & WORKFLOW)"]
    if bp.get("title"):
        lines.append(f"- **Video mẫu:** {bp['title']}" + (f" (Kênh: {bp['channel']})" if bp.get("channel") else ""))
    lines.append(f"- **Nguồn tham khảo:** `{bp['source']}`")
    if bp.get("measured_pacing"):
        lines.append(
            f"- **Nhịp cắt đo được bằng FFmpeg:** Trung bình **{bp['avg_shot_sec']}s/cảnh** "
            f"(trung vị {bp.get('median_shot_sec')}s · ngắn nhất {bp.get('min_shot_sec')}s · dài nhất {bp.get('max_shot_sec')}s · ~{bp['cuts_per_min']} lần cắt/phút)."
        )
        if bp.get("first_shots_sec"):
            cadence = " -> ".join(f"{x}s" for x in bp["first_shots_sec"][:10])
            lines.append(f"- **Nhịp 10 shot đầu tiên:** `{cadence}` (hãy bám sát nhịp tăng/giảm tốc này cho phần mở đầu).")
    if bp.get("pacing_label"):
        lines.append(f"- **Phong cách nhịp & độ mượt:** {bp['pacing_label']} — {bp.get('smoothness_hint', '')}")
    if bp.get("user_note"):
        lines.append(f"- **Yêu cầu học thêm từ chủ kênh:** {bp['user_note']}")
    lines.append("- **BẮT BUỘC:** Căn độ dài mỗi segment A-Roll/B-Roll và độ mượt chuyển cảnh bám sát thông số nhịp của video tham khảo trên.")
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description="Analyze reference YouTube link or local video for editing rhythm")
    parser.add_argument("--source", required=True, help="YouTube URL or local video path")
    parser.add_argument("--note", default="", help="Optional user note")
    parser.add_argument("--out-dir", default="", help="Optional cache directory to save reference_blueprint.json")
    args = parser.parse_args()
    res = analyze_reference(args.source, args.note, Path(args.out_dir) if args.out_dir else None)
    print(json.dumps(res, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
