"""
🧭 系列關係中心（routes/series.py，Stage 1 v4.15.0）：
- 整合書名一致化、疑似同名系列、實體＋BOOK☆WALKER 雙版本合併（實體+電子＋Tombstone 永久防重）
- 作品群組（Franchise / AB 作品群組 ＋ 外傳類型標記，不干擾本篇斷集警報）
- 決策紀錄（record_id + title_hash 根治已整理書籍重複出現）
- 資料健康檢查（全庫健康分數、重複載體、缺系統ID、未歸群組外傳與 config.legacy.json 安全清理）
所有雲端寫入 100% 經由 CloudWriteGateway（sync_engine），絕不直呼 gas.* 寫入！
"""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from pathlib import Path
import re
import uuid
from typing import Any, Dict, List, Optional, Tuple

from flask import Blueprint, current_app, jsonify, request

from core.config import get_config_path, load_config
from core.db.repositories.decisions_repo import DecisionsRepository
from core.db.repositories.series_repo import SeriesRepository
from core.db.repositories.source_links_repo import SourceLinksRepository
from core.export_service import get_backups_dir
from core.logger import get_action_logger
from core.rules import RuleEngine

bp = Blueprint("bt_series", __name__)

_SHEET_FIELDS = (
    ("purchased", "purchased"),
    ("physical", "wishlist"),
    ("ebook", "ebook_wishlist"),
)


def _ctx() -> Dict[str, Any]:
    return current_app.config.get("BT_CTX") or {}


def _logger():
    return _ctx().get("logger") or get_action_logger()


def _storage():
    return _ctx().get("storage")


def _save_sheet_state(state: Dict[str, Any]) -> None:
    """v5.1.7：統一透過 app.py 注入的 _save_sheet_state_with_meta 寫入 sheet_state，確保同步時間戳與版本序號一致。"""
    fn = _ctx().get("save_sheet_state")
    if callable(fn):
        fn(state)
        return
    raise RuntimeError("BT_CTX['save_sheet_state'] 尚未注入，禁止繞道寫入 sheet_state")


def _sync_engine():
    return _ctx().get("sync_engine")


def _enqueue_cloud_ops(ops: List[Dict[str, Any]]) -> None:
    se = _sync_engine()
    if se is None or not ops:
        return
    for op in ops:
        se.enqueue(op)


def _enqueue_hidden_table(table_name: str, reason: str = "") -> None:
    """v5.0.14：統一透過 CloudWriteGateway P3 通道同步 _系列關係／_決策紀錄／_來源指紋至雲端。"""
    se = _sync_engine()
    if se is None or not table_name:
        return
    try:
        se.enqueue_hidden_table(table_name, reason=reason or table_name, delay_sec=6.0)
    except Exception:
        pass


def _row_media_kind(row: Dict[str, Any], sheet_type: str) -> str:
    m = str(row.get("載體類型") or "").strip()
    if "實體+電子" in m or ("實體" in m and "電子" in m):
        return "dual"
    if "電子" in m:
        return "ebook"
    if "實體" in m:
        return "physical"
    st = str(row.get("書店來源") or "").lower()
    url = str(row.get("連結") or "").lower()
    if "bookwalker" in st or "bookwalker" in url or sheet_type == "ebook":
        return "ebook"
    return "physical"


def _row_series_and_vol(row: Dict[str, Any]) -> Tuple[str, str, Optional[float]]:
    title = str(row.get("書名") or "").strip()
    ev = RuleEngine.title.evaluate_title(title, str(row.get("出版社") or ""))
    sname = str(row.get("系列名") or "").strip() or ev["series_name"] or title
    skey = RuleEngine.series.normalize_series_key(sname) or ev["series_key"]
    vol = ev["volume_num"]
    if vol is None:
        raw_v = str(row.get("集數") or "").strip()
        m = re.search(r"(\d+(?:\.\d+)?)", raw_v)
        if m:
            try:
                vol = float(m.group(1))
            except Exception:
                vol = None
    return sname, skey, vol


