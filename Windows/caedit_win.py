#!/usr/bin/env python3
"""
caedit_win.py - CAedit v2.1 Native Windows Desktop App (PyWebView + Obsidian UI matching macOS).

Features:
  - 100% UI parity with macOS (3 tabs: Bộ Chủ Đề / Thiết lập & AI / Timeline Draft, big AI Agent/AI Chat toggle).
  - Real-time Hardware Telemetry (CPU / GPU / RAM / Disk) with accurate Windows on ARM64 (Snapdragon) detection.
  - Pure CapCut native engine (4 unified Theme Packs: Review, Vlog, Recap, Ẩm thực; Oswald + iCiel Panton).
  - Smart DeLog workflow: popup alert when LOG footage lacks .cube LUT + "Đổi file DeLog" button only for LOG videos.
  - Crash shield (native Windows error dialog + crash log) & automatic WebView2 Runtime bootstrap check.
"""

from __future__ import annotations

import base64
import io
import json
import urllib.error
import urllib.request
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from typing import Any, Dict, List, Optional
import webbrowser

APP_VERSION = "3.7.0-fcp"
IS_WIN = sys.platform == "win32"
IS_MAC = sys.platform == "darwin"


def _resolve_roots() -> tuple[Path, Path, Path]:
    env_inst = os.environ.get("EDITORLO_INSTALL_ROOT", "").strip()
    if env_inst and Path(env_inst).is_dir():
        install_root = Path(env_inst).resolve()
    elif getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        install_root = exe_dir
        for base_c in (exe_dir, exe_dir.parent / "Resources", Path(getattr(sys, "_MEIPASS", exe_dir))):
            if (base_c / "Engine").is_dir() or (base_c / "bin").is_dir():
                install_root = base_c
                break
    else:
        install_root = Path(__file__).resolve().parent.parent

    env_live = os.environ.get("EDITORLO_LIVE_ROOT", "").strip()
    if env_live and (Path(env_live) / "Engine").is_dir():
        app_root = Path(env_live).resolve()
        return app_root, app_root / "Engine", install_root

    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        for base_c in (exe_dir, exe_dir.parent / "Resources", Path(getattr(sys, "_MEIPASS", exe_dir))):
            if (base_c / "Engine").is_dir():
                return base_c, base_c / "Engine", install_root
        return exe_dir, exe_dir / "Engine", install_root

    app_root = Path(__file__).resolve().parent.parent
    return app_root, app_root / "Engine", install_root


APP_ROOT, ENGINE_DIR, INSTALL_ROOT = _resolve_roots()
if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))

from platform_compat import (  # noqa: E402
    bootstrap_caedit_data_dir,
    get_caedit_data_root,
    get_capcut_drafts_root,
    get_fonts_dir,
    get_hardware_telemetry,
    get_luts_dir,
    get_models_dir,
    get_skills_dir,
    get_style_profiles_dir,
    get_theme_packs_dir_shared,
    is_arm64_host,
)
from theme_packs import list_available_capcut_fonts, load_all_theme_packs  # noqa: E402
from ref_video_analyzer import analyze_reference, format_reference_prompt_block  # noqa: E402
from smart_workflow import (  # noqa: E402
    build_skydive_playbook,
    format_broll_selection_prompt,
    format_ref_roles_prompt,
    load_broll_selection,
    parse_voice_command,
    save_broll_selection,
    scan_broll_candidates,
    tidy_plan_segments,
)
from editorial_judge import build_judge_review_prompt  # noqa: E402
from gemini_director_v3 import (  # noqa: E402
    DEFAULT_GEMINI_MODEL,
    apply_deterministic_qc_gate,
    build_and_upload_video_proxy,
    build_model_fallback_order,
    delete_gemini_file,
    enhance_judge_prompt_with_shot_log,
    format_shot_log_for_prompt,
    migrate_deprecated_model,
    rank_live_gemini_models,
    run_pass1_shot_logger,
)
from smart_editor import build_smart_plan, refine_director_plan  # noqa: E402
from mcp_server import get_active_plan_file, get_mcp_client_config_json  # noqa: E402
from sfx_engine import get_sfx_library_summary, get_sfx_packs_dir, import_sfx_source  # noqa: E402
from fcpxml_engine import build_fcpxml_project, get_fcp_projects_root, learn_from_fcp_xml  # noqa: E402
from ota_updater import (  # noqa: E402
    apply_ota_update,
    auto_detect_git_remote,
    check_for_update,
    rollback_ota_update,
    spawn_relaunch_process,
)
from pro_tools import (  # noqa: E402
    build_beat_sync_plan,
    clean_audio_file_lufs,
    export_premiere_xml,
    extract_highlights_16_to_916,
    format_edit_memory_prompt_block,
    format_whisper_dict_prompt,
    generate_youtube_package,
    learn_from_capcut_draft,
    sync_multicam_audio,
)

MODE_LABELS = {
    "review": "Review",
    "vlog": "Vlog",
    "recap": "Recap",
    "food_silent": "Ẩm thực",
    "salon": "Làm đẹp / Salon",
}

STYLE_FILE_MAP = {
    "review": "EROS_Style_Review.json",
    "vlog": "EROS_Style_Vlog.json",
    "recap": "EROS_Style_Recap.json",
    "food_silent": "EROS_Style_Food_Silent.json",
    "salon": "EROS_Style_Salon.json",
}


