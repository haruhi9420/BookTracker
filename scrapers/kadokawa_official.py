"""
台灣角川官網外掛爬蟲模組（scrapers/kadokawa_official.py）
============================================================
搶先抓取台灣角川官方線上商城「輕小說」「漫畫」與「特裝版／限定版預購專區」，
自動從預購標題解析預計出貨月份（如【2027年3月下旬出貨】）與 /products/471... 條碼。
網站若改版時直接編輯本檔，無須重新打包 BookTracker.exe！
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional
from urllib.parse import quote, urljoin

import requests
from bs4 import BeautifulSoup

STORE_ID = "kadokawa_official"
STORE_NAME = "台灣角川官網"
VERSION = "1.0.0"
DESCRIPTION = "台灣角川官方輕小說・漫畫・特裝限定版預購專區"
SUPPORTS_SEARCH = False
SUPPORTS_HTML_IMPORT = False

BASE_URL = "https://www.kadokawa.com.tw"
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "zh-TW,zh;q=0.9",
}


def _parse_shipping_date(title: str) -> str:
    """從【2027年3月下旬出貨】／【2027年1月出貨】等預購字樣推估出版日期 YYYY-MM-DD。"""
    m = re.search(r"(20\d{2})\s*年\s*(\d{1,2})\s*月\s*(上旬|中旬|下旬)?", str(title or ""))
    if not m:
        return ""
    yr = int(m.group(1))
    mo = int(m.group(2))
    period = m.group(3) or ""
    day = 5 if period == "上旬" else (15 if period == "中旬" else 25)
    return f"{yr:04d}-{mo:02d}-{day:02d}"


def _clean_kadokawa_title(raw: str) -> str:
    s = str(raw or "").strip()
    s = re.sub(r"^[✨🔥🌟📣🎬🎁💥]+\s*", "", s)
    s = re.sub(r"^預購[-－:：\s]*", "", s)
    s = re.sub(r"【[^】]*(?:出貨|發售|預購)[^】]*】", "", s)
    return re.sub(r"\s+", " ", s).strip()


def _scrape_category(cat_slug: str, category_label: str, limit: int) -> List[Dict[str, Any]]:
    url = f"{BASE_URL}/categories/{quote(cat_slug)}?page=1&sort_by=newest&order_by=desc"
    r = requests.get(url, headers=HEADERS, timeout=14)
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "lxml")

    books: List[Dict[str, Any]] = []
    seen = set()
    for card in soup.select(".product-item"):
        a = card.select_one("a[href*='/products/']")
        if not a:
            continue
        href = urljoin(BASE_URL, a.get("href") or "")
        if href in seen:
            continue

        title_el = card.select_one(".title, .product-title, .info-box .title") or a
        raw_title = title_el.get_text(" ", strip=True)
        if not raw_title or any(bad in raw_title for bad in ("周邊", "壓克力", "掛軸", "抱枕", "滑鼠墊", "胸章", "立牌")):
            continue

        pub_date = _parse_shipping_date(raw_title)
        title = _clean_kadokawa_title(raw_title)
        if not title:
            continue

        # 從網址抽取 13 碼條碼（例如 /products/4711289635543 或 /products/978626...）
        isbn = ""
        m_id = re.search(r"/products/((?:97[89]|471)\d{10})", href)
        if m_id:
            isbn = m_id.group(1)

        # 價格（抓 NT$ 數字）
        card_txt = card.get_text(" ", strip=True)
        prices = [int(p.replace(",", "")) for p in re.findall(r"NT\$\s*([\d,]+)", card_txt)]
        list_price = max(prices) if prices else None
        sale_price = min(prices) if prices else None

        # 封面圖（Shopline 常放在 data-src、src 或 style background-image）
        img_url = ""
        img = card.select_one("img")
        if img:
            img_url = (img.get("data-src") or img.get("src") or "").strip()
        if not img_url:
            bg_el = card.select_one("[style*='background-image']")
            if bg_el:
                m_bg = re.search(r"url\(['\"]?(https?://[^'\"\)]+)", bg_el.get("style") or "")
                if m_bg:
                    img_url = m_bg.group(1)
        if img_url.startswith("//"):
            img_url = "https:" + img_url

        seen.add(href)
        books.append({
            "title": title,
            "author": "",
            "publisher": "台灣角川",
            "category": category_label,
            "publish_date": pub_date,
            "list_price": list_price,
            "sale_price": sale_price,
            "store": STORE_NAME,
            "url": href,
            "image_url": img_url,
            "isbn": isbn,
        })
        if len(books) >= limit:
            break
    return books


def fetch_new_books(
    categories: List[str] | None = None,
    limit_per_category: int = 36,
    config: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    cats = categories or ["輕小說", "漫畫"]
    limit = max(10, min(int(limit_per_category or 36), 48))
    collected: List[Dict[str, Any]] = []
    warnings: List[str] = []
    seen_urls = set()

    plan = []
    if "輕小說" in cats:
        plan.append(("輕小說", "輕小說"))
        plan.append(("特裝版限定版-3", "輕小說"))
    if "漫畫" in cats:
        plan.append(("漫畫", "漫畫"))

    for slug, label in plan:
        try:
            for b in _scrape_category(slug, label, min(limit, 24)):
                if b["url"] not in seen_urls:
                    seen_urls.add(b["url"])
                    collected.append(b)
        except Exception as exc:
            warnings.append(f"{slug} 抓取失敗: {exc}")

    return {
        "books": collected,
        "warning": "；".join(warnings) if warnings else "",
    }