def _find_dual_media_candidates(state: Dict[str, Any]) -> List[Dict[str, Any]]:
    """偵測書庫中「同書名／同系列同集數」卻拆分成實體書與電子書（如 BOOK☆WALKER）兩筆的重複候選配對。"""
    buckets: Dict[str, List[Tuple[str, Dict[str, Any], str]]] = defaultdict(list)
    for stype, lfield in _SHEET_FIELDS:
        for row in (state.get(lfield) or []):
            if not isinstance(row, dict):
                continue
            title = str(row.get("書名") or "").strip()
            if not title:
                continue
            mk = _row_media_kind(row, stype)
            if mk == "dual":
                continue
            sname, skey, vol = _row_series_and_vol(row)
            if not skey:
                continue
            v_tag = f"{vol:g}" if vol is not None else "novol"
            bkey = f"{skey}::{v_tag}"
            buckets[bkey].append((stype, row, mk))

    candidates: List[Dict[str, Any]] = []
    seen_pairs: set[Tuple[str, str]] = set()
    for bkey, items in buckets.items():
        if len(items) < 2:
            continue
        phys_list = [x for x in items if x[2] == "physical"]
        ebook_list = [x for x in items if x[2] == "ebook"]
        if not phys_list or not ebook_list:
            continue
        # 優先配對已購買內（或跨待購）的第一組實體＋電子
        phys_list.sort(key=lambda x: (0 if x[0] == "purchased" else 1, -len(str(x[1].get("ISBN") or ""))))
        ebook_list.sort(key=lambda x: (0 if x[0] == "purchased" else 1, 0 if "bookwalker" in str(x[1].get("書店來源") or "").lower() else 1))
        p_st, p_row, _ = phys_list[0]
        e_st, e_row, _ = ebook_list[0]
        p_rid = str(p_row.get("系統ID") or "").strip()
        e_rid = str(e_row.get("系統ID") or "").strip()
        pair_key = (p_rid or str(p_row.get("書名")), e_rid or str(e_row.get("書名")))
        if pair_key in seen_pairs:
            continue
        seen_pairs.add(pair_key)
        candidates.append({
            "bucket_key": bkey,
            "keep_sheet_type": p_st,
            "absorb_sheet_type": e_st,
            "keep": {
                "record_id": p_rid,
                "title": str(p_row.get("書名") or ""),
                "volume": str(p_row.get("集數") or ""),
                "publisher": str(p_row.get("出版社") or ""),
                "store": str(p_row.get("書店來源") or ""),
                "isbn": str(p_row.get("ISBN") or ""),
                "media_type": str(p_row.get("載體類型") or "實體書"),
                "url": str(p_row.get("連結") or ""),
            },
            "absorb": {
                "record_id": e_rid,
                "title": str(e_row.get("書名") or ""),
                "volume": str(e_row.get("集數") or ""),
                "publisher": str(e_row.get("出版社") or ""),
                "store": str(e_row.get("書店來源") or ""),
                "isbn": str(e_row.get("ISBN") or ""),
                "media_type": str(e_row.get("載體類型") or "電子書"),
                "url": str(e_row.get("連結") or ""),
            },
        })
    candidates.sort(key=lambda c: (c["keep"]["title"].lower(), c["keep"]["volume"]))
    return candidates


def _find_suspected_similar_pairs(
    state: Dict[str, Any],
    decided_pair_keys: set[str],
    grouped_series_keys: set[str],
) -> List[Dict[str, Any]]:
    """掃描全書庫疑似同名／外傳系列對，自動排除已在決策紀錄確認或已編入同群組者。"""
    series_counts: Dict[str, int] = defaultdict(int)
    display_by_sk: Dict[str, str] = {}
    for _, lfield in _SHEET_FIELDS:
        for row in (state.get(lfield) or []):
            if not isinstance(row, dict):
                continue
            sname, skey, _ = _row_series_and_vol(row)
            if not skey or len(skey) < 2:
                continue
            series_counts[skey] += 1
            if skey not in display_by_sk or len(sname) < len(display_by_sk[skey]):
                display_by_sk[skey] = sname

    keys = sorted(display_by_sk.keys())
    pairs: List[Dict[str, Any]] = []
    seen_p: set[str] = set()
    for i in range(len(keys)):
        k1 = keys[i]
        n1 = display_by_sk[k1]
        for j in range(i + 1, len(keys)):
            k2 = keys[j]
            n2 = display_by_sk[k2]
            pk = "|".join(sorted((n1.lower(), n2.lower())))
            pk_key = f"pair:{pk}"
            if pk_key in decided_pair_keys or pk in seen_p:
                continue
            # 判斷相似度：一方為另一方前綴／包含且長度比 >= 0.45
            short_k, long_k = (k1, k2) if len(k1) <= len(k2) else (k2, k1)
            if len(short_k) < 3:
                continue
            matched = False
            reason = ""
            if short_k in long_k and (len(short_k) / float(len(long_k))) >= 0.40:
                matched = True
                reason = "前綴包含"
            if not matched:
                continue
            seen_p.add(pk)
            rel1, lbl1 = RuleEngine.series.detect_relation_type(n1)
            rel2, lbl2 = RuleEngine.series.detect_relation_type(n2)
            # 若其中一個被判定為外傳／短篇集／畫集，優先建議「建立作品群組（保留各自書名）」
            has_spinoff = (rel1 != "main") or (rel2 != "main")
            pairs.append({
                "pair_key": pk_key,
                "series_a": n1,
                "series_b": n2,
                "count_a": series_counts[k1],
                "count_b": series_counts[k2],
                "relation_a": rel1,
                "relation_b": rel2,
                "relation_label_a": lbl1,
                "relation_label_b": lbl2,
                "reason": reason,
                "recommended_action": "series_franchise" if has_spinoff else "normalize_title",
                "already_grouped": (k1 in grouped_series_keys and k2 in grouped_series_keys),
            })
            if len(pairs) >= 120:
                return pairs
    return pairs


