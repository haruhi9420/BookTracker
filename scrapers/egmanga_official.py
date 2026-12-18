"""
長鴻出版社官網外掛爬蟲模組（scrapers/egmanga_official.py）
============================================================
雙引擎搶先抓取長鴻官網新書與未來排程：
1. Cyberbiz 原生 JSON 館別 API（一次取得作者、ISBN、條碼、出版日、分級、系列、價格與封面，零額外詳情頁請求！）
2. 官方「新書&再版資訊（XX月新書）」排程表（連尚未上架商城的未來新書排程也能搶先掌握！）
內建完整官方分類標籤（女性向／BL／GL／18禁／原創），網站若改版時直接編輯本檔即可生效！
"""

from __future__ import annotations

from datetime import date
import re
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote, urljoin

import requests
from bs4 import BeautifulSoup
from core.analytics import extract_genre_tags

STORE_ID = "egmanga_official"
STORE_NAME = "長鴻官網"
VERSION = "1.0.0"
DESCRIPTION = "長鴻官方 Cyberbiz JSON 館別＋每月新書表（含精準 ISBN、出版日與官方分類）"
SUPPORTS_SEARCH = False
SUPPORTS_HTML_IMPORT = False

BASE_URL = "https://www.egmanga.com.tw"
HEADERS_HTML = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "zh-TW,zh;q=0.9",
}
HEADERS_JSON = {
    **HEADERS_HTML,
    "Accept": "application/json",
    "Referer": BASE_URL + "/",
}

# (collection_handle, book_category, base_tags, raw_genre_label)
_COMIC_COLLECTIONS: List[Tuple[str, str, List[str], str]] = [
    ("漫畫-男性向", "漫畫", [], "長鴻:男性向"),
    ("漫畫-女性向", "漫畫", ["女性向／少女"], "長鴻:女性向"),
    ("漫畫-一般向", "漫畫", [], "長鴻:一般向"),
    ("漫畫-bl", "漫畫", ["BL／耽美"], "長鴻:耽美向BL"),
    ("漫畫-gl", "漫畫", ["GL／百合"], "長鴻:百合向GL"),
    ("漫畫-原創", "漫畫", ["華文／原創"], "長鴻:華文原創"),
    ("特裝版-男性向", "漫畫", [], "長鴻:男性向特裝"),
    ("特裝版-女性向", "漫畫", ["女性向／少女"], "長鴻:女性向特裝"),
    ("特裝版-bl", "漫畫", ["BL／耽美"], "長鴻:BL向特裝"),
    ("特裝版-gl", "漫畫", ["GL／百合"], "長鴻:GL向特裝"),
]

_NOVEL_COLLECTIONS: List[Tuple[str, str, List[str], str]] = [
    ("小說-一般向", "輕小說", [], "長鴻:小說一般向"),
    ("小說-女性向", "輕小說", ["女性向／少女"], "長鴻:小說女性向"),
    ("小說-bl", "輕小說", ["BL／耽美"], "長鴻:小說BL"),
    ("小說-gl", "輕小說", ["GL／百合"], "長鴻:小說GL"),
    ("特裝版-小說", "輕小說", [], "長鴻:小說特裝"),
]


def _clean_date(raw: str) -> str:
    m = re.search(r"(20\d{2})[/-](\d{1,2})[/-](\d{1,2})", str(raw or ""))
    if not m:
        return ""
    return f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"


def _parse_brief(brief_html: str) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    if not brief_html:
        return out
    soup = BeautifulSoup(brief_html, "lxml")
    # 每個 <p> 單獨取純文字（避免 <b>作者：</b>XXX 被換行拆成兩行）
    lines = [p.get_text(" ", strip=True) for p in soup.select("p, li, div") if not p.find(["p", "li", "div"])]
    if not lines:
        lines = [l.strip() for l in soup.get_text("\n", strip=True).splitlines() if l.strip()]
    for line in lines:
        line = re.sub(r"\s+", " ", line).strip()
        if not line:
            continue
        if re.match(r"^作者\s*[：:]", line):
            out["author"] = re.sub(r"^作者\s*[：:]\s*", "", line).strip()
        elif re.match(r"^系列\s*[：:]", line):
            out["series_imprint"] = re.sub(r"^系列\s*[：:]\s*", "", line).strip()
        elif re.match(r"^類型\s*[：:]", line):
            out["raw_type"] = re.sub(r"^類型\s*[：:]\s*", "", line).strip()
        elif re.match(r"^分級\s*[：:]", line):
            if "限制" in line or "18" in line:
                out["is_restricted"] = True
        elif re.match(r"^ISBN\s*[：:]", line, re.I):
            digits = re.sub(r"[^0-9Xx]", "", re.sub(r"^ISBN\s*[：:]\s*", "", line, flags=re.I)).upper()
            if len(digits) in (10, 13):
                out["isbn"] = digits
        elif re.match(r"^商品條碼\s*[：:]", line) and not out.get("isbn"):
            digits = re.sub(r"[^0-9Xx]", "", re.sub(r"^商品條碼\s*[：:]\s*", "", line)).upper()
            if len(digits) in (10, 13):
                out["isbn"] = digits
        elif re.match(r"^(?:出版日期|上市日期)\s*[：:]", line):
            d = _clean_date(line)
            if d:
                out["publish_date"] = d
    return out


