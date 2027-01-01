"""
誠品線上（eslite.com）外附爬蟲模組
------------------------------------------------------------
網站改版時只需修改本檔案即可，無須重新打包 BookTracker.exe。
介面規範：
  - STORE_ID: 唯一英文識別碼
  - STORE_NAME: 顯示名稱
  - fetch_new_books(categories, limit_per_category, config) -> dict | list
  - search_book(query, config) -> list[dict]
"""

from __future__ import annotations

from datetime import datetime
import time
from typing import Any, Dict, List
import requests
from core.analytics import extract_genre_tags

STORE_ID = "eslite"
STORE_NAME = "誠品線上"
VERSION = "1.2.0"
MODULE_KIND = "bookstore"
SUPPORTS_NEW_BOOKS = True
SUPPORTS_SEARCH = True
DESCRIPTION = "透過誠品線上新版 Holmes 搜尋 API（holmes.eslite.com/v1/search）與商品詳情 API 抓取中文實體漫畫與輕小說新書、查書與日版封面反查。"

API_URL = "https://holmes.eslite.com/v1/search"
DETAIL_API_URL = "https://athena.eslite.com/api/v1/products/{pid}"
IMG_BASE = "https://s.eslite.com"
PRODUCT_BASE = "https://www.eslite.com/product/"

# 誠品中文實體書分類代碼（可依需要自行增減）
CATEGORY_IDS = {
    "輕小說": "45",
    "漫畫": "137",
}

# 誠品 Holmes 精簡高覆蓋查詢詞（兼顧全出版社新書覆蓋率與誠品每分鐘限流額度，零 429 告警）
DEFAULT_PUBLISHERS = [
    "輕小說",
    "漫畫",
    "台灣角川",
    "東立",
    "尖端",
    "青文",
]

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "zh-TW,zh;q=0.9,en-US;q=0.8,en;q=0.7",
    "Origin": "https://www.eslite.com",
    "Referer": "https://www.eslite.com/",
}