def _locate_book_in_state(
    state: Dict[str, Any],
    record_id: str,
    preferred_sheet_type: str = "",
) -> Tuple[str, str, int, Optional[Dict[str, Any]]]:
    rid = str(record_id or "").strip()
    order = list(_SHEET_FIELDS)
    if preferred_sheet_type:
        order.sort(key=lambda x: 0 if x[0] == preferred_sheet_type else 1)
    for stype, lfield in order:
        rows = state.get(lfield) or []
        for idx, r in enumerate(rows):
            if isinstance(r, dict) and str(r.get("系統ID") or "").strip() == rid:
                return stype, lfield, idx, r
    return "", "", -1, None


@bp.route("/api/series/hub", methods=["GET"])
def api_series_hub():
    """🧭 系列關係中心統一總覽 API。"""
    st = _storage()
    state = (st.get_kv("sheet_state") if st else None) or {}
    ser_repo = SeriesRepository()
    dec_repo = DecisionsRepository()
    link_repo = SourceLinksRepository()

    groups = ser_repo.list_groups_with_members()
    grouped_sks: set[str] = set()
    for g in groups:
        for m in (g.get("members") or []):
            grouped_sks.add(RuleEngine.series.normalize_series_key(m.get("series_name") or m.get("series_key") or ""))

    all_decisions = dec_repo.list_all_decisions(limit=200)
    decided_pair_keys = {
        str(d.get("decision_key") or "")
        for d in all_decisions
        if str(d.get("decision_type") or "") in ("series_distinct", "series_franchise")
    }
    norm_hashes = dec_repo.get_normalized_book_hashes()

    dual_candidates = _find_dual_media_candidates(state)
    similar_pairs = _find_suspected_similar_pairs(state, decided_pair_keys, grouped_sks)
    link_stats = link_repo.count_stats()

    # 列出全部可用系列名稱供群組下拉選用
    all_series_map: Dict[str, int] = defaultdict(int)
    for _, lfield in _SHEET_FIELDS:
        for row in (state.get(lfield) or []):
            if not isinstance(row, dict):
                continue
            sname, _, _ = _row_series_and_vol(row)
            if sname:
                all_series_map[sname] += 1
    all_series = [
        {"series_name": k, "count": v, "suggested_relation": RuleEngine.series.detect_relation_type(k)[0]}
        for k, v in sorted(all_series_map.items(), key=lambda kv: kv[0].lower())
    ]

    return jsonify({
        "ok": True,
        "dual_candidates": dual_candidates,
        "dual_count": len(dual_candidates),
        "groups": groups,
        "group_count": len(groups),
        "similar_pairs": similar_pairs,
        "similar_count": len(similar_pairs),
        "decisions": all_decisions[:100],
        "decisions_count": len(all_decisions),
        "normalized_book_count": len(norm_hashes),
        "source_links_stats": link_stats,
        "all_series": all_series,
    })


