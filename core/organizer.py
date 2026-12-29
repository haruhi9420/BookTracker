"""
試算表整理、追蹤系列索引、舊表單匯入去重（排除已購買）與網路補齊缺漏資訊引擎。
"""

from __future__ import annotations

from collections import Counter
from datetime import date
import re
from typing import Any, Dict, List, Optional, Set, Tuple

from core.models import BookItem, is_placeholder_cover
from core.normalizer import (
    classify_purchase_target,
    expand_history_title_keys,
    get_row_series_name,
    int_to_roman,
    is_final_volume_title,
    make_series_key,
    normalize_completed_flag,
    normalize_isbn,
    normalize_publisher,
    parse_book_title,
    resolve_series_alias,
    sort_key_for_book,
)
from core.scraper_loader import LoadedScraper
from core.storage import LocalStorage


_TRACKED_MERGED_TAG_RE = re.compile(r"\s*\[已合併:[^\]]*\]")
_TRACKED_REVIEWED_TAG_RE = re.compile(r"\s*\[已巡視\]")


def strip_tracked_note_system_tags(raw_note: str) -> str:
    """v4.10.0：清除過去系統寫入備註欄的 [已合併:...] 與 [已巡視] 標籤，還原使用者 100% 純個人備註。"""
    base = _TRACKED_MERGED_TAG_RE.sub("", str(raw_note or ""))
    base = _TRACKED_REVIEWED_TAG_RE.sub("", base).strip()
    return base


def _is_manual_tracked_source(src_raw: str) -> bool:
    """v4.10.0：判斷「追蹤系列」舊列是否為使用者真正手動新增（非書單自動衍生），避免已改名／合併／忽略之 0 本幽靈列無限復活。"""
    s = str(src_raw or "").strip()
    if not s:
        return True
    s_low = s.lower()
    if s_low in ("手動新增", "手動", "manual"):
        return True
    if any(tok in s for tok in ("已購買", "待購買", "電子書", "額外分頁", "其他分頁", "工作表", "舊")):
        return False
    return "手動" in s


def format_tracked_note_with_tags(
    raw_note: str,
    merged_aliases: Optional[List[str]] = None,
    is_reviewed: bool = False,
) -> str:
    """在不破壞使用者原有備註的前提下，為「追蹤系列」備註欄附加 [已合併: ...] 與 [已巡視] 結構化標記。"""
    base = _TRACKED_MERGED_TAG_RE.sub("", str(raw_note or ""))
    base = _TRACKED_REVIEWED_TAG_RE.sub("", base).strip()
    tags: List[str] = []
    if merged_aliases:
        preview = "、".join(merged_aliases[:4])
        if len(merged_aliases) > 4:
            preview += f" 等{len(merged_aliases)}項"
        tags.append(f"[已合併: {preview}]")
    if is_reviewed:
        tags.append("[已巡視]")
    if tags:
        return f"{base} {' '.join(tags)}".strip() if base else " ".join(tags)
    return base


