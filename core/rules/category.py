"""書架分類歸屬（輕小說／漫畫／同人本／自訂分類）規則。"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from core.normalizer import normalize_book_category_value


def export_category_rules(cfg: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    c = cfg or {}
    return {
        "builtin_categories": ["輕小說", "漫畫", "同人本"],
        "custom_shelf_categories": list(c.get("custom_shelf_categories") or []),
    }


__all__ = [
    "export_category_rules",
    "normalize_book_category_value",
]
