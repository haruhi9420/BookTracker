"""作品群組（series_groups）與系列關係／別名／狀態表（series_relations）。"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Dict, Iterable, List, Optional

from core.db.connection import db_transaction, get_db_path
from core.db.memory_index import get_memory_index
from core.db.migrations import ensure_db_migrated


class SeriesRepository:
    def __init__(self, db_path: Optional[str] = None):
        self._explicit_db_path = db_path

    def _resolved(self) -> str:
        p = str(get_db_path(self._explicit_db_path).resolve())
        ensure_db_migrated(p)
        return p

    # ---- 相容舊版 config.json 欄位介面（series_aliases / series_statuses / reviewed_series） ----
    def get_aliases(self) -> Dict[str, str]:
        db_key = self._resolved()
        mem = get_memory_index()

        def _load() -> Dict[str, str]:
            with db_transaction(db_key) as conn:
                rows = conn.execute(
                    "SELECT series_name, canonical_series_key FROM series_relations WHERE canonical_series_key != ''"
                ).fetchall()
                return {str(r["series_name"]): str(r["canonical_series_key"]) for r in rows}

        return dict(mem.get_data_slot(db_key, "series:aliases", _load))

    def replace_aliases(self, aliases: Dict[str, str]) -> int:
        db_key = self._resolved()
        now = datetime.now().isoformat(timespec="seconds")
        clean = {
            str(k).strip(): str(v).strip()
            for k, v in (aliases or {}).items()
            if str(k).strip() and str(v).strip()
        }
        with db_transaction(db_key) as conn:
            conn.execute("UPDATE series_relations SET canonical_series_key = '' WHERE canonical_series_key != ''")
            for alias_name, canon_name in clean.items():
                sk = alias_name.lower()
                conn.execute(
                    """
                    INSERT INTO series_relations (series_key, series_name, canonical_series_key, updated_at)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(series_key) DO UPDATE SET
                        series_name = excluded.series_name,
                        canonical_series_key = excluded.canonical_series_key,
                        updated_at = excluded.updated_at
                    """,
                    (sk, alias_name, canon_name, now),
                )
        get_memory_index().invalidate_data_slot(db_key, "series:aliases")
        return len(clean)

    def get_statuses(self) -> Dict[str, str]:
        db_key = self._resolved()
        mem = get_memory_index()

        def _load() -> Dict[str, str]:
            with db_transaction(db_key) as conn:
                rows = conn.execute(
                    "SELECT series_name, tracking_status FROM series_relations WHERE tracking_status != ''"
                ).fetchall()
                return {str(r["series_name"]): str(r["tracking_status"]) for r in rows}

        return dict(mem.get_data_slot(db_key, "series:statuses", _load))

    def replace_statuses(self, statuses: Dict[str, str]) -> int:
        db_key = self._resolved()
        now = datetime.now().isoformat(timespec="seconds")
        clean = {
            str(k).strip(): str(v).strip()
            for k, v in (statuses or {}).items()
            if str(k).strip() and str(v).strip()
        }
        with db_transaction(db_key) as conn:
            conn.execute("UPDATE series_relations SET tracking_status = '' WHERE tracking_status != ''")
            for sname, st_val in clean.items():
                sk = sname.lower()
                conn.execute(
                    """
                    INSERT INTO series_relations (series_key, series_name, tracking_status, updated_at)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(series_key) DO UPDATE SET
                        series_name = excluded.series_name,
                        tracking_status = excluded.tracking_status,
                        updated_at = excluded.updated_at
                    """,
                    (sk, sname, st_val, now),
                )
        get_memory_index().invalidate_data_slot(db_key, "series:statuses")
        return len(clean)

    def get_reviewed_series(self) -> List[str]:
        db_key = self._resolved()
        mem = get_memory_index()

        def _load() -> List[str]:
            with db_transaction(db_key) as conn:
                rows = conn.execute(
                    "SELECT series_name FROM series_relations WHERE reviewed = 1 ORDER BY series_name"
                ).fetchall()
                return [str(r["series_name"]) for r in rows]

        return list(mem.get_data_slot(db_key, "series:reviewed", _load))

    def replace_reviewed_series(self, reviewed: Iterable[str]) -> int:
        db_key = self._resolved()
        now = datetime.now().isoformat(timespec="seconds")
        clean = list(dict.fromkeys(str(x).strip() for x in (reviewed or []) if str(x).strip()))
        with db_transaction(db_key) as conn:
            conn.execute("UPDATE series_relations SET reviewed = 0 WHERE reviewed = 1")
            for sname in clean:
                sk = sname.lower()
                conn.execute(
                    """
                    INSERT INTO series_relations (series_key, series_name, reviewed, updated_at)
                    VALUES (?, ?, 1, ?)
                    ON CONFLICT(series_key) DO UPDATE SET
                        series_name = excluded.series_name,
                        reviewed = 1,
                        updated_at = excluded.updated_at
                    """,
                    (sk, sname, now),
                )
        get_memory_index().invalidate_data_slot(db_key, "series:reviewed")
        return len(clean)

    # ---- v4.15 作品群組（Franchise）API 介面 ----
    def upsert_group(self, group_name: str, note: str = "") -> Dict[str, Any]:
        db_key = self._resolved()
        gname = str(group_name or "").strip()
        gkey = gname.lower()
        now = datetime.now().isoformat(timespec="seconds")
        with db_transaction(db_key) as conn:
            row = conn.execute("SELECT group_id FROM series_groups WHERE group_key = ?", (gkey,)).fetchone()
            gid = str(row["group_id"]) if row else f"grp_{uuid.uuid4().hex[:10]}"
            conn.execute(
                """
                INSERT INTO series_groups (group_id, group_name, group_key, note, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(group_id) DO UPDATE SET
                    group_name = excluded.group_name,
                    note = excluded.note,
                    updated_at = excluded.updated_at
                """,
                (gid, gname, gkey, str(note or ""), now),
            )
        return {"group_id": gid, "group_name": gname, "group_key": gkey, "note": note}

    def list_groups(self) -> List[Dict[str, Any]]:
        db_key = self._resolved()
        with db_transaction(db_key) as conn:
            rows = conn.execute("SELECT * FROM series_groups ORDER BY group_name COLLATE NOCASE").fetchall()
            return [dict(r) for r in rows]
