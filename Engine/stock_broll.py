#!/usr/bin/env python3
"""
stock_broll.py - Optional Free Stock B-Roll Fetcher (Pexels & Pixabay) for Editor Lo v3.7.

Translates common Vietnamese topic keywords to concise English search terms and downloads
vertical 9:16 (or matching aspect) HD stock B-roll MP4 clips into:
  <folder>/Analysis_Cache/stock_broll/
Works only when user configures a free Pexels or Pixabay API key in Settings.
"""

from __future__ import annotations

import json
import re
import unicodedata
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional

_VI_TO_EN: Dict[str, str] = {
    "ca phe": "coffee pour over cafe",
    "cafe": "coffee cafe aesthetic",
    "matcha": "matcha green tea drink",
    "tra sua": "bubble tea drink",
    "quan an": "restaurant food cooking",
    "am thuc": "delicious street food",
    "mon an": "gourmet food dish",
    "toc": "hair salon styling",
    "salon": "hair salon beauty",
    "lam dep": "skincare beauty aesthetic",
    "du lich": "travel scenic landscape",
    "bien": "ocean beach sunset",
    "thanh pho": "city street night",
    "sai gon": "vietnam city cafe street",
    "ha noi": "vietnam street coffee",
    "cong nghe": "modern technology workspace",
    "dien thoai": "smartphone hand desk",
    "tai nghe": "headphones audio studio",
    "lam viec": "laptop desk workspace",
    "tai chinh": "finance money business",
    "tien": "money finance coins",
    "suc khoe": "fitness wellness healthy",
    "the thao": "workout gym fitness",
    "thoi trang": "fashion outfit street",
    "review": "product aesthetic closeup",
    "nha cua": "modern interior room",
    "khong gian": "cozy cafe interior",
}


def _strip_accents(s: str) -> str:
    s = str(s or "").replace("đ", "d").replace("Đ", "D")
    nfkd = unicodedata.normalize("NFKD", s)
    return "".join(ch for ch in nfkd if not unicodedata.combining(ch))


def translate_vi_query_to_en(query: str) -> str:
    raw = _strip_accents(query).lower().strip()
    if not raw:
        return "aesthetic lifestyle closeup"
    for vi_k, en_v in _VI_TO_EN.items():
        if vi_k in raw:
            return en_v
    # Keep ASCII words if user already wrote English or brand names
    clean = re.sub(r"[^a-z0-9\s]+", " ", raw)
    words = [w for w in clean.split() if len(w) >= 2][:4]
    return " ".join(words) if words else "aesthetic lifestyle closeup"