def _win_clipboard_get() -> str:
    """Read UTF-16 text from Windows clipboard natively (works reliably in WebView2 file:// context)."""
    if IS_WIN:
        try:
            import ctypes
            CF_UNICODETEXT = 13
            user32 = ctypes.windll.user32
            kernel32 = ctypes.windll.kernel32
            user32.GetClipboardData.restype = ctypes.c_void_p
            kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
            kernel32.GlobalLock.restype = ctypes.c_void_p
            kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
            if user32.OpenClipboard(0):
                try:
                    handle = user32.GetClipboardData(CF_UNICODETEXT)
                    if handle:
                        ptr = kernel32.GlobalLock(handle)
                        if ptr:
                            try:
                                return ctypes.wstring_at(ptr)
                            finally:
                                kernel32.GlobalUnlock(handle)
                finally:
                    user32.CloseClipboard()
        except Exception:
            pass
    if IS_MAC:
        try:
            return subprocess.check_output(["pbpaste"], text=True, encoding="utf-8", errors="replace", timeout=3) or ""
        except Exception:
            return ""
    try:
        out = subprocess.check_output(
            ["powershell", "-NoProfile", "-Command", "Get-Clipboard -Raw"],
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=3,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return out or ""
    except Exception:
        return ""


def _win_clipboard_set(text: str) -> bool:
    """Write UTF-16 text to Windows clipboard natively (works reliably in WebView2 file:// context)."""
    if IS_WIN:
        try:
            import ctypes
            CF_UNICODETEXT = 13
            GMEM_MOVEABLE = 0x0002
            user32 = ctypes.windll.user32
            kernel32 = ctypes.windll.kernel32
            kernel32.GlobalAlloc.argtypes = [ctypes.c_uint, ctypes.c_size_t]
            kernel32.GlobalAlloc.restype = ctypes.c_void_p
            kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
            kernel32.GlobalLock.restype = ctypes.c_void_p
            kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
            user32.SetClipboardData.argtypes = [ctypes.c_uint, ctypes.c_void_p]
            data = (text + "\0").encode("utf-16-le")
            h_mem = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
            if h_mem:
                ptr = kernel32.GlobalLock(h_mem)
                if ptr:
                    ctypes.memmove(ptr, data, len(data))
                    kernel32.GlobalUnlock(h_mem)
                    if user32.OpenClipboard(0):
                        try:
                            user32.EmptyClipboard()
                            user32.SetClipboardData(CF_UNICODETEXT, h_mem)
                            return True
                        finally:
                            user32.CloseClipboard()
        except Exception:
            pass
    if IS_MAC:
        try:
            p = subprocess.Popen(["pbcopy"], stdin=subprocess.PIPE)
            p.communicate(input=text.encode("utf-8"), timeout=3)
            return p.returncode == 0
        except Exception:
            return False
    try:
        p = subprocess.Popen(
            ["clip"],
            stdin=subprocess.PIPE,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        p.communicate(input=text.encode("utf-16-le"), timeout=3)
        return p.returncode == 0
    except Exception:
        return False


def _build_compact_director_context(adata: Dict[str, Any]) -> str:
    """Build compact 1:1 macOS-style Director Context (1-based #cue A-Roll SRT + Visual B-Roll Storyboard)."""
    clips = adata.get("clips") or []
    lines: List[str] = []

    ph = adata.get("product_hints") or {}
    pname = str(ph.get("extracted_product_name") or "").strip()
    ocr_texts = [str(x).strip() for x in (ph.get("detected_on_screen_text") or []) if str(x).strip()]
    if pname or ocr_texts:
        hint_parts = []
        if pname:
            hint_parts.append(f"Folder/Topic: {pname}")
        if ocr_texts:
            hint_parts.append(f"On-screen text (verify against Contact Sheet): {', '.join(ocr_texts[:6])}")
        lines.append("=== PROJECT HINTS ===")
        lines.extend(hint_parts)
        lines.append("")

    aroll_lines: List[str] = []
    cue_idx = 1
    for c in clips:
        roll = str(c.get("roll_type") or "")
        ssegs = c.get("speech_segments") or []
        if roll != "a_roll" and not (roll == "b_roll_with_voice" and ssegs):
            continue
        meta = c.get("metadata") or {}
        fpath = str(c.get("file_path") or meta.get("path") or meta.get("filename") or "")
        dur_s = float(meta.get("duration_ms") or 0) / 1000.0
        aroll_lines.append(f"FILE: {fpath} ({dur_s:.1f}s)")
        for s in ssegs:
            if str(s.get("take_status") or "KEEP").upper() == "DROP_BAD_TAKE":
                continue
            s0 = int(s.get("start_ms") or 0)
            s1 = int(s.get("end_ms") or 0)
            txt = str(s.get("text") or "").strip()
            if txt and s1 > s0:
                emph = "* " if str(s.get("emphasis_level") or "").lower() == "high" else ""
                aroll_lines.append(f"#{cue_idx} [{s0}..{s1}] {emph}{txt}")
                cue_idx += 1
        aroll_lines.append("")

    if aroll_lines:
        lines.append("=== A-ROLL SPEECH TIMELINE (1-based #cue IDs, `*` = vocal emphasis) ===")
        lines.extend(aroll_lines)

    broll_lines: List[str] = []
    for c in clips:
        roll = str(c.get("roll_type") or "")
        if roll == "a_roll":
            continue
        meta = c.get("metadata") or {}
        usable = c.get("usable_segment") or {}
        fpath = str(c.get("file_path") or meta.get("path") or meta.get("filename") or "")
        dur_ms = int(meta.get("duration_ms") or 0)
        rec = str(usable.get("recommended_use") or "USABLE")
        score = int(round(float(usable.get("visual_quality_score") or 80)))
        bw = usable.get("best_window_ms") or {}
        bw0 = float(bw.get("in_ms") or 0) / 1000.0
        bw1 = float(bw.get("out_ms") or dur_ms) / 1000.0
        fz_list = usable.get("fail_zones_ms") or []
        fz_note = ""
        if fz_list:
            fz_spans = ", ".join(f"{float(f.get('in_ms',0))/1000.0:.1f}-{float(f.get('out_ms',0))/1000.0:.1f}s({f.get('reason','fail')})" for f in fz_list[:4])
            fz_note = f" | AVOID_FAIL: {fz_spans}"
        broll_lines.append(f"FILE: {fpath} ({dur_ms/1000.0:.1f}s | {rec} q={score} | BEST_SMOOTH {bw0:.1f}-{bw1:.1f}s{fz_note})")
        at = usable.get("action_timeline") or []
        if at:
            spans: List[List[Any]] = []
            for idx, item in enumerate(at):
                t0 = int(item.get("t_ms") or 0)
                t1 = int(at[idx + 1].get("t_ms") or dur_ms) if idx + 1 < len(at) else dur_ms
                desc = str(item.get("desc") or "").strip()
                if not desc:
                    continue
                if spans and spans[-1][2] == desc:
                    spans[-1][1] = max(spans[-1][1], t1)
                else:
                    spans.append([t0, max(t0 + 500, t1), desc])
            for t0, t1, desc in spans:
                broll_lines.append(f"  {t0/1000.0:.1f}-{t1/1000.0:.1f}s: {desc}")
        elif usable.get("visual_description"):
            broll_lines.append(f"  0.0-{dur_ms/1000.0:.1f}s: {usable['visual_description']}")
        broll_lines.append("")

    if broll_lines:
        lines.append("=== VISUAL B-ROLL STORYBOARD ===")
        lines.extend(broll_lines)

    return "\n".join(lines).strip() or json.dumps(adata, ensure_ascii=False)[:60000]


def _normalize_plan_dict(obj: Dict[str, Any], folder_path: Optional[Path] = None) -> Optional[Dict[str, Any]]:
    """Normalize minor LLM schema variants into canonical CAedit timeline schema & resolve file_path."""
    tl = obj.get("timeline")
    if isinstance(tl, list):
        tl = {"video_segments": tl, "audio_segments": [], "sfx_events": [], "text_segments": []}
        obj["timeline"] = tl
    if not isinstance(tl, dict):
        return None
    if not isinstance(tl.get("video_segments"), list):
        merged: List[Dict[str, Any]] = []
        for k, trk in (
            ("a_roll_segments", "a_roll"),
            ("a_roll", "a_roll"),
            ("b_roll_segments", "b_roll"),
            ("b_roll", "b_roll"),
            ("clips", None),
            ("segments", None),
        ):
            arr = tl.get(k)
            if isinstance(arr, list):
                for item in arr:
                    if isinstance(item, dict):
                        seg = dict(item)
                        if trk and not seg.get("track"):
                            seg["track"] = trk
                        merged.append(seg)
        if merged:
            tl["video_segments"] = merged

    # Build basename -> full path lookup from current footage folder so abbreviated LLM filenames always resolve
    name_map: Dict[str, str] = {}
    if folder_path and folder_path.is_dir():
        try:
            for f in folder_path.iterdir():
                if f.is_file():
                    name_map[f.name.lower()] = str(f)
                    name_map[f.stem.lower()] = str(f)
        except Exception:
            pass

    path_aliases = (
        "file_path", "path", "file", "filename", "file_name",
        "clip", "clip_name", "clip_path", "source", "source_file",
        "source_path", "video", "video_path", "media", "media_path",
    )
    for seg in tl.get("video_segments") or []:
        if not isinstance(seg, dict):
            continue
        fp = ""
        for alias in path_aliases:
            val = seg.get(alias)
            if isinstance(val, str) and val.strip():
                fp = val.strip()
                break
        if fp:
            p_obj = Path(fp)
            if not p_obj.is_file() and name_map:
                base_l = p_obj.name.lower()
                stem_l = p_obj.stem.lower()
                if base_l in name_map:
                    fp = name_map[base_l]
                elif stem_l in name_map:
                    fp = name_map[stem_l]
            seg["file_path"] = fp

    if not isinstance(tl.get("text_segments"), list):
        for k in ("text_overlays", "texts"):
            if isinstance(tl.get(k), list):
                tl["text_segments"] = tl[k]
                break
    if not isinstance(tl.get("sfx_events"), list):
        for k in ("sound_effects", "sfx"):
            if isinstance(tl.get(k), list):
                tl["sfx_events"] = tl[k]
                break
    return obj


def _extract_json_object(raw: str, folder_path: Optional[Path] = None) -> Optional[Dict[str, Any]]:
    """Extract valid CAedit Director JSON even when wrapped in markdown fences or surrounding prose."""
    s = (raw or "").strip().lstrip("\ufeff")
    if not s:
        return None
    m = re.search(r"```(?:json)?\s*(\{[\s\S]*\})\s*```", s, flags=re.IGNORECASE)
    candidates = [m.group(1)] if m else []
    first = s.find("{")
    last = s.rfind("}")
    if first != -1 and last > first:
        candidates.append(s[first : last + 1])
    candidates.append(s)
    for cand in candidates:
        try:
            obj = json.loads(cand)
            if isinstance(obj, dict) and "timeline" in obj:
                norm = _normalize_plan_dict(obj, folder_path=folder_path)
                if norm is not None:
                    return norm
        except Exception:
            continue
    return None


def _show_win_error(title: str, message: str) -> None:
    if IS_WIN:
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(0, message, title, 0x10)
            return
        except Exception:
            pass
    if IS_MAC:
        try:
            safe_m = message.replace('"', "'")[:500]
            safe_t = title.replace('"', "'")[:80]
            subprocess.Popen(["osascript", "-e", f'display dialog "{safe_m}" with title "{safe_t}" buttons {{"OK"}} default button "OK"'])
        except Exception:
            pass
    print(f"[{title}] {message}", file=sys.stderr)


def _check_webview2_installed() -> bool:
    if not IS_WIN:
        return True
    try:
        import winreg  # type: ignore
        guid = "{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
        keys = [
            (winreg.HKEY_LOCAL_MACHINE, rf"SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{guid}"),
            (winreg.HKEY_LOCAL_MACHINE, rf"SOFTWARE\Microsoft\EdgeUpdate\Clients\{guid}"),
            (winreg.HKEY_CURRENT_USER, rf"Software\Microsoft\EdgeUpdate\Clients\{guid}"),
        ]
        for root, path in keys:
            try:
                with winreg.OpenKey(root, path) as k:
                    pv, _ = winreg.QueryValueEx(k, "pv")
                    if pv and str(pv) != "0.0.0.0":
                        return True
            except OSError:
                continue
    except Exception:
        return True
    return False


def _ensure_webview2_if_missing() -> None:
    if not IS_WIN or _check_webview2_installed():
        return
    local_installer = APP_ROOT / "redist" / "MicrosoftEdgeWebview2Setup.exe"
    if local_installer.is_file():
        try:
            subprocess.run([str(local_installer), "/silent", "/install"], timeout=180, check=False)
            return
        except Exception:
            pass
    try:
        import urllib.request
        tmp = Path(tempfile.gettempdir()) / "MicrosoftEdgeWebview2Setup.exe"
        urllib.request.urlretrieve("https://go.microsoft.com/fwlink/p/?LinkId=2124703", str(tmp))
        subprocess.run([str(tmp), "/silent", "/install"], timeout=180, check=False)
    except Exception:
        pass


def _detect_system_language() -> str:
    """Return 'vi' if OS UI language is Vietnamese, else 'en'."""
    if IS_WIN:
        try:
            import ctypes
            lang_id = ctypes.windll.kernel32.GetUserDefaultUILanguage()
            # 0x042A = Vietnamese (vi-VN), primary lang ID 0x2A
            if (lang_id & 0x3FF) == 0x2A:
                return "vi"
            return "en"
        except Exception:
            pass
    try:
        import locale
        loc = (locale.getlocale()[0] or os.environ.get("LANG") or "").lower()
        return "vi" if loc.startswith("vi") else "en"
    except Exception:
        return "en"


class CAeditBridge:
    def __init__(self) -> None:
        self.data_root = get_caedit_data_root()
        self.data_root.mkdir(parents=True, exist_ok=True)
        # Seed editable templates/assets asynchronously so window opens instantaneously
        threading.Thread(target=bootstrap_caedit_data_dir, args=(APP_ROOT,), daemon=True).start()
        prefs = self._load_prefs()
        self.language: str = self._load_initial_language()
        self.theme: str = str(prefs.get("theme") or "dark") if str(prefs.get("theme") or "") in ("dark", "light") else "dark"
        self.gemini_api_key: str = str(prefs.get("gemini_api_key") or "").strip()
        self.gemini_model: str = migrate_deprecated_model(str(prefs.get("gemini_model") or DEFAULT_GEMINI_MODEL))
        self._live_model_ids: List[str] = []
        self.fast_scan: bool = bool(prefs.get("fast_scan", True))
        self.whisper_size: str = str(prefs.get("whisper_size") or "auto").strip()
        self.voice_clean: bool = bool(prefs.get("voice_clean", False))
        self.judge_2pass: bool = bool(prefs.get("judge_2pass", False))
        self.sfx_peak_align: bool = bool(prefs.get("sfx_peak_align", True))
        self.whisper_dict: str = str(prefs.get("whisper_dict") or "").strip()
        self.pexels_api_key: str = str(prefs.get("pexels_api_key") or "").strip()
        self.pixabay_api_key: str = str(prefs.get("pixabay_api_key") or "").strip()
        self.dual_no_sfx: bool = bool(prefs.get("dual_no_sfx", False))
        self.layout_mode: str = str(prefs.get("layout_mode") or "fullscreen").strip()
        self.skin_smooth: bool = bool(prefs.get("skin_smooth", False))
        self.matched_color_vf: str = str(prefs.get("matched_color_vf") or "").strip()
        self.last_post_qa: Optional[Dict[str, Any]] = None
        _detected_repo = auto_detect_git_remote([INSTALL_ROOT, APP_ROOT])
        self.ota_repo: str = str(prefs.get("ota_repo") or _detected_repo or "").strip()
        self.ota_branch: str = str(prefs.get("ota_branch") or "main").strip() or "main"
        self.ota_token: str = str(prefs.get("ota_token") or "").strip()
        self.ref_roles: Dict[str, Any] = dict(prefs.get("ref_roles") or {})
        self.agent_status: str = "READY"
        self.agent_status_note: str = "Sẵn sàng nhận lệnh"
        self.last_chain_report: str = ""
        self.last_fcpxml_path: str = ""
        self.auto_export_capcut: bool = bool(prefs.get("auto_export_capcut", True))
        self.sfx_mode: str = str(prefs.get("sfx_mode") or "auto").strip()
        self.custom_sfx: str = str(prefs.get("custom_sfx") or "").strip()
        self.text_contrast: str = str(prefs.get("text_contrast") or "high_box").strip()
        self.font_override: str = str(prefs.get("font_override") or "auto").strip()
        self.ref_blueprint: Optional[Dict[str, Any]] = prefs.get("ref_blueprint") if isinstance(prefs.get("ref_blueprint"), dict) else None
        self.logs: List[str] = []
        self.active_proc: Optional[subprocess.Popen[str]] = None
        self.is_running: bool = False
        self.progress_current: int = 0
        self.progress_total: int = 0
        self.current_phase: str = ""
        self.current_stage: str = ""
        self.detected_log_profiles: List[str] = []
        self.missing_luts: List[str] = []
        self.show_missing_delog_popup: bool = False
        self.contact_sheets: List[str] = []
        self.current_folder: Optional[Path] = None
        self.generated_plan_json: str = ""
        self.generated_plan_seq: int = 0
        self.export_seq: int = 0
        self.mp4_export_seq: int = 0
        self.last_mp4_path: str = ""
        self.last_project_md: str = ""
        self.last_error: str = ""
        self._cancel_requested: bool = False
        self._lock = threading.Lock()
        self._window: Any = None
        # Warm up psutil cpu_percent baseline
        try:
            import psutil  # type: ignore
            psutil.cpu_percent(interval=None)
        except Exception:
            pass
        hw = get_hardware_telemetry()
        self._media_server = None
        self.media_server_url = ""
        self.media_server_token = ""
        try:
            from media_preview_server import LocalMediaPreviewServer
            self._media_server = LocalMediaPreviewServer()
            self.media_server_url = self._media_server.start()
            self.media_server_token = self._media_server.token
        except Exception as ms_exc:
            self._append_log(f"[WARN] Preview server skipped: {ms_exc}")
        self._append_log(
            f"[SYS] Editor Lỏ v{APP_VERSION} (RealCore CAedit + video-use) · {hw['cpu_name']} ({hw['arch_label']}) · GPU: {hw['gpu_name']} · RAM {hw['ram_total_gb']}GB"
        )
        self._append_log(f"[SYS] Data dir: {self.data_root}")

    def _prefs_file(self) -> Path:
        p = self.data_root / "Cache" / "ui_prefs.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        return p

    def _load_prefs(self) -> Dict[str, Any]:
        try:
            pf = self._prefs_file()
            if pf.is_file():
                data = json.loads(pf.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    return data
        except Exception:
            pass
        return {}

    def _save_prefs(self, updates: Dict[str, Any]) -> None:
        try:
            pf = self._prefs_file()
            data = self._load_prefs()
            data.update(updates)
            pf.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass

    def get_settings(self) -> Dict[str, Any]:
        return {
            "theme": self.theme,
            "language": self.language,
            "gemini_api_key": self.gemini_api_key,
            "gemini_api_key_set": bool(self.gemini_api_key),
            "gemini_model": self.gemini_model,
            "auto_export_capcut": self.auto_export_capcut,
            "sfx_mode": self.sfx_mode,
            "custom_sfx": self.custom_sfx,
            "text_contrast": self.text_contrast,
            "font_override": self.font_override,
            "ref_blueprint": self.ref_blueprint,
            "fast_scan": self.fast_scan,
            "whisper_size": self.whisper_size,
            "voice_clean": self.voice_clean,
            "judge_2pass": self.judge_2pass,
            "sfx_peak_align": self.sfx_peak_align,
            "whisper_dict": self.whisper_dict,
            "pexels_api_key": self.pexels_api_key,
            "pixabay_api_key": self.pixabay_api_key,
            "dual_no_sfx": self.dual_no_sfx,
            "layout_mode": self.layout_mode,
            "skin_smooth": self.skin_smooth,
            "matched_color_vf": self.matched_color_vf,
            "ota_repo": self.ota_repo,
            "ota_branch": self.ota_branch,
            "ota_token_set": bool(self.ota_token),
        }

    def save_settings(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        if not isinstance(payload, dict):
            return {"ok": False, "error": "Invalid settings payload"}
        updates: Dict[str, Any] = {}
        if "theme" in payload and str(payload["theme"]) in ("dark", "light"):
            self.theme = str(payload["theme"])
            updates["theme"] = self.theme
        if "gemini_api_key" in payload:
            self.gemini_api_key = str(payload["gemini_api_key"] or "").strip()
            updates["gemini_api_key"] = self.gemini_api_key
        if "gemini_model" in payload:
            m = str(payload["gemini_model"] or "").strip()
            if m:
                self.gemini_model = m
                updates["gemini_model"] = m
        if "auto_export_capcut" in payload:
            self.auto_export_capcut = bool(payload["auto_export_capcut"])
            updates["auto_export_capcut"] = self.auto_export_capcut
        if "sfx_mode" in payload:
            sm = str(payload["sfx_mode"] or "auto").strip().lower()
            if sm in ("auto", "custom", "none"):
                self.sfx_mode = sm
                updates["sfx_mode"] = sm
        if "custom_sfx" in payload:
            self.custom_sfx = str(payload["custom_sfx"] or "").strip()
            updates["custom_sfx"] = self.custom_sfx
        if "text_contrast" in payload:
            tc = str(payload["text_contrast"] or "high_box").strip().lower()
            if tc in ("high_box", "strong_outline", "clean"):
                self.text_contrast = tc
                updates["text_contrast"] = tc
        if "font_override" in payload:
            self.font_override = str(payload["font_override"] or "auto").strip()
            updates["font_override"] = self.font_override
        if "fast_scan" in payload:
            self.fast_scan = bool(payload["fast_scan"])
            updates["fast_scan"] = self.fast_scan
        if "whisper_size" in payload:
            ws = str(payload["whisper_size"] or "auto").strip().lower()
            if ws in ("auto", "base", "small", "medium", "large-v3-turbo"):
                self.whisper_size = ws
                updates["whisper_size"] = ws
        if "voice_clean" in payload:
            self.voice_clean = bool(payload["voice_clean"])
            updates["voice_clean"] = self.voice_clean
        if "judge_2pass" in payload:
            self.judge_2pass = bool(payload["judge_2pass"])
            updates["judge_2pass"] = self.judge_2pass
        if "sfx_peak_align" in payload:
            self.sfx_peak_align = bool(payload["sfx_peak_align"])
            updates["sfx_peak_align"] = self.sfx_peak_align
        if "whisper_dict" in payload:
            self.whisper_dict = str(payload["whisper_dict"] or "").strip()
            updates["whisper_dict"] = self.whisper_dict
        if "pexels_api_key" in payload:
            self.pexels_api_key = str(payload["pexels_api_key"] or "").strip()
            updates["pexels_api_key"] = self.pexels_api_key
        if "pixabay_api_key" in payload:
            self.pixabay_api_key = str(payload["pixabay_api_key"] or "").strip()
            updates["pixabay_api_key"] = self.pixabay_api_key
        if "dual_no_sfx" in payload:
            self.dual_no_sfx = bool(payload["dual_no_sfx"])
            updates["dual_no_sfx"] = self.dual_no_sfx
        if "layout_mode" in payload:
            lm = str(payload["layout_mode"] or "fullscreen").strip().lower()
            if lm in ("fullscreen", "split_916"):
                self.layout_mode = lm
                updates["layout_mode"] = lm
        if "skin_smooth" in payload:
            self.skin_smooth = bool(payload["skin_smooth"])
            updates["skin_smooth"] = self.skin_smooth
        if "matched_color_vf" in payload:
            self.matched_color_vf = str(payload["matched_color_vf"] or "").strip()
            updates["matched_color_vf"] = self.matched_color_vf
        if "ota_repo" in payload:
            self.ota_repo = str(payload["ota_repo"] or "").strip()
            updates["ota_repo"] = self.ota_repo
        if "ota_branch" in payload:
            self.ota_branch = str(payload["ota_branch"] or "main").strip() or "main"
            updates["ota_branch"] = self.ota_branch
        if "ota_token" in payload:
            self.ota_token = str(payload["ota_token"] or "").strip()
            updates["ota_token"] = self.ota_token
        self._save_prefs(updates)
        return {"ok": True, **self.get_settings()}

    def _load_initial_language(self) -> str:
        try:
            pf = self._prefs_file()
            if pf.is_file():
                data = json.loads(pf.read_text(encoding="utf-8"))
                saved = str(data.get("language") or "").strip().lower()
                if saved in ("en", "vi"):
                    return saved
        except Exception:
            pass
        return _detect_system_language()

    def set_language(self, lang: str) -> Dict[str, Any]:
        code = "vi" if str(lang or "").strip().lower() == "vi" else "en"
        self.language = code
        try:
            pf = self._prefs_file()
            data = json.loads(pf.read_text(encoding="utf-8")) if pf.is_file() else {}
            data["language"] = code
            pf.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass
        return {"ok": True, "language": code}

    def on_closing(self) -> None:
        self.stop_active()
        if getattr(self, "_media_server", None) is not None:
            try:
                self._media_server.stop()
            except Exception:
                pass

    def set_window(self, win: Any) -> None:
        self._window = win

    def _append_log(self, line: str) -> None:
        with self._lock:
            self.logs.append(line)
            if len(self.logs) > 400:
                self.logs = self.logs[-400:]

    def _python_exe(self) -> str:
        env_py = os.environ.get("CAEDIT_PYTHON", "").strip()
        if env_py and Path(env_py).is_file():
            return env_py
        for cand in (
            INSTALL_ROOT / "python_env" / "python.exe",
            INSTALL_ROOT / "python_env" / "Scripts" / "python.exe",
            INSTALL_ROOT / "python_env" / "bin" / "python3",
            INSTALL_ROOT / ".venv" / "bin" / "python3",
            INSTALL_ROOT.parent / "Resources" / "python_env" / "bin" / "python3",
            APP_ROOT / "python_env" / "python.exe",
            APP_ROOT / "python_env" / "Scripts" / "python.exe",
            APP_ROOT / "python_env" / "bin" / "python3",
            APP_ROOT / ".venv" / "bin" / "python3",
            APP_ROOT.parent / "Resources" / "python_env" / "bin" / "python3",
        ):
            if cand.is_file():
                return str(cand)
        if not getattr(sys, "frozen", False):
            return sys.executable
        return shutil.which("python") or shutil.which("python3") or "python"

    @staticmethod
    def _is_pe_arm64(exe_path: str) -> bool:
        """Read Windows PE header machine type (0xAA64 = ARM64) so we know if python_env is native ARM64."""
        try:
            with open(exe_path, "rb") as f:
                if f.read(2) != b"MZ":
                    return False
                f.seek(0x3C)
                pe_off = int.from_bytes(f.read(4), "little")
                f.seek(pe_off)
                if f.read(4) != b"PE\x00\x00":
                    return False
                machine = int.from_bytes(f.read(2), "little")
                return machine == 0xAA64
        except Exception:
            return False

    def _build_env(self, theme_pack_id: str = "auto") -> Dict[str, str]:
        env = os.environ.copy()
        env["PYTHONUTF8"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        models_dir = get_models_dir()
        env["CAEDIT_DATA_DIR"] = str(self.data_root)
        env["HF_HOME"] = str(models_dir)
        env["HUGGINGFACE_HUB_CACHE"] = str(models_dir / "hub")
        env["CAEDIT_THEME_PACKS_DIR"] = str(get_theme_packs_dir_shared())
        env["CAEDIT_STYLE_PROFILES_DIR"] = str(get_style_profiles_dir())
        env["CAEDIT_THEME_PACK_ID"] = "auto" if theme_pack_id == "none" else theme_pack_id
        env["EDITORLO_SFX_MODE"] = self.sfx_mode
        env["EDITORLO_CUSTOM_SFX"] = self.custom_sfx
        env["EDITORLO_TEXT_CONTRAST"] = self.text_contrast
        env["EDITORLO_FONT_OVERRIDE"] = self.font_override
        env["EDITORLO_FAST_SCAN"] = "1" if self.fast_scan else "0"
        env["EDITORLO_WHISPER_SIZE"] = self.whisper_size
        env["EDITORLO_SKIP_LOCAL_VLM"] = "1" if self.fast_scan else "0"
        env["EDITORLO_VOICE_CLEAN"] = "1" if self.voice_clean else "0"
        env["EDITORLO_SFX_PEAK_ALIGN"] = "1" if self.sfx_peak_align else "0"
        env["EDITORLO_WHISPER_DICT"] = self.whisper_dict
        env["EDITORLO_DUAL_NO_SFX"] = "1" if self.dual_no_sfx else "0"
        env["EDITORLO_LAYOUT_MODE"] = self.layout_mode
        env["EDITORLO_SKIN_SMOOTH"] = "1" if self.skin_smooth else "0"
        if self.matched_color_vf:
            env["EDITORLO_CUSTOM_GRADE_VF"] = self.matched_color_vf
        # Put bundled ffmpeg (from INSTALL_ROOT or APP_ROOT) & macOS Homebrew on PATH first
        extra_bins: List[str] = []
        for bdir in (INSTALL_ROOT / "bin", APP_ROOT / "bin"):
            if bdir.is_dir() and str(bdir) not in extra_bins:
                extra_bins.append(str(bdir))
        if IS_MAC:
            for mac_p in ("/opt/homebrew/bin", "/usr/local/bin", "/Library/Frameworks/Python.framework/Versions/Current/bin"):
                if Path(mac_p).is_dir() and mac_p not in extra_bins:
                    extra_bins.append(mac_p)
        if extra_bins:
            env["PATH"] = os.pathsep.join(extra_bins) + os.pathsep + env.get("PATH", "")
        # Safe CPU ISA ONLY when running x64 python_env under Snapdragon Prism emulation.
        # Native ARM64 python_env (PE machine 0xAA64) uses full ARM64 NEON speed!
        if IS_WIN and is_arm64_host():
            py_exe = self._python_exe()
            if not self._is_pe_arm64(py_exe):
                env.setdefault("CT2_FORCE_CPU_ISA", "GENERIC")
            env.setdefault("CAEDIT_WHISPER_COMPUTE", "int8")
        return env

    def _sync_log_status_from_file(self, analysis_file: Path) -> None:
        self.detected_log_profiles = []
        self.missing_luts = []
        if not analysis_file.is_file():
            return
        try:
            obj = json.loads(analysis_file.read_text(encoding="utf-8"))
            found = set(obj.get("detected_log_profiles") or [])
            for c in obj.get("clips") or []:
                m = c.get("metadata") or {}
                if m.get("color_space") == "LOG" and m.get("log_profile"):
                    found.add(str(m["log_profile"]))
            self.detected_log_profiles = sorted(found)
            miss = [str(x) for x in (obj.get("missing_luts") or []) if x]
            # Re-check whether user already installed the .cube file
            luts_dirs = [get_luts_dir(), APP_ROOT / "Workspace" / "Shared_Assets" / "LUTS"]
            still_missing = []
            for prof in miss:
                fname = self._lut_filename_for(prof)
                if not any((d / fname).is_file() for d in luts_dirs):
                    still_missing.append(prof)
            self.missing_luts = still_missing
            if still_missing:
                self.show_missing_delog_popup = True
        except Exception:
            pass

    @staticmethod
    def _lut_filename_for(profile: str) -> str:
        mapping = {
            "Sony S-Log3": "Sony_SLog3_to_Rec709.cube",
            "Apple Log": "Apple_Log_to_Rec709.cube",
            "DJI D-Log M": "DJI_DLogM_to_Rec709.cube",
        }
        return mapping.get(profile, profile.replace(" ", "_") + ".cube")

    def get_initial_state(self) -> Dict[str, Any]:
        packs = []
        try:
            for p in load_all_theme_packs():
                packs.append({
                    "id": p.get("id"),
                    "name": p.get("name"),
                    "subtitle": p.get("subtitle", ""),
                    "target_modes": p.get("target_modes", []),
                    "preview_palette": p.get("preview_palette", {}),
                    "copywriting_vibe": p.get("copywriting_vibe", ""),
                    "text_roles": p.get("text_roles", {}),
                    "transitions": p.get("transitions", {}),
                    "sound_profile": p.get("sound_profile", {}),
                })
        except Exception as exc:
            self._append_log(f"[WARN] Không tải được Bộ Chủ Đề: {exc}")

        return {
            "version": APP_VERSION,
            "language": self.language,
            "theme": self.theme,
            "sfx_mode": self.sfx_mode,
            "custom_sfx": self.custom_sfx,
            "text_contrast": self.text_contrast,
            "font_override": self.font_override,
            "capcut_fonts": list_available_capcut_fonts(),
            "ref_blueprint": self.ref_blueprint,
            "fast_scan": self.fast_scan,
            "whisper_size": self.whisper_size,
            "voice_clean": self.voice_clean,
            "judge_2pass": self.judge_2pass,
            "sfx_peak_align": self.sfx_peak_align,
            "whisper_dict": self.whisper_dict,
            "pexels_api_key": self.pexels_api_key,
            "pixabay_api_key": self.pixabay_api_key,
            "dual_no_sfx": self.dual_no_sfx,
            "layout_mode": self.layout_mode,
            "skin_smooth": self.skin_smooth,
            "matched_color_vf": self.matched_color_vf,
            "last_post_qa": self.last_post_qa,
            "ota_repo": self.ota_repo,
            "ota_branch": self.ota_branch,
            "ota_token_set": bool(self.ota_token),
            "ota_is_live": bool(os.environ.get("EDITORLO_LIVE_ROOT", "").strip()),
            "ref_roles": dict(self.ref_roles),
            "agent_status": self.agent_status,
            "agent_status_note": self.agent_status_note,
            "gemini_api_key": self.gemini_api_key,
            "gemini_api_key_set": bool(self.gemini_api_key),
            "gemini_model": self.gemini_model,
            "auto_export_capcut": self.auto_export_capcut,
            "telemetry": get_hardware_telemetry(),
            "default_target": "auto_gemini",
            "media_server_url": self.media_server_url,
            "media_server_token": self.media_server_token,
            "data_root": str(self.data_root),
            "models_dir": str(get_models_dir()),
            "capcut_drafts_root": str(get_fcp_projects_root()),
            "theme_packs": packs,
            "drafts": self.list_capcut_drafts(),
            "logs": list(self.logs),
        }

    def list_capcut_drafts(self) -> List[Dict[str, Any]]:
        """List recent Final Cut Pro (.fcpxml) projects exported by Editor Lo FCP."""
        root = get_fcp_projects_root()
        out: List[Dict[str, Any]] = []
        if not root.is_dir():
            return out
        try:
            xmls = sorted(root.rglob("*.fcpxml"), key=lambda p: p.stat().st_mtime, reverse=True)
            for xf in xmls[:30]:
                st = xf.stat()
                out.append({
                    "name": xf.stem,
                    "path": str(xf),
                    "mtime": time.strftime("%d/%m/%Y %H:%M", time.localtime(st.st_mtime)),
                })
        except Exception:
            pass
        return out

    def poll_status(self) -> Dict[str, Any]:
        live_obj: Optional[Dict[str, Any]] = None
        try:
            live_file = self.data_root / "Cache" / "agent_live.json"
            if live_file.is_file():
                data = json.loads(live_file.read_text(encoding="utf-8"))
                age = time.time() - float(data.get("updated_at") or 0)
                if age < (900 if data.get("active") else 420):
                    live_obj = data
        except Exception:
            live_obj = None

        # Collect telemetry OUTSIDE self._lock so hardware queries never block log streaming
        tele = get_hardware_telemetry()
        with self._lock:
            return {
                "is_running": self.is_running,
                "progress_current": self.progress_current,
                "progress_total": self.progress_total,
                "current_phase": self.current_phase,
                "current_stage": self.current_stage,
                "detected_log_profiles": list(self.detected_log_profiles),
                "missing_luts": list(self.missing_luts),
                "show_missing_delog_popup": self.show_missing_delog_popup,
                "contact_sheets": list(self.contact_sheets),
                "telemetry": tele,
                "logs": list(self.logs),
                "agent_live": live_obj,
                "generated_plan_json": self.generated_plan_json,
                "agent_status": ("RUNNING" if self.is_running else ("NEEDS_REVIEW" if (self.last_error or self.missing_luts) else self.agent_status)),
                "agent_status_note": (self.current_phase if self.is_running else (self.last_error or ("Thiếu file LUT DeLog" if self.missing_luts else self.agent_status_note))),
                "last_chain_report": self.last_chain_report,
                "generated_plan_seq": self.generated_plan_seq,
                "export_seq": self.export_seq,
                "mp4_export_seq": self.mp4_export_seq,
                "last_mp4_path": self.last_mp4_path,
                "last_project_md": self.last_project_md,
                "last_error": self.last_error,
            }

    def dismiss_delog_popup(self) -> Dict[str, Any]:
        self.show_missing_delog_popup = False
        return {"ok": True}

    def import_lut_file(self, profile: str) -> Dict[str, Any]:
        if self._window is None:
            return {"ok": False, "error": "Cửa sổ chưa sẵn sàng."}
        try:
            import webview  # type: ignore
            res = self._window.create_file_dialog(
                webview.OPEN_DIALOG,
                allow_multiple=False,
                file_types=("LUT Files (*.cube)", "All files (*.*)"),
            )
            if not res or len(res) == 0:
                return {"ok": False, "cancelled": True}
            src = Path(str(res[0]))
            if not src.is_file():
                return {"ok": False, "error": "File .cube không hợp lệ."}
            target_name = self._lut_filename_for(profile)
            for d in (get_luts_dir(), APP_ROOT / "Workspace" / "Shared_Assets" / "LUTS"):
                d.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, d / target_name)
            self.missing_luts = [p for p in self.missing_luts if p != profile]
            if not self.missing_luts:
                self.show_missing_delog_popup = False
            self._append_log(f"[OK] Đã cài file DeLog ({src.name}) cho {profile}")
            return {"ok": True, "filename": src.name, "profile": profile, "missing_luts": self.missing_luts}
        except Exception as exc:
            self._append_log(f"[ERROR] Không thể cài file DeLog: {exc}")
            return {"ok": False, "error": str(exc)}

    def pick_folder(self, mode: str = "review") -> Dict[str, Any]:
        if self._window is not None:
            try:
                import webview  # type: ignore
                res = self._window.create_file_dialog(webview.FOLDER_DIALOG)
                if res and len(res) > 0:
                    return self.inspect_folder(str(res[0]), mode)
            except Exception as exc:
                self._append_log(f"[WARN] Lỗi chọn thư mục: {exc}")
        return {"ok": False, "path": ""}

    def inspect_folder(self, folder_path: str, mode: str) -> Dict[str, Any]:
        p = Path(folder_path.strip())
        if not p.is_dir():
            return {"ok": False, "error": "Thư mục không tồn tại."}
        exts = {".mp4", ".mov", ".m4v", ".mkv", ".mts", ".avi"}
        clips = sorted(
            [f for f in p.iterdir() if f.is_file() and f.suffix.lower() in exts and not f.name.startswith("._")],
            key=lambda x: x.name.lower(),
        )
        cache_dir = p / "Analysis_Cache"
        analysis_file = cache_dir / f"analysis_{mode}.json"
        sheets = sorted(str(s) for s in cache_dir.glob("director_contact_sheet*.jpg")) if cache_dir.is_dir() else []
        self.contact_sheets = sheets
        self.current_folder = p
        self._sync_log_status_from_file(analysis_file)
        clip_rows = [
            {"name": f.name, "path": str(f), "size_mb": round(f.stat().st_size / 1048576.0, 1)}
            for f in clips[:60]
        ]
        return {
            "ok": True,
            "path": str(p),
            "clip_count": len(clips),
            "clips": clip_rows,
            "has_cache": analysis_file.is_file(),
            "analysis_path": str(analysis_file),
            "contact_sheets": sheets,
            "detected_log_profiles": list(self.detected_log_profiles),
            "missing_luts": list(self.missing_luts),
            "show_missing_delog_popup": self.show_missing_delog_popup,
        }

    def read_clipboard(self) -> Dict[str, Any]:
        txt = _win_clipboard_get()
        return {"ok": bool(txt), "text": txt}

    def write_clipboard(self, text: str) -> Dict[str, Any]:
        ok = _win_clipboard_set(str(text or ""))
        return {"ok": ok}

    def reveal_contact_sheets(self) -> Dict[str, Any]:
        if not self.contact_sheets:
            return {"ok": False, "error": "Chưa có ảnh Contact Sheet."}
        first = Path(self.contact_sheets[0]).resolve()
        if not first.exists():
            return {"ok": False, "error": "Không tìm thấy ảnh Contact Sheet."}
        try:
            if IS_WIN:
                norm_path = os.path.normpath(str(first))
                # Windows explorer requires /select, unquoted and ONLY the path quoted!
                subprocess.Popen(f'explorer /select,"{norm_path}"')
            elif sys.platform == "darwin":
                subprocess.Popen(["open", "-R", str(first)])
            else:
                subprocess.Popen(["xdg-open", str(first.parent)])
            return {"ok": True, "path": str(first)}
        except Exception:
            return self.open_path(str(first.parent))

    def open_path(self, target: str) -> Dict[str, Any]:
        p = Path(target)
        if not p.exists():
            return {"ok": False, "error": f"Không tìm thấy: {target}"}
        try:
            if IS_WIN:
                os.startfile(str(p))  # type: ignore[attr-defined]
            elif sys.platform == "darwin":
                subprocess.Popen(["open", str(p)])
            else:
                subprocess.Popen(["xdg-open", str(p)])
            return {"ok": True}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def start_analysis(self, folder_path: str, mode: str, brief: str, theme_pack_id: str) -> Dict[str, Any]:
        if self.is_running:
            return {"ok": False, "error": "Đang có tiến trình chạy."}
        src = Path(folder_path.strip())
        if not src.is_dir():
            return {"ok": False, "error": "Vui lòng chọn thư mục footage hợp lệ."}

        cache_dir = src / "Analysis_Cache"
        cache_dir.mkdir(parents=True, exist_ok=True)
        out_json = cache_dir / f"analysis_{mode}.json"
        style_path = get_style_profiles_dir() / STYLE_FILE_MAP.get(mode, "EROS_Style_Review.json")
        if not style_path.is_file():
            style_path = APP_ROOT / "Workspace" / "Style_Profiles" / STYLE_FILE_MAP.get(mode, "EROS_Style_Review.json")

        cmd = [
            self._python_exe(), "-u",
            str(ENGINE_DIR / "pipeline.py"),
            "--source", str(src),
            "--mode", mode,
            "--style", str(style_path),
            "--out", str(out_json),
            "--luts-dir", str(get_luts_dir()),
            "--lang", "auto",
        ]
        if brief.strip():
            cmd.extend(["--brief", brief.strip()])
        if self.fast_scan:
            cmd.append("--skip-local-vlm")

        self.is_running = True
        self.progress_current = 0
        self.progress_total = 0
        self.current_phase = "Đang chuẩn bị phân tích..."
        self.current_stage = ""
        self.detected_log_profiles = []
        self.missing_luts = []
        self.show_missing_delog_popup = False
        self._append_log(f"[AI] Bắt đầu phân tích ({MODE_LABELS.get(mode, mode)}) -> {src.name}")

        def _worker() -> None:
            try:
                creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if IS_WIN else 0
                export_env = self._build_env(theme_pack_id)
                export_env["CAEDIT_LIVE_FROM_GUI"] = "1"
                proc = subprocess.Popen(
                    cmd,
                    env=export_env,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    creationflags=creationflags,
                )
                self.active_proc = proc
                assert proc.stdout is not None
                for raw_line in proc.stdout:
                    s = raw_line.rstrip()
                    if not s:
                        continue
                    if s.startswith("[PHASE] "):
                        self.current_phase = s[8:].strip()
                    elif s.startswith("[PROGRESS] "):
                        payload = s[11:].strip()
                        parts = payload.split(" ", 1)
                        if "/" in parts[0]:
                            try:
                                a, b = parts[0].split("/", 1)
                                self.progress_current = int(a)
                                self.progress_total = int(b)
                            except ValueError:
                                pass
                        self.current_stage = parts[1] if len(parts) > 1 else payload
                    elif s.startswith("[LOG_DETECTED] "):
                        self.detected_log_profiles = [x.strip() for x in s[15:].split(",") if x.strip()]
                    elif s.startswith("[LUT_MISSING] "):
                        self.missing_luts = [x.strip() for x in s[14:].split(",") if x.strip()]
                        if self.missing_luts:
                            self.show_missing_delog_popup = True
                    if s.startswith("[SCAN] ") or s.startswith("[Whisper] ") or s.startswith("[VAD] "):
                        self.current_stage = s.split("] ", 1)[-1][:90]
                    self._append_log(s)
                rc = proc.wait()
                if rc == 0:
                    self._sync_log_status_from_file(out_json)
                    self.contact_sheets = sorted(str(s) for s in cache_dir.glob("director_contact_sheet*.jpg")) if cache_dir.is_dir() else []
                    self.current_phase = "Phân tích hoàn tất"
                    self._append_log("[OK] Phân tích hoàn tất!")
                else:
                    self._append_log(f"[ERROR] Phân tích dừng (mã {rc})")
            except Exception as exc:
                self._append_log(f"[ERROR] Lỗi chạy pipeline: {exc}")
            finally:
                self.active_proc = None
                self.is_running = False

        threading.Thread(target=_worker, daemon=True).start()
        return {"ok": True}

    def stop_active(self) -> Dict[str, Any]:
        self._cancel_requested = True
        proc = self.active_proc
        if proc is not None and proc.poll() is None:
            try:
                if IS_WIN and proc.pid:
                    subprocess.run(
                        ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        timeout=4,
                        check=False,
                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                    )
                else:
                    proc.terminate()
                self._append_log("[SYS] Stopped active process." if self.language == "en" else "[SYS] Đã dừng tiến trình hiện tại.")
            except Exception:
                try:
                    proc.terminate()
                except Exception:
                    pass
        self.is_running = False
        return {"ok": True}

    def build_prompt(self, target: str, folder_path: str, mode: str, brief: str, theme_pack_id: str, agent_tool: str = "antigravity", no_script_mode: bool = False) -> Dict[str, Any]:
        src = Path(folder_path.strip()) if folder_path.strip() else Path("<Chưa chọn thư mục>")
        cache_dir = src / "Analysis_Cache"
        analysis_path = cache_dir / f"analysis_{mode}.json"
        plan_path = cache_dir / f"director_plan_{mode}.json"
        sheets = sorted(str(s) for s in cache_dir.glob("director_contact_sheet*.jpg")) if cache_dir.is_dir() else []
        capcut_root = str(get_capcut_drafts_root())
        skill_doc = str(get_skills_dir() / "caedit-director" / "SKILL.md")
        py_exe = self._python_exe()

        folder_name = re.sub(r"^\d{6,8}[_\-\s]*", "", src.name)
        proj_name = re.sub(r"[^A-Za-z0-9_\-]+", "_", folder_name).strip("_") or "CAedit_Project"
        sheet_block = "\n".join(f"  - `{s}`" for s in sheets) if sheets else "  (Chưa có — kiểm tra Analysis_Cache sau khi phân tích)"
        if no_script_mode:
            brief_text = f"(CHẾ ĐỘ KHÔNG CẦN KỊCH BẢN — Dựng hoàn toàn theo footage gốc và Bộ Chủ Đề `{theme_pack_id}` / `{mode}`, không yêu cầu kịch bản viết sẵn)"
        else:
            brief_text = brief.strip() or "(Không có ghi chú thêm — dựng theo mạch nội dung tự nhiên)"

        font_rule_text = (
            f"Ưu tiên dùng font CapCut `{self.font_override}` cho toàn bộ chữ."
            if (self.font_override and self.font_override != "auto")
            else "Được dùng đa dạng toàn bộ font CapCut hỗ trợ tiếng Việt (`iCiel Panton`, `Oswald`, `Montserrat`, `Be Vietnam Pro`, `Quicksand`, `Playfair Display`, `Anton`, `Barlow Condensed`, `SVN-Gilroy`, `Inter`...)."
        )
        contrast_rule_text = (
            "BẮT BUỘC đặt nền hộp mờ tối (`bg_pill: true`) + viền đen để chữ nổi rõ 100%, tuyệt đối không bị chìm vào background."
            if self.text_contrast == "high_box"
            else ("Dùng viền đen dày + bóng đổ sâu (không hộp) để chữ tách khỏi nền sáng rõ ràng." if self.text_contrast == "strong_outline" else "Dùng chữ sạch viền mảnh + bóng nhẹ.")
        )
        if self.sfx_mode == "none":
            sfx_rule_text = "KHÔNG chèn bất kỳ sfx_events nào (`sfx_events: []`, `sfx_type: null`) — để editor tự điền âm thanh theo ý trong CapCut."
        elif self.sfx_mode == "custom" and self.custom_sfx:
            sfx_rule_text = f"CHỈ sử dụng các hiệu ứng âm thanh trong danh sách mong muốn của editor: `{self.custom_sfx}`."
        else:
            sfx_rule_text = "Tự động chọn SFX dịu tai, hợp Bộ Chủ Đề (tránh chèn quá dày)."
        ref_block_text = format_reference_prompt_block(self.ref_blueprint)
        _wd_blk = format_whisper_dict_prompt(self.whisper_dict)
        _mem_blk = format_edit_memory_prompt_block(mode)
        if _wd_blk:
            ref_block_text = ref_block_text + "\n" + _wd_blk
        if _mem_blk:
            ref_block_text = ref_block_text + "\n" + _mem_blk
        _rr_blk = format_ref_roles_prompt(self.ref_roles)
        if _rr_blk:
            ref_block_text = ref_block_text + "\n" + _rr_blk
        _bs_blk = format_broll_selection_prompt(str(src) if src.is_dir() else "")
        if _bs_blk:
            ref_block_text = ref_block_text + "\n" + _bs_blk

        if target == "ai_agent":
            agent_label = "Claude Code" if str(agent_tool).lower() == "claude" else "Antigravity"
            if theme_pack_id == "auto":
                pack_note = "Chủ kênh để `Tự động` — AI Agent toàn quyền xem footage và chọn 1 trong 4 Bộ Chủ Đề (`review`, `vlog`, `recap`, `am_thuc`, `salon`)."
            elif theme_pack_id == "none":
                pack_note = "Chủ kênh chọn `Tự do (Không dùng Bộ Chủ Đề)` — dựng gọn sạch theo kịch bản/nội dung, không ép style khung màu cố định."
            else:
                pack_note = f"Chủ kênh chọn sẵn Bộ Chủ Đề: `{theme_pack_id}`."
            mp4_out_path = cache_dir / f"{proj_name}_EditorLo_final.mp4"
            prompt = f"""# Editor Lỏ v2.0 (CAedit RealCore × video-use) × AI Agent ({agent_label}) — LỆNH ĐIỀU PHỐI DỰNG VIDEO TỰ ĐỘNG

Hãy đóng vai **Đạo diễn & Tổng biên tập dựng phim chuyên nghiệp**, sử dụng trực tiếp bộ công cụ `CAedit` trên máy để dựng hoàn chỉnh bằng **100% hiệu ứng CapCut thuần** (không dùng HyperFrames) và xuất thẳng ra **CapCut Pro**.

## 1. THÔNG TIN DỰ ÁN & ĐƯỜNG DẪN THẬT TRÊN MÁY
- **CAedit Engine Path**: `{APP_ROOT}`
- **Thư mục Dữ liệu chung (Theme Packs · Skills · LUTs · Models)**: `{self.data_root}`
- **Thư mục Footage**: `{src}`
- **Chế độ dựng (`mode`)**: `{mode}` ({MODE_LABELS.get(mode, mode)})
- **Tên dự án CapCut đề xuất**: `{proj_name}`
- **File phân tích CAedit**: `{analysis_path}`
- **Ảnh Contact Sheet**:
{sheet_block}
- **File kịch bản JSON đầu ra**: `{plan_path}`
- **Thư mục CapCut Drafts**: `{capcut_root}`
- **Ghi chú / Brief của chủ kênh**: {brief_text}

## 2. BỘ CHỦ ĐỀ & QUY CHUẨN CHỮ / ÂM THANH
- **`theme_pack_id`**: `{theme_pack_id}` — {pack_note}
- **Phông chữ CapCut mở rộng**: {font_rule_text}
- **Chống chìm chữ vào nền**: {contrast_rule_text}
- **Chính sách Âm thanh (SFX)**: {sfx_rule_text}
- **Đa dạng text cho Review (13 role)**: phối linh hoạt `hook_title`, `chapter_title`, `popup_callout` (kèm âm `pop`), `spec_callout` (`cutlin`), `stat_metric` (`ding`), `pro_point` (`ding`), `con_warning` (âm `wrong`/`wrong_soft` dịu tai), `compare_label`, `quote_highlight`, `price_highlight`, `lower_third` (im lặng), `cta_badge`.

{ref_block_text}## 3. QUY TRÌNH THỰC THI
0. Đọc Skill Đạo diễn tại `{skill_doc}` và chạy `"{py_exe}" "{ENGINE_DIR / 'agent_toolkit.py'}" inspect-catalog`.
1. Đọc toàn bộ `{analysis_path}` + mở xem ảnh Contact Sheet. Dùng `extract-frame` cho các góc quan trọng cần đặt chữ gọn sạch.
2. Lập kịch bản `{plan_path}` chuẩn xác cho MỌI chế độ: không cụt giữa câu, BẮT BUỘC chọn đoạn `BEST_SMOOTH` mượt nét trong mỗi clip B-Roll (tuyệt đối tránh vùng `AVOID_FAIL` giật/mờ ở đầu clip, ưu tiên đoạn hoàn hảo phía sau), không đặt transition ẩn dưới B-Roll, đóng chữ đúng nhịp bằng `end_keyword`.
3. Xuất sang CapCut bằng:
   `"{py_exe}" "{ENGINE_DIR / 'fcpxml_engine.py'}" --plan "{plan_path}" --template "{self.data_root / 'CapCut_Templates' / 'Sample_Draft'}" --output-root "{capcut_root}" --live`
4. Chạy hậu kiểm `qc-draft` đảm bảo `qc_passed: true` và cập nhật bộ nhớ phiên tại `{cache_dir / 'project.md'}`.
5. (Tùy chọn xuất thêm MP4 trực tiếp chuẩn video-use 6 Hard Rules — 30ms audio fade, cân màu ±8%, nối lossless -c copy, phụ đề đốt LAST):
   `"{py_exe}" "{ENGINE_DIR / 'videouse_render.py'}" --plan "{plan_path}" --out "{mp4_out_path}" --grade auto --captions 2word_auto`
6. Báo cáo ngắn gọn kết quả bằng tiếng Việt!
"""
            return {"ok": True, "prompt": prompt}

        mode_to_pack = {
            "review": "review",
            "vlog": "vlog",
            "recap": "recap",
            "food_silent": "am_thuc",
            "salon": "salon",
        }
        resolved_pack = mode_to_pack.get(mode, "review") if theme_pack_id in ("auto", "none") else theme_pack_id
        aspect_ratio = "9:16"
        canvas_w, canvas_h = 1080, 1920
        est_aroll_sec = 60.0
        compact_ctx = "(Chưa có dữ liệu phân tích - hãy chạy Phân tích Footage trước)"
        if analysis_path.is_file():
            try:
                adata = json.loads(analysis_path.read_text(encoding="utf-8"))
                ar = str(adata.get("project_aspect_ratio") or adata.get("aspect_ratio") or "").strip()
                if ar in ("9:16", "16:9", "1:1", "4:5"):
                    aspect_ratio = ar
                cv = adata.get("project_canvas") or {}
                if isinstance(cv, dict) and cv.get("width") and cv.get("height"):
                    canvas_w, canvas_h = int(cv["width"]), int(cv["height"])
                elif aspect_ratio == "16:9":
                    canvas_w, canvas_h = 1920, 1080
                aroll_dur_ms = sum(
                    int((c.get("metadata") or {}).get("duration_ms") or 0)
                    for c in (adata.get("clips") or [])
                    if str(c.get("roll_type") or "") == "a_roll"
                )
                if aroll_dur_ms > 0:
                    est_aroll_sec = max(15.0, aroll_dur_ms / 1000.0)
                compact_ctx = _build_compact_director_context(adata)
            except Exception:
                compact_ctx = analysis_path.read_text(encoding="utf-8")[:60000]

        est_min = max(0.5, est_aroll_sec / 60.0)
        min_texts = max(5, min(14, int(round(est_min * 4.5))))
        max_texts = max(min_texts + 4, min(22, int(round(est_min * 7.5))))

        prompt = f"""SYSTEM ROLE: CAedit v2.1 - CapCut AutoEdit Director AI (Pure CapCut Native Effects)
MODE: {MODE_LABELS.get(mode, mode)} ({mode}) | THEME_PACK: {resolved_pack} | CANVAS: {canvas_w}x{canvas_h} ({aspect_ratio})
BRIEF: {brief_text}

VISUAL CONTACT SHEET & CAPCUT COORDINATES (CRITICAL FOR TEXT PLACEMENT):
- CapCut normalized coordinates: Y `+0.72` = top safe, `0.0` = center, `-0.72` = bottom safe; X `-0.65` = left third, `0.0` = center, `+0.65` = right third.
- Inspect the attached `director_contact_sheet*.jpg` (with cyan Y-Ruler `+0.6 / 0.0 / -0.6`) and place EVERY `text_segment` in clean negative space for that specific shot — NEVER cover the Host's face, eyes, hands, or product!

RULES (MANDATORY):
1. Pure CapCut native effects ONLY (NO HyperFrames / motion_overlays).
2. Fonts & Readability: {font_rule_text} {contrast_rule_text}
3. CLEAN ROUGH CUT: Cut out genuine false starts, aborted intro takes, countdowns (`1 2 3`, `lại`, `quên lại`), stutters, and dead pauses; keep full spoken sentences & action demos through the closing outro. Use `start_phrase` / `end_phrase` (2-4 exact words) when trimming inside a long cue.
4. MANDATORY RICH EDIT:
   - `video_segments`: include BOTH Main A-Roll (`"track": "a_roll"`) AND B-Roll overlays (`"track": "b_roll"`, 2.5-4.5s, `mute: true` unless genuine ASMR). UNIVERSAL B-ROLL ANTI-FAIL RULE (ALL MODES): NEVER pick shaky/blurry `AVOID_FAIL` timestamps or naively start at `0.0s`; ALWAYS cut from the verified `BEST_SMOOTH` clean window (especially smooth later takes inside the same clip!). Do NOT place visible transitions on A-Roll cuts hidden underneath B-Roll.
   - `text_segments`: include {min_texts}-{max_texts} crisp 2-5 word callouts evenly across the video (`hook_title`, `chapter_title`, `popup_callout` + `pop`, `spec_callout` + `cutlin`, `stat_metric` + `ding`, `pro_point` + `ding`, `con_warning` + `wrong_soft`, `compare_label`, `quote_highlight`, `price_highlight`, `lower_third` silent, `emphasis_caption`, `cta_badge`), ALWAYS with `sync_keyword` + `end_keyword` and shot-matched `(x_pos, y_pos)`.
   - `sfx_events`: {sfx_rule_text}
5. `srt_from` / `srt_to` MUST be 1-based integer `#cue` IDs from A-ROLL SPEECH TIMELINE (NEVER milliseconds). Copy the EXACT `file_path` strings shown below.

OUTPUT REQUIREMENT: Return ONLY a single valid JSON object (no commentary) matching this EXACT schema:
{{
  "project_name": "{proj_name}",
  "project_aspect_ratio": "{aspect_ratio}",
  "theme_pack_id": "{resolved_pack}",
  "mode": "{mode}",
  "timeline": {{
    "video_segments": [
      {{
        "file_path": "EXACT full path from FILE: below",
        "track": "a_roll",
        "srt_from": 1,
        "srt_to": 2,
        "start_phrase": null,
        "end_phrase": null,
        "in_ms": 0,
        "out_ms": 5000,
        "timeline_start_ms": 0,
        "speed": 1.0,
        "scale": 1.0,
        "motion_feel": null,
        "mute": false,
        "is_asmr": false,
        "volume": 1.0,
        "transition": "mix | film_blur | pull_in | zoom_switch | fast_swipe | glide_fade | black_fade | null",
        "pre_lut_id": null
      }},
      {{
        "file_path": "EXACT full B-Roll path from FILE: below",
        "track": "b_roll",
        "srt_from": 1,
        "sync_keyword": "2-4 spoken words from cue",
        "in_ms": 1000,
        "out_ms": 4200,
        "timeline_start_ms": 1500,
        "speed": 1.0,
        "scale": 1.0,
        "motion_feel": "slow_push_in",
        "mute": true,
        "is_asmr": false,
        "volume": 0.0,
        "transition": null,
        "pre_lut_id": null
      }}
    ],
    "audio_segments": [],
    "sfx_events": [
      {{
        "sfx_type": "pop | ding | cutlin | swish | camera_shutter | ui_hint | wrong_soft",
        "srt_from": 1,
        "sync_keyword": "2-4 spoken words",
        "start_ms": 1500,
        "volume": 0.65
      }}
    ],
    "text_segments": [
      {{
        "text": "2-5 WORD CALLOUT",
        "archetype": "hook_title | chapter_title | popup_callout | spec_callout | stat_metric | pro_point | con_warning | compare_label | quote_highlight | price_highlight | lower_third | emphasis_caption | cta_badge",
        "srt_from": 1,
        "srt_to": 1,
        "sync_keyword": "2-4 start words",
        "end_keyword": "2-4 end words",
        "anim_in": "zoom_pop | bounce_in | slam_in | slide_up | wipe_lr | fade_smooth",
        "start_ms": 1500,
        "duration_ms": 2500,
        "x_pos": 0.0,
        "y_pos": 0.56,
        "font_size": 15.0,
        "sfx_type": "pop",
        "animate": true
      }}
    ]
  }}
}}

{ref_block_text}
LOCAL AI CONTEXT DATA:
{compact_ctx}
"""
        return {"ok": True, "prompt": prompt}

    def export_capcut(self, raw_json: str, theme_pack_id: str) -> Dict[str, Any]:
        """Export Director JSON directly to native Apple FCPXML v1.10 for Final Cut Pro."""
        if self.is_running:
            return {"ok": False, "error": "Đang có tiến trình chạy."}
        obj = _extract_json_object(raw_json, folder_path=self.current_folder)
        if obj is None:
            return {"ok": False, "error": "JSON chưa hợp lệ hoặc thiếu trường 'timeline'."}

        self.is_running = True
        self.agent_status = "RUNNING"
        self.current_phase = "Đang xuất dự án Final Cut Pro (.fcpxml)..."
        self._append_log(f"[FCPXML] Đang xuất '{obj.get('project_name', 'EditorLo_FCP')}' sang định dạng Final Cut Pro v1.10...")

        def _worker() -> None:
            try:
                out_root = get_fcp_projects_root()
                os.environ["EDITORLO_SFX_MODE"] = self.sfx_mode
                os.environ["EDITORLO_SFX_PEAK_ALIGN"] = "1" if self.sfx_peak_align else "0"
                res = build_fcpxml_project(
                    plan=obj,
                    output_root=out_root,
                    font_override=self.font_override,
                    text_contrast=self.text_contrast,
                    save_snapshot=True,
                )
                fcpxml_p = str(res["fcpxml_path"])
                if self.current_folder and self.current_folder.is_dir():
                    ac = self.current_folder / "Analysis_Cache"
                    ac.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(fcpxml_p, ac / Path(fcpxml_p).name)
                self.last_fcpxml_path = fcpxml_p
                self.export_seq += 1
                self.last_error = ""
                self.agent_status = "DONE"
                self.agent_status_note = f"Đã xuất {Path(fcpxml_p).name}"
                self.current_phase = "Xuất Final Cut Pro (.fcpxml) hoàn tất"
                self.current_stage = f"{Path(fcpxml_p).name} · {res['aroll_count']} A-Roll · {res['broll_count']} B-Roll · {res['title_count']} Title"
                try:
                    self._write_session_md(obj, capcut_draft_name=str(res["project_name"]))
                except Exception:
                    pass
                self._append_log(f"[OK] Đã xuất FCPXML thành công -> {fcpxml_p}")
                self._append_log("[TIP] Bấm 'Mở Final Cut Pro' để nạp thẳng Magnetic Timeline vào Library của bạn!")
            except Exception as exc:
                self.last_error = str(exc)
                self.agent_status = "NEEDS_REVIEW"
                self.current_phase = "Xuất Final Cut Pro lỗi"
                self._append_log(f"[ERROR] Lỗi xuất FCPXML: {exc}")
            finally:
                self.active_proc = None
                self.is_running = False

        threading.Thread(target=_worker, daemon=True).start()
        return {"ok": True}

    def refresh_drafts(self) -> List[Dict[str, Any]]:
        return self.list_capcut_drafts()

    def import_brief_file(self) -> Dict[str, Any]:
        if self._window is None:
            return {"ok": False, "error": "Cửa sổ chưa sẵn sàng."}
        try:
            import webview  # type: ignore
            res = self._window.create_file_dialog(
                webview.OPEN_DIALOG,
                allow_multiple=False,
                file_types=("Script Files (*.txt;*.srt;*.md)", "All files (*.*)"),
            )
            if not res or len(res) == 0:
                return {"ok": False, "cancelled": True}
            p = Path(str(res[0]))
            if not p.is_file():
                return {"ok": False, "error": "File không tồn tại."}
            text = p.read_text(encoding="utf-8", errors="replace")
            return {"ok": True, "filename": p.name, "text": text}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def get_contact_sheet_previews(self) -> Dict[str, Any]:
        items: List[Dict[str, Any]] = []
        for s in self.contact_sheets[:6]:
            p = Path(s)
            if not p.is_file():
                continue
            data_url = ""
            try:
                from PIL import Image  # type: ignore
                with Image.open(p) as im:
                    im = im.convert("RGB")
                    im.thumbnail((720, 720))
                    buf = io.BytesIO()
                    im.save(buf, format="JPEG", quality=78)
                    data_url = "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
            except Exception:
                try:
                    raw = p.read_bytes()
                    if len(raw) <= 2_500_000:
                        data_url = "data:image/jpeg;base64," + base64.b64encode(raw).decode("ascii")
                except Exception:
                    data_url = ""
            items.append({"path": str(p), "name": p.name, "data_url": data_url})
        return {"ok": True, "items": items}

    def launch_capcut(self, fcpxml_path: str = "") -> Dict[str, Any]:
        """Open Final Cut Pro on macOS (automatically importing the latest or selected .fcpxml!)."""
        try:
            target = str(fcpxml_path or self.last_fcpxml_path or "").strip()
            if sys.platform == "darwin":
                if target and Path(target).is_file():
                    subprocess.Popen(["open", "-a", "Final Cut Pro", target])
                    self._append_log(f"[FCP] Đang gửi {Path(target).name} trực tiếp vào Final Cut Pro...")
                    return {"ok": True, "launched": f"Final Cut Pro ({Path(target).name})"}
                subprocess.Popen(["open", "-a", "Final Cut Pro"])
                return {"ok": True, "launched": "Final Cut Pro.app"}
            return {"ok": False, "error": "Phiên bản này dành riêng cho Final Cut Pro trên macOS."}
        except Exception as exc:
            return {"ok": False, "error": f"Không mở được Final Cut Pro (kiểm tra đã cài trong /Applications chưa): {exc}"}

    def _run_subprocess_streaming(self, cmd: List[str], env: Dict[str, str], parse_pipeline: bool = False) -> int:
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if IS_WIN else 0
        proc = subprocess.Popen(
            cmd,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=creationflags,
        )
        self.active_proc = proc
        assert proc.stdout is not None
        for raw_line in proc.stdout:
            s = raw_line.rstrip()
            if not s:
                continue
            if parse_pipeline:
                if s.startswith("[PHASE] "):
                    self.current_phase = s[8:].strip()
                elif s.startswith("[PROGRESS] "):
                    payload = s[11:].strip()
                    parts = payload.split(" ", 1)
                    if "/" in parts[0]:
                        try:
                            a, b = parts[0].split("/", 1)
                            self.progress_current = int(a)
                            self.progress_total = int(b)
                        except ValueError:
                            pass
                    self.current_stage = parts[1] if len(parts) > 1 else payload
                elif s.startswith("[LOG_DETECTED] "):
                    self.detected_log_profiles = [x.strip() for x in s[15:].split(",") if x.strip()]
                elif s.startswith("[LUT_MISSING] "):
                    self.missing_luts = [x.strip() for x in s[14:].split(",") if x.strip()]
                    if self.missing_luts:
                        self.show_missing_delog_popup = True
            if parse_pipeline and (s.startswith("[SCAN] ") or s.startswith("[Whisper] ") or s.startswith("[VAD] ")):
                self.current_stage = s.split("] ", 1)[-1][:90]
            self._append_log(s)
        rc = proc.wait()
        self.active_proc = None
        return rc

    def _call_gemini_api(
        self,
        prompt_text: str,
        sheet_paths: List[str],
        video_proxy: Optional[Dict[str, Any]] = None,
        max_sheets: int = 6,
    ) -> str:
        api_key = self.gemini_api_key.strip()
        primary_model = migrate_deprecated_model(self.gemini_model.strip() or DEFAULT_GEMINI_MODEL)
        if not api_key:
            raise RuntimeError("Chưa nhập Gemini API Key trong Cài đặt.")

        parts: List[Dict[str, Any]] = []
        # Attach role-tagged Reference Images (Color ref / Subject ref) first with clear labels
        ref_attached = 0
        for role_key, role_lbl in (
            ("color_image", "[IMAGE REF 1 — TÔNG MÀU & ÁNH SÁNG MẪU]: Chỉ tham khảo màu sắc & độ tương phản từ ảnh này."),
            ("subject_image", "[IMAGE REF 2 — CHỦ THỂ & BỐ CỤC MẪU]: Tham khảo góc máy & vị trí đặt chủ thể từ ảnh này."),
        ):
            rp_s = str(self.ref_roles.get(role_key) or "").strip()
            if not rp_s:
                continue
            rp = Path(rp_s)
            if not rp.is_file():
                continue
            try:
                from PIL import Image  # type: ignore
                with Image.open(rp) as rim:
                    rim = rim.convert("RGB")
                    rim.thumbnail((896, 896))
                    rbuf = io.BytesIO()
                    rim.save(rbuf, format="JPEG", quality=78)
                    rb64 = base64.b64encode(rbuf.getvalue()).decode("ascii")
                parts.append({"text": role_lbl})
                parts.append({"inline_data": {"mime_type": "image/jpeg", "data": rb64}})
                ref_attached += 1
            except Exception:
                continue

        # Phase 2: Attach compact 480p Video Proxy (Gemini watches REAL motion + speech!)
        has_proxy = False
        if isinstance(video_proxy, dict) and video_proxy.get("file_uri"):
            parts.append({
                "file_data": {
                    "mime_type": str(video_proxy.get("mime_type") or "video/mp4"),
                    "file_uri": str(video_proxy["file_uri"]),
                }
            })
            has_proxy = True

        # Attach Contact Sheets (up to 6 sheets normally, or 2 key Y-ruler sheets alongside Video Proxy)
        sheet_cap = min(max_sheets, 2) if has_proxy else max_sheets
        attached = 0
        for sp in sheet_paths[:sheet_cap]:
            p = Path(sp)
            if not p.is_file():
                continue
            try:
                from PIL import Image  # type: ignore
                with Image.open(p) as im:
                    im = im.convert("RGB")
                    im.thumbnail((1024, 1024))
                    buf = io.BytesIO()
                    im.save(buf, format="JPEG", quality=76)
                    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
            except Exception:
                raw = p.read_bytes()
                if len(raw) > 2_500_000:
                    continue
                b64 = base64.b64encode(raw).decode("ascii")
            parts.append({"inline_data": {"mime_type": "image/jpeg", "data": b64}})
            attached += 1

        parts.append({"text": prompt_text})

        fallback_order = build_model_fallback_order(primary_model, self._live_model_ids)

        body = json.dumps({
            "contents": [{"parts": parts}],
            "generationConfig": {
                "responseMimeType": "application/json",
            },
        }).encode("utf-8")

        last_err: Optional[Exception] = None
        for idx_m, model in enumerate(fallback_order):
            if self._cancel_requested:
                raise RuntimeError("Đã dừng theo yêu cầu.")
            proxy_tag = " + Video Proxy thật" if has_proxy else ""
            self._append_log(f"[GEMINI] Đang gửi yêu cầu tới {model} (đính kèm {attached} Contact Sheet{proxy_tag})...")
            stop_hb = threading.Event()
            t_start = time.time()

            def _heartbeat(m_name: str = model) -> None:
                while not stop_hb.wait(2.0):
                    elapsed = int(time.time() - t_start)
                    self.current_stage = f"Đang chờ {m_name} trả kịch bản... ({elapsed}s)"

            hb_thread = threading.Thread(target=_heartbeat, daemon=True)
            hb_thread.start()
            try:
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
                req = urllib.request.Request(
                    url,
                    data=body,
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=200) as resp:
                    resp_data = json.loads(resp.read().decode("utf-8", errors="replace"))
            except urllib.error.HTTPError as he:
                err_body = ""
                try:
                    err_body = he.read().decode("utf-8", errors="replace")[:320]
                except Exception:
                    pass
                last_err = RuntimeError(f"Gemini API HTTP {he.code} ({model}): {err_body}")
                if he.code in (400, 404, 429, 503) and idx_m + 1 < len(fallback_order):
                    self._append_log(f"[WARN] Model {model} báo HTTP {he.code} -> tự động chuyển sang {fallback_order[idx_m + 1]}...")
                    continue
                raise last_err from he
            except Exception as exc:
                last_err = RuntimeError(f"Không thể kết nối Gemini API ({model}): {exc}")
                if idx_m + 1 < len(fallback_order):
                    self._append_log(f"[WARN] {model} timeout/lỗi mạng -> thử dự phòng {fallback_order[idx_m + 1]}...")
                    continue
                raise last_err from exc
            finally:
                stop_hb.set()

            cands = resp_data.get("candidates") or []
            if not cands:
                last_err = RuntimeError(f"Gemini ({model}) không trả về nội dung nào.")
                continue
            c_parts = (cands[0].get("content") or {}).get("parts") or []
            text_chunks = [str(pt.get("text") or "") for pt in c_parts if pt.get("text")]
            out_text = "\n".join(text_chunks).strip()
            if out_text:
                return out_text
            last_err = RuntimeError(f"Phản hồi từ {model} rỗng.")

        raise last_err or RuntimeError("Không gọi được Gemini API.")

    def fetch_gemini_models(self, override_key: str = "") -> Dict[str, Any]:
        """Fetch live generateContent-capable Gemini models directly from Google AI Studio API."""
        api_key = (override_key or self.gemini_api_key or "").strip()
        if not api_key:
            return {"ok": False, "error": "Hãy dán Gemini API Key trước khi tải danh sách model."}
        url = f"https://generativelanguage.googleapis.com/v1beta/models?key={api_key}&pageSize=200"
        req = urllib.request.Request(url, method="GET")
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
        except urllib.error.HTTPError as he:
            err_body = ""
            try:
                err_body = he.read().decode("utf-8", errors="replace")[:240]
            except Exception:
                pass
            return {"ok": False, "error": f"API HTTP {he.code}: {err_body}"}
        except Exception as exc:
            return {"ok": False, "error": f"Lỗi kết nối Google AI: {exc}"}

        models_out: List[Dict[str, str]] = []
        for m in data.get("models") or []:
            methods = m.get("supportedGenerationMethods") or []
            if "generateContent" not in methods:
                continue
            raw_name = str(m.get("name") or "")
            mid = raw_name.replace("models/", "").strip()
            low = mid.lower()
            if not mid or not low.startswith("gemini"):
                continue
            if any(skip in low for skip in ("embedding", "aqa", "tts", "imagen", "veo", "lyria", "image", "audio", "robotics", "gemini-1.", "gemini-2.0")):
                continue
            disp = str(m.get("displayName") or mid).strip()
            models_out.append({"id": mid, "label": f"{mid} ({disp})" if disp != mid else mid})

        models_out = rank_live_gemini_models(models_out)
        self._live_model_ids = [m["id"] for m in models_out]
        return {"ok": True, "models": models_out}

    def _run_judge_2nd_pass(
        self,
        draft_plan: Dict[str, Any],
        mode: str,
        brief: str,
        folder_path: Optional[Path],
        shot_log_block: str = "",
        sheet_paths: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """Visual & Context-Aware 2nd-pass Editorial Judge (attaches Shot Log + Contact Sheets, graceful fallback)."""
        try:
            self.current_phase = "Soi chéo Judge (Vòng 2) · Kiểm duyệt B-Roll & Biểu cảm"
            self.current_stage = "Đang đối chiếu timeline với Sổ cảnh quay & Contact Sheet..."
            self._append_log("[JUDGE V2] Đang chạy lượt soi chéo có hình ảnh & ngữ cảnh (A-Roll / B-Roll / Nhịp cắt)...")
            j_prompt = build_judge_review_prompt(draft_plan, mode=mode, brief=brief)
            j_prompt = enhance_judge_prompt_with_shot_log(j_prompt, shot_log_block)
            j_reply = self._call_gemini_api(j_prompt, (sheet_paths or [])[:2], max_sheets=2)
            refined = _extract_json_object(j_reply, folder_path=folder_path)
            if refined is not None and (refined.get("timeline") or {}).get("video_segments"):
                notes = refined.get("judge_notes") or []
                if isinstance(notes, list) and notes:
                    self._append_log("[JUDGE V2] Đã tinh chỉnh: " + " | ".join(str(x) for x in notes[:4]))
                else:
                    self._append_log("[JUDGE V2] Đã hoàn tất kiểm duyệt & tinh chỉnh timeline.")
                return refined
            self._append_log("[JUDGE V2] Bản soi chéo không hợp lệ -> giữ nguyên bản dựng Vòng 1.")
        except Exception as exc:
            self._append_log(f"[JUDGE V2] Bỏ qua do lỗi tạm ({exc}) -> giữ nguyên bản dựng Vòng 1.")
        return draft_plan

    def _run_v3_gemini_director_pipeline(
        self,
        src: Path,
        cache_dir: Path,
        out_json: Path,
        mode: str,
        brief: str,
        theme_pack_id: str,
        no_script_mode: bool,
        do_judge: bool,
    ) -> Optional[Dict[str, Any]]:
        """Editor Lo FCP v3.0 Full Multimodal Director Pipeline (Phase 1 + Phase 2)."""
        analysis_data: Dict[str, Any] = {}
        if out_json.is_file():
            try:
                analysis_data = json.loads(out_json.read_text(encoding="utf-8"))
            except Exception:
                analysis_data = {}

        api_key = self.gemini_api_key.strip()
        if not self._live_model_ids:
            try:
                self.fetch_gemini_models(api_key)
            except Exception:
                pass

        shot_log_block = ""
        if self.contact_sheets and not self._cancel_requested:
            self.current_stage = f"Pass 1 · Lập Sổ cảnh quay ngữ nghĩa từ {min(6, len(self.contact_sheets))} Contact Sheet..."
            shot_log_obj = run_pass1_shot_logger(
                api_key=api_key,
                analysis_data=analysis_data,
                sheet_paths=self.contact_sheets,
                cache_dir=cache_dir,
                mode=mode,
                log_fn=self._append_log,
                cancel_check=lambda: self._cancel_requested,
            )
            shot_log_block = format_shot_log_for_prompt(shot_log_obj)

        if self._cancel_requested:
            return None

        video_proxy: Optional[Dict[str, Any]] = None
        try:
            if analysis_data.get("clips") and not self._cancel_requested:
                self.current_stage = "Đang nén Video Proxy nhẹ nạp cho Gemini xem chuyển động thật..."
                video_proxy = build_and_upload_video_proxy(
                    analysis_data=analysis_data,
                    api_key=api_key,
                    cache_dir=cache_dir,
                    log_fn=self._append_log,
                    cancel_check=lambda: self._cancel_requested,
                )

            if self._cancel_requested:
                return None

            p_res = self.build_prompt("ai_chat", str(src), mode, brief, theme_pack_id, agent_tool="antigravity", no_script_mode=no_script_mode)
            prompt_text = str(p_res.get("prompt") or "")
            extra_blocks: List[str] = []
            if shot_log_block:
                extra_blocks.append(shot_log_block)
            if video_proxy and video_proxy.get("proxy_map_text"):
                extra_blocks.append(str(video_proxy["proxy_map_text"]))
            if extra_blocks:
                prompt_text = "\n".join(extra_blocks) + "\n" + prompt_text

            self.current_stage = (
                "Pass 2 · Đạo diễn Gemini đang xem Video Proxy thật & dựng kịch bản..."
                if video_proxy
                else f"Pass 2 · Đọc lời thoại + soi {min(6, len(self.contact_sheets))} ảnh Contact Sheet..."
            )
            raw_reply = self._call_gemini_api(prompt_text, self.contact_sheets, video_proxy=video_proxy, max_sheets=6)
        finally:
            if video_proxy and video_proxy.get("file_name"):
                delete_gemini_file(str(video_proxy["file_name"]), api_key)

        if self._cancel_requested:
            return None

        plan_obj = _extract_json_object(raw_reply, folder_path=src)
        if plan_obj is None:
            raise RuntimeError("Gemini trả về JSON chưa hợp lệ hoặc thiếu trường 'timeline'.")

        if do_judge and not self._cancel_requested:
            plan_obj = self._run_judge_2nd_pass(
                plan_obj,
                mode=mode,
                brief=brief,
                folder_path=src,
                shot_log_block=shot_log_block,
                sheet_paths=self.contact_sheets,
            )

        plan_obj, qc_notes = apply_deterministic_qc_gate(plan_obj, analysis_data=analysis_data, mode=mode)
        if qc_notes:
            self._append_log("[QC GATE v3.1] Tự chuẩn hóa: " + " | ".join(qc_notes))
        try:
            sel = load_broll_selection(str(src)) if src.is_dir() else {"pinned": [], "excluded": []}
            plan_obj, ref_meta = refine_director_plan(
                plan_obj,
                analysis_data=analysis_data,
                mode=mode,
                sfx_mode=self.sfx_mode,
                broll_selection=sel,
                source_dir=str(src),
            )
            if ref_meta.get("notes"):
                self._append_log("[SMART GUARD] " + " | ".join(ref_meta["notes"]))
            rec = ref_meta.get("receipt") or {}
            if rec.get("summary_vi"):
                self._append_log(f"[SMART] {rec['summary_vi']}")
        except Exception as exc:
            self._append_log(f"[WARN] Smart guardrail skipped: {exc}")
        try:
            pf = get_active_plan_file()
            pf.parent.mkdir(parents=True, exist_ok=True)
            pf.write_text(json.dumps(plan_obj, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass
        return plan_obj

    def _run_offline_smart_editor(
        self,
        src: Path,
        cache_dir: Path,
        out_json: Path,
        mode: str,
        brief: str,
        theme_pack_id: str,
    ) -> Dict[str, Any]:
        analysis_data: Dict[str, Any] = {}
        if out_json.is_file():
            analysis_data = json.loads(out_json.read_text(encoding="utf-8"))
        shot_log_obj = None
        sl_file = cache_dir / "shot_log_v3.json"
        if sl_file.is_file():
            try:
                shot_log_obj = json.loads(sl_file.read_text(encoding="utf-8"))
            except Exception:
                shot_log_obj = None
        sel = load_broll_selection(str(src)) if src.is_dir() else {"pinned": [], "excluded": []}
        plan_obj = build_smart_plan(
            analysis_data=analysis_data,
            mode=mode,
            theme_pack_id=theme_pack_id,
            brief=brief,
            sfx_mode=self.sfx_mode,
            custom_sfx=self.custom_sfx,
            broll_selection=sel,
            shot_log_obj=shot_log_obj,
        )
        plan_obj, qc_notes = apply_deterministic_qc_gate(plan_obj, analysis_data=analysis_data, mode=mode)
        if qc_notes:
            self._append_log("[QC GATE] " + " | ".join(qc_notes))
        rec = plan_obj.get("editorial_receipt") or {}
        if rec.get("summary_vi"):
            self._append_log(f"[SMART OFFLINE] {rec['summary_vi']}")
        try:
            pf = get_active_plan_file()
            pf.parent.mkdir(parents=True, exist_ok=True)
            pf.write_text(json.dumps(plan_obj, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass
        return plan_obj

    def run_gemini_direct(
        self,
        folder_path: str,
        mode: str,
        brief: str,
        theme_pack_id: str,
        auto_export: bool = True,
        force_reanalyze: bool = False,
        no_script_mode: bool = False,
    ) -> Dict[str, Any]:
        if self.is_running:
            return {"ok": False, "error": "Đang có tiến trình chạy."}
        src = Path(folder_path.strip())
        if not src.is_dir():
            return {"ok": False, "error": "Vui lòng chọn thư mục footage hợp lệ."}

        has_gemini_key = bool(self.gemini_api_key.strip())
        self.is_running = True
        self._cancel_requested = False
        self.last_error = ""
        self.progress_current = 0
        self.progress_total = 3 if auto_export else 2
        self.current_phase = "Khởi động Dựng thông minh..."
        self.current_stage = "Kiểm tra phân tích footage"
        self.current_folder = src

        def _worker() -> None:
            tmp_plan: Optional[Path] = None
            try:
                cache_dir = src / "Analysis_Cache"
                cache_dir.mkdir(parents=True, exist_ok=True)
                out_json = cache_dir / f"analysis_{mode}.json"
                export_env = self._build_env(theme_pack_id)
                export_env["CAEDIT_LIVE_FROM_GUI"] = "1"

                # Step 1: Analyze footage automatically if cache missing or forced
                if force_reanalyze or not out_json.is_file():
                    self.current_phase = "Bước 1/3 · Phân tích footage cục bộ"
                    self.current_stage = "Lọc source, bóc giọng nói, nhận diện DeLog..."
                    self._append_log(f"[AUTO] Chưa có cache phân tích -> chạy pipeline cục bộ cho {src.name}")
                    style_path = get_style_profiles_dir() / STYLE_FILE_MAP.get(mode, "EROS_Style_Review.json")
                    if not style_path.is_file():
                        style_path = APP_ROOT / "Workspace" / "Style_Profiles" / STYLE_FILE_MAP.get(mode, "EROS_Style_Review.json")
                    cmd = [
                        self._python_exe(), "-u",
                        str(ENGINE_DIR / "pipeline.py"),
                        "--source", str(src),
                        "--mode", mode,
                        "--style", str(style_path),
                        "--out", str(out_json),
                        "--luts-dir", str(get_luts_dir()),
                        "--lang", "auto",
                    ]
                    if brief.strip():
                        cmd.extend(["--brief", brief.strip()])
                    if self.fast_scan:
                        cmd.append("--skip-local-vlm")
                    export_env["EDITORLO_SKIP_LOCAL_VLM"] = "1" if self.fast_scan else "0"
                    export_env["EDITORLO_FAST_SCAN"] = "1" if self.fast_scan else "0"
                    rc = self._run_subprocess_streaming(cmd, export_env, parse_pipeline=True)
                    if self._cancel_requested:
                        self.current_phase = "Đã dừng theo yêu cầu"
                        return
                    if rc != 0:
                        raise RuntimeError(f"Phân tích footage thất bại (mã {rc}).")
                else:
                    self._append_log(f"[AUTO] Đã có cache phân tích sẵn ({out_json.name}) -> chuyển thẳng sang dựng thông minh.")

                self._sync_log_status_from_file(out_json)
                self.contact_sheets = sorted(str(s) for s in cache_dir.glob("director_contact_sheet*.jpg")) if cache_dir.is_dir() else []

                if self._cancel_requested:
                    return

                # Step 2: Gemini Director + Smart Guardrail (or Offline Smart Edit Engine)
                self.progress_current = 2
                self.progress_total = 3 if auto_export else 2
                plan_obj: Optional[Dict[str, Any]] = None
                if has_gemini_key:
                    self.current_phase = "Bước 2/3 · Đạo diễn Gemini + Smart Guardrail đang dựng"
                    try:
                        plan_obj = self._run_v3_gemini_director_pipeline(
                            src=src,
                            cache_dir=cache_dir,
                            out_json=out_json,
                            mode=mode,
                            brief=brief,
                            theme_pack_id=theme_pack_id,
                            no_script_mode=no_script_mode,
                            do_judge=bool(self.judge_2pass),
                        )
                    except Exception as gem_exc:
                        if self._cancel_requested:
                            return
                        self._append_log(f"[WARN] Gemini lỗi ({str(gem_exc)[:90]}) -> tự động chuyển Smart Edit Engine cục bộ.")
                        plan_obj = None

                if plan_obj is None and not self._cancel_requested:
                    self.current_phase = "Bước 2/3 · Smart Edit Engine đang dựng logic cục bộ"
                    self.current_stage = "Chọn take tốt nhất, cắt theo câu, ghép B-roll khớp từ khóa & Auto-QC..."
                    if not has_gemini_key:
                        self._append_log("[SMART] Không có Gemini API Key -> chạy Smart Edit Engine cục bộ (không cần mạng).")
                    plan_obj = self._run_offline_smart_editor(
                        src=src,
                        cache_dir=cache_dir,
                        out_json=out_json,
                        mode=mode,
                        brief=brief,
                        theme_pack_id=theme_pack_id,
                    )

                if plan_obj is None or self._cancel_requested:
                    return

                pretty_json = json.dumps(plan_obj, ensure_ascii=False, indent=2)
                plan_file = cache_dir / f"director_plan_{mode}.json"
                plan_file.write_text(pretty_json, encoding="utf-8")

                with self._lock:
                    self.generated_plan_json = pretty_json
                    self.generated_plan_seq += 1

                self.progress_current = 2
                self._append_log(f"[OK] Đã dựng xong kịch bản '{plan_obj.get('project_name', 'CAedit_Project')}'!")

                # Step 3: Optionally export directly to Final Cut Pro (.fcpxml) in the same 1-click flow
                if auto_export:
                    self.current_phase = "Bước 3/3 · Đang xuất thẳng sang Final Cut Pro"
                    self.current_stage = "Đóng gói FCPXML v1.10 Magnetic Timeline (A-Roll, B-Roll, Title, Marker)..."
                    out_root = get_fcp_projects_root()
                    os.environ["EDITORLO_SFX_MODE"] = self.sfx_mode
                    os.environ["EDITORLO_SFX_PEAK_ALIGN"] = "1" if self.sfx_peak_align else "0"
                    fcp_res = build_fcpxml_project(
                        plan=plan_obj,
                        output_root=out_root,
                        font_override=self.font_override,
                        text_contrast=self.text_contrast,
                        save_snapshot=True,
                    )
                    self.last_fcpxml_path = str(fcp_res["fcpxml_path"])
                    try:
                        shutil.copy2(self.last_fcpxml_path, cache_dir / Path(self.last_fcpxml_path).name)
                    except Exception:
                        pass
                    self.progress_current = 3
                    self.export_seq += 1
                    try:
                        self._write_session_md(plan_obj, capcut_draft_name=str(fcp_res["project_name"]))
                    except Exception:
                        pass
                    self.current_phase = "Hoàn tất · Dự án Final Cut Pro (.fcpxml) đã sẵn sàng"
                    self.current_stage = f"Bấm 'Mở Final Cut Pro' để nạp ngay {Path(self.last_fcpxml_path).name}"
                    self.agent_status = "DONE"
                    self.agent_status_note = f"Hoàn tất · {Path(self.last_fcpxml_path).name}"
                    self._append_log(f"[OK] Hoàn tất 1-Click: Đã xuất {self.last_fcpxml_path} cho Final Cut Pro!")
                else:
                    self.agent_status = "DONE"
                    self.agent_status_note = "Đã dựng xong kịch bản"
                    self.current_phase = "Đã dựng xong kịch bản · Sẵn sàng duyệt & xuất CapCut"
                    self.current_stage = "Kiểm tra số lượng cảnh bên phải rồi bấm 'Xuất Dự Án CapCut'"
            except Exception as exc:
                self.last_error = str(exc)
                self.current_phase = "Có lỗi trong quá trình tự động dựng"
                self.current_stage = str(exc)[:140]
                self._append_log(f"[ERROR] {exc}")
            finally:
                if tmp_plan is not None:
                    tmp_plan.unlink(missing_ok=True)
                self.active_proc = None
                self.is_running = False

        threading.Thread(target=_worker, daemon=True).start()
        return {"ok": True}

    def _write_session_md(
        self,
        plan_obj: Dict[str, Any],
        capcut_draft_name: Optional[str] = None,
        output_mp4: Optional[Path] = None,
        grade_mode: str = "auto",
        caption_style: str = "2word_auto",
    ) -> None:
        from videouse_render import write_project_md  # type: ignore
        base = self.current_folder / "Analysis_Cache" if self.current_folder else (self.data_root / "Cache")
        out_md = base / "project.md"
        write_project_md(
            out_md,
            plan_obj,
            output_mp4=output_mp4,
            capcut_draft_name=capcut_draft_name,
            grade_mode=grade_mode,
            caption_style=caption_style,
        )
        self.last_project_md = str(out_md)

    def list_capcut_fonts(self) -> Dict[str, Any]:
        """List Vietnamese-ready macOS system & Final Cut Pro fonts (~/Library/Fonts + /Library/Fonts + bundled)."""
        try:
            seen = set()
            fonts: List[Dict[str, str]] = []
            for fam, lbl in [
                ("Oswald", "Oswald Bold (Chuẩn tiêu đề đậm)"),
                ("iCiel Panton", "iCiel Panton Black (Tròn hiện đại)"),
                ("Helvetica Neue", "Helvetica Neue Bold (Chuẩn Apple sạch)"),
                ("SF Pro Display", "SF Pro Display (Chuẩn macOS)"),
                ("Avenir Next", "Avenir Next DemiBold (Sang trọng)"),
                ("Futura", "Futura Bold (Hình học hiện đại)"),
                ("Montserrat", "Montserrat Bold (Tiêu đề Review)"),
                ("Be Vietnam Pro", "Be Vietnam Pro (Chuẩn tiếng Việt)"),
            ]:
                seen.add(fam.lower())
                fonts.append({"id": fam, "label": lbl})
            for fdir in (Path.home() / "Library" / "Fonts", Path("/Library/Fonts")):
                if not fdir.is_dir():
                    continue
                for f in sorted(fdir.iterdir()):
                    if f.suffix.lower() not in (".ttf", ".otf", ".ttc"):
                        continue
                    stem = f.stem.split("-")[0].strip()
                    if stem and stem.lower() not in seen and not stem.startswith("."):
                        seen.add(stem.lower())
                        fonts.append({"id": stem, "label": f"{stem} (macOS Font)"})
                        if len(fonts) >= 48:
                            break
            return {"ok": True, "fonts": fonts}
        except Exception as exc:
            return {"ok": False, "fonts": [], "error": str(exc)}

    def pick_reference_video(self) -> Dict[str, Any]:
        if self._window is None:
            return {"ok": False, "error": "Cửa sổ chưa sẵn sàng."}
        try:
            import webview  # type: ignore
            res = self._window.create_file_dialog(
                webview.OPEN_DIALOG,
                allow_multiple=False,
                file_types=("Video Files (*.mp4;*.mov;*.mkv;*.webm)", "All files (*.*)"),
            )
            if not res or len(res) == 0:
                return {"ok": False, "cancelled": True}
            return {"ok": True, "path": str(res[0])}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def analyze_reference_video(self, source_input: str, note: str = "") -> Dict[str, Any]:
        cache_dir = (self.current_folder / "Analysis_Cache") if (self.current_folder and self.current_folder.is_dir()) else (self.data_root / "Cache")
        res = analyze_reference(source_input, note=note, cache_dir=cache_dir)
        if res.get("ok") and res.get("blueprint"):
            self.ref_blueprint = res["blueprint"]
            self._save_prefs({"ref_blueprint": self.ref_blueprint})
            bp = self.ref_blueprint
            self._append_log(
                f"[REF] Đã học nhịp video tham khảo: {bp.get('title') or bp.get('source')} · "
                + (f"{bp.get('avg_shot_sec')}s/cảnh ({bp.get('cuts_per_min')} cắt/phút)" if bp.get("measured_pacing") else bp.get("pacing_label", ""))
            )
        return res

    def clear_reference_video(self) -> Dict[str, Any]:
        self.ref_blueprint = None
        self._save_prefs({"ref_blueprint": None})
        return {"ok": True}

    def pick_any_file(self, kind: str = "audio") -> Dict[str, Any]:
        if self._window is None:
            return {"ok": False, "error": "Cửa sổ chưa sẵn sàng."}
        try:
            import webview  # type: ignore
            if kind == "audio":
                ft = ("Audio Files (*.mp3;*.wav;*.m4a;*.flac;*.aac;*.ogg)", "All files (*.*)")
            elif kind == "fcpxml":
                ft = ("Final Cut Pro XML (*.fcpxml)", "All files (*.*)")
            elif kind == "media":
                ft = ("Media Files (*.mp4;*.mov;*.m4v;*.mkv;*.mp3;*.wav;*.m4a)", "All files (*.*)")
            else:
                ft = ("All files (*.*)",)
            res = self._window.create_file_dialog(webview.OPEN_DIALOG, allow_multiple=False, file_types=ft)
            if not res or len(res) == 0:
                return {"ok": False, "cancelled": True}
            return {"ok": True, "path": str(res[0])}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def pick_any_folder(self) -> Dict[str, Any]:
        if self._window is None:
            return {"ok": False, "error": "Cửa sổ chưa sẵn sàng."}
        try:
            import webview  # type: ignore
            res = self._window.create_file_dialog(webview.FOLDER_DIALOG)
            if not res or len(res) == 0:
                return {"ok": False, "cancelled": True}
            return {"ok": True, "path": str(res[0])}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def pro_clean_audio_lufs(self, file_path: str) -> Dict[str, Any]:
        if not file_path:
            return {"ok": False, "error": "Chưa chọn file video hoặc âm thanh."}
        res = clean_audio_file_lufs(file_path, target_lufs=-14.0, highpass_hz=80)
        if res.get("ok"):
            self._append_log(f"[AUDIO] Đã lọc ồn trầm & chuẩn hóa -14 LUFS -> {Path(res['output_path']).name}")
        return res

    def pro_build_beat_sync(
        self,
        folder_path: str,
        bgm_path: str,
        mode: str = "recap",
        aspect_ratio: str = "9:16",
        beats_per_cut: int = 2,
        max_sec: float = 45.0,
        theme_pack_id: str = "auto",
    ) -> Dict[str, Any]:
        res = build_beat_sync_plan(
            footage_folder=folder_path,
            bgm_path=bgm_path,
            mode=mode,
            aspect_ratio=aspect_ratio,
            beats_per_cut=int(beats_per_cut or 2),
            max_duration_sec=float(max_sec or 45.0),
            theme_pack_id=theme_pack_id,
        )
        if res.get("ok"):
            with self._lock:
                self.generated_plan_json = str(res["plan_json"])
                self.generated_plan_seq += 1
            self._append_log(f"[BEAT-SYNC] Đã dựng {res['cut_count']} cảnh khớp nhịp {res['bpm']} BPM ({res['duration_sec']}s)!")
        return res

    def pro_learn_capcut_draft(self, draft_path: str, mode: str = "review") -> Dict[str, Any]:
        res = learn_from_fcp_xml(draft_path, mode=mode)
        if res.get("ok"):
            self._append_log(f"[LEARN FCP] Đã học gu dựng từ '{res.get('project')}' ({res.get('method')}, mức {res.get('evidence_tier')})")
        return res

    def pro_get_edit_memory(self, mode: str = "review") -> Dict[str, Any]:
        try:
            mem_p = get_style_profiles_dir() / "eros_edit_memory.json"
            if not mem_p.is_file():
                return {"ok": True, "has_memory": False, "text": "Chưa có dữ liệu gu dựng đã học. Hãy chọn 1 dự án CapCut đã sửa tay."}
            mem = json.loads(mem_p.read_text(encoding="utf-8"))
            entry = (mem.get("by_mode") or {}).get(mode) or {}
            if not entry or int(entry.get("samples", 0)) == 0:
                return {"ok": True, "has_memory": False, "text": f"Chưa có dữ liệu học cho chế độ '{mode}'."}
            txt = (
                f"Đã học từ {entry.get('samples', 0)} dự án ({mode} · {'ĐÃ ÁP DỤNG' if int(entry.get('samples', 0)) >= 2 else 'Đang theo dõi, cần >=2 dự án'}): "
                f"A-Roll ~{entry.get('preferred_aroll_sec') or '--'}s · "
                f"B-Roll ~{entry.get('preferred_broll_sec') or '--'}s · "
                f"Text Y={entry.get('preferred_text_y') if entry.get('preferred_text_y') is not None else '--'} · "
                f"Cỡ chữ={entry.get('preferred_text_size') or '--'}"
            )
            return {"ok": True, "has_memory": True, "text": txt, "entry": entry}
        except Exception as exc:
            return {"ok": False, "has_memory": False, "text": str(exc)}

    def pro_extract_highlights(self, raw_json: str, max_count: int = 3, target_sec: int = 45) -> Dict[str, Any]:
        obj = _extract_json_object(raw_json, folder_path=self.current_folder)
        if obj is None:
            return {"ok": False, "error": "Chưa có kịch bản JSON hợp lệ trong tab Studio (hãy dựng hoặc dán JSON trước)."}
        res = extract_highlights_16_to_916(obj, max_highlights=int(max_count or 3), target_sec=int(target_sec or 45))
        if res.get("ok"):
            out_dir = (self.current_folder / "Analysis_Cache") if (self.current_folder and self.current_folder.is_dir()) else (self.data_root / "Exports")
            out_dir.mkdir(parents=True, exist_ok=True)
            for hl in res.get("highlights") or []:
                (out_dir / f"{hl['name']}.json").write_text(hl["plan_json"], encoding="utf-8")
            self._append_log(f"[HIGHLIGHT] Đã tách {res['count']} clip dọc 9:16 lưu tại {out_dir.name}!")
        return res

    def pro_youtube_package(self, raw_json: str) -> Dict[str, Any]:
        obj = _extract_json_object(raw_json, folder_path=self.current_folder)
        if obj is None:
            return {"ok": False, "error": "Chưa có kịch bản JSON hợp lệ trong tab Studio."}
        out_dir = (self.current_folder / "Analysis_Cache") if (self.current_folder and self.current_folder.is_dir()) else (self.data_root / "Exports")
        safe = re.sub(r"[^A-Za-z0-9_\-]+", "_", str(obj.get("project_name") or "EditorLo")).strip("_") or "EditorLo"
        out_p = out_dir / f"{safe}_youtube_package.txt"
        res = generate_youtube_package(obj, out_path=out_p)
        if res.get("ok"):
            self._append_log(f"[YOUTUBE] Đã xuất gói Chapters/Tiêu đề/Mô tả -> {out_p.name}")
        return res

    def pro_sync_multicam(self, primary_path: str, secondary_path: str) -> Dict[str, Any]:
        res = sync_multicam_audio(primary_path, secondary_path)
        if res.get("ok"):
            self._append_log(f"[SYNC] Độ lệch: {res['offset_ms']}ms (độ tin cậy {res['confidence_pct']}%)")
        return res

    def pro_export_xml(self, raw_json: str) -> Dict[str, Any]:
        obj = _extract_json_object(raw_json, folder_path=self.current_folder)
        if obj is None:
            return {"ok": False, "error": "Chưa có kịch bản JSON hợp lệ trong tab Studio."}
        out_dir = (self.current_folder / "Analysis_Cache") if (self.current_folder and self.current_folder.is_dir()) else (self.data_root / "Exports")
        safe = re.sub(r"[^A-Za-z0-9_\-]+", "_", str(obj.get("project_name") or "EditorLo")).strip("_") or "EditorLo"
        out_xml = out_dir / f"{safe}_timeline.xml"
        res = export_premiere_xml(obj, out_xml)
        if res.get("ok"):
            self._append_log(f"[XML] Đã xuất timeline DaVinci/Premiere -> {out_xml.name}")
        return res

    def ota_get_config(self) -> Dict[str, Any]:
        return {
            "ok": True,
            "version": APP_VERSION,
            "ota_repo": self.ota_repo,
            "ota_branch": self.ota_branch,
            "ota_token": self.ota_token,
            "ota_is_live": bool(os.environ.get("EDITORLO_LIVE_ROOT", "").strip()),
        }

    def ota_save_config(self, repo: str, branch: str = "main", token: str = "") -> Dict[str, Any]:
        self.ota_repo = str(repo or "").strip()
        self.ota_branch = str(branch or "main").strip() or "main"
        self.ota_token = str(token or "").strip()
        self._save_prefs({
            "ota_repo": self.ota_repo,
            "ota_branch": self.ota_branch,
            "ota_token": self.ota_token,
        })
        return {"ok": True, "ota_repo": self.ota_repo, "ota_branch": self.ota_branch}

    def ota_check_update(self, repo: str = "", branch: str = "", token: str = "") -> Dict[str, Any]:
        r_repo = str(repo or self.ota_repo or "").strip()
        r_br = str(branch or self.ota_branch or "main").strip() or "main"
        r_tok = str(token if token != "" else self.ota_token).strip()
        if not r_repo:
            return {"ok": False, "error": "Hãy dán link repo GitHub của bạn (vd: https://github.com/ten-ban/Editor-Lo) trước khi kiểm tra."}
        res = check_for_update(r_repo, current_version=APP_VERSION, branch=r_br, token=r_tok)
        if res.get("ok"):
            self._append_log(
                f"[OTA] Hiện tại v{APP_VERSION} · GitHub v{res.get('remote_version')} "
                + ("-> CÓ BẢN MỚI!" if res.get("has_update") else "(đã mới nhất)")
            )
        return res

    def ota_apply_update(self, repo: str = "", branch: str = "", token: str = "") -> Dict[str, Any]:
        r_repo = str(repo or self.ota_repo or "").strip()
        r_br = str(branch or self.ota_branch or "main").strip() or "main"
        r_tok = str(token if token != "" else self.ota_token).strip()
        if not r_repo:
            return {"ok": False, "error": "Chưa có link repo GitHub."}
        self.ota_save_config(r_repo, r_br, r_tok)
        res = apply_ota_update(
            r_repo,
            branch=r_br,
            token=r_tok,
            progress_cb=lambda msg: self._append_log(f"[OTA] {msg}"),
        )
        if res.get("ok"):
            self._append_log(f"[OTA] Đã cập nhật thành công lên v{res.get('new_version')} ({res.get('files_updated')} file, kiểm tra {res.get('py_verified')} file Python OK)!")
        return res

    def ota_rollback(self) -> Dict[str, Any]:
        res = rollback_ota_update()
        if res.get("ok"):
            self._append_log(f"[OTA] {res.get('message')}")
        return res

    def get_mcp_config(self) -> Dict[str, Any]:
        """Return ready-to-paste MCP server config for Antigravity, Claude Code & Cursor."""
        try:
            cfg_json = get_mcp_client_config_json(self._python_exe(), ENGINE_DIR)
            plan_file = get_active_plan_file()
            return {
                "ok": True,
                "config_json": cfg_json,
                "active_plan_file": str(plan_file),
                "has_active_plan": plan_file.is_file(),
            }
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def sync_active_plan_for_mcp(self, raw_json: str) -> Dict[str, Any]:
        """Mirror current Studio timeline JSON to Documents/CAedit_Data/active_timeline_plan.json for MCP tools."""
        try:
            obj = _extract_json_object(raw_json, folder_path=self.current_folder)
            if obj is None:
                return {"ok": False, "error": "JSON timeline chưa hợp lệ."}
            pf = get_active_plan_file()
            pf.parent.mkdir(parents=True, exist_ok=True)
            pf.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
            return {"ok": True, "path": str(pf)}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def read_active_plan_from_mcp(self) -> Dict[str, Any]:
        """Load the latest timeline edits written by an external MCP client (Antigravity / Claude / Cursor)."""
        try:
            pf = get_active_plan_file()
            if not pf.is_file():
                return {"ok": False, "error": "Chưa có file timeline hoạt động từ MCP."}
            txt = pf.read_text(encoding="utf-8")
            obj = _extract_json_object(txt, folder_path=self.current_folder)
            if obj is None:
                return {"ok": False, "error": "File MCP timeline không hợp lệ."}
            pretty = json.dumps(obj, ensure_ascii=False, indent=2)
            with self._lock:
                self.generated_plan_json = pretty
                self.generated_plan_seq += 1
            return {"ok": True, "plan_json": pretty, "project_name": obj.get("project_name", "EditorLo_FCP_Project")}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def ota_relaunch(self) -> Dict[str, Any]:
        ok = spawn_relaunch_process()
        if ok:
            def _delayed_exit() -> None:
                time.sleep(0.45)
                try:
                    if self._window is not None:
                        self._window.destroy()
                except Exception:
                    pass
                os._exit(0)
            threading.Thread(target=_delayed_exit, daemon=True).start()
        return {"ok": ok}

    # ---- v2.7 Smart Workflow (Direction 1 + Direction 2) ----
    def pick_image_file(self) -> Dict[str, Any]:
        if self._window is None:
            return {"ok": False, "error": "Cửa sổ chưa sẵn sàng."}
        try:
            import webview  # type: ignore
            ft = ("Image Files (*.png;*.jpg;*.jpeg;*.webp)", "All files (*.*)")
            res = self._window.create_file_dialog(webview.OPEN_DIALOG, allow_multiple=False, file_types=ft)
            if not res or len(res) == 0:
                return {"ok": False, "cancelled": True}
            return {"ok": True, "path": str(res[0])}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def parse_quick_command(self, text: str) -> Dict[str, Any]:
        res = parse_voice_command(text)
        if res.get("ok"):
            self._append_log(f"[CMD] Nhận lệnh: {res.get('summary')}")
        return res

    def set_ref_role_asset(self, role: str, file_path: str = "", note: str = "") -> Dict[str, Any]:
        if role in ("color_image", "subject_image"):
            fp = str(file_path or "").strip()
            if fp and not Path(fp).is_file():
                return {"ok": False, "error": "File ảnh tham chiếu không tồn tại."}
            self.ref_roles[role] = fp
        elif role == "note":
            self.ref_roles["note"] = str(note or "").strip()
        elif role == "clear":
            self.ref_roles = {}
        self._save_prefs({"ref_roles": self.ref_roles})
        return {"ok": True, "ref_roles": dict(self.ref_roles)}

    def scan_top_broll(self, folder_path: str, mode: str = "review") -> Dict[str, Any]:
        fp = str(folder_path or (self.current_folder if self.current_folder else "")).strip()
        return scan_broll_candidates(fp, mode=mode)

    def save_top_broll_selection(self, folder_path: str, pinned: List[str], excluded: List[str]) -> Dict[str, Any]:
        fp = str(folder_path or (self.current_folder if self.current_folder else "")).strip()
        res = save_broll_selection(fp, pinned=pinned, excluded=excluded)
        if res.get("ok"):
            self._append_log(f"[B-ROLL] Đã lưu lựa chọn cảnh: {len(res['pinned'])} ghim Top Pick · {len(res['excluded'])} loại bỏ.")
        return res

    def tidy_storyboard_plan(self, raw_json: str) -> Dict[str, Any]:
        obj = _extract_json_object(raw_json, folder_path=self.current_folder)
        if obj is None:
            return {"ok": False, "error": "Chưa có kịch bản JSON hợp lệ để dọn gọn."}
        sel = load_broll_selection(str(self.current_folder)) if self.current_folder else {"pinned": [], "excluded": []}
        res = tidy_plan_segments(obj, excluded_files=sel.get("excluded") or [])
        if res.get("ok"):
            extra_notes = []
            try:
                from editorial_qc import apply_dead_weight_trim_to_plan, enrich_karaoke_keywords_and_key_layout
                cleaned_obj = json.loads(str(res["plan_json"]))
                cleaned_obj, dw_rep = apply_dead_weight_trim_to_plan(cleaned_obj)
                cleaned_obj, kw_n = enrich_karaoke_keywords_and_key_layout(cleaned_obj, enable_keyword_hl=True, enable_key_layout=False)
                res["plan_json"] = json.dumps(cleaned_obj, ensure_ascii=False, indent=2)
                if dw_rep.get("removed_segments") or dw_rep.get("cleaned_captions"):
                    extra_notes.append(f"Lọc mỡ thừa: -{dw_rep.get('removed_segments', 0)} cảnh, sửa {dw_rep.get('cleaned_captions', 0)} câu")
                if kw_n:
                    extra_notes.append(f"Tô {kw_n} từ khóa")
            except Exception:
                pass
            if extra_notes:
                res["summary"] = str(res.get("summary") or "") + " · " + " · ".join(extra_notes)
            with self._lock:
                self.generated_plan_json = str(res["plan_json"])
                self.generated_plan_seq += 1
            self._append_log(f"[TIDY] {res['summary']}")
        return res

    def run_auto_qc(self, raw_json: str) -> Dict[str, Any]:
        obj = _extract_json_object(raw_json, folder_path=self.current_folder)
        if obj is None:
            return {"ok": False, "error": "Chưa có kịch bản JSON hợp lệ để kiểm tra Auto-QC."}
        try:
            from editorial_qc import run_timeline_auto_qc
            res = run_timeline_auto_qc(obj, source_dir=str(self.current_folder or ""))
            self._append_log(f"[AUTO-QC] {res.get('summary_vi', '')}")
            return res
        except Exception as exc:
            return {"ok": False, "error": f"Lỗi chạy Auto-QC: {exc}"}

    def auto_fix_qc_and_dead_weight(self, raw_json: str) -> Dict[str, Any]:
        obj = _extract_json_object(raw_json, folder_path=self.current_folder)
        if obj is None:
            return {"ok": False, "error": "Chưa có kịch bản JSON hợp lệ để sửa tự động."}
        try:
            from editorial_qc import auto_fix_timeline_qc
            fixed, qc_rep = auto_fix_timeline_qc(obj, source_dir=str(self.current_folder or ""))
            plan_json = json.dumps(fixed, ensure_ascii=False, indent=2)
            with self._lock:
                self.generated_plan_json = plan_json
                self.generated_plan_seq += 1
            fixes = qc_rep.get("fixes_applied") or []
            msg = " · ".join(fixes) if fixes else "Timeline đã sạch chuẩn, không cần sửa thêm."
            self._append_log(f"[AUTO-QC FIX] {msg} -> {qc_rep.get('summary_vi', '')}")
            return {"ok": True, "plan_json": plan_json, "qc": qc_rep, "summary": msg}
        except Exception as exc:
            return {"ok": False, "error": f"Lỗi sửa Auto-QC: {exc}"}

    def apply_key_layout_and_keywords(self, raw_json: str, enable_key_layout: bool = True, main_key: str = "") -> Dict[str, Any]:
        obj = _extract_json_object(raw_json, folder_path=self.current_folder)
        if obj is None:
            return {"ok": False, "error": "Chưa có kịch bản JSON hợp lệ."}
        try:
            from editorial_qc import enrich_karaoke_keywords_and_key_layout
            enriched, kw_n = enrich_karaoke_keywords_and_key_layout(
                obj, enable_keyword_hl=True, enable_key_layout=bool(enable_key_layout), main_key=str(main_key or "")
            )
            plan_json = json.dumps(enriched, ensure_ascii=False, indent=2)
            with self._lock:
                self.generated_plan_json = plan_json
                self.generated_plan_seq += 1
            msg = (
                f"Đã bật Key Layout (Main Key trên + Sub Key dưới) & tô {kw_n} từ khóa Karaoke."
                if enable_key_layout
                else f"Đã tắt Key Layout & giữ tô {kw_n} từ khóa Karaoke."
            )
            self._append_log(f"[KEY-LAYOUT] {msg}")
            return {"ok": True, "plan_json": plan_json, "keywords_count": kw_n, "summary": msg}
        except Exception as exc:
            return {"ok": False, "error": f"Lỗi Key Layout: {exc}"}

    def get_editorial_receipt(self, raw_json: str) -> Dict[str, Any]:
        obj = _extract_json_object(raw_json, folder_path=self.current_folder)
        if obj is None:
            return {"ok": False, "error": "Kịch bản JSON chưa hợp lệ."}
        rec = obj.get("editorial_receipt")
        if isinstance(rec, dict) and rec.get("logic_score") is not None:
            return {"ok": True, "receipt": rec}
        try:
            _, meta = refine_director_plan(
                obj,
                analysis_data=None,
                mode=str(obj.get("mode") or "review"),
                sfx_mode=self.sfx_mode,
                source_dir=str(self.current_folder or ""),
            )
            return {"ok": True, "receipt": meta.get("receipt") or {}}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def get_skydive_playbook(self) -> Dict[str, Any]:
        return {"ok": True, "text": build_skydive_playbook(APP_VERSION)}

    def run_auto_chain(self, opts: Dict[str, Any]) -> Dict[str, Any]:
        """1-Click Auto Chain: runs Smart Edit Engine (Gemini + Guardrail or Offline) -> Auto-QC -> Exports."""
        if self.is_running:
            return {"ok": False, "error": "Đang có tiến trình chạy."}

        folder_path = str(opts.get("folder_path") or (self.current_folder if self.current_folder else "")).strip()
        mode = str(opts.get("mode") or "review").strip()
        brief = str(opts.get("brief") or "").strip()
        theme_pack_id = str(opts.get("theme_pack_id") or "auto").strip()
        no_script_mode = bool(opts.get("no_script_mode", False))
        raw_existing_json = str(opts.get("raw_json") or "").strip()

        do_ai = bool(opts.get("do_ai", True))
        do_tidy = bool(opts.get("do_tidy", True))
        do_capcut = bool(opts.get("do_capcut", True))
        do_mp4 = bool(opts.get("do_mp4", False))
        do_lufs = bool(opts.get("do_lufs", True))
        do_highlights = bool(opts.get("do_highlights", True))
        do_youtube = bool(opts.get("do_youtube", True))
        do_xml = bool(opts.get("do_xml", True))
        grade_mode = str(opts.get("grade_mode") or "auto").strip()
        caption_style = str(opts.get("caption_style") or "2word_auto").strip()

        src = Path(folder_path) if folder_path else None
        if do_ai:
            if not src or not src.is_dir():
                return {"ok": False, "error": "Chưa chọn thư mục footage hợp lệ ở tab Studio."}
        elif not raw_existing_json:
            return {"ok": False, "error": "Chưa có kịch bản JSON ở tab Studio (hãy bật bước 'Dựng thông minh' hoặc dán JSON trước)."}

        step_count = sum(1 for f in (do_ai, do_tidy, do_capcut, do_mp4, do_highlights, do_youtube, do_xml) if f)
        self.is_running = True
        self._cancel_requested = False
        self.last_error = ""
        self.agent_status = "RUNNING"
        self.agent_status_note = "Đang chạy Auto Chain..."
        self.last_chain_report = ""
        self.progress_current = 0
        self.progress_total = max(1, step_count)
        self.current_phase = "Khởi động Chạy chuỗi 1 chạm (Auto Chain)..."
        self.current_stage = f"Tổng cộng {step_count} bước tự động"
        if src and src.is_dir():
            self.current_folder = src

        def _chain_worker() -> None:
            tmp_plan: Optional[Path] = None
            report: List[str] = []
            step_done = 0
            try:
                plan_obj: Optional[Dict[str, Any]] = None
                plan_json_str = raw_existing_json
                export_env = self._build_env(theme_pack_id)
                export_env["CAEDIT_LIVE_FROM_GUI"] = "1"
                if do_lufs:
                    export_env["EDITORLO_VOICE_CLEAN"] = "1"

                # Step A: Analyze (if needed) + Gemini Director or Offline Smart Edit Engine
                if do_ai and src is not None:
                    cache_dir = src / "Analysis_Cache"
                    cache_dir.mkdir(parents=True, exist_ok=True)
                    out_json = cache_dir / f"analysis_{mode}.json"
                    if not out_json.is_file():
                        self.current_phase = "Auto Chain · Phân tích footage cục bộ"
                        self.current_stage = "Quét nhanh nguồn video & giọng nói..."
                        style_path = get_style_profiles_dir() / STYLE_FILE_MAP.get(mode, "EROS_Style_Review.json")
                        if not style_path.is_file():
                            style_path = APP_ROOT / "Workspace" / "Style_Profiles" / STYLE_FILE_MAP.get(mode, "EROS_Style_Review.json")
                        cmd = [
                            self._python_exe(), "-u",
                            str(ENGINE_DIR / "pipeline.py"),
                            "--source", str(src),
                            "--mode", mode,
                            "--style", str(style_path),
                            "--out", str(out_json),
                            "--luts-dir", str(get_luts_dir()),
                            "--lang", "auto",
                        ]
                        if self.fast_scan:
                            cmd.append("--skip-local-vlm")
                        if brief:
                            cmd.extend(["--brief", brief])
                        export_env["EDITORLO_SKIP_LOCAL_VLM"] = "1" if self.fast_scan else "0"
                        export_env["EDITORLO_FAST_SCAN"] = "1" if self.fast_scan else "0"
                        rc = self._run_subprocess_streaming(cmd, export_env, parse_pipeline=True)
                        if self._cancel_requested:
                            self.agent_status = "READY"
                            return
                        if rc != 0:
                            raise RuntimeError(f"Phân tích footage lỗi (mã {rc}).")
                    self._sync_log_status_from_file(out_json)
                    self.contact_sheets = sorted(str(s) for s in cache_dir.glob("director_contact_sheet*.jpg")) if cache_dir.is_dir() else []

                    do_judge_chain = bool(opts.get("do_judge", self.judge_2pass))
                    if self.gemini_api_key.strip():
                        self.current_phase = "Auto Chain · Đạo diễn Gemini + Smart Guardrail"
                        try:
                            plan_obj = self._run_v3_gemini_director_pipeline(
                                src=src,
                                cache_dir=cache_dir,
                                out_json=out_json,
                                mode=mode,
                                brief=brief,
                                theme_pack_id=theme_pack_id,
                                no_script_mode=no_script_mode,
                                do_judge=do_judge_chain,
                            )
                        except Exception as gem_exc:
                            if self._cancel_requested:
                                self.agent_status = "READY"
                                return
                            self._append_log(f"[WARN] Gemini lỗi ({str(gem_exc)[:80]}) -> chuyển Smart Edit Engine cục bộ.")
                            plan_obj = None

                    if plan_obj is None and not self._cancel_requested:
                        self.current_phase = "Auto Chain · Smart Edit Engine cục bộ"
                        self.current_stage = "Chọn take tốt nhất, cắt đúng câu, B-roll khớp từ khóa..."
                        plan_obj = self._run_offline_smart_editor(
                            src=src,
                            cache_dir=cache_dir,
                            out_json=out_json,
                            mode=mode,
                            brief=brief,
                            theme_pack_id=theme_pack_id,
                        )
                    if plan_obj is None or self._cancel_requested:
                        self.agent_status = "READY"
                        return
                    rec_sum = (plan_obj.get("editorial_receipt") or {}).get("summary_vi") or ""
                    if rec_sum:
                        report.append(f"[OK] {rec_sum}")
                    plan_json_str = json.dumps(plan_obj, ensure_ascii=False, indent=2)
                    with self._lock:
                        self.generated_plan_json = plan_json_str
                        self.generated_plan_seq += 1
                    step_done += 1
                    self.progress_current = step_done
                    report.append(f"[OK] Đã dựng kịch bản thông minh: {plan_obj.get('project_name')}")
                else:
                    plan_obj = _extract_json_object(plan_json_str, folder_path=src)
                    if plan_obj is None:
                        raise RuntimeError("Kịch bản JSON hiện tại không hợp lệ.")

                # Step B: Tidy up Storyboard + Auto-QC Fix
                if do_tidy and not self._cancel_requested:
                    self.current_phase = "Auto Chain · Dọn take + Auto-QC"
                    self.current_stage = "Lọc cảnh trùng, từ đệm, kiểm cắt cụt chữ..."
                    sel = load_broll_selection(str(src)) if (src and src.is_dir()) else {"pinned": [], "excluded": []}
                    t_res = tidy_plan_segments(plan_obj, excluded_files=sel.get("excluded") or [])
                    if t_res.get("ok"):
                        plan_obj = t_res["plan"]
                        try:
                            from editorial_qc import auto_fix_timeline_qc
                            plan_obj, qc_r = auto_fix_timeline_qc(plan_obj, source_dir=str(src or ""))
                            report.append(f"[OK] Auto-QC: {qc_r.get('score', 100)}/100")
                        except Exception:
                            pass
                        plan_json_str = json.dumps(plan_obj, ensure_ascii=False, indent=2)
                        with self._lock:
                            self.generated_plan_json = plan_json_str
                            self.generated_plan_seq += 1
                        report.append(f"[OK] {t_res['summary']}")
                    step_done += 1
                    self.progress_current = step_done

                out_dir = (src / "Analysis_Cache") if (src and src.is_dir()) else (self.data_root / "Exports")
                out_dir.mkdir(parents=True, exist_ok=True)
                proj_safe = re.sub(r"[^A-Za-z0-9_\-]+", "_", str(plan_obj.get("project_name") or "EditorLo_Project")).strip("_") or "EditorLo_Project"
                tmp_plan = Path(tempfile.gettempdir()) / f"editorlo_chain_plan_{os.getpid()}.json"
                tmp_plan.write_text(plan_json_str, encoding="utf-8")

                # Step C: Export Final Cut Pro (.fcpxml)
                if do_capcut and not self._cancel_requested:
                    self.current_phase = "Auto Chain · Xuất dự án Final Cut Pro (.fcpxml)"
                    self.current_stage = f"Tạo {proj_safe}.fcpxml..."
                    out_root = get_fcp_projects_root()
                    os.environ["EDITORLO_SFX_MODE"] = self.sfx_mode
                    os.environ["EDITORLO_SFX_PEAK_ALIGN"] = "1" if self.sfx_peak_align else "0"
                    fcp_res = build_fcpxml_project(
                        plan=plan_obj,
                        output_root=out_root,
                        font_override=self.font_override,
                        text_contrast=self.text_contrast,
                        save_snapshot=True,
                    )
                    self.last_fcpxml_path = str(fcp_res["fcpxml_path"])
                    try:
                        shutil.copy2(self.last_fcpxml_path, out_dir / Path(self.last_fcpxml_path).name)
                    except Exception:
                        pass
                    self.export_seq += 1
                    try:
                        self._write_session_md(plan_obj, capcut_draft_name=proj_safe)
                    except Exception:
                        pass
                    step_done += 1
                    self.progress_current = step_done
                    report.append(f"[OK] Đã xuất Final Cut Pro (.fcpxml): {self.last_fcpxml_path}")

                # Step D: Optional MP4 render with -14 LUFS voice cleanup
                if do_mp4 and not self._cancel_requested:
                    self.current_phase = "Auto Chain · Xuất MP4 (Lọc ồn -14 LUFS)"
                    out_mp4 = out_dir / f"{proj_safe}_EditorLo_final.mp4"
                    mp4_cmd = [
                        self._python_exe(), "-u",
                        str(ENGINE_DIR / "videouse_render.py"),
                        "--plan", str(tmp_plan),
                        "--out", str(out_mp4),
                        "--grade", grade_mode,
                        "--captions", caption_style,
                    ]
                    if do_lufs:
                        mp4_cmd.append("--voice-clean")
                    rc3 = self._run_subprocess_streaming(mp4_cmd, export_env, parse_pipeline=True)
                    if rc3 == 0 and out_mp4.is_file():
                        self.mp4_export_seq += 1
                        self.last_mp4_path = str(out_mp4)
                        report.append(f"[OK] Đã xuất MP4: {out_mp4}")
                    else:
                        report.append(f"[WARN] Xuất MP4 lỗi (mã {rc3})")
                    step_done += 1
                    self.progress_current = step_done

                # Step E: Extract 9:16 Highlights
                if do_highlights and not self._cancel_requested:
                    self.current_phase = "Auto Chain · Tách Highlight dọc 9:16"
                    h_res = extract_highlights_16_to_916(plan_obj, max_highlights=3, target_sec=45)
                    if h_res.get("ok"):
                        for hl in h_res.get("highlights") or []:
                            (out_dir / f"{hl['name']}.json").write_text(hl["plan_json"], encoding="utf-8")
                        report.append(f"[OK] Đã tách {h_res['count']} clip Highlight 9:16 -> {out_dir}")
                    else:
                        report.append(f"[INFO] Tách 9:16: {h_res.get('error')}")
                    step_done += 1
                    self.progress_current = step_done

                # Step F: YouTube Upload Package
                if do_youtube and not self._cancel_requested:
                    self.current_phase = "Auto Chain · Tạo gói đăng YouTube"
                    yt_p = out_dir / f"{proj_safe}_youtube_package.txt"
                    y_res = generate_youtube_package(plan_obj, out_path=yt_p)
                    if y_res.get("ok"):
                        report.append(f"[OK] Gói YouTube ({y_res['chapters_count']} chương): {yt_p}")
                    step_done += 1
                    self.progress_current = step_done

                # Step G: Premiere / DaVinci XML
                if do_xml and not self._cancel_requested:
                    self.current_phase = "Auto Chain · Xuất Timeline .XML"
                    xml_p = out_dir / f"{proj_safe}_timeline.xml"
                    x_res = export_premiere_xml(plan_obj, xml_p)
                    if x_res.get("ok"):
                        report.append(f"[OK] Timeline XML (DaVinci/Premiere): {xml_p}")
                    step_done += 1
                    self.progress_current = step_done

                self.last_chain_report = "\n".join(report)
                self.agent_status = "DONE"
                self.agent_status_note = f"Auto Chain hoàn tất ({step_done}/{self.progress_total} bước)"
                self.current_phase = "HOÀN TẤT · Auto Chain đã xử lý xong toàn bộ!"
                self.current_stage = f"Xong {step_done} bước — sẵn sàng mở CapCut hoặc DaVinci"
                self._append_log("[AUTO-CHAIN] HOÀN TẤT:\n" + self.last_chain_report)
            except Exception as exc:
                self.last_error = str(exc)
                self.agent_status = "NEEDS_REVIEW"
                self.agent_status_note = str(exc)[:120]
                self.last_chain_report = "\n".join(report + [f"[LỖI] {exc}"])
                self.current_phase = "CẦN KIỂM TRA · Auto Chain gặp lỗi"
                self.current_stage = str(exc)[:140]
                self._append_log(f"[AUTO-CHAIN ERROR] {exc}")
            finally:
                if tmp_plan is not None:
                    tmp_plan.unlink(missing_ok=True)
                self.active_proc = None
                self.is_running = False

        threading.Thread(target=_chain_worker, daemon=True).start()
        return {"ok": True, "steps": step_count}

    def pro_sfx_summary(self, force_reload: bool = False) -> Dict[str, Any]:
        return get_sfx_library_summary(force_reload=bool(force_reload))

    def pro_sfx_import_folder(self) -> Dict[str, Any]:
        p = self.pick_any_folder()
        if not p.get("ok") or not p.get("path"):
            return p
        res = import_sfx_source(p["path"])
        if res.get("ok"):
            self._append_log(
                f"[SFX] Nhập kho cá nhân xong: +{res['added']} mẫu mới ({res['ready']} sẵn sàng, {res['review']} cần duyệt, {res['duplicates']} trùng, bỏ qua {res['long_skipped']} file >8s)."
            )
        return res

    def pro_sfx_import_file(self) -> Dict[str, Any]:
        p = self.pick_any_file("audio")
        if not p.get("ok") or not p.get("path"):
            return p
        res = import_sfx_source(p["path"])
        if res.get("ok"):
            self._append_log(f"[SFX] Nhập file SFX xong: +{res['added']} mẫu ({res['ready']} sẵn sàng).")
        return res

    def pro_sfx_open_packs_dir(self) -> Dict[str, Any]:
        d = get_sfx_packs_dir()
        d.mkdir(parents=True, exist_ok=True)
        return self.open_path(str(d))

    def open_project_md(self) -> Dict[str, Any]:
        candidates = []
        if self.last_project_md:
            candidates.append(Path(self.last_project_md))
        if self.current_folder:
            candidates.append(self.current_folder / "Analysis_Cache" / "project.md")
        for p in candidates:
            if p.is_file():
                return self.open_path(str(p))
        return {"ok": False, "error": "Chưa có file project.md (hãy xuất CapCut hoặc MP4 trước)."}

    def export_mp4_videouse(
        self,
        raw_json: str,
        grade_mode: str = "auto",
        caption_style: str = "2word_auto",
        dual_no_sfx: Optional[bool] = None,
        layout_mode: str = "",
        skin_smooth: Optional[bool] = None,
        custom_grade_vf: str = "",
    ) -> Dict[str, Any]:
        if self.is_running:
            return {"ok": False, "error": "Đang có tiến trình chạy."}
        obj = _extract_json_object(raw_json, folder_path=self.current_folder)
        if obj is None:
            return {"ok": False, "error": "JSON chưa hợp lệ hoặc thiếu trường 'timeline'."}

        proj = re.sub(r"[^A-Za-z0-9_\-]+", "_", str(obj.get("project_name") or "EditorLo_Project")).strip("_") or "EditorLo_Project"
        out_dir = (self.current_folder / "Analysis_Cache") if (self.current_folder and self.current_folder.is_dir()) else (self.data_root / "Exports")
        out_dir.mkdir(parents=True, exist_ok=True)
        out_mp4 = out_dir / f"{proj}_EditorLo_final.mp4"

        use_dual = self.dual_no_sfx if dual_no_sfx is None else bool(dual_no_sfx)
        use_layout = str(layout_mode or self.layout_mode or "fullscreen").strip().lower()
        use_smooth = self.skin_smooth if skin_smooth is None else bool(skin_smooth)
        use_grade_vf = str(custom_grade_vf or self.matched_color_vf or "").strip()

        tmp_plan = Path(tempfile.gettempdir()) / f"editorlo_mp4_plan_{os.getpid()}.json"
        tmp_plan.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")

        cmd = [
            self._python_exe(), "-u",
            str(ENGINE_DIR / "videouse_render.py"),
            "--plan", str(tmp_plan),
            "--out", str(out_mp4),
            "--grade", str(grade_mode or "auto"),
            "--captions", str(caption_style or "2word_auto"),
        ]
        if self.voice_clean:
            cmd.append("--voice-clean")
        if use_dual:
            cmd.append("--dual-no-sfx")
        if use_layout in ("fullscreen", "split_916"):
            cmd.extend(["--layout-mode", use_layout])
        if use_smooth:
            cmd.append("--skin-smooth")
        if use_grade_vf and str(grade_mode) == "ref_match":
            cmd.extend(["--custom-grade-vf", use_grade_vf])

        self.is_running = True
        self.progress_current = 0
        self.progress_total = 0
        self.current_phase = "Đang xuất MP4 (v3.7)..."
        self.current_stage = f"Màu {grade_mode} · Bố cục {use_layout} · Phụ đề {caption_style}"
        self._append_log(f"[VIDEO-USE] Bắt đầu render MP4 -> {out_mp4.name}")

        def _worker() -> None:
            try:
                export_env = self._build_env("auto")
                rc = self._run_subprocess_streaming(cmd, export_env, parse_pipeline=True)
                if rc == 0 and out_mp4.is_file():
                    self.last_mp4_path = str(out_mp4)
                    self.last_project_md = str(out_mp4.parent / "project.md")
                    self.last_error = ""
                    # Run automatic Post-Render Video QA (black frames, frozen frames, luma, peak)
                    try:
                        from editorial_qc import run_post_render_video_qa
                        qa_sheet = str(out_mp4.parent / f"{out_mp4.stem}_qa_sheet.jpg")
                        qa_rep = run_post_render_video_qa(str(out_mp4), out_contact_sheet=qa_sheet)
                        self.last_post_qa = qa_rep
                        self._append_log(f"[POST-QA] {qa_rep.get('summary_vi', '')}")
                    except Exception as qa_exc:
                        self._append_log(f"[WARN] Bỏ qua hậu kiểm MP4 ({qa_exc})")
                    self.mp4_export_seq += 1
                    self.agent_status = "DONE"
                    self.agent_status_note = f"Đã xuất {out_mp4.name}"
                    self.current_phase = "Xuất MP4 hoàn tất"
                    self.current_stage = out_mp4.name
                    self._append_log(f"[OK] Đã xuất MP4 thành công: {out_mp4}")
                else:
                    self.last_error = f"Xuất MP4 lỗi (mã {rc})"
                    self.current_phase = "Xuất MP4 lỗi"
                    self._append_log(f"[ERROR] Xuất MP4 lỗi (mã {rc})")
            except Exception as exc:
                self.last_error = str(exc)
                self._append_log(f"[ERROR] Lỗi xuất MP4: {exc}")
            finally:
                tmp_plan.unlink(missing_ok=True)
                self.active_proc = None
                self.is_running = False

        threading.Thread(target=_worker, daemon=True).start()
        return {"ok": True}

    def export_hook_gif_from_plan(self, raw_json: str = "") -> Dict[str, Any]:
        """Export a crisp <2MB animated Hook GIF (3.8s) from the rendered MP4 or first A-Roll Hook."""
        try:
            from videouse_render import export_hook_gif
            src_mp4: Optional[Path] = None
            start_s = 0.0
            dur_s = 3.8
            proj = "EditorLo_Hook"
            if self.last_mp4_path and Path(self.last_mp4_path).is_file():
                src_mp4 = Path(self.last_mp4_path)
                proj = src_mp4.stem
            else:
                obj = _extract_json_object(raw_json, folder_path=self.current_folder)
                if obj and isinstance(obj.get("timeline"), dict):
                    proj = re.sub(r"[^A-Za-z0-9_\-]+", "_", str(obj.get("project_name") or proj)).strip("_") or proj
                    vsegs = obj["timeline"].get("video_segments") or []
                    aroll = next((v for v in vsegs if str(v.get("track") or "a_roll") != "b_roll"), vsegs[0] if vsegs else None)
                    if aroll and aroll.get("file_path") and Path(str(aroll["file_path"])).is_file():
                        src_mp4 = Path(str(aroll["file_path"]))
                        start_s = max(0.0, float(aroll.get("in_ms") or 0) / 1000.0)
                        out_s = float(aroll.get("out_ms") or 0) / 1000.0
                        if out_s > start_s + 0.8:
                            dur_s = min(4.2, max(1.5, out_s - start_s))
            if src_mp4 is None:
                return {"ok": False, "error": "Chưa có video MP4 hoặc cảnh Hook hợp lệ để xuất GIF."}
            out_dir = (self.current_folder / "Analysis_Cache") if (self.current_folder and self.current_folder.is_dir()) else (self.data_root / "Exports")
            out_gif = out_dir / f"{proj}_Hook.gif"
            res = export_hook_gif(src_mp4, out_gif, start_s=start_s, duration_s=dur_s)
            if res.get("ok"):
                self._append_log(f"[GIF] Đã xuất GIF Hook ({res['size_kb']} KB · {res['width']}px · {res['fps']}fps) -> {out_gif.name}")
            return res
        except Exception as exc:
            return {"ok": False, "error": f"Lỗi xuất GIF Hook: {exc}"}

    def match_color_reference(self, ref_path: str = "", sample_clip_path: str = "") -> Dict[str, Any]:
        """v3.7 LUT-free 3-option color reference matcher (Nhe / Can bang / Dam)."""
        try:
            from color_matcher import generate_color_match_options
            rp = str(ref_path or self.ref_roles.get("color_image") or "").strip()
            if not rp:
                return {"ok": False, "error": "Chưa có ảnh màu mẫu. Hãy bấm + Ảnh Màu trước."}
            sp = str(sample_clip_path or "").strip()
            if not sp and self.current_folder and self.current_folder.is_dir():
                for f in sorted(self.current_folder.iterdir()):
                    if f.is_file() and f.suffix.lower() in VIDEO_EXTS:
                        sp = str(f)
                        break
            if not sp:
                return {"ok": False, "error": "Hãy chọn thư mục chứa video trước khi khớp 3 màu."}
            res = generate_color_match_options(rp, sp)
            if res.get("ok"):
                self._append_log(f"[COLOR] Đã tạo 3 phương án khớp màu từ {Path(rp).name} (không cần LUT).")
            return res
        except Exception as exc:
            return {"ok": False, "error": f"Lỗi khớp màu: {exc}"}

    def apply_matched_color_grade(self, level: str, ffmpeg_filter: str) -> Dict[str, Any]:
        """Persist chosen LUT-free matched FFmpeg grade filter for MP4 exports."""
        vf = str(ffmpeg_filter or "").strip()
        if not vf:
            return {"ok": False, "error": "Chuỗi bộ lọc màu trống."}
        self.matched_color_vf = vf
        self._save_prefs({"matched_color_vf": vf})
        self._append_log(f"[COLOR] Đã áp dụng tông màu khớp mẫu ({level}).")
        return {"ok": True, "level": level, "ffmpeg_filter": vf}

    def fetch_stock_broll(self, folder_path: str = "", query: str = "", count: int = 3, aspect: str = "9:16") -> Dict[str, Any]:
        """v3.7 Optional free Pexels / Pixabay vertical stock B-roll downloader."""
        try:
            from stock_broll import fetch_stock_broll_clips
            fp = str(folder_path or (self.current_folder if self.current_folder else "")).strip()
            if not fp:
                return {"ok": False, "error": "Hãy chọn thư mục dự án trước."}
            q = str(query or Path(fp).name).strip()
            res = fetch_stock_broll_clips(
                fp, q,
                pexels_key=self.pexels_api_key,
                pixabay_key=self.pixabay_api_key,
                count=max(1, min(6, int(count or 3))),
                aspect=str(aspect or "9:16"),
            )
            if res.get("ok"):
                self._append_log(f"[STOCK] Đã tải {res['count']} clip B-Roll miễn phí ({res['query_en']}).")
            return res
        except Exception as exc:
            return {"ok": False, "error": f"Lỗi tải Stock B-Roll: {exc}"}

    def pro_isolate_voice_bgm(self, media_path: str = "") -> Dict[str, Any]:
        """v3.7 (C5) Separate vocal & background music into two 48kHz WAV stems."""
        try:
            from audio_vad import isolate_voice_and_bgm
            mp = str(media_path or "").strip()
            if not mp and self._window is not None:
                picked = self._window.create_file_dialog(
                    webview.OPEN_DIALOG,
                    allow_multiple=False,
                    file_types=("Media Files (*.mp4;*.mov;*.wav;*.mp3;*.m4a)", "All Files (*.*)"),
                )
                if picked:
                    mp = str(picked[0])
            if not mp:
                return {"ok": False, "error": "Đã hủy chọn file media."}
            out_dir = str(Path(mp).parent / "Isolated_Audio")
            res = isolate_voice_and_bgm(mp, out_dir=out_dir)
            if res.get("ok"):
                self._append_log(f"[ISOLATE] Tách thành công ({res.get('engine')}): vocal + bgm -> {out_dir}")
            return res
        except Exception as exc:
            return {"ok": False, "error": f"Lỗi tách giọng & nhạc nền: {exc}"}

    def apply_timestamp_feedback_command(self, raw_json: str, command_text: str) -> Dict[str, Any]:
        """
        v3.7 Parse & apply structured Vietnamese feedback syntax directly on timeline JSON:
          - "Cảnh 2 cắt bớt 1s" / "Canh 2 cat bot 0.5s"
          - "Cảnh 3 xóa" / "Giây 8 xóa cảnh"
          - "Cảnh 1 đổi chữ <nội dung mới>"
        """
        obj = _extract_json_object(raw_json, folder_path=self.current_folder)
        if obj is None:
            return {"ok": False, "error": "Chưa có kịch bản JSON hợp lệ để sửa theo lệnh."}
        tl = obj.get("timeline") or {}
        vsegs = tl.get("video_segments") or []
        if not vsegs:
            return {"ok": False, "error": "Timeline chưa có cảnh nào."}

        raw_cmd = str(command_text or "").strip()
        low = raw_cmd.lower()

        # Resolve target segment index either by "cảnh N" or "giây T"
        target_idx = -1
        m_sc = re.search(r"(?:cảnh|canh|scene)\s*#?(\d+)", low)
        m_sec = re.search(r"(?:giây|giay|sec)\s*(\d+(?:[.,]\d+)?)", low)
        if m_sc:
            target_idx = int(m_sc.group(1)) - 1
        elif m_sec:
            t_ms = int(round(float(m_sec.group(1).replace(",", ".")) * 1000.0))
            for i, seg in enumerate(vsegs):
                st = int(seg.get("timeline_start_ms") or 0)
                spd = max(0.25, float(seg.get("speed") or 1.0))
                dur = int(round((int(seg.get("out_ms") or 0) - int(seg.get("in_ms") or 0)) / spd))
                if st <= t_ms < st + dur:
                    target_idx = i
                    break

        if not (0 <= target_idx < len(vsegs)):
            return {"ok": False, "matched": False, "error": "Không tìm thấy cảnh tương ứng."}

        seg = vsegs[target_idx]
        msg = ""

        # Action 1: Delete scene
        if any(k in low for k in ("xóa", "xoa", "bỏ", "bo ", "delete", "remove")):
            if seg.get("locked"):
                return {"ok": False, "matched": True, "error": f"Cảnh #{target_idx + 1} đang khóa."}
            vsegs.pop(target_idx)
            msg = f"Đã xóa Cảnh #{target_idx + 1} & dồn khít timeline."
        # Action 2: Trim duration ("cắt bớt 1s" / "rút 0.5s")
        elif any(k in low for k in ("cắt", "cat", "rút", "rut", "trim")):
            m_amt = re.search(r"(?:bớt|bot|rút|rut|giảm|giam|trim)\s*(\d+(?:[.,]\d+)?)\s*(?:s|giây|giay)?", low)
            trim_ms = int(round(float((m_amt.group(1) if m_amt else "1").replace(",", ".")) * 1000.0))
            in_m = int(seg.get("in_ms") or 0)
            out_m = int(seg.get("out_ms") or 0)
            new_out = max(in_m + 450, out_m - trim_ms)
            seg["out_ms"] = new_out
            msg = f"Đã cắt bớt {((out_m - new_out) / 1000.0):.1f}s khỏi Cảnh #{target_idx + 1}."
        # Action 3: Replace subtitle text ("Cảnh 1 đổi chữ Xin chào...")
        elif any(k in low for k in ("đổi chữ", "doi chu", "sửa chữ", "sua chu")):
            m_txt = re.search(r"(?:đổi chữ|doi chu|sửa chữ|sua chu)\s+(.+)$", raw_cmd, re.IGNORECASE)
            if m_txt:
                new_t = m_txt.group(1).strip().strip('"').strip("'")
                st_m = int(seg.get("timeline_start_ms") or 0)
                t_list = tl.get("text_segments") or []
                for ts in t_list:
                    ts_st = int(ts.get("start_ms") or ts.get("timeline_start_ms") or 0)
                    if abs(ts_st - st_m) <= 600:
                        ts["text"] = new_t
                        break
                seg["transcript"] = new_t
                msg = f"Đã đổi chữ Cảnh #{target_idx + 1} thành: {new_t}"
            else:
                return {"ok": False, "matched": True, "error": "Chưa ghi nội dung chữ mới."}
        else:
            return {"ok": False, "matched": False, "error": "Chưa nhận diện hành động (hỗ trợ: xóa, cắt bớt Xs, đổi chữ ...)."}

        # Contiguously repack A-roll timeline_start_ms
        cur = 0
        for s in vsegs:
            if (s.get("track") or "a_roll") != "b_roll":
                spd = max(0.25, float(s.get("speed") or 1.0))
                d = max(350, int(round((int(s.get("out_ms") or 0) - int(s.get("in_ms") or 0)) / spd)))
                s["timeline_start_ms"] = cur
                cur += d

        new_json = json.dumps(obj, ensure_ascii=False, indent=2)
        with self._lock:
            self.generated_plan_json = new_json
            self.generated_plan_seq += 1
        self._append_log(f"[FEEDBACK] {msg}")
        return {"ok": True, "matched": True, "summary": msg, "plan_json": new_json}


def main() -> None:
    try:
        _ensure_webview2_if_missing()
        bridge = CAeditBridge()
        ui_html = APP_ROOT / "Windows" / "ui" / "index.html"
        if not ui_html.is_file() and hasattr(sys, "_MEIPASS"):
            ui_html = Path(sys._MEIPASS) / "Windows" / "ui" / "index.html"  # type: ignore[attr-defined]
        if not ui_html.is_file():
            _show_win_error("Editor Lỏ - Thiếu giao diện", f"Không tìm thấy file giao diện tại:\n{ui_html}")
            return
        try:
            import webview  # type: ignore
            win = webview.create_window(
                f"Editor Lỏ FCP v{APP_VERSION} — AI Auto-Editor for Final Cut Pro (macOS)",
                url=ui_html.as_uri(),
                js_api=bridge,
                width=1240,
                height=780,
                min_size=(960, 640),
                background_color="#09090B",
            )
            bridge.set_window(win)
            try:
                win.events.closing += bridge.on_closing
            except Exception:
                pass
            webview.start(debug=False)
        except Exception as wv_exc:
            # Never crash silently - log full traceback and report exact error
            crash_log = get_caedit_data_root() / "Cache" / "win_webview_fallback.log"
            crash_log.parent.mkdir(parents=True, exist_ok=True)
            crash_log.write_text(f"{wv_exc}\n{traceback.format_exc()}", encoding="utf-8")
            _show_win_error(
                "Editor Lỏ - Lỗi khởi chạy giao diện",
                f"Không thể khởi chạy cửa sổ giao diện ứng dụng.\n"
                f"Chi tiết: {wv_exc}\n\n"
                f"Log chi tiết: {crash_log}\n"
                f"Vui lòng cài lại bằng CAedit Setup hoặc cài Microsoft Edge WebView2 Runtime.",
            )
    except Exception as exc:
        try:
            crash_log = Path.home() / "Documents" / "CAedit_Data" / "Cache" / "win_crash.log"
            crash_log.parent.mkdir(parents=True, exist_ok=True)
            crash_log.write_text(f"{exc}\n{traceback.format_exc()}", encoding="utf-8")
        except Exception:
            pass
        _show_win_error("Editor Lỏ - Lỗi khởi động", f"Ứng dụng gặp lỗi khi khởi động:\n{exc}\n\nLog chi tiết lưu tại Documents\\CAedit_Data\\Cache\\win_crash.log")


if __name__ == "__main__":
    main()