def _scrape_collection_json(
    handle: str,
    book_cat: str,
    base_tags: List[str],
    raw_label: str,
    max_items: int = 24,
) -> List[Dict[str, Any]]:
    url = f"{BASE_URL}/collections/{quote(handle)}?sort_by=created-descending&page=1"
    r = requests.get(url, headers=HEADERS_JSON, timeout=12)
    r.raise_for_status()
    data = r.json()
    items = data.get("products") if isinstance(data, dict) else data
    if not isinstance(items, list):
        return []

    books: List[Dict[str, Any]] = []
    for p in items[:max_items]:
        title = str(p.get("title") or "").strip()
        if not title or any(bad in title for bad in ("精品", "壓克力", "掛軸", "抱枕", "胸章", "立牌", "簽名資格")):
            continue
        brief = _parse_brief(p.get("brief") or "")
        cat = book_cat or ("輕小說" if "小說" in title else "漫畫")

        is_restr = bool(brief.get("is_restricted"))
        # 長鴻將 BL/GL 統一標為「類型：薔薇百合」，需以明確的館別／系列為準避免 BL 書誤標 GL
        raw_type_clean = brief.get("raw_type", "")
        if "薔薇百合" in raw_type_clean and ("BL／耽美" in base_tags or "耽美" in brief.get("series_imprint", "")):
            raw_type_clean = raw_type_clean.replace("薔薇百合", "")
        extra_tags = extract_genre_tags(
            raw_genre_path=raw_type_clean,
            series_imprint=brief.get("series_imprint", ""),
            is_restricted=is_restr,
        )
        tags = sorted(set(list(base_tags) + extra_tags + (["18禁／限制級"] if is_restr else [])))

        lp_raw = p.get("compare_at_price") or p.get("price")
        sp_raw = p.get("price") or lp_raw
        list_price = int(round(float(lp_raw))) if lp_raw and float(lp_raw) > 0 else None
        sale_price = int(round(float(sp_raw))) if sp_raw and float(sp_raw) > 0 else list_price
        if list_price and sale_price and sale_price > list_price:
            list_price, sale_price = sale_price, list_price

        photo = str(p.get("photo") or "").strip()
        if photo.startswith("//"):
            photo = "https:" + photo
        elif photo.startswith("/"):
            photo = urljoin(BASE_URL, photo)

        rec: Dict[str, Any] = {
            "title": title,
            "author": brief.get("author", ""),
            "publisher": "長鴻",
            "category": cat,
            "publish_date": brief.get("publish_date", ""),
            "list_price": list_price,
            "sale_price": sale_price,
            "store": STORE_NAME,
            "url": urljoin(BASE_URL, str(p.get("url") or "")),
            "image_url": photo,
            "isbn": brief.get("isbn", ""),
            "raw_genre": raw_label,
            "genre_tags": tags,
        }
        if is_restr:
            rec["is_restricted"] = True
        books.append(rec)
    return books


