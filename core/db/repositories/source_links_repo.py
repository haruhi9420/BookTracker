"""來源指紋與墓碑防重表（source_links）：支援實體＋BOOK☆WALKER 雙版本合併與全入口防重複收錄。"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from core.db.connection import db_transaction, get_db_path
from core.db.migrations import ensure_db_migrated


class SourceLinksRepository:
    def __init__(self, db_path: Optional[str] = None):
        self._explicit_db_path = db_path

    def _resolved(self) -> str:
        p = str(get_db_path(self._explicit_db_path).resolve())
        ensure_db_migrated(p)
        return p

    def add_link(
        self,
        *,
        record_id: str,
        source_type: str,
        source_key: str,
        source_url: str = "",
        media_type: str = "",
        is_tombstone: bool = False,
        merged_from_record_id: str = "",
    ) -> None:
        rid = str(record_id or "").strip()
        stype = str(source_type or "").strip().lower()
        skey = str(source_key or "").strip()
        if not rid or not stype or not skey:
            return
        db_key = self._resolved()
        now = datetime.now().isoformat(timespec="seconds")
        with db_transaction(db_key) as conn:
            conn.execute(
                """
                INSERT INTO source_links (
                    record_id, source_type, source_key, source_url, media_type,
                    is_tombstone, merged_from_record_id, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(source_type, source_key) DO UPDATE SET
                    record_id = excluded.record_id,
                    source_url = CASE WHEN excluded.source_url != '' THEN excluded.source_url ELSE source_links.source_url END,
                    media_type = CASE WHEN excluded.media_type != '' THEN excluded.media_type ELSE source_links.media_type END,
                    is_tombstone = MAX(source_links.is_tombstone, excluded.is_tombstone),
                    merged_from_record_id = CASE WHEN excluded.merged_from_record_id != '' THEN excluded.merged_from_record_id ELSE source_links.merged_from_record_id END
                """,
                (rid, stype, skey, source_url, media_type, 1 if is_tombstone else 0, merged_from_record_id, now),
            )

    def find_by_source(self, source_type: str, source_key: str) -> Optional[Dict[str, Any]]:
        db_key = self._resolved()
        with db_transaction(db_key) as conn:
            row = conn.execute(
                "SELECT * FROM source_links WHERE source_type = ? AND source_key = ?",
                (str(source_type or "").lower(), str(source_key or "").strip()),
            ).fetchone()
            return dict(row) if row else None

    def list_for_record(self, record_id: str) -> List[Dict[str, Any]]:
        db_key = self._resolved()
        with db_transaction(db_key) as conn:
            rows = conn.execute(
                "SELECT * FROM source_links WHERE record_id = ? ORDER BY id ASC",
                (str(record_id or "").strip(),),
            ).fetchall()
            return [dict(r) for r in rows]

    def list_all(self) -> List[Dict[str, Any]]:
        db_key = self._resolved()
        with db_transaction(db_key) as conn:
            rows = conn.execute("SELECT * FROM source_links ORDER BY id ASC").fetchall()
            return [dict(r) for r in rows]

    def add_links_for_book(
        self,
        record_id: str,
        book: Dict[str, Any],
        *,
        is_tombstone: bool = False,
        merged_from_record_id: str = "",
    ) -> int:
        """抽取單本書籍之所有來源指紋（ISBN、BW ID、哈密瓜／虎之穴 ID、URL、book_key）寫入 source_links。"""
        from core.rules.identity import extract_source_fingerprints

        fps = extract_source_fingerprints(book)
        url = str(book.get("連結") or book.get("url") or "").strip()
        media = str(book.get("載體類型") or book.get("media_type") or "").strip()
        count = 0
        for stype, skey in fps:
            self.add_link(
                record_id=record_id,
                source_type=stype,
                source_key=skey,
                source_url=url,
                media_type=media,
                is_tombstone=is_tombstone,
                merged_from_record_id=merged_from_record_id,
            )
            count += 1
        return count

    def find_any_match(self, fingerprints: List[tuple[str, str]]) -> Optional[Dict[str, Any]]:
        """批次檢查來源指紋是否已存在於 source_links（包含已合併刪除的 Tombstone 墓碑指紋）。"""
        if not fingerprints:
            return None
        db_key = self._resolved()
        with db_transaction(db_key) as conn:
            for stype, skey in fingerprints:
                st = str(stype or "").strip().lower()
                sk = str(skey or "").strip()
                if not st or not sk:
                    continue
                row = conn.execute(
                    "SELECT * FROM source_links WHERE source_type = ? AND source_key = ?",
                    (st, sk),
                ).fetchone()
                if row:
                    return dict(row)
        return None

    def find_match_for_book(self, book: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        from core.rules.identity import extract_source_fingerprints

        return self.find_any_match(extract_source_fingerprints(book))

    def delete_by_merged_from(self, merged_from_record_id: str) -> int:
        mid = str(merged_from_record_id or "").strip()
        if not mid:
            return 0
        db_key = self._resolved()
        with db_transaction(db_key) as conn:
            cur = conn.execute("DELETE FROM source_links WHERE merged_from_record_id = ?", (mid,))
            return int(cur.rowcount or 0)

    def count_stats(self) -> Dict[str, int]:
        db_key = self._resolved()
        with db_transaction(db_key) as conn:
            tot = int(conn.execute("SELECT COUNT(*) FROM source_links").fetchone()[0])
            tomb = int(conn.execute("SELECT COUNT(*) FROM source_links WHERE is_tombstone = 1").fetchone()[0])
            return {"total_links": tot, "tombstone_count": tomb}
