"""常駐記憶體讀取索引快取（MemoryIndex）：解決多社團分頁高併發查詢時反覆反序列化大 JSON 造成的卡頓。"""

from __future__ import annotations

import threading
from typing import Any, Callable, Dict, List, Optional, Tuple


class MemoryIndex:
    """
    線程安全的記憶體快取層（依 db_path 隔離，確保多個測試與實例互不干擾）：
    - 快取 sheet_state 與預先建好的 doujin_sheet_index（版本號異動才重建，查詢 < 1 ms）
    - 快取 doujin_circles 清單與 O(1) 查找字典（by_key / by_melon / by_tora）
    - 快取 category_overrides / series / decisions（異動時立即失效）
    """

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._sheet_state_by_db: Dict[str, Tuple[int, Dict[str, Any]]] = {}
        self._sheet_derived_by_db: Dict[str, Dict[str, Tuple[int, Any]]] = {}
        self._doujin_idx_by_db: Dict[str, Tuple[int, Dict[str, Any]]] = {}
        self._circles_by_db: Dict[str, Tuple[int, List[Dict[str, Any]]]] = {}
        self._kv_bundle_by_db: Dict[str, Dict[str, Any]] = {}
        self._seq: int = 1

    def _next_seq(self) -> int:
        self._seq += 1
        return self._seq

    # ---- sheet_state & precomputed doujin sheet index ----
    def get_sheet_state(self, db_key: str, loader: Callable[[], Dict[str, Any]]) -> Dict[str, Any]:
        with self._lock:
            hit = self._sheet_state_by_db.get(db_key)
            if hit is not None:
                return hit[1]
        loaded = loader() or {}
        with self._lock:
            seq = self._next_seq()
            self._sheet_state_by_db[db_key] = (seq, loaded)
            self._sheet_derived_by_db.pop(db_key, None)
            self._doujin_idx_by_db.pop(db_key, None)
            return loaded

    def set_sheet_state(self, db_key: str, state: Dict[str, Any]) -> None:
        with self._lock:
            seq = self._next_seq()
            self._sheet_state_by_db[db_key] = (seq, state or {})
            self._sheet_derived_by_db.pop(db_key, None)
            self._doujin_idx_by_db.pop(db_key, None)

    def invalidate_sheet_state(self, db_key: Optional[str] = None) -> None:
        with self._lock:
            if db_key is None:
                self._sheet_state_by_db.clear()
                self._sheet_derived_by_db.clear()
                self._doujin_idx_by_db.clear()
            else:
                self._sheet_state_by_db.pop(db_key, None)
                self._sheet_derived_by_db.pop(db_key, None)
                self._doujin_idx_by_db.pop(db_key, None)

    def get_sheet_derived(
        self,
        db_key: str,
        slot: str,
        sheet_state: Dict[str, Any],
        builder: Callable[[], Any],
    ) -> Any:
        """依 sheet_state 版本序號自動失效的衍生索引快取（如 sheet_index / series_history_targets）。"""
        with self._lock:
            st_entry = self._sheet_state_by_db.get(db_key)
            cur_seq = st_entry[0] if st_entry is not None else -1
            db_bucket = self._sheet_derived_by_db.get(db_key)
            if db_bucket is not None and cur_seq > 0:
                hit = db_bucket.get(slot)
                if hit is not None and hit[0] == cur_seq:
                    return hit[1]
        built = builder()
        with self._lock:
            st_entry = self._sheet_state_by_db.get(db_key)
            if st_entry is None:
                cur_seq = self._next_seq()
                self._sheet_state_by_db[db_key] = (cur_seq, sheet_state or {})
            else:
                cur_seq = st_entry[0]
            self._sheet_derived_by_db.setdefault(db_key, {})[slot] = (cur_seq, built)
            return built

    def get_doujin_sheet_index(
        self,
        db_key: str,
        sheet_state: Dict[str, Any],
        builder: Callable[[Dict[str, Any]], Dict[str, Any]],
    ) -> Dict[str, Any]:
        with self._lock:
            st_entry = self._sheet_state_by_db.get(db_key)
            cur_seq = st_entry[0] if st_entry is not None else -1
            idx_entry = self._doujin_idx_by_db.get(db_key)
            if idx_entry is not None and cur_seq > 0 and idx_entry[0] == cur_seq:
                return idx_entry[1]
        built = builder(sheet_state)
        with self._lock:
            st_entry = self._sheet_state_by_db.get(db_key)
            if st_entry is None:
                cur_seq = self._next_seq()
                self._sheet_state_by_db[db_key] = (cur_seq, sheet_state)
            else:
                cur_seq = st_entry[0]
            self._doujin_idx_by_db[db_key] = (cur_seq, built)
            return built

    # ---- doujin_circles ----
    def get_circles(self, db_key: str, loader: Callable[[], List[Dict[str, Any]]]) -> List[Dict[str, Any]]:
        with self._lock:
            hit = self._circles_by_db.get(db_key)
            if hit is not None:
                return [dict(x) for x in hit[1]]
        loaded = loader()
        with self._lock:
            self._circles_by_db[db_key] = (self._next_seq(), list(loaded))
            return [dict(x) for x in loaded]

    def invalidate_circles(self, db_key: Optional[str] = None) -> None:
        with self._lock:
            if db_key is None:
                self._circles_by_db.clear()
            else:
                self._circles_by_db.pop(db_key, None)

    # ---- generic config-hydrated data cache ----
    def get_data_slot(self, db_key: str, slot: str, loader: Callable[[], Any]) -> Any:
        with self._lock:
            bucket = self._kv_bundle_by_db.get(db_key)
            if bucket is not None and slot in bucket:
                return bucket[slot]
        val = loader()
        with self._lock:
            self._kv_bundle_by_db.setdefault(db_key, {})[slot] = val
            return val

    def invalidate_data_slot(self, db_key: Optional[str] = None, slot: Optional[str] = None) -> None:
        with self._lock:
            if db_key is None:
                self._kv_bundle_by_db.clear()
            elif slot is None:
                self._kv_bundle_by_db.pop(db_key, None)
            else:
                bucket = self._kv_bundle_by_db.get(db_key)
                if bucket is not None:
                    bucket.pop(slot, None)

    def clear_all(self) -> None:
        with self._lock:
            self._sheet_state_by_db.clear()
            self._sheet_derived_by_db.clear()
            self._doujin_idx_by_db.clear()
            self._circles_by_db.clear()
            self._kv_bundle_by_db.clear()


_GLOBAL_MEMORY_INDEX = MemoryIndex()


def get_memory_index() -> MemoryIndex:
    return _GLOBAL_MEMORY_INDEX
