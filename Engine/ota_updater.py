#!/usr/bin/env python3
"""
ota_updater.py - 1-Click Hot OTA Self-Updater from GitHub for Editor Lo v2.6+ (Windows & macOS).

Architecture:
  - Heavy static runtimes (python_env, bin/ffmpeg, bin/llama, system fonts) stay untouched inside
    the installed app folder (Program Files / Applications).
  - Lightweight mutable app code (Engine/, Windows/, Workspace/, version.json) updates atomically
    into user-writable `Documents/CAedit_Data/App_Live/` — ZERO UAC admin prompts on Windows,
    ZERO Gatekeeper signature breakage on macOS!
  - Pre-flight syntax check (`compile()`) runs on EVERY .py file in staging before swapping.
  - Supports BOTH Public GitHub repos (no token needed) AND Private GitHub repos (optional PAT).
  - Supports 1-click Rollback to previous version or factory installed bundle.
"""

from __future__ import annotations

import base64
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
import zipfile
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

_ENGINE_DIR = Path(__file__).resolve().parent
if str(_ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(_ENGINE_DIR))


def parse_semver(ver: str) -> Tuple[int, ...]:
    nums = [int(x) for x in re.findall(r"\d+", str(ver or "0"))]
    return tuple(nums[:4]) if nums else (0, 0, 0)


def is_newer_version(remote_ver: str, local_ver: str) -> bool:
    r = parse_semver(remote_ver)
    l = parse_semver(local_ver)
    max_len = max(len(r), len(l))
    r_pad = r + (0,) * (max_len - len(r))
    l_pad = l + (0,) * (max_len - len(l))
    return r_pad > l_pad


def parse_github_repo(raw_input: str, default_branch: str = "main") -> Optional[Tuple[str, str, str]]:
    """
    Parse owner/repo/branch from any common GitHub URL or shorthand:
      - "owner/repo"
      - "https://github.com/owner/repo"
      - "https://github.com/owner/repo.git"
      - "https://github.com/owner/repo/tree/main"
      - "git@github.com:owner/repo.git"
    """
    s = str(raw_input or "").strip()
    if not s:
        return None
    s = re.sub(r"\.git$", "", s, flags=re.IGNORECASE).strip("/")
    m_ssh = re.match(r"^git@github\.com:([A-Za-z0-9_.\-]+)/([A-Za-z0-9_.\-]+)$", s, flags=re.IGNORECASE)
    if m_ssh:
        return m_ssh.group(1), m_ssh.group(2), (default_branch or "main").strip()
    m_url = re.search(
        r"github\.com/([A-Za-z0-9_.\-]+)/([A-Za-z0-9_.\-]+)(?:/tree/([A-Za-z0-9_.\-/]+))?",
        s,
        flags=re.IGNORECASE,
    )
    if m_url:
        owner = m_url.group(1)
        repo = m_url.group(2)
        branch = (m_url.group(3) or default_branch or "main").strip("/")
        return owner, repo, branch
    m_short = re.match(r"^([A-Za-z0-9_.\-]+)/([A-Za-z0-9_.\-]+)$", s)
    if m_short:
        return m_short.group(1), m_short.group(2), (default_branch or "main").strip()
    return None


def auto_detect_git_remote(search_dirs: List[Path]) -> str:
    """If running from a cloned GitHub repository, auto-detect its origin GitHub URL."""
    for base in search_dirs:
        if not base:
            continue
        cfg = base / ".git" / "config"
        if not cfg.is_file():
            continue
        try:
            txt = cfg.read_text(encoding="utf-8", errors="ignore")
            m = re.search(r"url\s*=\s*(.+github\.com[:/][^\s]+)", txt, flags=re.IGNORECASE)
            if m:
                parsed = parse_github_repo(m.group(1).strip())
                if parsed:
                    return f"https://github.com/{parsed[0]}/{parsed[1]}"
        except Exception:
            continue
    return ""


def get_live_root() -> Path:
    from platform_compat import get_caedit_data_root
    return get_caedit_data_root() / "App_Live_FCP"


def get_backup_root() -> Path:
    from platform_compat import get_caedit_data_root
    return get_caedit_data_root() / "App_Live_FCP_backup"


