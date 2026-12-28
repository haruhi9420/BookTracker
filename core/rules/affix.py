"""同人與商業書名前後綴（非破壞性隱藏與破壞性刪除）規則。"""

from __future__ import annotations

from typing import Any, Dict, Optional

from core.doujin import (
    detect_commercial_title_affix_candidates,
    detect_doujin_title_affix_candidates,
    strip_doujin_title_affixes,
)


def export_affix_rules(cfg: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    c = cfg or {}
    ds = c.get("doujin_settings") or {}
    cs = c.get("commercial_affix_settings") or {}
    return {
        "doujin": {
            "enabled": ds.get("hide_title_affixes_enabled", True) is not False,
            "prefixes": list(ds.get("hidden_title_prefixes") or []),
            "suffixes": list(ds.get("hidden_title_suffixes") or []),
        },
        "commercial": {
            "enabled": cs.get("hide_title_affixes_enabled", True) is not False,
            "prefixes": list(cs.get("hidden_title_prefixes") or []),
            "suffixes": list(cs.get("hidden_title_suffixes") or []),
        },
    }


__all__ = [
    "detect_commercial_title_affix_candidates",
    "detect_doujin_title_affix_candidates",
    "export_affix_rules",
    "strip_doujin_title_affixes",
]
