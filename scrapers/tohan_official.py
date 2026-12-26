"""
台灣東販官網外掛爬蟲模組（scrapers/tohan_official.py）
============================================================
搶先抓取台灣東販官網「本月新刊」、「翻譯／華文輕小說」、「限定版／特裝版」、
「PURE 系列（BL）」、「S&S／GL」與首頁預購品，
並並發補齊詳情頁精準出版日期、13 碼 ISBN、作者、定價／優惠價、高清封面與官方分類。
網站若改版時直接編輯本檔，無須重新打包 BookTracker.exe！
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
import re
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup
from core.analytics import extract_genre_tags

STORE_ID = "tohan_official"
STORE_NAME = "台灣東販官網"
VERSION = "1.0.0"
DESCRIPTION = "台灣東販官方本月新刊・預購特裝版・輕小說與漫畫（含詳情頁出版日與 ISBN）"
SUPPORTS_SEARCH = False
SUPPORTS_HTML_IMPORT = False

BASE_URL = "https://www.tohan.com.tw/"
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "zh-TW,zh;q=0.9",
    "Referer": BASE_URL,
}

# (cid, book_category, base_tags, raw_genre_label)
_LISTING_CIDS: List[Tuple[int, str, List[str], str]] = [
    (107, "漫畫", [], "台灣東販:本月新刊"),
    (174, "漫畫", [], "台灣東販:限定版/特裝版"),
    (173, "漫畫", ["BL／耽美"], "台灣東販:限定版/特裝版(PURE)"),
    (172, "漫畫", ["GL／百合"], "台灣東販:S&S/GL"),
    (2, "漫畫", ["BL／耽美"], "台灣東販:PURE系列(BL)"),
    (17, "輕小說", [], "台灣東販:翻譯輕小說"),
    (139, "輕小說", ["華文／原創"], "台灣東販:華文輕小說"),
]


def _clean_date(raw: str) -> str:
    m = re.search(r"(20\d{2})[/-](\d{1,2})[/-](\d{1,2})", str(raw or ""))
    if not m:
        return ""
    return f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"


def _extract_product_id(href: str) -> str:
    m = re.search(r"[?&]id=(\d+)", str(href or ""))
    return m.group(1) if m else ""


def _fetch_detail(pid: str, fallback_cat: str, base_tags: List[str], raw_label: str) -> Optional[Dict[str, Any]]:
    url = f"{BASE_URL}product.php?act=view&id={pid}"
    try:
        r = requests.get(url, headers=HEADERS, timeout=10)
        if r.status_code != 200:
            return None
        soup = BeautifulSoup(r.text, "lxml")
        main = soup.select_one(".main-top") or soup
        txt = main.get_text(" ", strip=True)

        # 書名（台灣東販使用 h3.book-name 與 <title>）
        title = ""
        el_bn = soup.select_one("h3.book-name, .main-top h3, .product-slider h3")
        if el_bn:
            title = el_bn.get_text(" ", strip=True)
        if not title and soup.title:
            raw_t = soup.title.get_text(" ", strip=True)
            title = raw_t.split("_", 1)[0].split("|", 1)[0].strip()
        if not title:
            return None
        title = re.sub(r"^\s*【預購】\s*", "", title).strip()

        # 作者與繪者
        author = ""
        illustrator = ""
        m_au = re.search(r"作者\s+(.+?)(?=\s+(?:譯者|繪者|插畫|ISBN|出版日期|定價|優惠價|系列|$))", txt)
        if m_au:
            author = re.sub(r"\s+", " ", m_au.group(1)).strip()
        m_il = re.search(r"(?:繪者|插畫|繪師)\s+(.+?)(?=\s+(?:作者|譯者|ISBN|出版日期|定價|優惠價|系列|$))", txt)
        if m_il:
            illustrator = re.sub(r"\s+", " ", m_il.group(1)).strip()

        # ISBN
        isbn = ""
        m_isbn = re.search(r"ISBN\s+((?:97[89]|471)[0-9Xx\-]{10,16})", txt, re.I)
        if m_isbn:
            digits = re.sub(r"[^0-9Xx]", "", m_isbn.group(1)).upper()
            if len(digits) in (10, 13):
                isbn = digits

        # 出版日期
        pub_date = ""
        m_date = re.search(r"出版日期\s+(20\d{2}[/-]\d{1,2}[/-]\d{1,2})", txt)
        if m_date:
            pub_date = _clean_date(m_date.group(1))

        # 定價與優惠價
        list_price = None
        sale_price = None
        m_lp = re.search(r"定價\s*NT\$\s*([\d,]+)", txt)
        if m_lp:
            list_price = int(m_lp.group(1).replace(",", ""))
        m_sp = re.search(r"優惠價(?:\s*\d+\s*折)?\s*NT\$\s*([\d,]+)", txt)
        if m_sp:
            sale_price = int(m_sp.group(1).replace(",", ""))
        if list_price and sale_price and sale_price > list_price:
            list_price, sale_price = sale_price, list_price

        # 封面圖（台灣東販商品圖路徑為 data/goods/...）
        img_url = ""
        og_img = soup.select_one("meta[property='og:image']")
        if og_img and og_img.get("content"):
            img_url = urljoin(BASE_URL, og_img.get("content").strip())
        if not img_url:
            for img in main.select("img"):
                src = (img.get("src") or "").strip()
                if src and any(k in src.lower() for k in ("data/goods", "upload", "product", "book")) and "logo" not in src.lower():
                    img_url = urljoin(BASE_URL, src)
                    break

        # 麵包屑與官方分類（PURE = BL、GL、限制級；排除全站導覽列誤抓）
        bc = soup.select_one(".breadcrumb, .path, .nav_path")
        bc_txt = bc.get_text(" ", strip=True) if bc else ""
        if len(bc_txt) > 120:
            bc_txt = ""
        title_bc = soup.title.get_text(" ", strip=True) if soup.title else ""
        full_meta = f"{bc_txt} {raw_label} {title_bc}"
        is_restr = ("限制級" in txt) or ("18禁" in txt) or ("限制級" in bc_txt)
        extra_tags = extract_genre_tags(raw_genre_path=f"{bc_txt} {raw_label}", series_imprint=bc_txt, is_restricted=is_restr)
        if "PURE" in full_meta.upper() and "BL／耽美" not in extra_tags:
            extra_tags.append("BL／耽美")
        tags = sorted(set(list(base_tags) + extra_tags + (["18禁／限制級"] if is_restr else [])))

        cat = fallback_cat
        if "輕小說" in full_meta or "小說" in bc_txt:
            cat = "輕小說"

        rec: Dict[str, Any] = {
            "title": title,
            "author": author,
            "illustrator": illustrator,
            "publisher": "台灣東販",
            "category": cat,
            "publish_date": pub_date,
            "list_price": list_price,
            "sale_price": sale_price,
            "store": STORE_NAME,
            "url": url,
            "image_url": img_url,
            "isbn": isbn,
            "raw_genre": bc_txt[:50] if bc_txt else raw_label,
            "genre_tags": tags,
        }
        if is_restr:
            rec["is_restricted"] = True
        return rec
    except Exception:
        return None


def _collect_listing_ids(url: str, cid: int, max_items: int) -> List[str]:
    r = requests.get(url, headers=HEADERS, timeout=12)
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "lxml")
    ids: List[str] = []
    seen = set()
    # 嚴格限定含該 cid 參數的商品連結，避免誤抓側邊欄預購廣告造成分類汙染
    cid_token = f"cid={cid}&"
    for a in soup.select("a[href*='product.php?act=view']"):
        href = a.get("href") or ""
        if cid_token not in href:
            continue
        pid = _extract_product_id(href)
        if pid and pid not in seen:
            seen.add(pid)
            ids.append(pid)
        if len(ids) >= max_items:
            break
    return ids


def fetch_new_books(
    categories: List[str],
    limit_per_category: int = 40,
    config: Optional[Dict[str, Any]] = None,
    limit: Optional[int] = None,
) -> List[Dict[str, Any]]:
    eff_limit = limit if limit is not None else limit_per_category
    per_cid = max(10, min(eff_limit // 2, 24))
    pid_meta: Dict[str, Tuple[str, List[str], str]] = {}
    pid_order: List[str] = []

    def _register(pid: str, cat: str, tags: List[str], label: str) -> None:
        if pid in pid_meta:
            old_cat, old_tags, old_label = pid_meta[pid]
            merged = sorted(set(old_tags + tags))
            pid_meta[pid] = (old_cat, merged, old_label)
            return
        pid_meta[pid] = (cat, list(tags), label)
        pid_order.append(pid)

    # 1. 首頁預購區（搶先抓預購特裝版）
    try:
        r0 = requests.get(BASE_URL, headers=HEADERS, timeout=12)
        if r0.status_code == 200:
            s0 = BeautifulSoup(r0.text, "lxml")
            for a in s0.select("a[href*='product.php?act=view']"):
                txt = a.get_text(" ", strip=True)
                if "預購" in txt:
                    pid = _extract_product_id(a.get("href") or "")
                    if pid:
                        _register(pid, "漫畫", [], "台灣東販:預購")
    except Exception:
        pass

    # 2. 各官方分類頁（本月新刊／特裝版／輕小說／BL／GL）
    for cid, cat, tags, label in _LISTING_CIDS:
        if categories and cat not in categories and cid != 107:
            continue
        try:
            cnt = max(per_cid, 36) if cid == 107 else (per_cid if cid == 17 else min(12, per_cid))
            for pid in _collect_listing_ids(f"{BASE_URL}product.php?cid={cid}", cid=cid, max_items=cnt):
                _register(pid, cat, tags, label)
        except Exception:
            continue

    # 3. 並發補抓詳情頁（上限 65 筆，維持快速回應）
    targets = pid_order[: min(len(pid_order), max(eff_limit, 65))]
    results_map: Dict[str, Dict[str, Any]] = {}
    if targets:
        with ThreadPoolExecutor(max_workers=8) as ex:
            fut_map = {
                ex.submit(_fetch_detail, pid, *pid_meta[pid]): pid
                for pid in targets
            }
            for fut in as_completed(fut_map):
                pid = fut_map[fut]
                try:
                    rec = fut.result()
                except Exception:
                    rec = None
                if rec and (not categories or rec["category"] in categories):
                    results_map[pid] = rec

    return [results_map[pid] for pid in targets if pid in results_map]
