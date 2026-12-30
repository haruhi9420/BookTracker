"""書名解析規則（系列名、集數、版本、完結／簽名旗標註冊表與去空白搜尋正規化）— core/rules 唯一入口。"""

from __future__ import annotations

import re
import unicodedata
from typing import Any, Callable, Dict, Mapping, Optional, Tuple

from core.normalizer import (
    is_final_volume_title,
    normalize_completed_flag,
    normalize_publisher,
    parse_book_title,
)

_SEARCH_STRIP_RE = re.compile(r"[\s\u3000\(\)（）\[\]【】「」『』<>＜＞《》~～\-－_・·:：,，.。!！?？/／]+")

# v5.0.15：簽名書嚴格偵測與防誤判排除規則（唯一真相源，前端／擴充套件／手機端由 rules_manifest 同步）
# - 明確排除：複製簽／印刷簽／抽選／應募用／当選者用（僅代表中獎者專用商品頁，未必為親筆簽名本，禁止自動點亮）
# - 明確命中：直筆サイン入(り)、直筆サイン、サイン本、サイン入り、親筆簽名、簽名本、簽名書、簽名版
SIGNED_TITLE_EXCLUDE_PATTERN = (
    r"(?:複製|印刷)\s*(?:サイン入り?|サイン本|サイン|簽名本|簽名書|簽名版|簽名)"
    r"|サイン会応募用(?:商品)?"
    r"|応募用(?:商品)?"
    r"|当選者用"
    r"|抽選"
)
SIGNED_TITLE_DETECT_PATTERN = (
    r"(?:直筆\s*サイン(?:入り?)?|サイン本|サイン入り|親筆簽名|簽名本|簽名書|簽名版)"
)
SIGNED_TITLE_STRIP_PATTERN = (
    r"\s*(?:"
    r"【\s*(?:直筆\s*サイン(?:入り?)?|サイン本|サイン入り|親筆簽名|簽名本|簽名書|簽名版)\s*】"
    r"|[\(（\[『「]\s*(?:直筆\s*サイン(?:入り?)?|サイン本|サイン入り|親筆簽名|簽名本|簽名書|簽名版)\s*[\)）\]』」]"
    r")\s*"
)

SIGNED_TITLE_EXCLUDE_RE = re.compile(SIGNED_TITLE_EXCLUDE_PATTERN, re.IGNORECASE)
SIGNED_TITLE_DETECT_RE = re.compile(SIGNED_TITLE_DETECT_PATTERN, re.IGNORECASE)
SIGNED_TITLE_STRIP_RE = re.compile(SIGNED_TITLE_STRIP_PATTERN, re.IGNORECASE)


def normalize_signed_flag(val: Any) -> str:
    """標準化簽名書獨立欄位（第 25 欄 Y 簽名書）值為 '是' 或 ''。"""
    if isinstance(val, bool):
        return "是" if val else ""
    s = unicodedata.normalize("NFKC", str(val or "")).strip().lower()
    if s in ("是", "true", "1", "yes", "y", "signed", "簽名", "簽名書", "簽名本", "已簽名", "直筆簽名"):
        return "是"
    return ""


def is_signed_book_title(title: str) -> bool:
    """
    嚴格偵測書名是否含明確親筆簽名標記：
    - 命中：直筆サイン入(り)、直筆サイン、サイン本、サイン入り、親筆簽名、簽名本、簽名書、簽名版
    - 排除：複製サイン、印刷サイン、複製簽、印刷簽、サイン会応募用、応募用、当選者用、抽選
      （若同時出現【当選者用】與【直筆サイン入り】，仍依明確親筆簽名標記回傳 True）
    """
    raw = unicodedata.normalize("NFKC", str(title or "")).strip()
    if not raw:
        return False
    masked = SIGNED_TITLE_EXCLUDE_RE.sub(" ", raw)
    return bool(SIGNED_TITLE_DETECT_RE.search(masked))


def strip_signed_title_markers(title: str) -> str:
    """
    移除書名中成對括號包裹的明確親筆簽名標記（如【サイン本】、【直筆サイン入り】、(簽名版)），
    絕不誤刪【当選者用】或【複製サイン入り】等排除字樣。
    """
    raw = str(title or "").strip()
    if not raw or not is_signed_book_title(raw):
        return raw
    cleaned = SIGNED_TITLE_STRIP_RE.sub(" ", raw)
    cleaned = re.sub(r"([】』」])\s+", r"\1", cleaned)
    cleaned = re.sub(r"\s{2,}", " ", cleaned).strip()
    return cleaned or raw


# v5.0.15：全系統書籍布林狀態旗標統一註冊表（Single Source of Truth）
# 未來新增獨立欄位旗標（如限定版、特裝盒、待檢等）僅需於此新增一筆註冊，
# 並透過 RuleEngine.export_manifest()["book_flags"] 驅動全端 UI 與所有寫入入口。
BOOK_FLAG_FIELDS: Tuple[Dict[str, Any], ...] = (
    {
        "key": "signed_book",
        "alias_keys": ("new_signed", "is_signed"),
        "sheet_col": "簽名書",
        "col_letter": "Y",
        "icon": "✍️",
        "label": "簽名",
        "active_label": "已標簽名",
        "field_label": "簽名書",
        "auto_strip_on_normalize": True,
        "detect_regex": SIGNED_TITLE_DETECT_PATTERN,
        "exclude_regex": SIGNED_TITLE_EXCLUDE_PATTERN,
        "strip_regex": SIGNED_TITLE_STRIP_PATTERN,
    },
    {
        "key": "completed_book",
        "alias_keys": ("new_completed", "is_completed"),
        "sheet_col": "完結",
        "col_letter": "Z",
        "icon": "🏁",
        "label": "完結",
        "active_label": "已完結",
        "field_label": "完結卷",
        "auto_strip_on_normalize": False,
        "detect_regex": "",
        "exclude_regex": "",
        "strip_regex": "",
    },
)

