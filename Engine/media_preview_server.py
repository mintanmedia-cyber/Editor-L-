#!/usr/bin/env python3
"""
Local HTTP Range Media & Frame Preview Server for Editor Lo Desktop (pywebview).
Provides fast 127.0.0.1 byte-range video streaming (MP4/MOV/WebM/WAV/MP3) so WebView2/WKWebView
can scrub and play local footage smoothly, plus an FFmpeg JPEG frame fallback for codecs
(10-bit HEVC/ProRes/MXF) that embedded browsers cannot natively decode.
"""

from __future__ import annotations

import mimetypes
import os
import secrets
import shutil
import subprocess
import sys
import threading
import urllib.parse
from collections import OrderedDict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Dict, Optional, Tuple


ALLOWED_MEDIA_EXTS = {
    ".mp4", ".mov", ".m4v", ".mkv", ".webm", ".avi", ".mts", ".mxf",
    ".wav", ".mp3", ".m4a", ".aac", ".flac", ".ogg",
    ".jpg", ".jpeg", ".png", ".gif", ".webp",
}

_MIME_OVERRIDES = {
    ".mp4": "video/mp4",
    ".m4v": "video/mp4",
    ".mov": "video/mp4",
    ".webm": "video/webm",
    ".mkv": "video/x-matroska",
    ".wav": "audio/wav",
    ".mp3": "audio/mpeg",
    ".m4a": "audio/mp4",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".gif": "image/gif",
}


def _win_flags() -> int:
    return getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0


def _find_ffmpeg() -> str:
    app_root = Path(__file__).resolve().parent.parent
    bundled = app_root / "bin" / ("ffmpeg.exe" if sys.platform == "win32" else "ffmpeg")
    if bundled.is_file():
        return str(bundled)
    return shutil.which("ffmpeg") or "ffmpeg"


