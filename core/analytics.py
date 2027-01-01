"""
進階書庫分析與工具引擎（core/analytics.py，v3.0.0）
============================================================
提供：
  1. 👑 特別關注（VIP Watch）與 🚫 黑名單（Blacklist，含統合書店官方分類排除）
  2. 💰 藏書預算、每月警戒線、積書率、久借提醒與年度藏書回顧（Year in Books）
  3. 🔍 斷集／漏集偵測器（Gap Detector，支援已棄坑／暫緩排除與系列別名合併）
  4. 🧩 疑似同名系列合併精靈（SequenceMatcher 模糊健檢）
  5. 📥 雲端試算表一鍵離線備份為 Excel（.xlsx）與去識別化乾淨分享包（.zip）
"""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from difflib import SequenceMatcher
from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Set, Tuple
import zipfile

from core.normalizer import (
    extract_row_structured_fields,
    is_final_volume_title,
    is_jpy_book,
    make_series_key,
    normalize_completed_flag,
    normalize_isbn,
    normalize_publisher,
    parse_book_title,
    parse_book_note_tags,
    resolve_series_alias,
)
from core.rules.title import extract_signed_title_cleanup, is_signed_book_title, normalize_signed_flag


def _norm_match_str(s: str) -> str:
    return re.sub(r"[\s\u3000:：\-－~～·・!！?？,，.。()（）\[\]【】「」『』]+", "", str(s or "")).lower()


def _clean_rule_list(raw: Any) -> List[str]:
    if not raw or not isinstance(raw, list):
        return []
    out: List[str] = []
    seen: Set[str] = set()
    for item in raw:
        s = str(item or "").strip()
        if s and s.lower() not in seen:
            seen.add(s.lower())
            out.append(s)
    return out


def match_vip_watch(book: Dict[str, Any], vip_cfg: Optional[Dict[str, Any]]) -> Tuple[bool, List[str]]:
    """檢查書籍是否命中「特別關注（VIP）」條件（系列書名／作者／繪師／關鍵字）。"""
    if not vip_cfg:
        return False, []
    title = str(book.get("title") or "")
    author = str(book.get("author") or "")
    illustrator = str(book.get("illustrator") or book.get("繪師") or "")
    edition = str(book.get("edition") or "")
    series_name = str(book.get("series_name") or "")
    series_key = str(book.get("series_key") or "")
    if not series_name and title:
        p = parse_book_title(title)
        series_name = p.series_name
        series_key = p.series_key

    title_n = _norm_match_str(title)
    series_n = _norm_match_str(series_name or series_key)
    author_l = author.lower()
    illustrator_l = illustrator.lower()
    hay_kw = f"{title} {edition} {author} {illustrator}".lower()

    reasons: List[str] = []
    for s_rule in _clean_rule_list(vip_cfg.get("series")):
        rn = _norm_match_str(s_rule)
        if not rn:
            continue
        if (series_n and (rn == series_n or (len(rn) >= 3 and (rn in series_n or series_n in rn)))) or (
            len(rn) >= 3 and rn in title_n
        ):
            reasons.append(f"系列：{s_rule}")

    for a_rule in _clean_rule_list(vip_cfg.get("authors")):
        al = a_rule.lower()
        if al and al in author_l:
            reasons.append(f"作者：{a_rule}")

    for i_rule in _clean_rule_list(vip_cfg.get("illustrators")):
        il = i_rule.lower()
        if il and (il in illustrator_l or (not illustrator_l and il in author_l)):
            reasons.append(f"繪師：{i_rule}")

    for kw in _clean_rule_list(vip_cfg.get("keywords")):
        kl = kw.lower()
        if kl and kl in hay_kw:
            reasons.append(f"關鍵字：{kw}")

    return bool(reasons), reasons


# 統合各網路書店官方子分類的通用題材／受眾標準目錄（供全族群自由勾選排除）
GENRE_CATALOG: List[Dict[str, Any]] = [
    {
        "group": "受眾／取向",
        "items": ["BL／耽美", "GL／百合", "女性向／少女", "18禁／限制級"],
    },
    {
        "group": "題材／風格",
        "items": [
            "奇幻／穿越／科幻",
            "戀愛／校園",
            "懸疑／恐怖／推理",
            "動作／冒險／競技",
            "日常／搞笑／溫馨",
            "歷史／戰爭／社會",
        ],
    },
    {
        "group": "產地／語系",
        "items": ["華文／原創", "韓國作品", "歐美／其他外文"],
    },
]

# 誠品線上官方子分類數字 ID 對應表
_ESLITE_GENRE_ID_MAP: Dict[str, str] = {
    "50819": "BL／耽美",   # 動漫畫 > BL / 耽美
    "35718": "BL／耽美",   # 文學小說 > BL / 耽美
    "42210": "BL／耽美",   # 電子書／輕小說 > BL / 耽美
    "50820": "GL／百合",   # 動漫畫 > GL / 百合
    "142": "女性向／少女", # 少女漫畫
    "50": "女性向／少女",  # 女性向輕小說
    "54": "華文／原創",    # 華文輕小說
}

# 僅依據「書店官方分類路徑 / 書系標記」歸一為標準題材標籤（絕不從書名亂猜誤殺如 BLEACH！）
_OFFICIAL_GENRE_RULES: List[Tuple[str, Tuple[str, ...]]] = [
    ("BL／耽美", ("bl", "耽美", "耽夢", "紫界", "boys love", "男男", "pure")),
    ("GL／百合", ("gl", "百合", "girls love")),
    ("女性向／少女", ("女性向", "少女", "淑女", "少淑女", "乙女", "唯美", "莉莉斯")),
    ("18禁／限制級", ("限制級", "18禁", "成人", "r18", "r-18", "eros", "紳士漫畫")),
    ("奇幻／穿越／科幻", ("奇幻", "科幻", "穿越", "異世界", "魔法", "機甲", "仙俠", "武俠", "玄幻")),
    ("戀愛／校園", ("戀愛", "愛情", "校園", "青春", "後宮")),
    ("懸疑／恐怖／推理", ("懸疑", "恐怖", "推理", "靈異", "驚悚", "偵探", "獵奇")),
    ("動作／冒險／競技", ("動作", "冒險", "格鬥", "運動", "競技", "熱血", "戰鬥")),
    ("日常／搞笑／溫馨", ("日常", "搞笑", "喜劇", "溫馨", "療癒", "美食", "萌系", "四格")),
    ("歷史／戰爭／社會", ("歷史", "戰爭", "政治", "社會", "時代劇", "軍武", "職人")),
    ("華文／原創", ("華文", "台灣原創", "台漫", "本土原創", "國人")),
    ("韓國作品", ("韓國", "韓漫", "條漫")),
    ("歐美／其他外文", ("歐美", "美漫", "西洋", "歐系", "翻譯漫畫")),
]


def extract_genre_tags(
    raw_genre_path: str = "",
    eslite_categories: Optional[List[Any]] = None,
    is_restricted: bool = False,
    series_imprint: str = "",
) -> List[str]:
    """
    嚴格依據各書店提供的「官方分類路徑／子分類 ID／出版社書系／限制級旗標」推導標準題材標籤。
    若書店未提供官方子分類資訊，回傳空陣列（照一般方式顯示，絕不亂猜誤殺）。
    """
    tags: List[str] = []

    def _add(t: str) -> None:
        if t and t not in tags:
            tags.append(t)

    if is_restricted:
        _add("18禁／限制級")

    for cid in (eslite_categories or []):
        mapped = _ESLITE_GENRE_ID_MAP.get(str(cid).strip())
        if mapped:
            _add(mapped)

    combined = f"{raw_genre_path or ''} {series_imprint or ''}".strip().lower()
    if combined:
        for label, tokens in _OFFICIAL_GENRE_RULES:
            for tok in tokens:
                if tok in ("bl", "gl"):
                    # 英文縮寫需為獨立詞彙（避免英文單字如 table / globe 誤觸）
                    if re.search(rf"(?:^|[^a-z]){tok}(?:$|[^a-z])", combined):
                        _add(label)
                        break
                elif tok in combined:
                    _add(label)
                    break
    return tags


