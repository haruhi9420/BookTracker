"""作者／繪師角色分離、同人預設繪師規則、創作者↔社團索引規則（單一真相源）。"""

from __future__ import annotations

from typing import Any, Dict, List

from core.doujin import (
    _AUTHOR_ROLE_LABELS,
    _AUTHOR_ROLE_PREFIX_RE,
    build_creator_circle_index,
    build_creators_overview,
    classify_book_creators,
    find_linked_circles_for_book,
    is_author_role_noise,
    split_author_names,
    split_commercial_author_illustrator,
    suggest_creator_circle_links,
)


def export_creators_rules() -> Dict[str, Any]:
    """匯出創作者切分、職稱雜訊過濾與非創作者排除名單，供電腦前端／擴充套件／GAS 手機端統一消費。"""
    ignored_names: List[str] = []
    ignored_keys: List[str] = []
    try:
        from core.db.repositories.collection_repo import CollectionRepository

        for row in CollectionRepository().list_ignored_persons():
            nm = str(row.get("name") or "").strip()
            nk = str(row.get("name_key") or "").strip()
            if nm:
                ignored_names.append(nm)
            if nk:
                ignored_keys.append(nk)
    except Exception:
        pass
    return {
        "role_labels": sorted(_AUTHOR_ROLE_LABELS),
        "role_prefix_regex": _AUTHOR_ROLE_PREFIX_RE.pattern,
        "ignored_persons": ignored_names,
        "ignored_person_keys": ignored_keys,
    }


__all__ = [
    "build_creator_circle_index",
    "build_creators_overview",
    "classify_book_creators",
    "export_creators_rules",
    "find_linked_circles_for_book",
    "is_author_role_noise",
    "split_author_names",
    "split_commercial_author_illustrator",
    "suggest_creator_circle_links",
]
