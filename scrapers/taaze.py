"""
讀冊生活 TAAZE（taaze.tw）外附通用書目查詢模組
------------------------------------------------------------
外附可熱抽換模組（改版免重包 BookTracker.exe），涵蓋新書與絕版二手書目 ISBN／書名反查。
"""

from __future__ import annotations

import re
import urllib.parse
from typing import Any, Dict, List

import requests
import urllib3
from bs4 import BeautifulSoup

from core.normalizer import normalize_isbn

STORE_ID = "taaze"
STORE_NAME = "讀冊生活"
VERSION = "1.0.0"
MODULE_KIND = "catalog"
SUPPORTS_NEW_BOOKS = False
SUPPORTS_SEARCH = True
DESCRIPTION = "讀冊生活 TAAZE（taaze.tw）新書與絕版二手書目 ISBN／關鍵字反查模組。"


def search_book(query: str, config: Dict[str, Any] | None = None, limit: int = 4) -> List[Dict[str, Any]]:
    """依 ISBN 或書名反查讀冊生活。"""
    q = str(query or "").strip()
    if not q:
        return []
    q_digits = normalize_isbn(q)
    is_isbn_query = bool(q_digits) and (q_digits == re.sub(r"[^0-9Xx]", "", q).upper())
    tz_url = "https://www.taaze.tw/rwd_searchResult.html?keyType%5B%5D=0&keyword%5B%5D=" + urllib.parse.quote(
        q_digits if is_isbn_query else q
    )
    hdr = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
    try:
        r = requests.get(tz_url, headers=hdr, timeout=8)
    except requests.exceptions.SSLError:
        urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
        r = requests.get(tz_url, headers=hdr, timeout=8, verify=False)
    if r.status_code != 200:
        raise RuntimeError(f"讀冊生活回傳 HTTP {r.status_code}")

    sp = BeautifulSoup(r.text, "html.parser")
    max_n = max(1, int(limit or 4))
    hits_out: List[Dict[str, Any]] = []

    for blk in sp.select("div.media[data-title_main], div.media[data-TITLE_MAIN]")[:max_n]:
        t_title = str(blk.get("data-title_main") or blk.get("data-TITLE_MAIN") or "").strip()
        if not t_title or "資料搜尋中" in t_title:
            continue
        a = blk.find("a", href=re.compile(r"/products/\d+"))
        href = str(a.get("href") or "") if a else ""
        full_url = href if href.startswith("http") else (f"https://www.taaze.tw{href}" if href else tz_url)
        pub_s = str(blk.get("data-pubnm_main") or blk.get("data-PUBNM_MAIN") or "").strip()
        lp_raw = str(blk.get("data-listprice_28") or "").strip()
        sp_raw = str(blk.get("data-saleprice_28") or "").strip()
        lp_val = int(lp_raw) if lp_raw.isdigit() else None
        sp_val = int(sp_raw) if sp_raw.isdigit() else lp_val
        au_el = blk.select_one(".author")
        au_s = re.sub(r"^作者[：:]\s*", "", au_el.get_text(" ", strip=True)).strip() if au_el else ""
        txt_m = blk.get_text(" ", strip=True)
        m_pd = re.search(r"出版日期[：:]\s*(\d{4}[/-]\d{1,2}[/-]\d{1,2})", txt_m)
        cov_el = blk.find(attrs={"data-bg_url": True})
        cov_u = str(cov_el.get("data-bg_url") or "").strip() if cov_el else ""
        if cov_u.startswith("//"):
            cov_u = "https:" + cov_u
        hits_out.append({
            "title": t_title,
            "author": au_s,
            "publisher": pub_s,
            "publish_date": m_pd.group(1).replace("/", "-") if m_pd else "",
            "list_price": lp_val,
            "sale_price": sp_val,
            "isbn": q_digits if is_isbn_query else "",
            "store": STORE_NAME,
            "url": full_url,
            "image_url": cov_u,
        })

    if not hits_out:
        for blk in sp.select(".bookCaption")[:max_n]:
            a = blk.find("a", href=re.compile(r"/products/\d+"))
            if not a:
                continue
            t_title = a.get_text(" ", strip=True)
            if not t_title or "資料搜尋中" in t_title:
                continue
            href = str(a.get("href") or "")
            full_url = href if href.startswith("http") else f"https://www.taaze.tw{href}"
            hits_out.append({
                "title": t_title,
                "isbn": q_digits if is_isbn_query else "",
                "store": STORE_NAME,
                "url": full_url,
            })
    return hits_out