def match_blacklist(
    book: Dict[str, Any],
    bl_cfg: Optional[Dict[str, Any]],
    exempt_genre: bool = False,
) -> Tuple[bool, List[str]]:
    """
    檢查書籍是否命中「黑名單」條件：
    - 系列書名 / 作者 / 關鍵字 / 封鎖出版社
    - 官方分類排除（genres，若 exempt_genre=True 例如已命中特別關注或追蹤系列時自動豁免防誤殺）
    """
    if not bl_cfg:
        return False, []
    title = str(book.get("title") or "")
    author = str(book.get("author") or "")
    illustrator = str(book.get("illustrator") or book.get("繪師") or "")
    edition = str(book.get("edition") or "")
    publisher = normalize_publisher(str(book.get("publisher") or ""))
    series_name = str(book.get("series_name") or "")
    series_key = str(book.get("series_key") or "")
    if not series_name and title:
        p = parse_book_title(title)
        series_name = p.series_name
        series_key = p.series_key

    title_n = _norm_match_str(title)
    series_n = _norm_match_str(series_name or series_key)
    author_l = author.lower()
    illustrator_l = illustrator.lower()
    hay_kw = f"{title} {edition} {author} {illustrator}".lower()

    reasons: List[str] = []
    for s_rule in _clean_rule_list(bl_cfg.get("series")):
        rn = _norm_match_str(s_rule)
        if not rn:
            continue
        if (series_n and (rn == series_n or (len(rn) >= 3 and rn in series_n))) or (
            len(rn) >= 3 and rn in title_n
        ):
            reasons.append(f"封鎖系列：{s_rule}")

    for a_rule in _clean_rule_list(bl_cfg.get("authors")):
        al = a_rule.lower()
        if al and al in author_l:
            reasons.append(f"封鎖作者：{a_rule}")

    for i_rule in _clean_rule_list(bl_cfg.get("illustrators")):
        il = i_rule.lower()
        if il and il in illustrator_l:
            reasons.append(f"封鎖繪師：{i_rule}")

    for kw in _clean_rule_list(bl_cfg.get("keywords")):
        kl = kw.lower()
        if kl and kl in hay_kw:
            reasons.append(f"封鎖關鍵字：{kw}")

    for p_rule in _clean_rule_list(bl_cfg.get("publishers")):
        pn = normalize_publisher(p_rule)
        if pn and publisher and pn == publisher:
            reasons.append(f"封鎖出版社：{pn}")

    if not exempt_genre:
        blocked_genres = set(_clean_rule_list(bl_cfg.get("genres")))
        if blocked_genres:
            book_genres = list(book.get("genre_tags") or [])
            if book.get("is_restricted") and "18禁／限制級" not in book_genres:
                book_genres.append("18禁／限制級")
            if not book_genres and book.get("raw_genre"):
                book_genres = extract_genre_tags(raw_genre_path=str(book.get("raw_genre") or ""))
            for g in book_genres:
                if g in blocked_genres:
                    reasons.append(f"官方分類：{g}")

    return bool(reasons), reasons


def _to_price(val: Any) -> int:
    if val is None or val == "":
        return 0
    if isinstance(val, (int, float)):
        v = int(round(val))
        return v if 10 <= v <= 50000 else 0
    s = re.sub(r"[^\d]", "", str(val))
    if not s:
        return 0
    v = int(s)
    return v if 10 <= v <= 50000 else 0


def _is_unreleased_date(raw_date: Any, today_str: str) -> bool:
    s = str(raw_date or "").strip()[:10]
    if len(s) == 10 and re.match(r"^\d{4}-\d{2}-\d{2}$", s):
        return s > today_str
    return False


