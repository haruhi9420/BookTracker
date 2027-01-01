"""書名解析規則（系列名、集數、版本、完結／簽名旗標註冊表與去空白搜尋正規化）— core/rules 唯一入口。"""

from __future__ import annotations

import json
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

# v5.0.15 / v5.1.0：簽名書嚴格偵測、防誤判排除與書名標記自動清理規則（唯一真相源）
# - 透過 RuleEngine.export_manifest()["book_flags"] 統一同步至前端、擴充套件與 GAS 手機端。
# - 明確排除：複製簽／印刷簽／サイン本抽選(応募)／サイン会応募用／応募用／当選者用／抽選（避免抽獎資格或印刷簽誤判）
# - 明確命中：直筆サイン入(り)、直筆サイン、サイン本、サイン入り、親筆簽名、簽名本、簽名書、簽名版
SIGNED_TITLE_EXCLUDE_PATTERN = (
    r"(?:複製|印刷)\s*(?:サイン入り?|サイン本|サイン|簽名本|簽名書|簽名版|簽名)"
    r"|サイン本(?:抽選|応募)(?:付|付き|券|対象)?"
    r"|サイン会応募用(?:商品)?"
    r"|応募用(?:商品)?"
    r"|当選者用"
    r"|抽選"
)
SIGNED_TITLE_DETECT_PATTERN = (
    r"(?:直筆\s*サイン(?:入り?)?|サイン本|サイン入り|親筆簽名|簽名本|簽名書|簽名版)"
)
# 純括號簽名標記（例：【サイン本】、【直筆サイン入り】、(簽名版)）
SIGNED_TITLE_STRIP_PATTERN = (
    r"\s*(?:"
    r"【\s*(?:直筆\s*サイン(?:入り?)?|サイン本|サイン入り|親筆簽名|簽名本|簽名書|簽名版)\s*】"
    r"|[\(（\[『「]\s*(?:直筆\s*サイン(?:入り?)?|サイン本|サイン入り|親筆簽名|簽名本|簽名書|簽名版)\s*[\)）\]』」]"
    r")\s*"
)
# v5.1.0 複合括號簽名標記（例：【第6回秋葉原超同人祭+サイン本】）：
# 刪除整組括號並擷取其中活動名稱寫入 M 備註（[活動：...]），若 J 書店來源為空亦順帶補入
SIGNED_TITLE_COMPOUND_BRACKET_PATTERN = (
    r"\s*【([^】]{1,48}?)(?:[\+\＋・･/／\s\-－]*)(?:直筆\s*サイン(?:入り?)?|サイン本|サイン入り|親筆簽名|簽名本|簽名書|簽名版)(?:[\+\＋・･/／\s\-－]*([^】]{0,24}?))】\s*"
)
# v5.1.0 無括號開頭／結尾簽名標記（例：「書名 サイン本」、「直筆サイン入り 書名」）
SIGNED_TITLE_BARE_START_PATTERN = (
    r"^(?:直筆\s*サイン(?:入り?)?|サイン本|サイン入り|親筆簽名|簽名本|簽名書|簽名版)[\s\u3000・･/／\-－:：]*"
)
SIGNED_TITLE_BARE_END_PATTERN = (
    r"[\s\u3000・･/／\-－:：]*(?:直筆\s*サイン(?:入り?)?|サイン本|サイン入り|親筆簽名|簽名本|簽名書|簽名版)$"
)
# v5.1.0 集數前緊貼無括號簽名標記（例：「書名」サイン本1巻）
SIGNED_TITLE_BARE_BEFORE_VOL_PATTERN = (
    r"\s*(?:直筆\s*サイン(?:入り?)?|サイン本)\s*(?=\d+[巻卷])"
)

# v5.1.17：簽名書顯示／篩選／計數／收容嚴格顯示策略（唯一真相源）
# - 徽章、篩選、統計與簽名館收容 100% 嚴格只認 Y 欄（簽名書 == "是"），未確認不亮徽章也不計入；
# - 書名親簽偵測（is_signed_book_title）僅供「書名／簽名一致化整理」與「單書編輯視窗預勾輔助」使用。
BOOK_FLAG_DISPLAY_POLICY = "explicit_column_only"

