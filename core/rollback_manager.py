"""
BookTracker 統一操作回滾與還原中心核心（core/rollback_manager.py，v5.1.12）。
=======================================================================
將全系統所有可逆操作（書籍編修／刪除／一致化／雙版本合併、系列群組／決策／一致化忽略、
簽名收藏刪除等）收斂至 SQLite 正規化表 `undo_snapshots` 單一真相源（保留最近 100 筆），
並與標準 12 模組 LOG（trace_id）雙向串聯，還原雲端寫入一律經由 CloudWriteGateway。
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional

from core.db.repositories.sync_queue_repo import UndoSnapshotsRepository
from core.logger import get_trace_id

VALID_ROLLBACK_MODULES = ("BOOKS", "SERIES", "COLLECTION", "DOUJIN", "SYSTEM")

_OP_TO_MODULE = {
    "delete_book": "BOOKS",
    "edit_book": "BOOKS",
    "batch_edit": "BOOKS",
    "batch_delete": "BOOKS",
    "mark_purchased": "BOOKS",
    "normalize_books": "BOOKS",
    "merge_dual": "BOOKS",
    "creator_audit_apply": "BOOKS",
    "series_group_save": "SERIES",
    "series_group_delete": "SERIES",
    "series_decision": "SERIES",
    "normalize_ignore": "SERIES",
    "signature": "COLLECTION",
    "signature_delete": "COLLECTION",
}


class RollbackManager:
    """全系統唯一回滾快照管理中心（SQLite `undo_snapshots` 單一真相源）。"""

    def __init__(self, db_path: Optional[str] = None, max_keep: int = 100):
        self._repo = UndoSnapshotsRepository(db_path=db_path)
        self._max_keep = max(20, int(max_keep or 100))

    @staticmethod
    def infer_module(op_type: str, explicit_module: str = "") -> str:
        mod = str(explicit_module or "").strip().upper()
        if mod in VALID_ROLLBACK_MODULES:
            return mod
        op = str(op_type or "").strip().lower()
        if op in _OP_TO_MODULE:
            return _OP_TO_MODULE[op]
        if op.startswith("series"):
            return "SERIES"
        if op.startswith("signature") or op.startswith("person") or op.startswith("collection"):
            return "COLLECTION"
        if op.startswith("doujin") or op.startswith("circle"):
            return "DOUJIN"
        return "BOOKS"

    def record(
        self,
        *,
        op_type: str,
        label: str,
        summary: str = "",
        payload: Optional[Dict[str, Any]] = None,
        module: str = "",
        trace_id: str = "",
        undo_id: str = "",
        created_at: str = "",
        restored: bool = False,
        restored_at: str = "",
    ) -> Dict[str, Any]:
        uid = str(undo_id or "").strip() or f"undo_{uuid.uuid4().hex[:10]}"
        mod = self.infer_module(op_type, module)
        tid = str(trace_id or "").strip() or get_trace_id()
        body = dict(payload or {})
        rec = self._repo.push(
            undo_id=uid,
            op_type=str(op_type or "unknown"),
            label=str(label or op_type)[:160],
            summary=str(summary or "")[:240],
            payload=body,
            module=mod,
            trace_id=tid,
            created_at=created_at,
            restored=restored,
            restored_at=restored_at,
            max_keep=self._max_keep,
        )
        return rec

    def record_sheet_undo(
        self,
        *,
        op_type: str,
        label: str,
        summary: str,
        restore_rows: Optional[List[Dict[str, Any]]] = None,
        revert_updates: Optional[List[Dict[str, Any]]] = None,
        revert_moves: Optional[List[Dict[str, Any]]] = None,
        module: str = "BOOKS",
        trace_id: str = "",
    ) -> Dict[str, Any]:
        r_rows = list(restore_rows or [])
        r_upds = list(revert_updates or [])
        r_mvs = list(revert_moves or [])
        cnt = len(r_rows) + len(r_upds) + sum(len(m.get("items") or []) for m in r_mvs)
        payload = {
            "kind": "sheet_ops",
            "count": cnt,
            "restore_rows": r_rows,
            "revert_updates": r_upds,
            "revert_moves": r_mvs,
        }
        rec = self.record(
            op_type=op_type,
            label=label,
            summary=summary,
            payload=payload,
            module=module,
            trace_id=trace_id,
        )
        rec["count"] = cnt
        rec["restore_rows"] = r_rows
        rec["revert_updates"] = r_upds
        rec["revert_moves"] = r_mvs
        return rec

    def migrate_legacy_kv_if_needed(self, storage: Any) -> int:
        """首次升級時自動將舊版 kv_cache['sheet_undo_history'] 無痛搬遷至 SQLite undo_snapshots（冪等不重複）。"""
        if storage is None:
            return 0
        try:
            if storage.get_kv("undo_kv_migrated_v4"):
                return 0
            old_hist = list(storage.get_kv("sheet_undo_history") or [])
            migrated = 0
            for it in reversed(old_hist):
                if not isinstance(it, dict):
                    continue
                uid = str(it.get("id") or "").strip()
                if not uid:
                    continue
                if self._repo.get(uid):
                    continue
                r_rows = list(it.get("restore_rows") or [])
                r_upds = list(it.get("revert_updates") or [])
                r_mvs = list(it.get("revert_moves") or [])
                cnt = int(it.get("count") or (len(r_rows) + len(r_upds) + sum(len(m.get("items") or []) for m in r_mvs)))
                self.record(
                    undo_id=uid,
                    op_type=str(it.get("op_type") or "sheet_ops"),
                    label=str(it.get("label") or "歷史操作"),
                    summary=str(it.get("summary") or ""),
                    payload={
                        "kind": "sheet_ops",
                        "count": cnt,
                        "restore_rows": r_rows,
                        "revert_updates": r_upds,
                        "revert_moves": r_mvs,
                    },
                    module=self.infer_module(str(it.get("op_type") or "")),
                    created_at=str(it.get("created_at") or ""),
                    restored=bool(it.get("restored")),
                    restored_at=str(it.get("restored_at") or ""),
                )
                migrated += 1
            storage.set_kv("undo_kv_migrated_v4", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
            return migrated
        except Exception:
            return 0

    def get_entry(self, undo_id: str) -> Optional[Dict[str, Any]]:
        return self._repo.get(undo_id)

    def mark_restored(self, undo_id: str) -> Optional[Dict[str, Any]]:
        return self._repo.mark_restored(undo_id)

    def list_entries(
        self,
        *,
        storage: Any = None,
        module: str = "",
        limit: int = 100,
        include_restored: bool = True,
    ) -> List[Dict[str, Any]]:
        if storage is not None:
            self.migrate_legacy_kv_if_needed(storage)
        rows = self._repo.list_recent(limit=limit, module=module, include_restored=include_restored)
        out: List[Dict[str, Any]] = []
        for r in rows:
            p = r.get("payload") if isinstance(r.get("payload"), dict) else {}
            cnt = int(
                p.get("count")
                or len(p.get("restore_rows") or [])
                + len(p.get("revert_updates") or [])
                + sum(len(m.get("items") or []) for m in (p.get("revert_moves") or []))
                or 1
            )
            out.append({
                "id": r["id"],
                "undo_id": r["id"],
                "module": r["module"],
                "op_type": r["op_type"],
                "label": r["label"],
                "summary": r["summary"],
                "count": cnt,
                "created_at": r["created_at"],
                "restored": bool(r["restored"]),
                "restored_at": r["restored_at"],
                "trace_id": r["trace_id"],
                "can_restore": not bool(r["restored"]),
                "restore_rows_count": len(p.get("restore_rows") or []),
                "revert_updates_count": len(p.get("revert_updates") or []),
                "revert_moves_count": sum(len(m.get("items") or []) for m in (p.get("revert_moves") or [])),
            })
        return out


_ROLLBACK_SINGLETON: Optional[RollbackManager] = None


def get_rollback_manager() -> RollbackManager:
    global _ROLLBACK_SINGLETON
    if _ROLLBACK_SINGLETON is None:
        _ROLLBACK_SINGLETON = RollbackManager()
    return _ROLLBACK_SINGLETON
