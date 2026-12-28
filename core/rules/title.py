"""書名解析規則（系列名、集數、版本、完結標記）— core/rules 唯一入口。"""

from __future__ import annotations

from typing import Any, Dict

from core.normalizer import (
    is_final_volume_title,
    normalize_completed_flag,
    normalize_publisher,
    parse_book_title,
)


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
    }


__all__ = [
    "evaluate_title",
    "is_final_volume_title",
    "normalize_completed_flag",
    "normalize_publisher",
    "parse_book_title",
]
