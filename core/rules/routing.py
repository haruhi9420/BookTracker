"""實體書／電子書分流優先序規則（單筆 > 系列釘選 > 歷史習慣 > 出版社規則 > 預設）。"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from core.normalizer import (
    build_series_history_targets,
    classify_purchase_target,
    normalize_publisher,
    parse_book_title,
    resolve_series_alias,
)


def extract_routing_config(cfg: Optional[Dict[str, Any]]) -> Tuple[List[str], List[str], str]:
    c = cfg or {}
    phys = list(c.get("physical_publishers") or ["東立"])
    ebook = list(c.get("ebook_publishers") or [])
    default_t = str(c.get("default_target_sheet") or "ebook").strip().lower()
    if default_t not in ("physical", "ebook"):
        default_t = "ebook"
    return phys, ebook, default_t


def resolve_book_target(
    cfg: Optional[Dict[str, Any]],
    publisher: str,
    *,
    title: str = "",
    series_name: str = "",
    series_key: str = "",
    history_targets: Optional[Dict[str, str]] = None,
) -> Tuple[str, str]:
    """
    依系統唯一優先序回傳 (target_sheet, source_reason)：
    1. 系列釘選覆寫（series_target_overrides）
    2. 同系列既有購書載體習慣（auto_inherit_series_target）
    3. 出版社實體／電子分流規則（physical_publishers / ebook_publishers / default_target_sheet）
    """
    c = cfg or {}
    phys_pubs, ebook_pubs, def_target = extract_routing_config(c)
    aliases = c.get("series_aliases") or {}
    overrides = c.get("series_target_overrides") or {}
    sn = str(series_name or "").strip()
    sk = str(series_key or "").strip()
    if not sn and title:
        p = parse_book_title(title)
        sn = p.series_name
        if not sk:
            sk = p.series_key
    canon_sn = resolve_series_alias(sn, aliases) if sn else ""
    canon_sk = parse_book_title(canon_sn).series_key if canon_sn else sk

    # 1. 系列釘選覆寫
    if overrides:
        for cand in (sn, canon_sn):
            if cand and cand in overrides and overrides[cand] in ("physical", "ebook"):
                return overrides[cand], "series_override"
        if canon_sk:
            for k_ov, v_ov in overrides.items():
                if v_ov in ("physical", "ebook") and parse_book_title(k_ov).series_key == canon_sk:
                    return v_ov, "series_override"

    # 2. 同系列既有購買習慣
    if bool(c.get("auto_inherit_series_target", True)) and history_targets:
        for cand_k in (canon_sk, sk):
            if cand_k and history_targets.get(cand_k) in ("physical", "ebook"):
                return history_targets[cand_k], "series_history"

    # 3. 出版社規則
    norm_pub = normalize_publisher(publisher)
    return classify_purchase_target(norm_pub, phys_pubs, ebook_pubs, def_target), "publisher_rule"


__all__ = [
    "build_series_history_targets",
    "classify_purchase_target",
    "extract_routing_config",
    "resolve_book_target",
]