@bp.route("/api/series/merge_dual", methods=["POST"])
def api_series_merge_dual():
    """
    🔗 實體＋BOOK☆WALKER（或實體＋電子）雙版本合併為同一本（載體類型 → 實體+電子）：
    1. 合併兩筆欄位並升級保留書載體為「實體+電子」；
    2. 將兩筆書籍所有來源指紋寫入 SQLite source_links，被吸收刪除列標記 is_tombstone=1 永久防再匯入；
    3. 留存可逆還原快照至 undo_snapshots；
    4. 更新本機 sheet_state 並透過 CloudWriteGateway（sync_engine）排程同步雲端。
    """
    data = request.get_json(silent=True) or {}
    keep_rid = str(data.get("keep_record_id") or "").strip()
    absorb_rid = str(data.get("absorb_record_id") or "").strip()
    if not keep_rid or not absorb_rid or keep_rid == absorb_rid:
        return jsonify({"ok": False, "error": "請提供兩個不同的書籍系統ID（keep_record_id 與 absorb_record_id）"}), 400

    st = _storage()
    if st is None:
        return jsonify({"ok": False, "error": "本機資料庫尚未初始化"}), 500
    state = st.get_kv("sheet_state") or {}
    k_stype, k_lfield, k_idx, k_row = _locate_book_in_state(state, keep_rid, str(data.get("keep_sheet_type") or ""))
    a_stype, a_lfield, a_idx, a_row = _locate_book_in_state(state, absorb_rid, str(data.get("absorb_sheet_type") or ""))
    if k_row is None or a_row is None:
        return jsonify({"ok": False, "error": "在本機書庫找不到指定的一本或兩本書籍，請先同步最新書單"}), 404

    k_before = dict(k_row)
    a_before = dict(a_row)

    # 1. 智慧合併欄位（保留主書現有資料，補齊空白欄並合併書店來源）
    k_store = str(k_row.get("書店來源") or "").strip()
    a_store = str(a_row.get("書店來源") or "").strip()
    merged_store = k_store
    if a_store and a_store.lower() not in k_store.lower():
        merged_store = f"{k_store} + {a_store}" if k_store else a_store

    updates: Dict[str, Any] = {
        "media_type": "實體+電子",
    }
    k_row["載體類型"] = "實體+電子"
    if merged_store != k_store:
        k_row["書店來源"] = merged_store
        updates["store"] = merged_store

    fill_pairs = (
        ("ISBN", "isbn"),
        ("作者", "author"),
        ("繪師", "illustrator"),
        ("出版社", "publisher"),
        ("出版日", "publish_date"),
        ("連結", "url"),
        ("作品群組", "work_group"),
        ("簽名書", "signed_book"),
        ("完結", "completed_book"),
    )
    for zh_col, en_key in fill_pairs:
        cur_v = str(k_row.get(zh_col) or "").strip()
        inc_v = str(a_row.get(zh_col) or "").strip()
        if not cur_v and inc_v:
            k_row[zh_col] = inc_v
            updates[en_key] = inc_v

    # 2. 寫入來源指紋與 Tombstone 永久防重
    link_repo = SourceLinksRepository()
    kept_links = link_repo.add_links_for_book(keep_rid, k_before, is_tombstone=False)
    tomb_links = link_repo.add_links_for_book(
        keep_rid,
        a_before,
        is_tombstone=True,
        merged_from_record_id=absorb_rid,
    )

    # 3. 寫入統一可逆還原快照（RollbackManager -> undo_snapshots）
    undo_id = ""
    undo_entry = {
        "keep_sheet_type": k_stype,
        "keep_before": k_before,
        "absorb_sheet_type": a_stype,
        "absorb_before": a_before,
        "count": 2,
    }
    try:
        from core.rollback_manager import get_rollback_manager
        undo_rec = get_rollback_manager().record(
            op_type="merge_dual",
            module="BOOKS",
            label=f"🔗 雙版本合併：{k_before.get('書名', '')}",
            summary=f"合併 {a_before.get('書店來源') or a_before.get('載體類型')} 至 {k_before.get('書名', '')}（實體+電子）",
            payload=undo_entry,
        )
        undo_id = str(undo_rec.get("id") or "")
    except Exception:
        pass

    # 4. 更新本機 sheet_state（移除被吸收列）
    absorb_list = list(state.get(a_lfield) or [])
    if 0 <= a_idx < len(absorb_list):
        absorb_list.pop(a_idx)
        state[a_lfield] = absorb_list
    _save_sheet_state(state)

    # 5. 透過統一寫入閘道（CloudWriteGateway）排入雲端更新與精準單列刪除（使用 GAS 標準 op 欄位＋雲端回滾快照）
    _enqueue_cloud_ops([
        {
            "op": "update",
            "sheet_type": k_stype,
            "record_id": keep_rid,
            "book_key": str(k_row.get("辨識鍵") or ""),
            "orig_title": str(k_row.get("書名") or ""),
            "orig_isbn": str(k_row.get("ISBN") or ""),
            "updates": updates,
        },
        {
            "op": "delete",
            "sheet_type": a_stype,
            "record_id": absorb_rid,
            "book_key": str(a_before.get("辨識鍵") or ""),
            "title": str(a_before.get("書名") or ""),
            "orig_title": str(a_before.get("書名") or ""),
            "orig_isbn": str(a_before.get("ISBN") or ""),
            "rollback_row": a_before,
            "single_only": True,
        },
    ])

    _enqueue_hidden_table("source_links", reason="merge_dual")
    _logger().success(
        "SERIES",
        "series.book.merge_dual",
        f"已合併雙版本為「實體+電子」：{k_row.get('書名', '')}（保留 {keep_rid}・吸收 {absorb_rid}・寫入 {tomb_links} 筆永久防重墓碑）",
    )
    return jsonify({
        "ok": True,
        "keep_record_id": keep_rid,
        "absorb_record_id": absorb_rid,
        "merged_book": k_row,
        "kept_links": kept_links,
        "tombstone_links": tomb_links,
        "undo_id": undo_id,
    })


