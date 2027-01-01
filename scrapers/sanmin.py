"""
三民網路書店（sanmin.com.tw）外附通用書目查詢模組
------------------------------------------------------------
外附可熱抽換模組（改版免重包 BookTracker.exe），專供 ISBN／書名跨站反查書目與價格。
"""

from __future__ import annotations

import re
import urllib.parse
from typing import Any, Dict, List

import requests
from bs4 import BeautifulSoup

from core.normalizer import normalize_isbn

STORE_ID = "sanmin"
STORE_NAME = "三民網路書店"
VERSION = "1.0.0"
MODULE_KIND = "catalog"
SUPPORTS_NEW_BOOKS = False
SUPPORTS_SEARCH = True
DESCRIPTION = "三民網路書店（sanmin.com.tw）ISBN 與書名關鍵字跨站書目反查模組。"


def search_book(query: str, config: Dict[str, Any] | None = None, limit: int = 4) -> List[Dict[str, Any]]:
    """依 ISBN 或關鍵字反查三民網路書店。"""
    q = str(query or "").strip()
    if not q:
        return []
    q_digits = normalize_isbn(q)
    is_isbn_query = bool(q_digits) and (q_digits == re.sub(r"[^0-9Xx]", "", q).upper())
    sm_url = (
        f"https://www.sanmin.com.tw/search/index/?ct=ISBN&qu={urllib.parse.quote(q_digits)}"
        if is_isbn_query
        else f"https://www.sanmin.com.tw/search/index/?ct=K&qu={urllib.parse.quote(q)}"
    )
    r = requests.get(sm_url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}, timeout=8)
    if r.status_code != 200:
        raise RuntimeError(f"三民網路書店回傳 HTTP {r.status_code}")

    sp = BeautifulSoup(r.text, "html.parser")
    hits_out: List[Dict[str, Any]] = []
    for info_div in sp.select("div.Info")[: max(1, int(limit or 4))]:
        t_a = info_div.select_one("div.Title a[href*='/product/index/']") or info_div.select_one("div.Title a")
        if not t_a:
            continue
        h3 = t_a.find("h3")
        s_title = (h3.get_text(" ", strip=True) if h3 else t_a.get_text(" ", strip=True)).strip()
        s_title = re.sub(r"^\d+\.\s*", "", s_title).strip()
        if not s_title:
            continue
        href = str(t_a.get("href") or "")
        full_url = href if href.startswith("http") else f"https://www.sanmin.com.tw{href}"
        pd_el = info_div.select_one("span.PublishDate")
        pd_txt = pd_el.get_text(" ", strip=True) if pd_el else ""
        m_pd = re.search(r"(\d{4}[/-]\d{1,2}[/-]\d{1,2})", pd_txt)
        au_el = info_div.select_one("span.Author")
        s_au = re.sub(r"^作者[：:]\s*", "", au_el.get_text(" ", strip=True)).strip() if au_el else ""
        pub_el = info_div.select_one("span.Publisher")
        s_pub = re.sub(r"^出版社[：:]\s*", "", pub_el.get_text(" ", strip=True)).strip() if pub_el else ""
        parent_txt = info_div.parent.get_text(" ", strip=True) if info_div.parent else info_div.get_text(" ", strip=True)
        m_sp = re.search(r"優惠價[^\d]{0,12}(\d{2,5})\s*元", parent_txt)
        m_lp = re.search(r"定價[^\d]{0,12}(\d{2,5})\s*元", parent_txt)
        lp = int(m_lp.group(1)) if m_lp else None
        sp_val = int(m_sp.group(1)) if m_sp else lp
        hits_out.append({
            "title": s_title,
            "author": s_au,
            "publisher": s_pub,
            "publish_date": m_pd.group(1).replace("/", "-") if m_pd else "",
            "list_price": lp,
            "sale_price": sp_val,
            "isbn": q_digits if is_isbn_query else "",
            "store": STORE_NAME,
            "url": full_url,
        })
    return hits_out
