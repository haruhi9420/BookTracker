"""同人社團資料表（doujin_circles）逐列 UPSERT 與高速查詢（取代原 config.json 293+ KB 整檔重寫）。"""

from __future__ import annotations

import json
import uuid
from datetime import datetime
from typing import Any, Dict, Iterable, List, Optional

from core.db.connection import db_transaction, get_db_path
from core.db.memory_index import get_memory_index
from core.db.migrations import ensure_db_migrated


def _norm_circle_key(name: str) -> str:
    import re
    import unicodedata

    s = unicodedata.normalize("NFKC", str(name or "")).lower().strip()
    return re.sub(r"[\s　\-－_~～!！?？:：()（）\[\]【】「」『』/／・.。、,，]+", "", s)


def _row_to_circle_dict(row: Any) -> Dict[str, Any]:
    try:
        authors = json.loads(row["authors_json"] or "[]")
        if not isinstance(authors, list):
            authors = []
    except Exception:
        authors = []
    return {
        "id": str(row["circle_id"] or ""),
        "circle_name": str(row["circle_name"] or ""),
        "authors": [str(a) for a in authors if str(a).strip()],
        "authors_locked": bool(row["authors_locked"]),
        "melon_circle_id": str(row["melon_circle_id"] or ""),
        "tora_circle_id": str(row["tora_circle_id"] or ""),
        "notify_new_releases": bool(row["notify_new_releases"]),
        "watch_signature": bool(row["watch_signature"]),
        "pixiv_url": str(row["pixiv_url"] or ""),
        "twitter_url": str(row["twitter_url"] or ""),
        "site_url": str(row["site_url"] or ""),
        "note": str(row["note"] or ""),
        "last_crawled_at": str(row["last_crawled_at"] or ""),
    }