def build_sheet_index(
    state: Dict[str, Any],
    legacy_data: Optional[Dict[str, Any]] = None,
    include_extra_for_tracking: bool = True,
    extra_sheet_roles: Optional[Dict[str, str]] = None,
    series_aliases: Optional[Dict[str, str]] = None,
    series_statuses: Optional[Dict[str, str]] = None,
    reviewed_series: Optional[List[str]] = None,
    series_work_groups: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    """
    建立已購買、待購買與追蹤系列的完整比對索引（v3.0.3 支援動態額外分頁、系列別名合併、追更狀態與已合併／已巡視標記）。
    """
    bought_volume_keys: Set[str] = set()
    bought_book_keys: Set[str] = set()
    bought_isbns: Dict[str, Dict[str, Any]] = {}
    bought_vol_details: Dict[str, Dict[str, Any]] = {}

    wishlist_book_keys: Set[str] = set()
    wishlist_volume_keys: Set[str] = set()
    wishlist_isbns: Dict[str, Dict[str, Any]] = {}
    wishlist_vol_details: Dict[str, Dict[str, Any]] = {}

    ebook_wishlist_book_keys: Set[str] = set()
    ebook_wishlist_volume_keys: Set[str] = set()
    ebook_isbns: Dict[str, Dict[str, Any]] = {}
    ebook_vol_details: Dict[str, Dict[str, Any]] = {}

    roles_map: Dict[str, str] = dict(extra_sheet_roles or {})
    status_lookup: Dict[str, str] = {}
    for k, v in (series_statuses or {}).items():
        canon_k = resolve_series_alias(str(k), series_aliases)
        sk_k = parse_book_title(canon_k).series_key
        if sk_k:
            status_lookup[sk_k] = str(v or "").strip().lower()

    # series_key -> 統計與來源資訊
    series_map: Dict[str, Dict[str, Any]] = {}

    def touch_series(
        parsed,
        source_label: str,
        is_bought: bool = False,
        is_wishlist: bool = False,
        explicit_series: str = "",
        is_completed_book: bool = False,
        work_group: str = "",
    ):
        base_name = str(explicit_series or "").strip() or parsed.series_name
        canon_name = resolve_series_alias(base_name, series_aliases)
        sk = make_series_key(canon_name) if (explicit_series or canon_name != parsed.series_name) else parsed.series_key
        if not sk or len(sk) < 2:
            return
        entry = series_map.get(sk)
        if not entry:
            st_val = status_lookup.get(sk, "ongoing")
            entry = {
                "series_key": sk,
                "series_name": canon_name or base_name,
                "max_volume_num": -1.0,
                "max_volume_label": "",
                "sources": set(),
                "wishlist_count": 0,
                "bought_count": 0,
                "enabled": st_val not in ("dropped", "paused"),
                "status": st_val,
                "has_completed_book": False,
                "work_group": "",
                "note": "",
            }
            series_map[sk] = entry
        if explicit_series:
            entry["series_name"] = canon_name or explicit_series
        elif canon_name != parsed.series_name:
            entry["series_name"] = canon_name
        elif len(parsed.series_name) > len(entry["series_name"]) and len(parsed.series_name) <= 45:
            entry["series_name"] = parsed.series_name
        wg_clean = str(work_group or "").strip()
        if wg_clean and not entry.get("work_group"):
            entry["work_group"] = wg_clean
        entry["sources"].add(source_label)
        if is_bought:
            entry["bought_count"] += 1
        if is_wishlist:
            entry["wishlist_count"] += 1
        if is_completed_book:
            entry["has_completed_book"] = True
        if parsed.volume_num is not None and parsed.volume_num > entry["max_volume_num"]:
            entry["max_volume_num"] = parsed.volume_num
            entry["max_volume_label"] = parsed.volume_label

    # 1. 新「已購買清單(新)」
    for row in state.get("purchased") or []:
        title = str(row.get("書名") or "").strip()
        if not title:
            continue
        exp_ser = str(row.get("系列名") or "").strip()
        row_wg = str(row.get("作品群組") or "").strip()
        is_comp_row = bool(normalize_completed_flag(row.get("完結") or row.get("completed_book") or "") or is_final_volume_title(title))
        isbn = normalize_isbn(str(row.get("ISBN") or ""))
        detail = {
            "sheet": "已購買清單(新)",
            "title": title,
            "edition": str(row.get("版本") or "普通版"),
            "date": str(row.get("購買日期") or ""),
            "isbn": isbn,
        }
        if isbn:
            bought_isbns.setdefault(isbn, detail)
        for p in expand_history_title_keys(title):
            bought_volume_keys.add(p.base_volume_key)
            bought_book_keys.add(p.book_key)
            bought_vol_details.setdefault(p.base_volume_key, detail)
            touch_series(p, "已購買清單(新)", is_bought=True, explicit_series=exp_ser, is_completed_book=is_comp_row, work_group=row_wg)

    # 2. 舊「已購買」分頁（若使用者在 extra_sheet_roles 明確設為 ignore 則尊重忽略）
    if roles_map.get("已購買", "purchased") != "ignore":
        legacy_bought_titles = list(state.get("legacy_bought_titles") or [])
        if legacy_data:
            for item in legacy_data.get("legacy_bought") or []:
                t = str(item.get("title") or "").strip()
                if t:
                    legacy_bought_titles.append(t)
        for title in legacy_bought_titles:
            for p in expand_history_title_keys(title):
                bought_volume_keys.add(p.base_volume_key)
                bought_book_keys.add(p.book_key)
                bought_vol_details.setdefault(
                    p.base_volume_key,
                    {
                        "sheet": "舊已購買",
                        "title": title,
                        "edition": p.edition,
                        "date": "歷史紀錄",
                        "isbn": "",
                    },
                )
                touch_series(p, "舊已購買", is_bought=True)

    # 3. 新「待購買清單」（實體）
    for row in state.get("wishlist") or []:
        title = str(row.get("書名") or "").strip()
        if not title:
            continue
        exp_ser = str(row.get("系列名") or "").strip()
        row_wg = str(row.get("作品群組") or "").strip()
        is_comp_row = bool(normalize_completed_flag(row.get("完結") or row.get("completed_book") or "") or is_final_volume_title(title))
        p = parse_book_title(title)
        isbn = normalize_isbn(str(row.get("ISBN") or ""))
        detail = {
            "sheet": "待購買清單",
            "title": title,
            "edition": str(row.get("版本") or p.edition),
            "date": str(row.get("加入日期") or ""),
            "isbn": isbn,
        }
        if isbn:
            wishlist_isbns.setdefault(isbn, detail)
        wishlist_book_keys.add(p.book_key)
        wishlist_volume_keys.add(p.base_volume_key)
        wishlist_vol_details.setdefault(p.base_volume_key, detail)
        touch_series(p, "待購買清單", is_wishlist=True, explicit_series=exp_ser, is_completed_book=is_comp_row, work_group=row_wg)

    # 3B. 新「電子書待購買清單」（電子書）
    for row in state.get("ebook_wishlist") or []:
        title = str(row.get("書名") or "").strip()
        if not title:
            continue
        exp_ser = str(row.get("系列名") or "").strip()
        row_wg = str(row.get("作品群組") or "").strip()
        is_comp_row = bool(normalize_completed_flag(row.get("完結") or row.get("completed_book") or "") or is_final_volume_title(title))
        p = parse_book_title(title)
        isbn = normalize_isbn(str(row.get("ISBN") or ""))
        detail = {
            "sheet": "電子書待購買清單",
            "title": title,
            "edition": str(row.get("版本") or p.edition),
            "date": str(row.get("加入日期") or ""),
            "isbn": isbn,
        }
        if isbn:
            ebook_isbns.setdefault(isbn, detail)
        ebook_wishlist_book_keys.add(p.book_key)
        ebook_wishlist_volume_keys.add(p.base_volume_key)
        ebook_vol_details.setdefault(p.base_volume_key, detail)
        touch_series(p, "電子書待購買清單", is_wishlist=True, explicit_series=exp_ser, is_completed_book=is_comp_row, work_group=row_wg)

    # 4. v3.0.0 通用「自動偵測額外試算表分頁歸類」（支援 ignore / tracking_only / wishlist / purchased）
    if legacy_data and isinstance(legacy_data.get("extra_sheets"), dict) and roles_map:
        for s_name, rows_list in legacy_data["extra_sheets"].items():
            role = roles_map.get(s_name, "ignore")
            if role == "ignore":
                continue
            for item in (rows_list or []):
                t = str((item.get("title") if isinstance(item, dict) else item) or "").strip()
                if not t:
                    continue
                for p in expand_history_title_keys(t):
                    if role == "purchased":
                        bought_volume_keys.add(p.base_volume_key)
                        bought_book_keys.add(p.book_key)
                        bought_vol_details.setdefault(
                            p.base_volume_key,
                            {"sheet": s_name, "title": t, "edition": p.edition, "date": "額外分頁", "isbn": ""},
                        )
                        touch_series(p, s_name, is_bought=True)
                    elif role == "wishlist":
                        wishlist_book_keys.add(p.book_key)
                        wishlist_volume_keys.add(p.base_volume_key)
                        wishlist_vol_details.setdefault(
                            p.base_volume_key,
                            {"sheet": s_name, "title": t, "edition": p.edition, "date": "額外分頁", "isbn": ""},
                        )
                        touch_series(p, s_name, is_wishlist=True)
                    elif role == "tracking_only":
                        touch_series(p, s_name)
    elif include_extra_for_tracking and legacy_data:
        for item in legacy_data.get("extra_titles") or []:
            t = str(item.get("title") or "").strip()
            src = str(item.get("source_sheet") or "其他分頁")
            if not t or roles_map.get(src) == "ignore":
                continue
            p = parse_book_title(t)
            touch_series(p, src)

    # 5. 套用使用者在「追蹤系列」分頁中手動設定的啟用／停追、狀態與純個人備註
    # v4.10.0：嚴格防幽靈復活——凡是書單自動衍生（非手動新增）且現有書單已剩 0 本的舊列，一律自動清除，不再復活！
    for row in state.get("tracked") or []:
        s_name = str(row.get("系列名") or "").strip()
        if not s_name:
            continue
        canon_s = resolve_series_alias(s_name, series_aliases)
        sk = make_series_key(canon_s)
        if not sk:
            sk = parse_book_title(canon_s).series_key
        if not sk:
            continue
        st_val = status_lookup.get(sk, "ongoing")
        enabled = row.get("啟用追蹤") not in (False, "FALSE", "false", 0, "0")
        if st_val in ("dropped", "paused"):
            enabled = False
        raw_note = str(row.get("備註") or "")
        had_rev_tag = "[已巡視]" in raw_note
        clean_note = strip_tracked_note_system_tags(raw_note)
        if sk in series_map:
            series_map[sk]["enabled"] = enabled
            series_map[sk]["status"] = st_val
            if clean_note:
                series_map[sk]["note"] = clean_note
            if str(row.get("作品群組") or "").strip() and not series_map[sk].get("work_group"):
                series_map[sk]["work_group"] = str(row.get("作品群組") or "").strip()
            if had_rev_tag:
                series_map[sk]["_legacy_reviewed"] = True
        else:
            src_raw = str(row.get("追蹤來源") or "").strip()
            if not _is_manual_tracked_source(src_raw):
                continue
            series_map[sk] = {
                "series_key": sk,
                "series_name": canon_s,
                "max_volume_num": -1.0,
                "max_volume_label": str(row.get("目前最高集數") or ""),
                "sources": {src_raw or "手動新增"},
                "wishlist_count": 0,
                "bought_count": 0,
                "enabled": enabled,
                "status": st_val,
                "has_completed_book": False,
                "work_group": str(row.get("作品群組") or "").strip(),
                "note": clean_note,
                "_legacy_reviewed": had_rev_tag,
            }

    # 反向整理每個主系列對應的已合併別名清單，以及使用者已標記「已巡視」的系列鍵集合
    canonical_to_aliases: Dict[str, List[str]] = {}
    for al_k, can_v in (series_aliases or {}).items():
        al_s = str(al_k or "").strip()
        can_s = str(can_v or "").strip()
        if not al_s or not can_s or al_s == can_s:
            continue
        sk_can = make_series_key(can_s) or parse_book_title(can_s).series_key
        if sk_can:
            lst = canonical_to_aliases.setdefault(sk_can, [])
            if al_s not in lst:
                lst.append(al_s)

    reviewed_keys: Set[str] = set()
    reviewed_names_lower: Set[str] = set()
    for rv in (reviewed_series or []):
        rv_s = str(rv or "").strip()
        if not rv_s:
            continue
        reviewed_names_lower.add(rv_s.lower())
        rv_canon = resolve_series_alias(rv_s, series_aliases)
        sk_rv = make_series_key(rv_canon) or parse_book_title(rv_canon).series_key
        if sk_rv:
            reviewed_keys.add(sk_rv)

    # 將 sources set 轉為排序後的字串；v5.0.11 同步輸出所屬作品群組 work_group 與 is_grouped
    wg_lookup: Dict[str, str] = {}
    for k_wg, v_wg in (series_work_groups or {}).items():
        ks = make_series_key(str(k_wg or "")) or str(k_wg or "").strip().lower()
        vs = str(v_wg or "").strip()
        if ks and vs:
            wg_lookup[ks] = vs
    tracked_list: List[Dict[str, Any]] = []
    for sk, entry in series_map.items():
        entry["sources"] = " + ".join(sorted(entry["sources"]))
        m_aliases = list(canonical_to_aliases.get(sk) or [])
        is_rev = (
            (sk in reviewed_keys)
            or (entry["series_name"].lower() in reviewed_names_lower)
            or bool(entry.pop("_legacy_reviewed", False))
        )
        wg_final = str(entry.get("work_group") or wg_lookup.get(sk) or "").strip()
        entry["work_group"] = wg_final
        entry["is_grouped"] = bool(wg_final)
        entry["merged_aliases"] = m_aliases
        entry["merged_aliases_str"] = "、".join(m_aliases)
        entry["is_merged"] = len(m_aliases) > 0
        entry["is_reviewed"] = is_rev
        entry["note"] = strip_tracked_note_system_tags(entry.get("note") or "")
        tracked_list.append(entry)
    tracked_list.sort(key=lambda x: x["series_name"])

    return {
        "bought_volume_keys": bought_volume_keys,
        "bought_book_keys": bought_book_keys,
        "bought_isbns": bought_isbns,
        "bought_vol_details": bought_vol_details,
        "wishlist_book_keys": wishlist_book_keys,
        "wishlist_volume_keys": wishlist_volume_keys,
        "wishlist_isbns": wishlist_isbns,
        "wishlist_vol_details": wishlist_vol_details,
        "ebook_wishlist_book_keys": ebook_wishlist_book_keys,
        "ebook_wishlist_volume_keys": ebook_wishlist_volume_keys,
        "ebook_isbns": ebook_isbns,
        "ebook_vol_details": ebook_vol_details,
        "tracked_series": series_map,
        "tracked_list": tracked_list,
        "series_aliases": dict(series_aliases or {}),
    }


def _find_book_conflict(book: BookItem, index: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """
    優先用 ISBN-13 精準比對，再以正規化書名與集數比對，檢查該書是否已存在於：
    已購買清單(新) / 舊已購買 / 待購買清單 / 電子書待購買清單。
    """
    isbn = normalize_isbn(book.isbn)

    # 1. 檢查已購買（最高優先警告）
    if isbn and isbn in index.get("bought_isbns", {}):
        d = index["bought_isbns"][isbn]
        return {"status": "已購買", "conflict_type": "purchased", "matched_by": "ISBN", **d}
    if book.base_volume_key in index.get("bought_volume_keys", set()):
        d = index.get("bought_vol_details", {}).get(book.base_volume_key) or {
            "sheet": "已購買", "title": book.title, "edition": book.edition, "date": "", "isbn": ""
        }
        return {"status": "已購買", "conflict_type": "purchased", "matched_by": "書名與集數", **d}

    # 2. 檢查實體「待購買清單」
    if isbn and isbn in index.get("wishlist_isbns", {}):
        d = index["wishlist_isbns"][isbn]
        return {"status": "待購買清單", "conflict_type": "wishlist", "matched_by": "ISBN", **d}
    if book.book_key in index.get("wishlist_book_keys", set()) or (
        not book.is_special and book.base_volume_key in index.get("wishlist_volume_keys", set())
    ):
        d = index.get("wishlist_vol_details", {}).get(book.base_volume_key) or {
            "sheet": "待購買清單", "title": book.title, "edition": book.edition, "date": "", "isbn": ""
        }
        return {"status": "待購買清單", "conflict_type": "wishlist", "matched_by": "書名與集數", **d}

    # 3. 檢查「電子書待購買清單」
    if isbn and isbn in index.get("ebook_isbns", {}):
        d = index["ebook_isbns"][isbn]
        return {"status": "電子書待購買清單", "conflict_type": "wishlist", "matched_by": "ISBN", **d}
    if book.book_key in index.get("ebook_wishlist_book_keys", set()) or (
        not book.is_special and book.base_volume_key in index.get("ebook_wishlist_volume_keys", set())
    ):
        d = index.get("ebook_vol_details", {}).get(book.base_volume_key) or {
            "sheet": "電子書待購買清單", "title": book.title, "edition": book.edition, "date": "", "isbn": ""
        }
        return {"status": "電子書待購買清單", "conflict_type": "wishlist", "matched_by": "書名與集數", **d}

    return None


def check_submit_conflicts(selected_books: List[Dict[str, Any]], index: Dict[str, Any]) -> Dict[str, Any]:
    """送出寫入前即時比對衝突（供第 2 次確認警告視窗使用）。"""
    conflicts: List[Dict[str, Any]] = []
    safe_books: List[Dict[str, Any]] = []
    for raw in selected_books:
        item = BookItem.from_raw(raw)
        c = _find_book_conflict(item, index)
        if c:
            conflicts.append({
                "book_key": raw.get("book_key") or item.book_key,
                "title": raw.get("title") or item.title,
                "edition": raw.get("edition") or item.edition,
                "isbn": item.isbn,
                "conflict_type": c["conflict_type"],
                "matched_by": c["matched_by"],
                "existing_sheet": c["sheet"],
                "existing_title": c["title"],
                "existing_edition": c.get("edition") or "",
                "existing_date": c.get("date") or "",
            })
        else:
            safe_books.append(raw)
    return {"conflicts": conflicts, "safe_books": safe_books}


def annotate_new_books(books: List[BookItem], index: Dict[str, Any]) -> List[BookItem]:
    """
    比對試算表索引（優先 ISBN-13，其次正規化書名與集數），為每本抓到的新書標記狀態與衝突明細。
    """
    tracked_map = index.get("tracked_series", {})

    for b in books:
        conflict = _find_book_conflict(b, index)
        if conflict:
            b.already_in_sheet = True
            b.existing_status = conflict["status"]
            b.existing_detail = conflict
            b.is_tracked = False
            b.tracked_source = ""
        else:
            b.already_in_sheet = False
            b.existing_status = ""
            b.existing_detail = {}
            aliases_map = index.get("series_aliases") or {}
            canon_n = resolve_series_alias(b.series_name, aliases_map)
            lookup_sk = parse_book_title(canon_n).series_key if canon_n != b.series_name else b.series_key
            tr = tracked_map.get(lookup_sk) or tracked_map.get(b.series_key)
            if tr and tr.get("enabled", True):
                b.is_tracked = True
                b.tracked_source = tr.get("sources") or "追蹤系列"
            else:
                b.is_tracked = False
                b.tracked_source = ""

    # 排序：追蹤系列續集置頂 -> 尚未入表 -> 已入表；同層內依系列名＋集數由小至大
    books.sort(
        key=lambda b: (
            0 if b.is_tracked else (2 if b.already_in_sheet else 1),
            sort_key_for_book(parse_book_title(b.title)),
        )
    )
    return books


def reannotate_book_dicts(books: List[Dict[str, Any]], index: Dict[str, Any]) -> List[Dict[str, Any]]:
    """
    針對快取中的新書 dict 清單，即時依照最新試算表索引重新計算 already_in_sheet / existing_status /
    existing_detail / is_tracked / tracked_source（原地更新，完整保留 from_discord、alt_stores 等額外欄位）。
    避免使用者手動在試算表刪除或退回書籍後，新書頁仍殘留舊的「已在待購買清單／已購買」標記！
    """
    tracked_map = index.get("tracked_series", {})
    for b in books:
        if not isinstance(b, dict) or not b.get("title"):
            continue
        item = BookItem.from_raw(b)
        conflict = _find_book_conflict(item, index)
        if conflict:
            b["already_in_sheet"] = True
            b["existing_status"] = conflict["status"]
            b["existing_detail"] = conflict
            b["is_tracked"] = False
            b["tracked_source"] = ""
        else:
            b["already_in_sheet"] = False
            b["existing_status"] = ""
            b["existing_detail"] = {}
            aliases_map = index.get("series_aliases") or {}
            canon_n = resolve_series_alias(item.series_name, aliases_map)
            sk = b.get("series_key") or item.series_key
            lookup_sk = parse_book_title(canon_n).series_key if canon_n != item.series_name else sk
            tr = tracked_map.get(lookup_sk) or tracked_map.get(sk)
            if tr and tr.get("enabled", True):
                b["is_tracked"] = True
                b["tracked_source"] = tr.get("sources") or "追蹤系列"
            else:
                b["is_tracked"] = False
                b["tracked_source"] = ""
    return books


def build_series_publisher_map(
    state: Optional[Dict[str, Any]] = None,
    legacy_data: Optional[Dict[str, Any]] = None,
    extra_books: Optional[List[BookItem]] = None,
) -> Dict[str, str]:
    """
    從全試算表（待購買清單、電子書待購買清單、已購買清單(新)、舊未購買、舊已購買與傳入書單）
    彙整「series_key -> 最常見出版社」對照表，用來免上網一秒自動推斷同系列其他集數的空白出版社！
    """
    votes: Dict[str, Counter] = {}

    def record(title: str, pub: str, weight: int = 1):
        norm_p = normalize_publisher(pub)
        if not title or not norm_p:
            return
        sk = parse_book_title(title).series_key
        if not sk or len(sk) < 2:
            return
        votes.setdefault(sk, Counter())[norm_p] += weight

    if state:
        for key in ("wishlist", "ebook_wishlist", "purchased"):
            for r in state.get(key) or []:
                record(str(r.get("書名") or ""), str(r.get("出版社") or ""), weight=3)
    if legacy_data:
        for item in legacy_data.get("legacy_unbought") or []:
            record(str(item.get("title") or ""), str(item.get("publisher") or ""), weight=2)
        for item in legacy_data.get("legacy_bought") or []:
            record(str(item.get("title") or ""), str(item.get("publisher") or ""), weight=2)
    if extra_books:
        for b in extra_books:
            record(b.title, b.publisher, weight=3)

    return {sk: cnt.most_common(1)[0][0] for sk, cnt in votes.items() if cnt}


def apply_series_publisher_inference(
    books: List[BookItem],
    series_pub_map: Dict[str, str],
    physical_publishers: Optional[List[str]] = None,
    ebook_publishers: Optional[List[str]] = None,
    default_target_sheet: str = "ebook",
) -> int:
    """用同系列對照表自動補齊空白出版社與同系列空白作者，並同步重算實體／電子書分流目標。"""
    # 同時彙整同系列已知作者（例如第 12~19 集已有作者，自動補上空白的第 11 集）
    author_votes: Dict[str, Counter] = {}
    for b in books:
        if b.author and b.series_key and len(b.series_key) >= 2:
            author_votes.setdefault(b.series_key, Counter())[b.author] += 1
    series_author_map = {sk: cnt.most_common(1)[0][0] for sk, cnt in author_votes.items() if cnt}

    filled = 0
    for b in books:
        b.publisher = normalize_publisher(b.publisher)
        if not b.publisher and b.series_key in series_pub_map:
            b.publisher = series_pub_map[b.series_key]
            filled += 1
        if not b.author and b.series_key in series_author_map:
            b.author = series_author_map[b.series_key]
        b.target_sheet = classify_purchase_target(
            b.publisher,
            physical_publishers=physical_publishers,
            ebook_publishers=ebook_publishers,
            default_target_sheet=default_target_sheet,
        )
    return filled


def prepare_legacy_migration(
    legacy_data: Dict[str, Any],
    current_state: Dict[str, Any],
    physical_publishers: Optional[List[str]] = None,
    ebook_publishers: Optional[List[str]] = None,
    default_target_sheet: str = "ebook",
) -> Dict[str, Any]:
    """
    執行舊表單整理匯入與出版社分流：
    1. 保留原本所有舊分頁不動
    2. 匯入舊「未購買」四欄區塊資料＋現行實體／電子書待購買清單，清除多餘空白／Tab，統一出版社名稱
    3. 比對舊「已購買」＋新「已購買清單(新)」，排除已購買重複書籍（含全形／半形集數辨識）
    4. 依雙向出版社規則自動分流至實體／電子書待購買清單
    5. 依同作品＋集數由小至大、由上往下排序
    """
    phys_pubs = physical_publishers if physical_publishers is not None else ["東立"]
    ebook_pubs = ebook_publishers or []
    def_target = default_target_sheet or "ebook"
    index = build_sheet_index(current_state, legacy_data)
    bought_vols = index["bought_volume_keys"]

    today = date.today().isoformat()
    legacy_rows = legacy_data.get("legacy_unbought") or []

    excluded_already_bought: List[Dict[str, Any]] = []
    internal_duplicates: List[Dict[str, Any]] = []
    merged_map: Dict[str, BookItem] = {}

    # 先放入現有新「待購買清單」與「電子書待購買清單」中已有的書（保留已補齊的完整欄位並重算統一出版社與分流）
    existing_rows = list(current_state.get("wishlist") or []) + list(current_state.get("ebook_wishlist") or [])
    for row in existing_rows:
        t = str(row.get("書名") or "").strip()
        if not t:
            continue
        item = BookItem.from_raw(
            {
                "title": t,
                "author": row.get("作者", ""),
                "publisher": row.get("出版社", ""),
                "publish_date": row.get("出版日", ""),
                "list_price": row.get("定價", ""),
                "sale_price": row.get("優惠價", ""),
                "store": row.get("書店來源", ""),
                "url": row.get("連結", ""),
                "added_date": row.get("加入日期", today),
                "note": row.get("備註", ""),
                "isbn": row.get("ISBN", ""),
            },
            physical_publishers=phys_pubs,
            ebook_publishers=ebook_pubs,
            default_target_sheet=def_target,
        )
        if item.base_volume_key in bought_vols:
            excluded_already_bought.append({"title": item.title, "reason": "已在已購買清單中（來自現有待購買）"})
            continue
        key = item.book_key if not item.is_special else f"{item.book_key}::{item.edition}"
        merged_map[key] = item

    # 再匯入舊「未購買」分頁
    for raw in legacy_rows:
        t = str(raw.get("title") or "").strip()
        if not t:
            continue
        item = BookItem.from_raw(
            {
                "title": t,
                "publisher": raw.get("publisher", ""),
                "note": raw.get("note", ""),
                "added_date": today,
                "store": "舊表匯入",
            },
            physical_publishers=phys_pubs,
            ebook_publishers=ebook_pubs,
            default_target_sheet=def_target,
        )
        if item.base_volume_key in bought_vols:
            excluded_already_bought.append({
                "title": item.title,
                "series_name": item.series_name,
                "volume_label": item.volume_label,
                "reason": "比對「已購買」發現同集數已購",
            })
            continue

        key = item.book_key if not item.is_special else f"{item.book_key}::{item.edition}"
        if key in merged_map:
            existing = merged_map[key]
            if not existing.publisher and item.publisher:
                existing.publisher = normalize_publisher(item.publisher)
                existing.target_sheet = classify_purchase_target(existing.publisher, phys_pubs)
            if not existing.note and item.note:
                existing.note = item.note
            internal_duplicates.append({"title": item.title, "merged_into": existing.title})
        else:
            merged_map[key] = item

    final_books = list(merged_map.values())
    # 利用同系列已知出版社自動補齊空白出版社，並重新計算實體／電子書分流
    series_pub_map = build_series_publisher_map(current_state, legacy_data, extra_books=final_books)
    apply_series_publisher_inference(final_books, series_pub_map, physical_publishers=phys_pubs)
    final_books.sort(key=lambda b: sort_key_for_book(parse_book_title(b.title)))

    physical_count = sum(1 for b in final_books if b.target_sheet == "physical")
    ebook_count = sum(1 for b in final_books if b.target_sheet == "ebook")
    missing_info_count = sum(
        1 for b in final_books if not (b.author and b.publish_date and b.url)
    )

    return {
        "books": final_books,
        "stats": {
            "legacy_raw_count": len(legacy_rows),
            "excluded_bought_count": len(excluded_already_bought),
            "internal_duplicate_count": len(internal_duplicates),
            "final_wishlist_count": len(final_books),
            "physical_count": physical_count,
            "ebook_count": ebook_count,
            "missing_info_count": missing_info_count,
        },
        "excluded_already_bought": excluded_already_bought,
        "internal_duplicates": internal_duplicates,
    }


def prepare_legacy_purchased_migration(
    legacy_data: Dict[str, Any],
    current_state: Dict[str, Any],
) -> Dict[str, Any]:
    """
    將舊「已購買」分頁（約 2,000+ 筆歷史藏書）整理、全半形正規化、統一出版社、去重並依集數由小至大排序，
    準備合併寫入全新的「已購買清單(新)」（原有舊「已購買」分頁完全不動保留作備份）。
    若「已購買清單(新)」已有同一本書（例如已含完整作者／價格／精確購買日期），優先保留既有完整資料。
    """
    merged: Dict[str, Dict[str, Any]] = {}
    dup_count = 0

    # 1. 先放入現行「已購買清單(新)」中已有的完整紀錄（優先保留）
    for row in current_state.get("purchased") or []:
        t = str(row.get("書名") or "").strip()
        if not t:
            continue
        item = BookItem.from_raw({
            "title": t,
            "author": row.get("作者", ""),
            "publisher": row.get("出版社", ""),
            "publish_date": row.get("出版日", ""),
            "list_price": row.get("定價", ""),
            "sale_price": row.get("優惠價", ""),
            "store": row.get("書店來源", ""),
            "url": row.get("連結", ""),
            "added_date": row.get("加入日期", ""),
            "note": row.get("備註", ""),
            "isbn": row.get("ISBN", ""),
        })
        key = item.book_key if not item.is_special else f"{item.book_key}::{item.edition}"
        d = item.to_dict()
        d["purchased_date"] = str(row.get("購買日期") or "").strip() or "舊表匯入"
        merged[key] = d

    # 2. 匯入舊「已購買」分頁（保留原分頁不動）
    legacy_bought = legacy_data.get("legacy_bought") or []
    for raw in legacy_bought:
        t = str(raw.get("title") or "").strip()
        if not t:
            continue
        item = BookItem.from_raw({
            "title": t,
            "publisher": raw.get("publisher", ""),
            "publish_date": raw.get("publish_date", ""),
            "store": "舊表匯入",
            "added_date": "",
            "note": "",
        })
        key = item.book_key if not item.is_special else f"{item.book_key}::{item.edition}"
        if key in merged:
            existing = merged[key]
            if not existing.get("publisher") and item.publisher:
                existing["publisher"] = item.publisher
            if not existing.get("publish_date") and item.publish_date:
                existing["publish_date"] = item.publish_date
            dup_count += 1
        else:
            d = item.to_dict()
            d["purchased_date"] = "舊表匯入"
            merged[key] = d

    books_list = list(merged.values())
    # 先免上網利用全試算表（待購買／電子書待購買／已購買／舊未購買 4 欄）同系列自動補齊空白出版社！
    series_pub_map = build_series_publisher_map(current_state, legacy_data)
    inferred_count = 0
    for b in books_list:
        b["publisher"] = normalize_publisher(b.get("publisher", ""))
        if not b["publisher"]:
            sk = b.get("series_key") or parse_book_title(b["title"]).series_key
            if sk in series_pub_map:
                b["publisher"] = series_pub_map[sk]
                inferred_count += 1

    books_list.sort(key=lambda b: sort_key_for_book(parse_book_title(b["title"])))
    empty_pub_remaining = sum(1 for b in books_list if not b.get("publisher"))
    return {
        "books": books_list,
        "stats": {
            "legacy_bought_raw": len(legacy_bought),
            "duplicates_merged": dup_count,
            "inferred_publishers": inferred_count,
            "empty_publisher_remaining": empty_pub_remaining,
            "total_purchased": len(books_list),
        },
    }


DEFAULT_ENRICH_WEIGHTS: Dict[str, int] = {
    "isbn_bonus": 18,
    "publish_date_bonus": 8,
    "edition_bonus": 15,
    "publisher_bonus": 10,
    "completeness_per_field": 2,
}


def _match_candidate(
    target: BookItem,
    candidate: BookItem,
    weights: Optional[Dict[str, Any]] = None,
) -> Tuple[bool, int]:
    """
    比對網路搜尋候選書是否確實為同一本書，避免補錯欄位。
    智慧網路查詢策略：
      - 支援第 1 集與 (全) 單行本匹配未印「1」的書店標題（如「快跟超可愛的我交往吧!(01)」↔「快跟超可愛的我交往吧!」）
      - 採用可自訂權重（ISBN 與出版日顯著加分，避免空資料候選蓋過完整資料）
    回傳 (是否匹配, 分數)。
    """
    if candidate.is_ebook:
        return False, 0

    w = dict(DEFAULT_ENRICH_WEIGHTS)
    if isinstance(weights, dict):
        for k in w:
            if k in weights:
                try:
                    w[k] = int(weights[k])
                except Exception:
                    pass

    # 系列名稱必須高度吻合
    tk = target.series_key
    ck = candidate.series_key
    if not tk or not ck:
        return False, 0

    series_score = 0
    if tk == ck:
        series_score = 50
    elif len(tk) >= 5 and ck.startswith(tk):
        series_score = 42
    elif len(tk) == 4 and ck.startswith(tk) and re.search(r"[:：~～\-–—]", candidate.series_name):
        series_score = 40
    elif len(ck) >= 5 and tk.startswith(ck):
        series_score = 38
    elif len(tk) >= 4 and (tk in ck or ck in tk):
        ratio = min(len(tk), len(ck)) / max(len(tk), len(ck))
        if ratio >= 0.65:
            series_score = 35
        else:
            return False, 0
    else:
        return False, 0

    # 集數必須吻合（支援第 1 集／(全) 匹配書店未標「1」的單行本首卷！）
    if target.volume_num is not None:
        if candidate.volume_num is None:
            if abs(target.volume_num - 1.0) <= 0.01 and (tk == ck or series_score >= 42):
                series_score += 24
            else:
                return False, 0
        elif abs(target.volume_num - candidate.volume_num) > 0.01:
            return False, 0
        else:
            series_score += 30
    else:
        if candidate.volume_num is None:
            series_score += 15
        elif abs(candidate.volume_num - 1.0) <= 0.01 and tk == ck:
            series_score += 12
        else:
            return False, 0

    # 版本（普通 vs 特裝）加分
    if target.is_special == candidate.is_special:
        series_score += w["edition_bonus"]

    # 出版社吻合加分
    if target.publisher and candidate.publisher and (
        target.publisher in candidate.publisher or candidate.publisher in target.publisher
    ):
        series_score += w["publisher_bonus"]

    # ISBN 與出版日顯著加分（杜絕缺 ISBN／缺出版日的金石堂列表卡覆蓋誠品完整結果）
    if candidate.isbn:
        series_score += w["isbn_bonus"]
    if candidate.publish_date:
        series_score += w["publish_date_bonus"]

    # 其餘欄位完整度加分
    per_f = w["completeness_per_field"]
    series_score += per_f * sum(1 for x in [candidate.author, candidate.sale_price, candidate.list_price, candidate.url] if x)
    return True, series_score


def _lookup_google_books_meta(book: BookItem, api_key: str) -> Optional[Dict[str, Any]]:
    """選配第 3 備援書目源：僅於使用者填入免費 Google Books API Key 時啟用，救援絕版老書。"""
    if not api_key:
        return None
    import requests
    q = f'intitle:"{book.series_name}"'
    if book.volume_num is not None and float(book.volume_num).is_integer():
        q += f" {int(book.volume_num)}"
    try:
        r = requests.get(
            "https://www.googleapis.com/books/v1/volumes",
            params={"q": q, "maxResults": 3, "key": api_key},
            timeout=8,
        )
        if r.status_code != 200:
            return None
        for item in (r.json().get("items") or [])[:3]:
            vi = item.get("volumeInfo") or {}
            title = str(vi.get("title") or "")
            if not title:
                continue
            cand = BookItem.from_raw({"title": title, "publisher": str(vi.get("publisher") or "")})
            ok, _ = _match_candidate(book, cand)
            if not ok:
                continue
            isbn13 = ""
            for ident in vi.get("industryIdentifiers") or []:
                if ident.get("type") == "ISBN_13":
                    isbn13 = normalize_isbn(str(ident.get("identifier") or ""))
                    break
            authors = " / ".join(str(a) for a in (vi.get("authors") or []) if a)
            pub_date = str(vi.get("publishedDate") or "")[:10]
            links = vi.get("imageLinks") or {}
            img = str(links.get("thumbnail") or links.get("smallThumbnail") or "").replace("http://", "https://")
            return {
                "author": authors,
                "publisher": normalize_publisher(str(vi.get("publisher") or "")),
                "publish_date": pub_date if len(pub_date) == 10 else "",
                "isbn": isbn13,
                "image_url": img,
            }
    except Exception:
        pass
    return None


def enrich_single_book(
    book: BookItem,
    scrapers: List[LoadedScraper],
    storage: LocalStorage,
    use_cache: bool = True,
    physical_publishers: Optional[List[str]] = None,
    require_isbn: bool = False,
    require_illustrator: bool = False,
    weights: Optional[Dict[str, Any]] = None,
    config: Optional[Dict[str, Any]] = None,
    preserve_primary_store: bool = False,
) -> Tuple[BookItem, bool]:
    """
    強化版缺漏欄位補齊引擎：
      - 階段 0（URL 直讀）：已有誠品或金石堂網址但缺 ISBN／出版日時，直接呼叫詳情頁 API 一發補齊！
      - 階段 1（多階段搜尋＋羅馬數字 fallback＋跨書店欄位互補合併）：
        誠品與金石堂各自命中的最佳候選會合併互補欄位，不再互相覆蓋丟失 ISBN 或出版日。
    """
    cfg = config or {}
    if book.publisher and "bookwalker" in book.publisher.lower().replace("☆", ""):
        book.publisher = ""
    if book.publisher:
        book.publisher = normalize_publisher(book.publisher)
        book.target_sheet = classify_purchase_target(book.publisher, physical_publishers)

    has_core = bool(book.author and book.publish_date and book.url and book.sale_price and book.publisher)
    if has_core and (not require_isbn or bool(book.isbn)) and (not require_illustrator or bool(book.illustrator)):
        return book, False

    eslite_sc = next((s for s in scrapers if s.store_id == "eslite" and s.module and not s.load_error), None)
    kingstone_sc = next((s for s in scrapers if s.store_id == "kingstone" and s.module and not s.load_error), None)
    tcsb_sc = next((s for s in scrapers if s.store_id == "tcsb" and s.module and not s.load_error), None)

    # 階段 0：已有誠品／金石堂／墊腳石網址時直接讀商品詳情頁補 ISBN、出版日、作者、繪師、日文原名！
    url_updated = False
    if book.url and (not book.isbn or not book.publish_date or not book.author or (require_illustrator and not book.illustrator) or not book.publisher):
        low_u = book.url.lower()
        det: Dict[str, Any] = {}
        if "eslite.com/product/" in low_u and eslite_sc and callable(getattr(eslite_sc.module, "fetch_product_by_url", None)):
            det = eslite_sc.module.fetch_product_by_url(book.url) or {}
        elif "kingstone.com.tw/basic/" in low_u and kingstone_sc and callable(getattr(kingstone_sc.module, "fetch_product_by_url", None)):
            det = kingstone_sc.module.fetch_product_by_url(book.url) or {}
        elif "tcsb.com.tw/product/" in low_u and tcsb_sc and callable(getattr(tcsb_sc.module, "fetch_product_by_url", None)):
            det = tcsb_sc.module.fetch_product_by_url(book.url) or {}
        if det:
            before_snap = (book.isbn, book.publish_date, book.author, book.illustrator, book.publisher, book.original_name)
            _apply_enrichment(
                book,
                det,
                physical_publishers=physical_publishers,
                preserve_primary_store=preserve_primary_store,
            )
            after_snap = (book.isbn, book.publish_date, book.author, book.illustrator, book.publisher, book.original_name)
            if after_snap != before_snap:
                url_updated = True
                # 若現在全部欄位皆齊全，直接更新快取並回傳
                now_core = bool(book.author and book.publish_date and book.url and book.sale_price and book.publisher)
                if now_core and (not require_isbn or bool(book.isbn)) and (not require_illustrator or bool(book.illustrator)):
                    storage.set_enrich_cache(
                        book.book_key,
                        {
                            "author": book.author,
                            "illustrator": book.illustrator,
                            "publisher": book.publisher,
                            "publish_date": book.publish_date,
                            "list_price": book.list_price,
                            "sale_price": book.sale_price,
                            "store": book.store,
                            "url": book.url,
                            "image_url": book.image_url,
                            "isbn": book.isbn,
                            "original_name": book.original_name,
                        },
                        found=True,
                    )
                    return book, True

    if use_cache:
        cached = storage.get_enrich_cache(book.book_key)
        if cached is not None:
            if cached["found"]:
                if (not require_isbn or cached["data"].get("isbn")) and (not require_illustrator or cached["data"].get("illustrator")):
                    _apply_enrichment(
                        book,
                        cached["data"],
                        physical_publishers=physical_publishers,
                        preserve_primary_store=preserve_primary_store,
                    )
                    return book, True
            elif not require_isbn and not require_illustrator and not url_updated:
                return book, False

    # 組合多階段搜尋詞（含羅馬數字 fallback、去符號、截主名、中英混排取純中文核心詞）
    vol_str = ""
    roman_str = ""
    if book.volume_label == "全":
        vol_str = ""
    elif book.volume_num is not None and float(book.volume_num).is_integer():
        v_i = int(book.volume_num)
        vol_str = f" {v_i}"
        if 1 <= v_i <= 10:
            r_tok = int_to_roman(v_i)
            if r_tok:
                roman_str = f" {r_tok}"
    elif book.volume_label:
        m_sub = re.match(r"^(\d+)([上中下前後])$", book.volume_label)
        vol_str = f" {m_sub.group(1)} {m_sub.group(2)}" if m_sub else f" {book.volume_label}"

    queries: List[str] = []

    def add_q(q_text: str) -> None:
        qt = re.sub(r"\s+", " ", q_text).strip()
        if qt and qt not in queries:
            queries.append(qt)

    add_q(f"{book.series_name}{vol_str}")
    if roman_str:
        add_q(f"{book.series_name}{roman_str}")

    # 第 1 集或 (全) 也嘗試不帶「1」查詢（解決書店第 1 集不印 1 的問題）
    if book.volume_num is not None and abs(book.volume_num - 1.0) <= 0.01:
        add_q(book.series_name)

    # Fallback 1：清除破折號、波浪號與括號符號
    no_sym = re.sub(r"[\-~～:：〈〉《》\[\]【】()（）,，。!！?？]+", " ", book.series_name)
    no_sym = re.sub(r"\s+", " ", no_sym).strip()
    add_q(f"{no_sym}{vol_str}")

    # Fallback 2：取波浪號／副標題前主名稱（或空白前主名）
    before_sub = re.split(r"[~～\-–—:：]", book.series_name)[0].strip()
    if len(before_sub) >= 4:
        add_q(f"{before_sub}{vol_str}")
        if roman_str:
            add_q(f"{before_sub}{roman_str}")
    first_chunk = book.series_name.split(" ")[0].strip()
    if len(first_chunk) >= 4 and first_chunk != before_sub:
        add_q(f"{first_chunk}{vol_str}")

    # Fallback 3：中英混合書名（如「〈Infinite Dendrogram〉-無盡連鎖」）改用純中文核心詞搜尋
    cjk_parts = re.findall(r"[\u4e00-\u9fff]{3,}", book.series_name)
    if cjk_parts and re.search(r"[A-Za-z]{4,}", book.series_name):
        add_q(f"{max(cjk_parts, key=len)}{vol_str}")

    ordered = sorted(
        [s for s in scrapers if s.supports_search and s.module and not s.load_error],
        key=lambda s: 0 if s.store_id == "eslite" else (1 if s.store_id == "kingstone" else 2),
    )

    matched_candidates: List[Tuple[int, BookItem]] = []
    best_score = -1

    for q in queries:
        for sc in ordered:
            try:
                raw_hits = sc.module.search_book(q, config={}, limit=10)
                store_best: Optional[Tuple[int, BookItem]] = None
                for rh in raw_hits or []:
                    cand = BookItem.from_raw(rh, default_store=sc.store_name)
                    ok, score = _match_candidate(book, cand, weights=weights)
                    if ok and (store_best is None or score > store_best[0]):
                        store_best = (score, cand)
                if store_best is not None:
                    sc_val, sc_cand = store_best
                    # 若命中的是金石堂且缺 ISBN 或出版日，立刻補讀一次金石堂詳情頁（有快取）
                    if (
                        sc.store_id == "kingstone"
                        and sc_cand.url
                        and (not sc_cand.isbn or not sc_cand.publish_date)
                        and callable(getattr(sc.module, "fetch_product_by_url", None))
                    ):
                        kdet = sc.module.fetch_product_by_url(sc_cand.url) or {}
                        _apply_enrichment(sc_cand, kdet, physical_publishers=physical_publishers)
                        _, sc_val = _match_candidate(book, sc_cand, weights=weights)
                    matched_candidates.append((sc_val, sc_cand))
                    if sc_val > best_score:
                        best_score = sc_val
                    if sc_val >= 105 and sc_cand.isbn and sc_cand.author and sc_cand.publish_date:
                        break
            except Exception:
                continue
        if matched_candidates and any(c.isbn and c.publish_date and s >= 95 for s, c in matched_candidates):
            break

    if matched_candidates:
        # 依高分到低分排序並跨書店合併互補欄位（不再丟失任一家的 ISBN 或出版日）
        matched_candidates.sort(key=lambda x: x[0], reverse=True)
        merged_meta: Dict[str, Any] = {
            "author": "",
            "illustrator": "",
            "publisher": "",
            "publish_date": "",
            "list_price": None,
            "sale_price": None,
            "store": "",
            "url": "",
            "image_url": "",
            "isbn": "",
            "original_name": "",
        }
        for _, cand in matched_candidates:
            if not merged_meta["author"] and cand.author:
                merged_meta["author"] = cand.author
            if not merged_meta["illustrator"] and cand.illustrator:
                merged_meta["illustrator"] = cand.illustrator
            if not merged_meta["publisher"] and cand.publisher:
                merged_meta["publisher"] = normalize_publisher(cand.publisher)
            if not merged_meta["publish_date"] and cand.publish_date:
                merged_meta["publish_date"] = cand.publish_date
            if not merged_meta["list_price"] and cand.list_price:
                merged_meta["list_price"] = cand.list_price
            if not merged_meta["sale_price"] and cand.sale_price:
                merged_meta["sale_price"] = cand.sale_price
            if not merged_meta["store"] and cand.store:
                merged_meta["store"] = cand.store
            if not merged_meta["url"] and cand.url:
                merged_meta["url"] = cand.url
            if is_placeholder_cover(merged_meta["image_url"]) and not is_placeholder_cover(cand.image_url):
                merged_meta["image_url"] = cand.image_url
            if not merged_meta["isbn"] and cand.isbn:
                merged_meta["isbn"] = normalize_isbn(cand.isbn)
            if not merged_meta["original_name"] and cand.original_name:
                merged_meta["original_name"] = cand.original_name

        storage.set_enrich_cache(book.book_key, merged_meta, found=True)
        _apply_enrichment(
            book,
            merged_meta,
            physical_publishers=physical_publishers,
            preserve_primary_store=preserve_primary_store,
        )
        return book, True

    # 選配第 3 備援：僅在使用者填入 Google Books API Key 時啟用
    gkey = str(cfg.get("google_books_api_key") or "").strip()
    if gkey:
        gmeta = _lookup_google_books_meta(book, gkey)
        if gmeta:
            storage.set_enrich_cache(book.book_key, gmeta, found=True)
            _apply_enrichment(
                book,
                gmeta,
                physical_publishers=physical_publishers,
                preserve_primary_store=preserve_primary_store,
            )
            return book, True

    if url_updated:
        return book, True

    storage.set_enrich_cache(book.book_key, {}, found=False)
    return book, False


def _apply_enrichment(
    book: BookItem,
    meta: Dict[str, Any],
    physical_publishers: Optional[List[str]] = None,
    preserve_primary_store: bool = False,
) -> None:
    is_bw_source = (
        "bookwalker" in str(book.store or "").lower().replace("☆", "")
        or "bookwalker" in str(book.url or "").lower()
    )
    if not book.author and meta.get("author"):
        book.author = meta["author"]
    if not book.illustrator and meta.get("illustrator"):
        book.illustrator = str(meta["illustrator"]).strip()
    if book.author and not book.illustrator:
        from core.doujin import split_commercial_author_illustrator
        a_s, i_s, did = split_commercial_author_illustrator(book.author)
        if did:
            book.author, book.illustrator = a_s, i_s
    if book.publisher and "bookwalker" in book.publisher.lower().replace("☆", ""):
        book.publisher = ""
    if not book.publisher and meta.get("publisher"):
        cand_pub = normalize_publisher(meta["publisher"])
        if "bookwalker" not in cand_pub.lower().replace("☆", ""):
            book.publisher = cand_pub
    elif book.publisher:
        book.publisher = normalize_publisher(book.publisher)
    if not is_bw_source:
        book.target_sheet = classify_purchase_target(book.publisher, physical_publishers)
    if not book.publish_date and meta.get("publish_date"):
        book.publish_date = meta["publish_date"]
    if not book.list_price and meta.get("list_price"):
        book.list_price = meta["list_price"]
    elif (
        not is_bw_source
        and meta.get("list_price")
        and book.list_price == book.sale_price
        and int(meta["list_price"]) > int(book.list_price)
    ):
        book.list_price = int(meta["list_price"])
    if not book.sale_price and meta.get("sale_price"):
        book.sale_price = meta["sale_price"]
    if not preserve_primary_store and not is_bw_source:
        if (not book.store or book.store == "舊表匯入") and meta.get("store"):
            book.store = meta["store"]
        if not book.url and meta.get("url"):
            book.url = meta["url"]
    if is_placeholder_cover(book.image_url) and meta.get("image_url") and not is_placeholder_cover(meta["image_url"]):
        book.image_url = meta["image_url"]
    if not book.isbn and meta.get("isbn"):
        book.isbn = normalize_isbn(meta["isbn"])
    if not book.original_name and meta.get("original_name"):
        book.original_name = str(meta["original_name"]).strip()
