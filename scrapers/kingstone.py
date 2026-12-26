"""
金石堂（kingstone.com.tw）外附爬蟲模組（v1.2.0）
------------------------------------------------------------
v1.2.0 升級：
  - 自動進入商品詳情頁（/basic/{prodno}/）讀取結構化 JSON-LD 與書籍資訊，
    取得精準的 13 碼 ISBN（gtin13）、真實出版社與出版日期，搭配主程式 ISBN 比對徹底杜絕誤判與重複！
  - 採用 6 執行緒並發抓取 ＋ 本機詳情頁快取（data/kingstone_detail_cache.json），
    已抓過的商品頁不再重複請求，兼顧精準度與速度。
  - 網站改版時只需修改本檔案，免重新打包 BookTracker.exe。
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
import json
from pathlib import Path
import re
import sys
from typing import Any, Dict, List
from urllib.parse import quote, urljoin
import requests
from bs4 import BeautifulSoup
from core.analytics import extract_genre_tags

STORE_ID = "kingstone"
STORE_NAME = "金石堂"
VERSION = "1.3.0"
DESCRIPTION = "抓取金石堂漫畫與輕小說本月新書，支援商品頁直讀 13 碼 ISBN、出版社、出版日、封面圖與原文書名（含本機快取）。"

BASE_URL = "https://www.kingstone.com.tw"

# 金石堂本月新書出版專區網址（可自行增減或修改）
CATEGORY_URLS = {
    "輕小說": "https://www.kingstone.com.tw/monthpublish/book/qqqq/",
    "漫畫": "https://www.kingstone.com.tw/monthpublish/book/hhhh/",
}

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "zh-TW,zh;q=0.9,en-US;q=0.8,en;q=0.7",
}


def _get_cache_path() -> Path:
    if getattr(sys, "frozen", False):
        root = Path(sys.executable).resolve().parent
    else:
        root = Path(__file__).resolve().parent.parent
    data_dir = root / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    return data_dir / "kingstone_detail_cache.json"


def _load_detail_cache() -> Dict[str, Dict[str, Any]]:
    p = _get_cache_path()
    if p.exists():
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(d, dict):
                return d
        except Exception:
            pass
    return {}


def _save_detail_cache(cache: Dict[str, Dict[str, Any]]) -> None:
    try:
        # 最多保留最近 3000 筆詳情快取避免檔案無限膨脹
        if len(cache) > 3000:
            keys = list(cache.keys())[-3000:]
            cache = {k: cache[k] for k in keys}
        _get_cache_path().write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


def _extract_prices(text: str) -> tuple[int | None, int | None]:
    """從金石堂價格區塊抽出（定價, 優惠價）。"""
    if not text:
        return None, None
    sale_m = re.search(r"(?:折|特價|優惠價|售價)[^\d]{0,6}(\d{2,5})\s*元", text)
    list_m = re.search(r"定價[^\d]{0,6}(\d{2,5})\s*元", text)
    disc_m = re.search(r"(\d{2})\s*折", text)

    sale_price = int(sale_m.group(1)) if sale_m else None
    list_price = int(list_m.group(1)) if list_m else None

    if sale_price is None:
        nums = [int(n) for n in re.findall(r"(\d{2,5})\s*元", text)]
        if nums:
            sale_price = nums[-1]
            if len(nums) >= 2 and list_price is None:
                list_price = max(nums)

    if list_price is None and sale_price is not None and disc_m:
        disc = int(disc_m.group(1))
        if 50 <= disc <= 99:
            list_price = int(round(sale_price / (disc / 100.0)))

    return list_price, sale_price


def _clean_href(href: str) -> str:
    if not href:
        return ""
    full = urljoin(BASE_URL, href)
    return full.split("?")[0]


def _normalize_date(raw: str) -> str:
    if not raw:
        return ""
    m = re.search(r"(20\d{2}|19\d{2})[-/年](\d{1,2})[-/月](\d{1,2})", str(raw))
    if m:
        return f"{int(m.group(1)):04d}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    return ""


def _fetch_product_detail(url: str) -> Dict[str, Any]:
    """進入金石堂單本商品頁讀取 ISBN-13、出版社、出版日期、作者、封面圖與原文書名。"""
    detail: Dict[str, Any] = {
        "isbn": "",
        "publisher": "",
        "publish_date": "",
        "author": "",
        "image_url": "",
        "original_name": "",
        "raw_genre": "",
        "genre_tags": [],
    }
    try:
        resp = requests.get(url, headers=HEADERS, timeout=10)
        if resp.status_code != 200:
            return detail
        soup = BeautifulSoup(resp.text, "lxml")

        # 0. og:image（自動忽略 restricted.jpg 遮罩圖）與 meta description 官方分類路徑（例：類別: 輕小說 ＞ BL /耽美 ＞ 韓國）
        og_img = soup.select_one('meta[property="og:image"]')
        if og_img and og_img.get("content"):
            img_u = str(og_img.get("content")).strip()
            if img_u and "restricted" not in img_u.lower():
                detail["image_url"] = img_u
        meta_desc = soup.select_one('meta[name="description"]')
        if meta_desc and meta_desc.get("content"):
            m_cat = re.search(r"類別[：:]\s*([^|]+)", str(meta_desc.get("content")))
            if m_cat:
                raw_g = m_cat.group(1).strip()
                detail["raw_genre"] = raw_g
                detail["genre_tags"] = extract_genre_tags(raw_genre_path=raw_g)

        # 1. 優先讀取標準 Schema.org JSON-LD（gtin13 / isbn / publisher / author / datePublished）
        for sc in soup.select('script[type="application/ld+json"]'):
            raw_json = (sc.string or "").strip()
            if not raw_json or ("gtin13" not in raw_json and "isbn" not in raw_json.lower()):
                continue
            try:
                obj = json.loads(raw_json)
                if isinstance(obj, list):
                    obj = next((x for x in obj if isinstance(x, dict) and (x.get("gtin13") or x.get("isbn"))), {})
                if not isinstance(obj, dict):
                    continue
                isbn_val = str(obj.get("isbn") or obj.get("gtin13") or "").strip()
                isbn_clean = re.sub(r"[^0-9Xx]", "", isbn_val).upper()
                if len(isbn_clean) in (10, 13):
                    detail["isbn"] = isbn_clean
                pub = obj.get("publisher")
                if isinstance(pub, dict):
                    detail["publisher"] = str(pub.get("name") or "").strip()
                elif isinstance(pub, str):
                    detail["publisher"] = pub.strip()
                if obj.get("datePublished"):
                    detail["publish_date"] = _normalize_date(str(obj.get("datePublished")))
                au = obj.get("author")
                if isinstance(au, dict) and au.get("name"):
                    detail["author"] = str(au.get("name")).strip()
                elif isinstance(au, list):
                    names = [str(x.get("name") if isinstance(x, dict) else x).strip() for x in au]
                    detail["author"] = " / ".join(n for n in names if n)
                elif isinstance(au, str):
                    detail["author"] = au.strip()
                if not detail["image_url"] and obj.get("image"):
                    im = obj["image"][0] if isinstance(obj["image"], list) else obj["image"]
                    im_s = str(im or "").strip()
                    if im_s and "restricted" not in im_s.lower():
                        detail["image_url"] = im_s
            except Exception:
                continue

        # 2. 用頁面純文字補齊 JSON-LD 未提供的出版社、出版日、ISBN、原文書名
        text = soup.get_text("\n", strip=True)
        if not detail["isbn"]:
            m = re.search(r"ISBN[^0-9A-Za-z]{0,6}([0-9]{10,13})", text)
            if m:
                detail["isbn"] = m.group(1).strip()
        if not detail["publisher"]:
            m = re.search(r"出版社[：:\s]*([^\n\r]{1,30})", text)
            if m:
                detail["publisher"] = m.group(1).strip()
        if not detail["publish_date"]:
            m = re.search(r"出版日[期]?[：:\s]*(\d{4}[-/年]\d{1,2}[-/月]\d{1,2})", text)
            if m:
                detail["publish_date"] = _normalize_date(m.group(1))
        m_il = re.search(r"(?:繪者|繪師|插畫|作畫)[：:\s]*([^\n\r]{1,40})", text)
        if m_il:
            detail["illustrator"] = m_il.group(1).strip()
        if detail.get("author") and not detail.get("illustrator"):
            from core.doujin import split_commercial_author_illustrator
            a_s, i_s, did = split_commercial_author_illustrator(detail["author"])
            if did:
                detail["author"], detail["illustrator"] = a_s, i_s
        m_orig = re.search(r"(?:原文書名|原書名|日文書名)[：:\s]*([^\n\r]{2,60})", text)
        if m_orig:
            detail["original_name"] = m_orig.group(1).strip()
    except Exception:
        pass
    return detail


def fetch_product_by_url(url: str) -> Dict[str, Any]:
    """給主程式補齊引擎呼叫：依既有金石堂商品網址直讀詳情頁（含本機快取），補齊 ISBN 與出版日。"""
    if not url or "kingstone.com.tw" not in url.lower():
        return {}
    clean_u = url.split("?")[0]
    cache = _load_detail_cache()
    cached = cache.get(clean_u)
    if cached and cached.get("isbn") and cached.get("publish_date"):
        return dict(cached)
    detail = _fetch_product_detail(clean_u)
    if detail.get("isbn") or detail.get("publisher") or detail.get("publish_date"):
        cache[clean_u] = detail
        _save_detail_cache(cache)
    return detail


def _enrich_with_details(items: List[Dict[str, Any]], max_workers: int = 6) -> None:
    """使用多執行緒＋本機快取替缺少 ISBN 或出版社的金石堂商品補齊詳情頁資料。"""
    cache = _load_detail_cache()
    need_fetch: List[Dict[str, Any]] = []

    for it in items:
        url = it.get("url") or ""
        if not url:
            continue
        cached = cache.get(url)
        if cached and (cached.get("isbn") or cached.get("publisher")) and "raw_genre" in cached:
            _merge_detail(it, cached)
        elif not it.get("isbn") or not it.get("publisher") or not it.get("publish_date") or (cached and "raw_genre" not in cached):
            need_fetch.append(it)

    if not need_fetch:
        return

    updated_cache = False
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        future_map = {pool.submit(_fetch_product_detail, it["url"]): it for it in need_fetch}
        for fut in as_completed(future_map):
            it = future_map[fut]
            try:
                detail = fut.result()
                if detail.get("isbn") or detail.get("publisher") or detail.get("publish_date"):
                    cache[it["url"]] = detail
                    updated_cache = True
                    _merge_detail(it, detail)
            except Exception:
                continue

    if updated_cache:
        _save_detail_cache(cache)


def _merge_detail(item: Dict[str, Any], detail: Dict[str, Any]) -> None:
    if detail.get("isbn") and not item.get("isbn"):
        item["isbn"] = detail["isbn"]
    if detail.get("publisher") and not item.get("publisher"):
        item["publisher"] = detail["publisher"]
    if detail.get("publish_date") and not item.get("publish_date"):
        item["publish_date"] = detail["publish_date"]
    if detail.get("author") and not item.get("author"):
        item["author"] = detail["author"]
    if detail.get("illustrator") and not item.get("illustrator"):
        item["illustrator"] = detail["illustrator"]
    if detail.get("original_name") and not item.get("original_name"):
        item["original_name"] = detail["original_name"]
    if detail.get("raw_genre") and not item.get("raw_genre"):
        item["raw_genre"] = detail["raw_genre"]
    if detail.get("genre_tags"):
        merged_tags = list(item.get("genre_tags") or [])
        for gt in detail["genre_tags"]:
            if gt and gt not in merged_tags:
                merged_tags.append(gt)
        item["genre_tags"] = merged_tags
    if detail.get("image_url") and (not item.get("image_url") or "restricted" in str(item.get("image_url")).lower()):
        item["image_url"] = detail["image_url"]


def _parse_card(card: Any, category_label: str) -> Dict[str, Any] | None:
    name_el = (
        card.select_one("h3.pdnamebox a")
        or card.select_one(".pdnamebox a")
        or card.select_one("a[title][href*='/basic/']")
    )
    if not name_el:
        return None
    title = (name_el.get_text(" ", strip=True) or name_el.get("title") or "").strip()
    if not title or len(title) < 2:
        return None

    href = _clean_href(name_el.get("href") or "")
    if "/basic/" not in href:
        return None

    classbox = card.select_one(".classbox")
    class_text = classbox.get_text(" ", strip=True) if classbox else ""
    is_ebook = ("電子書" in class_text) or ("電子書" in title) or ("/basic/280" in href)

    author_el = card.select_one(".author")
    author = ""
    if author_el:
        author = re.sub(r"\s*[著編譯繪]\s*$", "", author_el.get_text(" ", strip=True)).strip()

    pub_el = card.select_one(".publish")
    publisher = ""
    if pub_el:
        publisher = re.sub(r"\s*出版\s*$", "", pub_el.get_text(" ", strip=True)).strip()

    date_el = card.select_one(".pubdate, .date")
    publish_date = _normalize_date(date_el.get_text(" ", strip=True)) if date_el else ""

    price_el = card.select_one(".priceset, .buymixbox")
    list_price, sale_price = _extract_prices(price_el.get_text(" ", strip=True) if price_el else "")

    img_el = card.select_one(".coverbox img")
    image_url = ""
    if img_el:
        image_url = img_el.get("data-src") or img_el.get("src") or ""

    return {
        "title": title,
        "author": author,
        "publisher": publisher,
        "publish_date": publish_date,
        "list_price": list_price,
        "sale_price": sale_price,
        "store": STORE_NAME,
        "url": href,
        "image_url": image_url,
        "category": category_label,
        "isbn": "",
        "is_ebook": is_ebook,
        "note": "",
    }


def fetch_new_books(
    categories: List[str] | None = None,
    limit_per_category: int = 60,
    config: Dict[str, Any] | None = None,
) -> Dict[str, Any]:
    """抓取金石堂本月新書出版（漫畫／輕小說），並進入商品頁補齊 ISBN、出版社與出版日。"""
    cats = categories or ["輕小說", "漫畫"]
    session = requests.Session()
    session.headers.update(HEADERS)

    collected: List[Dict[str, Any]] = []
    seen_urls = set()
    warnings: List[str] = []

    for cat_name in cats:
        url = CATEGORY_URLS.get(cat_name)
        if not url:
            continue
        try:
            resp = session.get(url, timeout=15)
            if resp.status_code != 200:
                warnings.append(f"{cat_name}頁面回傳 HTTP {resp.status_code}")
                continue
            soup = BeautifulSoup(resp.text, "lxml")

            cards = soup.select("div.mod_prod_card, li.displayunit")
            count = 0
            for card in cards:
                item = _parse_card(card, category_label=cat_name)
                if not item or item["is_ebook"]:
                    continue
                if item["url"] in seen_urls:
                    continue
                seen_urls.add(item["url"])
                collected.append(item)
                count += 1
                if count >= limit_per_category:
                    break
        except Exception as exc:
            warnings.append(f"抓取金石堂 {cat_name} 失敗：{exc}")

    # 自動進入每本商品頁補齊真實 ISBN-13、出版社與出版日期（已快取者 0 秒完成）
    _enrich_with_details(collected, max_workers=6)

    return {
        "books": collected,
        "warning": "；".join(warnings) if warnings else "",
    }


def search_book(query: str, config: Dict[str, Any] | None = None, limit: int = 8) -> List[Dict[str, Any]]:
    """依書名／關鍵字／ISBN 搜尋金石堂，並自動替前幾筆補齊詳情頁 ISBN 與出版日（含快取）。"""
    if not query or not query.strip():
        return []
    cleaned_q = re.sub(r"[\(\)（）\[\]【】〈〉《》「」『』]", " ", query).strip()
    cleaned_q = re.sub(r"\s+", " ", cleaned_q)
    url = f"{BASE_URL}/search/key/{quote(cleaned_q)}"
    try:
        resp = requests.get(url, headers=HEADERS, timeout=12)
        if resp.status_code != 200:
            return []
        soup = BeautifulSoup(resp.text, "lxml")
        results: List[Dict[str, Any]] = []
        for card in soup.select("li.displayunit"):
            item = _parse_card(card, category_label="")
            if not item or item["is_ebook"]:
                continue
            results.append(item)
            if len(results) >= limit:
                break
        if results:
            _enrich_with_details(results[:5], max_workers=5)
        return results
    except Exception:
        return []
