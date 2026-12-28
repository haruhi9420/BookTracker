"""系列鍵、別名解析、外傳／衍生類型判定與作品群組規則（Single Source of Truth）。"""

from __future__ import annotations

import hashlib
import re
from typing import Any, Dict, Tuple

from core.normalizer import make_series_key, parse_book_title, resolve_series_alias

normalize_series_key = make_series_key

# 外傳／衍生作辨識關鍵字（同時匯出給前端、擴充套件與手機端）
RELATION_TYPE_PATTERNS: Tuple[Tuple[str, str, re.Pattern], ...] = (
    ("spinoff", "外傳", re.compile(r"(?:外傳|外伝|番外|spin[\-\s]?off|side\s*story|another\s*story|if\s*篇|if\s*故事|after\s*the\s*end|新約|創約)", re.I)),
    ("prequel", "前傳", re.compile(r"(?:前傳|前伝|zero|零(?:卷|集|\s|$)|prologue|序章|episode\s*0)", re.I)),
    ("short", "短篇集", re.compile(r"(?:短篇集|短編集|ss集|short\s*stories|盤外編|盤外篇|小冊子|紀念特輯|append)", re.I)),
    ("artbook", "畫集・設定集", re.compile(r"(?:畫集|画集|設定集|公式設定|公式書|導讀|資料集|fanbook|art\s*works|artbook|character\s*book|紀念冊|插畫集)", re.I)),
    ("manga_adapt", "衍生漫畫", re.compile(r"(?:漫畫版|漫画版|コミック版|四格|4コマ|comic\s*anthology|漫畫選集|公式アンソロジー)", re.I)),
)

RELATION_TYPE_LABELS: Dict[str, str] = {
    "main": "本篇",
    "spinoff": "外傳",
    "prequel": "前傳",
    "short": "短篇集",
    "artbook": "畫集・設定集",
    "manga_adapt": "衍生漫畫",
    "other": "其他衍生",
}


def detect_relation_type(title_or_series: str) -> Tuple[str, str]:
    """依書名或系列副標自動判別作品群組內類型，回傳 (code, label)。"""
    s = str(title_or_series or "").strip()
    if not s:
        return "main", RELATION_TYPE_LABELS["main"]
    for code, label, pat in RELATION_TYPE_PATTERNS:
        if pat.search(s):
            return code, label
    return "main", RELATION_TYPE_LABELS["main"]


def is_spinoff_or_derivative(title_or_series: str) -> bool:
    code, _ = detect_relation_type(title_or_series)
    return code != "main"


def compute_book_decision_hash(title: str, series_name: str = "", volume_label: str = "") -> str:
    """產生一致化決策紀錄用指紋雜湊（record_id + 此雜湊相同時自動略過不再重複出現）。"""
    raw = f"{str(title or '').strip()}|{str(series_name or '').strip()}|{str(volume_label or '').strip()}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def export_series_rules() -> Dict[str, Any]:
    return {
        "relation_type_labels": dict(RELATION_TYPE_LABELS),
        "relation_patterns": {code: pat.pattern for code, _lbl, pat in RELATION_TYPE_PATTERNS},
    }


__all__ = [
    "RELATION_TYPE_LABELS",
    "RELATION_TYPE_PATTERNS",
    "compute_book_decision_hash",
    "detect_relation_type",
    "export_series_rules",
    "is_spinoff_or_derivative",
    "make_series_key",
    "parse_book_title",
    "resolve_series_alias",
]
