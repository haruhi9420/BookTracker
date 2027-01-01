"""SQLite Schema 版本控管與自動無痛遷移引擎（升級前先自動備份舊 DB）。"""

from __future__ import annotations

import threading
from datetime import datetime
from pathlib import Path
from typing import Optional, Set

from core.db.connection import backup_db_file, db_transaction, get_db_path

CURRENT_SCHEMA_VERSION = 4

_MIGRATED_PATHS: Set[str] = set()
_MIGRATION_LOCK = threading.Lock()


_V1_DDL = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    version INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    applied_at TEXT NOT NULL,
    backup_path TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS kv_cache (
    key TEXT PRIMARY KEY,
    value_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS dismissed_books (
    book_key TEXT PRIMARY KEY,
    title TEXT,
    dismissed_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS enrich_cache (
    book_key TEXT PRIMARY KEY,
    metadata_json TEXT NOT NULL,
    found INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS doujin_circles (
    circle_id TEXT PRIMARY KEY,
    circle_name TEXT NOT NULL,
    circle_key TEXT UNIQUE NOT NULL,
    authors_json TEXT NOT NULL DEFAULT '[]',
    authors_locked INTEGER NOT NULL DEFAULT 0,
    melon_circle_id TEXT DEFAULT '',
    tora_circle_id TEXT DEFAULT '',
    notify_new_releases INTEGER NOT NULL DEFAULT 0,
    watch_signature INTEGER NOT NULL DEFAULT 1,
    pixiv_url TEXT DEFAULT '',
    twitter_url TEXT DEFAULT '',
    site_url TEXT DEFAULT '',
    note TEXT DEFAULT '',
    last_crawled_at TEXT DEFAULT '',
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_doujin_circles_key ON doujin_circles(circle_key);
CREATE INDEX IF NOT EXISTS idx_doujin_circles_melon ON doujin_circles(melon_circle_id);
CREATE INDEX IF NOT EXISTS idx_doujin_circles_tora ON doujin_circles(tora_circle_id);

CREATE TABLE IF NOT EXISTS category_overrides (
    scope TEXT NOT NULL,
    target_key TEXT NOT NULL,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (scope, target_key)
);

CREATE TABLE IF NOT EXISTS series_groups (
    group_id TEXT PRIMARY KEY,
    group_name TEXT UNIQUE NOT NULL,
    group_key TEXT UNIQUE NOT NULL,
    note TEXT DEFAULT '',
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS series_relations (
    series_key TEXT PRIMARY KEY,
    series_name TEXT NOT NULL,
    group_id TEXT DEFAULT '',
    relation_type TEXT NOT NULL DEFAULT 'main',
    sort_order INTEGER NOT NULL DEFAULT 0,
    canonical_series_key TEXT DEFAULT '',
    tracking_status TEXT DEFAULT '',
    reviewed INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_series_relations_group ON series_relations(group_id);
CREATE INDEX IF NOT EXISTS idx_series_relations_canon ON series_relations(canonical_series_key);

CREATE TABLE IF NOT EXISTS source_links (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    record_id TEXT NOT NULL,
    source_type TEXT NOT NULL,
    source_key TEXT NOT NULL,
    source_url TEXT DEFAULT '',
    media_type TEXT DEFAULT '',
    is_tombstone INTEGER NOT NULL DEFAULT 0,
    merged_from_record_id TEXT DEFAULT '',
    created_at TEXT NOT NULL,
    UNIQUE (source_type, source_key)
);
CREATE INDEX IF NOT EXISTS idx_source_links_record ON source_links(record_id);

CREATE TABLE IF NOT EXISTS decisions (
    decision_key TEXT PRIMARY KEY,
    decision_type TEXT NOT NULL,
    title_hash TEXT DEFAULT '',
    payload_json TEXT DEFAULT '{}',
    decided_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_decisions_type ON decisions(decision_type);

CREATE TABLE IF NOT EXISTS persons (
    person_id TEXT PRIMARY KEY,
    display_name TEXT NOT NULL,
    roles_json TEXT NOT NULL DEFAULT '[]',
    affiliation TEXT DEFAULT '',
    links_json TEXT DEFAULT '{}',
    note TEXT DEFAULT '',
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS person_aliases (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    person_id TEXT NOT NULL,
    alias_name TEXT NOT NULL,
    alias_key TEXT NOT NULL,
    alias_kind TEXT DEFAULT 'pen_name',
    FOREIGN KEY (person_id) REFERENCES persons(person_id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_person_aliases_key ON person_aliases(alias_key);
CREATE INDEX IF NOT EXISTS idx_person_aliases_pid ON person_aliases(person_id);

CREATE TABLE IF NOT EXISTS signatures (
    signature_id TEXT PRIMARY KEY,
    visibility TEXT NOT NULL DEFAULT 'public',
    item_title TEXT NOT NULL,
    item_type TEXT NOT NULL DEFAULT '書籍',
    linked_record_id TEXT DEFAULT '',
    sign_style TEXT DEFAULT '親筆簽名',
    has_dedication INTEGER DEFAULT 0,
    dedication_text TEXT DEFAULT '',
    acquire_method TEXT DEFAULT '',
    event_name TEXT DEFAULT '',
    acquired_at TEXT DEFAULT '',
    location TEXT DEFAULT '',
    condition TEXT DEFAULT '',
    proof_note TEXT DEFAULT '',
    media_keys_json TEXT DEFAULT '[]',
    purchase_price INTEGER DEFAULT 0,
    estimated_value INTEGER DEFAULT 0,
    note TEXT DEFAULT '',
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_signatures_vis ON signatures(visibility);
CREATE INDEX IF NOT EXISTS idx_signatures_rec ON signatures(linked_record_id);

CREATE TABLE IF NOT EXISTS signature_signers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    signature_id TEXT NOT NULL,
    person_id TEXT DEFAULT '',
    signer_name TEXT NOT NULL,
    role_at_event TEXT DEFAULT '',
    FOREIGN KEY (signature_id) REFERENCES signatures(signature_id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_sig_signers_sid ON signature_signers(signature_id);
CREATE INDEX IF NOT EXISTS idx_sig_signers_pid ON signature_signers(person_id);

CREATE TABLE IF NOT EXISTS cloud_write_queue (
    op_id TEXT PRIMARY KEY,
    priority INTEGER NOT NULL DEFAULT 2,
    channel TEXT NOT NULL,
    coalesce_key TEXT DEFAULT '',
    payload_json TEXT NOT NULL,
    status TEXT DEFAULT 'pending',
    retry_count INTEGER DEFAULT 0,
    trace_id TEXT DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_cwq_status_prio ON cloud_write_queue(status, priority, created_at);
CREATE INDEX IF NOT EXISTS idx_cwq_coalesce ON cloud_write_queue(channel, coalesce_key);

CREATE TABLE IF NOT EXISTS undo_snapshots (
    undo_id TEXT PRIMARY KEY,
    op_type TEXT NOT NULL,
    label TEXT NOT NULL,
    summary TEXT DEFAULT '',
    payload_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_undo_created ON undo_snapshots(created_at);
"""

_V2_DDL = """
CREATE TABLE IF NOT EXISTS person_external_ids (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    person_id TEXT NOT NULL,
    platform TEXT NOT NULL,
    external_id TEXT NOT NULL,
    profile_url TEXT DEFAULT '',
    display_label TEXT DEFAULT '',
    updated_at TEXT NOT NULL,
    UNIQUE(platform, external_id),
    FOREIGN KEY (person_id) REFERENCES persons(person_id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_person_ext_pid ON person_external_ids(person_id);
CREATE INDEX IF NOT EXISTS idx_person_ext_plat ON person_external_ids(platform, external_id);
"""


def get_schema_version(db_path: Optional[str] = None) -> int:
    with db_transaction(db_path) as conn:
        exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='schema_migrations'"
        ).fetchone()
        if not exists:
            return 0
        row = conn.execute("SELECT MAX(version) AS v FROM schema_migrations").fetchone()
        return int(row["v"] or 0) if row else 0


def _ensure_column(conn, table: str, column: str, col_ddl: str) -> None:
    cols = {str(r[1]) for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    if column not in cols:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {col_ddl}")


def ensure_db_migrated(db_path: Optional[str] = None, force: bool = False) -> int:
    """確保資料庫已升級至 CURRENT_SCHEMA_VERSION；升級前自動備份舊資料庫檔案至 data/backups/db/。"""
    resolved = str(get_db_path(db_path).resolve())
    with _MIGRATION_LOCK:
        if not force and resolved in _MIGRATED_PATHS and Path(resolved).exists():
            return CURRENT_SCHEMA_VERSION

        path_obj = Path(resolved)
        cur_ver = get_schema_version(resolved) if path_obj.exists() else 0
        if cur_ver < CURRENT_SCHEMA_VERSION:
            bak_path = ""
            if path_obj.exists() and path_obj.stat().st_size > 0 and cur_ver > 0:
                bak = backup_db_file(path_obj, f"pre_v{CURRENT_SCHEMA_VERSION}")
                bak_path = str(bak) if bak else ""
            with db_transaction(resolved) as conn:
                conn.executescript(_V1_DDL)
                now = datetime.now().isoformat(timespec="seconds")
                if cur_ver < 1:
                    conn.execute(
                        "INSERT OR REPLACE INTO schema_migrations (version, name, applied_at, backup_path) VALUES (?, ?, ?, ?)",
                        (1, "v414_init_normalized_tables", now, bak_path),
                    )
                if cur_ver < 2:
                    conn.executescript(_V2_DDL)
                    conn.execute(
                        "INSERT OR REPLACE INTO schema_migrations (version, name, applied_at, backup_path) VALUES (?, ?, ?, ?)",
                        (2, "v502_add_person_external_ids", now, bak_path),
                    )
                if cur_ver < 3:
                    # v5.0.10 方案 B：徹底停用歷史系列別名遮罩（canonical_series_key / series_merge），
                    # 不影響任何書籍主檔、22+ 作品群組（series_groups）、追更狀態與創作者別名（person_aliases）。
                    conn.execute("UPDATE series_relations SET canonical_series_key = '' WHERE canonical_series_key != ''")
                    conn.execute("DELETE FROM decisions WHERE decision_type = 'series_merge'")
                    conn.execute(
                        "INSERT OR REPLACE INTO schema_migrations (version, name, applied_at, backup_path) VALUES (?, ?, ?, ?)",
                        (3, "v510_retire_series_aliases", now, bak_path),
                    )
                if cur_ver < 4:
                    # v5.1.12：創作者海報圖卡（最愛＋分群＋獨立多平台贊助中＋頭像／橫幅）與統一回滾中心擴欄
                    _ensure_column(conn, "persons", "is_favorite", "INTEGER NOT NULL DEFAULT 0")
                    _ensure_column(conn, "persons", "favorite_group", "TEXT DEFAULT ''")
                    _ensure_column(conn, "persons", "is_supporting", "INTEGER NOT NULL DEFAULT 0")
                    _ensure_column(conn, "persons", "support_platforms_json", "TEXT NOT NULL DEFAULT '[]'")
                    _ensure_column(conn, "persons", "avatar_media", "TEXT DEFAULT ''")
                    _ensure_column(conn, "persons", "banner_media", "TEXT DEFAULT ''")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_persons_fav ON persons(is_favorite)")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_persons_sup ON persons(is_supporting)")

                    _ensure_column(conn, "undo_snapshots", "module", "TEXT NOT NULL DEFAULT 'BOOKS'")
                    _ensure_column(conn, "undo_snapshots", "trace_id", "TEXT DEFAULT ''")
                    _ensure_column(conn, "undo_snapshots", "restored", "INTEGER NOT NULL DEFAULT 0")
                    _ensure_column(conn, "undo_snapshots", "restored_at", "TEXT DEFAULT ''")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_undo_module ON undo_snapshots(module, created_at)")

                    conn.execute(
                        "INSERT OR REPLACE INTO schema_migrations (version, name, applied_at, backup_path) VALUES (?, ?, ?, ?)",
                        (4, "v5112_creator_cards_and_unified_rollback", now, bak_path),
                    )
        _MIGRATED_PATHS.add(resolved)
        return CURRENT_SCHEMA_VERSION


def reset_migration_cache() -> None:
    """測試用：清除已遷移路徑快取。"""
    with _MIGRATION_LOCK:
        _MIGRATED_PATHS.clear()
