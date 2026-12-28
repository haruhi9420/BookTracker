"""BookTracker 正規化 SQLite 資料庫層（WAL 模式、schema_version 自動遷移、記憶體讀取索引）。"""

from core.db.connection import db_transaction, get_db_connection, get_db_path, vacuum_snapshot_db
from core.db.memory_index import MemoryIndex, get_memory_index
from core.db.migrations import CURRENT_SCHEMA_VERSION, ensure_db_migrated

__all__ = [
    "CURRENT_SCHEMA_VERSION",
    "MemoryIndex",
    "db_transaction",
    "ensure_db_migrated",
    "get_db_connection",
    "get_db_path",
    "get_memory_index",
    "vacuum_snapshot_db",
]
