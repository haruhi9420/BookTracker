"""
尖端出版官網外掛爬蟲模組（scrapers/spp_official.py）
============================================================
透過 91APP 公開 JSON API 搶先抓取尖端網路書店：
- 即將上市／最新出版、預購／獨家商品
- 漫畫各館（少年／青年／少女／BL／紳士）與輕小說各館（浮文字／書盒子／BL小說）
自帶精準上市日期（SellingStartDateTime）、定價、優惠價、高清封面與官方分類標籤，
零 HTML 解析、毫秒級回應！網站若改版時直接編輯本檔，無須重新打包 BookTracker.exe！
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import re
from typing import Any, Dict, List, Optional, Tuple

import requests

STORE_ID = "spp_official"
STORE_NAME = "尖端官網"
VERSION = "1.0.0"
DESCRIPTION = "尖端官方 91APP 輕小說・漫畫・預購與即將上市（含精準發售日與官方分類）"
SUPPORTS_SEARCH = False
SUPPORTS_HTML_IMPORT = False

SHOP_ID = 41817
BASE_URL = "https://www.spp.com.tw"
API_TEMPLATE = (
    "https://www.spp.com.tw/webapi/shopCategory/GetSalePageList/"
    f"{SHOP_ID}/{{cid}}?order=Newest&startIndex=0&maxCount={{count}}&isCuratorable=true"
)
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "zh-TW,zh;q=0.9",
    "Referer": f"{BASE_URL}/v2/official/SalePageCategory/0",
}

_TZ_TW = timezone(timedelta(hours=8))

# 非輕小說／漫畫商品關鍵字（過濾「即將上市」與「預購專區」中的童書／生活書／寫真／純周邊）
_NON_BOOK_WORDS = (
    "Roblox", "ROBLOX", "Minecraft", "繪本", "圖畫書", "寫真", "年曆", "月曆",
    "桌曆", "抱枕", "掛軸", "壓克力", "胸章", "立牌", "滑鼠墊", "帆布袋", "資料夾",
    "簽名資格", "塔羅", "占卜", "食譜", "小企鵝波波", "親子教養", "兒童故事",
    "旅遊", "飲食", "瘦身", "理財", "心理學", "益智遊戲",
)

# (category_id, book_category, official_genre_tags, raw_genre_label)
# 先抓具明確官方分類的子館，再抓總館，確保 BL / 少女 / 紳士(18禁) 標籤精準不漏！
_NOVEL_CIDS: List[Tuple[int, str, List[str], str]] = [
    (531313, "輕小說", ["BL／耽美"], "尖端:BL小說"),
    (531311, "輕小說", [], "尖端:浮文字"),
    (531312, "輕小說", [], "尖端:書盒子"),
    (531286, "輕小說", [], "尖端:輕小說"),
]

_COMIC_CIDS: List[Tuple[int, str, List[str], str]] = [
    (531307, "漫畫", ["BL／耽美"], "尖端:BL漫畫"),
    (531305, "漫畫", ["女性向／少女"], "尖端:少女漫畫"),
    (531308, "漫畫", ["18禁／限制級"], "尖端:紳士漫畫"),
    (531304, "漫畫", [], "尖端:少年漫畫"),
    (531306, "漫畫", [], "尖端:青年漫畫"),
    (531283, "漫畫", [], "尖端:漫畫"),
]

_SPECIAL_CIDS: List[Tuple[int, str, List[str], str]] = [
    (537597, "", [], "尖端:預購/獨家商品"),
]


def _parse_dotnet_date(raw: Any) -> str:
    """解析 91APP /Date(1798473600000+0800)/ 為台灣時區 YYYY-MM-DD。"""
    m = re.search(r"/Date\((-?\d+)", str(raw or ""))
    if not m:
        return ""
    try:
        ms = int(m.group(1))
        if ms <= 0:
            return ""
        dt = datetime.fromtimestamp(ms / 1000.0, tz=_TZ_TW)
        if dt.year < 2010 or dt.year > 2035:
            return ""
        return dt.strftime("%Y-%m-%d")
    except Exception:
        return ""


def _fix_pic_url(raw: str) -> str:
    u = str(raw or "").strip()
    if u.startswith("//"):
        return "https:" + u
    return u


def _infer_special_category(title: str) -> str:
    if any(k in title for k in ("輕小說", "小說", "浮文字", "文庫")):
        return "輕小說"
    return "漫畫"


def _fetch_cid(cid: int, count: int) -> List[Dict[str, Any]]:
    url = API_TEMPLATE.format(cid=cid, count=count)
    r = requests.get(url, headers=HEADERS, timeout=12)
    r.raise_for_status()
    data = r.json()
    inner = data.get("Data") if isinstance(data, dict) else {}
    return inner.get("SalePageList") or []


def fetch_new_books(
    categories: List[str],
    limit_per_category: int = 40,
    config: Optional[Dict[str, Any]] = None,
    limit: Optional[int] = None,
) -> List[Dict[str, Any]]:
    eff_limit = limit if limit is not None else limit_per_category
    per_cat = max(12, min(eff_limit, 50))
    plan: List[Tuple[int, str, List[str], str, int]] = []
    if not categories or "輕小說" in categories:
        for cid, cat, tags, label in _NOVEL_CIDS:
            cnt = per_cat if cid == 531286 else min(20, per_cat)
            plan.append((cid, cat, tags, label, cnt))
    if not categories or "漫畫" in categories:
        for cid, cat, tags, label in _COMIC_CIDS:
            cnt = per_cat if cid == 531283 else min(20, per_cat)
            plan.append((cid, cat, tags, label, cnt))
    for cid, cat, tags, label in _SPECIAL_CIDS:
        plan.append((cid, cat, tags, label, 20))

    by_id: Dict[int, Dict[str, Any]] = {}
    order_ids: List[int] = []

    for cid, book_cat, base_tags, raw_label, cnt in plan:
        try:
            items = _fetch_cid(cid, cnt)
        except Exception:
            continue
        for it in items:
            sp_id = it.get("Id")
            title = str(it.get("Title") or "").strip()
            if not sp_id or not title:
                continue
            if any(bad in title for bad in _NON_BOOK_WORDS):
                continue

            cat = book_cat or _infer_special_category(title)
            if categories and cat not in categories:
                continue

            tags = list(base_tags)
            is_restr = bool(it.get("IsRestricted"))
            if is_restr and "18禁／限制級" not in tags:
                tags.append("18禁／限制級")

            if sp_id in by_id:
                # 合併子館官方分類標籤（不遺漏 BL／少女／18禁）
                existing = by_id[sp_id]
                if tags:
                    existing["genre_tags"] = sorted(set((existing.get("genre_tags") or []) + tags))
                    if is_restr:
                        existing["is_restricted"] = True
                continue

            pub_date = _parse_dotnet_date(it.get("SellingStartDateTime")) or _parse_dotnet_date(
                it.get("ListingStartDateTime")
            )
            sug = it.get("SuggestPrice")
            prc = it.get("Price")
            list_price = int(round(float(sug))) if sug and float(sug) > 0 else (int(round(float(prc))) if prc else None)
            sale_price = int(round(float(prc))) if prc and float(prc) > 0 else list_price
            if list_price and sale_price and sale_price > list_price:
                list_price, sale_price = sale_price, list_price

            pic = _fix_pic_url(it.get("PicUrl") or "")
            rec: Dict[str, Any] = {
                "title": title,
                "author": "",
                "publisher": "尖端",
                "category": cat,
                "publish_date": pub_date,
                "list_price": list_price,
                "sale_price": sale_price,
                "store": STORE_NAME,
                "url": f"{BASE_URL}/SalePage/Index/{sp_id}",
                "image_url": pic,
                "isbn": "",
                "raw_genre": raw_label,
                "genre_tags": sorted(set(tags)),
            }
            if is_restr:
                rec["is_restricted"] = True
            by_id[sp_id] = rec
            order_ids.append(sp_id)

    return [by_id[i] for i in order_ids]