def compute_collection_stats(
    sheet_state: Optional[Dict[str, Any]],
    today_str: Optional[str] = None,
    monthly_budget_limit: int = 0,
    jpy_to_twd_rate: float = 0.21,
) -> Dict[str, Any]:
    """依據 Google 試算表目前狀態計算購書預算（分幣別 TWD／JPY ＋ 可調匯率參考換算）、積書率、久借提醒與年度藏書回顧。"""
    st = sheet_state or {}
    phys_rows = st.get("wishlist") or []
    ebook_rows = st.get("ebook_wishlist") or []
    pur_rows = st.get("purchased") or []
    today_ymd = today_str or datetime.now().strftime("%Y-%m-%d")
    this_year = today_ymd[:4]
    this_ym = today_ymd[:7]
    try:
        rate = float(jpy_to_twd_rate)
        if not (0.01 <= rate <= 10.0):
            rate = 0.21
    except Exception:
        rate = 0.21
    try:
        today_dt = datetime.strptime(today_ymd[:10], "%Y-%m-%d").date()
    except Exception:
        today_dt = datetime.now().date()

    def _agg(rows: List[Dict[str, Any]]) -> Dict[str, int]:
        cnt = 0
        list_sum = 0
        sale_sum = 0
        saved_sum = 0
        rel_cnt = 0
        rel_sale = 0
        unrel_cnt = 0
        unrel_sale = 0
        jpy_cnt = 0
        jpy_sale = 0
        jpy_rel_sale = 0
        jpy_unrel_sale = 0
        for r in rows:
            if not str(r.get("書名") or "").strip():
                continue
            cnt += 1
            lp = _to_price(r.get("定價"))
            sp = _to_price(r.get("優惠價"))
            eff = sp or lp
            list_eff = lp or sp
            unrel = _is_unreleased_date(r.get("出版日"), today_ymd)
            if is_jpy_book(r):
                jpy_cnt += 1
                jpy_sale += eff
                if unrel:
                    unrel_cnt += 1
                    jpy_unrel_sale += eff
                else:
                    rel_cnt += 1
                    jpy_rel_sale += eff
            else:
                list_sum += list_eff
                sale_sum += eff
                if list_eff > eff > 0:
                    saved_sum += list_eff - eff
                if unrel:
                    unrel_cnt += 1
                    unrel_sale += eff
                else:
                    rel_cnt += 1
                    rel_sale += eff
        return {
            "cnt": cnt, "list_sum": list_sum, "sale_sum": sale_sum, "saved_sum": saved_sum,
            "rel_cnt": rel_cnt, "rel_sale": rel_sale, "unrel_cnt": unrel_cnt, "unrel_sale": unrel_sale,
            "jpy_cnt": jpy_cnt, "jpy_sale": jpy_sale, "jpy_rel_sale": jpy_rel_sale, "jpy_unrel_sale": jpy_unrel_sale,
        }

    p_agg = _agg(phys_rows)
    e_agg = _agg(ebook_rows)
    b_agg = _agg(pur_rows)
    p_cnt, p_list, p_sale, p_saved = p_agg["cnt"], p_agg["list_sum"], p_agg["sale_sum"], p_agg["saved_sum"]
    p_rel_cnt, p_rel_sale, p_unrel_cnt, p_unrel_sale = p_agg["rel_cnt"], p_agg["rel_sale"], p_agg["unrel_cnt"], p_agg["unrel_sale"]
    e_cnt, e_list, e_sale, e_saved = e_agg["cnt"], e_agg["list_sum"], e_agg["sale_sum"], e_agg["saved_sum"]
    e_rel_cnt, e_rel_sale, e_unrel_cnt, e_unrel_sale = e_agg["rel_cnt"], e_agg["rel_sale"], e_agg["unrel_cnt"], e_agg["unrel_sale"]
    b_cnt, b_list, b_sale, b_saved = b_agg["cnt"], b_agg["list_sum"], b_agg["sale_sum"], b_agg["saved_sum"]

    year_cnt = 0
    year_cost = 0
    year_jpy = 0
    cur_month_spent = 0
    cur_month_jpy = 0
    month_map: Dict[str, Dict[str, int]] = defaultdict(lambda: {"count": 0, "cost": 0, "jpy_cost": 0})

    # v3.0.0：閱讀進度與積書率、久借未還、特裝 vs 普通版、年度藏書回顧
    read_cnt = 0
    reading_cnt = 0
    unread_cnt = 0
    old_unread_books: List[Dict[str, Any]] = []
    overdue_loans: List[Dict[str, Any]] = []
    special_cnt = 0
    special_cost = 0
    special_jpy = 0
    normal_cnt = 0
    normal_cost = 0
    normal_jpy = 0
    yearly_raw: Dict[str, Dict[str, Any]] = {}

    def _get_year_bucket(yr: str) -> Dict[str, Any]:
        return yearly_raw.setdefault(
            yr,
            {
                "year": yr,
                "total_books": 0,
                "physical_count": 0,
                "ebook_count": 0,
                "total_spent": 0,
                "total_spent_jpy": 0,
                "total_saved": 0,
                "special_count": 0,
                "pubs": defaultdict(int),
                "authors": defaultdict(int),
                "months": defaultdict(int),
                "most_expensive": None,
            },
        )

    for r in pur_rows:
        title = str(r.get("書名") or "").strip()
        if not title:
            continue
        pdate = str(r.get("購買日期") or r.get("出版日") or "").strip()
        lp = _to_price(r.get("定價"))
        sp = _to_price(r.get("優惠價"))
        eff = sp or lp
        list_eff = lp or sp
        row_jpy = is_jpy_book(r)
        saved_one = (list_eff - eff) if ((not row_jpy) and list_eff > eff > 0) else 0
        note_tags = extract_row_structured_fields(r)

        edition = str(r.get("版本") or "").strip()
        is_spec = bool(edition and edition != "普通版")
        if is_spec:
            special_cnt += 1
            if row_jpy:
                special_jpy += eff
            else:
                special_cost += eff
        else:
            normal_cnt += 1
            if row_jpy:
                normal_jpy += eff
            else:
                normal_cost += eff

        rs = note_tags["read_status"]
        if rs == "read":
            read_cnt += 1
        elif rs == "reading":
            reading_cnt += 1
        else:
            unread_cnt += 1
            if re.match(r"^20\d{2}-\d{2}-\d{2}$", pdate[:10]):
                try:
                    d_buy = datetime.strptime(pdate[:10], "%Y-%m-%d").date()
                    days_held = (today_dt - d_buy).days
                    if days_held >= 180:
                        old_unread_books.append({
                            "title": title,
                            "purchase_date": pdate[:10],
                            "days_held": days_held,
                            "location": note_tags["location"],
                        })
                except Exception:
                    pass

        loan = note_tags["loan"]
        if loan:
            ld = str(loan.get("date") or "").strip()[:10]
            days_lent = 0
            if re.match(r"^20\d{2}-\d{2}-\d{2}$", ld):
                try:
                    days_lent = (today_dt - datetime.strptime(ld, "%Y-%m-%d").date()).days
                except Exception:
                    days_lent = 0
            if days_lent >= 30:
                overdue_loans.append({
                    "title": title,
                    "borrower": loan["borrower"],
                    "lend_date": ld,
                    "days_lent": days_lent,
                })

        if pdate.startswith(this_year):
            year_cnt += 1
            if row_jpy:
                year_jpy += eff
            else:
                year_cost += eff
        if pdate.startswith(this_ym):
            if row_jpy:
                cur_month_jpy += eff
            else:
                cur_month_spent += eff
        m = re.match(r"^(20\d{2})-(\d{2})", pdate)
        if m:
            yr_s, mo_s = m.group(1), m.group(2)
            ym = f"{yr_s}-{mo_s}"
            month_map[ym]["count"] += 1
            if row_jpy:
                month_map[ym]["jpy_cost"] += eff
            else:
                month_map[ym]["cost"] += eff
            yb = _get_year_bucket(yr_s)
            yb["total_books"] += 1
            if note_tags["is_ebook"]:
                yb["ebook_count"] += 1
            else:
                yb["physical_count"] += 1
            if row_jpy:
                yb["total_spent_jpy"] += eff
            else:
                yb["total_spent"] += eff
            yb["total_saved"] += saved_one
            if is_spec:
                yb["special_count"] += 1
            pub_n = normalize_publisher(str(r.get("出版社") or "")) or "未標示"
            yb["pubs"][pub_n] += 1
            au_n = str(r.get("作者") or "").strip()
            if au_n:
                yb["authors"][au_n] += 1
            yb["months"][ym] += 1
            eff_twd_cmp = int(round(eff * rate)) if row_jpy else eff
            if eff > 0 and (not yb["most_expensive"] or eff_twd_cmp > yb["most_expensive"].get("twd_ref", yb["most_expensive"]["price"])):
                yb["most_expensive"] = {"title": title, "price": eff, "currency": "JPY" if row_jpy else "TWD", "twd_ref": eff_twd_cmp, "publisher": pub_n}

    pub_map: Dict[str, Dict[str, Any]] = {}
    for bucket, rows in (("physical", phys_rows), ("ebook", ebook_rows), ("purchased", pur_rows)):
        for r in rows:
            if not str(r.get("書名") or "").strip():
                continue
            pub = normalize_publisher(str(r.get("出版社") or "")) or "未標示"
            rec = pub_map.setdefault(pub, {"publisher": pub, "physical": 0, "ebook": 0, "purchased": 0, "total": 0, "cost": 0, "jpy_cost": 0})
            rec[bucket] += 1
            rec["total"] += 1
            p_eff = _to_price(r.get("優惠價")) or _to_price(r.get("定價"))
            if is_jpy_book(r):
                rec["jpy_cost"] += p_eff
            else:
                rec["cost"] += p_eff

    top_pubs = sorted(pub_map.values(), key=lambda x: (-x["total"], x["publisher"]))[:12]
    recent_months = [
        {"month": ym, "count": month_map[ym]["count"], "cost": month_map[ym]["cost"], "jpy_cost": month_map[ym]["jpy_cost"]}
        for ym in sorted(month_map.keys())[-12:]
    ]

    # 整理年度藏書回顧（按年份新 -> 舊）
    yearly_recap: Dict[str, Dict[str, Any]] = {}
    for yr_k in sorted(yearly_raw.keys(), reverse=True):
        yb = yearly_raw[yr_k]
        peak_mo = max(yb["months"].items(), key=lambda kv: kv[1]) if yb["months"] else ("", 0)
        yearly_recap[yr_k] = {
            "year": yr_k,
            "total_books": yb["total_books"],
            "physical_count": yb["physical_count"],
            "ebook_count": yb["ebook_count"],
            "total_spent": yb["total_spent"],
            "total_spent_jpy": yb["total_spent_jpy"],
            "total_spent_twd_ref": yb["total_spent"] + int(round(yb["total_spent_jpy"] * rate)),
            "total_saved": yb["total_saved"],
            "special_count": yb["special_count"],
            "top_publishers": [{"name": k, "count": v} for k, v in sorted(yb["pubs"].items(), key=lambda kv: -kv[1])[:5]],
            "top_authors": [{"name": k, "count": v} for k, v in sorted(yb["authors"].items(), key=lambda kv: -kv[1])[:5]],
            "peak_month": {"month": peak_mo[0], "count": peak_mo[1]} if peak_mo[0] else None,
            "most_expensive": yb["most_expensive"],
        }

    budget_lim = max(0, int(monthly_budget_limit or 0))
    rel_wl_total = p_rel_sale + e_rel_sale
    rel_wl_jpy = p_agg["jpy_rel_sale"] + e_agg["jpy_rel_sale"]
    spent_twd_ref = cur_month_spent + int(round(cur_month_jpy * rate))
    rel_wl_twd_ref = rel_wl_total + int(round(rel_wl_jpy * rate))
    projected = cur_month_spent + rel_wl_total
    projected_twd_ref = spent_twd_ref + rel_wl_twd_ref
    budget_pct = int(round(projected_twd_ref * 100 / budget_lim)) if budget_lim > 0 else 0
    budget_status = "disabled" if budget_lim <= 0 else ("over" if projected_twd_ref > budget_lim else ("warn" if budget_pct >= 80 else "ok"))

    old_unread_books.sort(key=lambda x: -x["days_held"])
    overdue_loans.sort(key=lambda x: -x["days_lent"])
    backlog_pct = round(unread_cnt * 100.0 / b_cnt, 1) if b_cnt > 0 else 0.0

    wl_total_jpy = p_agg["jpy_sale"] + e_agg["jpy_sale"]
    pur_total_jpy = b_agg["jpy_sale"]

    return {
        "jpy_to_twd_rate": rate,
        "physical_wishlist_count": p_cnt,
        "physical_wishlist_cost": p_sale,
        "physical_wishlist_jpy": p_agg["jpy_sale"],
        "physical_released_count": p_rel_cnt,
        "physical_released_cost": p_rel_sale,
        "physical_released_jpy": p_agg["jpy_rel_sale"],
        "physical_unreleased_count": p_unrel_cnt,
        "physical_unreleased_cost": p_unrel_sale,
        "physical_unreleased_jpy": p_agg["jpy_unrel_sale"],
        "ebook_wishlist_count": e_cnt,
        "ebook_wishlist_cost": e_sale,
        "ebook_wishlist_jpy": e_agg["jpy_sale"],
        "ebook_released_count": e_rel_cnt,
        "ebook_released_cost": e_rel_sale,
        "ebook_released_jpy": e_agg["jpy_rel_sale"],
        "ebook_unreleased_count": e_unrel_cnt,
        "ebook_unreleased_cost": e_unrel_sale,
        "ebook_unreleased_jpy": e_agg["jpy_unrel_sale"],
        "wishlist_total_count": p_cnt + e_cnt,
        "wishlist_total_cost": p_sale + e_sale,
        "wishlist_total_jpy": wl_total_jpy,
        "wishlist_total_twd_ref": (p_sale + e_sale) + int(round(wl_total_jpy * rate)),
        "wishlist_total_list": p_list + e_list,
        "wishlist_saved": p_saved + e_saved,
        "purchased_count": b_cnt,
        "purchased_total_cost": b_sale,
        "purchased_total_jpy": pur_total_jpy,
        "purchased_total_twd_ref": b_sale + int(round(pur_total_jpy * rate)),
        "purchased_total_list": b_list,
        "purchased_saved": b_saved,
        "this_year": this_year,
        "this_year_count": year_cnt,
        "this_year_cost": year_cost,
        "this_year_jpy": year_jpy,
        "this_year_twd_ref": year_cost + int(round(year_jpy * rate)),
        "total_books": p_cnt + e_cnt + b_cnt,
        "by_publisher": top_pubs,
        "by_month": recent_months,
        "monthly_budget": {
            "month": this_ym,
            "limit": budget_lim,
            "spent": cur_month_spent,
            "spent_jpy": cur_month_jpy,
            "spent_twd_ref": spent_twd_ref,
            "released_wishlist": rel_wl_total,
            "released_wishlist_jpy": rel_wl_jpy,
            "released_wishlist_twd_ref": rel_wl_twd_ref,
            "projected": projected,
            "projected_twd_ref": projected_twd_ref,
            "jpy_to_twd_rate": rate,
            "pct": budget_pct,
            "status": budget_status,
        },
        "special_edition_stats": {
            "special_count": special_cnt,
            "special_cost": special_cost,
            "special_jpy": special_jpy,
            "normal_count": normal_cnt,
            "normal_cost": normal_cost,
            "normal_jpy": normal_jpy,
        },
        "reading_stats": {
            "read_count": read_cnt,
            "reading_count": reading_cnt,
            "unread_count": unread_cnt,
            "backlog_rate_pct": backlog_pct,
            "old_unread_books": old_unread_books[:30],
        },
        "overdue_loans": overdue_loans,
        "yearly_recap": yearly_recap,
        "recap_years": list(yearly_recap.keys()),
    }


