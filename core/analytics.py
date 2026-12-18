"""
進階書庫分析與工具引擎（core/analytics.py，v2.5.0）
============================================================
提供：
  1. 👑 特別關注（VIP Watch）與 🚫 黑名單（Blacklist）精準匹配引擎
  2. 💰 藏書預算與消費統計儀表板（實體／電子書／已購／出版社佔比／月度消費）
  3. 🔍 斷集／漏集偵測器（Gap Detector，自動揪出系列漏收的中間集數）
  4. 📥 雲端試算表一鍵離線備份為 Excel（.xlsx）
  5. 📦 一鍵匯出「去識別化乾淨分享壓縮包（.zip）」（嚴格排除 config / data / logs）
"""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Set, Tuple
import zipfile

from core.normalizer import normalize_publisher, parse_book_title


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
    """檢查書籍是否命中「特別關注（VIP）」條件（系列書名／作者／關鍵字）。"""
    if not vip_cfg:
        return False, []
    title = str(book.get("title") or "")
    author = str(book.get("author") or "")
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
    hay_kw = f"{title} {edition} {author}".lower()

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

    for kw in _clean_rule_list(vip_cfg.get("keywords")):
        kl = kw.lower()
        if kl and kl in hay_kw:
            reasons.append(f"關鍵字：{kw}")

    return bool(reasons), reasons


# v2.8.0 統合各網路書店官方子分類的通用題材／受眾標準目錄（供全族群自由勾選排除）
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
    hay_kw = f"{title} {edition} {author}".lower()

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


def compute_collection_stats(sheet_state: Optional[Dict[str, Any]], today_str: Optional[str] = None) -> Dict[str, Any]:
    """依據 Google 試算表目前狀態計算購書預算（含已發售／未發售預購拆解）、已購花費、折扣節省、出版社佔比與月度統計。"""
    st = sheet_state or {}
    phys_rows = st.get("wishlist") or []
    ebook_rows = st.get("ebook_wishlist") or []
    pur_rows = st.get("purchased") or []
    today_ymd = today_str or datetime.now().strftime("%Y-%m-%d")
    this_year = today_ymd[:4]

    def _agg(rows: List[Dict[str, Any]]) -> Tuple[int, int, int, int, int, int, int, int]:
        cnt = 0
        list_sum = 0
        sale_sum = 0
        saved_sum = 0
        rel_cnt = 0
        rel_sale = 0
        unrel_cnt = 0
        unrel_sale = 0
        for r in rows:
            if not str(r.get("書名") or "").strip():
                continue
            cnt += 1
            lp = _to_price(r.get("定價"))
            sp = _to_price(r.get("優惠價"))
            eff = sp or lp
            list_eff = lp or sp
            list_sum += list_eff
            sale_sum += eff
            if list_eff > eff > 0:
                saved_sum += list_eff - eff
            if _is_unreleased_date(r.get("出版日"), today_ymd):
                unrel_cnt += 1
                unrel_sale += eff
            else:
                rel_cnt += 1
                rel_sale += eff
        return cnt, list_sum, sale_sum, saved_sum, rel_cnt, rel_sale, unrel_cnt, unrel_sale

    p_cnt, p_list, p_sale, p_saved, p_rel_cnt, p_rel_sale, p_unrel_cnt, p_unrel_sale = _agg(phys_rows)
    e_cnt, e_list, e_sale, e_saved, e_rel_cnt, e_rel_sale, e_unrel_cnt, e_unrel_sale = _agg(ebook_rows)
    b_cnt, b_list, b_sale, b_saved, _, _, _, _ = _agg(pur_rows)

    year_cnt = 0
    year_cost = 0
    month_map: Dict[str, Dict[str, int]] = defaultdict(lambda: {"count": 0, "cost": 0})
    for r in pur_rows:
        if not str(r.get("書名") or "").strip():
            continue
        pdate = str(r.get("購買日期") or r.get("出版日") or "").strip()
        sp = _to_price(r.get("優惠價")) or _to_price(r.get("定價"))
        if pdate.startswith(this_year):
            year_cnt += 1
            year_cost += sp
        m = re.match(r"^(20\d{2}-\d{2})", pdate)
        if m:
            ym = m.group(1)
            month_map[ym]["count"] += 1
            month_map[ym]["cost"] += sp

    pub_map: Dict[str, Dict[str, Any]] = {}
    for bucket, rows in (("physical", phys_rows), ("ebook", ebook_rows), ("purchased", pur_rows)):
        for r in rows:
            if not str(r.get("書名") or "").strip():
                continue
            pub = normalize_publisher(str(r.get("出版社") or "")) or "未標示"
            rec = pub_map.setdefault(pub, {"publisher": pub, "physical": 0, "ebook": 0, "purchased": 0, "total": 0, "cost": 0})
            rec[bucket] += 1
            rec["total"] += 1
            rec["cost"] += _to_price(r.get("優惠價")) or _to_price(r.get("定價"))

    top_pubs = sorted(pub_map.values(), key=lambda x: (-x["total"], x["publisher"]))[:12]
    recent_months = [
        {"month": ym, "count": month_map[ym]["count"], "cost": month_map[ym]["cost"]}
        for ym in sorted(month_map.keys())[-12:]
    ]

    return {
        "physical_wishlist_count": p_cnt,
        "physical_wishlist_cost": p_sale,
        "physical_released_count": p_rel_cnt,
        "physical_released_cost": p_rel_sale,
        "physical_unreleased_count": p_unrel_cnt,
        "physical_unreleased_cost": p_unrel_sale,
        "ebook_wishlist_count": e_cnt,
        "ebook_wishlist_cost": e_sale,
        "ebook_released_count": e_rel_cnt,
        "ebook_released_cost": e_rel_sale,
        "ebook_unreleased_count": e_unrel_cnt,
        "ebook_unreleased_cost": e_unrel_sale,
        "wishlist_total_count": p_cnt + e_cnt,
        "wishlist_total_cost": p_sale + e_sale,
        "wishlist_total_list": p_list + e_list,
        "wishlist_saved": p_saved + e_saved,
        "purchased_count": b_cnt,
        "purchased_total_cost": b_sale,
        "purchased_total_list": b_list,
        "purchased_saved": b_saved,
        "this_year": this_year,
        "this_year_count": year_cnt,
        "this_year_cost": year_cost,
        "total_books": p_cnt + e_cnt + b_cnt,
        "by_publisher": top_pubs,
        "by_month": recent_months,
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
) -> List[Dict[str, Any]]:
    """
    掃描所有藏書分頁（待購買清單、電子書待購買清單、已購買清單(新)、舊已購買），
    自動歸併「主標題＋副標題」同系列分裂（排除外傳／短篇集等衍生作），
    揪出同系列中「缺少的中間集數」（例如已收 1,2,3,5 -> 提示缺少第 4 集）。
    """
    st = sheet_state or {}
    series_data: Dict[str, Dict[str, Any]] = {}

    def _add(title: str, vols: List[int], pub: str, bucket: str):
        if not title or not vols:
            return
        p = parse_book_title(title)
        sk = p.series_key
        if not sk or len(sk) < 2:
            return
        rec = series_data.setdefault(
            sk,
            {
                "series_key": sk,
                "series_name": p.series_name,
                "publisher": "",
                "purchased_vols": set(),
                "wishlist_vols": set(),
            },
        )
        if len(p.series_name) > len(rec["series_name"]) and len(p.series_name) <= 40:
            rec["series_name"] = p.series_name
        if pub and not rec["publisher"]:
            rec["publisher"] = normalize_publisher(pub)
        for vol in vols:
            if bucket == "purchased":
                rec["purchased_vols"].add(vol)
            else:
                rec["wishlist_vols"].add(vol)

    for r in st.get("wishlist") or []:
        _add(str(r.get("書名") or ""), _extract_int_vols(r), str(r.get("出版社") or ""), "wishlist")
    for r in st.get("ebook_wishlist") or []:
        _add(str(r.get("書名") or ""), _extract_int_vols(r), str(r.get("出版社") or ""), "wishlist")
    for r in st.get("purchased") or []:
        _add(str(r.get("書名") or ""), _extract_int_vols(r), str(r.get("出版社") or ""), "purchased")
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