class LocalMediaPreviewServer:
    def __init__(self) -> None:
        self.token = secrets.token_urlsafe(16)
        self._frame_cache: "OrderedDict[Tuple[str, int, int], bytes]" = OrderedDict()
        self._cache_lock = threading.Lock()
        self._max_cache = 72
        self._ffmpeg = _find_ffmpeg()
        self._server: Optional[ThreadingHTTPServer] = None
        self._thread: Optional[threading.Thread] = None
        self.port: int = 0
        self.base_url: str = ""

    def start(self) -> str:
        if self._server is not None and self.base_url:
            return self.base_url

        parent = self

        class _Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, format: str, *args) -> None:  # noqa: A002
                return

            def _send_cors(self) -> None:
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Access-Control-Allow-Methods", "GET, HEAD, OPTIONS")
                self.send_header("Access-Control-Allow-Headers", "Range")
                self.send_header("Cache-Control", "no-store")

            def do_OPTIONS(self) -> None:
                self.send_response(204)
                self._send_cors()
                self.send_header("Content-Length", "0")
                self.end_headers()

            def _resolve_target(self, qs: Dict[str, list]) -> Optional[Path]:
                tok = (qs.get("token") or [""])[0]
                if tok != parent.token:
                    self.send_error(403, "Forbidden")
                    return None
                raw_path = (qs.get("path") or [""])[0]
                if not raw_path:
                    self.send_error(400, "Missing path")
                    return None
                p = Path(raw_path)
                if not p.is_file() or p.suffix.lower() not in ALLOWED_MEDIA_EXTS:
                    self.send_error(404, "Media not found")
                    return None
                return p

            def do_HEAD(self) -> None:
                self._handle_get(head_only=True)

            def do_GET(self) -> None:
                self._handle_get(head_only=False)

            def _handle_get(self, head_only: bool = False) -> None:
                parsed = urllib.parse.urlparse(self.path)
                qs = urllib.parse.parse_qs(parsed.query)
                if parsed.path == "/health":
                    body = b'{"ok":true}'
                    self.send_response(200)
                    self._send_cors()
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    if not head_only:
                        self.wfile.write(body)
                    return

                target = self._resolve_target(qs)
                if target is None:
                    return

                if parsed.path in ("/frame", "/thumb"):
                    try:
                        t_sec = max(0.0, float((qs.get("t") or ["0.4"])[0]))
                    except Exception:
                        t_sec = 0.4
                    if parsed.path == "/thumb":
                        w_px = 240
                    else:
                        try:
                            w_px = min(1920, max(120, int((qs.get("w") or ["720"])[0])))
                        except Exception:
                            w_px = 720
                    img_bytes = parent.extract_frame_jpeg(target, t_sec, w_px)
                    if not img_bytes:
                        self.send_error(500, "Frame extraction failed")
                        return
                    if img_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
                        img_mime = "image/png"
                    elif img_bytes[:4] == b"RIFF" and img_bytes[8:12] == b"WEBP":
                        img_mime = "image/webp"
                    elif img_bytes.startswith(b"GIF8"):
                        img_mime = "image/gif"
                    else:
                        img_mime = "image/jpeg"
                    self.send_response(200)
                    self._send_cors()
                    self.send_header("Content-Type", img_mime)
                    self.send_header("Content-Length", str(len(img_bytes)))
                    self.end_headers()
                    if not head_only:
                        try:
                            self.wfile.write(img_bytes)
                        except (BrokenPipeError, ConnectionResetError):
                            pass
                    return

                if parsed.path == "/media":
                    self._serve_range_file(target, head_only=head_only)
                    return

                self.send_error(404, "Not found")

            def _serve_range_file(self, target: Path, head_only: bool = False) -> None:
                file_size = target.stat().st_size
                ctype = _MIME_OVERRIDES.get(target.suffix.lower()) or mimetypes.guess_type(str(target))[0] or "application/octet-stream"
                range_hdr = self.headers.get("Range")
                start = 0
                end = max(0, file_size - 1)
                status = 200

                if range_hdr and range_hdr.startswith("bytes="):
                    try:
                        spec = range_hdr.split("=", 1)[1].split(",")[0].strip()
                        p0, p1 = spec.split("-", 1)
                        if p0:
                            start = max(0, int(p0))
                            end = int(p1) if p1 else (file_size - 1)
                        elif p1:
                            suffix = int(p1)
                            start = max(0, file_size - suffix)
                            end = file_size - 1
                        if start >= file_size:
                            self.send_response(416)
                            self.send_header("Content-Range", f"bytes */{file_size}")
                            self.send_header("Content-Length", "0")
                            self.end_headers()
                            return
                        end = min(end, file_size - 1)
                        status = 206
                    except Exception:
                        start, end, status = 0, max(0, file_size - 1), 200

                length = max(0, end - start + 1) if file_size > 0 else 0
                self.send_response(status)
                self._send_cors()
                self.send_header("Content-Type", ctype)
                self.send_header("Accept-Ranges", "bytes")
                if status == 206:
                    self.send_header("Content-Range", f"bytes {start}-{end}/{file_size}")
                self.send_header("Content-Length", str(length))
                self.end_headers()
                if head_only or length <= 0:
                    return

                try:
                    with target.open("rb") as fh:
                        fh.seek(start)
                        rem = length
                        while rem > 0:
                            chunk = fh.read(min(262144, rem))
                            if not chunk:
                                break
                            self.wfile.write(chunk)
                            rem -= len(chunk)
                except (BrokenPipeError, ConnectionResetError, OSError):
                    pass

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self._server.daemon_threads = True
        self.port = int(self._server.server_address[1])
        self.base_url = f"http://127.0.0.1:{self.port}"
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        return self.base_url

    def extract_frame_jpeg(self, target: Path, t_sec: float, width_px: int = 720) -> Optional[bytes]:
        # Quantize timestamp to 0.25s buckets for instant scrub cache hits
        t_bucket = int(round(max(0.0, t_sec) * 4.0))
        key = (str(target), t_bucket, int(width_px))
        with self._cache_lock:
            cached = self._frame_cache.get(key)
            if cached is not None:
                self._frame_cache.move_to_end(key)
                return cached

        # Fast image passthrough if target is already an image
        if target.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp"):
            try:
                data = target.read_bytes()
                self._put_cache(key, data)
                return data
            except Exception:
                return None

        cmd = [
            self._ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error",
            "-ss", f"{max(0.0, t_sec):.2f}",
            "-i", str(target),
            "-frames:v", "1",
            "-vf", f"scale='min({width_px},iw)':-2",
            "-q:v", "4",
            "-f", "image2pipe", "-vcodec", "mjpeg", "pipe:1",
        ]
        try:
            proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=12, creationflags=_win_flags())
            if proc.returncode == 0 and proc.stdout:
                self._put_cache(key, proc.stdout)
                return proc.stdout
            # Retry at 0.0s if t_sec exceeded clip duration
            if t_sec > 0.05:
                cmd[cmd.index("-ss") + 1] = "0.00"
                proc2 = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=12, creationflags=_win_flags())
                if proc2.returncode == 0 and proc2.stdout:
                    self._put_cache(key, proc2.stdout)
                    return proc2.stdout
        except Exception:
            pass
        return None

    def _put_cache(self, key: Tuple[str, int, int], data: bytes) -> None:
        with self._cache_lock:
            self._frame_cache[key] = data
            self._frame_cache.move_to_end(key)
            while len(self._frame_cache) > self._max_cache:
                self._frame_cache.popitem(last=False)

    def stop(self) -> None:
        if self._server is not None:
            try:
                self._server.shutdown()
                self._server.server_close()
            except Exception:
                pass
            self._server = None
