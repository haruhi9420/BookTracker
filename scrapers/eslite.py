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
from typing import Any, Dict, List
import requests
from core.analytics import extract_genre_tags

STORE_ID = "eslite"
STORE_NAME = "誠品線上"
VERSION = "1.1.0"
DESCRIPTION = "透過誠品線上公開搜尋與商品詳情 API 抓取中文實體漫畫與輕小說新書（含日文原書名、ISBN 網址直讀與日版封面查詢）。"

API_URL = "https://athena.eslite.com/api/v2/search"
DETAIL_API_URL = "https://athena.eslite.com/api/v1/products/{pid}"
IMG_BASE = "https://s.eslite.com"

# 誠品中文實體書分類代碼（可依需要自行增減）
CATEGORY_IDS = {
    "輕小說": "45",
    "漫畫": "137",
}

# 台灣主力漫畫／輕小說出版社清單（用於掃描各家最新上架與預購新書，可自由增減）
DEFAULT_PUBLISHERS = [
    "台灣角川",
    "東立",
    "尖端",
    "青文",
    "台灣東販",
    "長鴻",
    "平心",
    "三日月",
    "四季",
    "蓋亞",
    "威向",
]

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "zh-TW,zh;q=0.9,en-US;q=0.8,en;q=0.7",
}


