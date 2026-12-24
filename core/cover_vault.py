"""
v4.0.0 本地永久封面圖庫（data/covers/*.webp）
================================================
將抓到的書籍封面下載並壓縮為輕量高畫質 WebP 縮圖（寬 ≤ 320px，約 15～25 KB/張），
永久保存於本機 data/covers/，徹底免疫未來書店下架、刪圖或 403 防盜鏈，且讓藏書書架牆離線秒開！
"""

from __future__ import annotations

import hashlib
import io
import re
from pathlib import Path
from typing import Any, Dict, Optional

import requests

from core.models import is_placeholder_cover
from core.normalizer import normalize_isbn
from core.paths import get_data_dir

_SAFE_KEY_RE = re.compile(r"^[A-Za-z0-9_\-]{3,80}$")


def get_covers_dir() -> Path:
    d = get_data_dir() / "covers"
    d.mkdir(parents=True, exist_ok=True)
    return d


def cover_key_for_book(isbn: str = "", book_key: str = "", title: str = "", record_id: str = "") -> str:
    """產生穩定的封面檔名鍵（不含副檔名），優先使用正規化 ISBN，其次 book_key／書名雜湊。"""
    n_isbn = normalize_isbn(str(isbn or ""))
    if n_isbn:
        return f"isbn_{n_isbn}"
    seed = str(book_key or "").strip().lower() or str(title or "").strip().lower() or str(record_id or "").strip().lower()
    if not seed:
        return ""
    digest = hashlib.sha1(seed.encode("utf-8")).hexdigest()[:14]
    return f"bk_{digest}"


def resolve_local_cover_path(key: str) -> Optional[Path]:
    """依封面鍵回傳本機已存在的 .webp 檔案路徑（嚴格防路徑穿越）。"""
    k = str(key or "").strip()
    if k.endswith(".webp"):
        k = k[:-5]
    if not _SAFE_KEY_RE.match(k):
        return None
    p = get_covers_dir() / f"{k}.webp"
    return p if p.exists() and p.is_file() else None


def get_local_cover_url(isbn: str = "", book_key: str = "", title: str = "", record_id: str = "") -> str:
    """若本機已有永久 WebP 封面，回傳 `/api/covers/<key>.webp`，否則回傳空字串。"""
    k = cover_key_for_book(isbn=isbn, book_key=book_key, title=title, record_id=record_id)
    if not k:
        return ""
    if resolve_local_cover_path(k) is not None:
        return f"/api/covers/{k}.webp"
    return ""


def save_cover_bytes(
    raw_bytes: bytes,
    key: str,
    *,
    max_width: int = 320,
    quality: int = 82,
    overwrite: bool = False,
) -> Optional[Path]:
    """將原始圖片位元組壓縮為寬 <= max_width 的永久 WebP 並寫入 data/covers/<key>.webp。"""
    k = str(key or "").strip()
    if k.endswith(".webp"):
        k = k[:-5]
    if not _SAFE_KEY_RE.match(k) or not raw_bytes or len(raw_bytes) < 100:
        return None
    dest = get_covers_dir() / f"{k}.webp"
    if dest.exists() and dest.stat().st_size > 256 and not overwrite:
        return dest
    try:
        from PIL import Image

        with Image.open(io.BytesIO(raw_bytes)) as im:
            im = im.convert("RGB")
            w, h = im.size
            if w < 24 or h < 24:
                return None
            if w > max_width:
                new_h = max(1, int(round(h * (max_width / float(w)))))
                im = im.resize((max_width, new_h), Image.Resampling.LANCZOS)
            tmp_dest = dest.with_suffix(".webp.tmp")
            im.save(tmp_dest, format="WEBP", quality=quality, method=4)
            tmp_dest.replace(dest)
        return dest
    except Exception:
        return None


def save_cover_from_url(
    url: str,
    key: str = "",
    *,
    isbn: str = "",
    book_key: str = "",
    title: str = "",
    record_id: str = "",
    max_width: int = 320,
    quality: int = 82,
    timeout: int = 8,
    overwrite: bool = False,
) -> Optional[str]:
    """
    下載外部封面圖片並轉存為本機永久 WebP 縮圖，成功回傳 `/api/covers/<key>.webp`，失敗回傳 None。
    """
    u = str(url or "").strip()
    if not u or is_placeholder_cover(u) or not (u.startswith("http://") or u.startswith("https://")):
        return None
    k = str(key or "").strip() or cover_key_for_book(isbn=isbn, book_key=book_key, title=title, record_id=record_id)
    if not k:
        return None
    dest = get_covers_dir() / f"{k}.webp"
    if dest.exists() and dest.stat().st_size > 256 and not overwrite:
        return f"/api/covers/{k}.webp"

    try:
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
            "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
        }
        resp = requests.get(u, headers=headers, timeout=timeout)
        if resp.status_code != 200 or not resp.content or len(resp.content) < 400:
            return None
        ctype = (resp.headers.get("Content-Type") or "").lower()
        if ctype and ("html" in ctype or "text" in ctype or "json" in ctype):
            return None

        saved = save_cover_bytes(resp.content, k, max_width=max_width, quality=quality, overwrite=overwrite)
        return f"/api/covers/{k}.webp" if saved else None
    except Exception:
        return None


def get_vault_stats() -> Dict[str, Any]:
    """回傳本機封面圖庫統計（張數與總佔用 MB）。"""
    d = get_covers_dir()
    files = list(d.glob("*.webp"))
    total_bytes = sum(f.stat().st_size for f in files if f.is_file())
    return {
        "count": len(files),
        "total_bytes": total_bytes,
        "total_mb": round(total_bytes / (1024 * 1024), 2),
        "dir": str(d),
    }
