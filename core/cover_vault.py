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
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple
from urllib.parse import parse_qs, urlencode, urljoin, urlparse, urlunparse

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


_MELON_WARN_HINT_RE = re.compile(
    r"(?:now_printing|noimage|no_image|18ban|adult_alert|r18_alert|caution|restricted|cdn-contents\.toranoana\.jp)",
    re.IGNORECASE,
)


def sanitize_melonbooks_cover_url(url: str) -> str:
    """
    v4.4.0：清理哈密瓜（Melonbooks）與日文書店封面網址：
    1. 補齊協定相對網址 `//melonbooks.akamaized.net/...` -> `https://...`
    2. 哈密瓜 `resize_image.php` 的 `&c=1` 為 18 禁警示遮罩圖參數！剝除 `c=1`／`aa=1`／`sp=1` 還原乾淨原圖網址
    3. 攔截 `now_printing`／`18ban`／虎之穴佔位圖等警示圖檔
    """
    u = str(url or "").strip()
    if not u:
        return ""
    if u.startswith("//"):
        u = "https:" + u
    if _MELON_WARN_HINT_RE.search(u):
        return ""
    parsed = urlparse(u)
    host = (parsed.netloc or "").lower()
    if ("melonbooks.akamaized.net" in host or "melonbooks.co.jp" in host) and "resize_image.php" in parsed.path.lower():
        qs = parse_qs(parsed.query, keep_blank_values=False)
        img_vals = qs.get("image") or []
        if img_vals and img_vals[0].strip():
            # 僅保留乾淨原圖 image=<id>.jpg，徹底去除 &c=1（R18 警示遮罩）與 &aa=1
            clean_q = urlencode({"image": img_vals[0].strip()})
            return urlunparse(("https", parsed.netloc, parsed.path, "", clean_q, ""))
    return u


def _build_cover_request_headers(target_url: str, referer_url: str = "") -> Dict[str, str]:
    parsed = urlparse(target_url)
    ref_host = urlparse(referer_url) if referer_url else parsed
    referer = f"{ref_host.scheme}://{ref_host.netloc}/" if ref_host.netloc else f"{parsed.scheme}://{parsed.netloc}/"
    hdr = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
        "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
        "Accept-Language": "zh-TW,zh;q=0.9,ja;q=0.8,en;q=0.7",
        "Referer": referer,
    }
    host_l = (parsed.netloc or "").lower()
    if "melonbooks.co.jp" in host_l or "melonbooks.akamaized.net" in host_l:
        hdr["Referer"] = "https://www.melonbooks.co.jp/"
        hdr["Cookie"] = "AUTH_ADULT=1; adult_view=1"
    elif "toranoana.jp" in host_l:
        hdr["Referer"] = "https://ec.toranoana.jp/"
        hdr["Cookie"] = "adflg=0"
    return hdr


def extract_cover_url_from_page(page_url: str, timeout: int = 10) -> str:
    """
    從直接圖片網址或書店商品頁網址（博客來、誠品、金石堂、哈密瓜、虎之穴、Amazon 等）擷取主封面圖片網址。
    """
    u = str(page_url or "").strip()
    if u.startswith("//"):
        u = "https:" + u
    if not u or not (u.startswith("http://") or u.startswith("https://")):
        return ""
    if _DIRECT_IMG_HINT_RE.search(u):
        return sanitize_melonbooks_cover_url(u)
    try:
        from bs4 import BeautifulSoup

        parsed = urlparse(u)
        headers = _build_cover_request_headers(u, u)
        headers["Accept"] = "text/html,application/xhtml+xml,application/xml;q=0.9,image/*;q=0.8"
        resp = requests.get(u, headers=headers, timeout=timeout, allow_redirects=True)
        ctype = (resp.headers.get("Content-Type") or "").lower()
        if ctype.startswith("image/"):
            return sanitize_melonbooks_cover_url(resp.url or u)
        if resp.status_code != 200 or not resp.text:
            return ""
        soup = BeautifulSoup(resp.text, "html.parser")

        candidates = []
        # 0. 哈密瓜商品詳情頁優先抓主圖輪播（無 &c=1 遮罩）
        if "melonbooks.co.jp" in (parsed.netloc or "").lower():
            for img in soup.select(".item-img .slider figure img, .item-img img"):
                src = str(img.get("src") or img.get("data-src") or "").strip()
                if src:
                    candidates.append(src)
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
            if "cover" in cls_s or "book.com.tw/image/getimage" in src.lower() or "ecdnimg.toranoana.jp" in src.lower() or "melonbooks.akamaized.net" in src.lower():
                candidates.append(src)

        for cand in candidates:
            full = sanitize_melonbooks_cover_url(urljoin(resp.url or u, cand))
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
    if raw.startswith("//"):
        raw = "https:" + raw
    if not raw:
        return None, ""
    img_url = sanitize_melonbooks_cover_url(extract_cover_url_from_page(raw, timeout=timeout))
    if not img_url:
        return None, ""
    k = str(key or "").strip() or cover_key_for_book(isbn=isbn, book_key=book_key, title=title, record_id=record_id)
    if not k:
        return None, img_url
    try:
        headers = _build_cover_request_headers(img_url, raw)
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
    u = sanitize_melonbooks_cover_url(str(url or "").strip())
    if not u or is_placeholder_cover(u) or not (u.startswith("http://") or u.startswith("https://")):
        return None
    k = str(key or "").strip() or cover_key_for_book(isbn=isbn, book_key=book_key, title=title, record_id=record_id)
    if not k:
        return None
    dest = get_covers_dir() / f"{k}.webp"
    if dest.exists() and dest.stat().st_size > 256 and not overwrite:
        return f"/api/covers/{k}.webp"

    try:
        headers = _build_cover_request_headers(u, u)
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


