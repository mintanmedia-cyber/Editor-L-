#!/usr/bin/env python3
"""
editorlo_launcher.py - Thin Static OTA Bootstrapper for Editor Lo v2.6+ (Windows & macOS).

Why this exists:
  - PyInstaller compiles this tiny file into `EditorLo.exe` (Windows) or `EditorLo.app` (macOS) ONCE.
  - At every startup, it checks `Documents/CAedit_Data/App_Live/` for a newer OTA-updated version of
    `Windows/caedit_win.py` + `Engine/`.
  - If a valid OTA update is present (and >= bundled version), it loads the live code directly from disk
    while preserving `EDITORLO_INSTALL_ROOT` so bundled `bin/ffmpeg` and `python_env` keep working!
  - If anything ever fails when loading `App_Live`, it automatically falls back to the bundled version
    so an OTA update can NEVER brick your app.
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import sys
import traceback
from pathlib import Path
from typing import Tuple


def _parse_ver(v: str) -> Tuple[int, ...]:
    nums = [int(x) for x in re.findall(r"\d+", str(v or "0"))]
    return tuple(nums[:4]) if nums else (0, 0, 0)


def _read_ver(root: Path) -> str:
    vj = root / "version.json"
    if vj.is_file():
        try:
            d = json.loads(vj.read_text(encoding="utf-8"))
            if isinstance(d, dict) and d.get("version"):
                return str(d["version"])
        except Exception:
            pass
    return "0.0.0"


def _resolve_install_root() -> Path:
    env_inst = os.environ.get("EDITORLO_INSTALL_ROOT", "").strip()
    if env_inst and Path(env_inst).is_dir():
        return Path(env_inst).resolve()
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        for cand in (exe_dir, exe_dir.parent / "Resources", Path(getattr(sys, "_MEIPASS", exe_dir))):
            if (cand / "Engine").is_dir() or (cand / "Windows").is_dir():
                return cand
        return exe_dir
    return Path(__file__).resolve().parent.parent


def _resolve_live_dir() -> Path:
    custom = os.environ.get("CAEDIT_DATA_DIR", "").strip()
    if custom:
        return Path(custom).expanduser() / "App_Live_FCP"
    return Path.home() / "Documents" / "CAedit_Data" / "App_Live_FCP"


def _load_and_run_caedit(code_root: Path, is_live: bool) -> None:
    engine_dir = code_root / "Engine"
    win_dir = code_root / "Windows"
    caedit_file = win_dir / "caedit_win.py"

    if is_live:
        os.environ["EDITORLO_LIVE_ROOT"] = str(code_root)
    else:
        os.environ.pop("EDITORLO_LIVE_ROOT", None)

    for p in (str(win_dir), str(engine_dir)):
        if p in sys.path:
            sys.path.remove(p)
        sys.path.insert(0, p)

    if caedit_file.is_file():
        spec = importlib.util.spec_from_file_location("caedit_win_runtime", str(caedit_file))
        if spec and spec.loader:
            mod = importlib.util.module_from_spec(spec)
            sys.modules["caedit_win_runtime"] = mod
            spec.loader.exec_module(mod)
            mod.main()
            return

    # Frozen fallback if caedit_win was bundled as a Python module inside PyInstaller
    import caedit_win  # type: ignore
    caedit_win.main()


def main() -> None:
    install_root = _resolve_install_root()
    os.environ["EDITORLO_INSTALL_ROOT"] = str(install_root)

    bundled_ver = _read_ver(install_root)
    live_dir = _resolve_live_dir()

    use_live = False
    if (
        live_dir.is_dir()
        and (live_dir / "Windows" / "caedit_win.py").is_file()
        and (live_dir / "Windows" / "ui" / "index.html").is_file()
        and (live_dir / "Engine").is_dir()
    ):
        live_ver = _read_ver(live_dir)
        # Use App_Live whenever live_ver >= bundled_ver (so installing a newer .exe/.dmg cleanly supersedes old App_Live!)
        if _parse_ver(live_ver) >= _parse_ver(bundled_ver):
            use_live = True

    if use_live:
        try:
            _load_and_run_caedit(live_dir, is_live=True)
            return
        except Exception:
            # Auto-fallback to bundled version so an OTA update can NEVER brick the app
            try:
                log_p = live_dir.parent / "Cache" / "ota_fallback.log"
                log_p.parent.mkdir(parents=True, exist_ok=True)
                log_p.write_text(traceback.format_exc(), encoding="utf-8")
            except Exception:
                pass
            os.environ.pop("EDITORLO_LIVE_ROOT", None)

    _load_and_run_caedit(install_root, is_live=False)


if __name__ == "__main__":
    main()