def _apply_work_group_to_books(
    state: Dict[str, Any],
    series_names: List[str],
    group_name: str,
) -> List[Dict[str, Any]]:
    """將指定系列清單的本地書籍寫入 AB 作品群組，並回傳需推送至雲端寫入閘道的 update ops。"""
    target_sks = {RuleEngine.series.normalize_series_key(s) for s in series_names if str(s or "").strip()}
    if not target_sks:
        return []
    ops: List[Dict[str, Any]] = []
    for stype, lfield in _SHEET_FIELDS:
        for row in (state.get(lfield) or []):
            if not isinstance(row, dict):
                continue
            _, skey, _ = _row_series_and_vol(row)
            if skey in target_sks:
                if str(row.get("作品群組") or "").strip() != group_name:
                    row["作品群組"] = group_name
                    ops.append({
                        "op": "update",
                        "sheet_type": stype,
                        "record_id": str(row.get("系統ID") or ""),
                        "book_key": str(row.get("辨識鍵") or ""),
                        "orig_title": str(row.get("書名") or ""),
                        "orig_isbn": str(row.get("ISBN") or ""),
                        "updates": {"work_group": group_name},
                    })
    return ops


@bp.route("/api/series/group", methods=["POST"])
def api_series_upsert_group():
    """建立或編修作品群組（Franchise），支援 group_id 原地更名與 replace_members 精準增刪成員並留存回滾點。"""
    data = request.get_json(silent=True) or {}
    group_name = str(data.get("group_name") or "").strip()
    if not group_name:
        return jsonify({"ok": False, "error": "作品群組名稱不可為空"}), 400
    note = str(data.get("note") or "").strip()
    req_gid = str(data.get("group_id") or "").strip()
    replace_members = bool(data.get("replace_members"))
    members_in = data.get("members") or []
    if not isinstance(members_in, list):
        return jsonify({"ok": False, "error": "members 必須為陣列"}), 400

    ser_repo = SeriesRepository()
    prev_group = ser_repo.get_group_with_members(req_gid) if req_gid else None
    if prev_group is None:
        for ex_g in ser_repo.list_groups_with_members():
            if str(ex_g.get("group_key") or "").lower() == group_name.lower():
                prev_group = ex_g
                break

    grp = ser_repo.upsert_group(group_name, note=note, group_id=req_gid)
    gid = grp["group_id"]

    parsed_members: List[Dict[str, Any]] = []
    for idx, m in enumerate(members_in):
        if isinstance(m, str):
            sname = m.strip()
            rel = RuleEngine.series.detect_relation_type(sname)[0]
            order = 0 if rel == "main" else (idx + 1)
        elif isinstance(m, dict):
            sname = str(m.get("series_name") or "").strip()
            rel = str(m.get("relation_type") or "").strip() or RuleEngine.series.detect_relation_type(sname)[0]
            order = int(m.get("sort_order") if m.get("sort_order") is not None else (0 if rel == "main" else idx + 1))
        else:
            continue
        if not sname:
            continue
        parsed_members.append({"series_name": sname, "relation_type": rel, "sort_order": order})

    removed_series: List[str] = []
    if replace_members:
        rep = ser_repo.replace_group_members(gid, parsed_members)
        saved_members = rep["saved"]
        removed_series = rep["removed_series"]
    else:
        saved_members = []
        for pm in parsed_members:
            saved_members.append(
                ser_repo.set_series_relation(
                    pm["series_name"],
                    group_id=gid,
                    relation_type=pm["relation_type"],
                    sort_order=pm["sort_order"],
                )
            )
    member_names = [m["series_name"] for m in saved_members]

    updated_books = 0
    st = _storage()
    if st is not None and (member_names or removed_series):
        state = st.get_kv("sheet_state") or {}
        ops: List[Dict[str, Any]] = []
        if member_names:
            ops.extend(_apply_work_group_to_books(state, member_names, group_name))
        if removed_series:
            ops.extend(_apply_work_group_to_books(state, removed_series, ""))
        if ops:
            _save_sheet_state(state)
            updated_books = len(ops)
            _enqueue_cloud_ops(ops)

    _enqueue_hidden_table("series_relations", reason="group_save")
    try:
        from core.rollback_manager import get_rollback_manager
        get_rollback_manager().record(
            op_type="series_group_save",
            module="SERIES",
            label=f"🧭 {'編修' if prev_group else '建立'}作品群組：{group_name}",
            summary=f"成員 {len(saved_members)} 個系列" + (f"・移出 {len(removed_series)} 個" if removed_series else ""),
            payload={
                "group_id": gid,
                "prev_group": prev_group,
                "created_members": member_names,
                "count": len(saved_members) + len(removed_series),
            },
        )
    except Exception:
        pass
    _logger().success(
        "SERIES",
        "series.group.save",
        f"已儲存作品群組「{group_name}」（涵蓋 {len(saved_members)} 個系列・同步更新 {updated_books} 本書之 AB 作品群組）",
    )
    return jsonify({
        "ok": True,
        "group": {**grp, "members": saved_members},
        "removed_series": removed_series,
        "updated_books": updated_books,
    })