SIGNED_TITLE_EXCLUDE_RE = re.compile(SIGNED_TITLE_EXCLUDE_PATTERN, re.IGNORECASE)
SIGNED_TITLE_DETECT_RE = re.compile(SIGNED_TITLE_DETECT_PATTERN, re.IGNORECASE)
SIGNED_TITLE_STRIP_RE = re.compile(SIGNED_TITLE_STRIP_PATTERN, re.IGNORECASE)
SIGNED_TITLE_COMPOUND_BRACKET_RE = re.compile(SIGNED_TITLE_COMPOUND_BRACKET_PATTERN, re.IGNORECASE)
SIGNED_TITLE_BARE_START_RE = re.compile(SIGNED_TITLE_BARE_START_PATTERN, re.IGNORECASE)
SIGNED_TITLE_BARE_END_RE = re.compile(SIGNED_TITLE_BARE_END_PATTERN, re.IGNORECASE)
SIGNED_TITLE_BARE_BEFORE_VOL_RE = re.compile(SIGNED_TITLE_BARE_BEFORE_VOL_PATTERN, re.IGNORECASE)


def normalize_rating(val: Any) -> str:
    """
    v5.1.0：標準化個人評分（第 16 欄 P 個人評分），支援 0.5～5.0 半星評分：
    - 整數維持 "1"～"5"（100% 向下相容），半星為 "0.5"、"1.5"、"2.5"、"3.5"、"4.5"；
    - 空值或超出範圍回傳 ""。
    """
    if val in (None, "", False):
        return ""
    s = unicodedata.normalize("NFKC", str(val)).replace("★", "").replace("☆", "").strip()
    if not s:
        return ""
    try:
        num = float(s)
    except ValueError:
        return ""
    if num <= 0:
        return ""
    clamped = max(0.5, min(5.0, round(num * 2.0) / 2.0))
    return str(int(clamped)) if clamped.is_integer() else f"{clamped:.1f}"


def normalize_signed_flag(val: Any) -> str:
    """標準化簽名書獨立欄位（第 25 欄 Y 簽名書）值為 '是' 或 ''。"""
    if isinstance(val, bool):
        return "是" if val else ""
    s = unicodedata.normalize("NFKC", str(val or "")).strip().lower()
    if s in ("是", "true", "1", "yes", "y", "signed", "簽名", "簽名書", "簽名本", "已簽名", "直筆簽名"):
        return "是"
    return ""


def is_confirmed_signed_book(row: Optional[Mapping[str, Any]]) -> bool:
    """
    v5.1.17 統一嚴格簽名書判定（單一真相源）：
    全系統所有顯示徽章、篩選、計數與簽名收藏館收容一律嚴格只認已確認寫入之 Y 欄（簽名書 == '是'），
    絕不對尚未確認標記的書名直接上徽章或計入統計。
    """
    if not isinstance(row, Mapping):
        return False
    val = row.get("簽名書")
    if val in (None, ""):
        val = row.get("signed_book")
    return normalize_signed_flag(val) == "是"


def is_confirmed_completed_book(row: Optional[Mapping[str, Any]]) -> bool:
    """v5.1.17 統一完結卷判定：認 Z 欄（完結 == '是'）或明確完結標記書名。"""
    if not isinstance(row, Mapping):
        return False
    val = row.get("完結")
    if val in (None, ""):
        val = row.get("completed_book")
    if normalize_completed_flag(val) == "是":
        return True
    title = str(row.get("書名") or row.get("title") or "").strip()
    return is_final_volume_title(title)


def pad_volume_label(vol_raw: Any, pad_zero: bool = True) -> str:
    """統一集數補零格式化（例如 1 -> 01、2.5 -> 02.5、4上 -> 04上；全／上／前編等非數字保持原樣）。"""
    s = str(vol_raw or "").strip()
    if not s or s == "全" or not pad_zero:
        return s
    m = re.match(r"^(\d+)(\.\d+)?(.*)$", s)
    if m:
        num = int(m.group(1))
        pfx = f"0{num}" if 1 <= num <= 9 else str(num)
        return pfx + (m.group(2) or "") + (m.group(3) or "")
    return s


