"""
國家圖書館台灣 ISBN 書目庫（isbn.ncl.edu.tw）外附通用書目查詢模組
------------------------------------------------------------
外附可熱抽換模組（改版免重包 BookTracker.exe），專供 ISBN／書名反查台灣出版漫畫、輕小說與冷門絕版書。
"""

from __future__ import annotations

import base64
import re
import urllib.parse
from typing import Any, Dict, List

import requests
from bs4 import BeautifulSoup

from core.normalizer import normalize_isbn

STORE_ID = "ncl_isbn"
STORE_NAME = "國圖ISBN庫"
VERSION = "1.0.0"
MODULE_KIND = "catalog"
SUPPORTS_NEW_BOOKS = False
SUPPORTS_SEARCH = True
DESCRIPTION = "國家圖書館全國新書資訊網（isbn.ncl.edu.tw）台灣出版 ISBN／書名權威書目反查模組（涵蓋冷門與絕版書）。"

INIT_URL = "https://isbn.ncl.edu.tw/NEW_ISBNNet/H30_SearchBooks.php?&Pfuncid=281&Pact=init4Simple"
POST_URL = "https://isbn.ncl.edu.tw/NEW_ISBNNet/H30_SearchBooks.php?&Pact=DisplayAll4Simple"
HOME_URL = "https://isbn.ncl.edu.tw/NEW_ISBNNet/"


def search_book(query: str, config: Dict[str, Any] | None = None, limit: int = 4) -> List[Dict[str, Any]]:
    """依 ISBN 或書名查詢國家圖書館台灣 ISBN 書目庫。"""
    q = str(query or "").strip()
    if not q:
        return []
    q_digits = normalize_isbn(q)
    is_isbn_query = bool(q_digits) and (q_digits == re.sub(r"[^0-9Xx]", "", q).upper())

    sess = requests.Session()
    hdr = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) BookTracker/5.1"}
    r1 = sess.get(INIT_URL, headers=hdr, timeout=9)
    if r1.status_code != 200:
        raise RuntimeError(f"國圖初始化頁回傳 HTTP {r1.status_code}")
    sp1 = BeautifulSoup(r1.text, "html.parser")
    tok_el = sp1.find("input", {"name": "csrftoken"})
    tok = str(tok_el.get("value") or "") if tok_el else ""
    qs_str = urllib.parse.urlencode({
        "FO_SearchField0": "ISBN" if is_isbn_query else "Title",
        "FO_SearchValue0": q_digits if is_isbn_query else q,
        "FB_clicked": "FB_開始查詢",
        "FB_pageSID": "Simple",
        "csrftoken": tok,
        "FO_Match": "2",
        "FB_Search": " 開始查詢 ",
        "FO_每頁筆數": "10",
        "FO_目前頁數": "1",
        "FB_ListOri": "",
    })
    b64 = base64.b64encode(qs_str.encode("utf-8")).decode("ascii")
    r2 = sess.post(POST_URL, data={"_b64": b64}, headers=hdr, timeout=9)
    if r2.status_code != 200:
        raise RuntimeError(f"國圖查詢結果回傳 HTTP {r2.status_code}")
    sp2 = BeautifulSoup(r2.text, "html.parser")
    rb = sp2.find(id="ResultBox")
    if not rb:
        return []

    hits_out: List[Dict[str, Any]] = []
    for tr in rb.find_all("tr"):
        tds = tr.find_all("td")
        if len(tds) < 6:
            continue
        idx_t = tds[0].get_text(strip=True)
        if not idx_t.isdigit():
            continue
        n_title = tds[2].get_text(" ", strip=True)
        if not n_title:
            continue
        n_author = tds[3].get_text(" ", strip=True)
        n_pub = tds[4].get_text(" ", strip=True)
        n_date = tds[5].get_text(" ", strip=True)
        m_roc = re.match(r"^(\d{2,3})/(\d{1,2})", n_date)
        if m_roc:
            n_date = f"{int(m_roc.group(1)) + 1911}-{int(m_roc.group(2)):02d}-01"
        hits_out.append({
            "title": n_title,
            "author": n_author,
            "publisher": n_pub,
            "publish_date": n_date,
            "isbn": q_digits if is_isbn_query else "",
            "store": STORE_NAME,
            "url": HOME_URL,
        })
        if len(hits_out) >= max(1, int(limit or 4)):
            break
    return hits_out
