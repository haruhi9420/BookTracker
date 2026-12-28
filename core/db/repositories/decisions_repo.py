"""決策紀錄表（decisions）：記錄一致化確認雜湊、系列配對決定與忽略清單。"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any, Dict, Iterable, List, Optional

from core.db.connection import db_transaction, get_db_path
from core.db.memory_index import get_memory_index
from core.db.migrations import ensure_db_migrated


class DecisionsRepository:
    def __init__(self, db_path: Optional[str] = None):
        self._explicit_db_path = db_path

    def _resolved(self) -> str:
        p = str(get_db_path(self._explicit_db_path).resolve())
        ensure_db_migrated(p)
        return p

    def upsert_decision(
        self,
        decision_key: str,
        decision_type: str,
        *,
        title_hash: str = "",
        payload: Optional[Dict[str, Any]] = None,
    ) -> None:
        dk = str(decision_key or "").strip()
        if not dk:
            return
        db_key = self._resolved()
        now = datetime.now().isoformat(timespec="seconds")
        with db_transaction(db_key) as conn:
            conn.execute(
                """
                INSERT INTO decisions (decision_key, decision_type, title_hash, payload_json, decided_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(decision_key) DO UPDATE SET
                    decision_type = excluded.decision_type,
                    title_hash = excluded.title_hash,
                    payload_json = excluded.payload_json,
                    decided_at = excluded.decided_at
                """,
                (dk, str(decision_type), str(title_hash or ""), json.dumps(payload or {}, ensure_ascii=False), now),
            )
        get_memory_index().invalidate_data_slot(db_key, f"dec:{decision_type}")

    def list_by_type(self, decision_type: str) -> List[Dict[str, Any]]:
        db_key = self._resolved()
        with db_transaction(db_key) as conn:
            rows = conn.execute(
                "SELECT * FROM decisions WHERE decision_type = ? ORDER BY decided_at DESC",
                (decision_type,),
            ).fetchall()
            out = []
            for r in rows:
                d = dict(r)
                try:
                    d["payload"] = json.loads(d.get("payload_json") or "{}")
                except Exception:
                    d["payload"] = {}
                out.append(d)
            return out

    # ---- 相容舊版 config.json 欄位（normalized_ignored_groups / ignored_similar_pairs） ----
    def get_normalized_ignored_groups(self) -> List[Dict[str, Any]]:
        db_key = self._resolved()
        mem = get_memory_index()

        def _load() -> List[Dict[str, Any]]:
            rows = self.list_by_type("legacy_norm_ignored")
            return [r["payload"] for r in rows if isinstance(r.get("payload"), dict) and r["payload"].get("key")]

        return list(mem.get_data_slot(db_key, "dec:legacy_norm_ignored", _load))

    def replace_normalized_ignored_groups(self, items: Iterable[Any]) -> int:
        db_key = self._resolved()
        now = datetime.now().isoformat(timespec="seconds")
        clean: List[Dict[str, Any]] = []
        for x in (items or []):
            if isinstance(x, dict) and str(x.get("key") or "").strip():
                clean.append(dict(x))
            elif isinstance(x, str) and x.strip():
                clean.append({"key": x.strip().lower(), "label": x.strip()})
        with db_transaction(db_key) as conn:
            conn.execute("DELETE FROM decisions WHERE decision_type = 'legacy_norm_ignored'")
            for item in clean:
                dk = f"norm_ig:{str(item['key']).strip().lower()}"
                conn.execute(
                    """
                    INSERT OR REPLACE INTO decisions (decision_key, decision_type, title_hash, payload_json, decided_at)
                    VALUES (?, 'legacy_norm_ignored', '', ?, ?)
                    """,
                    (dk, json.dumps(item, ensure_ascii=False), now),
                )
        get_memory_index().invalidate_data_slot(db_key, "dec:legacy_norm_ignored")
        return len(clean)

    def get_ignored_similar_pairs(self) -> List[List[str]]:
        db_key = self._resolved()
        mem = get_memory_index()

        def _load() -> List[List[str]]:
            rows = self.list_by_type("series_distinct")
            out: List[List[str]] = []
            for r in rows:
                pair = (r.get("payload") or {}).get("pair")
                if isinstance(pair, list) and len(pair) == 2:
                    out.append([str(pair[0]), str(pair[1])])
            return out

        return list(mem.get_data_slot(db_key, "dec:series_distinct", _load))

    def replace_ignored_similar_pairs(self, pairs: Iterable[Any]) -> int:
        db_key = self._resolved()
        now = datetime.now().isoformat(timespec="seconds")
        clean: List[List[str]] = []
        for p in (pairs or []):
            if isinstance(p, (list, tuple)) and len(p) == 2:
                a, b = str(p[0] or "").strip(), str(p[1] or "").strip()
                if a and b:
                    clean.append([a, b])
        with db_transaction(db_key) as conn:
            conn.execute("DELETE FROM decisions WHERE decision_type = 'series_distinct'")
            for a, b in clean:
                s1, s2 = sorted((a.lower(), b.lower()))
                dk = f"pair:{s1}|{s2}"
                conn.execute(
                    """
                    INSERT OR REPLACE INTO decisions (decision_key, decision_type, title_hash, payload_json, decided_at)
                    VALUES (?, 'series_distinct', '', ?, ?)
                    """,
                    (dk, json.dumps({"pair": [a, b]}, ensure_ascii=False), now),
                )
        get_memory_index().invalidate_data_slot(db_key, "dec:series_distinct")
        return len(clean)