_SPINOFF_SUFFIX_RE = re.compile(
    r"(外傳|盤外|短篇|ss|append|ex|零|side|story|after|畫冊|公式|special|續|別冊|番外|前傳|暗殺|聯社|戰爭遊戲|舞踏祭|紀念|設定集)",
    re.IGNORECASE,
)


def _extract_int_vols(row: Dict[str, Any]) -> List[int]:
    """抽出單筆書籍涵蓋的所有整數集數（支援單集與合輯區間如 13~14）。"""
    raw_v = str(row.get("集數") or "").strip()
    if raw_v:
        rm = re.match(r"^0*(\d{1,3})\s*[~～\-–—]\s*0*(\d{1,3})$", raw_v)
        if rm:
            v1, v2 = int(rm.group(1)), int(rm.group(2))
            if 1 <= v1 < v2 <= 150 and (v2 - v1) <= 10:
                return list(range(v1, v2 + 1))
        m = re.match(r"^0*(\d{1,3})(?:\.0)?$", raw_v)
        if m:
            v = int(m.group(1))
            if 1 <= v <= 150:
                return [v]
        m2 = re.match(r"^0*(\d{1,3})[上中下前後]?$", raw_v)
        if m2:
            v = int(m2.group(1))
            if 1 <= v <= 150:
                return [v]
    title = str(row.get("書名") or "").strip()
    if title:
        rm_t = re.search(r"\(\s*0*(\d{1,3})\s*[~～\-–—]\s*0*(\d{1,3})\s*\)", title)
        if rm_t:
            v1, v2 = int(rm_t.group(1)), int(rm_t.group(2))
            if 1 <= v1 < v2 <= 150 and (v2 - v1) <= 10:
                return list(range(v1, v2 + 1))
        p = parse_book_title(title)
        if p.volume_num is not None and p.volume_num >= 1 and float(p.volume_num).is_integer():
            v = int(p.volume_num)
            if 1 <= v <= 150:
                return [v]
    return []


def detect_volume_gaps(
    sheet_state: Optional[Dict[str, Any]],
    legacy_data: Optional[Dict[str, Any]] = None,
    series_statuses: Optional[Dict[str, str]] = None,
    series_aliases: Optional[Dict[str, str]] = None,
    extra_sheet_roles: Optional[Dict[str, str]] = None,
) -> List[Dict[str, Any]]:
    """
    掃描所有藏書分頁，自動套用系列別名合併與「已棄坑／暫緩」排除（v4.10.0 同步嚴格遵守 extra_sheet_roles 對舊「已購買」之忽略設定），
    揪出同系列中「缺少的中間集數」（例如已收 1,2,3,5 -> 提示缺少第 4 集）。
    """
    st = sheet_state or {}
    roles_map: Dict[str, str] = dict(extra_sheet_roles or {})
    series_data: Dict[str, Dict[str, Any]] = {}
    status_lookup: Dict[str, str] = {}
    for k, v in (series_statuses or {}).items():
        ks = parse_book_title(str(k)).series_key
        if ks:
            status_lookup[ks] = str(v or "").strip().lower()

    non_main_sks: set[str] = set()
    try:
        from core.db.repositories.series_repo import SeriesRepository
        for sk_raw in SeriesRepository().get_non_main_series_keys():
            non_main_sks.add(sk_raw)
            mk = make_series_key(sk_raw)
            if mk:
                non_main_sks.add(mk)
    except Exception:
        pass

    def _add(title: str, vols: List[int], pub: str, bucket: str, explicit_series: str = ""):
        if not title or not vols:
            return
        p = parse_book_title(title)
        base_name = str(explicit_series or "").strip() or p.series_name
        canon_name = resolve_series_alias(base_name, series_aliases)
        sk = make_series_key(canon_name) if (explicit_series or canon_name != p.series_name) else p.series_key
        if not sk or len(sk) < 2:
            return
        # v4.15.0：已在「作品群組」標記為外傳／短篇集／畫集等非本篇系列者，不干擾本篇斷集警報
        if sk in non_main_sks or (canon_name or base_name).lower() in non_main_sks:
            return
        rec = series_data.setdefault(
            sk,
            {
                "series_key": sk,
                "series_name": canon_name or base_name,
                "publisher": "",
                "purchased_vols": set(),
                "wishlist_vols": set(),
            },
        )
        if explicit_series:
            rec["series_name"] = canon_name or explicit_series
        elif canon_name != p.series_name:
            rec["series_name"] = canon_name
        elif len(p.series_name) > len(rec["series_name"]) and len(p.series_name) <= 40:
            rec["series_name"] = p.series_name
        if pub and not rec["publisher"]:
            rec["publisher"] = normalize_publisher(pub)
        for vol in vols:
            if bucket == "purchased":
                rec["purchased_vols"].add(vol)
            else:
                rec["wishlist_vols"].add(vol)

    for r in st.get("wishlist") or []:
        _add(str(r.get("書名") or ""), _extract_int_vols(r), str(r.get("出版社") or ""), "wishlist", str(r.get("系列名") or ""))
    for r in st.get("ebook_wishlist") or []:
        _add(str(r.get("書名") or ""), _extract_int_vols(r), str(r.get("出版社") or ""), "wishlist", str(r.get("系列名") or ""))
    for r in st.get("purchased") or []:
        _add(str(r.get("書名") or ""), _extract_int_vols(r), str(r.get("出版社") or ""), "purchased", str(r.get("系列名") or ""))
    if roles_map.get("已購買", "purchased") != "ignore":
        for t in st.get("legacy_bought_titles") or []:
            _add(str(t or ""), _extract_int_vols({"書名": t}), "", "purchased")
        if legacy_data:
            for r in legacy_data.get("legacy_bought") or []:
                _add(str(r.get("title") or ""), _extract_int_vols({"書名": r.get("title")}), str(r.get("publisher") or ""), "purchased")

    # 跨「主名 vs 主名＋副標題」安全歸併（例如「亂世千金倪亞利斯頓」與「亂世千金倪亞利斯頓 轉生為...」）
    # 嚴格排除外傳／短篇集／盤外篇／SS集／APPEND 等衍生作，避免誤併！
    sorted_keys = sorted(series_data.keys(), key=len)
    merged_into: Dict[str, str] = {}
    for i, sk_short in enumerate(sorted_keys):
        if len(sk_short) < 4 or sk_short in merged_into:
            continue
        rec_s = series_data[sk_short]
        for sk_long in sorted_keys[i + 1:]:
            if sk_long in merged_into or not sk_long.startswith(sk_short):
                continue
            suffix = sk_long[len(sk_short):]
            if not suffix or _SPINOFF_SUFFIX_RE.search(suffix):
                continue
            rec_l = series_data[sk_long]
            pub_s, pub_l = rec_s["publisher"], rec_l["publisher"]
            if pub_s and pub_l and pub_s != pub_l:
                continue
            vols_s = rec_s["purchased_vols"] | rec_s["wishlist_vols"]
            vols_l = rec_l["purchased_vols"] | rec_l["wishlist_vols"]
            # 若兩組集數大多互補（重疊 <= 1 集，或長尾僅 1~2 字差異如「結果就變成這樣」vs「結果就變成這樣了」），安全合併！
            if len(vols_s & vols_l) <= 1 or len(suffix) <= 2:
                rec_s["purchased_vols"].update(rec_l["purchased_vols"])
                rec_s["wishlist_vols"].update(rec_l["wishlist_vols"])
                if not rec_s["publisher"] and rec_l["publisher"]:
                    rec_s["publisher"] = rec_l["publisher"]
                merged_into[sk_long] = sk_short

    gaps: List[Dict[str, Any]] = []
    for sk, rec in series_data.items():
        if sk in merged_into:
            continue
        # 已棄坑／暫緩補坑系列自動排除斷集警報
        if status_lookup.get(sk) in ("dropped", "paused"):
            continue
        all_vols = rec["purchased_vols"] | rec["wishlist_vols"]
        if len(all_vols) < 2:
            continue
        max_v = max(all_vols)
        if max_v <= 1 or max_v > 120:
            continue
        missing = [v for v in range(1, max_v) if v not in all_vols]
        if not missing:
            continue
        # 過濾極端異常（例如只有第 1 集與第 80 集可能是不同書名碰撞）
        if len(missing) > 25 and len(all_vols) < 4:
            continue
        gaps.append({
            "series_name": rec["series_name"],
            "publisher": rec["publisher"] or "未標示",
            "max_vol": max_v,
            "owned_count": len(rec["purchased_vols"]),
            "wishlist_count": len(rec["wishlist_vols"]),
            "missing_vols": missing,
            "missing_count": len(missing),
            "purchased_vols": sorted(rec["purchased_vols"]),
            "wishlist_vols": sorted(rec["wishlist_vols"]),
        })

    gaps.sort(key=lambda x: (x["missing_count"], -x["owned_count"], x["series_name"]))
    return gaps