def _http_get_json(url: str, headers: Optional[Dict[str, str]] = None, timeout: int = 18) -> Dict[str, Any]:
    req = urllib.request.Request(url, headers=headers or {"User-Agent": "EditorLo/3.7"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def _download_file(url: str, dst: Path, timeout: int = 45) -> bool:
    dst.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(url, headers={"User-Agent": "EditorLo/3.7"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = resp.read()
    if len(data) < 8192:
        return False
    dst.write_bytes(data)
    return True


def fetch_pexels_videos(
    api_key: str,
    query: str,
    out_dir: Path,
    count: int = 3,
    orientation: str = "portrait",
) -> List[Dict[str, Any]]:
    en_q = translate_vi_query_to_en(query)
    qs = urllib.parse.urlencode({
        "query": en_q,
        "orientation": orientation,
        "per_page": max(2, min(8, count + 2)),
    })
    url = f"https://api.pexels.com/videos/search?{qs}"
    data = _http_get_json(url, headers={"Authorization": api_key.strip(), "User-Agent": "EditorLo/3.7"})
    videos = data.get("videos") or []
    results: List[Dict[str, Any]] = []
    slug = re.sub(r"[^a-z0-9]+", "_", en_q.lower()).strip("_")[:24] or "stock"
    for v in videos:
        if len(results) >= count:
            break
        files = v.get("video_files") or []
        # Prefer HD mp4 around 720-1080px width to keep downloads fast
        mp4s = [f for f in files if str(f.get("file_type") or "").endswith("mp4") and f.get("link")]
        if not mp4s:
            continue
        mp4s.sort(key=lambda f: abs(int(f.get("width") or 1080) - 720))
        pick = mp4s[0]
        vid_id = v.get("id") or len(results) + 1
        out_p = out_dir / f"Stock_Pexels_{slug}_{vid_id}.mp4"
        if not out_p.is_file():
            if not _download_file(str(pick["link"]), out_p):
                continue
        results.append({
            "provider": "pexels",
            "id": str(vid_id),
            "filename": out_p.name,
            "path": str(out_p),
            "query_en": en_q,
            "width": int(pick.get("width") or 720),
            "height": int(pick.get("height") or 1280),
            "duration": float(v.get("duration") or 5.0),
        })
    return results


def fetch_pixabay_videos(
    api_key: str,
    query: str,
    out_dir: Path,
    count: int = 3,
) -> List[Dict[str, Any]]:
    en_q = translate_vi_query_to_en(query)
    qs = urllib.parse.urlencode({
        "key": api_key.strip(),
        "q": en_q,
        "per_page": max(3, min(10, count + 2)),
        "safesearch": "true",
    })
    url = f"https://pixabay.com/api/videos/?{qs}"
    data = _http_get_json(url)
    hits = data.get("hits") or []
    results: List[Dict[str, Any]] = []
    slug = re.sub(r"[^a-z0-9]+", "_", en_q.lower()).strip("_")[:24] or "stock"
    for h in hits:
        if len(results) >= count:
            break
        vmap = h.get("videos") or {}
        pick = vmap.get("medium") or vmap.get("small") or vmap.get("large") or {}
        link = str(pick.get("url") or "").strip()
        if not link:
            continue
        vid_id = h.get("id") or len(results) + 1
        out_p = out_dir / f"Stock_Pixabay_{slug}_{vid_id}.mp4"
        if not out_p.is_file():
            if not _download_file(link, out_p):
                continue
        results.append({
            "provider": "pixabay",
            "id": str(vid_id),
            "filename": out_p.name,
            "path": str(out_p),
            "query_en": en_q,
            "width": int(pick.get("width") or 720),
            "height": int(pick.get("height") or 1280),
            "duration": float(h.get("duration") or 5.0),
        })
    return results


def fetch_stock_broll_clips(
    folder_path: str,
    query: str,
    pexels_key: str = "",
    pixabay_key: str = "",
    count: int = 3,
    aspect: str = "9:16",
) -> Dict[str, Any]:
    """Download free vertical/matching stock B-roll clips into <folder>/Analysis_Cache/stock_broll/."""
    px_k = str(pexels_key or "").strip()
    pb_k = str(pixabay_key or "").strip()
    if not px_k and not pb_k:
        return {
            "ok": False,
            "error": "Chưa cấu hình Pexels hoặc Pixabay API Key miễn phí trong Cài đặt & API.",
            "items": [],
        }
    out_dir = Path(folder_path) / "Analysis_Cache" / "stock_broll"
    out_dir.mkdir(parents=True, exist_ok=True)
    orientation = "landscape" if aspect == "16:9" else ("square" if aspect == "1:1" else "portrait")
    items: List[Dict[str, Any]] = []
    errors: List[str] = []

    if px_k:
        try:
            items.extend(fetch_pexels_videos(px_k, query, out_dir, count=count, orientation=orientation))
        except Exception as exc:
            errors.append(f"Pexels: {exc}")
    if len(items) < count and pb_k:
        try:
            items.extend(fetch_pixabay_videos(pb_k, query, out_dir, count=count - len(items)))
        except Exception as exc:
            errors.append(f"Pixabay: {exc}")

    if not items:
        return {
            "ok": False,
            "error": "Không tải được Stock B-Roll (" + ("; ".join(errors) if errors else "không có kết quả") + ")",
            "items": [],
        }
    return {
        "ok": True,
        "query_en": translate_vi_query_to_en(query),
        "out_dir": str(out_dir),
        "count": len(items),
        "items": items,
    }