def build_normalized_title(
    series_name: str,
    vol_raw: Any = "",
    edition: str = "",
    orig_title: str = "",
    fmt: str = "space_paren_pad",
    keep_suffix: bool = True,
) -> str:
    """統一商業書與同人書的規格化書名組裝規則（單一真相源，桌面端 BTBookRules 同源產出）。"""
    series = str(series_name or "").strip()
    if not series:
        return str(orig_title or "").strip()
    v_clean = str(vol_raw or "").strip()
    core = series
    if v_clean:
        if fmt == "space_paren_pad":
            core = f"{series} ({pad_volume_label(v_clean, True)})"
        elif fmt == "tight_paren_pad":
            core = f"{series}({pad_volume_label(v_clean, True)})"
        elif fmt == "space_pad":
            core = f"{series} {pad_volume_label(v_clean, True)}"
        else:
            core = f"{series} {pad_volume_label(v_clean, False)}"
    if keep_suffix:
        parts = []
        ed = str(edition or "").strip()
        if ed and ed != "普通版":
            parts.append(ed)
        if re.search(r"[（(\[]\s*完\s*[）)\]]|\s完\s*$", str(orig_title or "")):
            if "完" not in parts:
                parts.append("完")
        if parts:
            core = f"{core} {' '.join(parts)}"
    return core.strip()


def is_signed_book_title(title: str) -> bool:
    """
    嚴格偵測書名是否含明確親筆簽名標記：
    - 命中：直筆サイン入(り)、直筆サイン、サイン本、サイン入り、親筆簽名、簽名本、簽名書、簽名版
    - 排除：複製サイン、印刷サイン、複製簽、印刷簽、サイン本抽選(応募)、サイン会応募用、応募用、当選者用、抽選
      （若同時出現【当選者用】與【直筆サイン入り】，仍依明確親筆簽名標記回傳 True）
    """
    raw = unicodedata.normalize("NFKC", str(title or "")).strip()
    if not raw:
        return False
    masked = SIGNED_TITLE_EXCLUDE_RE.sub(" ", raw)
    return bool(SIGNED_TITLE_DETECT_RE.search(masked))


def extract_signed_title_cleanup(title: str) -> Dict[str, Any]:
    """
    v5.1.0：統一解析並清理書名中的明確親筆簽名標記（支援純括號、複合括號活動名、無括號前／尾綴）：
    回傳：
      - is_signed (bool): 是否命中明確親筆簽名規則（嚴格排除抽選／複製簽／当選者用）
      - clean_title (str): 清理簽名標記後的乾淨書名（絕不誤刪【当選者用】或【複製サイン入り】）
      - event_note (str): 若屬複合括號（如【第6回秋葉原超同人祭+サイン本】），擷取出的活動名稱供寫入 M 備註
    """
    raw = str(title or "").strip()
    if not raw or not is_signed_book_title(raw):
        return {"is_signed": False, "clean_title": raw, "event_note": ""}

    cleaned = raw
    event_parts = []

    # 1. 先剝除純括號簽名標記（如【サイン本】、【直筆サイン入り】、(簽名版)）
    cleaned = SIGNED_TITLE_STRIP_RE.sub(" ", cleaned)

    # 2. 再處理複合括號（如【第6回秋葉原超同人祭+サイン本】），排除含抽選／複製簽之括號
    def _compound_repl(m: re.Match) -> str:
        whole = m.group(0)
        if SIGNED_TITLE_EXCLUDE_RE.search(whole):
            return whole
        pre = str(m.group(1) or "").strip(" +＋・･/／-－\u3000")
        post = str(m.group(2) or "").strip(" +＋・･/／-－\u3000")
        joined = " ".join([x for x in (pre, post) if x]).strip()
        if joined:
            event_parts.append(joined)
        return " "

    cleaned = SIGNED_TITLE_COMPOUND_BRACKET_RE.sub(_compound_repl, cleaned)

    # 3. 最後清理開頭／結尾／集數前的無括號簽名標記（確認未被複製／印刷排除）
    if is_signed_book_title(cleaned):
        cleaned = SIGNED_TITLE_BARE_START_RE.sub("", cleaned)
        cleaned = SIGNED_TITLE_BARE_END_RE.sub("", cleaned)
        cleaned = SIGNED_TITLE_BARE_BEFORE_VOL_RE.sub(" ", cleaned)

    cleaned = re.sub(r"([】』」])\s+", r"\1", cleaned)
    cleaned = re.sub(r"\s{2,}", " ", cleaned).strip()
    event_note = " / ".join(dict.fromkeys([e for e in event_parts if e]))
    return {
        "is_signed": True,
        "clean_title": cleaned or raw,
        "event_note": event_note,
    }


