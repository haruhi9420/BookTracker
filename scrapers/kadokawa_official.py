"""
台灣角川官網外掛爬蟲模組（scrapers/kadokawa_official.py，v1.1.0）
============================================================
搶先抓取台灣角川官方線上商城「輕小說」「漫畫」與「特裝版／限定版預購專區」，
自動從預購標題解析預計出貨月份（如【2027年3月下旬出貨】）與 /products/471... 條碼。
三層穩定備援機制（v5.0.6）：
  1. 優先直連台灣角川官網分類頁；
  2. 若遇 CloudFront / Shopline 403 防護或抓取失敗，立即退回「瀏覽器伴侶擴充套件」使用真實 Chrome Session 代抓；
  3. 若瀏覽器擴充套件離線或同樣受阻，自動優雅降級由「誠品 Athena API」篩選台灣角川最新預購新書補位！
網站若改版時直接編輯本檔，無須重新打包 BookTracker.exe！
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote, urljoin

import requests
from bs4 import BeautifulSoup

STORE_ID = "kadokawa_official"
STORE_NAME = "台灣角川官網"
VERSION = "1.1.0"
DESCRIPTION = "台灣角川官方輕小說・漫畫・特裝限定版預購專區（含套件代抓與誠品 API 備援）"
SUPPORTS_SEARCH = False
SUPPORTS_HTML_IMPORT = False

BASE_URL = "https://www.kadokawa.com.tw"
ESLITE_SEARCH_API = "https://athena.eslite.com/api/v2/search"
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

        isbn = ""
        m_id = re.search(r"/products/((?:97[89]|471)\d{10})", href)
        if m_id:
            isbn = m_id.group(1)

        card_txt = card.get_text(" ", strip=True)
        prices = [int(p.replace(",", "")) for p in re.findall(r"NT\$\s*([\d,]+)", card_txt)]
        list_price = max(prices) if prices else None
        sale_price = min(prices) if prices else None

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


def _try_extension_relay(plan: List[Tuple[str, str]], limit: int) -> Tuple[List[Dict[str, Any]], str]:
    """第二層備援：透過瀏覽器伴侶擴充套件以真實 Chrome Session 代抓台灣角川官網。"""
    try:
        from routes.lookup import get_kadokawa_ext_fetch_relay
        relay = get_kadokawa_ext_fetch_relay()
        return relay.enqueue_and_wait(plan, limit=limit, timeout_sec=11.0)
    except Exception:
        return [], "relay_unavailable"


def _parse_eslite_date(raw: Any) -> str:
    s = str(raw or "").strip()
    if not s:
        return ""
    m_us = re.match(r"^(\d{1,2})/(\d{1,2})/(\d{4})", s)
    if m_us:
        return f"{int(m_us.group(3)):04d}-{int(m_us.group(1)):02d}-{int(m_us.group(2)):02d}"
    m_iso = re.match(r"^(\d{4})[-/](\d{1,2})[-/](\d{1,2})", s)
    if m_iso:
        return f"{int(m_iso.group(1)):04d}-{int(m_iso.group(2)):02d}-{int(m_iso.group(3)):02d}"
    return ""


def _fallback_eslite_kadokawa(categories: List[str], limit: int) -> List[Dict[str, Any]]:
    """第三層備援（方案 1）：從誠品 Athena API 篩選「台灣角川」最新輕小說／漫畫預購與新書補位。"""
    want_novel = "輕小說" in categories
    want_manga = "漫畫" in categories
    books: List[Dict[str, Any]] = []
    seen = set()

    queries: List[Tuple[str, str]] = []
    if want_novel:
        queries.append(("台灣角川 輕小說", "輕小說"))
    if want_manga:
        queries.append(("台灣角川 漫畫", "漫畫"))
    if not queries:
        queries.append(("台灣角川", "輕小說"))

    for q, default_cat in queries:
        try:
            r = requests.get(
                ESLITE_SEARCH_API,
                params={"q": q, "size": min(32, max(16, limit)), "start": 0, "sort": "manufacturer_date:desc"},
                headers={"User-Agent": HEADERS["User-Agent"], "Accept": "application/json"},
                timeout=12,
            )
            if r.status_code != 200:
                continue
            prods = (r.json() or {}).get("products") or []
            for p in prods:
                if not isinstance(p, dict):
                    continue
                pub = str(p.get("manufacturer") or p.get("supplier") or "").strip()
                if "角川" not in pub:
                    continue
                title = str(p.get("name") or "").strip()
                if not title or any(bad in title for bad in ("周邊", "壓克力", "掛軸", "抱枕", "立牌", "滑鼠墊")):
                    continue
                sn = str(p.get("eslite_sn") or "").strip()
                isbn = re.sub(r"[^0-9Xx]", "", str(p.get("isbn13") or p.get("ean") or p.get("isbn10") or "")).upper()
                dedup_k = isbn or sn or title
                if dedup_k in seen:
                    continue
                seen.add(dedup_k)

                img = str(p.get("product_photo_url") or "").strip()
                if img and not img.startswith("http"):
                    img = "https://s.eslite.com" + (img if img.startswith("/") else "/" + img)
                url = f"https://www.eslite.com/product/{sn}" if sn else ""
                pub_date = _parse_eslite_date(p.get("manufacturer_date") or p.get("release_date"))
                cat_hint = str(p.get("category_name") or p.get("sub_category_name") or title)
                cat = "漫畫" if ("漫畫" in cat_hint and want_manga) else default_cat

                books.append({
                    "title": title,
                    "author": str(p.get("author") or "").strip(),
                    "publisher": "台灣角川",
                    "category": cat,
                    "publish_date": pub_date,
                    "list_price": p.get("price"),
                    "sale_price": p.get("final_price") or p.get("price"),
                    "store": "台灣角川(誠品備援)",
                    "url": url,
                    "image_url": img,
                    "isbn": isbn,
                    "original_name": str(p.get("original_name") or "").strip(),
                })
                if len(books) >= limit * len(queries):
                    break
        except Exception:
            continue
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

    plan: List[Tuple[str, str]] = []
    if "輕小說" in cats:
        plan.append(("輕小說", "輕小說"))
        plan.append(("特裝版限定版-3", "輕小說"))
    if "漫畫" in cats:
        plan.append(("漫畫", "漫畫"))

    blocked_403 = False
    for slug, label in plan:
        try:
            for b in _scrape_category(slug, label, min(limit, 24)):
                if b["url"] not in seen_urls:
                    seen_urls.add(b["url"])
                    collected.append(b)
        except requests.HTTPError as exc:
            status_code = getattr(getattr(exc, "response", None), "status_code", None)
            if status_code == 403:
                blocked_403 = True
                warnings.append("台灣角川官網目前啟用 CloudFront/WAF 防護（403）")
                break
            warnings.append(f"{slug} 抓取失敗: {exc}")
        except Exception as exc:
            warnings.append(f"{slug} 抓取失敗: {exc}")

    # 若直連全軍覆沒（403 或連線異常），先退回瀏覽器擴充套件嘗試，再降級誠品 API 補位！
    if not collected and (blocked_403 or warnings):
        ext_books, ext_status = _try_extension_relay(plan, min(limit, 24))
        if ext_books:
            return {
                "books": ext_books,
                "warning": f"台灣角川官網直連受限，已自動切換由瀏覽器擴充套件同步 {len(ext_books)} 筆",
            }
        eslite_books = _fallback_eslite_kadokawa(cats, min(limit, 24))
        if eslite_books:
            ext_hint = "套件離線" if ext_status == "extension_offline" else f"套件狀態：{ext_status}"
            return {
                "books": eslite_books,
                "warning": f"台灣角川官網直連受限（{ext_hint}），已自動由誠品 API 補位台灣角川新書 {len(eslite_books)} 筆",
            }

    return {
        "books": collected,
        "warning": "；".join(warnings) if warnings else "",
    }
