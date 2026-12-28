"""單書分類、系列分類、系列封面與系列分流覆寫資料表（category_overrides）。"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any, Dict, Optional

from core.db.connection import db_transaction, get_db_path
from core.db.memory_index import get_memory_index
from core.db.migrations import ensure_db_migrated

SCOPE_MAP = {
    "book_category_overrides": "book_cat",
    "series_category_overrides": "series_cat",
    "series_cover_overrides": "series_cover",
    "series_target_overrides": "series_target",
}


class OverridesRepository:
    def __init__(self, db_path: Optional[str] = None):
        self._explicit_db_path = db_path

    def _resolved(self) -> str:
        p = str(get_db_path(self._explicit_db_path).resolve())
        ensure_db_migrated(p)
        return p

    def get_scope_dict(self, scope: str) -> Dict[str, Any]:
        db_key = self._resolved()
        mem = get_memory_index()

        def _load() -> Dict[str, Any]:
            with db_transaction(db_key) as conn:
                rows = conn.execute(
                    "SELECT target_key, value FROM category_overrides WHERE scope = ?",
                    (scope,),
                ).fetchall()
                out: Dict[str, Any] = {}
                for r in rows:
                    k = str(r["target_key"])
                    raw_v = str(r["value"] or "")
                    if scope == "series_cover" and raw_v.startswith("{"):
                        try:
                            out[k] = json.loads(raw_v)
                            continue
                        except Exception:
                            pass
                    out[k] = raw_v
                return out

        return dict(mem.get_data_slot(db_key, f"ov:{scope}", _load))

    def replace_scope_dict(self, scope: str, mapping: Dict[str, Any]) -> int:
        db_key = self._resolved()
        now = datetime.now().isoformat(timespec="seconds")
        clean: Dict[str, str] = {}
        for k, v in (mapping or {}).items():
            ks = str(k).strip()
            if not ks:
                continue
            if isinstance(v, dict):
                clean[ks] = json.dumps(v, ensure_ascii=False)
            else:
                vs = str(v or "").strip()
                if vs:
                    clean[ks] = vs
        with db_transaction(db_key) as conn:
            conn.execute("DELETE FROM category_overrides WHERE scope = ?", (scope,))
            for k, v in clean.items():
                conn.execute(
                    "INSERT INTO category_overrides (scope, target_key, value, updated_at) VALUES (?, ?, ?, ?)",
                    (scope, k, v, now),
                )
        get_memory_index().invalidate_data_slot(db_key, f"ov:{scope}")
        return len(clean)

    def count_all(self) -> int:
        db_key = self._resolved()
        with db_transaction(db_key) as conn:
            row = conn.execute("SELECT COUNT(*) AS cnt FROM category_overrides").fetchone()
            return int(row["cnt"] or 0) if row else 0