def strip_signed_title_markers(title: str) -> str:
    """
    移除書名中的明確親筆簽名標記（純括號、複合括號活動名、無括號前／尾綴），
    絕不誤刪【当選者用】或【複製サイン入り】等排除字樣。
    """
    return str(extract_signed_title_cleanup(title)["clean_title"])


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


def export_note_tag_rules() -> Dict[str, Any]:
    """輸出供 RuleEngine.export_manifest() 使用的統一備註結構化標籤規則（引用 core/normalizer.py 唯一真相源，無循環匯入）。"""
    from core.normalizer import NOTE_TAG_EVENT_PATTERN, NOTE_TAG_FINISHED_DATE_PATTERN

    return {
        "finished_date_regex": NOTE_TAG_FINISHED_DATE_PATTERN,
        "event_note_regex": NOTE_TAG_EVENT_PATTERN,
    }


def export_book_flag_rules() -> Dict[str, Any]:
    """輸出供 RuleEngine.export_manifest() 使用的統一書籍狀態旗標註冊表與正則規則。"""
    return {
        "display_policy": BOOK_FLAG_DISPLAY_POLICY,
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
        "signed_compound_strip_regex": SIGNED_TITLE_COMPOUND_BRACKET_PATTERN,
        "signed_bare_start_regex": SIGNED_TITLE_BARE_START_PATTERN,
        "signed_bare_end_regex": SIGNED_TITLE_BARE_END_PATTERN,
        "signed_bare_before_vol_regex": SIGNED_TITLE_BARE_BEFORE_VOL_PATTERN,
    }