@bp.route("/api/series/group/<group_id>", methods=["DELETE"])
def api_series_delete_group(group_id: str):
    """解散作品群組（保留所有書籍不動，僅清空 AB 作品群組標記，並留存統一回滾點）。"""
    ser_repo = SeriesRepository()
    prev_group = ser_repo.get_group_with_members(group_id)
    res = ser_repo.delete_group(group_id)
    if not res.get("deleted"):
        return jsonify({"ok": False, "error": f"找不到作品群組：{group_id}"}), 404

    released = res.get("released_series") or []
    updated_books = 0
    st = _storage()
    if st is not None and released:
        state = st.get_kv("sheet_state") or {}
        ops = _apply_work_group_to_books(state, released, "")
        if ops:
            _save_sheet_state(state)
            updated_books = len(ops)
            _enqueue_cloud_ops(ops)

    _enqueue_hidden_table("series_relations", reason="group_delete")
    try:
        from core.rollback_manager import get_rollback_manager
        get_rollback_manager().record(
            op_type="series_group_delete",
            module="SERIES",
            label=f"🗑️ 解散作品群組：{res.get('group_name')}",
            summary=f"解除 {len(released)} 個系列關聯（可一鍵還原整組與 AB 作品群組）",
            payload={"group_id": group_id, "prev_group": prev_group, "count": len(released) or 1},
        )
    except Exception:
        pass
    _logger().info(
        "SERIES",
        "series.group.delete",
        f"已解散作品群組「{res.get('group_name')}」（解除 {len(released)} 個系列關聯・同步清空 {updated_books} 本書之作品群組欄）",
    )
    return jsonify({"ok": True, **res, "updated_books": updated_books})