def _scrape_monthly_blog(categories: List[str], max_blogs: int = 1) -> List[Dict[str, Any]]:
    """抓取官方 /blogs/new-and-reprints 最新一期「XX月新書」預定出書表。"""
    books: List[Dict[str, Any]] = []
    try:
        r = requests.get(f"{BASE_URL}/blogs/new-and-reprints", headers=HEADERS_HTML, timeout=12)
        r.raise_for_status()
        soup = BeautifulSoup(r.text, "lxml")

        blog_links: List[Tuple[str, str]] = []
        seen = set()
        for a in soup.select("a[href*='/blogs/new-and-reprints/']"):
            href = urljoin(BASE_URL, a.get("href") or "")
            txt = a.get_text(" ", strip=True)
            if href in seen or not txt or "再版" in txt or "重版" in href:
                continue
            if "新書" in txt:
                seen.add(href)
                blog_links.append((txt, href))
            if len(blog_links) >= max_blogs:
                break

        today = date.today()
        for btitle, burl in blog_links:
            br = requests.get(burl, headers=HEADERS_HTML, timeout=12)
            if br.status_code != 200:
                continue
            bsoup = BeautifulSoup(br.text, "lxml")
            # 從網址或標題推估年份（例 /2612 -> 2026年12月）
            m_slug = re.search(r"/(\d{2})(\d{2})$", burl)
            base_year = 2000 + int(m_slug.group(1)) if m_slug else today.year
            base_month = int(m_slug.group(2)) if m_slug else today.month

            table = bsoup.select_one("table")
            if not table:
                continue
            for tr in table.select("tr")[1:]:
                tds = [td.get_text(" ", strip=True) for td in tr.select("td")]
                if len(tds) < 5:
                    continue
                raw_md, raw_cat, title, author, series_col = tds[:5]
                price_raw = tds[5] if len(tds) > 5 else ""
                if not title or title == "書名":
                    continue

                cat = "輕小說" if "小說" in raw_cat else "漫畫"
                if categories and cat not in categories:
                    continue

                pub_date = ""
                m_md = re.search(r"(\d{1,2})/(\d{1,2})", raw_md)
                if m_md:
                    mo, dy = int(m_md.group(1)), int(m_md.group(2))
                    yr = base_year
                    if base_month == 1 and mo == 12:
                        yr = base_year - 1
                    elif base_month == 12 and mo == 1:
                        yr = base_year + 1
                    pub_date = f"{yr:04d}-{mo:02d}-{dy:02d}"

                m_p = re.search(r"(\d{2,5})", price_raw)
                list_price = int(m_p.group(1)) if m_p else None
                tags = extract_genre_tags(raw_genre_path=raw_cat, series_imprint=series_col)

                books.append({
                    "title": title,
                    "author": author,
                    "publisher": "長鴻",
                    "category": cat,
                    "publish_date": pub_date,
                    "list_price": list_price,
                    "sale_price": None,
                    "store": STORE_NAME,
                    "url": burl,
                    "image_url": "",
                    "isbn": "",
                    "raw_genre": f"長鴻月表:{series_col}" if series_col else "長鴻月表",
                    "genre_tags": tags,
                })
    except Exception:
        pass
    return books


def fetch_new_books(
    categories: List[str],
    limit_per_category: int = 40,
    config: Optional[Dict[str, Any]] = None,
    limit: Optional[int] = None,
) -> List[Dict[str, Any]]:
    eff_limit = limit if limit is not None else limit_per_category
    per_col = max(8, min(eff_limit // 2, 24))
    plan: List[Tuple[str, str, List[str], str]] = [("預購商品", "", [], "長鴻:預購商品")]
    if not categories or "漫畫" in categories:
        plan.extend(_COMIC_COLLECTIONS)
    if not categories or "輕小說" in categories:
        plan.extend(_NOVEL_COLLECTIONS)

    all_books: List[Dict[str, Any]] = []
    seen_urls = set()
    seen_norm_titles = set()

    def _norm(t: str) -> str:
        return re.sub(r"[\s\(\)（）【】\[\]~～\-－:：!！?？、,，.。]+", "", str(t or "")).lower()

    # 1. 先抓 Cyberbiz 館別 JSON（有完整 ISBN、封面、價格、直連網址）
    for handle, book_cat, base_tags, raw_label in plan:
        try:
            items = _scrape_collection_json(handle, book_cat, base_tags, raw_label, max_items=per_col)
        except Exception:
            continue
        for b in items:
            if categories and b["category"] not in categories:
                continue
            u = b.get("url") or ""
            if u and u in seen_urls:
                continue
            if u:
                seen_urls.add(u)
            seen_norm_titles.add(_norm(b["title"]))
            all_books.append(b)

    # 2. 再補官方「XX月新書」預定出書表（補上尚未上架商城的未來排程）
    for b in _scrape_monthly_blog(categories, max_blogs=1):
        nt = _norm(b["title"])
        if nt in seen_norm_titles:
            continue
        seen_norm_titles.add(nt)
        all_books.append(b)

    return all_books