def render_book_rules_js(*, target: str = "desktop") -> str:
    """
    v5.1.17：由唯一真相源 core/rules/title.py 自動產出跨端共用規則模組 JS：
    - target="desktop": 產出獨立檔 web/js/book_rules.js（掛載 window.BTBookRules）
    - target="mobile":  產出注入 mobile_src/state.js 的 BOOK_RULES 同步區塊（再編譯進 gas/Code.gs）
    確保桌面端、手機端與後端 Python 在「簽名書嚴格只認 Y 欄」、「書名親簽偵測與清理」、
    「完結判定」與「集數格式化組裝」100% 單一真相源零重複手寫。
    """
    cfg_json = json.dumps(
        {
            "display_policy": BOOK_FLAG_DISPLAY_POLICY,
            "signed_detect_regex": SIGNED_TITLE_DETECT_PATTERN,
            "signed_exclude_regex": SIGNED_TITLE_EXCLUDE_PATTERN,
            "signed_strip_regex": SIGNED_TITLE_STRIP_PATTERN,
            "signed_compound_strip_regex": SIGNED_TITLE_COMPOUND_BRACKET_PATTERN,
            "signed_bare_start_regex": SIGNED_TITLE_BARE_START_PATTERN,
            "signed_bare_end_regex": SIGNED_TITLE_BARE_END_PATTERN,
            "signed_bare_before_vol_regex": SIGNED_TITLE_BARE_BEFORE_VOL_PATTERN,
            "final_volume_regex": (
                r"(?:\(\s*\d+\s*\)\s*完|\(\s*\d+\s*完\s*\)|\d+\s*完(?:\s|$|【|\[|\()"
                r"|\(\s*完\s*\)|【\s*完\s*】|\[\s*完\s*\]|\(\s*全\s*\)|【\s*全\s*】|\[\s*全\s*\]"
                r"|全[一1][冊册卷]|\bEND\b|完結|最終卷|最終回)"
            ),
        },
        ensure_ascii=False,
        indent=2,
    )
    body = f"""const BT_BOOK_RULES_CFG = {cfg_json};

const _BT_SIGNED_EX_RE = new RegExp(BT_BOOK_RULES_CFG.signed_exclude_regex, "gi");
const _BT_SIGNED_DET_RE = new RegExp(BT_BOOK_RULES_CFG.signed_detect_regex, "i");
const _BT_SIGNED_STRIP_RE = new RegExp(BT_BOOK_RULES_CFG.signed_strip_regex, "gi");
const _BT_SIGNED_COMP_RE = new RegExp(BT_BOOK_RULES_CFG.signed_compound_strip_regex, "gi");
const _BT_SIGNED_START_RE = new RegExp(BT_BOOK_RULES_CFG.signed_bare_start_regex, "i");
const _BT_SIGNED_END_RE = new RegExp(BT_BOOK_RULES_CFG.signed_bare_end_regex, "i");
const _BT_SIGNED_BVOL_RE = new RegExp(BT_BOOK_RULES_CFG.signed_bare_before_vol_regex, "gi");
const _BT_FINAL_VOL_RE = new RegExp(BT_BOOK_RULES_CFG.final_volume_regex, "i");

function _btNormalizeSignedVal(v) {{
  if (v === true) return "是";
  const s = String(v == null ? "" : v).normalize("NFKC").trim().toLowerCase();
  if (s === "是" || s === "true" || s === "1" || s === "yes" || s === "y" || s === "signed" || s === "簽名" || s === "簽名書" || s === "簽名本" || s === "已簽名" || s === "直筆簽名") {{
    return "是";
  }}
  return "";
}}

function _btNormalizeCompletedVal(v) {{
  if (v === true) return "是";
  const s = String(v == null ? "" : v).normalize("NFKC").trim().toLowerCase();
  if (s === "是" || s === "true" || s === "1" || s === "yes" || s === "y" || s === "完結" || s === "完" || s === "全" || s === "completed") {{
    return "是";
  }}
  return "";
}}

function btIsConfirmedSigned(row) {{
  if (!row || typeof row !== "object") return false;
  const colV = row["簽名書"] !== undefined ? row["簽名書"] : row.signed_book;
  if (_btNormalizeSignedVal(colV) === "是") return true;
  if (row._tags && row._tags.is_signed === true) return true;
  return false;
}}

function btIsConfirmedCompleted(rowOrTitle) {{
  let raw = "";
  if (rowOrTitle && typeof rowOrTitle === "object") {{
    const colV = rowOrTitle["完結"] !== undefined ? rowOrTitle["完結"] : rowOrTitle.completed_book;
    if (_btNormalizeCompletedVal(colV) === "是") return true;
    if (rowOrTitle._tags && rowOrTitle._tags.is_completed === true) return true;
    raw = String(rowOrTitle["書名"] || rowOrTitle.title || "").trim();
  }} else {{
    raw = String(rowOrTitle || "").trim();
  }}
  if (!raw) return false;
  return _BT_FINAL_VOL_RE.test(raw.normalize("NFKC"));
}}

function btDetectSignedTitle(rawTitle) {{
  const raw = String(rawTitle || "").normalize("NFKC").trim();
  if (!raw) return false;
  return _BT_SIGNED_DET_RE.test(raw.replace(_BT_SIGNED_EX_RE, " "));
}}

function btExtractSignedCleanup(rawTitle) {{
  const raw = String(rawTitle || "").trim();
  if (!raw || !btDetectSignedTitle(raw)) {{
    return {{ is_signed: false, clean_title: raw, event_note: "" }};
  }}
  let cleaned = raw.replace(_BT_SIGNED_STRIP_RE, " ");
  const eventParts = [];
  cleaned = cleaned.replace(_BT_SIGNED_COMP_RE, function (whole, pre, post) {{
    if (new RegExp(BT_BOOK_RULES_CFG.signed_exclude_regex, "i").test(whole)) return whole;
    const trimRe = /^[\\s+＋・･/／\\-－\\u3000]+|[\\s+＋・･/／\\-－\\u3000]+$/g;
    const p1 = String(pre || "").replace(trimRe, "");
    const p2 = String(post || "").replace(trimRe, "");
    const joined = [p1, p2].filter(Boolean).join(" ").trim();
    if (joined && eventParts.indexOf(joined) < 0) eventParts.push(joined);
    return " ";
  }});
  if (btDetectSignedTitle(cleaned)) {{
    cleaned = cleaned.replace(_BT_SIGNED_START_RE, "");
    cleaned = cleaned.replace(_BT_SIGNED_END_RE, "");
    cleaned = cleaned.replace(_BT_SIGNED_BVOL_RE, " ");
  }}
  cleaned = cleaned.replace(/([】』」])\\s+/g, "$1").replace(/\\s{{2,}}/g, " ").trim();
  return {{
    is_signed: true,
    clean_title: cleaned || raw,
    event_note: eventParts.join(" / "),
  }};
}}

function btStripSignedMarkers(rawTitle) {{
  return btExtractSignedCleanup(rawTitle).clean_title;
}}

function btPadVolumeLabel(volRaw, padZero) {{
  const s = String(volRaw || "").trim();
  if (!s || s === "全" || !padZero) return s;
  const m = s.match(/^(\\d+)(\\.\\d+)?(.*)$/);
  if (m) {{
    const num = parseInt(m[1], 10);
    const pfx = (num >= 1 && num <= 9) ? ("0" + num) : String(num);
    return pfx + (m[2] || "") + (m[3] || "");
  }}
  return s;
}}

function btBuildNormalizedTitle(seriesName, volRaw, edition, origTitle, fmt, keepSuffix) {{
  const series = String(seriesName || "").trim();
  if (!series) return String(origTitle || "").trim();
  const vClean = String(volRaw || "").trim();
  let core = series;
  if (vClean) {{
    if (fmt === "space_paren_pad") {{
      core = series + " (" + btPadVolumeLabel(vClean, true) + ")";
    }} else if (fmt === "tight_paren_pad") {{
      core = series + "(" + btPadVolumeLabel(vClean, true) + ")";
    }} else if (fmt === "space_pad") {{
      core = series + " " + btPadVolumeLabel(vClean, true);
    }} else {{
      core = series + " " + btPadVolumeLabel(vClean, false);
    }}
  }}
  if (keepSuffix) {{
    const parts = [];
    const ed = String(edition || "").trim();
    if (ed && ed !== "普通版") parts.push(ed);
    if (/[（(\\[]\\s*完\\s*[）)\\]]|\\s完\\s*$/.test(String(origTitle || ""))) {{
      if (parts.indexOf("完") < 0) parts.push("完");
    }}
    if (parts.length) core = core + " " + parts.join(" ");
  }}
  return core.trim();
}}
"""
    if target == "mobile":
        return (
            "// AUTO-GENERATED FROM core/rules/title.py — 請勿手改，修改規則請改 core/rules/title.py 後執行 python scripts/build_gas.py\n"
            + body.strip()
        )
    return (
        "/* AUTO-GENERATED FROM core/rules/title.py — 請勿手改，修改規則請改 core/rules/title.py 後執行 python scripts/build_gas.py */\n"
        "(function (global) {\n"
        "  \"use strict\";\n"
        + "\n".join("  " + ln if ln else "" for ln in body.strip().splitlines())
        + "\n\n"
        "  global.BTBookRules = {\n"
        "    CONFIG: BT_BOOK_RULES_CFG,\n"
        "    displayPolicy: BT_BOOK_RULES_CFG.display_policy,\n"
        "    normalizeSignedVal: _btNormalizeSignedVal,\n"
        "    normalizeCompletedVal: _btNormalizeCompletedVal,\n"
        "    isConfirmedSigned: btIsConfirmedSigned,\n"
        "    isConfirmedCompleted: btIsConfirmedCompleted,\n"
        "    detectSignedTitle: btDetectSignedTitle,\n"
        "    extractSignedCleanup: btExtractSignedCleanup,\n"
        "    stripSignedMarkers: btStripSignedMarkers,\n"
        "    padVolumeLabel: btPadVolumeLabel,\n"
        "    buildNormalizedTitle: btBuildNormalizedTitle,\n"
        "  };\n"
        "})(typeof window !== \"undefined\" ? window : globalThis);\n"
    )