def get_vault_stats(schedule_map: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """回傳本機封面圖庫統計（張數、總佔用 MB 與排程待刪孤兒張數）。"""
    d = get_covers_dir()
    files = list(d.glob("*.webp"))
    existing_stems = {f.stem for f in files if f.is_file()}
    total_bytes = sum(f.stat().st_size for f in files if f.is_file())
    pending_cnt = 0
    if isinstance(schedule_map, dict):
        pending_cnt = sum(1 for k in schedule_map.keys() if k in existing_stems)
    return {
        "count": len(files),
        "total_bytes": total_bytes,
        "total_mb": round(total_bytes / (1024 * 1024), 2),
        "pending_orphan_count": pending_cnt,
        "dir": str(d),
    }


def reconcile_orphan_covers(
    active_keys: Iterable[str],
    schedule_map: Optional[Dict[str, Any]] = None,
    *,
    grace_hours: int = 48,
    now_ts: Optional[float] = None,
) -> Dict[str, Any]:
    """
    v4.2.0：孤兒封面圖檔偵測與 2 天（48 小時）安全刪除排程：
    - 安全防呆：若 active_keys 為空（尚未同步試算表或無書單），立即略過不刪任何圖檔。
    - 掃描 data/covers/*.webp：
      * 仍在 active_keys 中：若先前誤進排程則自動移出救回（rescued）。
      * 不在 active_keys 中：首次偵測登記進 schedule_map[key] = now_ts；超過 grace_hours（預設 48h）才永久刪除！
    """
    active_set: Set[str] = {str(k or "").strip() for k in active_keys if str(k or "").strip()}
    sched: Dict[str, float] = {}
    for k, v in (schedule_map or {}).items():
        ks = str(k or "").strip()
        if not ks:
            continue
        try:
            sched[ks] = float(v)
        except (TypeError, ValueError):
            continue

    if not active_set:
        return {
            "skipped": True,
            "reason": "no_active_books",
            "active_count": 0,
            "newly_scheduled": 0,
            "rescued": 0,
            "deleted_count": 0,
            "deleted_keys": [],
            "freed_bytes": 0,
            "pending_count": len(sched),
            "pending_items": [],
            "schedule_map": sched,
        }

    now = float(now_ts if now_ts is not None else time.time())
    grace_sec = max(1, int(grace_hours)) * 3600.0
    d = get_covers_dir()
    files = [f for f in d.glob("*.webp") if f.is_file()]
    existing_stems = {f.stem for f in files}

    # 清除硬碟上已不存在的過時排程鍵
    for k in list(sched.keys()):
        if k not in existing_stems:
            sched.pop(k, None)

    newly_scheduled = 0
    rescued = 0
    deleted_keys: List[str] = []
    freed_bytes = 0
    pending_items: List[Dict[str, Any]] = []

    for f in files:
        stem = f.stem
        if stem in active_set:
            if stem in sched:
                sched.pop(stem, None)
                rescued += 1
            continue
        first_seen = sched.get(stem)
        if first_seen is None:
            sched[stem] = now
            newly_scheduled += 1
            remain_h = round(grace_sec / 3600.0, 1)
            pending_items.append({
                "key": stem,
                "scheduled_at": datetime.fromtimestamp(now).strftime("%Y-%m-%d %H:%M"),
                "delete_after": datetime.fromtimestamp(now + grace_sec).strftime("%Y-%m-%d %H:%M"),
                "remaining_hours": remain_h,
                "size_kb": round(f.stat().st_size / 1024.0, 1),
            })
        elif (now - first_seen) >= grace_sec:
            try:
                sz = f.stat().st_size
                f.unlink()
                deleted_keys.append(stem)
                freed_bytes += sz
                sched.pop(stem, None)
            except OSError:
                pass
        else:
            remain_h = max(0.1, round((grace_sec - (now - first_seen)) / 3600.0, 1))
            pending_items.append({
                "key": stem,
                "scheduled_at": datetime.fromtimestamp(first_seen).strftime("%Y-%m-%d %H:%M"),
                "delete_after": datetime.fromtimestamp(first_seen + grace_sec).strftime("%Y-%m-%d %H:%M"),
                "remaining_hours": remain_h,
                "size_kb": round(f.stat().st_size / 1024.0, 1),
            })

    pending_items.sort(key=lambda x: x["remaining_hours"])
    return {
        "skipped": False,
        "active_count": len(active_set),
        "newly_scheduled": newly_scheduled,
        "rescued": rescued,
        "deleted_count": len(deleted_keys),
        "deleted_keys": deleted_keys,
        "freed_bytes": freed_bytes,
        "pending_count": len(pending_items),
        "pending_items": pending_items[:100],
        "schedule_map": sched,
    }


def purge_scheduled_orphans_now(schedule_map: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """立即清理目前所有已進入孤兒排程的 .webp 圖檔（供使用者於設定頁手動提前釋放空間）。"""
    sched = dict(schedule_map or {})
    d = get_covers_dir()
    deleted_keys: List[str] = []
    freed_bytes = 0
    for k in list(sched.keys()):
        p = resolve_local_cover_path(k)
        if p is not None:
            try:
                freed_bytes += p.stat().st_size
                p.unlink()
                deleted_keys.append(k)
            except OSError:
                continue
        sched.pop(k, None)
    return {
        "deleted_count": len(deleted_keys),
        "deleted_keys": deleted_keys,
        "freed_bytes": freed_bytes,
        "schedule_map": sched,
    }
