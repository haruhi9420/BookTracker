"""
跨書庫條碼／ISBN 與書目反查門面（core/book_lookup.py，v4.14.0）：
- 統一整理 ISBN-10/ISBN-13 清洗驗證與跨來源查書結構
- 供條碼掃描、補齊舊書與規則試算模組共用
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional


def normalize_isbn(raw: Any) -> str:
    """萃取並標準化 ISBN-13 / ISBN-10 / 台灣 EAN-13（如 471 開頭條碼）。"""
    digits = re.sub(r"[^0-9Xx]", "", str(raw or "")).upper()
    if len(digits) == 13 and digits.isdigit():
        return digits
    if len(digits) == 10 and (digits[:9].isdigit() and (digits[9].isdigit() or digits[9] == "X")):
        return digits
    return ""


def is_valid_ean13(code: str) -> bool:
    s = normalize_isbn(code)
    if len(s) != 13 or not s.isdigit():
        return False
    total = sum(int(ch) * (1 if i % 2 == 0 else 3) for i, ch in enumerate(s[:12]))
    chk = (10 - (total % 10)) % 10
    return chk == int(s[12])


def merge_lookup_candidates(candidates: List[Dict[str, Any]]) -> Dict[str, Any]:
    """依來源優先序合併多書庫反查結果，補齊空白欄位而不覆寫高可信度主欄。"""
    merged: Dict[str, Any] = {
        "title": "",
        "author": "",
        "illustrator": "",
        "publisher": "",
        "publish_date": "",
        "list_price": "",
        "isbn": "",
        "cover_url": "",
        "url": "",
        "store": "",
        "sources": [],
    }
    for cand in candidates or []:
        if not isinstance(cand, dict):
            continue
        src = str(cand.get("store") or cand.get("source") or "").strip()
        if src and src not in merged["sources"]:
            merged["sources"].append(src)
        for field in ("title", "author", "illustrator", "publisher", "publish_date", "list_price", "cover_url", "url", "store"):
            val = cand.get(field)
            if not merged[field] and val not in (None, ""):
                merged[field] = val
        isbn_n = normalize_isbn(cand.get("isbn") or cand.get("ISBN"))
        if isbn_n and not merged["isbn"]:
            merged["isbn"] = isbn_n
    return merged
