"""
♻️ 統一操作回滾與還原中心路由（routes/rollback.py，v5.1.12）。
================================================================
將全系統所有可逆操作統一收容於「📋 紀錄 LOG → ♻️ 統一操作回滾中心」，
單一讀取 SQLite `undo_snapshots`（最近 100 筆）與雲端 `_BookTracker雲端回滾庫`，
還原寫入全數經由 `CloudWriteGateway` 與各領域 Repository 統一執行並寫入 12 模組 LOG。
"""

from __future__ import annotations

from typing import Any, Dict, List

from flask import Blueprint, current_app, jsonify, request

from core.config import load_config, save_config
from core.db.repositories.collection_repo import CollectionRepository
from core.db.repositories.decisions_repo import DecisionsRepository
from core.db.repositories.series_repo import SeriesRepository
from core.logger import get_action_logger
from core.rollback_manager import get_rollback_manager

bp = Blueprint("bt_rollback", __name__)


def _ctx() -> Dict[str, Any]:
    return current_app.config.get("BT_CTX") or {}


def _logger():
    return _ctx().get("logger") or get_action_logger()


def _storage():
    return _ctx().get("storage")


def _sync_engine():
    return _ctx().get("sync_engine")


def _save_sheet_state(state: Dict[str, Any]) -> None:
    fn = _ctx().get("save_sheet_state")
    if callable(fn):
        fn(state)


def _schedule_collection_sync(reason: str = "rollback") -> None:
    fn = _ctx().get("schedule_collection_sync")
    if callable(fn):
        try:
            fn(reason=reason)
        except Exception:
            pass


@bp.route("/api/rollback/list", methods=["GET"])
def api_rollback_list():
    """列出統一回滾中心所有本機可逆操作（支援 module 篩選，自動無痛搬遷舊 kv 紀錄）。"""
    module = str(request.args.get("module") or "").strip().upper()
    try:
        limit = max(1, min(200, int(request.args.get("limit") or 100)))
    except Exception:
        limit = 100
    mgr = get_rollback_manager()
    entries = mgr.list_entries(storage=_storage(), module=module, limit=limit, include_restored=True)
    # 統計各模組尚可還原筆數供前端分頁標籤顯示
    all_entries = entries if not module else mgr.list_entries(storage=_storage(), module="", limit=100, include_restored=True)
    counts: Dict[str, int] = {"ALL": len(all_entries), "RESTORABLE": 0}
    for e in all_entries:
        m = str(e.get("module") or "BOOKS")
        counts[m] = counts.get(m, 0) + 1
        if not e.get("restored"):
            counts["RESTORABLE"] += 1
    return jsonify({"ok": True, "entries": entries, "counts": counts})


