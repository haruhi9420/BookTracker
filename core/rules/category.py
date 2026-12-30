"""書架分類歸屬（輕小說／漫畫／同人本／自訂分類）與敏感／防窺內容判定規則（單一真相源）。"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from core.normalizer import normalize_book_category_value

SENSITIVE_CONTENT_REGEX = (
    r"(?:\(限\)|（限）|限制級|R18|R-18|18禁|成人向|成人漫畫|成人|melonbooks|toranoana|哈密瓜|虎之穴)"
)


def export_category_rules(cfg: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    c = cfg or {}
    return {
        "builtin_categories": ["輕小說", "漫畫", "同人本"],
        "custom_shelf_categories": list(c.get("custom_shelf_categories") or []),
        "sensitive_regex": SENSITIVE_CONTENT_REGEX,
    }


__all__ = [
    "SENSITIVE_CONTENT_REGEX",
    "export_category_rules",
    "normalize_book_category_value",
]