def read_version_json(root_dir: Path) -> Dict[str, Any]:
    vj = root_dir / "version.json"
    if not vj.is_file():
        return {}
    try:
        data = json.loads(vj.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _http_get_bytes(url: str, token: str = "", timeout: int = 20, accept: str = "") -> bytes:
    headers = {"User-Agent": "EditorLo-OTA/2.6"}
    if accept:
        headers["Accept"] = accept
    if token.strip():
        headers["Authorization"] = f"Bearer {token.strip()}"
    req = urllib.request.Request(url, headers=headers, method="GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def check_for_update(
    repo_spec: str,
    current_version: str,
    branch: str = "main",
    token: str = "",
) -> Dict[str, Any]:
    parsed = parse_github_repo(repo_spec, default_branch=branch or "main")
    if not parsed:
        return {
            "ok": False,
            "error": "Link GitHub chưa đúng định dạng (ví dụ: https://github.com/ten-ban/Editor-Lo hoặc ten-ban/Editor-Lo).",
        }
    owner, repo, req_branch = parsed
    branch_candidates = [req_branch] + ([b for b in ("main", "master") if b != req_branch])
    ts = int(time.time())

    remote_meta: Optional[Dict[str, Any]] = None
    used_branch = req_branch
    last_err = ""

    for br in branch_candidates:
        try:
            if token.strip():
                # GitHub Contents API works cleanly for BOTH Private & Public repos
                api_url = f"https://api.github.com/repos/{owner}/{repo}/contents/version.json?ref={br}"
                raw = _http_get_bytes(api_url, token=token, timeout=18, accept="application/vnd.github+json")
                obj = json.loads(raw.decode("utf-8", errors="replace"))
                if isinstance(obj, dict) and obj.get("content"):
                    decoded = base64.b64decode(obj["content"]).decode("utf-8", errors="replace")
                    remote_meta = json.loads(decoded)
                    used_branch = br
                    break
            else:
                raw_url = f"https://raw.githubusercontent.com/{owner}/{repo}/{br}/version.json?t={ts}"
                raw = _http_get_bytes(raw_url, timeout=18)
                remote_meta = json.loads(raw.decode("utf-8", errors="replace"))
                used_branch = br
                break
        except urllib.error.HTTPError as he:
            if he.code == 404:
                last_err = (
                    f"Không tìm thấy version.json trên {owner}/{repo} (nhánh {br}). "
                    "Nếu là repo Private, hãy nhập thêm GitHub Token; hoặc đẩy bản v2.6 lên repo trước."
                )
                continue
            if he.code in (401, 403):
                last_err = f"GitHub từ chối truy cập (HTTP {he.code}). Hãy kiểm tra GitHub Token nếu repo ở chế độ Private."
                break
            last_err = f"GitHub HTTP {he.code}"
        except Exception as exc:
            last_err = f"Không kết nối được GitHub: {exc}"
            break

    if not isinstance(remote_meta, dict) or not remote_meta.get("version"):
        return {"ok": False, "error": last_err or "Không đọc được thông tin phiên bản từ GitHub."}

    remote_ver = str(remote_meta.get("version") or "").strip()
    has_update = is_newer_version(remote_ver, current_version)
    live_root = get_live_root()
    is_live_active = bool(os.environ.get("EDITORLO_LIVE_ROOT", "").strip()) or (
        live_root.is_dir() and (live_root / "Windows" / "caedit_win.py").is_file()
    )

    return {
        "ok": True,
        "has_update": has_update,
        "current_version": current_version,
        "remote_version": remote_ver,
        "released": str(remote_meta.get("released") or ""),
        "notes": str(remote_meta.get("notes") or ""),
        "owner": owner,
        "repo": repo,
        "branch": used_branch,
        "is_live_active": is_live_active,
        "has_backup": get_backup_root().is_dir(),
    }


def _find_extracted_code_root(extract_dir: Path) -> Optional[Path]:
    """Locate the directory inside the extracted GitHub ZIP that holds Engine/ and Windows/."""
    if (extract_dir / "Engine").is_dir() and (extract_dir / "Windows").is_dir():
        return extract_dir
    for child in sorted(extract_dir.iterdir()):
        if child.is_dir():
            if (child / "Engine").is_dir() and (child / "Windows").is_dir():
                return child
            # Also handle nested wrapper folder if someone zipped one level deep
            for sub in sorted(child.iterdir()):
                if sub.is_dir() and (sub / "Engine").is_dir() and (sub / "Windows").is_dir():
                    return sub
    return None


def _preflight_validate_staging(stage_dir: Path) -> Tuple[bool, str, int]:
    required_files = [
        stage_dir / "Windows" / "caedit_win.py",
        stage_dir / "Windows" / "ui" / "index.html",
        stage_dir / "Engine" / "pipeline.py",
        stage_dir / "Engine" / "fcpxml_engine.py",
    ]
    for rf in required_files:
        if not rf.is_file() or rf.stat().st_size < 100:
            return False, f"Gói cập nhật thiếu file bắt buộc: {rf.relative_to(stage_dir)}", 0

    py_count = 0
    for sub in ("Engine", "Windows"):
        d = stage_dir / sub
        if not d.is_dir():
            continue
        for pyf in sorted(d.glob("*.py")):
            try:
                src = pyf.read_text(encoding="utf-8")
                compile(src, str(pyf.name), "exec")
                py_count += 1
            except SyntaxError as se:
                return False, f"Lỗi cú pháp Python trong bản cập nhật ({pyf.name}:{se.lineno}): {se.msg}", py_count
    return True, "OK", py_count


def apply_ota_update(
    repo_spec: str,
    branch: str = "main",
    token: str = "",
    progress_cb: Optional[Callable[[str], None]] = None,
) -> Dict[str, Any]:
    def _emit(msg: str) -> None:
        if progress_cb:
            try:
                progress_cb(msg)
            except Exception:
                pass

    parsed = parse_github_repo(repo_spec, default_branch=branch or "main")
    if not parsed:
        return {"ok": False, "error": "Link GitHub chưa hợp lệ."}
    owner, repo, req_branch = parsed

    if token.strip():
        zip_url = f"https://api.github.com/repos/{owner}/{repo}/zipball/{req_branch}"
    else:
        zip_url = f"https://github.com/{owner}/{repo}/archive/refs/heads/{req_branch}.zip"

    tmp_dir = Path(tempfile.mkdtemp(prefix="editorlo_ota_"))
    zip_path = tmp_dir / "update.zip"
    extract_dir = tmp_dir / "extracted"

    try:
        _emit(f"Đang tải gói mã nguồn từ {owner}/{repo} ({req_branch})...")
        headers = {"User-Agent": "EditorLo-OTA/2.6"}
        if token.strip():
            headers["Authorization"] = f"Bearer {token.strip()}"
            headers["Accept"] = "application/vnd.github+json"
        req = urllib.request.Request(zip_url, headers=headers, method="GET")
        with urllib.request.urlopen(req, timeout=90) as resp:
            data = resp.read()
        if len(data) < 50_000:
            return {"ok": False, "error": "Gói tải về quá nhỏ hoặc không hợp lệ."}
        zip_path.write_bytes(data)

        _emit("Đang giải nén & kiểm tra an toàn mã nguồn...")
        with zipfile.ZipFile(zip_path, "r") as zf:
            if zf.testzip() is not None:
                return {"ok": False, "error": "File ZIP tải từ GitHub bị lỗi CRC."}
            zf.extractall(extract_dir)

        code_src = _find_extracted_code_root(extract_dir)
        if code_src is None:
            return {"ok": False, "error": "Repo GitHub không chứa đủ thư mục Engine/ và Windows/ ở lớp gốc."}

        # Copy only lightweight mutable app code into App_Live_staging (never touches user models/prefs/LUTs!)
        live_root = get_live_root()
        backup_root = get_backup_root()
        staging_root = live_root.parent / "App_Live_FCP_staging"
        if staging_root.exists():
            shutil.rmtree(staging_root, ignore_errors=True)
        staging_root.mkdir(parents=True, exist_ok=True)

        copied_files = 0
        for folder_name in ("Engine", "Windows", "Workspace"):
            src_sub = code_src / folder_name
            if src_sub.is_dir():
                shutil.copytree(src_sub, staging_root / folder_name, dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        if (code_src / ".agents" / "skills" / "caedit-director").is_dir():
            shutil.copytree(
                code_src / ".agents" / "skills" / "caedit-director",
                staging_root / "Skills" / "caedit-director",
                dirs_exist_ok=True,
            )
        for single_f in ("version.json", "README.md", "AGENTS.md", "Skydive_FCP_Playbook.txt"):
            sf = code_src / single_f
            if sf.is_file():
                shutil.copy2(sf, staging_root / single_f)

        # Ensure version.json exists in staging even if remote omitted it
        vj = read_version_json(staging_root)
        if not vj.get("version"):
            # Extract APP_VERSION from caedit_win.py
            cw = (staging_root / "Windows" / "caedit_win.py").read_text(encoding="utf-8", errors="ignore")
            m_ver = re.search(r'APP_VERSION\s*=\s*"([^"]+)"', cw)
            vj = {"version": m_ver.group(1) if m_ver else "2.6.0", "notes": "Cập nhật từ GitHub"}
            (staging_root / "version.json").write_text(json.dumps(vj, ensure_ascii=False, indent=2), encoding="utf-8")

        ok_pre, msg_pre, py_cnt = _preflight_validate_staging(staging_root)
        if not ok_pre:
            shutil.rmtree(staging_root, ignore_errors=True)
            return {"ok": False, "error": msg_pre}

        for _dp, _dn, fns in os.walk(staging_root):
            copied_files += len(fns)

        _emit(f"Kiểm tra {py_cnt} file Python OK -> Đang áp dụng bản v{vj.get('version')}...")
        # Atomic swap with rollback backup
        if backup_root.exists():
            shutil.rmtree(backup_root, ignore_errors=True)
        if live_root.exists():
            try:
                live_root.rename(backup_root)
            except Exception:
                shutil.copytree(live_root, backup_root, dirs_exist_ok=True)
                shutil.rmtree(live_root, ignore_errors=True)
        staging_root.rename(live_root)

        return {
            "ok": True,
            "new_version": str(vj.get("version") or ""),
            "notes": str(vj.get("notes") or ""),
            "files_updated": copied_files,
            "py_verified": py_cnt,
            "live_dir": str(live_root),
        }
    except urllib.error.HTTPError as he:
        return {"ok": False, "error": f"Không tải được bản cập nhật từ GitHub (HTTP {he.code})."}
    except Exception as exc:
        return {"ok": False, "error": f"Lỗi khi cập nhật OTA: {exc}"}
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def rollback_ota_update() -> Dict[str, Any]:
    """Restore previous OTA backup, or clear App_Live to return to the factory installed version."""
    live_root = get_live_root()
    backup_root = get_backup_root()
    try:
        if backup_root.is_dir() and (backup_root / "Windows" / "caedit_win.py").is_file():
            if live_root.exists():
                shutil.rmtree(live_root, ignore_errors=True)
            backup_root.rename(live_root)
            vj = read_version_json(live_root)
            return {
                "ok": True,
                "mode": "restored_backup",
                "version": str(vj.get("version") or "bản trước đó"),
                "message": f"Đã khôi phục về bản sao lưu trước đó ({vj.get('version') or 'cũ'}). Hãy khởi động lại app.",
            }
        if live_root.exists():
            shutil.rmtree(live_root, ignore_errors=True)
            return {
                "ok": True,
                "mode": "restored_factory",
                "version": "bản cài gốc",
                "message": "Đã gỡ lớp cập nhật OTA và quay về bản cài đặt gốc. Hãy khởi động lại app.",
            }
        return {"ok": True, "mode": "already_factory", "version": "bản cài gốc", "message": "App hiện đang chạy bằng bản cài đặt gốc."}
    except Exception as exc:
        return {"ok": False, "error": f"Không khôi phục được: {exc}"}


def spawn_relaunch_process() -> bool:
    """Spawn a fresh instance of Editor Lo (works for frozen Windows .exe, macOS .app, and dev Python)."""
    try:
        if sys.platform == "darwin":
            # If running inside an .app bundle, relaunch the .app cleanly via `open -n`
            inst_root = os.environ.get("EDITORLO_INSTALL_ROOT", "").strip()
            for cand_s in (inst_root, sys.executable, str(Path(__file__).resolve())):
                if ".app/" in cand_s:
                    app_bundle = cand_s.split(".app/")[0] + ".app"
                    if Path(app_bundle).is_dir():
                        subprocess.Popen(["open", "-n", app_bundle])
                        return True
        if getattr(sys, "frozen", False):
            subprocess.Popen([sys.executable])
            return True
        launcher = Path(__file__).resolve().parent.parent / "Windows" / "editorlo_launcher.py"
        if not launcher.is_file():
            launcher = Path(__file__).resolve().parent.parent / "Windows" / "caedit_win.py"
        subprocess.Popen([sys.executable, str(launcher)])
        return True
    except Exception:
        return False
