"""書名解析規則（系列名、集數、版本、完結標記與去空白搜尋正規化）— core/rules 唯一入口。"""

from __future__ import annotations

import re
import unicodedata
from typing import Any, Dict

from core.normalizer import (
    is_final_volume_title,
    normalize_completed_flag,
    normalize_publisher,
    parse_book_title,
)

_SEARCH_STRIP_RE = re.compile(r"[\s\u3000\(\)（）\[\]【】「」『』<>＜＞《》~～\-－_・·:：,，.。!！?？/／]+")


def normalize_search_text(text: str) -> str:
    """統一搜尋比對字串正規化：NFKC 全半形統一並去除空白與常見括號／標點符號。"""
    raw = unicodedata.normalize("NFKC", str(text or "")).lower().strip()
    return _SEARCH_STRIP_RE.sub("", raw)


def evaluate_title(title: str, publisher: str = "") -> Dict[str, Any]:
    parsed = parse_book_title(title)
    return {
        "raw_title": str(title or "").strip(),
        "series_name": parsed.series_name,
        "series_key": parsed.series_key,
        "volume_num": parsed.volume_num,
        "volume_label": parsed.volume_label,
        "edition": parsed.edition,
        "book_key": parsed.book_key,
        "is_final_volume": is_final_volume_title(title),
        "publisher": normalize_publisher(publisher),
        "search_norm": normalize_search_text(title),
    }


__all__ = [
    "evaluate_title",
    "is_final_volume_title",
    "normalize_completed_flag",
    "normalize_publisher",
    "normalize_search_text",
    "parse_book_title",
]