def validate_isbn_check_digit(raw_isbn: Any) -> Dict[str, Any]:
    """
    v5.1.12：統一 ISBN 校驗規則（單一真相源）：
    - 空白：視為無碼（ok=True, kind="empty"），不誤報。
    - 非 ISBN 商品條碼（例如台灣 471 開頭條碼、日本 49/45 開頭 JAN 碼或同人站編號）：
      自動放行（ok=True, kind="non_isbn_barcode"），絕不誤報為 ISBN 格式異常。
    - 978 / 979 開頭 13 碼 ISBN 與 10 碼 ISBN：嚴格驗證校驗碼，抓出誤植或打錯字。
    """
    raw = unicodedata.normalize("NFKC", str(raw_isbn or "")).strip()
    if not raw:
        return {"ok": True, "kind": "empty", "clean": "", "reason": ""}
    clean = re.sub(r"[\s\-－_]+", "", raw).upper()
    if not clean:
        return {"ok": True, "kind": "empty", "clean": "", "reason": ""}

    # 放行常見非 ISBN 商品條碼（471 台灣商品碼 / 45, 49 日本 JAN 碼 / 純數字非 978,979 之 8~13 碼）
    if re.fullmatch(r"\d{13}", clean) and not clean.startswith(("978", "979")):
        return {"ok": True, "kind": "non_isbn_barcode", "clean": clean, "reason": ""}
    if re.fullmatch(r"(?:471|49|45)\d{5,11}", clean):
        return {"ok": True, "kind": "non_isbn_barcode", "clean": clean, "reason": ""}

    # ISBN-13（978 / 979 開頭）
    if clean.startswith(("978", "979")):
        if not re.fullmatch(r"\d{13}", clean):
            return {
                "ok": False,
                "kind": "isbn13_length",
                "clean": clean,
                "reason": f"ISBN-13 位數異常（目前 {len(clean)} 碼，應為 13 碼純數字）",
            }
        total = sum(int(ch) * (1 if i % 2 == 0 else 3) for i, ch in enumerate(clean[:12]))
        expected = (10 - (total % 10)) % 10
        if int(clean[12]) != expected:
            return {
                "ok": False,
                "kind": "isbn13_checksum",
                "clean": clean,
                "reason": f"ISBN-13 校驗碼錯誤（末碼為 {clean[12]}，應為 {expected}，疑打錯字）",
            }
        return {"ok": True, "kind": "isbn13", "clean": clean, "reason": ""}

    # ISBN-10（9 碼數字 ＋ 末碼 0-9 或 X）
    if re.fullmatch(r"\d{9}[\dX]", clean):
        total = sum((10 if ch == "X" else int(ch)) * (10 - i) for i, ch in enumerate(clean))
        if total % 11 != 0:
            return {
                "ok": False,
                "kind": "isbn10_checksum",
                "clean": clean,
                "reason": "ISBN-10 校驗碼錯誤（疑打錯字）",
            }
        return {"ok": True, "kind": "isbn10", "clean": clean, "reason": ""}

    # 若混入異常字元或 11/12 碼純數字，提示格式異常
    if re.fullmatch(r"\d{11,12}", clean) or re.fullmatch(r"\d{14,}", clean):
        return {
            "ok": False,
            "kind": "isbn_length",
            "clean": clean,
            "reason": f"ISBN 位數異常（目前 {len(clean)} 碼，標準為 10 或 13 碼）",
        }
    return {"ok": True, "kind": "non_isbn_barcode", "clean": clean, "reason": ""}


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
    "BOOK_FLAG_DISPLAY_POLICY",
    "BOOK_FLAG_FIELDS",
    "SIGNED_TITLE_BARE_BEFORE_VOL_PATTERN",
    "SIGNED_TITLE_BARE_END_PATTERN",
    "SIGNED_TITLE_BARE_START_PATTERN",
    "SIGNED_TITLE_COMPOUND_BRACKET_PATTERN",
    "SIGNED_TITLE_DETECT_PATTERN",
    "SIGNED_TITLE_DETECT_RE",
    "SIGNED_TITLE_EXCLUDE_PATTERN",
    "SIGNED_TITLE_EXCLUDE_RE",
    "SIGNED_TITLE_STRIP_PATTERN",
    "SIGNED_TITLE_STRIP_RE",
    "build_normalized_title",
    "evaluate_title",
    "export_book_flag_rules",
    "extract_signed_title_cleanup",
    "is_confirmed_completed_book",
    "is_confirmed_signed_book",
    "is_final_volume_title",
    "is_signed_book_title",
    "normalize_completed_flag",
    "normalize_publisher",
    "normalize_rating",
    "normalize_search_text",
    "normalize_signed_flag",
    "pad_volume_label",
    "parse_book_title",
    "render_book_rules_js",
    "resolve_book_flag_updates",
    "strip_signed_title_markers",
    "validate_isbn_check_digit",
]
