"""
書名正規化、集數解析與版本辨識引擎（專為台灣漫畫／輕小說設計）

核心能力：
1. NFKC 全形／半形統一（０-９ -> 0-9、（） -> ()、空白與 Tab 清理）
2. 精準辨識集數：(01), (1), （１）, 第13集, Vol.13, (4)〈上〉, (上)/(下), (全), 12.5, 缺括號 (03 等
3. 辨識特裝版／限定版／首刷附錄版等特殊版本，支援「普通版跨書店去重、特裝版獨立保留」
4. 產生標準化 series_key 與 book_key，支援正確數值排序（1, 2, ..., 9, 10, 11 而非 1, 10, 2）
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, asdict
from typing import Any, Dict, List, Optional, Tuple


# 書名前綴分類／行銷標籤（比對系列時移除）
LEADING_TAG_RE = re.compile(
    r"^(?:\s*[\[\(【（〈《]\s*(?:小說|輕小說|漫畫|限定版-買斷|限定版|特裝版|首刷限定版|首刷附錄版|新裝版|完|預購|電子書)\s*[\]\)】）〉》]\s*)+"
)

# 特殊版本關鍵字（越長的放前面以優先匹配）
SPECIAL_EDITION_PATTERNS = [
    r"會場限定特裝版",
    r"首刷限定特裝版",
    r"豪華首刷限定版",
    r"豪華特裝版",
    r"豪華限定版",
    r"會場特裝版",
    r"會場限定版",
    r"漫博限定版",
    r"動漫節限定版",
    r"書展限定版",
    r"限定特裝版",
    r"通路特裝版",
    r"首刷書盒版",
    r"首刷特裝版",
    r"首刷限定版",
    r"首刷附錄版",
    r"首刷特別版",
    r"雙書限定通路特典版",
    r"限定通路特典版",
    r"通路特典版",
    r"限定版-買斷",
    r"特裝版",
    r"限定版",
    r"特別版",
    r"特典版",
    r"附錄版",
    r"典藏版",
    r"愛藏版",
    r"完全版",
    r"盒裝版",
    r"精裝版",
    r"附書卡",
    r"首刷限定",
    r"附小冊子",
    r"同人誌",
]

SPECIAL_EDITION_RE = re.compile(
    r"(?:[\(\[【（〈]\s*)?(" + "|".join(SPECIAL_EDITION_PATTERNS) + r")(?:\s*[\)\]】）〉])?",
    re.IGNORECASE,
)

# 輔助子卷：上／中／下／前／後／前編／後編／前篇／後篇／上下卷／完
SUB_PART_MAP = {
    "上": 0.1,
    "前": 0.1,
    "上卷": 0.1,
    "上巻": 0.1,
    "前篇": 0.1,
    "前編": 0.1,
    "中": 0.2,
    "中卷": 0.2,
    "中巻": 0.2,
    "中篇": 0.2,
    "中編": 0.2,
    "下": 0.3,
    "後": 0.3,
    "下卷": 0.3,
    "下巻": 0.3,
    "後篇": 0.3,
    "後編": 0.3,
    "完": 0.0,
}

# 圈號數字 ①～⑳（保留原始字元對照，避免 NFKC 轉數字後若後方接【會場】標籤而漏判）
CIRCLED_NUM_MAP = {chr(0x2460 + i): i + 1 for i in range(20)}
_CIRCLED_NUM_RE = re.compile("([" + "".join(CIRCLED_NUM_MAP.keys()) + "])")

# 羅馬數字集數對照表（NFKC 正規化會自動將全形 Ⅰ~Ⅹ 轉為半形 I~X）
ROMAN_TO_INT = {
    "I": 1, "II": 2, "III": 3, "IV": 4, "V": 5,
    "VI": 6, "VII": 7, "VIII": 8, "IX": 9, "X": 10,
}
INT_TO_ROMAN = {v: k for k, v in ROMAN_TO_INT.items()}


def int_to_roman(num: int) -> str:
    return INT_TO_ROMAN.get(int(num), "")

# 去除非中英日文與數字的字元（產生寬鬆比對 key）
KEY_STRIP_RE = re.compile(r"[^\w\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]+", re.UNICODE)

# 跨網站出版社統一化對照表（依序比對，優先精準關鍵字）
PUBLISHER_ALIAS_RULES: List[Tuple[str, Tuple[str, ...]]] = [
    ("東立", ("東立",)),
    ("台灣角川", ("台灣角川", "臺灣角川", "角川")),
    ("青文", ("青文",)),
    ("台灣東販", ("台灣東販", "臺灣東販", "東販")),
    ("尖端", ("尖端",)),
    ("長鴻", ("長鴻",)),
    ("平心", ("平心",)),
    ("三日月", ("三日月",)),
    ("四季", ("四季",)),
    ("蓋亞", ("蓋亞",)),
    ("威向", ("威向",)),
    ("獨步", ("獨步",)),
    ("皇冠", ("皇冠",)),
    ("春天", ("春天",)),
    ("奇幻基地", ("奇幻基地",)),
    ("大塊文化", ("大塊",)),
    ("臉譜", ("臉譜",)),
    ("時報", ("時報",)),
    ("原動力", ("原動力",)),
    ("知翎", ("知翎",)),
    ("留守番", ("留守番",)),
    ("銘顯", ("銘顯",)),
    ("鮮歡", ("鮮歡",)),
]

PUBLISHER_SUFFIXES = (
    "出版社股份有限公司",
    "出版股份有限公司",
    "文化事業股份有限公司",
    "股份有限公司",
    "出版社有限公司",
    "出版有限公司",
    "有限公司",
    "出版集團",
    "出版事業",
    "出版社",
    "出版",
    "書版",
    "書店",
)


def normalize_publisher(raw_publisher: str) -> str:
    """將各網路書店與舊試算表的出版社寫法統一化（例如：角川/台灣角川股份有限公司 -> 台灣角川）。"""
    if not raw_publisher:
        return ""
    s = normalize_text(str(raw_publisher))
    # 過濾舊表誤填在出版社欄位的勾選記號或無效雜訊（如 V, ?, ✓, -）
    if not s or s.upper() in ("未知", "無", "-", "—", "V", "X", "O", "?", "？", "✓", "✔", "TRUE", "FALSE"):
        return ""
    if len(s) == 1 and not ("\u4e00" <= s <= "\u9fff"):
        return ""
    s_norm = s.replace("臺灣", "台灣")
    for canonical, aliases in PUBLISHER_ALIAS_RULES:
        for alias in aliases:
            if alias in s_norm:
                return canonical
    # 其他未列於對照表者，自動去除常見公司／出版社尾綴保持簡潔一致
    cleaned = s_norm
    for suffix in PUBLISHER_SUFFIXES:
        if cleaned.endswith(suffix) and len(cleaned) > len(suffix):
            cleaned = cleaned[: -len(suffix)].strip()
    return cleaned


def is_final_volume_title(title: str) -> bool:
    """判斷書名是否標示為完結卷或單行本完結（例如 (13)完、(12)END、(完)、【完】、完結、完結篇、最終卷、最終回、以及單行本 (全)／【全】／全一冊）。"""
    s = unicodedata.normalize("NFKC", str(title or "")).strip()
    if not s:
        return False
    if re.search(
        r"(?:\(\s*\d+\s*\)\s*完|\(\s*\d+\s*完\s*\)|\d+\s*完(?:\s|$|【|\[|\()|\(\s*完\s*\)|【\s*完\s*】|\[\s*完\s*\]|\(\s*全\s*\)|【\s*全\s*】|\[\s*全\s*\]|全[一1][冊册卷]|\bEND\b|完結|最終卷|最終回)",
        s,
        re.IGNORECASE,
    ):
        return True
    return False


def normalize_completed_flag(val: Any) -> str:
    """正規化獨立第 26 欄「Z 完結」值：統一輸出 '是' 或 ''。"""
    s = str(val or "").strip().lower()
    return "是" if s in ("是", "true", "1", "yes", "y", "完", "完結", "全") else ""


_JPY_STORE_RE = re.compile(r"(?:melonbooks|メロンブックス|哈密瓜|toranoana|とらのあな|虎之穴|bookwalker\.jp|booth\.pm|dlsite|comic\s*zin|同人)", re.IGNORECASE)
_TWD_STORE_RE = re.compile(r"(?:博客來|誠品|金石堂|墊腳石|tcsb|東立|台灣角川|青文|尖端|長鴻|台灣東販|讀墨|readmoo|三民|讀冊|taaze|bookwalker\.com\.tw)", re.IGNORECASE)


def is_jpy_book(row_or_dict: Optional[Dict[str, Any]]) -> bool:
    """v4.4.0：判斷單筆書籍價格是否為日幣（¥）計價（哈密瓜、虎之穴、日本站點或價格含 ¥／円）。"""
    if not isinstance(row_or_dict, dict):
        return False
    store = str(row_or_dict.get("書店來源") or row_or_dict.get("store") or "").strip()
    url = str(row_or_dict.get("連結") or row_or_dict.get("url") or "").strip().lower()
    raw_p = f"{row_or_dict.get('定價') or row_or_dict.get('list_price') or ''} {row_or_dict.get('優惠價') or row_or_dict.get('sale_price') or ''}"
    if any(sym in raw_p for sym in ("¥", "￥", "円", "JPY", "jpy")):
        return True
    if any(dom in url for dom in ("melonbooks.co.jp", "toranoana.jp", "bookwalker.jp", "booth.pm", "dlsite.com", "amazon.co.jp")):
        return True
    if _JPY_STORE_RE.search(store) and not _TWD_STORE_RE.search(store):
        return True
    return False


def get_row_series_name(
    row: Optional[Dict[str, Any]],
    series_aliases: Optional[Dict[str, str]] = None,
) -> Tuple[str, str]:
    """
    v4.4.0：統一取得書籍的「系列名」與正規化鍵 `(series_name, series_key)`：
    1. 最高優先：採用表單獨立第 24 欄 `X 系列名`（`row["系列名"]` / `row["series_name"]`），徹底與書名分離。
    2. 次順位：若欄位尚未填寫，以 `parse_book_title(書名)` 精準拆解。
    3. 兩者皆統一套用 `series_aliases` 別名轉換。
    """
    if not isinstance(row, dict):
        return "", ""
    explicit = str(row.get("系列名") or row.get("series_name") or "").strip()
    if explicit:
        canon = resolve_series_alias(explicit, series_aliases)
        sk = make_series_key(canon or explicit)
        return (canon or explicit), sk
    title = str(row.get("書名") or row.get("title") or "").strip()
    if not title:
        return "", ""
    parsed = parse_book_title(title)
    canon = resolve_series_alias(parsed.series_name, series_aliases)
    sk = make_series_key(canon) if canon != parsed.series_name else parsed.series_key
    return (canon or parsed.series_name), sk


def resolve_series_alias(series_name: str, series_aliases: Optional[Dict[str, str]] = None) -> str:
    """依使用者設定的 series_aliases 將異名／副標系列正規化為統一主系列名。"""
    s = str(series_name or "").strip()
    if not s or not isinstance(series_aliases, dict) or not series_aliases:
        return s
    s_low = s.lower()
    s_sk = parse_book_title(s).series_key
    for alias, canonical in series_aliases.items():
        a = str(alias or "").strip()
        c = str(canonical or "").strip()
        if not a or not c:
            continue
        if a.lower() == s_low or (s_sk and parse_book_title(a).series_key == s_sk):
            return c
    return s


_TAG_LOAN_RE = re.compile(r"\[借出:([^|\]]+)\|([^\]]*)\]")
_TAG_READ_RE = re.compile(r"\[(未看|閱讀中|已讀|已看)\]")
_TAG_RATING_RE = re.compile(r"\[★([0-5](?:\.5)?)\]")
_TAG_LOC_RE = re.compile(r"\[櫃:([^\]]+)\]")
_TAG_COND_RE = re.compile(r"\[書況:([^\]]+)\]")
_TAG_CAT_RE = re.compile(r"\[分類:([^\[\]\r\n]+)\]")
# v5.1.0 / v5.1.6：完讀日期標籤與活動標籤唯一真相源（由 core/rules/title.py 匯出至 rules_manifest.note_tags）
NOTE_TAG_FINISHED_DATE_PATTERN = r"\[完讀[:：]\s*(\d{4}-\d{2}-\d{2})\s*\]"
NOTE_TAG_EVENT_PATTERN = r"\[活動[:：]\s*([^\[\]\r\n]+)\]"
_TAG_FINISHED_RE = re.compile(NOTE_TAG_FINISHED_DATE_PATTERN)
_TAG_EVENT_RE = re.compile(NOTE_TAG_EVENT_PATTERN)
_READ_CN_TO_CODE = {"未看": "unread", "閱讀中": "reading", "已讀": "read", "已看": "read"}
_READ_CODE_TO_CN = {"unread": "未看", "reading": "閱讀中", "read": "已讀"}
_CAT_CN_TO_CODE = {"輕小說": "novel", "小說": "novel", "漫畫": "manga", "同人本": "doujin", "同人": "doujin"}
_CAT_CODE_TO_CN = {"novel": "輕小說", "manga": "漫畫", "doujin": "同人本"}


def normalize_book_category_value(raw: Any) -> str:
    """將書籍分類代碼或名稱標準化：內建映射為 novel/manga/doujin，自訂分類保留原中文／文字名稱，auto/空值回傳 ''。"""
    s = str(raw or "").replace("[", "").replace("]", "").replace("\r", "").replace("\n", "").strip()
    if not s:
        return ""
    low = s.lower()
    if low in ("auto", "all"):
        return ""
    if low in ("novel", "manga", "doujin"):
        return low
    if s in _CAT_CN_TO_CODE:
        return _CAT_CN_TO_CODE[s]
    return s[:24]


def parse_book_note_tags(note: str) -> Dict[str, Any]:
    """解析備註欄內的結構化標籤（零破壞 26 欄結構，與 [電子書]、[借出:對象|日期]、[分類:...] 完美並存）。"""
    raw = str(note or "")
    is_ebook = "[電子書]" in raw
    m_loan = _TAG_LOAN_RE.search(raw)
    loan = {"borrower": m_loan.group(1).strip(), "date": m_loan.group(2).strip()} if m_loan else None
    m_read = _TAG_READ_RE.search(raw)
    read_status = _READ_CN_TO_CODE.get(m_read.group(1), "") if m_read else ""
    m_rate = _TAG_RATING_RE.search(raw)
    rating: float = 0.0
    if m_rate:
        try:
            rv = float(m_rate.group(1))
            if 0.5 <= rv <= 5.0:
                rating = round(rv * 2.0) / 2.0
        except Exception:
            rating = 0.0
    m_loc = _TAG_LOC_RE.search(raw)
    location = m_loc.group(1).strip() if m_loc else ""
    m_cond = _TAG_COND_RE.search(raw)
    condition = m_cond.group(1).strip() if m_cond else ""
    m_cat = _TAG_CAT_RE.search(raw)
    book_category = normalize_book_category_value(m_cat.group(1)) if m_cat else ""
    m_fin = _TAG_FINISHED_RE.search(raw)
    finished_date = m_fin.group(1).strip() if m_fin else ""
    m_ev = _TAG_EVENT_RE.search(raw)
    event_name = m_ev.group(1).strip() if m_ev else ""

    clean = raw
    for pat in (_TAG_LOAN_RE, _TAG_READ_RE, _TAG_RATING_RE, _TAG_LOC_RE, _TAG_COND_RE, _TAG_CAT_RE, _TAG_FINISHED_RE, _TAG_EVENT_RE):
        clean = pat.sub("", clean)
    clean = clean.replace("[電子書]", "")
    clean = re.sub(r"\s+", " ", clean).strip()
    return {
        "is_ebook": is_ebook,
        "loan": loan,
        "read_status": read_status,
        "rating": int(rating) if rating.is_integer() else rating,
        "location": location,
        "condition": condition,
        "book_category": book_category,
        "finished_date": finished_date,
        "event_name": event_name,
        "clean_note": clean,
    }


def parse_loan_column(raw: str) -> Optional[Dict[str, str]]:
    """解析 v4.0.0 獨立「借閱狀態」欄位（支援 '對象 | YYYY-MM-DD' 與舊 '[借出:對象|日期]' 格式）。"""
    s = str(raw or "").strip()
    if not s:
        return None
    m = _TAG_LOAN_RE.search(s)
    if m:
        return {"borrower": m.group(1).strip(), "date": m.group(2).strip()}
    if "|" in s:
        parts = s.split("|", 1)
        b = parts[0].strip()
        d = parts[1].strip()
        return {"borrower": b, "date": d} if b else None
    return {"borrower": s, "date": ""}


def format_loan_column(borrower: str, date_str: str = "") -> str:
    """格式化 v4.0.0 獨立「借閱狀態」欄位文字。"""
    b = str(borrower or "").replace("|", "").strip()
    if not b:
        return ""
    d = str(date_str or "").strip()
    return f"{b} | {d}" if d else b


def extract_row_structured_fields(row: Dict[str, Any]) -> Dict[str, Any]:
    """
    v4.0.0：統一讀取書籍的結構化欄位。
    最優先讀取 23 欄獨立欄位（載體類型／閱讀進度／個人評分／書櫃位置／書況／借閱狀態／社團／系統ID），
    若舊資料尚未遷移則自動相容退回解析「備註」欄的舊版中括號標籤！
    """
    note_raw = str(row.get("備註") or "")
    legacy = parse_book_note_tags(note_raw)

    # 1. 載體類型（實體書 / 電子書 / 實體+電子）
    mt_raw = str(row.get("載體類型") or "").strip()
    mt_low = mt_raw.lower()
    if mt_raw in ("實體+電子", "雙版本", "雙版") or mt_low in ("dual", "both", "physical+ebook"):
        media_type = "實體+電子"
    elif mt_raw in ("實體書", "實體", "physical"):
        media_type = "實體書"
    elif mt_raw in ("電子書", "電子", "ebook"):
        media_type = "電子書"
    elif legacy["is_ebook"]:
        media_type = "電子書"
    else:
        media_type = ""

    # 2. 閱讀進度（unread / reading / read）
    rs_raw = str(row.get("閱讀進度") or "").strip()
    rs_low = rs_raw.lower()
    if rs_raw in _READ_CN_TO_CODE:
        read_status = _READ_CN_TO_CODE[rs_raw]
    elif rs_low in ("unread", "reading", "read"):
        read_status = rs_low
    else:
        read_status = legacy["read_status"]

    # 3. 個人評分（v5.1.0：支援 0.5～5.0 半星評分）
    rating: Any = 0
    rt_raw = row.get("個人評分")
    if rt_raw not in (None, ""):
        try:
            rv = float(str(rt_raw).replace("★", "").replace("☆", "").strip())
            if 0.5 <= rv <= 5.0:
                rv = round(rv * 2.0) / 2.0
                rating = int(rv) if rv.is_integer() else rv
        except Exception:
            pass
    if rating == 0:
        rating = legacy["rating"]

    # 4. 書櫃位置／書況／借閱狀態／社團／系統ID／閱讀心得（v5.1.0 第 29 欄 AC）
    location = str(row.get("書櫃位置") or "").strip() or legacy["location"]
    condition = str(row.get("書況") or "").strip() or legacy["condition"]
    loan = parse_loan_column(str(row.get("借閱狀態") or "")) or legacy["loan"]
    circle = str(row.get("社團") or "").strip()
    record_id = str(row.get("系統ID") or row.get("record_id") or "").strip()
    cover_url = str(row.get("封面網址") or row.get("image_url") or "").strip()
    reading_note = str(row.get("閱讀心得") or row.get("reading_note") or "").strip()

    return {
        "media_type": media_type,
        "is_dual": media_type == "實體+電子",
        "is_physical": media_type in ("實體書", "實體+電子"),
        "is_ebook": media_type in ("電子書", "實體+電子"),
        "read_status": read_status,
        "read_label": _READ_CODE_TO_CN.get(read_status, ""),
        "rating": rating,
        "location": location,
        "condition": condition,
        "loan": loan,
        "circle": circle,
        "record_id": record_id,
        "series_name": str(row.get("系列名") or row.get("series_name") or "").strip(),
        "signed_book": "是" if str(row.get("簽名書") or row.get("signed_book") or "").strip().lower() in ("是", "true", "1", "yes", "y", "簽名", "簽名書") else "",
        "is_signed": str(row.get("簽名書") or row.get("signed_book") or "").strip().lower() in ("是", "true", "1", "yes", "y", "簽名", "簽名書"),
        "completed_book": normalize_completed_flag(row.get("完結") or row.get("completed_book") or ""),
        "is_completed": bool(
            normalize_completed_flag(row.get("完結") or row.get("completed_book") or "")
            or is_final_volume_title(str(row.get("書名") or row.get("title") or ""))
        ),
        "finished_date": legacy["finished_date"],
        "event_name": legacy["event_name"],
        "reading_note": reading_note,
        "is_jpy": is_jpy_book(row),
        "cover_url": cover_url,
        "clean_note": legacy["clean_note"],
    }


def generate_record_id() -> str:
    """產生永久唯一書籍系統識別碼（bt_ + 12 碼 hex）。"""
    import uuid
    return "bt_" + uuid.uuid4().hex[:12]


def append_event_note_tag(note: str, event_name: str) -> str:
    """v5.1.0：將複合簽名括號擷取之活動名稱無破壞附加至 M 備註（[活動：...]），冪等去重絕不覆蓋原備註。"""
    s = str(note or "").strip()
    ev = str(event_name or "").replace("[", "").replace("]", "").strip()
    if not ev:
        return s
    if ev in s:
        return s
    tag = f"[活動:{ev}]"
    return f"{s} {tag}".strip()


def update_book_note_tags(
    note: str,
    *,
    read_status: Optional[str] = None,
    rating: Optional[Any] = None,
    location: Optional[str] = None,
    condition: Optional[str] = None,
    book_category: Optional[str] = None,
    finished_date: Optional[str] = None,
    event_name: Optional[str] = None,
) -> str:
    """精準更新備註欄內的閱讀狀態／半星評分／書櫃位置／書況／分類／完讀日期／活動標籤，完整保留原自訂文字。"""
    s = str(note or "").strip()
    if read_status is not None:
        s = _TAG_READ_RE.sub("", s)
        rs = str(read_status).strip().lower()
        cn = _READ_CODE_TO_CN.get(rs) or (rs if rs in _READ_CN_TO_CODE else "")
        if cn:
            s = f"{s} [{cn}]".strip()
    if rating is not None:
        s = _TAG_RATING_RE.sub("", s)
        try:
            rv = float(rating)
            rv = round(rv * 2.0) / 2.0
        except Exception:
            rv = 0.0
        if 0.5 <= rv <= 5.0:
            rv_str = str(int(rv)) if rv.is_integer() else f"{rv:.1f}"
            s = f"{s} [★{rv_str}]".strip()
    if location is not None:
        s = _TAG_LOC_RE.sub("", s)
        loc = str(location).strip().replace("]", "").replace("[", "")
        if loc:
            s = f"{s} [櫃:{loc}]".strip()
    if condition is not None:
        s = _TAG_COND_RE.sub("", s)
        cond = str(condition).strip().replace("]", "").replace("[", "")
        if cond:
            s = f"{s} [書況:{cond}]".strip()
    if book_category is not None:
        s = _TAG_CAT_RE.sub("", s)
        norm_cat = normalize_book_category_value(book_category)
        if norm_cat:
            cn_cat = _CAT_CODE_TO_CN.get(norm_cat, norm_cat)
            s = f"{s} [分類:{cn_cat}]".strip()
    if finished_date is not None:
        s = _TAG_FINISHED_RE.sub("", s)
        fd = str(finished_date or "").strip()[:10]
        if re.match(r"^\d{4}-\d{2}-\d{2}$", fd):
            s = f"{s} [完讀:{fd}]".strip()
    if event_name is not None:
        s = append_event_note_tag(s, event_name)
    return re.sub(r"\s+", " ", s).strip()


def build_series_history_targets(sheet_state: Optional[Dict[str, Any]]) -> Dict[str, str]:
    """
    從試算表既有書單（待購買清單／電子書待購買清單／已購買清單(新)）歸納各系列的歷史購買版本：
    - 某系列所有已存在集數「全部皆為實體」 -> {series_key: "physical"}
    - 某系列所有已存在集數「全部皆為電子書」 -> {series_key: "ebook"}
    - 曾同時買過實體與電子書（混買） -> 不自動猜測，交回手動釘選或出版社規則
    """
    if not isinstance(sheet_state, dict):
        return {}
    buckets: Dict[str, set] = {}

    def _record(row: Dict[str, Any], target: str) -> None:
        title = str(row.get("書名") or row.get("title") or "").strip()
        if not title:
            return
        sk = parse_book_title(title).series_key
        if not sk:
            return
        buckets.setdefault(sk, set()).add(target)

    for r in (sheet_state.get("wishlist") or []):
        if isinstance(r, dict):
            _record(r, "physical")
    for r in (sheet_state.get("ebook_wishlist") or []):
        if isinstance(r, dict):
            _record(r, "ebook")
    for r in (sheet_state.get("purchased") or []):
        if isinstance(r, dict):
            note = str(r.get("備註") or r.get("note") or "")
            _record(r, "ebook" if "[電子書]" in note else "physical")

    result: Dict[str, str] = {}
    for sk, targets in buckets.items():
        if len(targets) == 1:
            result[sk] = next(iter(targets))
    return result


def _match_series_override(
    series_name: str,
    series_key: str,
    overrides: Optional[Dict[str, str]],
) -> str:
    if not isinstance(overrides, dict) or not overrides:
        return ""
    cand_keys = []
    if series_key:
        cand_keys.append(series_key)
    if series_name:
        pk = parse_book_title(series_name).series_key
        if pk and pk not in cand_keys:
            cand_keys.append(pk)
        s_low = series_name.strip().lower()
        if s_low and s_low not in cand_keys:
            cand_keys.append(s_low)
    if not cand_keys:
        return ""
    for k, v in overrides.items():
        val = str(v or "").strip().lower()
        if val not in ("physical", "ebook"):
            continue
        k_str = str(k or "").strip()
        if not k_str:
            continue
        k_low = k_str.lower()
        k_sk = parse_book_title(k_str).series_key
        if k_low in cand_keys or (k_sk and k_sk in cand_keys):
            return val
    return ""


def classify_purchase_target(
    publisher: str,
    physical_publishers: Optional[List[str]] = None,
    ebook_publishers: Optional[List[str]] = None,
    default_target_sheet: str = "ebook",
    *,
    series_name: str = "",
    series_key: str = "",
    series_target_overrides: Optional[Dict[str, str]] = None,
    series_history_targets: Optional[Dict[str, str]] = None,
    auto_inherit_series_target: bool = False,
    return_reason: bool = False,
):
    """
    三層優先權待購分流引擎（v3.0.0，100% 相容舊版 4 參數呼叫）：
    - 第 1 順位（最高）：series_target_overrides（使用者釘選記憶的系列專屬實體／電子書規則）
    - 第 2 順位（選配）：auto_inherit_series_target=True 且試算表舊書單該系列全為單一版本（不猜混買）
    - 第 3 順位（保底）：雙向出版社分流（physical_publishers -> ebook_publishers -> default_target_sheet）
    """
    eff_sk = series_key or (parse_book_title(series_name).series_key if series_name else "")

    ov = _match_series_override(series_name, eff_sk, series_target_overrides)
    if ov:
        return (ov, "series_override") if return_reason else ov

    if auto_inherit_series_target and eff_sk and isinstance(series_history_targets, dict):
        hist = str(series_history_targets.get(eff_sk) or "").strip().lower()
        if hist in ("physical", "ebook"):
            return (hist, "series_history") if return_reason else hist

    phys_list = physical_publishers if physical_publishers is not None else ["東立"]
    phys_set = {normalize_publisher(p) for p in phys_list if p}
    ebook_set = {normalize_publisher(p) for p in (ebook_publishers or []) if p}
    norm_pub = normalize_publisher(publisher)
    if norm_pub and norm_pub in phys_set:
        res = "physical"
    elif norm_pub and norm_pub in ebook_set:
        res = "ebook"
    else:
        res = "physical" if str(default_target_sheet or "").strip().lower() == "physical" else "ebook"
    return (res, "publisher") if return_reason else res


@dataclass
class ParsedBookTitle:
    raw_title: str
    clean_title: str
    series_name: str
    series_key: str
    volume_num: Optional[float]      # 數值化集數，用於排序與比對（例如 1.0, 4.1, 13.0）
    volume_label: str                # 顯示用集數標籤（例如 "1", "4上", "12.5", "全", ""）
    edition: str                     # "普通版" 或具體版本如 "首刷限定版", "特裝版"
    is_special: bool                 # True 表示特裝／限定／附錄版
    is_ebook: bool                   # True 表示電子書
    book_key: str                    # 唯一比對鍵（區分普通版 vs 特裝版）
    base_volume_key: str             # 不分版本的「系列＋集數」鍵（用於比對是否已購買過該集）

    def to_dict(self) -> dict:
        return asdict(self)


def normalize_text(text: str) -> str:
    """基礎文字清理：NFKC 全形轉半形、去前後空白與 Tab、壓縮多餘空白。"""
    if not text:
        return ""
    # 處理引號與控制字元
    s = text.replace("\u3000", " ").replace("\t", " ").replace("\r", " ").replace("\n", " ")
    s = unicodedata.normalize("NFKC", s)
    s = s.strip().strip('"').strip("'").strip()
    s = re.sub(r"\s+", " ", s)
    return s


def normalize_isbn(raw_isbn: str) -> str:
    """清理並正規化 ISBN-10 / ISBN-13（僅保留 10 或 13 碼有效字元）。"""
    if not raw_isbn:
        return ""
    cleaned = re.sub(r"[^0-9Xx]", "", str(raw_isbn)).upper()
    if len(cleaned) in (10, 13):
        return cleaned
    return ""


def make_series_key(series_name: str) -> str:
    """產生忽略標點符號、全半形差異與大小寫的系列比對鍵。"""
    s = normalize_text(series_name).lower()
    # 常見異體或慣用字微調
    s = s.replace("臺", "台").replace("祕", "秘").replace("徳", "德")
    s = KEY_STRIP_RE.sub("", s)
    return s


def _format_volume_label(vol_num: Optional[float], sub_part: str = "", is_complete: bool = False) -> str:
    if is_complete and vol_num is None:
        return "全"
    if vol_num is None:
        return sub_part or ""
    # 檢查是否有上中下偏移（.1 / .2 / .3 且有 sub_part）
    if sub_part:
        base_int = int(vol_num)
        if base_int == 0:
            return sub_part
        return f"{base_int}{sub_part}"
    if float(vol_num).is_integer():
        return str(int(vol_num))
    return f"{vol_num:g}"


def parse_book_title(raw_title: str) -> ParsedBookTitle:
    """解析一本漫畫／輕小說／同人誌書名，抽出系列名、集數、版本與標準化比對鍵。"""
    # 0. 在 NFKC 正規化前先偵測圈號數字 ①～⑳（例如「書名②【C107】」），轉為明確括號集數避免與尾端標籤混淆
    pre_raw = str(raw_title or "")
    circled_hit_num: Optional[float] = None
    if _CIRCLED_NUM_RE.search(pre_raw):
        def _circled_repl(cm: re.Match) -> str:
            nonlocal circled_hit_num
            v = CIRCLED_NUM_MAP.get(cm.group(1))
            if v is not None:
                circled_hit_num = float(v)
                return f" ({v}) "
            return cm.group(0)
        pre_raw = _CIRCLED_NUM_RE.sub(_circled_repl, pre_raw, count=1)

    clean = normalize_text(raw_title)
    working = normalize_text(pre_raw) if circled_hit_num is not None else clean

    # 1. 偵測是否為電子書
    is_ebook = bool(re.search(r"(?:\(|\[|【|\s)?電子書(?:\)|\]|】)?", working))
    working = re.sub(r"\s*[\(\[【]?\s*電子書\s*[\)\]】]?\s*", " ", working).strip()

    # 2. 偵測特殊版本（限定版／特裝版／首刷附錄版等）
    edition_matches = SPECIAL_EDITION_RE.findall(working)
    if edition_matches:
        # 選最具體（最長）的版本名稱
        edition = max(edition_matches, key=len)
        is_special = True
        working = SPECIAL_EDITION_RE.sub(" ", working)
    else:
        edition = "普通版"
        is_special = False

    # 清理移除版本後可能殘留的複合括號（如 "(完/"、"/完)"、"(/ )"、"()"）
    working = re.sub(r"[\(\[【〈]\s*(?:完|全)?\s*[/／]\s*[\)\]】〉]?", " ", working)
    working = re.sub(r"[\(\[【〈]?\s*[/／]\s*(?:完|全)\s*[\)\]】〉]", " ", working)
    working = re.sub(r"[\(\[【〈]\s*[\)\]】〉]", " ", working)

    # 移除開頭分類標籤（例如 【小說】、【限定版-買斷】）
    working = LEADING_TAG_RE.sub("", working).strip()

    # 移除純 (完) / 【完】 / 完 標記但保留紀錄
    has_complete_tag = False
    if re.search(r"[\(\[〈]\s*全\s*[\)\]〉]", working):
        has_complete_tag = True
        working = re.sub(r"[\(\[〈]\s*全\s*[\)\]〉]", " ", working)
    working = re.sub(r"[\(\[〈]\s*完\s*[\)\]〉]", " ", working)
    working = re.sub(r"\s*[/／]\s*$", "", working).strip()

    # 偵測獨立的 〈上〉/(上)/(前編)/(後篇)/(上巻) 或緊跟在集數括號後的裸字 (10)上 / (03)下
    sub_part = ""
    sub_match = re.search(
        r"[\(\[〈【]\s*(前編|中編|後編|前篇|中篇|後篇|上巻|中巻|下巻|上卷|中卷|下卷|[上中下前後])\s*[\)\]〉】]",
        working,
    )
    if sub_match:
        sub_part = sub_match.group(1)
        working = working[:sub_match.start()] + " " + working[sub_match.end():]
    else:
        bare_sub = re.search(r"(?<=\))\s*([上中下前後])(?:\s|$)", working)
        if bare_sub:
            sub_part = bare_sub.group(1)
            working = working[:bare_sub.start()] + " " + working[bare_sub.end():]
        else:
            # 尾端雙字篇幅（前編／中編／後編／前篇／中篇／後篇／上巻／中巻／下巻／上卷／中卷／下卷）
            tail_sub2 = re.search(r"(?:\s+|(?<=[\u4e00-\u9fff\u3040-\u30ffA-Za-z0-9\)\]】」』]))(前編|中編|後編|前篇|中篇|後篇|上巻|中巻|下巻|上卷|中卷|下卷)\s*$", working)
            if tail_sub2 and tail_sub2.start() >= 2:
                sub_part = tail_sub2.group(1)
                working = working[:tail_sub2.start()].strip()
            else:
                # 尾端獨立單字「上／中／下」（嚴格要求前方有空白或標點／右括號，避免誤拆「地上／以下／天下」）
                tail_sub1 = re.search(r"(?:[\s\-–—・･/／:：]|(?<=[\)\]】」』]))([上中下])\s*$", working)
                if tail_sub1 and tail_sub1.start() >= 2:
                    sub_part = tail_sub1.group(1)
                    working = working[:tail_sub1.start()].strip()

    # 3. 集數辨識（依精準度高到低嘗試）
    volume_num: Optional[float] = None
    vol_span: Optional[Tuple[int, int]] = None
    range_label: str = ""

    # Pattern A0: 合輯區間集數 (13~14) / (13-14)
    range_m = re.search(r"\(\s*0*(\d{1,3})\s*[~～\-–—]\s*0*(\d{1,3})\s*\)", working)
    if range_m:
        v1, v2 = int(range_m.group(1)), int(range_m.group(2))
        if 1 <= v1 < v2 <= 250 and (v2 - v1) <= 10:
            volume_num = float(v1)
            vol_span = range_m.span()
            range_label = f"{v1}~{v2}"

    # Pattern A: (01), (12.5), (03  (含缺右括號情況)
    # 排除像 (暫定)、(有全套...) 等非數字括號，且若有多個括號數字優先取最後一個合理集數（<= 250）
    if volume_num is None:
        paren_matches = list(re.finditer(r"\(\s*(\d{1,3}(?:\.\d)?)\s*(?:\)|$)", working))
        valid_paren = [m for m in paren_matches if float(m.group(1)) <= 250]
        if valid_paren:
            m = valid_paren[-1]
            volume_num = float(m.group(1))
            vol_span = m.span()

    # Pattern B: 第13集 / 第01卷 / 第5冊 / 第2巻 / 其の2 / その3
    if volume_num is None:
        m = re.search(r"(?:第\s*(\d{1,3}(?:\.\d)?)\s*[集卷巻冊話]|(?:其の|その|其ノ)\s*(\d{1,3}(?:\.\d)?))", working)
        if m:
            raw_n = m.group(1) or m.group(2)
            if raw_n and float(raw_n) <= 250:
                volume_num = float(raw_n)
                vol_span = m.span()

    # Pattern B2: 日文／同人單卷尾綴 3巻 / 12巻（排除「全1巻」與多卷合售「1巻&2巻」）
    if volume_num is None and not re.search(r"\d+\s*[巻卷]\s*[&＆+＋・･/／~～\-]\s*\d+\s*[巻卷]", working):
        m = re.search(r"(?<![全第\d])(\d{1,3}(?:\.\d)?)\s*[巻卷](?=\s|$|[\(\[【「『])", working)
        if m and m.start() >= 2 and float(m.group(1)) <= 250:
            volume_num = float(m.group(1))
            vol_span = m.span()

    # Pattern C: Vol.13 / Vol 13 / #13 / Part 2 / Pt.2
    if volume_num is None:
        m = re.search(r"(?:vol\.?\s*|part\.?\s*|pt\.?\s*|#)(\d{1,3}(?:\.\d)?)\b", working, re.IGNORECASE)
        if m and float(m.group(1)) <= 250:
            volume_num = float(m.group(1))
            vol_span = m.span()

    # Pattern C2: 主書名 [空白或直接接中文] 數字 [上中下]: / ~ 副標題
    # 例如「和沒有信徒的女神大人一起攻略異世界 3: 冷血的冰山公主」、「初始攻擊力為零的劍聖譚3~被青梅竹馬...~」、「重組世界Rebuild World 2 下: ...」
    if volume_num is None:
        m = re.search(
            r"(?:(?<=\s)|(?<=[\u4e00-\u9fff\u3040-\u30ff！？。!?]))(\d{1,3}(?:\.\d)?)\s*([上中下前後])?\s*(?:[:：\-–—~～]|\.(?=[^\d]))",
            working,
        )
        if m and m.start() >= 2 and float(m.group(1)) <= 250:
            volume_num = float(m.group(1))
            if m.group(2) and not sub_part:
                sub_part = m.group(2)
            vol_span = m.span()

    # Pattern D: 尾端數字（可選附帶 上/中/下，例如「葬送的芙莉蓮 13」、「重組世界Rebuild World 2 下」）
    if volume_num is None:
        m = re.search(r"(?:(?<=\s)|(?<=[\u4e00-\u9fff\u3040-\u30ff！？。!?.~～]))(\d{1,3}(?:\.\d)?)\s*([上中下前後])?\s*$", working)
        if m and m.start() > 1 and float(m.group(1)) <= 250:
            volume_num = float(m.group(1))
            if m.group(2) and not sub_part:
                sub_part = m.group(2)
            vol_span = m.span()

    # Pattern D2: 書名＋集數＋單集副標題（例如「精靈幻想記 8 追憶的彼方」、「人生逆轉2 被劈腿又蒙受冤罪的我...」、「佐佐木與文鳥小嗶12 來自妖精界...」）
    if volume_num is None:
        m = re.search(
            r"(?:(?<=\s)|(?<=[\u4e00-\u9fff\u3040-\u30ff！？。!?]))(\d{1,3}(?:\.\d)?)\s+([\u4e00-\u9fff\u3040-\u30ffA-Za-z~～]{2,})",
            working,
        )
        if m and m.start() >= 3 and float(m.group(1)) <= 250:
            after_tok = m.group(2)
            if not re.match(r"^(?:週年|周年|年|月|日|歲|人|個|萬|億|P|p|%|倍|強|大|級)", after_tok):
                volume_num = float(m.group(1))
                vol_span = (m.start(1), m.end(1))

    # Pattern E: 尾端羅馬數字集數（例如「上古守則的魔法騎士 IV」、「上古守則的魔法騎士Ⅱ」、「Unnamed Memory -after the end-III」）
    if volume_num is None:
        m = re.search(
            r"(?:(?<=\s)|(?<=[\u4e00-\u9fff\u3040-\u30ff\-–—]))(VIII|VII|III|IV|IX|VI|II|I|V|X)\s*$",
            working,
        )
        if m and m.start() >= 2:
            roman_val = ROMAN_TO_INT.get(m.group(1))
            if roman_val is not None:
                volume_num = float(roman_val)
                vol_span = m.span()

    # 若抽出集數，截出系列名（集數前的部分通常為主系列名，可自動去除集數後方的副標題！）
    if vol_span is not None:
        before = working[:vol_span[0]].strip()
        after = working[vol_span[1]:].strip()
        # 如果集數前已經有實質書名（>= 2 字），優先以集數前當系列名（可自然濾掉各集不同副標題）
        if len(make_series_key(before)) >= 2:
            series_raw = before
        else:
            series_raw = f"{before} {after}".strip()
    else:
        series_raw = working.strip()

    # 3.5 清理波浪號副標題（~...~ / ～...～）與中文冒號長副標題（主名: 單集副標），讓不同書店寫法歸回同一系列
    wave_m = re.match(r"^(.{4,}?)\s*[~～].+$", series_raw)
    if wave_m and len(make_series_key(wave_m.group(1))) >= 4:
        tail_wave = series_raw[wave_m.end(1):]
        if not re.search(r"(?:外傳|盤外|短篇|append|side|story|after)", tail_wave, re.IGNORECASE):
            series_raw = wave_m.group(1).strip()

    colon_m = re.match(r"^([\u4e00-\u9fff\u3040-\u30ffA-Za-z0-9・･\s]{4,}?)\s*[:：]\s*(.{4,})$", series_raw)
    if colon_m:
        cjk_pre = len(re.findall(r"[\u4e00-\u9fff\u3040-\u30ff]", colon_m.group(1)))
        cjk_suf = len(re.findall(r"[\u4e00-\u9fff\u3040-\u30ff]", colon_m.group(2)))
        if cjk_pre >= 4 and cjk_suf >= 4 and not re.search(
            r"(?:外傳|盤外|短篇|append|side|story|after|畫冊|公式|special|續|番外|前傳)",
            colon_m.group(2),
            re.IGNORECASE,
        ):
            series_raw = colon_m.group(1).strip()

    # 3.6 清理重複黏在主名後的同集數數字／羅馬數字與單集副標題
    # 例如：
    # -「在男性禁入的遊戲世界裡,我唯一該做的事情3 我轉生成了夾在百合之間的男人」且 vol=3 -> 「在男性禁入的遊戲世界裡,我唯一該做的事情」
    # -「帶著外掛轉生為公會櫃台小姐1」且 vol=1 -> 「帶著外掛轉生為公會櫃台小姐」
    # -「Unnamed Memory 無名記憶 -after the end-III」且 vol=3 -> 「Unnamed Memory 無名記憶 -after the end」
    if volume_num is not None and float(volume_num).is_integer():
        v_int = str(int(volume_num))
        dup_mid = re.match(
            rf"^([\u4e00-\u9fff\u3040-\u30ffA-Za-z0-9.・･,，!！?？\- ]{{4,}}?)\s*(?:\(?0*{re.escape(v_int)}\)?)\s+(.{{3,}})$",
            series_raw,
        )
        if dup_mid and len(make_series_key(dup_mid.group(1))) >= 4:
            series_raw = dup_mid.group(1).strip()
        else:
            series_raw = re.sub(rf"(?:\s*\(\s*0*{re.escape(v_int)}\s*\)|\s*0*{re.escape(v_int)})\s*$", "", series_raw).strip()
        rom = int_to_roman(int(volume_num))
        if rom:
            series_raw = re.sub(rf"(?:[\s\-–—]+){re.escape(rom)}\s*$", "", series_raw).strip()

    # 3.7 移除尾端獨立媒體類別標記（例如「... (※似乎可行？) 小說」->「... (※似乎可行？)」）
    series_raw = re.sub(r"\s+(?:輕小說|小說)\s*$", "", series_raw).strip()

    # 若僅有「上／中／下」沒有數字，給予排序數值 0.1 / 0.2 / 0.3
    if sub_part:
        offset = SUB_PART_MAP.get(sub_part, 0.0)
        if volume_num is not None:
            volume_num = round(volume_num + offset, 2)
        else:
            volume_num = offset
    elif has_complete_tag and volume_num is None:
        volume_num = 1.0

    # 清理系列名尾部多餘符號（如破折號、冒號、空白）
    series_name = re.sub(r"[\s\-–—~～:：/]+$", "", series_raw).strip()
    series_name = re.sub(r"\s+", " ", series_name)
    if not series_name:
        series_name = clean

    series_key = make_series_key(series_name)
    volume_label = range_label or _format_volume_label(volume_num, sub_part=sub_part, is_complete=has_complete_tag)

    # 產生比對鍵
    if volume_num is not None:
        vol_token = f"v{volume_num:g}"
    else:
        vol_token = "v_none"

    base_volume_key = f"{series_key}::{vol_token}"
    edition_token = "special" if is_special else "normal"
    book_key = f"{base_volume_key}::{edition_token}"

    return ParsedBookTitle(
        raw_title=raw_title,
        clean_title=clean,
        series_name=series_name,
        series_key=series_key,
        volume_num=volume_num,
        volume_label=volume_label,
        edition=edition,
        is_special=is_special,
        is_ebook=is_ebook,
        book_key=book_key,
        base_volume_key=base_volume_key,
    )


def expand_history_title_keys(raw_title: str) -> List[ParsedBookTitle]:
    """
    針對歷史書單（例如「八男？別鬧了！(1~7)」或「噬血狂襲 (9.11.13.14)」）
    展開成多筆 ParsedBookTitle，方便比對已購買紀錄。
    一般單本書則回傳單元素 list。
    """
    clean = normalize_text(raw_title)
    # 檢查範圍格式，如 (1~7) 或 1-5
    m_range = re.search(r"[\(\s](\d{1,2})\s*[~\-～]\s*(\d{1,2})\)?\s*$", clean)
    if m_range:
        start_v, end_v = int(m_range.group(1)), int(m_range.group(2))
        if 0 < start_v < end_v <= start_v + 40:
            prefix = clean[:m_range.start()].strip()
            return [parse_book_title(f"{prefix}({v:02d})") for v in range(start_v, end_v + 1)]
    return [parse_book_title(raw_title)]


def sort_key_for_book(parsed: ParsedBookTitle) -> Tuple[str, float, int, str]:
    """
    標準排序鍵：
    1. 同系列集中（series_key）
    2. 集數由小到大（無集數排 0）
    3. 同集數普通版排在特裝版前
    4. 完整書名兜底
    """
    v = parsed.volume_num if parsed.volume_num is not None else 0.0
    return (parsed.series_key, v, 1 if parsed.is_special else 0, parsed.clean_title)
