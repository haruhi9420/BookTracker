"""
v4.0.0 本地永久封面圖庫（data/covers/*.webp）
================================================
將抓到的書籍封面下載並壓縮為輕量高畫質 WebP 縮圖（寬 ≤ 320px，約 15～25 KB/張），
永久保存於本機 data/covers/，徹底免疫未來書店下架、刪圖或 403 防盜鏈，且讓藏書書架牆離線秒開！
"""

from __future__ import annotations

import hashlib
import io
import json
import re
import shutil
from pathlib import Path
from typing import Any, Dict, Optional, Tuple
from urllib.parse import urljoin, urlparse

import requests

from core.models import is_placeholder_cover
from core.normalizer import normalize_isbn
from core.paths import get_data_dir

_SAFE_KEY_RE = re.compile(r"^[A-Za-z0-9_\-]{3,80}$")
_DIRECT_IMG_HINT_RE = re.compile(
    r"(\.(?:jpg|jpeg|png|webp|gif|avif)(?:\?|$)|/image/getimage\b|ecdnimg\.toranoana\.jp|melonbooks\.akamaized\.net|img\.melonbooks\.co\.jp)",
    re.IGNORECASE,
)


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


def get_local_cover_url(isbn: str = "", book_key: str = "", title: str = "", record_id: str = "", with_version: bool = True) -> str:
    """若本機已有永久 WebP 封面，回傳 `/api/covers/<key>.webp?v=<mtime>`，否則回傳空字串。"""
    k = cover_key_for_book(isbn=isbn, book_key=book_key, title=title, record_id=record_id)
    if not k:
        return ""
    p = resolve_local_cover_path(k)
    if p is not None:
        if with_version:
            try:
                ver = int(p.stat().st_mtime)
                return f"/api/covers/{k}.webp?v={ver}"
            except OSError:
                pass
        return f"/api/covers/{k}.webp"
    return ""


def migrate_local_cover(old_key: str, new_key: str, *, overwrite: bool = False) -> Optional[str]:
    """當書籍更改 ISBN 導致封面檔名鍵變更時，將舊鍵的本機 WebP 安全複製遷移至新鍵並回傳帶版號網址。"""
    ok = str(old_key or "").strip()
    nk = str(new_key or "").strip()
    if ok.endswith(".webp"):
        ok = ok[:-5]
    if nk.endswith(".webp"):
        nk = nk[:-5]
    if not ok or not nk or ok == nk or not _SAFE_KEY_RE.match(nk):
        return None
    src = resolve_local_cover_path(ok)
    if src is None:
        return None
    dest = get_covers_dir() / f"{nk}.webp"
    if dest.exists() and dest.stat().st_size > 256 and not overwrite:
        try:
            ver = int(dest.stat().st_mtime)
            return f"/api/covers/{nk}.webp?v={ver}"
        except OSError:
            return f"/api/covers/{nk}.webp"
    try:
        tmp_dest = dest.with_suffix(".webp.tmp")
        shutil.copy2(src, tmp_dest)
        tmp_dest.replace(dest)
        try:
            ver = int(dest.stat().st_mtime)
            return f"/api/covers/{nk}.webp?v={ver}"
        except OSError:
            return f"/api/covers/{nk}.webp"
    except Exception:
        return None


