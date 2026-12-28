"""作者／繪師角色分離、同人預設繪師規則、創作者↔社團索引規則。"""

from __future__ import annotations

from core.doujin import (
    build_creator_circle_index,
    build_creators_overview,
    classify_book_creators,
    find_linked_circles_for_book,
    split_author_names,
    split_commercial_author_illustrator,
    suggest_creator_circle_links,
)

__all__ = [
    "build_creator_circle_index",
    "build_creators_overview",
    "classify_book_creators",
    "find_linked_circles_for_book",
    "split_author_names",
    "split_commercial_author_illustrator",
    "suggest_creator_circle_links",
]