class CirclesRepository:
    def __init__(self, db_path: Optional[str] = None):
        self._explicit_db_path = db_path

    def _resolved(self) -> str:
        p = str(get_db_path(self._explicit_db_path).resolve())
        ensure_db_migrated(p)
        return p

    def get_all(self) -> List[Dict[str, Any]]:
        db_key = self._resolved()
        mem = get_memory_index()

        def _load() -> List[Dict[str, Any]]:
            with db_transaction(db_key) as conn:
                rows = conn.execute(
                    "SELECT * FROM doujin_circles ORDER BY notify_new_releases DESC, circle_name COLLATE NOCASE ASC"
                ).fetchall()
                return [_row_to_circle_dict(r) for r in rows]

        return mem.get_circles(db_key, _load)

    def count(self) -> int:
        db_key = self._resolved()
        with db_transaction(db_key) as conn:
            row = conn.execute("SELECT COUNT(*) AS cnt FROM doujin_circles").fetchone()
            return int(row["cnt"] or 0) if row else 0

    def upsert_many(self, circles: Iterable[Dict[str, Any]]) -> int:
        """毫秒級逐列 UPSERT，不鎖定 config.json。"""
        items = [c for c in (circles or []) if isinstance(c, dict) and str(c.get("circle_name") or "").strip()]
        if not items:
            return 0
        db_key = self._resolved()
        now = datetime.now().isoformat(timespec="seconds")
        written = 0
        with db_transaction(db_key) as conn:
            for c in items:
                cname = str(c.get("circle_name") or "").strip()
                ckey = _norm_circle_key(cname)
                if not ckey:
                    continue
                cid = str(c.get("id") or c.get("circle_id") or "").strip()
                if not cid:
                    existing = conn.execute(
                        "SELECT circle_id FROM doujin_circles WHERE circle_key = ?", (ckey,)
                    ).fetchone()
                    cid = str(existing["circle_id"]) if existing else f"cir_{uuid.uuid4().hex[:10]}"
                authors = c.get("authors") if isinstance(c.get("authors"), list) else []
                # 若同 circle_key 已存在不同 circle_id，沿用原主鍵避免 UNIQUE 衝突
                dup_row = conn.execute(
                    "SELECT circle_id FROM doujin_circles WHERE circle_key = ?", (ckey,)
                ).fetchone()
                if dup_row and str(dup_row["circle_id"]) != cid:
                    cid = str(dup_row["circle_id"])
                conn.execute(
                    """
                    INSERT INTO doujin_circles (
                        circle_id, circle_name, circle_key, authors_json, authors_locked,
                        melon_circle_id, tora_circle_id, notify_new_releases, watch_signature,
                        pixiv_url, twitter_url, site_url, note, last_crawled_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(circle_id) DO UPDATE SET
                        circle_name = excluded.circle_name,
                        circle_key = excluded.circle_key,
                        authors_json = excluded.authors_json,
                        authors_locked = excluded.authors_locked,
                        melon_circle_id = excluded.melon_circle_id,
                        tora_circle_id = excluded.tora_circle_id,
                        notify_new_releases = excluded.notify_new_releases,
                        watch_signature = excluded.watch_signature,
                        pixiv_url = excluded.pixiv_url,
                        twitter_url = excluded.twitter_url,
                        site_url = excluded.site_url,
                        note = excluded.note,
                        last_crawled_at = excluded.last_crawled_at,
                        updated_at = excluded.updated_at
                    """,
                    (
                        cid,
                        cname,
                        ckey,
                        json.dumps([str(a) for a in authors if str(a).strip()], ensure_ascii=False),
                        1 if c.get("authors_locked") else 0,
                        str(c.get("melon_circle_id") or ""),
                        str(c.get("tora_circle_id") or ""),
                        1 if c.get("notify_new_releases") else 0,
                        1 if c.get("watch_signature", True) else 0,
                        str(c.get("pixiv_url") or ""),
                        str(c.get("twitter_url") or ""),
                        str(c.get("site_url") or ""),
                        str(c.get("note") or ""),
                        str(c.get("last_crawled_at") or ""),
                        now,
                    ),
                )
                written += 1
        get_memory_index().invalidate_circles(db_key)
        return written

    def replace_all(self, circles: Iterable[Dict[str, Any]]) -> int:
        """於單一 ACID 交易中以完整清單同步 doujin_circles（支援刪除、批次編輯與雲端同步）。"""
        db_key = self._resolved()
        now = datetime.now().isoformat(timespec="seconds")
        dedup_by_key: Dict[str, Dict[str, Any]] = {}
        for c in (circles or []):
            if not isinstance(c, dict):
                continue
            cname = str(c.get("circle_name") or "").strip()
            ckey = _norm_circle_key(cname)
            if not ckey:
                continue
            dedup_by_key[ckey] = c

        with db_transaction(db_key) as conn:
            conn.execute("DELETE FROM doujin_circles")
            seen_ids = set()
            for ckey, c in dedup_by_key.items():
                cid = str(c.get("id") or c.get("circle_id") or "").strip()
                if not cid or cid in seen_ids:
                    cid = f"cir_{uuid.uuid4().hex[:10]}"
                seen_ids.add(cid)
                authors = c.get("authors") if isinstance(c.get("authors"), list) else []
                conn.execute(
                    """
                    INSERT INTO doujin_circles (
                        circle_id, circle_name, circle_key, authors_json, authors_locked,
                        melon_circle_id, tora_circle_id, notify_new_releases, watch_signature,
                        pixiv_url, twitter_url, site_url, note, last_crawled_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        cid,
                        str(c.get("circle_name") or "").strip(),
                        ckey,
                        json.dumps([str(a) for a in authors if str(a).strip()], ensure_ascii=False),
                        1 if c.get("authors_locked") else 0,
                        str(c.get("melon_circle_id") or ""),
                        str(c.get("tora_circle_id") or ""),
                        1 if c.get("notify_new_releases") else 0,
                        1 if c.get("watch_signature", True) else 0,
                        str(c.get("pixiv_url") or ""),
                        str(c.get("twitter_url") or ""),
                        str(c.get("site_url") or ""),
                        str(c.get("note") or ""),
                        str(c.get("last_crawled_at") or ""),
                        now,
                    ),
                )
        get_memory_index().invalidate_circles(db_key)
        return len(dedup_by_key)

    def delete_one(self, circle_id: str = "", circle_name: str = "") -> int:
        db_key = self._resolved()
        ckey = _norm_circle_key(circle_name) if circle_name else ""
        with db_transaction(db_key) as conn:
            if circle_id:
                cur = conn.execute("DELETE FROM doujin_circles WHERE circle_id = ?", (circle_id,))
                deleted = cur.rowcount
            elif ckey:
                cur = conn.execute("DELETE FROM doujin_circles WHERE circle_key = ?", (ckey,))
                deleted = cur.rowcount
            else:
                deleted = 0
        if deleted:
            get_memory_index().invalidate_circles(db_key)
        return int(deleted or 0)
