"""本機 SQLite 資料庫：儲存最新抓取快取、忽略清單、網路補齊快取（斷點續傳）。"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from core.db.connection import get_db_path
from core.db.memory_index import get_memory_index
from core.db.migrations import ensure_db_migrated
from core.paths import get_data_dir


class LocalStorage:
    def __init__(self, db_path: Optional[str] = None):
        if db_path:
            self.db_path = str(get_db_path(db_path))
        else:
            d = get_data_dir()
            d.mkdir(parents=True, exist_ok=True)
            self.db_path = str(d / "booktracker.db")
        self._resolved_key = str(Path(self.db_path).resolve())
        self._init_db()

    def _conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=20.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout = 20000")
        return conn

    def _init_db(self) -> None:
        ensure_db_migrated(self.db_path)

    def set_kv(self, key: str, value: Any) -> None:
        now = datetime.now().isoformat(timespec="seconds")
        with self._conn() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO kv_cache (key, value_json, updated_at) VALUES (?, ?, ?)",
                (key, json.dumps(value, ensure_ascii=False), now),
            )
        if key == "sheet_state" and isinstance(value, dict):
            get_memory_index().set_sheet_state(self._resolved_key, value)

    def get_kv(self, key: str, default: Any = None) -> Any:
        if key == "sheet_state":
            def _load_ss() -> Dict[str, Any]:
                with self._conn() as conn:
                    row = conn.execute("SELECT value_json FROM kv_cache WHERE key = 'sheet_state'").fetchone()
                    if not row:
                        return {}
                    try:
                        val = json.loads(row["value_json"])
                        return val if isinstance(val, dict) else {}
                    except Exception:
                        return {}

            cached = get_memory_index().get_sheet_state(self._resolved_key, _load_ss)
            return cached if cached else default
        with self._conn() as conn:
            row = conn.execute("SELECT value_json FROM kv_cache WHERE key = ?", (key,)).fetchone()
            if not row:
                return default
            try:
                return json.loads(row["value_json"])
            except Exception:
                return default

    def get_dismissed_keys(self) -> Set[str]:
        with self._conn() as conn:
            rows = conn.execute("SELECT book_key FROM dismissed_books").fetchall()
            return {r["book_key"] for r in rows}

    def dismiss_books(self, items: List[Dict[str, str]]) -> int:
        now = datetime.now().isoformat(timespec="seconds")
        with self._conn() as conn:
            for it in items:
                bk = it.get("book_key")
                if bk:
                    conn.execute(
                        "INSERT OR REPLACE INTO dismissed_books (book_key, title, dismissed_at) VALUES (?, ?, ?)",
                        (bk, it.get("title", ""), now),
                    )
        return len(items)

    def clear_dismissed(self) -> None:
        with self._conn() as conn:
            conn.execute("DELETE FROM dismissed_books")

    def get_enrich_cache(self, book_key: str) -> Optional[Dict[str, Any]]:
        with self._conn() as conn:
            row = conn.execute(
                "SELECT metadata_json, found FROM enrich_cache WHERE book_key = ?",
                (book_key,),
            ).fetchone()
            if not row:
                return None
            return {"found": bool(row["found"]), "data": json.loads(row["metadata_json"])}

    def set_enrich_cache(self, book_key: str, data: Dict[str, Any], found: bool) -> None:
        now = datetime.now().isoformat(timespec="seconds")
        with self._conn() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO enrich_cache (book_key, metadata_json, found, updated_at) VALUES (?, ?, ?, ?)",
                (book_key, json.dumps(data, ensure_ascii=False), 1 if found else 0, now),
            )

    def record_scraper_health(
        self,
        store_id: str,
        store_name: str,
        status: str,
        count: int,
        elapsed_sec: float,
        warning: str = "",
    ) -> Dict[str, Any]:
        """記錄各書店模組最近 7 次抓取健康狀態，供儀表板與異常告警使用。"""
        health = self.get_kv("scraper_health", {}) or {}
        rec = health.get(store_id) or {"store_id": store_id, "store_name": store_name, "runs": []}
        rec["store_name"] = store_name
        runs = list(rec.get("runs") or [])
        runs.append({
            "ts": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "status": status,
            "count": int(count),
            "elapsed": round(float(elapsed_sec), 2),
            "warning": (warning or "")[:200],
        })
        rec["runs"] = runs[-7:]
        # 計算連續異常（error 或非預期 0 筆）
        consec_fail = 0
        for r in reversed(rec["runs"]):
            if r["status"] == "error" or (r["status"] != "disabled" and r["count"] == 0):
                consec_fail += 1
            else:
                break
        ok_cnt = sum(1 for r in rec["runs"] if r["status"] in ("ok", "warning") and r["count"] > 0)
        rec["consecutive_failures"] = consec_fail
        rec["success_rate"] = round(ok_cnt / len(rec["runs"]) * 100) if rec["runs"] else 100
        rec["avg_elapsed"] = round(sum(r["elapsed"] for r in rec["runs"]) / len(rec["runs"]), 2) if rec["runs"] else 0.0
        rec["last_run"] = rec["runs"][-1]
        health[store_id] = rec
        self.set_kv("scraper_health", health)
        return rec

    def get_scraper_health(self) -> Dict[str, Any]:
        return self.get_kv("scraper_health", {}) or {}