def _format_date(raw_date: str) -> str:
    """將誠品日期 '01/21/2027 00:00:00' 轉為標準 '2027-01-21'。"""
    if not raw_date:
        return ""
    s = str(raw_date).strip()
    for fmt in ("%m/%d/%Y %H:%M:%S", "%Y/%m/%d", "%Y-%m-%d", "%m/%d/%Y"):
        try:
            return datetime.strptime(s, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return s[:10]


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
    from core.doujin import split_commercial_author_illustrator
    f = hit.get("fields") or {}
    authors = f.get("author") or []
    raw_author_str = " / ".join(a.strip() for a in authors if isinstance(a, str) and a.strip())
    raw_ill_val = f.get("illustrator") or f.get("painter") or ""
    if isinstance(raw_ill_val, list):
        raw_ill_str = " / ".join(str(x).strip() for x in raw_ill_val if str(x).strip())
    else:
        raw_ill_str = str(raw_ill_val).strip()
    author_str, illustrator_str, _ = split_commercial_author_illustrator(raw_author_str, raw_ill_str)

    photo = str(f.get("product_photo_url") or "").strip()
    if photo and not photo.startswith("http"):
        photo = IMG_BASE + photo

    restricted_val = str(f.get("restricted") or "").strip().lower()
    is_restricted = restricted_val in ("yes", "true", "1")
    eslite_cats = f.get("categories") or []
    genre_tags = extract_genre_tags(eslite_categories=eslite_cats, is_restricted=is_restricted)
    return {
        "title": str(f.get("name") or "").strip(),
        "author": author_str,
        "illustrator": illustrator_str,
        "publisher": _clean_publisher(f.get("manufacturer")),
        "publish_date": _format_date(f.get("manufacturer_date") or ""),
        "list_price": f.get("mprice"),
        "sale_price": f.get("final_price"),
        "store": STORE_NAME,
        "url": str(f.get("url") or "").strip(),
        "image_url": photo,
        "category": category_label,
        "is_ebook": bool(f.get("is_ebook")),
        "isbn": str(f.get("isbn") or "").strip(),
        "original_name": str(f.get("original_name") or "").strip(),
        "is_restricted": is_restricted,
        "raw_genre": f"誠品分類:{','.join(str(c) for c in eslite_cats)}" if genre_tags else "",
        "genre_tags": genre_tags,
        "note": "",
    }


def fetch_new_books(
    categories: List[str] | None = None,
    limit_per_category: int = 60,
    config: Dict[str, Any] | None = None,
) -> Dict[str, Any]:
    """抓取誠品線上漫畫／輕小說最新上架與預購新書（依商品內建分類 ID 精準分流）。"""
    wanted_cats = set(categories or ["輕小說", "漫畫"])
    cfg = config or {}
    publishers = cfg.get("eslite_publishers") or DEFAULT_PUBLISHERS
    per_pub = max(18, int((limit_per_category * 2) / max(len(publishers), 1)) + 8)

    session = requests.Session()
    session.headers.update(HEADERS)

    buckets: Dict[str, List[Dict[str, Any]]] = {"輕小說": [], "漫畫": []}
    seen_ids = set()
    warnings: List[str] = []

    # 除了各出版社外，額外用「輕小說」關鍵字補強輕小說新書涵蓋率
    query_terms = list(publishers)
    if "輕小說" in wanted_cats and "輕小說" not in query_terms:
        query_terms.append("輕小說")

    for pub in query_terms:
        params = {
            "q": pub,
            "final_price": "0,",
            "sort": "manufacturer_date:desc",
            "size": min(per_pub, 40),
            "start": 0,
        }
        try:
            resp = session.get(API_URL, params=params, timeout=12)
            if resp.status_code != 200 or not resp.text.strip().startswith("{"):
                continue
            data = resp.json()
            hits = (data.get("hits") or {}).get("hit") or []
            for h in hits:
                hid = h.get("id")
                if hid in seen_ids:
                    continue
                f = h.get("fields") or {}
                if f.get("is_ebook"):
                    continue
                f_cats = set(str(c) for c in (f.get("categories") or []))
                # 45 = 中文書^輕小說；137 = 中文書^動漫畫／圖文
                if "45" in f_cats and "輕小說" in wanted_cats:
                    cat_label = "輕小說"
                elif "137" in f_cats and "漫畫" in wanted_cats:
                    cat_label = "漫畫"
                else:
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
    """依書名／關鍵字／ISBN 搜尋誠品線上（先查中文書，查無時自動放寬全分類以支援日文原版書與會場條碼）。"""
    if not query or not query.strip():
        return []
    import re
    cleaned_q = re.sub(r"[\(\)（）\[\]【】〈〉《》「」『』]", " ", query).strip()
    cleaned_q = re.sub(r"\s+", " ", cleaned_q)

    def _query_eslite(with_zh_cat: bool) -> List[Dict[str, Any]]:
        params: Dict[str, Any] = {
            "q": cleaned_q,
            "final_price": "0,",
            "sort": "_score:desc",
            "size": limit,
            "start": 0,
        }
        if with_zh_cat:
            params["categories"] = "3"
        try:
            resp = requests.get(API_URL, params=params, headers=HEADERS, timeout=12)
            if resp.status_code != 200 or not resp.text.strip().startswith("{"):
                return []
            hits = (resp.json().get("hits") or {}).get("hit") or []
            results = []
            for h in hits:
                item = _parse_hit(h, category_label="")
                if item["is_ebook"] or not item["title"]:
                    continue
                results.append(item)
            return results
        except Exception:
            return []

    res = _query_eslite(with_zh_cat=True)
    if not res:
        res = _query_eslite(with_zh_cat=False)
    return res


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
        resp = requests.get(
            API_URL,
            params={"q": q, "final_price": "0,", "size": 5, "start": 0},
            headers=HEADERS,
            timeout=10,
        )
        if resp.status_code != 200 or not resp.text.strip().startswith("{"):
            return ""
        hits = (resp.json().get("hits") or {}).get("hit") or []
        norm_orig = re.sub(r"\s+", "", original_name).lower()
        for h in hits:
            f = h.get("fields") or {}
            photo = str(f.get("product_photo_url") or "").strip()
            if not photo or "restricted" in photo.lower():
                continue
            name_norm = re.sub(r"\s+", "", str(f.get("name") or "") + str(f.get("original_name") or "")).lower()
            if norm_orig[:4] in name_norm:
                return photo if photo.startswith("http") else (IMG_BASE + photo)
    except Exception:
        pass
    return ""