def find_similar_series_pairs(
    tracked_list: List[Dict[str, Any]],
    series_aliases: Optional[Dict[str, str]] = None,
    ignored_pairs: Optional[List[List[str]]] = None,
    min_score: float = 0.76,
    max_pairs: int = 30,
) -> List[Dict[str, Any]]:
    """
    疑似同名系列合併精靈：
    掃描追蹤系列清單，找出高度相似（前綴含副標或字元相似度 >= 0.76）的成對系列供使用者確認合併，
    自動排除已合併別名與使用者已標記為「非同系列」的配對。
    """
    items = [x for x in (tracked_list or []) if str(x.get("series_name") or "").strip()]
    alias_keys = {parse_book_title(k).series_key for k in (series_aliases or {}).keys() if k}
    ignored_sigs = set()
    for p in (ignored_pairs or []):
        if isinstance(p, (list, tuple)) and len(p) == 2:
            k1 = parse_book_title(str(p[0] or "")).series_key or str(p[0] or "").strip().lower()
            k2 = parse_book_title(str(p[1] or "")).series_key or str(p[1] or "").strip().lower()
            if k1 and k2 and k1 != k2:
                ignored_sigs.add(tuple(sorted((k1, k2))))
    pairs: List[Dict[str, Any]] = []
    n = len(items)
    for i in range(n):
        a = items[i]
        ka = str(a.get("series_key") or parse_book_title(a["series_name"]).series_key)
        if not ka or len(ka) < 3 or ka in alias_keys:
            continue
        for j in range(i + 1, n):
            b = items[j]
            kb = str(b.get("series_key") or parse_book_title(b["series_name"]).series_key)
            if not kb or len(kb) < 3 or kb == ka or kb in alias_keys:
                continue
            if tuple(sorted((ka, kb))) in ignored_sigs:
                continue
            # 排除明顯外傳／番外差異
            short_k, long_k = (ka, kb) if len(ka) <= len(kb) else (kb, ka)
            is_prefix = long_k.startswith(short_k) and len(short_k) >= 4
            if is_prefix and _SPINOFF_SUFFIX_RE.search(long_k[len(short_k):]):
                continue
            sim = SequenceMatcher(None, ka, kb).ratio()
            if is_prefix:
                sim = max(sim, 0.88)
            if sim < min_score:
                continue
            # 建議保留較短乾淨或冊數較多的系列為主名稱
            cnt_a = (a.get("bought_count") or 0) + (a.get("wishlist_count") or 0)
            cnt_b = (b.get("bought_count") or 0) + (b.get("wishlist_count") or 0)
            if (cnt_b > cnt_a) or (cnt_b == cnt_a and len(b["series_name"]) < len(a["series_name"])):
                canonical, alias = b, a
            else:
                canonical, alias = a, b
            pairs.append({
                "canonical": canonical["series_name"],
                "alias": alias["series_name"],
                "canonical_count": (canonical.get("bought_count") or 0) + (canonical.get("wishlist_count") or 0),
                "alias_count": (alias.get("bought_count") or 0) + (alias.get("wishlist_count") or 0),
                "score": round(sim * 100),
                "reason": "前綴含副標差異" if is_prefix else "字元高度相似",
            })
    pairs.sort(key=lambda x: (-x["score"], -(x["canonical_count"] + x["alias_count"])))
    return pairs[:max_pairs]


def export_sheets_to_xlsx(sheet_state: Dict[str, Any], output_path: Path) -> Path:
    """將 Google 試算表五大公開分頁（主書單標準 29 欄含 AC 閱讀心得＋追蹤系列 10 欄＋同人社團 12 欄）匯出為本機 Excel (.xlsx) 離線備份檔。"""
    import openpyxl
    from openpyxl.styles import Font, PatternFill

    wb = openpyxl.Workbook()
    # 移除預設 Sheet
    wb.remove(wb.active)

    wl_headers = [
        "已購買", "書名", "集數", "版本", "作者", "出版社", "出版日", "定價", "優惠價",
        "書店來源", "連結", "加入日期", "備註",
        "載體類型", "閱讀進度", "個人評分", "書櫃位置", "書況", "借閱狀態", "社團",
        "ISBN", "辨識鍵", "系統ID", "系列名", "簽名書", "完結", "繪師", "作品群組", "閱讀心得",
    ]
    pur_headers = [
        "購買日期", "書名", "集數", "版本", "作者", "出版社", "出版日", "定價", "優惠價",
        "書店來源", "連結", "加入日期", "備註",
        "載體類型", "閱讀進度", "個人評分", "書櫃位置", "書況", "借閱狀態", "社團",
        "ISBN", "辨識鍵", "系統ID", "系列名", "簽名書", "完結", "繪師", "作品群組", "閱讀心得",
    ]
    tracked_headers = [
        "啟用追蹤", "系列名", "目前最高集數", "追蹤來源",
        "待買冊數", "已買冊數", "最新更新日", "備註", "已合併舊名稱", "作品群組",
    ]
    doujin_headers = [
        "啟用新刊通知", "社團名稱", "關聯繪師／作者",
        "Melonbooks ID", "虎之穴 ID", "簽名本關注",
        "Pixiv", "X(Twitter)", "官網", "備註", "最後巡檢時間", "社團ID",
    ]

    doujin_rows = []
    for c in (sheet_state.get("doujin_circles") or []):
        if not isinstance(c, dict):
            continue
        auths = c.get("authors")
        auth_str = " / ".join(str(x) for x in auths) if isinstance(auths, list) else str(c.get("關聯繪師／作者") or auths or "")
        doujin_rows.append({
            "啟用新刊通知": bool(c.get("notify_new_releases", c.get("啟用新刊通知", False))),
            "社團名稱": str(c.get("circle_name") or c.get("社團名稱") or ""),
            "關聯繪師／作者": auth_str,
            "Melonbooks ID": str(c.get("melon_circle_id") or c.get("Melonbooks ID") or ""),
            "虎之穴 ID": str(c.get("tora_circle_id") or c.get("虎之穴 ID") or ""),
            "簽名本關注": bool(c.get("watch_signature", c.get("簽名本關注", True))),
            "Pixiv": str(c.get("pixiv_url") or c.get("Pixiv") or ""),
            "X(Twitter)": str(c.get("twitter_url") or c.get("X(Twitter)") or ""),
            "官網": str(c.get("site_url") or c.get("官網") or ""),
            "備註": str(c.get("note") or c.get("備註") or ""),
            "最後巡檢時間": str(c.get("last_crawled_at") or c.get("最後巡檢時間") or ""),
            "社團ID": str(c.get("id") or c.get("circle_id") or c.get("社團ID") or ""),
        })

    specs = [
        ("待購買清單", sheet_state.get("wishlist") or [], wl_headers, "1E3A8A"),
        ("電子書待購買清單", sheet_state.get("ebook_wishlist") or [], wl_headers, "0F766E"),
        ("已購買清單(新)", sheet_state.get("purchased") or [], pur_headers, "14532D"),
        ("追蹤系列", sheet_state.get("tracked") or [], tracked_headers, "4C1D95"),
        ("同人社團", doujin_rows, doujin_headers, "831843"),
    ]

    header_font = Font(bold=True, color="FFFFFF")
    for sheet_name, rows, headers, bg_hex in specs:
        ws = wb.create_sheet(title=sheet_name)
        fill = PatternFill(start_color=bg_hex, end_color=bg_hex, fill_type="solid")
        ws.append(headers)
        for col_idx in range(1, len(headers) + 1):
            cell = ws.cell(row=1, column=col_idx)
            cell.font = header_font
            cell.fill = fill
        ws.freeze_panes = "A2"

        for r in rows:
            row_vals = []
            for h in headers:
                v = r.get(h, "")
                if h in ("定價", "優惠價"):
                    p = _to_price(v)
                    row_vals.append(p if p > 0 else "")
                elif h == "個人評分":
                    try:
                        rv = int(str(v).strip())
                        row_vals.append(rv if 1 <= rv <= 5 else "")
                    except Exception:
                        row_vals.append("")
                elif h in ("ISBN", "辨識鍵", "系統ID"):
                    row_vals.append(str(v or ""))
                else:
                    row_vals.append(v)
            ws.append(row_vals)
            # 確保 ISBN / 辨識鍵 / 系統ID 保持純文字
            for txt_col in ("ISBN", "辨識鍵", "系統ID"):
                if txt_col in headers:
                    ci = headers.index(txt_col) + 1
                    ws.cell(row=ws.max_row, column=ci).number_format = "@"

        ws.auto_filter.ref = ws.dimensions

    output_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(str(output_path))
    return output_path


_SHARE_EXCLUDE_TOP = {
    "config.json",
    "config.json.bak",
    "config.json.tmp",
    "config.legacy.json",
    "data",
    "logs",
    "exports",
}