def extract_cover_url_from_page(page_url: str, timeout: int = 10) -> str:
    """
    從直接圖片網址或書店商品頁網址（博客來、誠品、金石堂、哈密瓜、虎之穴、Amazon 等）擷取主封面圖片網址。
    """
    u = str(page_url or "").strip()
    if not u or not (u.startswith("http://") or u.startswith("https://")):
        return ""
    if _DIRECT_IMG_HINT_RE.search(u):
        return u
    try:
        from bs4 import BeautifulSoup

        parsed = urlparse(u)
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/*;q=0.8",
            "Accept-Language": "zh-TW,zh;q=0.9,ja;q=0.8,en;q=0.7",
            "Referer": f"{parsed.scheme}://{parsed.netloc}/",
        }
        resp = requests.get(u, headers=headers, timeout=timeout, allow_redirects=True)
        ctype = (resp.headers.get("Content-Type") or "").lower()
        if ctype.startswith("image/"):
            return resp.url or u
        if resp.status_code != 200 or not resp.text:
            return ""
        soup = BeautifulSoup(resp.text, "html.parser")

        candidates = []
        # 1. OpenGraph / Twitter meta image
        for attr_name, attr_val in (("property", "og:image"), ("name", "twitter:image"), ("itemprop", "image")):
            tag = soup.find("meta", attrs={attr_name: attr_val})
            if tag and tag.get("content"):
                candidates.append(str(tag.get("content")).strip())
        # 2. link rel=image_src
        link_img = soup.find("link", attrs={"rel": "image_src"})
        if link_img and link_img.get("href"):
            candidates.append(str(link_img.get("href")).strip())
        # 3. JSON-LD image
        for sc in soup.find_all("script", attrs={"type": "application/ld+json"}):
            try:
                raw_ld = json.loads(sc.string or "")
                arr = raw_ld if isinstance(raw_ld, list) else [raw_ld]
                for it in arr:
                    if isinstance(it, dict) and it.get("image"):
                        im = it["image"]
                        if isinstance(im, list) and im:
                            im = im[0]
                        if isinstance(im, dict):
                            im = im.get("url") or ""
                        if isinstance(im, str) and im.strip():
                            candidates.append(im.strip())
            except Exception:
                continue
        # 4. 博客來主圖 img.cover / im1.book.com.tw
        for img in soup.find_all("img"):
            src = str(img.get("data-src") or img.get("data-lazy") or img.get("src") or "").strip()
            if not src:
                continue
            cls_s = " ".join(img.get("class") or []).lower()
            if "cover" in cls_s or "book.com.tw/image/getimage" in src.lower() or "ecdnimg.toranoana.jp" in src.lower():
                candidates.append(src)

        for cand in candidates:
            full = urljoin(resp.url or u, cand)
            if full and not is_placeholder_cover(full) and (full.startswith("http://") or full.startswith("https://")):
                return full
        return ""
    except Exception:
        return ""


def save_cover_from_url_or_page(
    url_or_page: str,
    key: str = "",
    *,
    isbn: str = "",
    book_key: str = "",
    title: str = "",
    record_id: str = "",
    max_width: int = 360,
    quality: int = 84,
    timeout: int = 10,
    overwrite: bool = True,
) -> Tuple[Optional[str], str]:
    """
    支援輸入「直接圖片網址」或「書店商品頁網址」，自動解析主封面圖並下載轉存為永久 WebP。
    回傳 (local_cover_url_with_ver, resolved_image_url)。
    """
    raw = str(url_or_page or "").strip()
    if not raw:
        return None, ""
    img_url = extract_cover_url_from_page(raw, timeout=timeout)
    if not img_url:
        return None, ""
    k = str(key or "").strip() or cover_key_for_book(isbn=isbn, book_key=book_key, title=title, record_id=record_id)
    if not k:
        return None, img_url
    try:
        parsed = urlparse(img_url)
        ref_host = urlparse(raw)
        referer = f"{ref_host.scheme}://{ref_host.netloc}/" if ref_host.netloc else f"{parsed.scheme}://{parsed.netloc}/"
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
            "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
            "Referer": referer,
        }
        resp = requests.get(img_url, headers=headers, timeout=timeout)
        if resp.status_code != 200 or not resp.content or len(resp.content) < 400:
            return None, img_url
        ctype = (resp.headers.get("Content-Type") or "").lower()
        if ctype and ("html" in ctype or "text" in ctype or "json" in ctype):
            return None, img_url
        saved = save_cover_bytes(resp.content, k, max_width=max_width, quality=quality, overwrite=overwrite)
        if not saved:
            return None, img_url
        try:
            ver = int(saved.stat().st_mtime)
            return f"/api/covers/{k}.webp?v={ver}", img_url
        except OSError:
            return f"/api/covers/{k}.webp", img_url
    except Exception:
        return None, img_url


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
