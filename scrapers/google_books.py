"""
Google Books 通用書目庫（googleapis.com/books）外附通用書目查詢模組
------------------------------------------------------------
外附可熱抽換模組（改版免重包 BookTracker.exe），支援跨語系 ISBN／關鍵字書目反查（可選搭配 API Key 提升配額）。
"""

from __future__ import annotations

import re
from typing import Any, Dict, List

import requests

from core.normalizer import normalize_isbn

STORE_ID = "google_books"
STORE_NAME = "Google Books"
VERSION = "1.0.0"
MODULE_KIND = "catalog"
SUPPORTS_NEW_BOOKS = False
SUPPORTS_SEARCH = True
DESCRIPTION = "Google Books API 跨語系通用書目與 ISBN 反查模組（設定頁可選填 API Key 避免匿名限流）。"

API_URL = "https://www.googleapis.com/books/v1/volumes"


def search_book(query: str, config: Dict[str, Any] | None = None, limit: int = 5) -> List[Dict[str, Any]]:
    """依 ISBN 或關鍵字反查 Google Books 書目庫。"""
    q = str(query or "").strip()
    if not q:
        return []
    cfg = config or {}
    gb_key = str(cfg.get("google_books_api_key") or "").strip()
    q_digits = normalize_isbn(q)
    is_isbn_query = bool(q_digits) and (q_digits == re.sub(r"[^0-9Xx]", "", q).upper())

    gb_queries = [f"isbn:{q_digits}", q_digits] if is_isbn_query else [q]
    items_found: List[Dict[str, Any]] = []
    last_status = 200
    for gb_q in gb_queries:
        if not gb_q:
            continue
        params_gb: Dict[str, Any] = {"q": gb_q, "maxResults": min(max(int(limit or 5), 1), 10), "printType": "books"}
        if gb_key:
            params_gb["key"] = gb_key
        resp = requests.get(API_URL, params=params_gb, timeout=7)
        last_status = resp.status_code
        if resp.status_code == 200:
            j = resp.json() or {}
            items_found = j.get("items") or []
            if items_found:
                break
    if not items_found and last_status >= 400 and last_status != 404:
        raise RuntimeError(f"Google Books API 回傳 HTTP {last_status}")

    hits_out: List[Dict[str, Any]] = []
    for vol in items_found[: max(1, int(limit or 5))]:
        vi = vol.get("volumeInfo") or {}
        t_main = str(vi.get("title") or "").strip()
        t_sub = str(vi.get("subtitle") or "").strip()
        full_title = f"{t_main}：{t_sub}" if (t_main and t_sub and t_sub not in t_main) else t_main
        if not full_title:
            continue
        authors = " / ".join(str(a).strip() for a in (vi.get("authors") or []) if a)
        pub = str(vi.get("publisher") or "").strip()
        pub_date = str(vi.get("publishedDate") or "").strip()
        img_links = vi.get("imageLinks") or {}
        img_url = str(img_links.get("thumbnail") or img_links.get("smallThumbnail") or "").strip()
        if img_url.startswith("http://"):
            img_url = "https://" + img_url[7:]
        gb_isbn = ""
        for ident in (vi.get("industryIdentifiers") or []):
            if ident.get("type") == "ISBN_13":
                gb_isbn = normalize_isbn(str(ident.get("identifier") or ""))
                break
        if not gb_isbn and is_isbn_query:
            gb_isbn = q_digits
        si = vol.get("saleInfo") or {}
        lp = (si.get("listPrice") or {}).get("amount")
        sp = (si.get("retailPrice") or {}).get("amount")
        hits_out.append({
            "title": full_title,
            "author": authors,
            "publisher": pub,
            "publish_date": pub_date,
            "list_price": lp,
            "sale_price": sp,
            "store": STORE_NAME,
            "url": str(vi.get("infoLink") or vi.get("canonicalVolumeLink") or ""),
            "image_url": img_url,
            "isbn": gb_isbn,
        })
    return hits_out
