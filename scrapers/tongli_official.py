"""
東立出版社官網外掛爬蟲模組（scrapers/tongli_official.py）
============================================================
搶先抓取東立官方「預定出書表」與「最新上架（輕小說／漫畫）」，
並補齊詳情頁出版日期、定價與 13 碼 ISBN（比一般網路書店更早 1～3 週掌握新刊）。
網站若改版時直接編輯本檔，無須重新打包 BookTracker.exe！
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
import re
from typing import Any, Dict, List, Optional
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup
from core.analytics import extract_genre_tags

STORE_ID = "tongli_official"
STORE_NAME = "東立官網"
VERSION = "1.0.0"
DESCRIPTION = "東立官方預定出書表＋最新上架（含詳情頁出版日與 ISBN）"
SUPPORTS_SEARCH = False
SUPPORTS_HTML_IMPORT = False

BASE_URL = "https://www.tongli.com.tw/"
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Referer": BASE_URL,
}


def _clean_date(raw: str) -> str:
    m = re.search(r"(20\d{2})[/-](\d{1,2})[/-](\d{1,2})", str(raw or ""))
    if not m:
        return ""
    return f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"


def _fetch_detail_fields(url: str) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    if not url:
        return out
    try:
        r = requests.get(url, headers=HEADERS, timeout=8)
        if r.status_code != 200:
            return out
        txt = BeautifulSoup(r.text, "lxml").get_text(" ", strip=True)
        m_date = re.search(r"出版日期[：:]\s*(20\d{2}[/-]\d{1,2}[/-]\d{1,2})", txt)
        if m_date:
            out["publish_date"] = _clean_date(m_date.group(1))
        m_isbn = re.search(r"ISBN[：:]\s*([0-9Xx\-]{10,18})", txt)
        if m_isbn:
            digits = re.sub(r"[^0-9Xx]", "", m_isbn.group(1)).upper()
            if len(digits) in (10, 13):
                out["isbn"] = digits
        m_price = re.search(r"(?:新台幣|定價|售價)[：:\s]*(\d{2,5})\s*元?", txt)
        if m_price:
            out["list_price"] = int(m_price.group(1))
        m_ser = re.search(r"(?:系列|書系|分類)[：:]\s*([^\s｜|]{2,20})", txt)
        is_restr = ("限制級" in txt) or ("18禁" in txt)
        imprint = m_ser.group(1).strip() if m_ser else ""
        if "紫界" in txt and "紫界" not in imprint:
            imprint = f"{imprint} 紫界".strip()
        tags = extract_genre_tags(series_imprint=imprint, is_restricted=is_restr)
        if tags:
            out["raw_genre"] = f"東立書系:{imprint}" if imprint else "東立官網"
            out["genre_tags"] = tags
            if is_restr:
                out["is_restricted"] = True
    except Exception:
        pass
    return out


def _scrape_listing_page(path: str, category: str, limit: int) -> List[Dict[str, Any]]:
    books: List[Dict[str, Any]] = []
    r = requests.get(urljoin(BASE_URL, path), headers=HEADERS, timeout=12)
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "lxml")

    for card in soup.select(".b_package")[:limit]:
        a_tag = card.select_one("a[href*='BooksDetail']") or card.select_one("a[href]")
        href = urljoin(BASE_URL, a_tag.get("href", "")) if a_tag else ""
        img_tag = card.select_one("img")
        img_src = urljoin(BASE_URL, img_tag.get("src", "")) if img_tag and img_tag.get("src") else ""

        parts = [t.strip() for t in card.stripped_strings if t.strip()]
        if not parts:
            continue
        title = parts[0]
        author = ""
        vol_txt = ""
        for p in parts[1:]:
            if re.search(r"第?\s*\d+\s*集|全\s*$", p):
                vol_txt = p
            elif not author:
                author = p
        if vol_txt and vol_txt not in title:
            m_v = re.search(r"(\d+)", vol_txt)
            if m_v and not re.search(rf"(?:^|\D)0*{m_v.group(1)}(?:\D|$)", title):
                title = f"{title}({m_v.group(1)})"

        books.append({
            "title": title,
            "author": author,
            "publisher": "東立",
            "category": category,
            "publish_date": "",
            "list_price": None,
            "sale_price": None,
            "store": STORE_NAME,
            "url": href,
            "image_url": img_src,
            "isbn": "",
        })
    return books


def _scrape_expected_table(categories: List[str], limit: int) -> List[Dict[str, Any]]:
    books: List[Dict[str, Any]] = []
    try:
        r = requests.get(urljoin(BASE_URL, "Search1.aspx?Page=1"), headers=HEADERS, timeout=12)
        if r.status_code != 200:
            return books
        soup = BeautifulSoup(r.text, "lxml")
        for tr in soup.select("tr"):
            tds = [td.get_text(" ", strip=True) for td in tr.select("td")]
            if len(tds) < 4:
                continue
            title = tds[0]
            if not title or title in ("書名", "商品名稱"):
                continue
            author = tds[1] if len(tds) > 1 else ""
            series_type = tds[2] if len(tds) > 2 else ""
            cat = "輕小說" if ("小說" in series_type or "炫小說" in series_type) else "漫畫"
            if cat not in categories:
                continue
            price_val: Optional[int] = None
            for col in tds[3:]:
                if re.fullmatch(r"\d{2,5}", col):
                    price_val = int(col)
                    break
            a_tag = tr.select_one("a[href]")
            href = urljoin(BASE_URL, a_tag.get("href", "")) if a_tag else urljoin(BASE_URL, "Search1.aspx?Page=1")
            books.append({
                "title": title,
                "author": author,
                "publisher": "東立",
                "category": cat,
                "publish_date": "",
                "list_price": price_val,
                "sale_price": price_val,
                "store": STORE_NAME,
                "url": href,
                "image_url": "",
                "isbn": "",
                "note": "東立官方預定出書",
            })
            if len(books) >= limit:
                break
    except Exception:
        pass
    return books


def fetch_new_books(
    categories: List[str] | None = None,
    limit_per_category: int = 40,
    config: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    cats = categories or ["輕小說", "漫畫"]
    limit = max(10, min(int(limit_per_category or 40), 48))
    collected: List[Dict[str, Any]] = []
    warnings: List[str] = []

    if "輕小說" in cats:
        try:
            collected.extend(_scrape_listing_page("NovelDetail.aspx?page=1&s=1", "輕小說", min(limit, 24)))
        except Exception as exc:
            warnings.append(f"輕小說頁失敗: {exc}")
    if "漫畫" in cats:
        try:
            collected.extend(_scrape_listing_page("webpagebooks.aspx?page=1&s=1", "漫畫", min(limit, 24)))
        except Exception as exc:
            warnings.append(f"漫畫頁失敗: {exc}")

    # 並發補齊詳情頁的出版日、定價與 ISBN（取前 24 筆保持速度在 2~3 秒內）
    detail_targets = [b for b in collected if "BooksDetail.aspx" in (b.get("url") or "")][:24]
    if detail_targets:
        with ThreadPoolExecutor(max_workers=6) as pool:
            fmap = {pool.submit(_fetch_detail_fields, b["url"]): b for b in detail_targets}
            for fut in as_completed(fmap):
                b = fmap[fut]
                try:
                    info = fut.result()
                    if info.get("publish_date"):
                        b["publish_date"] = info["publish_date"]
                    if info.get("isbn"):
                        b["isbn"] = info["isbn"]
                    if info.get("list_price"):
                        b["list_price"] = info["list_price"]
                        b["sale_price"] = info["list_price"]
                    if info.get("genre_tags"):
                        b["genre_tags"] = info["genre_tags"]
                        b["raw_genre"] = info.get("raw_genre", "")
                    if info.get("is_restricted"):
                        b["is_restricted"] = True
                except Exception:
                    pass

    # 加上預定出書表（搶先預告）
    seen_titles = {b["title"].strip().lower() for b in collected}
    for exp in _scrape_expected_table(cats, min(limit, 30)):
        if exp["title"].strip().lower() not in seen_titles:
            seen_titles.add(exp["title"].strip().lower())
            collected.append(exp)

    return {
        "books": collected,
        "warning": "；".join(warnings) if warnings else "",
    }
