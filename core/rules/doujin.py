"""同人社團清理、商業出版社／書系判定、白名單與期間新刊視窗規則（Single Source of Truth）。"""

from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional

from core.doujin import (
    _COMMERCIAL_BRAND_EXACT_OR_SUB,
    _COMMERCIAL_IMPRINT_REGEXES,
    clean_circle_name,
    detect_circle_new_releases,
    is_commercial_imprint_name,
    is_doujin_novel_book,
    is_row_doujin_book,
    normalize_doujin_key,
    sanitize_circle_entry,
    split_author_names,
    strip_jp_furigana_paren,
)


def export_doujin_rules(cfg: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    c = cfg or {}
    d_set = c.get("doujin_settings") or {}
    user_comm_ov = [str(x).strip() for x in (c.get("commercial_imprint_overrides") or []) if str(x).strip()]
    return {
        "commercial_imprint_regexes": [rx.pattern for rx in _COMMERCIAL_IMPRINT_REGEXES],
        "commercial_brands": sorted(_COMMERCIAL_BRAND_EXACT_OR_SUB),
        "commercial_imprint_overrides": user_comm_ov,
        "new_release_window_days": int(d_set.get("new_release_window_days") or 60),
        "new_release_include_upcoming": bool(d_set.get("new_release_include_upcoming", True)),
        "bg_crawl_interval_days": int(d_set.get("bg_crawl_interval_days") or 1),
    }


__all__ = [
    "clean_circle_name",
    "detect_circle_new_releases",
    "export_doujin_rules",
    "is_commercial_imprint_name",
    "is_doujin_novel_book",
    "is_row_doujin_book",
    "normalize_doujin_key",
    "sanitize_circle_entry",
    "split_author_names",
    "strip_jp_furigana_paren",
]
