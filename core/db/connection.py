"""SQLite WAL 連線管理、交易背景管理器與線上精簡快照工具。"""

from __future__ import annotations

import shutil
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator, Optional

from core.paths import get_app_root, get_data_dir

_DB_WRITE_LOCK = threading.RLock()


def get_db_path(explicit_path: Optional[str] = None) -> Path:
    """
    解析目前作用中的 SQLite 資料庫路徑：
    - 若明確指定路徑則直接使用；
    - 若測試環境僅 monkeypatch 了 core.config.get_config_path 至隔離暫存目錄，
      自動將資料庫隔離至該暫存目錄下的 data/booktracker.db，絕不誤寫正式資料！
    """
    if explicit_path:
        p = Path(explicit_path)
        p.parent.mkdir(parents=True, exist_ok=True)
        return p

    try:
        import core.paths as _paths_mod
        import core.config as _cfg_mod

        cfg_path = _cfg_mod.get_config_path()
        app_root = _paths_mod.get_app_root()
        data_dir = _paths_mod.get_data_dir()
        if cfg_path.parent.resolve() != app_root.resolve():
            iso_dir = cfg_path.parent / "data"
            iso_dir.mkdir(parents=True, exist_ok=True)
            return iso_dir / "booktracker.db"
        data_dir.mkdir(parents=True, exist_ok=True)
        return data_dir / "booktracker.db"
    except Exception:
        pass

    return get_data_dir() / "booktracker.db"


def get_db_connection(db_path: Optional[str] = None) -> sqlite3.Connection:
    path = get_db_path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=20.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA synchronous = NORMAL")
    conn.execute("PRAGMA busy_timeout = 20000")
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


@contextmanager
def db_transaction(db_path: Optional[str] = None) -> Iterator[sqlite3.Connection]:
    """線程安全的 ACID 交易背景管理器：成功自動 commit，例外自動 rollback。"""
    with _DB_WRITE_LOCK:
        conn = get_db_connection(db_path)
        try:
            yield conn
            conn.commit()
        except Exception:
            try:
                conn.rollback()
            except Exception:
                pass
            raise
        finally:
            conn.close()


def vacuum_snapshot_db(
    dest_path: Path,
    *,
    db_path: Optional[str] = None,
    exclude_ephemeral_kv: bool = True,
) -> Path:
    """
    產生一份乾淨一致且緊湊的 SQLite 備份檔（供本機每日快照與 Google Drive 備份使用）：
    - 使用 SQLite online backup API 安全拷貝（不鎖死寫入、自動合併 WAL）
    - 若 exclude_ephemeral_kv=True，移除可重抓之暫存鍵（latest_fetch、enrich_cache）並執行 VACUUM 瘦身。
    """
    dest = Path(dest_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        dest.unlink()

    src_conn = get_db_connection(db_path)
    dst_conn = sqlite3.connect(str(dest), timeout=20.0)
    try:
        src_conn.backup(dst_conn)
    finally:
        src_conn.close()

    try:
        if exclude_ephemeral_kv:
            cur = dst_conn.cursor()
            tables = {
                r[0]
                for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
            }
            if "kv_cache" in tables:
                cur.execute(
                    "DELETE FROM kv_cache WHERE key IN ('latest_fetch', 'ext_books_enrich_attempted')"
                )
            if "enrich_cache" in tables:
                cur.execute("DELETE FROM enrich_cache")
            dst_conn.commit()
            dst_conn.execute("VACUUM")
            dst_conn.commit()
    finally:
        dst_conn.close()

    return dest


def backup_db_file(db_path: Path, suffix: str) -> Optional[Path]:
    """在執行 Schema 升級前快速備份舊版資料庫檔案至統一備份區 data/backups/db/。"""
    if not db_path.exists():
        return None
    from core.paths import get_backups_dir

    bdir = get_backups_dir("db", data_dir=db_path.parent)
    dst = bdir / f"{db_path.name}.{suffix}.bak"
    shutil.copy2(db_path, dst)
    return dst