@bp.route("/api/rollback/restore", methods=["POST"])
def api_rollback_restore():
    """統一回滾還原入口：依 op_type 分流至對應領域還原器，雲端一律經 CloudWriteGateway。"""
    data = request.get_json(silent=True) or {}
    undo_id = str(data.get("id") or data.get("undo_id") or "").strip()
    if not undo_id:
        return jsonify({"ok": False, "error": "缺少還原點 id"}), 400

    mgr = get_rollback_manager()
    mgr.migrate_legacy_kv_if_needed(_storage())
    entry = mgr.get_entry(undo_id)
    if not entry:
        return jsonify({"ok": False, "error": "找不到該筆還原紀錄（可能已超過保留上限）"}), 404
    if entry.get("restored"):
        return jsonify({"ok": False, "error": "這筆紀錄已經還原過囉，避免重複覆寫！"}), 400

    op_type = str(entry.get("op_type") or "").strip().lower()
    payload = entry.get("payload") if isinstance(entry.get("payload"), dict) else {}
    mod = str(entry.get("module") or "BOOKS")
    label = str(entry.get("label") or op_type)

    # 1. 書籍試算表型操作（刪除／編輯／一致化／轉已購／批次修改）→ 委派既有安全還原通道
    if payload.get("kind") == "sheet_ops" or any(
        payload.get(k) for k in ("restore_rows", "revert_updates", "revert_moves")
    ):
        fn = _ctx().get("execute_sheet_undo_entry")
        if callable(fn):
            return fn(entry, local_first=bool(data.get("local_first")))
        return jsonify({"ok": False, "error": "尚未註冊試算表還原通道"}), 500

    # 2. 簽名收藏刪除還原
    if op_type in ("signature", "signature_delete") and isinstance(payload.get("signature"), dict):
        sig_data = dict(payload["signature"])
        CollectionRepository().upsert_signature(sig_data)
        mgr.mark_restored(undo_id)
        _schedule_collection_sync("signature_save")
        _logger().success("COLLECTION", "collection.rollback.restore", f"已還原簽名收藏：{sig_data.get('item_title', '')}")
        return jsonify({"ok": True, "id": undo_id, "label": label, "restored_type": "signature"})

    # 3. 系列關係決策撤銷還原（series_distinct / series_franchise）
    if op_type == "series_decision":
        dk = str(payload.get("decision_key") or "").strip()
        if dk:
            DecisionsRepository().delete_decision(dk)
        se = _sync_engine()
        if se is not None:
            se.enqueue_hidden_table("decisions", reason="rollback_decision", delay_sec=4.0)
        mgr.mark_restored(undo_id)
        _logger().success("SERIES", "series.rollback.restore", f"已撤銷系列決策還原：{label}")
        return jsonify({"ok": True, "id": undo_id, "label": label, "restored_type": "series_decision"})

    # 4. 書名一致化「標記已整理（不再顯示）」還原
    if op_type == "normalize_ignore":
        key = str(payload.get("key") or "").strip().lower()
        cfg = load_config() or {}
        ignored = list(cfg.get("normalized_ignored_groups") or [])
        new_ig = [
            x for x in ignored
            if str((x.get("key") if isinstance(x, dict) else x) or "").strip().lower() != key
        ]
        save_config({"normalized_ignored_groups": new_ig})
        se = _sync_engine()
        if se is not None:
            se.enqueue_settings_backup(reason="rollback_normalize_ignore", delay_sec=4.0)
        mgr.mark_restored(undo_id)
        _logger().success("SERIES", "series.rollback.restore", f"已還原一致化已整理群組：{payload.get('label') or key}")
        return jsonify({"ok": True, "id": undo_id, "label": label, "restored_type": "normalize_ignore"})

    # 5. 作品群組建立／編修／解散還原
    if op_type in ("series_group_save", "series_group_delete"):
        from routes.series import _apply_work_group_to_books

        ser_repo = SeriesRepository()
        prev_group = payload.get("prev_group")
        cur_gid = str(payload.get("group_id") or "").strip()
        affected_clear = list(payload.get("created_members") or [])
        st = _storage()
        state = (st.get_kv("sheet_state") if st else None) or {}
        all_ops: List[Dict[str, Any]] = []

        if isinstance(prev_group, dict) and prev_group.get("group_name"):
            g = ser_repo.upsert_group(
                str(prev_group["group_name"]),
                note=str(prev_group.get("note") or ""),
                group_id=str(prev_group.get("group_id") or cur_gid),
            )
            rep = ser_repo.replace_group_members(g["group_id"], list(prev_group.get("members") or []))
            kept_names = [m["series_name"] for m in rep.get("saved") or []]
            removed_names = list(rep.get("removed_series") or [])
            if kept_names:
                all_ops.extend(_apply_work_group_to_books(state, kept_names, g["group_name"]))
            if removed_names:
                all_ops.extend(_apply_work_group_to_books(state, removed_names, ""))
        elif cur_gid:
            res_del = ser_repo.delete_group(cur_gid)
            rel_s = list(res_del.get("released_series") or affected_clear)
            if rel_s:
                all_ops.extend(_apply_work_group_to_books(state, rel_s, ""))

        if all_ops and st is not None:
            _save_sheet_state(state)
            se = _sync_engine()
            if se is not None:
                for op in all_ops:
                    se.enqueue(op)
        se = _sync_engine()
        if se is not None:
            se.enqueue_hidden_table("series_relations", reason="rollback_series_group", delay_sec=4.0)
        mgr.mark_restored(undo_id)
        _logger().success("SERIES", "series.rollback.restore", f"已還原作品群組變更：{label}")
        return jsonify({"ok": True, "id": undo_id, "label": label, "restored_type": op_type})

    # 6. 實體＋電子雙版本合併還原（復原被吸收列與主列原始狀態）
    if op_type == "merge_dual" and isinstance(payload.get("absorb_before"), dict):
        from core.db.repositories.source_links_repo import SourceLinksRepository

        st = _storage()
        state = (st.get_kv("sheet_state") if st else None) or {}
        fmap = {"purchased": "purchased", "physical": "wishlist", "ebook": "ebook_wishlist"}
        k_field = fmap.get(str(payload.get("keep_sheet_type") or "purchased"), "purchased")
        a_field = fmap.get(str(payload.get("absorb_sheet_type") or "purchased"), "purchased")
        k_before = dict(payload.get("keep_before") or {})
        a_before = dict(payload.get("absorb_before") or {})
        k_rid = str(k_before.get("系統ID") or "").strip()
        k_rows = list(state.get(k_field) or [])
        for idx_r, row_obj in enumerate(k_rows):
            if k_rid and str(row_obj.get("系統ID") or "").strip() == k_rid:
                k_rows[idx_r] = k_before
                break
        state[k_field] = k_rows
        a_rows = list(state.get(a_field) or [])
        a_rows.append(a_before)
        state[a_field] = a_rows
        _save_sheet_state(state)
        se = _sync_engine()
        if se is not None:
            se.enqueue({
                "op": "upsert",
                "sheet_type": str(payload.get("absorb_sheet_type") or "purchased"),
                "books": [a_before],
                "force_allow_duplicates": True,
            })
            if k_rid:
                se.enqueue({
                    "op": "patch",
                    "sheet_type": str(payload.get("keep_sheet_type") or "purchased"),
                    "record_id": k_rid,
                    "orig_title": str(k_before.get("書名") or ""),
                    "updates": {
                        "media_type": str(k_before.get("載體類型") or ""),
                        "note": str(k_before.get("備註") or ""),
                    },
                })
            se.enqueue_hidden_table("source_links", reason="rollback_merge_dual", delay_sec=5.0)
        # 清理墓碑標記避免後續誤擋
        try:
            SourceLinksRepository().clear_tombstones_for_record(str(a_before.get("系統ID") or ""))
        except Exception:
            pass
        mgr.mark_restored(undo_id)
        _logger().success("BOOKS", "books.rollback.restore", f"已還原雙版本合併：{label}")
        return jsonify({"ok": True, "id": undo_id, "label": label, "restored_type": "merge_dual"})

    return jsonify({"ok": False, "error": f"不支援還原此類操作（{op_type}）"}), 400
