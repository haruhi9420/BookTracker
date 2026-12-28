"""書籍身分識別、來源指紋萃取與實體＋電子雙版本防重規則。"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Tuple

from core.normalizer import normalize_isbn, parse_book_title

_BW_PID_RE = re.compile(r"bookwalker\.com\.tw/product/(\d+)|bookwalker\.jp/de([a-z0-9\-]+)", re.I)
_MELON_PID_RE = re.compile(r"melonbooks\.co\.jp/detail/detail\.php\?[^#]*product_id=(\d+)", re.I)
_TORA_PID_RE = re.compile(r"toranoana\.jp/.*/item/(\d+)", re.I)
_BOOKS_PID_RE = re.compile(r"books\.com\.tw/products/([A-Za-z0-9]+)", re.I)


def extract_source_fingerprints(book: Dict[str, Any]) -> List[Tuple[str, str]]:
    """
    從一筆書籍資料萃取所有可用來防重複收錄的標準 (source_type, source_key) 指紋清單。
    """
    out: List[Tuple[str, str]] = []
    seen = set()

    def _add(st: str, sk: str) -> None:
        sk_c = str(sk or "").strip().lower()
        if not sk_c or (st, sk_c) in seen:
            return
        seen.add((st, sk_c))
        out.append((st, sk_c))

    isbn = normalize_isbn(str(book.get("isbn") or book.get("ISBN") or ""))
    if isbn:
        _add("isbn", isbn)

    url = str(book.get("url") or book.get("連結") or "").strip().split("#")[0]
    if url:
        m_bw = _BW_PID_RE.search(url)
        if m_bw:
            _add("bookwalker", m_bw.group(1) or m_bw.group(2))
        m_ml = _MELON_PID_RE.search(url)
        if m_ml:
            _add("melonbooks", m_ml.group(1))
        m_tr = _TORA_PID_RE.search(url)
        if m_tr:
            _add("toranoana", m_tr.group(1))
        m_bk = _BOOKS_PID_RE.search(url)
        if m_bk:
            _add("books", m_bk.group(1))
        _add("url", url.split("?")[0] if not (m_ml or m_bw) else url)

    bk = str(book.get("book_key") or book.get("辨識鍵") or "").strip()
    if not bk:
        title = str(book.get("title") or book.get("書名") or "").strip()
        if title:
            bk = parse_book_title(title).book_key
    if bk:
        _add("book_key", bk)

    return out


def can_merge_as_dual_media(book_a: Dict[str, Any], book_b: Dict[str, Any]) -> bool:
    """判斷兩筆同集數書籍是否為「實體書 ＋ 電子書（如 BOOK☆WALKER）」可合併為雙版本的配對。"""
    def _is_eb(b: Dict[str, Any]) -> bool:
        mt = str(b.get("media_type") or b.get("載體類型") or "").strip()
        st = str(b.get("store") or b.get("書店來源") or "").lower()
        url = str(b.get("url") or b.get("連結") or "").lower()
        return (mt == "電子書") or ("bookwalker" in st) or ("bookwalker" in url)

    return _is_eb(book_a) != _is_eb(book_b)


__all__ = [
    "can_merge_as_dual_media",
    "extract_source_fingerprints",
    "normalize_isbn",
]
