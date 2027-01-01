"""
日本官方 openBD 書目庫（api.openbd.jp）外附通用書目查詢模組
------------------------------------------------------------
外附可熱抽換模組（改版免重包 BookTracker.exe），支援 9784 / 9794 開頭日文原版漫畫與輕小說 ISBN 權威書目與封面查詢。
"""

from __future__ import annotations

import re
from typing import Any, Dict, List

import requests

from core.normalizer import normalize_isbn

STORE_ID = "openbd"
STORE_NAME = "openBD(日本)"
VERSION = "1.0.0"
MODULE_KIND = "catalog"
SUPPORTS_NEW_BOOKS = False
SUPPORTS_SEARCH = True
DESCRIPTION = "日本官方 openBD 開放書目 API（api.openbd.jp），專查日文原版漫畫與輕小說 ISBN 與官方封面。"

API_URL = "https://api.openbd.jp/v1/get"


def search_book(query: str, config: Dict[str, Any] | None = None, limit: int = 4) -> List[Dict[str, Any]]:
    """查詢日本官方 openBD 書目 API（僅對 9784 / 9794 / ISBN-10 4 開頭日文 ISBN 發起查詢）。"""
    norm = normalize_isbn(str(query or ""))
    if not norm or not (norm.startswith("9784") or norm.startswith("9794") or (len(norm) == 10 and norm.startswith("4"))):
        return []
    resp = requests.get(API_URL, params={"isbn": norm}, timeout=6)
    if resp.status_code != 200:
        raise RuntimeError(f"openBD API 回傳 HTTP {resp.status_code}")
    arr = resp.json()
    if not isinstance(arr, list) or not arr or not arr[0]:
        return []

    out: List[Dict[str, Any]] = []
    for entry in arr[: max(1, int(limit or 4))]:
        if not isinstance(entry, dict):
            continue
        sm = entry.get("summary") or {}
        title = str(sm.get("title") or "").strip()
        vol = str(sm.get("volume") or "").strip()
        if vol and vol not in title:
            title = f"{title} {vol}".strip()
        if not title:
            continue
        pub_date = str(sm.get("pubdate") or "").strip()
        if len(pub_date) == 8 and pub_date.isdigit():
            pub_date = f"{pub_date[:4]}-{pub_date[4:6]}-{pub_date[6:8]}"
        elif len(pub_date) == 6 and pub_date.isdigit():
            pub_date = f"{pub_date[:4]}-{pub_date[4:6]}-01"
        author = str(sm.get("author") or "").strip()
        author = re.sub(r"／(?:著|作|画|イラスト|原作)", "", author).strip()
        price_val = None
        try:
            supply = (((entry.get("onix") or {}).get("ProductSupply") or {}).get("SupplyDetail") or {})
            prices = supply.get("Price") or []
            if prices and isinstance(prices[0], dict):
                price_val = prices[0].get("PriceAmount")
        except Exception:
            pass
        out.append({
            "title": title,
            "author": author,
            "publisher": str(sm.get("publisher") or "").strip(),
            "publish_date": pub_date,
            "list_price": price_val,
            "sale_price": price_val,
            "isbn": norm,
            "store": STORE_NAME,
            "url": f"https://www.hanmoto.com/bd/isbn/{norm}",
            "image_url": str(sm.get("cover") or "").strip(),
        })
    return out