def export_sheets_to_xlsx(sheet_state: Dict[str, Any], output_path: Path) -> Path:
    """將 Google 試算表四大分頁匯出為排版美觀的本機 Excel (.xlsx) 離線備份檔。"""
    import openpyxl
    from openpyxl.styles import Font, PatternFill

    wb = openpyxl.Workbook()
    # 移除預設 Sheet
    wb.remove(wb.active)

    specs = [
        (
            "待購買清單",
            sheet_state.get("wishlist") or [],
            ["已購買", "書名", "集數", "版本", "作者", "出版社", "出版日", "定價", "優惠價", "書店來源", "連結", "加入日期", "備註", "ISBN", "辨識鍵"],
            "1E3A8A",
        ),
        (
            "電子書待購買清單",
            sheet_state.get("ebook_wishlist") or [],
            ["已購買", "書名", "集數", "版本", "作者", "出版社", "出版日", "定價", "優惠價", "書店來源", "連結", "加入日期", "備註", "ISBN", "辨識鍵"],
            "0F766E",
        ),
        (
            "已購買清單(新)",
            sheet_state.get("purchased") or [],
            ["購買日期", "書名", "集數", "版本", "作者", "出版社", "出版日", "定價", "優惠價", "書店來源", "連結", "加入日期", "備註", "ISBN", "辨識鍵"],
            "14532D",
        ),
        (
            "追蹤系列",
            sheet_state.get("tracked") or [],
            ["啟用追蹤", "系列名", "目前最高集數", "追蹤來源", "待買冊數", "已買冊數", "最新更新日", "備註"],
            "4C1D95",
        ),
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
                elif h == "ISBN":
                    row_vals.append(str(v or ""))
                else:
                    row_vals.append(v)
            ws.append(row_vals)
            # 確保 ISBN 欄保持純文字
            if "ISBN" in headers:
                isbn_col = headers.index("ISBN") + 1
                ws.cell(row=ws.max_row, column=isbn_col).number_format = "@"

        ws.auto_filter.ref = ws.dimensions

    output_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(str(output_path))
    return output_path


_SHARE_EXCLUDE_TOP = {"config.json", "config.json.bak", "config.json.tmp", "data", "logs", "exports"}


def build_clean_share_zip(app_root: Path, output_zip: Path) -> Dict[str, Any]:
    """
    打包「可安全分享給親友的乾淨 .zip 壓縮檔」，嚴格排除 config.json、data/、logs/、exports/ 與快取檔。
    """
    output_zip.parent.mkdir(parents=True, exist_ok=True)
    file_count = 0
    excluded_seen: List[str] = []

    with zipfile.ZipFile(output_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for entry in sorted(app_root.iterdir()):
            name = entry.name
            if name in _SHARE_EXCLUDE_TOP or name.endswith(".zip") or name == "__pycache__":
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
