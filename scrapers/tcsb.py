"""
墊腳石網路書店（tcsb.com.tw）外附爬蟲模組（v1.0.0）
------------------------------------------------------------
- 直接呼叫墊腳石站內商品 JSON API（/api/products）抓取「漫畫」（category_id=18）與
  「輕小說」（category_id=19）最新上架清單（預設即依最新上架排序）。
- 搭配 6 執行緒並發 ＋ 本機詳情快取（data/tcsb_detail_cache.json），自動進入 SSR 商品頁
  擷取「銷售重點」區塊中的真實作者、出版社、出版日期與 13 碼 ISBN，作為輔助新書資料來源。
- 網站改版時只需修改本檔案並於設定頁「重新載入外部模組」，免重新打包 BookTracker.exe。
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

STORE_ID = "tcsb"
STORE_NAME = "墊腳石"
VERSION = "1.2.0"
MODULE_KIND = "bookstore"
SUPPORTS_NEW_BOOKS = True
SUPPORTS_SEARCH = True
DESCRIPTION = "抓取墊腳石網路書店漫畫與輕小說最新上架新書（站內商品 API ＋ 6 執行緒快取補齊作者、出版社、出版日與 ISBN/471條碼）。"

BASE_URL = "https://www.tcsb.com.tw"
API_URL = f"{BASE_URL}/api/products"

# 墊腳石「漫畫」與「輕小說」主分類 API ID（實測預設排序即為「最新的先」）
CATEGORY_IDS: Dict[str, int] = {
    "漫畫": 18,
    "輕小說": 19,
}

HTML_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "zh-TW,zh;q=0.9,en-US;q=0.8,en;q=0.7",
}

API_HEADERS = {
    "User-Agent": HTML_HEADERS["User-Agent"],
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": HTML_HEADERS["Accept-Language"],
    "X-Requested-With": "XMLHttpRequest",
    "Referer": f"{BASE_URL}/",
}


def _get_cache_path() -> Path:
    from core.paths import get_cache_dir
    return get_cache_dir("scrapers") / "tcsb_detail_cache.json"


def _load_detail_cache() -> Dict[str, Dict[str, Any]]:
    from core.paths import get_data_dir
    for p in (_get_cache_path(), get_data_dir() / "tcsb_detail_cache.json"):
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
        if len(cache) > 3000:
            keys = list(cache.keys())[-3000:]
            cache = {k: cache[k] for k in keys}
        _get_cache_path().write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


def _normalize_date(raw: str) -> str:
    if not raw:
        return ""
    m = re.search(r"(20\d{2}|19\d{2})\s*[-/／年.]\s*(\d{1,2})\s*[-/／月.]\s*(\d{1,2})", str(raw))
    if m:
        return f"{int(m.group(1)):04d}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    return ""


def _normalize_isbn(raw: str) -> str:
    """正規化 13 碼 ISBN（978/979）、台灣特裝版 13 碼 EAN 條碼（471）或 10 碼 ISBN。"""
    cleaned = re.sub(r"[^0-9Xx]", "", str(raw or "")).upper()
    if len(cleaned) == 13 and cleaned.startswith(("978", "979", "471")) and cleaned.isdigit():
        return cleaned
    if len(cleaned) == 10:
        return cleaned
    return ""


def _extract_isbn_from_text(text: str) -> str:
    """從文字或網址中擷取 978/979 ISBN-13、471 特裝版 13 碼條碼或 ISBN-10。"""
    if not text:
        return ""
    # 1. 優先比對具明確標籤之 ISBN / 條碼欄位
    m_labeled = re.search(
        r"(?:ISBN(?:\s*[-/]?\s*(?:13|10|ISSN))?|國際條碼|商品條碼|條碼|EAN(?:\s*[-/]?\s*13)?|貨號)\s*[:：／/]?\s*([0-9Xx][0-9Xx\-\s]{8,18}[0-9Xx])",
        text,
        re.IGNORECASE,
    )
    if m_labeled:
        cand = _normalize_isbn(m_labeled.group(1))
        if cand:
            return cand
    # 2. 次優先：獨立出現之 13 碼 978/979 或 471 條碼（支援帶連字號）
    for m_raw in re.finditer(r"(?<!\d)((?:97[89]|471)(?:[\-\s]?\d){10})(?!\d)", text):
        cand = _normalize_isbn(m_raw.group(1))
        if cand:
            return cand
    return ""


def _clean_tcsb_publisher(raw: str) -> str:
    """清理墊腳石出版社尾端內部倉別代碼（例如：台灣角川書店C -> 台灣角川書店）。"""
    s = re.sub(r"\s+", " ", str(raw or "")).strip()
    if not s:
        return ""
    # 去除中文字後方緊接的單一英文字母倉別碼（例：台灣角川書店C、尖端出版A）
    s = re.sub(r"(?<=[\u4e00-\u9fff])[A-Za-z]$", "", s).strip()
    return s


def _clean_tcsb_title(raw: str) -> tuple[str, bool]:
    """清理墊腳石前綴【預購】字樣以利跨店書名去重，並回傳是否為預購商品。"""
    s = re.sub(r"\s+", " ", str(raw or "")).strip()
    is_preorder = bool(re.match(r"^[【\[]\s*預購\s*[】\]]", s))
    s = re.sub(r"^[【\[]\s*預購\s*[】\]]\s*", "", s).strip()
    return s, is_preorder


def _to_int_price(val: Any) -> int | None:
    if val in (None, ""):
        return None
    try:
        n = int(round(float(str(val).replace("NT$", "").replace(",", "").strip())))
        return n if n > 0 else None
    except Exception:
        return None


def parse_api_item(raw: Dict[str, Any], category_label: str = "") -> Dict[str, Any] | None:
    """將墊腳石 /api/products 回傳的單筆商品 JSON 轉為標準書目字典。"""
    if not isinstance(raw, dict):
        return None
    raw_name = str(raw.get("name") or "").strip()
    title, is_preorder = _clean_tcsb_title(raw_name)
    if not title or len(title) < 2:
        return None

    url_key = str(raw.get("url_key") or "").strip().lstrip("/")
    sku = str(raw.get("sku") or "").strip()
    slug = url_key or sku
    if not slug:
        return None
    url = f"{BASE_URL}/product/{slug}"

    prices = raw.get("prices") or {}
    reg_p = (prices.get("regular") or {}).get("price") if isinstance(prices, dict) else None
    fin_p = (prices.get("final") or {}).get("price") if isinstance(prices, dict) else None
    list_price = _to_int_price(reg_p)
    sale_price = _to_int_price(fin_p)
    if list_price is None and sale_price is not None:
        list_price = sale_price
    if sale_price is None and list_price is not None:
        sale_price = list_price

    base_img = raw.get("base_image") or {}
    image_url = ""
    if isinstance(base_img, dict):
        for k in ("large_image_url", "medium_image_url", "original_image_url", "small_image_url"):
            u = str(base_img.get(k) or "").strip()
            if u and "adult-mask" not in u.lower():
                image_url = u
                break

    isbn = ""
    for raw_code in (raw.get("isbn"), raw.get("ean"), raw.get("barcode"), raw.get("gtin13"), sku, url_key):
        cand = _normalize_isbn(str(raw_code or "")) or _extract_isbn_from_text(str(raw_code or ""))
        if cand:
            isbn = cand
            break
    is_ebook = "電子書" in title
    note = "預購" if is_preorder else ""

    return {
        "title": title,
        "author": "",
        "publisher": "",
        "publish_date": "",
        "list_price": list_price,
        "sale_price": sale_price,
        "store": STORE_NAME,
        "url": url,
        "image_url": image_url,
        "category": category_label,
        "isbn": isbn,
        "is_ebook": is_ebook,
        "note": note,
    }


def parse_detail_html(html: str) -> Dict[str, Any]:
    """解析墊腳石 SSR 商品詳情頁 HTML，抽出作者、出版社、出版日期、ISBN、封面大圖與分類標籤。"""
    detail: Dict[str, Any] = {
        "isbn": "",
        "publisher": "",
        "publish_date": "",
        "author": "",
        "image_url": "",
        "raw_genre": "",
        "genre_tags": [],
    }
    if not html:
        return detail

    soup = BeautifulSoup(html, "lxml")

    # 1. JSON-LD (Schema.org Product)
    for sc in soup.select('script[type="application/ld+json"]'):
        raw_json = (sc.string or "").strip()
        if not raw_json:
            continue
        try:
            obj = json.loads(raw_json)
            if isinstance(obj, list):
                obj = next((x for x in obj if isinstance(x, dict) and x.get("@type") == "Product"), {})
            if not isinstance(obj, dict):
                continue
            for k_code in ("isbn", "gtin13", "gtin", "gtin14", "mpn", "sku"):
                sku_isbn = _normalize_isbn(str(obj.get(k_code) or ""))
                if sku_isbn and not detail["isbn"]:
                    detail["isbn"] = sku_isbn
                    break
            im = obj.get("image")
            if isinstance(im, list) and im:
                im = im[0]
            im_s = str(im or "").strip()
            if im_s and "adult-mask" not in im_s.lower() and not detail["image_url"]:
                detail["image_url"] = im_s
        except Exception:
            continue

    # 2. 優先鎖定「銷售重點」詳情區塊：
    # 墊腳石採 Bagisto Vue x-template，在原始 SSR HTML 中位於 <script type="text/x-template"> 內，
    # 以 JSON 字串形式置於緊接「銷售重點</div>」之後的 <div ... v-html='"..."'> 屬性中；
    # 同時相容瀏覽器已渲染後的 DOM 內文。
    spec_text = ""
    m_vh = re.search(
        r"銷售重點\s*</div>\s*<div[^>]*\bv-html=(?:'(\"(?:\\.|[^\"])*\")'|\"('(?:\\.|[^'])*')\")",
        html,
        re.DOTALL,
    )
    if m_vh:
        raw_json_str = m_vh.group(1) or m_vh.group(2) or ""
        try:
            decoded = json.loads(raw_json_str)
            if isinstance(decoded, str) and decoded.strip():
                spec_text = BeautifulSoup(decoded, "lxml").get_text("\n", strip=False)
        except Exception:
            pass
    if not spec_text:
        for box in soup.select("div.text-sm.leading-6.text-black"):
            inner_t = box.get_text("\n", strip=True)
            if any(k in inner_t for k in ("出版社", "出版日期", "作者", "ISBN", "條碼", "EAN")):
                spec_text = inner_t
                break
    page_text = soup.get_text("\n", strip=True)
    full_text = spec_text or page_text

    m_au = re.search(r"作者\s*[:：]\s*([^\n\r]{1,60})", full_text)
    if m_au:
        detail["author"] = re.sub(r"\s+", " ", m_au.group(1)).strip()
    m_il = re.search(r"(?:繪者|繪師|插畫|插畫家|作畫)\s*[:：]\s*([^\n\r]{1,60})", full_text)
    if m_il:
        detail["illustrator"] = re.sub(r"\s+", " ", m_il.group(1)).strip()
    if detail.get("author") and not detail.get("illustrator"):
        from core.doujin import split_commercial_author_illustrator
        a_s, i_s, did = split_commercial_author_illustrator(detail["author"])
        if did:
            detail["author"], detail["illustrator"] = a_s, i_s

    m_pub = re.search(r"出版社\s*[:：]\s*([^\n\r]{1,40})", full_text)
    if m_pub:
        detail["publisher"] = _clean_tcsb_publisher(m_pub.group(1))

    m_date = re.search(r"出版日期?\s*[:：]\s*(\d{4}\s*[-/／年.]\s*\d{1,2}\s*[-/／月.]\s*\d{1,2})", full_text)
    if m_date:
        detail["publish_date"] = _normalize_date(m_date.group(1))

    if not detail["isbn"]:
        for src_blob in (spec_text, page_text, html):
            cand_isbn = _extract_isbn_from_text(src_blob)
            if cand_isbn:
                detail["isbn"] = cand_isbn
                break
    detail["isbn_checked_v"] = 2

    m_ser = re.search(r"系列\s*[:：]\s*([^\n\r]{1,40})", full_text)
    if m_ser:
        raw_g = m_ser.group(1).strip()
        detail["raw_genre"] = raw_g
        detail["genre_tags"] = extract_genre_tags(raw_genre_path=raw_g)

    if not detail["image_url"]:
        img = soup.select_one('main img[src*="/media/product/"]')
        if img and img.get("src") and "adult-mask" not in str(img.get("src")).lower():
            detail["image_url"] = urljoin(BASE_URL, str(img.get("src")).strip())

    return detail


def _fetch_product_detail(url: str) -> Dict[str, Any]:
    try:
        resp = requests.get(url, headers=HTML_HEADERS, timeout=10)
        if resp.status_code != 200:
            return {}
        return parse_detail_html(resp.text)
    except Exception:
        return {}


def fetch_product_by_url(url: str) -> Dict[str, Any]:
    """給主程式補齊引擎呼叫：依既有墊腳石商品網址直讀詳情頁（含本機快取）。"""
    if not url or "tcsb.com.tw" not in url.lower():
        return {}
    clean_u = url.split("?")[0]
    cache = _load_detail_cache()
    cached = cache.get(clean_u)
    if cached and cached.get("publisher") and cached.get("publish_date"):
        return dict(cached)
    detail = _fetch_product_detail(clean_u)
    if detail.get("isbn") or detail.get("publisher") or detail.get("publish_date") or detail.get("author"):
        cache[clean_u] = detail
        _save_detail_cache(cache)
    return detail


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
    if detail.get("raw_genre") and not item.get("raw_genre"):
        item["raw_genre"] = detail["raw_genre"]
    if detail.get("genre_tags"):
        merged_tags = list(item.get("genre_tags") or [])
        for gt in detail["genre_tags"]:
            if gt and gt not in merged_tags:
                merged_tags.append(gt)
        item["genre_tags"] = merged_tags
    if detail.get("image_url") and (not item.get("image_url") or "adult-mask" in str(item.get("image_url")).lower()):
        item["image_url"] = detail["image_url"]


def _enrich_with_details(items: List[Dict[str, Any]], max_workers: int = 6) -> None:
    cache = _load_detail_cache()
    need_fetch: List[Dict[str, Any]] = []

    for it in items:
        url = it.get("url") or ""
        if not url:
            continue
        cached = cache.get(url)
        has_core = bool(cached and (cached.get("publisher") or cached.get("author") or cached.get("publish_date")))
        isbn_ready = bool(cached and (cached.get("isbn") or int(cached.get("isbn_checked_v") or 0) >= 2))
        if has_core and isbn_ready:
            _merge_detail(it, cached)
        else:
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
                if detail.get("isbn") or detail.get("publisher") or detail.get("publish_date") or detail.get("author"):
                    cache[it["url"]] = detail
                    updated_cache = True
                    _merge_detail(it, detail)
            except Exception:
                continue

    if updated_cache:
        _save_detail_cache(cache)


def fetch_new_books(
    categories: List[str] | None = None,
    limit_per_category: int = 36,
    config: Dict[str, Any] | None = None,
) -> Dict[str, Any]:
    """抓取墊腳石漫畫／輕小說最新上架商品清單，並以快取多執行緒補齊詳情頁書目資訊。"""
    cats = categories or ["輕小說", "漫畫"]
    # 單分類預設抓取上限保守控管在 36 筆以兼顧詳情頁補齊速度（可由 limit_per_category 調整，最高 72）
    eff_limit = max(1, min(int(limit_per_category or 36), 72))
    api_page_size = 36 if eff_limit <= 36 else 72

    session = requests.Session()
    session.headers.update(API_HEADERS)

    collected: List[Dict[str, Any]] = []
    seen_urls = set()
    warnings: List[str] = []

    for cat_name in cats:
        cat_id = CATEGORY_IDS.get(cat_name)
        if not cat_id:
            continue
        try:
            params = {
                "category_id": cat_id,
                "price": "1,100000000",
                "channel_id": 1,
                "status": 1,
                "visible_individually": 1,
                "limit": api_page_size,
                "page": 1,
            }
            resp = session.get(API_URL, params=params, timeout=15)
            if resp.status_code != 200:
                warnings.append(f"{cat_name} API 回傳 HTTP {resp.status_code}")
                continue
            payload = resp.json()
            rows = payload.get("data") if isinstance(payload, dict) else []
            if not isinstance(rows, list):
                continue
            count = 0
            for raw in rows:
                item = parse_api_item(raw, category_label=cat_name)
                if not item or item["is_ebook"]:
                    continue
                if item["url"] in seen_urls:
                    continue
                seen_urls.add(item["url"])
                collected.append(item)
                count += 1
                if count >= eff_limit:
                    break
        except Exception as exc:
            warnings.append(f"抓取墊腳石 {cat_name} 失敗：{exc}")

    # 多執行緒＋本機快取進入詳情頁補齊作者、出版社、出版日與 ISBN
    _enrich_with_details(collected, max_workers=6)

    return {
        "books": collected,
        "warning": "；".join(warnings) if warnings else "",
    }


def search_book(query: str, config: Dict[str, Any] | None = None, limit: int = 8) -> List[Dict[str, Any]]:
    """依書名／關鍵字／ISBN 搜尋墊腳石商品 API，並替前幾筆補齊詳情頁書目。"""
    if not query or not query.strip():
        return []
    cleaned_q = re.sub(r"[\(\)（）\[\]【】〈〉《》「」『』]", " ", query).strip()
    cleaned_q = re.sub(r"\s+", " ", cleaned_q)
    try:
        resp = requests.get(
            API_URL,
            params={
                "query": cleaned_q,
                "channel_id": 1,
                "status": 1,
                "visible_individually": 1,
                # 墊腳石商品 API 僅接受 36 或 72 分頁值，傳其他值會回 HTTP 422
                "limit": 36,
                "page": 1,
            },
            headers=API_HEADERS,
            timeout=12,
        )
        if resp.status_code != 200:
            return []
        payload = resp.json()
        rows = payload.get("data") if isinstance(payload, dict) else []
        results: List[Dict[str, Any]] = []
        for raw in (rows or []):
            item = parse_api_item(raw, category_label="")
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
