"""作者／繪師角色分離、同人預設繪師規則、創作者 12 平台註冊表與贊助徽章規則（單一真相源）。"""

from __future__ import annotations

import json
from typing import Any, Dict, List, Tuple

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

# v5.1.12：統一創作者 12 大平台註冊表（Single Source of Truth，存於 persons.links_json，免擴張試算表欄位）
CREATOR_PLATFORMS: Tuple[Dict[str, Any], ...] = (
    {"key": "pixiv", "label": "Pixiv", "color": "#0096FA", "desc": "插畫／漫畫主站", "primary": True, "support_eligible": False, "domains": ["pixiv.net"]},
    {"key": "x", "label": "X", "color": "#18181B", "border": "rgba(255,255,255,0.28)", "desc": "X / Twitter 動態", "primary": True, "support_eligible": False, "domains": ["x.com", "twitter.com"]},
    {"key": "fanbox", "label": "FANBOX", "color": "#D97706", "desc": "pixivFANBOX 贊助", "primary": True, "support_eligible": True, "domains": ["fanbox.cc"]},
    {"key": "patreon", "label": "Patreon", "color": "#E63946", "desc": "Patreon 創作者贊助", "primary": True, "support_eligible": True, "domains": ["patreon.com"]},
    {"key": "fantia", "label": "Fantia", "color": "#059669", "desc": "虎之穴 Fantia 支援", "primary": True, "support_eligible": True, "domains": ["fantia.jp"]},
    {"key": "fanza", "label": "FANZA", "color": "#BE123C", "desc": "FANZA 同人／作品", "primary": True, "support_eligible": True, "domains": ["dmm.co.jp", "fanza.co.jp"]},
    {"key": "dlsite", "label": "DLsite", "color": "#1D4ED8", "desc": "DLsite 數位同人", "primary": False, "support_eligible": True, "domains": ["dlsite.com"]},
    {"key": "booth", "label": "BOOTH", "color": "#F43F5E", "desc": "BOOTH 個人通販", "primary": False, "support_eligible": True, "domains": ["booth.pm"]},
    {"key": "skeb", "label": "Skeb", "color": "#0F766E", "desc": "Skeb 約稿委託", "primary": False, "support_eligible": True, "domains": ["skeb.jp"]},
    {"key": "discord", "label": "Discord", "color": "#5865F2", "desc": "創作者社群／粉絲群", "primary": False, "support_eligible": True, "domains": ["discord.gg", "discord.com"]},
    {"key": "youtube", "label": "YouTube", "color": "#DC2626", "desc": "YouTube 頻道／直播", "primary": False, "support_eligible": True, "domains": ["youtube.com", "youtu.be"]},
    {"key": "site", "label": "官網", "color": "#475569", "desc": "個人網站／部落格", "primary": False, "support_eligible": False, "domains": []},
)

CREATOR_PLATFORM_KEYS = tuple(p["key"] for p in CREATOR_PLATFORMS)

# v5.1.12：專屬「贊助中」徽章 3 款風格（預設 royal 冰藍星鑽，保留三款讓使用者自由切換並同步手機端）
SPONSOR_BADGE_STYLES: Tuple[Dict[str, str], ...] = (
    {"key": "royal", "label": "冰藍星鑽（預設）", "gradient": "linear-gradient(135deg, #1d4ed8, #06b6d4)"},
    {"key": "violet", "label": "皇冠紫粉", "gradient": "linear-gradient(135deg, #7c3aed, #db2777)"},
    {"key": "emerald", "label": "翠綠徽盾", "gradient": "linear-gradient(135deg, #0d9488, #10b981)"},
)
DEFAULT_SPONSOR_BADGE_STYLE = "royal"

DEFAULT_FAVORITE_GROUPS: Tuple[str, ...] = (
    "🌟 本命必收",
    "🎨 畫風神級",
    "📚 長期追更",
    "💎 珍藏大師",
)


def normalize_support_platforms(raw: Any) -> List[str]:
    """標準化創作者贊助平台多選陣列（支援 list / JSON 字串 / 逗號字串，保留標準鍵序並去重）。"""
    items: List[str] = []
    if isinstance(raw, str):
        s = raw.strip()
        if not s:
            return []
        if s.startswith("["):
            try:
                parsed = json.loads(s)
                if isinstance(parsed, list):
                    items = [str(x) for x in parsed]
            except Exception:
                items = [x for x in s.split(",")]
        else:
            items = [x for x in s.replace("、", ",").replace("，", ",").split(",")]
    elif isinstance(raw, (list, tuple, set)):
        items = [str(x) for x in raw]

    valid_set = set(CREATOR_PLATFORM_KEYS)
    alias_map = {"twitter": "x", "pixivfanbox": "fanbox", "dmm": "fanza"}
    out: List[str] = []
    seen: set[str] = set()
    for it in items:
        k = str(it or "").strip().lower()
        k = alias_map.get(k, k)
        if not k or k in seen:
            continue
        if k in valid_set:
            seen.add(k)
            out.append(k)
    return out


def export_creators_rules() -> Dict[str, Any]:
    """匯出創作者切分、職稱雜訊過濾、非創作者排除名單、12 大平台註冊表與贊助徽章規則，供四端統一消費。"""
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
        "platforms": [dict(p) for p in CREATOR_PLATFORMS],
        "sponsor_badge_styles": [dict(s) for s in SPONSOR_BADGE_STYLES],
        "default_sponsor_badge_style": DEFAULT_SPONSOR_BADGE_STYLE,
        "default_favorite_groups": list(DEFAULT_FAVORITE_GROUPS),
    }


__all__ = [
    "CREATOR_PLATFORMS",
    "CREATOR_PLATFORM_KEYS",
    "DEFAULT_FAVORITE_GROUPS",
    "DEFAULT_SPONSOR_BADGE_STYLE",
    "SPONSOR_BADGE_STYLES",
    "build_creator_circle_index",
    "build_creators_overview",
    "classify_book_creators",
    "export_creators_rules",
    "find_linked_circles_for_book",
    "is_author_role_noise",
    "normalize_support_platforms",
    "split_author_names",
    "split_commercial_author_illustrator",
    "suggest_creator_circle_links",
]
