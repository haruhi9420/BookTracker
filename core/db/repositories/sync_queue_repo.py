"""統一雲端寫入佇列（cloud_write_queue）與本機操作還原中心（undo_snapshots）。"""

from __future__ import annotations

import json
import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional

from core.db.connection import db_transaction, get_db_path
from core.db.migrations import ensure_db_migrated


class SyncQueueRepository:
    def __init__(self, db_path: Optional[str] = None):
        self._explicit_db_path = db_path

    def _resolved(self) -> str:
        p = str(get_db_path(self._explicit_db_path).resolve())
        ensure_db_migrated(p)
        return p

    def enqueue(
        self,
        *,
        channel: str,
        payload: Dict[str, Any],
        priority: int = 2,
        coalesce_key: str = "",
        op_id: str = "",
        trace_id: str = "",
    ) -> Dict[str, Any]:
        """寫入持久化雲端佇列；若提供 coalesce_key，自動摺疊同通道尚未送出的舊快照。"""
        db_key = self._resolved()
        oid = str(op_id or payload.get("op_id") or "").strip() or f"op_{uuid.uuid4().hex[:14]}"
        now = datetime.now().isoformat(timespec="seconds")
        body = dict(payload)
        body["op_id"] = oid
        ckey = str(coalesce_key or "").strip()

        with db_transaction(db_key) as conn:
            if ckey:
                conn.execute(
                    "DELETE FROM cloud_write_queue WHERE channel = ? AND coalesce_key = ? AND status = 'pending'",
                    (channel, ckey),
                )
            conn.execute(
                """
                INSERT OR REPLACE INTO cloud_write_queue (
                    op_id, priority, channel, coalesce_key, payload_json, status, retry_count, trace_id, created_at
                ) VALUES (?, ?, ?, ?, ?, 'pending', 0, ?, ?)
                """,
                (
                    oid,
                    int(priority),
                    str(channel),
                    ckey,
                    json.dumps(body, ensure_ascii=False),
                    str(trace_id or ""),
                    now,
                ),
            )
        return {
            "op_id": oid,
            "priority": int(priority),
            "channel": str(channel),
            "coalesce_key": ckey,
            "payload": body,
            "created_at": now,
        }

    def list_pending(self, channel: Optional[str] = None) -> List[Dict[str, Any]]:
        db_key = self._resolved()
        with db_transaction(db_key) as conn:
            if channel:
                rows = conn.execute(
                    "SELECT * FROM cloud_write_queue WHERE channel = ? AND status IN ('pending', 'failed') ORDER BY priority ASC, created_at ASC",
                    (channel,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM cloud_write_queue WHERE status IN ('pending', 'failed') ORDER BY priority ASC, created_at ASC"
                ).fetchall()
            out: List[Dict[str, Any]] = []
            for r in rows:
                d = dict(r)
                try:
                    d["payload"] = json.loads(d.get("payload_json") or "{}")
                except Exception:
                    d["payload"] = {}
                out.append(d)
            return out

    def count_by_channel(self) -> Dict[str, int]:
        db_key = self._resolved()
        with db_transaction(db_key) as conn:
            rows = conn.execute(
                "SELECT channel, COUNT(*) AS cnt FROM cloud_write_queue WHERE status IN ('pending', 'failed') GROUP BY channel"
            ).fetchall()
            return {str(r["channel"]): int(r["cnt"] or 0) for r in rows}

    def delete_ops(self, op_ids: List[str]) -> int:
        ids = [str(x).strip() for x in (op_ids or []) if str(x).strip()]
        if not ids:
            return 0
        db_key = self._resolved()
        placeholders = ",".join("?" for _ in ids)
        with db_transaction(db_key) as conn:
            cur = conn.execute(f"DELETE FROM cloud_write_queue WHERE op_id IN ({placeholders})", ids)
            return int(cur.rowcount or 0)

    def mark_retry(self, op_ids: List[str]) -> None:
        ids = [str(x).strip() for x in (op_ids or []) if str(x).strip()]
        if not ids:
            return
        db_key = self._resolved()
        placeholders = ",".join("?" for _ in ids)
        with db_transaction(db_key) as conn:
            conn.execute(
                f"UPDATE cloud_write_queue SET status = 'failed', retry_count = retry_count + 1 WHERE op_id IN ({placeholders})",
                ids,
            )


class UndoSnapshotsRepository:
    def __init__(self, db_path: Optional[str] = None):
        self._explicit_db_path = db_path

    def _resolved(self) -> str:
        p = str(get_db_path(self._explicit_db_path).resolve())
        ensure_db_migrated(p)
        return p

    def push(
        self,
        *,
        undo_id: str,
        op_type: str,
        label: str,
        summary: str,
        payload: Dict[str, Any],
        module: str = "BOOKS",
        trace_id: str = "",
        created_at: str = "",
        restored: bool = False,
        restored_at: str = "",
        max_keep: int = 100,
    ) -> Dict[str, Any]:
        db_key = self._resolved()
        now = str(created_at or "").strip() or datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        mod = str(module or "BOOKS").strip().upper() or "BOOKS"
        tid = str(trace_id or "").strip()
        with db_transaction(db_key) as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO undo_snapshots (
                    undo_id, op_type, label, summary, payload_json, created_at,
                    module, trace_id, restored, restored_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    undo_id,
                    op_type,
                    label,
                    summary,
                    json.dumps(payload, ensure_ascii=False),
                    now,
                    mod,
                    tid,
                    1 if restored else 0,
                    str(restored_at or ""),
                ),
            )
            conn.execute(
                """
                DELETE FROM undo_snapshots WHERE undo_id NOT IN (
                    SELECT undo_id FROM undo_snapshots ORDER BY created_at DESC LIMIT ?
                )
                """,
                (int(max_keep),),
            )
        return {
            "id": undo_id,
            "undo_id": undo_id,
            "module": mod,
            "op_type": op_type,
            "label": label,
            "summary": summary,
            "trace_id": tid,
            "created_at": now,
            "restored": bool(restored),
            "restored_at": str(restored_at or ""),
        }

    def get(self, undo_id: str) -> Optional[Dict[str, Any]]:
        uid = str(undo_id or "").strip()
        if not uid:
            return None
        db_key = self._resolved()
        with db_transaction(db_key) as conn:
            row = conn.execute("SELECT * FROM undo_snapshots WHERE undo_id = ?", (uid,)).fetchone()
            if not row:
                return None
            return self._hydrate(row)

    def mark_restored(self, undo_id: str) -> Optional[Dict[str, Any]]:
        uid = str(undo_id or "").strip()
        if not uid:
            return None
        db_key = self._resolved()
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with db_transaction(db_key) as conn:
            conn.execute(
                "UPDATE undo_snapshots SET restored = 1, restored_at = ? WHERE undo_id = ?",
                (now, uid),
            )
            row = conn.execute("SELECT * FROM undo_snapshots WHERE undo_id = ?", (uid,)).fetchone()
            return self._hydrate(row) if row else None

    def _hydrate(self, row: Any) -> Dict[str, Any]:
        d = dict(row)
        d["id"] = str(d.get("undo_id") or "")
        d["module"] = str(d.get("module") or "BOOKS").upper()
        d["trace_id"] = str(d.get("trace_id") or "")
        d["restored"] = bool(d.get("restored") or 0)
        d["restored_at"] = str(d.get("restored_at") or "")
        try:
            d["payload"] = json.loads(d.get("payload_json") or "{}")
        except Exception:
            d["payload"] = {}
        return d

    def list_recent(self, limit: int = 100, *, module: str = "", include_restored: bool = True) -> List[Dict[str, Any]]:
        db_key = self._resolved()
        mod = str(module or "").strip().upper()
        clauses: List[str] = []
        params: List[Any] = []
        if mod and mod != "ALL":
            clauses.append("module = ?")
            params.append(mod)
        if not include_restored:
            clauses.append("COALESCE(restored, 0) = 0")
        where_sql = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        params.append(int(limit))
        with db_transaction(db_key) as conn:
            rows = conn.execute(
                f"SELECT * FROM undo_snapshots {where_sql} ORDER BY created_at DESC LIMIT ?",
                params,
            ).fetchall()
            return [self._hydrate(r) for r in rows]
