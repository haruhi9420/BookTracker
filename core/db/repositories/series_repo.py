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

    # ---- 相容舊版 config.json 欄位介面（v5.0.10 方案 B 已停用 series_aliases，恆回傳空字典） ----
    def get_aliases(self) -> Dict[str, str]:
        return {}

    def replace_aliases(self, aliases: Dict[str, str]) -> int:
        db_key = self._resolved()
        with db_transaction(db_key) as conn:
            conn.execute("UPDATE series_relations SET canonical_series_key = '' WHERE canonical_series_key != ''")
        get_memory_index().invalidate_data_slot(db_key, "series:aliases")
        return 0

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

    # ---- v4.15 / v5.1.12 作品群組（Franchise）API 介面 ----
    def upsert_group(self, group_name: str, note: str = "", group_id: str = "") -> Dict[str, Any]:
        db_key = self._resolved()
        gname = str(group_name or "").strip()
        gkey = gname.lower()
        req_gid = str(group_id or "").strip()
        now = datetime.now().isoformat(timespec="seconds")
        with db_transaction(db_key) as conn:
            old_name = ""
            if req_gid:
                ex = conn.execute("SELECT group_id, group_name FROM series_groups WHERE group_id = ?", (req_gid,)).fetchone()
                if ex:
                    gid = str(ex["group_id"])
                    old_name = str(ex["group_name"] or "")
                else:
                    gid = req_gid
            else:
                row = conn.execute("SELECT group_id, group_name FROM series_groups WHERE group_key = ?", (gkey,)).fetchone()
                gid = str(row["group_id"]) if row else f"grp_{uuid.uuid4().hex[:10]}"
                old_name = str(row["group_name"] or "") if row else ""
            conn.execute(
                """
                INSERT INTO series_groups (group_id, group_name, group_key, note, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(group_id) DO UPDATE SET
                    group_name = excluded.group_name,
                    group_key = excluded.group_key,
                    note = excluded.note,
                    updated_at = excluded.updated_at
                """,
                (gid, gname, gkey, str(note or ""), now),
            )
        return {"group_id": gid, "group_name": gname, "group_key": gkey, "note": note, "old_group_name": old_name}

    def get_group_with_members(self, group_id: str) -> Optional[Dict[str, Any]]:
        gid = str(group_id or "").strip()
        if not gid:
            return None
        db_key = self._resolved()
        with db_transaction(db_key) as conn:
            row = conn.execute("SELECT * FROM series_groups WHERE group_id = ?", (gid,)).fetchone()
            if not row:
                return None
            item = dict(row)
            rels = conn.execute(
                "SELECT * FROM series_relations WHERE group_id = ? ORDER BY sort_order ASC, series_name COLLATE NOCASE",
                (gid,),
            ).fetchall()
            item["members"] = [dict(r) for r in rels]
            return item

    def replace_group_members(self, group_id: str, members: List[Dict[str, Any]]) -> Dict[str, Any]:
        """以最新成員清單覆寫指定作品群組，並回傳已儲存成員與被移出之原成員系列名。"""
        gid = str(group_id or "").strip()
        if not gid:
            raise ValueError("group_id 不可為空")
        from core.rules.series import RELATION_TYPE_LABELS
        valid_rel = tuple(RELATION_TYPE_LABELS.keys())
        db_key = self._resolved()
        now = datetime.now().isoformat(timespec="seconds")
        keep_keys: set[str] = set()
        saved: List[Dict[str, Any]] = []
        removed_names: List[str] = []

        with db_transaction(db_key) as conn:
            prev_rows = conn.execute(
                "SELECT series_key, series_name FROM series_relations WHERE group_id = ?", (gid,)
            ).fetchall()
            prev_map = {str(r["series_key"]).lower(): str(r["series_name"]) for r in prev_rows}

            for idx, m in enumerate(members or []):
                sname = str(m.get("series_name") or "").strip()
                sk = sname.lower()
                if not sk or sk in keep_keys:
                    continue
                keep_keys.add(sk)
                rel = str(m.get("relation_type") or "main").strip().lower()
                if rel not in valid_rel:
                    rel = "other"
                s_order = int(m.get("sort_order") if m.get("sort_order") is not None else (0 if rel == "main" else idx + 1))
                conn.execute(
                    """
                    INSERT INTO series_relations (series_key, series_name, group_id, relation_type, sort_order, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT(series_key) DO UPDATE SET
                        series_name = excluded.series_name,
                        group_id = excluded.group_id,
                        relation_type = excluded.relation_type,
                        sort_order = excluded.sort_order,
                        updated_at = excluded.updated_at
                    """,
                    (sk, sname, gid, rel, s_order, now),
                )
                saved.append({
                    "series_key": sk,
                    "series_name": sname,
                    "group_id": gid,
                    "relation_type": rel,
                    "sort_order": s_order,
                })

            for old_sk, old_sn in prev_map.items():
                if old_sk not in keep_keys:
                    conn.execute(
                        "UPDATE series_relations SET group_id = '', relation_type = 'main', sort_order = 0, updated_at = ? WHERE series_key = ?",
                        (now, old_sk),
                    )
                    removed_names.append(old_sn)

        return {"saved": saved, "removed_series": removed_names}

    def list_groups(self) -> List[Dict[str, Any]]:
        db_key = self._resolved()
        with db_transaction(db_key) as conn:
            rows = conn.execute("SELECT * FROM series_groups ORDER BY group_name COLLATE NOCASE").fetchall()
            return [dict(r) for r in rows]

    def set_series_relation(
        self,
        series_name: str,
        *,
        group_id: str = "",
        relation_type: str = "main",
        sort_order: int = 0,
    ) -> Dict[str, Any]:
        sname = str(series_name or "").strip()
        sk = sname.lower()
        if not sk:
            raise ValueError("系列名稱不可為空")
        from core.rules.series import RELATION_TYPE_LABELS
        valid_rel = tuple(RELATION_TYPE_LABELS.keys())
        rel = str(relation_type or "main").strip().lower()
        if rel not in valid_rel:
            rel = "other"
        db_key = self._resolved()
        now = datetime.now().isoformat(timespec="seconds")
        with db_transaction(db_key) as conn:
            conn.execute(
                """
                INSERT INTO series_relations (series_key, series_name, group_id, relation_type, sort_order, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(series_key) DO UPDATE SET
                    series_name = excluded.series_name,
                    group_id = excluded.group_id,
                    relation_type = excluded.relation_type,
                    sort_order = excluded.sort_order,
                    updated_at = excluded.updated_at
                """,
                (sk, sname, str(group_id or ""), rel, int(sort_order or 0), now),
            )
        return {
            "series_key": sk,
            "series_name": sname,
            "group_id": str(group_id or ""),
            "relation_type": rel,
            "sort_order": int(sort_order or 0),
        }

    def list_relations(self, group_id: Optional[str] = None) -> List[Dict[str, Any]]:
        db_key = self._resolved()
        with db_transaction(db_key) as conn:
            if group_id is not None:
                rows = conn.execute(
                    "SELECT * FROM series_relations WHERE group_id = ? ORDER BY sort_order ASC, series_name COLLATE NOCASE",
                    (str(group_id),),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM series_relations ORDER BY group_id, sort_order ASC, series_name COLLATE NOCASE"
                ).fetchall()
            return [dict(r) for r in rows]

    def list_groups_with_members(self) -> List[Dict[str, Any]]:
        groups = self.list_groups()
        rels = self.list_relations()
        by_gid: Dict[str, List[Dict[str, Any]]] = {}
        for r in rels:
            gid = str(r.get("group_id") or "")
            if gid:
                by_gid.setdefault(gid, []).append(r)
        out: List[Dict[str, Any]] = []
        for g in groups:
            item = dict(g)
            item["members"] = by_gid.get(str(g["group_id"]), [])
            out.append(item)
        return out

    def delete_group(self, group_id: str) -> Dict[str, Any]:
        gid = str(group_id or "").strip()
        if not gid:
            return {"deleted": False, "group_name": "", "released_series": []}
        db_key = self._resolved()
        now = datetime.now().isoformat(timespec="seconds")
        with db_transaction(db_key) as conn:
            row = conn.execute("SELECT group_name FROM series_groups WHERE group_id = ?", (gid,)).fetchone()
            if not row:
                return {"deleted": False, "group_name": "", "released_series": []}
            gname = str(row["group_name"])
            rel_rows = conn.execute(
                "SELECT series_name FROM series_relations WHERE group_id = ?", (gid,)
            ).fetchall()
            released = [str(r["series_name"]) for r in rel_rows]
            conn.execute(
                "UPDATE series_relations SET group_id = '', relation_type = 'main', sort_order = 0, updated_at = ? WHERE group_id = ?",
                (now, gid),
            )
            conn.execute("DELETE FROM series_groups WHERE group_id = ?", (gid,))
        return {"deleted": True, "group_id": gid, "group_name": gname, "released_series": released}

    def get_non_main_series_keys(self) -> set[str]:
        """回傳已標記為外傳／短篇集／畫集等非本篇之系列鍵，供斷集警報排除不干擾本篇。"""
        db_key = self._resolved()
        with db_transaction(db_key) as conn:
            rows = conn.execute(
                "SELECT series_key FROM series_relations WHERE relation_type != 'main' AND relation_type != ''"
            ).fetchall()
            return {str(r["series_key"]).lower() for r in rows}