@bp.route("/api/series/decide", methods=["POST"])
def api_series_decide():
    """寫入決策紀錄（book_normalized / series_distinct / series_franchise / series_merge）。"""
    data = request.get_json(silent=True) or {}
    dtype = str(data.get("decision_type") or "").strip().lower()
    dec_repo = DecisionsRepository()

    if dtype == "book_normalized":
        books = data.get("books") or []
        if not isinstance(books, list) or not books:
            return jsonify({"ok": False, "error": "books 陣列不可為空"}), 400
        marked = 0
        for b in books:
            if not isinstance(b, dict):
                continue
            rid = str(b.get("record_id") or "").strip()
            if rid:
                dec_repo.mark_book_normalized(
                    rid,
                    str(b.get("title") or ""),
                    str(b.get("series_name") or ""),
                    str(b.get("volume") or ""),
                )
                marked += 1
        _enqueue_hidden_table("decisions", reason="book_normalized")
        _logger().success("SERIES", "series.decide.book_normalized", f"已將 {marked} 本書標記為一致化確認（未異動書名前不再重複提醒）")
        return jsonify({"ok": True, "decision_type": dtype, "marked_count": marked})

    if dtype == "series_merge":
        return jsonify({
            "ok": False,
            "error": "v5.0.10 方案 B 已停用「合併別名」遮罩，請改用「🧹 書名一致化整理精靈」直接統一真實書名，或設為「🧭 同作品群組」",
        }), 410

    if dtype in ("series_distinct", "series_franchise"):
        sa = str(data.get("series_a") or "").strip()
        sb = str(data.get("series_b") or "").strip()
        if not sa or not sb:
            return jsonify({"ok": False, "error": "請提供 series_a 與 series_b"}), 400
        s1, s2 = sorted((sa.lower(), sb.lower()))
        dkey = f"pair:{s1}|{s2}"
        dec_repo.upsert_decision(
            dkey,
            dtype,
            payload={"pair": [sa, sb], "group_name": str(data.get("group_name") or sa)},
        )

        extra: Dict[str, Any] = {}
        if dtype == "series_franchise":
            gname = str(data.get("group_name") or (sa if len(sa) <= len(sb) else sb)).strip()
            ser_repo = SeriesRepository()
            grp = ser_repo.upsert_group(gname)
            rel_a = str(data.get("relation_a") or RuleEngine.series.detect_relation_type(sa)[0])
            rel_b = str(data.get("relation_b") or RuleEngine.series.detect_relation_type(sb)[0])
            ser_repo.set_series_relation(sa, group_id=grp["group_id"], relation_type=rel_a, sort_order=0 if rel_a == "main" else 1)
            ser_repo.set_series_relation(sb, group_id=grp["group_id"], relation_type=rel_b, sort_order=0 if rel_b == "main" else 2)
            st = _storage()
            if st is not None:
                state = st.get_kv("sheet_state") or {}
                ops = _apply_work_group_to_books(state, [sa, sb], gname)
                if ops:
                    _save_sheet_state(state)
                    _enqueue_cloud_ops(ops)
                    extra["updated_books"] = len(ops)
            extra["group"] = grp

        _enqueue_hidden_table("decisions", reason=dtype)
        if dtype == "series_franchise":
            _enqueue_hidden_table("series_relations", reason=dtype)
        try:
            from core.rollback_manager import get_rollback_manager
            get_rollback_manager().record(
                op_type="series_decision",
                module="SERIES",
                label=f"🧭 系列決策（{'設為同群組' if dtype == 'series_franchise' else '標記不同系列'}）：{sa} ↔ {sb}",
                summary=f"decision_key={dkey}",
                payload={"decision_key": dkey, "decision_type": dtype, "pair": [sa, sb], "count": 1},
            )
        except Exception:
            pass
        _logger().success("SERIES", f"series.decide.{dtype}", f"已記錄系列決策（{dtype}）：{sa} ↔ {sb}")
        return jsonify({"ok": True, "decision_key": dkey, "decision_type": dtype, **extra})

    return jsonify({"ok": False, "error": f"不支援的決策類型：{dtype}"}), 400


@bp.route("/api/series/decide/revoke", methods=["POST"])
def api_series_decide_revoke():
    data = request.get_json(silent=True) or {}
    dk = str(data.get("decision_key") or "").strip()
    if not dk:
        return jsonify({"ok": False, "error": "請提供 decision_key"}), 400
    ok = DecisionsRepository().delete_decision(dk)
    if not ok:
        return jsonify({"ok": False, "error": f"找不到決策紀錄：{dk}"}), 404
    _enqueue_hidden_table("decisions", reason="decision_revoke")
    _logger().info("SERIES", "series.decide.revoke", f"已撤銷決策紀錄：{dk}")
    return jsonify({"ok": True, "revoked": dk})