def _format_date(raw_date: str) -> str:
    """將誠品日期（ISO '2027-06-29T00:00:00Z' 或舊格式 '01/21/2027 00:00:00'）轉為標準 '2027-06-29'。"""
    if not raw_date:
        return ""
    s = str(raw_date).strip()
    if len(s) >= 10 and s[4:5] == "-" and s[7:8] == "-":
        return s[:10]
    for fmt in ("%m/%d/%Y %H:%M:%S", "%Y/%m/%d", "%Y-%m-%d", "%m/%d/%Y"):
        try:
            return datetime.strptime(s, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return s[:10]


def _is_truthy_flag(val: Any) -> bool:
    if isinstance(val, bool):
        return val
    return str(val or "").strip().lower() in ("yes", "true", "1")


def _parse_price(val: Any) -> Any:
    if val in (None, ""):
        return None
    try:
        num = float(str(val).replace(",", "").strip())
        return int(num) if num.is_integer() else num
    except Exception:
        return val


def _clean_publisher(raw_pub: Any) -> str:
    if isinstance(raw_pub, list):
        pub = raw_pub[0] if raw_pub else ""
    else:
        pub = str(raw_pub or "")
    pub = pub.strip()
    # 簡化常見公司尾綴，與試算表習慣一致
    for suffix in ("股份有限公司", "出版社有限公司", "出版有限公司", "有限公司", "文化事業", "出版事業"):
        if pub.endswith(suffix) and len(pub) > len(suffix):
            pub = pub[: -len(suffix)]
    return pub.strip()


def _parse_hit(hit: Dict[str, Any], category_label: str = "") -> Dict[str, Any]:
    """相容解析新版 Holmes API 單筆物件（扁平欄位）與舊版 Athena fields 結構。"""
    from core.doujin import split_commercial_author_illustrator
    f = hit.get("fields") if isinstance(hit.get("fields"), dict) else hit
    authors = f.get("authors") or f.get("author") or []
    if isinstance(authors, str):
        authors = [authors]
    raw_author_str = " / ".join(str(a).strip() for a in authors if str(a).strip())
    raw_ill_val = f.get("illustrator") or f.get("painter") or ""
    if isinstance(raw_ill_val, list):
        raw_ill_str = " / ".join(str(x).strip() for x in raw_ill_val if str(x).strip())
    else:
        raw_ill_str = str(raw_ill_val).strip()
    author_str, illustrator_str, _ = split_commercial_author_illustrator(raw_author_str, raw_ill_str)

    photo = str(f.get("product_photo_url") or "").strip()
    if photo and not photo.startswith("http"):
        photo = IMG_BASE + photo

    is_restricted = _is_truthy_flag(f.get("restricted"))
    is_ebook = _is_truthy_flag(f.get("is_ebook"))
    eslite_cats = f.get("categories") or []
    genre_tags = extract_genre_tags(eslite_categories=eslite_cats, is_restricted=is_restricted)

    raw_url = str(f.get("url") or "").strip()
    if not raw_url:
        pid = str(f.get("id") or f.get("eslite_sn") or "").strip()
        if pid:
            raw_url = PRODUCT_BASE + pid

    raw_pub = f.get("manufacturers") or f.get("manufacturer") or ""
    pub_date = _format_date(str(f.get("publish_time") or f.get("manufacturer_date") or ""))
    sale_price = _parse_price(f.get("final_price"))
    list_price = _parse_price(f.get("mprice") or f.get("retail_price")) or sale_price
    isbn_val = str(f.get("isbn13") or f.get("isbn") or f.get("ean") or f.get("isbn10") or "").strip()

    return {
        "title": str(f.get("name") or "").strip(),
        "author": author_str,
        "illustrator": illustrator_str,
        "publisher": _clean_publisher(raw_pub),
        "publish_date": pub_date,
        "list_price": list_price,
        "sale_price": sale_price,
        "store": STORE_NAME,
        "url": raw_url,
        "image_url": photo,
        "category": category_label,
        "is_ebook": is_ebook,
        "isbn": isbn_val,
        "original_name": str(f.get("original_name") or "").strip(),
        "is_restricted": is_restricted,
        "raw_genre": f"誠品分類:{','.join(str(c) for c in eslite_cats)}" if genre_tags else "",
        "genre_tags": genre_tags,
        "note": "",
    }


def _classify_eslite_category(raw_cats: Any, wanted_cats: set) -> str:
    """同時支援新版 Holmes 中文階層路徑（'中文書 > 輕小說' / '中文書 > 動漫畫／圖文'）與舊版數字 ID（45 / 137）。"""
    cats_list = [str(c or "") for c in (raw_cats or [])]
    cats_set = set(cats_list)
    joined = " | ".join(cats_list)
    if ("45" in cats_set or "輕小說" in joined) and "輕小說" in wanted_cats:
        return "輕小說"
    if ("137" in cats_set or "動漫畫" in joined or "漫畫" in joined) and "漫畫" in wanted_cats:
        return "漫畫"
    return ""


def _holmes_get(session_or_req: Any, params: Dict[str, Any], timeout: int = 12) -> requests.Response:
    """呼叫誠品 Holmes API，遇 HTTP 429 速率限制採兩段退避重試（1.8s → 3.5s）。"""
    resp = session_or_req.get(API_URL, params=params, headers=HEADERS, timeout=timeout)
    for wait_sec in (1.8, 3.5):
        if resp.status_code != 429:
            break
        retry_after = resp.headers.get("Retry-After")
        try:
            delay = max(wait_sec, min(float(retry_after), 6.0)) if retry_after else wait_sec
        except Exception:
            delay = wait_sec
        time.sleep(delay)
        resp = session_or_req.get(API_URL, params=params, headers=HEADERS, timeout=timeout)
    return resp


def fetch_new_books(
    categories: List[str] | None = None,
    limit_per_category: int = 60,
    config: Dict[str, Any] | None = None,
) -> Dict[str, Any]:
    """抓取誠品線上漫畫／輕小說最新上架與預購新書（新版 Holmes API，含溫和節流與非 200／非 JSON 誠實告警）。"""
    wanted_cats = set(categories or ["輕小說", "漫畫"])
    cfg = config or {}
    publishers = cfg.get("eslite_publishers") or DEFAULT_PUBLISHERS
    per_pub = max(18, int((limit_per_category * 2) / max(len(publishers), 1)) + 8)

    session = requests.Session()
    session.headers.update(HEADERS)

    buckets: Dict[str, List[Dict[str, Any]]] = {"輕小說": [], "漫畫": []}
    seen_ids = set()
    warnings: List[str] = []

    query_terms = list(publishers)
    if "輕小說" in wanted_cats and "輕小說" not in query_terms:
        query_terms.insert(0, "輕小說")
    if "漫畫" in wanted_cats and "漫畫" not in query_terms:
        query_terms.insert(1, "漫畫")

    for idx, pub in enumerate(query_terms):
        if idx > 0:
            time.sleep(0.65)
        params = {
            "q": pub,
            "page_size": max(min(per_pub, 40), 30),
            "page_no": 1,
            "sort_field": "publish_time",
            "sort": "desc",
        }
        try:
            resp = _holmes_get(session, params, timeout=12)
            body_head = (resp.text or "").strip()
            if resp.status_code != 200 or not body_head.startswith("{"):
                warnings.append(f"查詢 {pub} 回傳異常（HTTP {resp.status_code}，Content-Type={resp.headers.get('content-type', '')}）")
                continue
            data = resp.json()
            hits = data.get("results") if isinstance(data.get("results"), list) else ((data.get("hits") or {}).get("hit") or [])
            for h in hits:
                hid = h.get("id") or h.get("eslite_sn")
                if hid in seen_ids:
                    continue
                f = h.get("fields") if isinstance(h.get("fields"), dict) else h
                if _is_truthy_flag(f.get("is_ebook")):
                    continue
                cat_label = _classify_eslite_category(f.get("categories"), wanted_cats)
                if not cat_label:
                    continue

                item = _parse_hit(h, category_label=cat_label)
                if not item["title"]:
                    continue
                seen_ids.add(hid)
                buckets[cat_label].append(item)
        except Exception as exc:
            warnings.append(f"查詢 {pub} 時逾時或異常：{exc}")

    collected: List[Dict[str, Any]] = []
    for cat_name in ["輕小說", "漫畫"]:
        if cat_name not in wanted_cats:
            continue
        items = buckets[cat_name]
        items.sort(key=lambda x: x.get("publish_date") or "", reverse=True)
        collected.extend(items[:limit_per_category])

    return {
        "books": collected,
        "warning": "；".join(warnings[:3]) if warnings else "",
    }


def search_book(query: str, config: Dict[str, Any] | None = None, limit: int = 10) -> List[Dict[str, Any]]:
    """依書名／關鍵字／ISBN 搜尋誠品線上新版 Holmes API（同時支援中文與日文原版書）。"""
    if not query or not query.strip():
        return []
    import re
    cleaned_q = re.sub(r"[\(\)（）\[\]【】〈〉《》「」『』]", " ", query).strip()
    cleaned_q = re.sub(r"\s+", " ", cleaned_q)
    params: Dict[str, Any] = {
        "q": cleaned_q,
        "page_size": min(max(int(limit or 10), 10), 40),
        "page_no": 1,
    }
    try:
        resp = _holmes_get(requests, params, timeout=12)
        if resp.status_code != 200 or not (resp.text or "").strip().startswith("{"):
            return []
        data = resp.json()
        hits = data.get("results") if isinstance(data.get("results"), list) else ((data.get("hits") or {}).get("hit") or [])
        results = []
        for h in hits:
            item = _parse_hit(h, category_label="")
            if item["is_ebook"] or not item["title"]:
                continue
            results.append(item)
            if len(results) >= limit:
                break
        return results
    except Exception:
        return []


def fetch_product_by_url(url: str) -> Dict[str, Any]:
    """透過誠品商品網址直接呼叫詳情 API，精準取得 ISBN-13、日文原書名、作者與封面圖。"""
    import re
    if not url or "eslite.com" not in url.lower():
        return {}
    m = re.search(r"/product/(\d+)", url)
    if not m:
        return {}
    pid = m.group(1)
    detail: Dict[str, Any] = {}
    try:
        resp = requests.get(DETAIL_API_URL.format(pid=pid), headers=HEADERS, timeout=10)
        if resp.status_code != 200 or not resp.text.strip().startswith("{"):
            return {}
        d = resp.json()
        isbn = str(d.get("isbn13") or d.get("ean") or d.get("isbn10") or "").strip()
        isbn = re.sub(r"[^0-9Xx]", "", isbn).upper()
        if len(isbn) in (10, 13):
            detail["isbn"] = isbn
        if d.get("author") or d.get("auth"):
            from core.doujin import split_commercial_author_illustrator
            raw_a = str(d.get("author") or d.get("auth")).strip()
            raw_i = str(d.get("painter") or d.get("illustrator") or "").strip()
            if not raw_i:
                desc_txt = str(d.get("description") or d.get("short_description") or "")
                m_il = re.search(r"(?:繪者|插畫|繪師|作畫)\s*[:：]\s*([^<\n\r/／]{1,35})", desc_txt)
                if m_il:
                    raw_i = m_il.group(1).strip()
            au_c, il_c, _ = split_commercial_author_illustrator(raw_a, raw_i)
            detail["author"] = au_c
            if il_c:
                detail["illustrator"] = il_c
        if d.get("original_name"):
            detail["original_name"] = str(d.get("original_name")).strip()
        if d.get("manufacturer"):
            detail["publisher"] = _clean_publisher(d.get("manufacturer"))
        if d.get("manufacturer_date"):
            detail["publish_date"] = _format_date(str(d.get("manufacturer_date")))
        if d.get("retail_price"):
            detail["list_price"] = d.get("retail_price")
        if d.get("ec_price"):
            detail["sale_price"] = d.get("ec_price")
        if d.get("restricted") is not None:
            detail["is_restricted"] = bool(d.get("restricted"))
        photos = d.get("photos") or []
        if photos and isinstance(photos[0], dict):
            photo = str(photos[0].get("medium_path") or photos[0].get("large_path") or photos[0].get("small_path") or "").strip()
            if photo:
                detail["image_url"] = photo if photo.startswith("http") else (IMG_BASE + photo)
    except Exception:
        pass
    return detail


def search_jp_cover(original_name: str, volume_num: float | None = None) -> str:
    """利用誠品提供的日文原書名，搜尋誠品日文原版書或相關條目以取得日版封面圖。"""
    import re
    if not original_name or len(original_name.strip()) < 2:
        return ""
    q = original_name.strip()
    if volume_num is not None and float(volume_num).is_integer():
        q = f"{q} {int(volume_num)}"
    try:
        resp = _holmes_get(
            requests,
            {"q": q, "page_size": 8, "page_no": 1},
            timeout=10,
        )
        if resp.status_code != 200 or not (resp.text or "").strip().startswith("{"):
            return ""
        data = resp.json()
        hits = data.get("results") if isinstance(data.get("results"), list) else ((data.get("hits") or {}).get("hit") or [])
        norm_orig = re.sub(r"\s+", "", original_name).lower()
        for h in hits:
            f = h.get("fields") if isinstance(h.get("fields"), dict) else h
            photo = str(f.get("product_photo_url") or "").strip()
            if not photo or "restricted" in photo.lower():
                continue
            name_norm = re.sub(r"\s+", "", str(f.get("name") or "") + str(f.get("original_name") or "")).lower()
            if norm_orig[:4] in name_norm:
                return photo if photo.startswith("http") else (IMG_BASE + photo)
    except Exception:
        pass
    return ""