def build_clean_share_zip(app_root: Path, output_zip: Path) -> Dict[str, Any]:
    """
    打包「可安全分享給親友的乾淨 .zip 壓縮檔」，嚴格排除 config.json、config.legacy.json、data/（含私密圖庫）、logs/、exports/ 與快取檔。
    """
    output_zip.parent.mkdir(parents=True, exist_ok=True)
    file_count = 0
    excluded_seen: List[str] = []

    with zipfile.ZipFile(output_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for entry in sorted(app_root.iterdir()):
            name = entry.name
            if (
                name in _SHARE_EXCLUDE_TOP
                or name.endswith((".zip", ".bak", ".tmp", ".legacy.json"))
                or name.startswith("config.json.")
                or name == "__pycache__"
            ):
                excluded_seen.append(name)
                continue
            if entry.is_file():
                zf.write(entry, arcname=f"BookTracker/{name}")
                file_count += 1
            elif entry.is_dir():
                for sub in sorted(entry.rglob("*")):
                    if sub.is_dir():
                        continue
                    rel_parts = sub.relative_to(app_root).parts
                    if any(part == "__pycache__" or part.endswith(".pyc") for part in rel_parts):
                        continue
                    zf.write(sub, arcname=f"BookTracker/{sub.relative_to(app_root).as_posix()}")
                    file_count += 1

    return {
        "zip_path": str(output_zip),
        "file_count": file_count,
        "size_bytes": output_zip.stat().st_size if output_zip.exists() else 0,
        "excluded": excluded_seen,
    }


_LEND_TAG_RE = re.compile(r"\[借出:([^\]|]+)(?:\|([^\]]*))?\]")


def parse_lending_tag(note: Any) -> Optional[Dict[str, str]]:
    """從備註解析借出標記 [借出:對象|YYYY-MM-DD]。"""
    m = _LEND_TAG_RE.search(str(note or ""))
    if not m:
        return None
    return {"borrower": m.group(1).strip(), "date": (m.group(2) or "").strip()}


def set_lending_tag(note: Any, borrower: str = "", lend_date: str = "") -> str:
    """新增、更新或移除備註中的 [借出:對象|日期] 標記（完整保留 [電子書] 與其他原有備註）。"""
    cleaned = _LEND_TAG_RE.sub("", str(note or "")).strip()
    cleaned = re.sub(r"\s{2,}", " ", cleaned)
    b = str(borrower or "").strip().replace("]", "").replace("|", "")
    if not b:
        return cleaned
    d = str(lend_date or datetime.now().strftime("%Y-%m-%d")).strip()
    tag = f"[借出:{b}|{d}]"
    return f"{cleaned} {tag}".strip() if cleaned else tag


def _safe_price_int(val: Any) -> int:
    if val is None or val == "":
        return 0
    if isinstance(val, (int, float)):
        return max(0, int(round(val)))
    m = re.search(r"\d+", str(val).replace(",", ""))
    return int(m.group(0)) if m else 0


def compute_upcoming_releases(
    sheet_state: Optional[Dict[str, Any]],
    latest_books: Optional[List[Dict[str, Any]]] = None,
    days_ahead: int = 7,
    vip_cfg: Optional[Dict[str, Any]] = None,
    today_date: Optional[Any] = None,
) -> List[Dict[str, Any]]:
    """
    彙整未來 N 天（含今天，days_left = 0..days_ahead）即將發售的書籍：
    來源涵蓋「實體待購買清單」、「電子書待購買清單」以及最新書單中命中「特別關注／追蹤系列」的預購新書。
    """
    today = today_date or datetime.now().date()
    st = sheet_state or {}
    out: List[Dict[str, Any]] = []
    seen: set = set()

    def _try_add(
        title: str,
        pub_date_raw: str,
        publisher: str,
        edition: str,
        price: Any,
        source_label: str,
        is_vip: bool = False,
        url: str = "",
        isbn: str = "",
        book_key: str = "",
    ) -> None:
        ds = str(pub_date_raw or "").strip()[:10]
        if len(ds) < 10:
            return
        try:
            d = datetime.strptime(ds, "%Y-%m-%d").date()
        except ValueError:
            return
        delta = (d - today).days
        if delta < 0 or delta > max(0, int(days_ahead)):
            return
        p = parse_book_title(title)
        dk = (book_key or p.book_key or title).strip().lower()
        if dk in seen:
            return
        seen.add(dk)
        if not is_vip and vip_cfg:
            matched, _ = match_vip_watch({"title": title, "series_name": p.series_name, "author": ""}, vip_cfg)
            is_vip = matched
        out.append({
            "book_key": book_key or p.book_key or title,
            "title": title,
            "publisher": normalize_publisher(publisher),
            "edition": edition or p.edition or "普通版",
            "publish_date": ds,
            "days_left": delta,
            "days_label": "🔥 今天發售" if delta == 0 else ("⏰ 明天發售" if delta == 1 else f"📅 {delta} 天後發售"),
            "price": _safe_price_int(price),
            "source_label": source_label,
            "is_vip": is_vip,
            "url": url or "",
            "isbn": isbn or "",
        })

    for src_label, rows in (
        ("待購買清單（實體）", st.get("wishlist") or []),
        ("電子書待購買清單", st.get("ebook_wishlist") or []),
    ):
        for r in rows:
            t = str(r.get("書名") or "").strip()
            if not t:
                continue
            _try_add(
                title=t,
                pub_date_raw=str(r.get("出版日") or ""),
                publisher=str(r.get("出版社") or ""),
                edition=str(r.get("版本") or ""),
                price=r.get("優惠價") or r.get("定價"),
                source_label=src_label,
                url=str(r.get("連結") or ""),
                isbn=str(r.get("ISBN") or ""),
                book_key=str(r.get("辨識鍵") or ""),
            )

    for b in (latest_books or []):
        if b.get("is_blacklisted") or b.get("dismissed"):
            continue
        if not (b.get("is_vip") or b.get("is_tracked")):
            continue
        if b.get("existing_status") == "已購買":
            continue
        _try_add(
            title=str(b.get("title") or "").strip(),
            pub_date_raw=str(b.get("publish_date") or ""),
            publisher=str(b.get("publisher") or ""),
            edition=str(b.get("edition") or ""),
            price=b.get("sale_price") or b.get("list_price"),
            source_label="👑 特別關注新書" if b.get("is_vip") else "⭐ 追蹤續集新書",
            is_vip=bool(b.get("is_vip")),
            url=str(b.get("url") or ""),
            isbn=str(b.get("isbn") or ""),
            book_key=str(b.get("book_key") or ""),
        )

    out.sort(key=lambda x: (x["days_left"], 0 if x["is_vip"] else 1, x["title"]))
    return out


def find_similar_book_groups(
    sheet_state: Optional[Dict[str, Any]],
    include_wishlist: bool = True,
    ignored_groups: Optional[List[Dict[str, Any]]] = None,
    normalized_book_hashes: Optional[Dict[str, str]] = None,
    series_groups: Optional[List[Dict[str, Any]]] = None,
    separated_pair_keys: Optional[set[str]] = None,
) -> Dict[str, Any]:
    """
    v3.0.3 / v4.1.0：掃描「已購買清單(新)」（並可選一併納入「實體／電子待購買清單」），
    將名稱相近或同系列但格式不一致的書籍自動成群排列，供三階段「書名／集數一致化整理精靈」使用，
    並支援自動排除使用者已標記「✅ 已整理完成」的群組（若出現新重複錄入仍會自動重新浮出提醒）。
    """
    st = sheet_state or {}
    buckets: List[Tuple[str, str, List[Dict[str, Any]]]] = [
        ("purchased", "📚 已購買清單(新)", list(st.get("purchased") or [])),
    ]
    if include_wishlist:
        buckets.append(("physical", "📦 實體待購", list(st.get("wishlist") or [])))
        buckets.append(("ebook", "📱 電子待購", list(st.get("ebook_wishlist") or [])))

    all_books: List[Dict[str, Any]] = []
    idx_counter = 0
    for stype, slabel, rows in buckets:
        for r in rows:
            title = str(r.get("書名") or "").strip()
            if not title:
                continue
            sig_clean = extract_signed_title_cleanup(title)
            clean_signed_title = str(sig_clean.get("clean_title") or title).strip() or title
            p = parse_book_title(clean_signed_title)
            orig_vol = str(r.get("集數") or "").strip()
            vol_guess = orig_vol or p.volume_label or ""
            orig_ed = str(r.get("版本") or "").strip() or p.edition or "普通版"
            bk = str(r.get("辨識鍵") or title).strip()
            isbn = normalize_isbn(str(r.get("ISBN") or ""))
            raw_row = r.get("_row")
            try:
                row_num = int(raw_row) if raw_row not in (None, "") else 0
            except Exception:
                row_num = 0
            pur_date = str(r.get("購買日期") or "").strip()
            pub_date = str(r.get("出版日") or "").strip()
            price_val = r.get("優惠價")
            if price_val in (None, ""):
                price_val = r.get("定價")
            price_str = "" if price_val in (None, "") else str(price_val).strip()
            orig_signed_val = normalize_signed_flag(r.get("簽名書"))
            row_series_clean = str(p.series_name or clean_signed_title).strip()
            all_books.append({
                "uid": f"{stype}::{idx_counter}",
                "row_num": row_num,
                "record_id": str(r.get("系統ID") or "").strip(),
                "sheet_type": stype,
                "sheet_label": slabel,
                "orig_title": title,
                "orig_vol": orig_vol,
                "vol_guess": vol_guess,
                "orig_edition": orig_ed,
                "orig_isbn": isbn,
                "book_key": bk,
                "publisher": normalize_publisher(str(r.get("出版社") or "")),
                "author": str(r.get("作者") or "").strip(),
                "date": pur_date or pub_date,
                "purchased_date": pur_date,
                "publish_date": pub_date,
                "sale_price": price_str,
                "store": str(r.get("書店來源") or "").strip(),
                "note": str(r.get("備註") or "").strip(),
                "orig_series": str(r.get("系列名") or "").strip(),
                "row_series": row_series_clean,
                "orig_signed": orig_signed_val,
                "is_signed": orig_signed_val == "是" or bool(sig_clean.get("is_signed")),
                "clean_signed_title": clean_signed_title,
                "signed_event_note": str(sig_clean.get("event_note") or ""),
                "needs_signed_cleanup": bool(
                    sig_clean.get("is_signed")
                    and (clean_signed_title != title or orig_signed_val != "是")
                ),
                "orig_completed": normalize_completed_flag(r.get("完結")),
                "is_completed": normalize_completed_flag(r.get("完結")) == "是" or is_final_volume_title(title),
                "parsed_series": str(r.get("系列名") or "").strip() or row_series_clean or title,
                "parsed_series_key": make_series_key(str(r.get("系列名") or "").strip()) if str(r.get("系列名") or "").strip() else (p.series_key or re.sub(r"\s+", "", clean_signed_title).lower()),
                "volume_num": p.volume_num if p.volume_num is not None else 9999.0,
                "is_dup": False,
                "dup_reason": "",
                "is_isbn_conflict": False,
                "isbn_conflict_reason": "",
                "is_isbn_invalid": False,
                "isbn_invalid_reason": "",
            })
            idx_counter += 1

    # v3.0.4 / v5.1.12：自動區分「⚠️ 疑似重複錄入」與「🔢 疑似 ISBN 誤植衝突／格式異常」（放行 471/JAN 非 ISBN 條碼）
    from core.rules.title import validate_isbn_check_digit

    isbn_buckets: Dict[Tuple[str, str], List[Dict[str, Any]]] = defaultdict(list)
    isbn_global_buckets: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    sv_counter: Dict[Tuple[str, str, str, str], int] = defaultdict(int)

    def _vol_dup_sig(b: Dict[str, Any]) -> str:
        vn = b.get("volume_num")
        if isinstance(vn, (int, float)) and vn < 9000:
            return str(int(vn)) if float(vn).is_integer() else str(vn)
        vg = re.sub(r"\s+", "", str(b.get("vol_guess") or "")).lstrip("0").lower()
        return vg or re.sub(r"\s+", "", str(b.get("orig_title") or "")).lower()

    for b in all_books:
        st_k = b["sheet_type"]
        raw_isbn = b["orig_isbn"]
        if raw_isbn:
            v_res = validate_isbn_check_digit(raw_isbn)
            if not v_res.get("ok"):
                b["is_isbn_invalid"] = True
                b["isbn_invalid_reason"] = str(v_res.get("reason") or "ISBN 格式異常")
            isbn_buckets[(st_k, raw_isbn)].append(b)
            isbn_global_buckets[raw_isbn].append(b)
        sv_counter[(st_k, b["parsed_series_key"], _vol_dup_sig(b), b["orig_edition"] or "普通版")] += 1

    for b in all_books:
        st_k = b["sheet_type"]
        raw_isbn = b["orig_isbn"]
        b_sv = (b["parsed_series_key"], _vol_dup_sig(b))
        same_sheet_peers = [x for x in isbn_buckets.get((st_k, raw_isbn), []) if x["uid"] != b["uid"]] if raw_isbn else []
        if same_sheet_peers:
            # 交叉檢查撞碼對象：同系列同集數才判定買重；集數或書名不同判定為「疑似 ISBN 誤植」不誤傷！
            same_sv_peers = [x for x in same_sheet_peers if (x["parsed_series_key"], _vol_dup_sig(x)) == b_sv]
            diff_sv_peers = [x for x in same_sheet_peers if (x["parsed_series_key"], _vol_dup_sig(x)) != b_sv]
            if same_sv_peers:
                b["is_dup"] = True
                b["dup_reason"] = f"重複 ISBN 且同集數（同分頁 {len(same_sv_peers) + 1} 筆）"
            if diff_sv_peers:
                peer_names = "／".join(x["orig_title"] for x in diff_sv_peers[:2])
                more_txt = f" 等 {len(diff_sv_peers)} 本" if len(diff_sv_peers) > 2 else ""
                b["is_isbn_conflict"] = True
                b["isbn_conflict_reason"] = f"疑似 ISBN 誤植：與《{peer_names}》{more_txt}撞碼，但集數或書名不同"
        if not b["is_dup"] and sv_counter[(st_k, b["parsed_series_key"], _vol_dup_sig(b), b["orig_edition"] or "普通版")] >= 2:
            cnt_sv = sv_counter[(st_k, b["parsed_series_key"], _vol_dup_sig(b), b["orig_edition"] or "普通版")]
            b["is_dup"] = True
            b["dup_reason"] = f"同集數疑似重複（同分頁 {cnt_sv} 筆）"
        # 跨分頁撞碼且不同書／不同集數也標記為疑似 ISBN 誤植（不當作買重）
        if raw_isbn and not b["is_isbn_conflict"]:
            cross_diff = [
                x for x in isbn_global_buckets.get(raw_isbn, [])
                if x["uid"] != b["uid"] and (x["parsed_series_key"], _vol_dup_sig(x)) != b_sv
            ]
            if cross_diff:
                peer_names = "／".join(x["orig_title"] for x in cross_diff[:2])
                b["is_isbn_conflict"] = True
                b["isbn_conflict_reason"] = f"疑似跨分頁 ISBN 誤植：與《{peer_names}》撞碼，但集數或書名不同"

    # 按解析出的 series_key 先分桶，再以 Union-Find 合併相似系列鍵
    by_sk: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    sk_label: Dict[str, str] = {}
    for b in all_books:
        sk = b["parsed_series_key"]
        by_sk[sk].append(b)
        cur_lbl = sk_label.get(sk, "")
        if not cur_lbl or len(b["parsed_series"]) < len(cur_lbl):
            sk_label[sk] = b["parsed_series"]

    sk_list = sorted(by_sk.keys())
    parent = {sk: sk for sk in sk_list}

    def _find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def _union(a: str, b: str) -> None:
        ra, rb = _find(a), _find(b)
        if ra != rb:
            parent[rb] = ra

    # v5.0.9：與「🧭 系列關係中心」雙向聯動——建立作品群組成員索引與防誤併集合
    from core.rules.series import detect_relation_type, extract_arc_signature

    sk_group_info: Dict[str, Dict[str, Any]] = {}
    group_member_sks: Dict[str, set[str]] = defaultdict(set)
    for grp in (series_groups or []):
        if not isinstance(grp, dict):
            continue
        gid = str(grp.get("group_id") or "").strip()
        gname = str(grp.get("group_name") or "").strip()
        for m in (grp.get("members") or []):
            if not isinstance(m, dict):
                continue
            msk = make_series_key(str(m.get("series_name") or m.get("series_key") or ""))
            if not msk:
                continue
            rel_code = str(m.get("relation_type") or "").strip() or detect_relation_type(str(m.get("series_name") or ""))[0]
            sk_group_info[msk] = {
                "group_id": gid,
                "group_name": gname,
                "relation_type": rel_code,
                "series_name": str(m.get("series_name") or "").strip(),
            }
            if gid:
                group_member_sks[gid].add(msk)

    sep_pairs = set(separated_pair_keys or set())

    def _pair_is_separated(sk_a: str, sk_b: str) -> bool:
        # 1. 同作品群組內已明確拆分為不同子系列（例：本篇 vs 2年級篇／外傳）→ 強制各自成排！
        ga = sk_group_info.get(sk_a)
        gb = sk_group_info.get(sk_b)
        if ga and gb and ga.get("group_id") and ga.get("group_id") == gb.get("group_id") and sk_a != sk_b:
            return True
        # 2. 決策紀錄已標記 series_distinct / series_franchise
        la = sk_label.get(sk_a, sk_a)
        lb = sk_label.get(sk_b, sk_b)
        pk_label = "pair:" + "|".join(sorted((la.lower(), lb.lower())))
        pk_key = "pair:" + "|".join(sorted((sk_a.lower(), sk_b.lower())))
        if pk_label in sep_pairs or pk_key in sep_pairs:
            return True
        # 3. 統一規則引擎偵測到不同篇別／續作／前作／外傳簽章（例：本篇 vs 2年級篇 vs 3年級篇 vs 外傳）
        arc_a = extract_arc_signature(la)
        arc_b = extract_arc_signature(lb)
        if arc_a != arc_b:
            return True
        return False

    # 預先計算正規化純字元鍵以快速偵測前綴包含／高相似度
    norm_map = {sk: re.sub(r"[\s\-_:：~～・．.、，,！!？?（）()\[\]【】〈〉《》「」『』]+", "", sk).lower() for sk in sk_list}
    for i in range(len(sk_list)):
        ka = sk_list[i]
        na = norm_map[ka]
        if len(na) < 3:
            continue
        for j in range(i + 1, len(sk_list)):
            kb = sk_list[j]
            nb = norm_map[kb]
            if len(nb) < 3:
                continue
            # 快速過濾：首字元無交集且長度差太大時略過
            if na[0] != nb[0] and na[:2] not in nb and nb[:2] not in na:
                continue
            short_n, long_n = (na, nb) if len(na) <= len(nb) else (nb, na)
            similar = False
            if len(short_n) >= 4 and (long_n.startswith(short_n) or short_n in long_n):
                similar = True
            else:
                sm = SequenceMatcher(None, na, nb)
                ratio = sm.ratio()
                matched_chars = sum(b.size for b in sm.get_matching_blocks())
                if ratio >= 0.66 or (len(short_n) >= 4 and (matched_chars / len(short_n)) >= 0.78):
                    similar = True
            if similar and not _pair_is_separated(ka, kb):
                _union(ka, kb)

    # 彙整每個連通元件（同步幫 all_books 每本書附上所屬 group_key / group_dup_count，供關鍵字搜尋頁與步驟 3 直接標記已整理！）
    comp_sks: Dict[str, List[str]] = defaultdict(list)
    for sk in sk_list:
        comp_sks[_find(sk)].append(sk)

    ignored_map: Dict[str, Dict[str, Any]] = {}
    for ig in (ignored_groups or []):
        if isinstance(ig, dict):
            k_ig = str(ig.get("key") or "").strip().lower()
            if k_ig:
                ignored_map[k_ig] = ig
        elif isinstance(ig, str) and ig.strip():
            ignored_map[ig.strip().lower()] = {"key": ig.strip().lower(), "label": ig.strip(), "dup_count": 0}

    std_fmt_re = re.compile(r"^.+ \(\d{2,3}(?:\.\d+)?|全\)(?: .+)?$")
    groups: List[Dict[str, Any]] = []
    skipped_ignored_count = 0
    for root_sk, members in comp_sks.items():
        books_in_grp: List[Dict[str, Any]] = []
        for msk in members:
            books_in_grp.extend(by_sk[msk])
        if not books_in_grp:
            continue
        distinct_series = sorted({b["parsed_series"] for b in books_in_grp})
        suggested_series = min(distinct_series, key=lambda s: (len(s), s))
        group_key = _norm_match_str(suggested_series) or str(root_sk).lower()

        # v4.2.0 修正：不再把「不同副標／續篇」（例如本傳 vs -after the end／外傳）只因同集數就誤判為紅字疑似重複！
        # 只有「相同正規化純字元系列鍵（僅差空白／標點）」＋同分頁＋同集數＋同版本才視為群組內重複。
        grp_sv_cnt: Dict[Tuple[str, str, str, str], int] = defaultdict(int)
        for b in books_in_grp:
            p_norm = norm_map.get(b["parsed_series_key"], b["parsed_series_key"])
            grp_sv_cnt[(b["sheet_type"], p_norm, _vol_dup_sig(b), b["orig_edition"] or "普通版")] += 1
        for b in books_in_grp:
            p_norm = norm_map.get(b["parsed_series_key"], b["parsed_series_key"])
            c_g = grp_sv_cnt[(b["sheet_type"], p_norm, _vol_dup_sig(b), b["orig_edition"] or "普通版")]
            if not b["is_dup"] and c_g >= 2:
                b["is_dup"] = True
                b["dup_reason"] = f"同系列同集數疑似重複（{c_g} 筆）"

        dup_cnt = sum(1 for b in books_in_grp if b.get("is_dup"))
        isbn_issue_cnt = sum(1 for b in books_in_grp if b.get("is_isbn_conflict") or b.get("is_isbn_invalid"))
        for b in books_in_grp:
            b["group_key"] = group_key
            b["group_label"] = suggested_series
            b["group_book_count"] = len(books_in_grp)
            b["group_dup_count"] = dup_cnt
            b["group_isbn_issue_count"] = isbn_issue_cnt

        if len(books_in_grp) < 2 and isbn_issue_cnt == 0:
            continue
        has_split = len(members) >= 2
        # 檢查同系列內書名格式是否不一致（如沒符合「系列名 (01)」或夾雜空白/全形括號/沒補零）
        fmt_sigs = set()
        non_std_cnt = 0
        for b in books_in_grp:
            t = b["orig_title"]
            if " (" in t and re.search(r" \(\d{2,}(?:\.\d+)?\)", t):
                fmt_sigs.add("space_pad_paren")
            elif re.search(r"\(\d{2,}\)", t):
                fmt_sigs.add("tight_pad_paren")
            elif re.search(r"[（(]\d[)）]", t):
                fmt_sigs.add("unpadded_paren")
            elif re.search(r"\s+\d{1,3}$", t):
                fmt_sigs.add("space_num")
            else:
                fmt_sigs.add("other")
            if not re.search(r" \((?:\d{2,}(?:\.\d+)?|全)\)", t):
                non_std_cnt += 1
        has_fmt_mix = (len(fmt_sigs) >= 2) or (non_std_cnt > 0 and len(books_in_grp) >= 2)
        has_dups = dup_cnt >= 2
        has_isbn_issues = isbn_issue_cnt > 0
        if not has_split and not has_fmt_mix and not has_dups and not has_isbn_issues:
            continue

        books_in_grp.sort(key=lambda b: (b["volume_num"], b["orig_title"], b.get("row_num", 0)))
        ig_rec = ignored_map.get(group_key)
        if ig_rec is not None:
            prev_dup = int(ig_rec.get("dup_count") or 0)
            # 若使用者已標記為「已整理完成」，直接跳過；除非後續出現「新的重複錄入」才重新提醒
            if not (has_dups and dup_cnt > prev_dup):
                skipped_ignored_count += 1
                continue

        # v4.15.0：決策紀錄（record_id + title_hash）過濾——整組書籍皆已確認一致化且未異動書名時不再重複出現
        if normalized_book_hashes and not has_dups and books_in_grp:
            from core.db.repositories.decisions_repo import DecisionsRepository
            all_confirmed = True
            for b in books_in_grp:
                rid = str(b.get("record_id") or "").strip()
                if not rid or rid not in normalized_book_hashes:
                    all_confirmed = False
                    break
                cur_h = DecisionsRepository.compute_title_hash(
                    b.get("orig_title") or "",
                    b.get("orig_series") or "",
                    b.get("orig_vol") or "",
                )
                if normalized_book_hashes.get(rid) != cur_h:
                    all_confirmed = False
                    break
            if all_confirmed:
                skipped_ignored_count += 1
                continue

        reasons = []
        if has_dups:
            reasons.append(f"⚠️ 含 {dup_cnt} 筆疑似重複")
        if has_isbn_issues:
            reasons.append(f"🔢 含 {isbn_issue_cnt} 筆 ISBN 異常／撞碼")
        if has_split:
            reasons.append(f"疑似分裂成 {len(members)} 個系列名")
        elif has_fmt_mix:
            reasons.append(f"集數／書名格式不一致（{non_std_cnt} 本可規格化）")
        reason = "・".join(reasons)

        # v5.0.9：補齊所屬作品群組與續作／前作／外傳類型標籤供書名一致化卡片顯示聯動徽章
        from core.rules.series import RELATION_TYPE_LABELS
        wg_info = None
        for msk in members:
            if msk in sk_group_info:
                wg_info = sk_group_info[msk]
                break
        if wg_info:
            rel_code = str(wg_info.get("relation_type") or "main")
            rel_label = RELATION_TYPE_LABELS.get(rel_code, "本篇")
            wg_name = str(wg_info.get("group_name") or "")
            wg_id = str(wg_info.get("group_id") or "")
        else:
            rel_code, rel_label = detect_relation_type(suggested_series)
            wg_name = ""
            wg_id = ""

        groups.append({
            "group_id": f"grp_{len(groups) + 1}",
            "group_key": group_key,
            "suggested_series": suggested_series,
            "distinct_series": distinct_series,
            "has_split": has_split,
            "has_duplicates": has_dups,
            "dup_count": dup_cnt,
            "has_isbn_issues": has_isbn_issues,
            "isbn_issue_count": isbn_issue_cnt,
            "reason": reason,
            "book_count": len(books_in_grp),
            "purchased_count": sum(1 for b in books_in_grp if b["sheet_type"] == "purchased"),
            "wishlist_count": sum(1 for b in books_in_grp if b["sheet_type"] != "purchased"),
            "work_group": wg_name,
            "work_group_id": wg_id,
            "relation_type": rel_code,
            "relation_label": rel_label,
            "books": books_in_grp,
        })

    # 優先把「含疑似重複」、「含 ISBN 異常／撞碼」與「疑似分裂多系列」排最前面，其次依冊數由多到少
    groups.sort(key=lambda g: (0 if g["has_duplicates"] else (1 if g.get("has_isbn_issues") else (2 if g["has_split"] else 3)), -g["book_count"], g["suggested_series"]))
    all_books.sort(key=lambda b: (b["parsed_series"], b["volume_num"], b["orig_title"], b.get("row_num", 0)))
    signed_cleanup_books = [b for b in all_books if b.get("needs_signed_cleanup")]
    isbn_anomaly_books = [b for b in all_books if b.get("is_isbn_conflict") or b.get("is_isbn_invalid")]
    return {
        "groups": groups,
        "all_books": all_books,
        "signed_cleanup_books": signed_cleanup_books,
        "signed_cleanup_count": len(signed_cleanup_books),
        "isbn_anomaly_books": isbn_anomaly_books,
        "isbn_anomaly_count": len(isbn_anomaly_books),
        "split_group_count": sum(1 for g in groups if g["has_split"]),
        "dup_group_count": sum(1 for g in groups if g["has_duplicates"]),
        "isbn_issue_group_count": sum(1 for g in groups if g.get("has_isbn_issues")),
        "dup_book_count": sum(1 for b in all_books if b.get("is_dup")),
        "skipped_ignored_count": skipped_ignored_count,
    }