@bp.route("/api/series/health", methods=["GET"])
def api_series_health():
    """🩺 資料健康檢查：全面掃描書庫重複載體、缺系統ID、未歸群組外傳、孤兒來源指紋與舊 config.legacy.json。"""
    st = _storage()
    state = (st.get_kv("sheet_state") if st else None) or {}
    ser_repo = SeriesRepository()
    link_repo = SourceLinksRepository()

    total_books = 0
    missing_rid: List[Dict[str, Any]] = []
    valid_rids: set[str] = set()
    all_series_names: set[str] = set()

    for stype, lfield in _SHEET_FIELDS:
        for row in (state.get(lfield) or []):
            if not isinstance(row, dict):
                continue
            total_books += 1
            rid = str(row.get("系統ID") or "").strip()
            if not rid:
                missing_rid.append({"sheet_type": stype, "title": str(row.get("書名") or "")})
            else:
                valid_rids.add(rid)
            sname, _, _ = _row_series_and_vol(row)
            if sname:
                all_series_names.add(sname)

    dual_cands = _find_dual_media_candidates(state)

    grouped_sks = {
        RuleEngine.series.normalize_series_key(r.get("series_name") or r.get("series_key") or "")
        for r in ser_repo.list_relations()
        if str(r.get("group_id") or "").strip()
    }
    unassigned_spinoffs: List[Dict[str, Any]] = []
    for sn in sorted(all_series_names):
        rel, lbl = RuleEngine.series.detect_relation_type(sn)
        if rel != "main":
            sk = RuleEngine.series.normalize_series_key(sn)
            if sk not in grouped_sks:
                unassigned_spinoffs.append({"series_name": sn, "relation_type": rel, "relation_label": lbl})

    all_links = link_repo.list_all()
    orphan_links = [
        lk for lk in all_links
        if not lk.get("is_tombstone") and valid_rids and str(lk.get("record_id") or "") not in valid_rids
    ]

    legacy_path = get_config_path().with_name("config.legacy.json")
    legacy_exists = legacy_path.exists()
    legacy_size = legacy_path.stat().st_size if legacy_exists else 0

    penalty = min(40, len(dual_cands) * 4) + min(30, len(missing_rid) * 5) + min(20, len(unassigned_spinoffs) * 2) + min(10, len(orphan_links))
    score = max(0, 100 - penalty)

    return jsonify({
        "ok": True,
        "score": score,
        "total_books": total_books,
        "issues": {
            "dual_duplicates_count": len(dual_cands),
            "missing_record_id_count": len(missing_rid),
            "missing_record_id_samples": missing_rid[:20],
            "unassigned_spinoffs_count": len(unassigned_spinoffs),
            "unassigned_spinoffs_samples": unassigned_spinoffs[:30],
            "orphan_source_links_count": len(orphan_links),
            "tombstone_links_count": sum(1 for lk in all_links if lk.get("is_tombstone")),
            "legacy_config_exists": legacy_exists,
            "legacy_config_size_bytes": legacy_size,
        },
    })


@bp.route("/api/series/health/cleanup_legacy_config", methods=["POST"])
def api_series_cleanup_legacy_config():
    """經使用者明確確認後，將過渡期 config.legacy.json 歸檔至 data/backups/ 並移除原檔。"""
    data = request.get_json(silent=True) or {}
    if not data.get("confirm"):
        return jsonify({"ok": False, "error": "需明確傳入 confirm=true 才可清理 config.legacy.json"}), 400
    legacy_path = get_config_path().with_name("config.legacy.json")
    if not legacy_path.exists():
        return jsonify({"ok": True, "removed": False, "message": "目前不存在 config.legacy.json"})
    bdir = get_backups_dir()
    archived = bdir / f"config.legacy.{datetime.now().strftime('%Y%m%d-%H%M%S')}.json"
    archived.write_bytes(legacy_path.read_bytes())
    legacy_path.unlink(missing_ok=True)
    _logger().info("MIGRATION", "migration.legacy_config.cleanup", f"已將過渡期 config.legacy.json 安全歸檔至 {archived.name} 並清理原檔")
    return jsonify({"ok": True, "removed": True, "archived_path": str(archived)})