_FLAG_NORMALIZERS: Dict[str, Callable[[Any], str]] = {
    "signed_book": normalize_signed_flag,
    "completed_book": normalize_completed_flag,
}
_FLAG_DETECTORS: Dict[str, Callable[[str], bool]] = {
    "signed_book": is_signed_book_title,
    "completed_book": is_final_volume_title,
}


def resolve_book_flag_updates(
    existing_row: Optional[Mapping[str, Any]] = None,
    orig_title: str = "",
    new_title: str = "",
    incoming: Optional[Mapping[str, Any]] = None,
    *,
    auto_lock: bool = True,
    preserve_existing: bool = False,
) -> Tuple[Dict[str, str], Dict[str, str]]:
    """
    統一計算書籍所有已註冊狀態旗標（signed_book / completed_book）的寫入值與 undo 復原原值：
    - 若 incoming 明確提供該旗標鍵（或其別名鍵），嚴格尊重使用者勾選／取消並記錄原值供還原；
    - 若未明確提供且 auto_lock=True，於原書名或新書名偵測命中時自動鎖存 '是'（並記錄原值供還原）；
    - preserve_existing=True 時，若既有資料列原為 '是' 且未明確覆寫，同步寫入 '是' 確保雲端一致。
    回傳 (flag_updates, revert_flags)。
    """
    inc = incoming or {}
    row = existing_row or {}
    flag_updates: Dict[str, str] = {}
    revert_flags: Dict[str, str] = {}
    ot = str(orig_title or row.get("書名") or "").strip()
    nt = str(new_title or ot).strip()

    for spec in BOOK_FLAG_FIELDS:
        key = str(spec["key"])
        col = str(spec["sheet_col"])
        aliases = tuple(spec.get("alias_keys") or ())
        norm_fn = _FLAG_NORMALIZERS[key]
        det_fn = _FLAG_DETECTORS[key]
        orig_val = norm_fn(row.get(col))

        explicit_found = False
        raw_inc: Any = None
        if key in inc:
            explicit_found = True
            raw_inc = inc.get(key)
        else:
            for ak in aliases:
                if ak in inc:
                    explicit_found = True
                    raw_inc = inc.get(ak)
                    break

        if explicit_found:
            flag_updates[key] = norm_fn(raw_inc)
            revert_flags[key] = orig_val
        elif auto_lock:
            detected = bool(det_fn(ot) or (nt and nt != ot and det_fn(nt)))
            if detected or (preserve_existing and orig_val == "是"):
                if preserve_existing or orig_val != "是":
                    flag_updates[key] = "是"
                    revert_flags[key] = orig_val

    return flag_updates, revert_flags


def export_book_flag_rules() -> Dict[str, Any]:
    """輸出供 RuleEngine.export_manifest() 使用的統一書籍狀態旗標註冊表與正則規則。"""
    return {
        "fields": [
            {
                "key": f["key"],
                "sheet_col": f["sheet_col"],
                "col_letter": f["col_letter"],
                "icon": f["icon"],
                "label": f["label"],
                "active_label": f["active_label"],
                "field_label": f["field_label"],
                "auto_strip_on_normalize": bool(f["auto_strip_on_normalize"]),
            }
            for f in BOOK_FLAG_FIELDS
        ],
        "signed_detect_regex": SIGNED_TITLE_DETECT_PATTERN,
        "signed_exclude_regex": SIGNED_TITLE_EXCLUDE_PATTERN,
        "signed_strip_regex": SIGNED_TITLE_STRIP_PATTERN,
    }


def normalize_search_text(text: str) -> str:
    """統一搜尋比對字串正規化：NFKC 全半形統一並去除空白與常見括號／標點符號。"""
    raw = unicodedata.normalize("NFKC", str(text or "")).lower().strip()
    return _SEARCH_STRIP_RE.sub("", raw)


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
        "is_signed_book": is_signed_book_title(title),
        "publisher": normalize_publisher(publisher),
        "search_norm": normalize_search_text(title),
    }


__all__ = [
    "BOOK_FLAG_FIELDS",
    "SIGNED_TITLE_DETECT_PATTERN",
    "SIGNED_TITLE_DETECT_RE",
    "SIGNED_TITLE_EXCLUDE_PATTERN",
    "SIGNED_TITLE_EXCLUDE_RE",
    "SIGNED_TITLE_STRIP_PATTERN",
    "SIGNED_TITLE_STRIP_RE",
    "evaluate_title",
    "export_book_flag_rules",
    "is_final_volume_title",
    "is_signed_book_title",
    "normalize_completed_flag",
    "normalize_publisher",
    "normalize_search_text",
    "normalize_signed_flag",
    "parse_book_title",
    "resolve_book_flag_updates",
    "strip_signed_title_markers",
]
