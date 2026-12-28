"""創作人共通樞紐（persons / person_aliases）與簽名收藏（signatures / signature_signers）資料存取層。"""

from __future__ import annotations

import json
import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional

from core.db.connection import db_transaction, get_db_path
from core.db.migrations import ensure_db_migrated


class CollectionRepository:
    def __init__(self, db_path: Optional[str] = None):
        self._explicit_db_path = db_path

    def _resolved(self) -> str:
        p = str(get_db_path(self._explicit_db_path).resolve())
        ensure_db_migrated(p)
        return p

    def upsert_person(self, person: Dict[str, Any]) -> Dict[str, Any]:
        db_key = self._resolved()
        now = datetime.now().isoformat(timespec="seconds")
        pid = str(person.get("person_id") or "").strip() or f"per_{uuid.uuid4().hex[:10]}"
        name = str(person.get("display_name") or "").strip()
        roles = person.get("roles") if isinstance(person.get("roles"), list) else []
        links = person.get("links") if isinstance(person.get("links"), dict) else {}
        with db_transaction(db_key) as conn:
            conn.execute(
                """
                INSERT INTO persons (person_id, display_name, roles_json, affiliation, links_json, note, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(person_id) DO UPDATE SET
                    display_name = excluded.display_name,
                    roles_json = excluded.roles_json,
                    affiliation = excluded.affiliation,
                    links_json = excluded.links_json,
                    note = excluded.note,
                    updated_at = excluded.updated_at
                """,
                (
                    pid,
                    name,
                    json.dumps(roles, ensure_ascii=False),
                    str(person.get("affiliation") or ""),
                    json.dumps(links, ensure_ascii=False),
                    str(person.get("note") or ""),
                    now,
                ),
            )
        return {**person, "person_id": pid, "updated_at": now}

    def list_persons(self) -> List[Dict[str, Any]]:
        db_key = self._resolved()
        with db_transaction(db_key) as conn:
            rows = conn.execute("SELECT * FROM persons ORDER BY display_name COLLATE NOCASE").fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["roles"] = json.loads(d.pop("roles_json", "[]") or "[]")
                d["links"] = json.loads(d.pop("links_json", "{}") or "{}")
                out.append(d)
            return out

    def list_signatures(self, *, public_only: bool = False) -> List[Dict[str, Any]]:
        db_key = self._resolved()
        with db_transaction(db_key) as conn:
            if public_only:
                rows = conn.execute(
                    "SELECT * FROM signatures WHERE visibility = 'public' ORDER BY acquired_at DESC, updated_at DESC"
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM signatures ORDER BY acquired_at DESC, updated_at DESC"
                ).fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["media_keys"] = json.loads(d.pop("media_keys_json", "[]") or "[]")
                out.append(d)
            return out
