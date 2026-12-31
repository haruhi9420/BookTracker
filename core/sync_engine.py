"""
BookTracker v4.0.0 Local-First 雙向同步引擎（5 道同步防線）：
1. 不可變系統ID (`record_id`) 主鍵鎖定。
2. 主表為唯一真理 + 版本戳對帳。
3. 欄位級 Patch 合併（電腦與手機改不同欄位互不蓋寫）。
4. `op_id` 冪等防重 + 雲端 `LockService` 文件鎖。
5. GAS `>= 4.0.0` 版本閘門 + 異常消失列偵測與一鍵補回。
"""

from __future__ import annotations

import re
import threading
import time
import uuid
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional, Tuple

from core.db.repositories.sync_queue_repo import SyncQueueRepository
from core.gas_client import GasClient, GasClientError
from core.storage import LocalStorage

MIN_SYNC_GAS_VERSION = (4, 0, 0)
CIRCUIT_BREAKER_THRESHOLD = 3


def parse_version_tuple(ver_str: str) -> Tuple[int, int, int]:
    nums = [int(x) for x in re.findall(r"\d+", str(ver_str or ""))[:3]]
    while len(nums) < 3:
        nums.append(0)
    return (nums[0], nums[1], nums[2])


def is_gas_v4_compatible(ver_str: str) -> bool:
    return parse_version_tuple(ver_str) >= MIN_SYNC_GAS_VERSION


def is_gas_version_exact_match(cloud_ver: str, expected_ver: str) -> bool:
    """v4.3.2（方案 A 嚴格一致）：雲端 GAS 版號必須與主程式版本完全一致，否則全面鎖定試算表改動。"""
    c = str(cloud_ver or "").strip()
    e = str(expected_ver or "").strip()
    if not c or not e:
        return False
    return parse_version_tuple(c) == parse_version_tuple(e)


def detect_unexpected_missing_rows(
    prev_state: Dict[str, Any],
    cloud_state: Dict[str, Any],
    cloud_changes: Optional[List[Dict[str, Any]]] = None,
    local_deleted_ids: Optional[set] = None,
) -> List[Dict[str, Any]]:
    """
    偵測「無變更日誌卻憑空消失」的雲端書籍列（例如在 Google Sheets 被手滑刪列）：
    - 僅比對有 `系統ID` 或 `辨識鍵` 的標準三表（purchased / wishlist / ebook_wishlist）。
    - 若某列在 prev_state 存在、在 cloud_state 消失，且在 cloud_changes 中沒有對應的
      delete / transfer / move / revert 紀錄，也沒有在 local_deleted_ids 中，則回報為異常消失列！
    """
    if not prev_state or not cloud_state:
        return []

    def _row_sig(r: Dict[str, Any]) -> Tuple[str, str]:
        rid = str(r.get("系統ID") or r.get("record_id") or "").strip()
        bk = str(r.get("辨識鍵") or r.get("book_key") or r.get("書名") or "").strip()
        return rid, bk

    # 收集雲端所有分頁目前仍存活的 ID 與辨識鍵（跨分頁轉移／搬移不算消失！）
    alive_ids = set()
    alive_keys = set()
    for field in ("purchased", "wishlist", "ebook_wishlist"):
        for r in (cloud_state.get(field) or []):
            rid, bk = _row_sig(r)
            if rid:
                alive_ids.add(rid)
            if bk:
                alive_keys.add(bk)

    # 收集變更日誌中已合法刪除／移轉的紀錄
    logged_gone_ids = set(local_deleted_ids or set())
    logged_gone_titles = set()
    for ch in (cloud_changes or []):
        act = str(ch.get("action") or "").lower()
        if act in ("delete", "transfer", "move", "revert"):
            cid = str(ch.get("record_id") or "").strip()
            ct = str(ch.get("title") or "").strip()
            if cid:
                logged_gone_ids.add(cid)
            if ct:
                logged_gone_titles.add(ct)

    sheet_pairs = (
        ("purchased", "purchased", "已購買清單(新)"),
        ("physical", "wishlist", "待購買清單"),
        ("ebook", "ebook_wishlist", "電子書待購買清單"),
    )
    missing: List[Dict[str, Any]] = []
    for stype, field, label in sheet_pairs:
        for r in (prev_state.get(field) or []):
            title = str(r.get("書名") or "").strip()
            if not title:
                continue
            rid, bk = _row_sig(r)
            if rid and rid in alive_ids:
                continue
            if (not rid) and bk and bk in alive_keys:
                continue
            if rid and rid in logged_gone_ids:
                continue
            if bk and bk in logged_gone_ids:
                continue
            if title in logged_gone_titles:
                continue
            missing.append({
                "sheet_type": stype,
                "sheet_label": label,
                "record_id": rid,
                "book_key": bk,
                "title": title,
                "row": dict(r),
            })
    return missing


ALL_HIDDEN_CLOUD_TABLES = (
    "signatures_public",
    "signatures_private",
    "persons",
    "person_external_ids",
    "decisions",
    "series_relations",
    "source_links",
    "category_overrides",
)


def build_hidden_table_rows(table_name: str) -> List[Dict[str, Any]]:
    """
    v5.0.14：全系統 8 張雲端隱藏／擴充備份表統一列建構器（嚴格對齊 gas/Code.gs syncHiddenTable_ 欄位契約）：
    - signatures_public / signatures_private / persons / person_external_ids
    - decisions（_決策紀錄：含 person_ignored 排除名單、book_normalized、series_distinct/franchise）
    - series_relations（_系列關係：作品群組與外傳關係）
    - source_links（_來源指紋：雙版本合併防重墓碑）
    - category_overrides（_分類覆寫：單書／系列分類、封面與分流覆寫）
    """
    t = str(table_name or "").strip()
    if t in ("signatures_public", "signatures_private", "persons", "person_external_ids"):
        from routes.collection import build_collection_table_rows
        return build_collection_table_rows(t)

    from core.db.connection import db_transaction, get_db_path
    from core.db.migrations import ensure_db_migrated

    db_key = str(get_db_path().resolve())
    ensure_db_migrated(db_key)

    if t == "decisions":
        with db_transaction(db_key) as conn:
            rows = conn.execute(
                "SELECT decision_key, decision_type, title_hash, payload_json, decided_at FROM decisions ORDER BY decided_at DESC"
            ).fetchall()
        return [
            {
                "decision_key": str(r["decision_key"] or ""),
                "decision_type": str(r["decision_type"] or ""),
                "title_hash": str(r["title_hash"] or ""),
                "payload_json": str(r["payload_json"] or "{}"),
                "decided_at": str(r["decided_at"] or ""),
            }
            for r in rows
        ]

    if t == "series_relations":
        with db_transaction(db_key) as conn:
            rows = conn.execute(
                """
                SELECT sr.series_key, sr.series_name, COALESCE(sg.group_name, '') AS group_name,
                       sr.relation_type, sr.sort_order, sr.canonical_series_key,
                       sr.tracking_status, sr.reviewed, sr.updated_at
                FROM series_relations sr
                LEFT JOIN series_groups sg ON sr.group_id = sg.group_id
                ORDER BY group_name COLLATE NOCASE, sr.sort_order ASC, sr.series_name COLLATE NOCASE
                """
            ).fetchall()
        return [
            {
                "series_key": str(r["series_key"] or ""),
                "series_name": str(r["series_name"] or ""),
                "group_name": str(r["group_name"] or ""),
                "relation_type": str(r["relation_type"] or "main"),
                "sort_order": int(r["sort_order"] or 0),
                "canonical_series_key": str(r["canonical_series_key"] or ""),
                "tracking_status": str(r["tracking_status"] or ""),
                "reviewed": int(r["reviewed"] or 0),
                "updated_at": str(r["updated_at"] or ""),
            }
            for r in rows
        ]

    if t == "source_links":
        from core.db.repositories.source_links_repo import SourceLinksRepository
        return [
            {
                "record_id": str(r.get("record_id") or ""),
                "source_type": str(r.get("source_type") or ""),
                "source_key": str(r.get("source_key") or ""),
                "source_url": str(r.get("source_url") or ""),
                "media_type": str(r.get("media_type") or ""),
                "is_tombstone": int(r.get("is_tombstone") or 0),
                "merged_from_record_id": str(r.get("merged_from_record_id") or ""),
                "created_at": str(r.get("created_at") or ""),
            }
            for r in SourceLinksRepository().list_all()
        ]

    if t == "category_overrides":
        with db_transaction(db_key) as conn:
            rows = conn.execute(
                "SELECT scope, target_key, value, updated_at FROM category_overrides ORDER BY scope, target_key"
            ).fetchall()
        return [
            {
                "scope": str(r["scope"] or ""),
                "target_key": str(r["target_key"] or ""),
                "value": str(r["value"] or ""),
                "updated_at": str(r["updated_at"] or ""),
            }
            for r in rows
        ]

    return []


class LocalFirstSyncEngine:
    """管理本機 SQLite Outbox、防抖批次推送、版本閘門與異常消失列偵測。"""

    def __init__(
        self,
        storage: LocalStorage,
        gas_factory: Callable[[], GasClient],
        cfg_loader: Callable[[], Dict[str, Any]],
        logger: Any = None,
        expected_gas_version: str = "",
    ):
        self.storage = storage
        self.gas_factory = gas_factory
        self.cfg_loader = cfg_loader
        self.logger = logger
        self.expected_gas_version = str(expected_gas_version or "").strip()
        self._lock = threading.Lock()
        self._timer: Optional[threading.Timer] = None
        self._flushing = False
        self._state: str = "synced"  # synced | pending | syncing | offline | upgrade_required
        self._last_error: str = ""
        self._last_sync_at: str = ""
        self._cloud_gas_version: str = ""
        self._consecutive_failures: int = 0
        self._breaker_open: bool = False
        self._last_cover_urls_updated: int = 0
        self._last_channel_results: Dict[str, Any] = {}
        self._queue_repo = SyncQueueRepository(storage.db_path)

    def get_last_channel_result(self, channel: str) -> Dict[str, Any]:
        return dict(self._last_channel_results.get(str(channel or "").strip().lower()) or {})

    def get_outbox(self) -> List[Dict[str, Any]]:
        return list(self.storage.get_kv("sync_outbox") or [])

    def has_pending(self) -> bool:
        return bool(self.get_outbox())

    def has_any_gateway_pending(self) -> bool:
        return bool(self.get_outbox() or self._queue_repo.list_pending())

    def get_channel_counts(self) -> Dict[str, int]:
        counts = self._queue_repo.count_by_channel()
        books_cnt = len(self.get_outbox())
        if books_cnt:
            counts["books"] = counts.get("books", 0) + books_cnt
        return counts

    def reset_breaker(self, *, auto_flush: bool = True) -> Dict[str, Any]:
        """手動重置斷路器並恢復雲端寫入閘道重試。"""
        with self._lock:
            self._breaker_open = False
            self._consecutive_failures = 0
            self._last_error = ""
            if self.has_any_gateway_pending():
                self._state = "pending"
                if auto_flush and not self._flushing:
                    self._schedule_timer_locked(delay=0.3)
            else:
                self._state = "synced"
        if self.logger:
            self.logger.info("SYNC", "sync.gateway.breaker_reset", "🔄 已手動重置雲端寫入閘道斷路器並恢復重試")
        return self.get_status()

    def enqueue_snapshot(
        self,
        *,
        channel: str,
        payload: Optional[Dict[str, Any]] = None,
        priority: int = 3,
        coalesce_key: str = "",
        delay_sec: float = 15.0,
        immediate: bool = False,
        source: str = "desktop",
        reason: str = "",
        trace_id: str = "",
    ) -> Optional[Dict[str, Any]]:
        """
        v4.14.0 統一雲端寫入閘道（CloudWriteGateway）快照入列：
        - 防迴圈：source == "cloud" 絕不觸發反向推送！
        - 同類快照摺疊：同 (channel, coalesce_key) 多次變更自動合併為最新一筆。
        - 持久化存於 SQLite cloud_write_queue，斷網或重開機自動續傳。
        """
        if str(source or "desktop").strip().lower() == "cloud":
            return None
        ckey = coalesce_key or f"{channel}_latest"
        body = dict(payload or {})
        if reason:
            body["reason"] = reason
        rec = self._queue_repo.enqueue(
            channel=channel,
            payload=body,
            priority=priority,
            coalesce_key=ckey,
            trace_id=trace_id,
        )
        with self._lock:
            if not self._breaker_open:
                if self._state == "synced":
                    self._state = "pending"
                eff_delay = 0.25 if immediate else max(1.0, float(delay_sec))
                # 若已有更早到期的定時器，僅在 immediate 時縮短
                if immediate or self._timer is None:
                    self._schedule_timer_locked(delay=eff_delay)
        return rec

    def enqueue_hidden_table(
        self,
        table_name: str,
        *,
        rows: Optional[List[Dict[str, Any]]] = None,
        reason: str = "",
        delay_sec: float = 8.0,
        immediate: bool = False,
        source: str = "desktop",
        trace_id: str = "",
    ) -> Optional[Dict[str, Any]]:
        """v5.0.8：將單張擴充／隱藏分頁同步納入 CloudWriteGateway P3 佇列（同表自動折疊最新快照，嚴防搶鎖與漏單）。"""
        tname = str(table_name or "").strip()
        if not tname:
            return None
        payload: Dict[str, Any] = {"table_name": tname}
        if rows is not None:
            payload["rows"] = rows
        return self.enqueue_snapshot(
            channel="hidden_table",
            payload=payload,
            priority=3,
            coalesce_key=f"hidden_table:{tname}",
            delay_sec=delay_sec,
            immediate=immediate,
            source=source,
            reason=reason or tname,
            trace_id=trace_id,
        )

    def enqueue_doujin_circles(
        self,
        *,
        reason: str = "doujin_circles",
        priority: int = 3,
        delay_sec: float = 20.0,
        immediate: bool = False,
        source: str = "desktop",
        trace_id: str = "",
    ) -> Optional[Dict[str, Any]]:
        """v5.1.7：統一將同人社團設定快照納入 CloudWriteGateway 佇列（自動摺疊為最新快照）。"""
        return self.enqueue_snapshot(
            channel="doujin_circles",
            payload={},
            priority=priority,
            coalesce_key="doujin_circles_latest",
            delay_sec=delay_sec,
            immediate=immediate,
            source=source,
            reason=reason,
            trace_id=trace_id,
        )

    def enqueue_settings_backup(
        self,
        *,
        reason: str = "settings_backup",
        delay_sec: float = 5.0,
        immediate: bool = False,
        source: str = "desktop",
        trace_id: str = "",
    ) -> Optional[Dict[str, Any]]:
        """v5.0.12：統一將規則／分類／封面覆寫備份納入 CloudWriteGateway P3 佇列（自動摺疊為最新快照）。"""
        return self.enqueue_snapshot(
            channel="settings_backup",
            payload={},
            priority=3,
            coalesce_key="settings_backup_latest",
            delay_sec=delay_sec,
            immediate=immediate,
            source=source,
            reason=reason,
            trace_id=trace_id,
        )

    def enqueue_tracked_series(
        self,
        series_list: List[Dict[str, Any]],
        *,
        reason: str = "tracked_series",
        delay_sec: float = 4.0,
        immediate: bool = False,
        source: str = "desktop",
        trace_id: str = "",
    ) -> Optional[Dict[str, Any]]:
        """v5.0.12：統一將追蹤系列整表快照納入 CloudWriteGateway P3 佇列（連續操作自動摺疊為最後一次）。"""
        return self.enqueue_snapshot(
            channel="tracked_series",
            payload={"series_list": list(series_list or [])},
            priority=3,
            coalesce_key="tracked_series_latest",
            delay_sec=delay_sec,
            immediate=immediate,
            source=source,
            reason=reason,
            trace_id=trace_id,
        )

    def enqueue_cover_urls(
        self,
        entries: List[Dict[str, Any]],
        *,
        reason: str = "cover_urls",
        delay_sec: float = 5.0,
        immediate: bool = False,
        source: str = "desktop",
        trace_id: str = "",
    ) -> Optional[Dict[str, Any]]:
        """v5.0.12：統一將手機精簡索引封面網址更新納入 CloudWriteGateway P4 佇列（合併未送出項目、防搶鎖）。"""
        clean_in = [dict(x) for x in (entries or []) if isinstance(x, dict) and str(x.get("cover_url") or "").strip()]
        if not clean_in:
            return None
        merged_by_sig: Dict[str, Dict[str, Any]] = {}
        try:
            for pend in self._queue_repo.list_pending(channel="cover_urls"):
                for old_e in ((pend.get("payload") or {}).get("entries") or []):
                    if isinstance(old_e, dict):
                        sig = str(old_e.get("record_id") or old_e.get("isbn") or old_e.get("book_key") or old_e.get("title") or "").strip()
                        if sig:
                            merged_by_sig[sig] = dict(old_e)
        except Exception:
            pass
        for e in clean_in:
            sig = str(e.get("record_id") or e.get("isbn") or e.get("book_key") or e.get("title") or "").strip()
            if sig:
                merged_by_sig[sig] = e
        merged_entries = list(merged_by_sig.values()) if merged_by_sig else clean_in
        return self.enqueue_snapshot(
            channel="cover_urls",
            payload={"entries": merged_entries},
            priority=4,
            coalesce_key="cover_urls_batch",
            delay_sec=delay_sec,
            immediate=immediate,
            source=source,
            reason=reason,
            trace_id=trace_id,
        )

    def enqueue_mobile_newbooks(
        self,
        snapshot_payload: Dict[str, Any],
        *,
        reason: str = "mobile_newbooks",
        delay_sec: float = 4.0,
        immediate: bool = False,
        source: str = "desktop",
        trace_id: str = "",
    ) -> Optional[Dict[str, Any]]:
        """v5.0.12：統一將手機端新書快照同步納入 CloudWriteGateway P4 佇列（最新快照自動摺疊）。"""
        return self.enqueue_snapshot(
            channel="mobile_newbooks",
            payload={"snapshot": dict(snapshot_payload or {})},
            priority=4,
            coalesce_key="mobile_newbooks_latest",
            delay_sec=delay_sec,
            immediate=immediate,
            source=source,
            reason=reason,
            trace_id=trace_id,
        )

    def is_flushing(self) -> bool:
        with self._lock:
            return bool(self._flushing)

    def wait_until_idle(self, timeout_sec: float = 8.0) -> bool:
        """等待正在進行中的背景推送結束（最多 timeout_sec 秒），避免關機或拉取雲端與推送互撞。"""
        deadline = time.monotonic() + max(0.2, float(timeout_sec))
        while time.monotonic() < deadline:
            with self._lock:
                if not self._flushing:
                    return True
            time.sleep(0.05)
        with self._lock:
            return not self._flushing

    def _save_outbox(self, ops: List[Dict[str, Any]]) -> None:
        self.storage.set_kv("sync_outbox", ops)

    def get_missing_rows(self) -> List[Dict[str, Any]]:
        return list(self.storage.get_kv("unexpected_missing_rows") or [])

    def clear_missing_rows(self) -> None:
        self.storage.set_kv("unexpected_missing_rows", [])

    def is_enabled(self) -> bool:
        cfg = self.cfg_loader() or {}
        lf = cfg.get("local_first") or {}
        return bool(lf.get("enabled", True))

    def set_cloud_gas_version(self, cloud_ver: str, *, auto_flush_if_pending: bool = False) -> bool:
        """
        v4.3.4 單一真相雲端 GAS 版本同步：
        任一端點（verify_version / get_state / check_revision / ping / flush_now）讀到最新雲端版本時，
        同步更新記憶體 _cloud_gas_version 與 SQLite sheet_state["version"]，
        若與主程式版號一致立即解除 upgrade_required 鎖定，避免切換任何分頁重複跳回鎖定橫幅！
        """
        ver = str(cloud_ver or "").strip()
        if not ver:
            return False
        matched = (
            is_gas_version_exact_match(ver, self.expected_gas_version)
            if self.expected_gas_version
            else is_gas_v4_compatible(ver)
        )
        should_flush = False
        with self._lock:
            was_locked = (self._state == "upgrade_required")
            self._cloud_gas_version = ver
            if matched:
                has_out = bool(self.get_outbox())
                if was_locked:
                    self._state = "pending" if has_out else "synced"
                    self._last_error = ""
                if auto_flush_if_pending and has_out and not self._flushing and (was_locked or self._timer is None):
                    should_flush = True
            else:
                self._state = "upgrade_required"
        try:
            st_kv = self.storage.get_kv("sheet_state")
            if isinstance(st_kv, dict) and str(st_kv.get("version") or "").strip() != ver:
                st_kv["version"] = ver
                self.storage.set_kv("sheet_state", st_kv)
        except Exception:
            pass
        if should_flush:
            with self._lock:
                self._schedule_timer_locked(delay=0.3)
        return matched

    def get_status(self) -> Dict[str, Any]:
        outbox = self.get_outbox()
        missing = self.get_missing_rows()
        st_kv = self.storage.get_kv("sheet_state") or {}
        # 優先以最新同步的記憶體版本為準，若尚未設定則讀 SQLite；兩者均透過 set_cloud_gas_version 保持一致
        kv_ver = str(st_kv.get("version") or "").strip()
        mem_ver = str(self._cloud_gas_version or "").strip()
        exp_ver = self.expected_gas_version
        # 若其中一方已與預期版號一致（例如剛解鎖），優先採一致版號避免舊快取反咬
        if exp_ver and kv_ver and is_gas_version_exact_match(kv_ver, exp_ver):
            cloud_ver = kv_ver
            if mem_ver != kv_ver:
                self._cloud_gas_version = kv_ver
        else:
            cloud_ver = mem_ver or kv_ver
        matched = True
        if cloud_ver:
            matched = is_gas_version_exact_match(cloud_ver, exp_ver) if exp_ver else is_gas_v4_compatible(cloud_ver)
        state = self._state
        if matched and state == "upgrade_required":
            state = "pending" if outbox else "synced"
            self._state = state
            self._last_error = ""
        if self._flushing:
            state = "syncing"
        elif self._breaker_open:
            state = "circuit_open"
        elif outbox and state == "synced":
            state = "pending"
        channel_counts = self.get_channel_counts()
        gateway_pending_total = sum(channel_counts.values())
        return {
            "enabled": self.is_enabled(),
            "state": "upgrade_required" if (cloud_ver and not matched) else state,
            "pending_count": len(outbox),
            "gateway_pending_total": gateway_pending_total,
            "channels": channel_counts,
            "breaker_open": bool(self._breaker_open),
            "consecutive_failures": int(self._consecutive_failures),
            "missing_count": len(missing),
            "missing_rows": missing[:30],
            "cloud_gas_version": cloud_ver,
            "sheet_version": cloud_ver,
            "expected_gas_version": exp_ver,
            "required_gas_version": exp_ver,
            "gas_version_matched": matched,
            "gas_version_locked": bool(cloud_ver) and (not matched),
            "v4_compatible": is_gas_v4_compatible(cloud_ver) if cloud_ver else True,
            "protection_enabled": bool(st_kv.get("protection_enabled", False)),
            "last_sync_at": self._last_sync_at or str(self.storage.get_kv("sheet_state_synced_at") or ""),
            "last_error": self._last_error,
        }

    def enqueue(
        self,
        op_payload: Dict[str, Any],
        immediate: bool = False,
        delay_override: Optional[float] = None,
    ) -> Dict[str, Any]:
        """將單筆或已組裝好的欄位級變更放入 SQLite Outbox，並啟動防抖定時推送。"""
        op = dict(op_payload or {})
        if not op.get("op") and (op.get("op_type") or op.get("type")):
            op["op"] = str(op.get("op_type") or op.get("type") or "").strip().lower()
        if not op.get("op_id"):
            op["op_id"] = "op_" + uuid.uuid4().hex[:12]
        op.setdefault("queued_at", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
        with self._lock:
            ops = self.get_outbox()
            ops.append(op)
            self._save_outbox(ops)
            self._state = "pending"
            eff_delay = 0.2 if immediate else delay_override
            self._schedule_timer_locked(delay=eff_delay)
        return op

    def _schedule_timer_locked(self, delay: Optional[float] = None) -> None:
        if self._timer is not None:
            try:
                self._timer.cancel()
            except Exception:
                pass
            self._timer = None
        if delay is None:
            cfg = self.cfg_loader() or {}
            lf = cfg.get("local_first") or {}
            delay = max(1.0, min(float(lf.get("debounce_sec") or 3), 30.0))
        t = threading.Timer(delay, self.flush_now)
        t.daemon = True
        self._timer = t
        t.start()

    def flush_before_pull_or_heavy_op(self, wait_timeout: float = 8.0) -> Dict[str, Any]:
        """
        v4.3.3 防呆補強 ① & ③（先推再拉 / 重操作前先沖刷）：
        - 若 Outbox 為空且無進行中推送 → 立即放行（0 額外網路請求）。
        - 若有進行中推送或待上傳變更 → 等待並強制推送完成；
          若因離線／GAS 版本不符導致仍有未送出佇列，回傳 ok=False 保護本機狀態不被覆蓋！
        """
        self.wait_until_idle(timeout_sec=wait_timeout)
        if not self.has_pending():
            return {"ok": True, "flushed": 0, "pending_count": 0, "status": self.get_status()}
        total_flushed = 0
        for _ in range(12):
            res = self.flush_now(wait_if_busy=True, wait_timeout=wait_timeout)
            total_flushed += int(res.get("pushed") or 0)
            rem = len(self.get_outbox())
            if not res.get("ok"):
                return {
                    "ok": False,
                    "pending_count": rem,
                    "error": res.get("error") or f"仍有 {rem} 筆本機待上傳變更尚未寫入雲端",
                    "offline": bool(res.get("offline")),
                    "gas_version_mismatch": bool(res.get("gas_version_mismatch")),
                    "status": self.get_status(),
                }
            if rem == 0:
                break
        rem = len(self.get_outbox())
        if rem > 0:
            return {
                "ok": False,
                "pending_count": rem,
                "error": f"仍有 {rem} 筆本機待上傳變更尚未寫入雲端",
                "offline": False,
                "gas_version_mismatch": False,
                "status": self.get_status(),
            }
        return {
            "ok": True,
            "flushed": total_flushed,
            "pending_count": 0,
            "status": self.get_status(),
        }

    @staticmethod
    def _coalesce_ops_slice(
        ops: List[Dict[str, Any]],
        max_ops: int = 20,
        max_patch_items: int = 120,
    ) -> Tuple[List[Dict[str, Any]], List[List[str]]]:
        """
        v4.4.2 智慧折疊與安全切塊：
        - 連續多筆 patch / batch_patch 自動合併為單一 batch_patch（同書多次異動自動欄位合併），
          大幅減少 GAS 呼叫次數與整表讀寫次數。
        - 單次請求上限 max_ops 筆 op 且累計不超過 max_patch_items 本更新，杜絕超大批次逾時鎖死。
        回傳 (send_ops, covered_op_ids_per_send_op)。
        """
        patch_kinds = {"patch", "update", "batch_patch", "batch_update"}
        send_ops: List[Dict[str, Any]] = []
        covered: List[List[str]] = []
        total_patch_cnt = 0
        idx = 0
        n = len(ops)

        def _normalize_op_compat(raw_op: Dict[str, Any]) -> Dict[str, Any]:
            """v4.12.1 / v4.15.1 向下相容與自癒：自動將 op_type 與舊版 append_* 轉為 GAS 標準 op，避免佇列卡死。"""
            fixed = dict(raw_op or {})
            k_low = str(fixed.get("op") or fixed.get("op_type") or fixed.get("type") or "").strip().lower()
            if k_low and not fixed.get("op"):
                fixed["op"] = k_low
            if k_low == "delete" and not fixed.get("orig_isbn") and fixed.get("isbn"):
                fixed["orig_isbn"] = fixed["isbn"]
            if k_low not in ("append_purchased", "append_wishlist"):
                return fixed
            fixed["op"] = "upsert"
            if k_low == "append_purchased":
                fixed["sheet_type"] = "purchased"
                fixed["target_sheet"] = "purchased"
            else:
                books = fixed.get("books") if isinstance(fixed.get("books"), list) else []
                first_tgt = ""
                if books and isinstance(books[0], dict):
                    first_tgt = str(books[0].get("target_sheet") or "").strip().lower()
                tgt = str(fixed.get("target_sheet") or fixed.get("sheet_type") or first_tgt or "auto").strip().lower()
                if tgt not in ("physical", "ebook"):
                    tgt = "auto"
                fixed["sheet_type"] = tgt
                fixed["target_sheet"] = tgt
            return fixed

        while idx < n and len(send_ops) < max_ops:
            op = _normalize_op_compat(ops[idx] or {})
            kind = str(op.get("op") or op.get("type") or "").lower()
            if kind in patch_kinds:
                # 蒐集連續的 patch/batch_patch（上限 max_patch_items 本）
                merged_items: List[Dict[str, Any]] = []
                merged_by_sig: Dict[Tuple[str, str], Dict[str, Any]] = {}
                src_ids: List[str] = []
                first_sheet = str(op.get("sheet_type") or "purchased").lower()
                j = idx
                hit_cap = False
                while j < n:
                    cur = _normalize_op_compat(ops[j] or {})
                    ck = str(cur.get("op") or cur.get("type") or "").lower()
                    if ck not in patch_kinds:
                        break
                    sub_items = list(cur.get("items") or []) if ck in ("batch_patch", "batch_update") else [{
                        "sheet_type": str(cur.get("sheet_type") or "purchased").lower(),
                        "record_id": cur.get("record_id") or "",
                        "book_key": cur.get("book_key") or "",
                        "orig_title": cur.get("orig_title") or cur.get("title") or "",
                        "orig_isbn": cur.get("orig_isbn") or "",
                        "updates": dict(cur.get("updates") or {}),
                    }]
                    # 若已累積本數加上這筆會爆上限（且這不是本批第一筆），就先切段留待下一波
                    if src_ids and (total_patch_cnt + len(merged_items) + len(sub_items) > max_patch_items):
                        hit_cap = True
                        break
                    for sit in sub_items:
                        st = str(sit.get("sheet_type") or cur.get("sheet_type") or "purchased").lower()
                        rid = str(sit.get("record_id") or "").strip()
                        bk = str(sit.get("book_key") or "").strip()
                        ot = str(sit.get("orig_title") or "").strip()
                        ident = rid or bk or ot
                        sig = (st, ident) if ident else None
                        if sig and sig in merged_by_sig:
                            merged_by_sig[sig]["updates"].update(dict(sit.get("updates") or {}))
                        else:
                            entry = {
                                "sheet_type": st,
                                "record_id": rid,
                                "book_key": bk,
                                "orig_title": ot,
                                "orig_isbn": str(sit.get("orig_isbn") or ""),
                                "updates": dict(sit.get("updates") or {}),
                            }
                            merged_items.append(entry)
                            if sig:
                                merged_by_sig[sig] = entry
                    if cur.get("op_id"):
                        src_ids.append(str(cur["op_id"]))
                    j += 1

                if len(src_ids) == 1 and kind in ("patch", "update"):
                    send_ops.append(op)
                    covered.append(src_ids)
                else:
                    # 以第一筆原始 op_id 作為代表（確保幂等防重）
                    rep_id = src_ids[0] if src_ids else ("op_" + uuid.uuid4().hex[:12])
                    send_ops.append({
                        "op": "batch_patch",
                        "op_id": rep_id,
                        "sheet_type": first_sheet,
                        "items": merged_items,
                        "orig_title": f"合併批次更新 {len(merged_items)} 本",
                    })
                    covered.append(src_ids or [rep_id])
                total_patch_cnt += len(merged_items)
                idx = j
                if hit_cap or total_patch_cnt >= max_patch_items:
                    break
            else:
                send_ops.append(op)
                covered.append([str(op.get("op_id"))] if op.get("op_id") else [])
                idx += 1

        return send_ops, covered

    def flush_now(self, wait_if_busy: bool = False, wait_timeout: float = 8.0) -> Dict[str, Any]:
        """立即執行一次雙向同步：檢查版本閘門 → 拉取增量變更 → 推送 Outbox 批次變更。"""
        if wait_if_busy:
            self.wait_until_idle(timeout_sec=wait_timeout)
        with self._lock:
            if self._timer is not None:
                try:
                    self._timer.cancel()
                except Exception:
                    pass
                self._timer = None
            if self._flushing:
                return {"ok": True, "busy": True, "status": self.get_status()}
            ops = self.get_outbox()
            gw_ops = self._queue_repo.list_pending()
            if not ops and not gw_ops:
                self._state = "synced"
                return {"ok": True, "pushed": 0, "status": self.get_status()}
            self._flushing = True

        # 若無書單 ops 但有其他通道快照（同人社團、設定備份、追蹤、封面），透過單一 Worker 串行推送
        if not ops and gw_ops:
            try:
                res_gw = self._drain_gateway_channels_locked_worker(gw_ops)
                return res_gw
            finally:
                with self._lock:
                    self._flushing = False

        try:
            gas = self.gas_factory()
            if not gas.is_configured():
                with self._lock:
                    self._state = "offline"
                    self._last_error = "尚未設定 Google Apps Script 網址"
                return {"ok": False, "error": self._last_error, "status": self.get_status()}

            # 防線 #5：GAS 版本閘門檢查（方案 A：若指定 expected_gas_version 則嚴格比對完全一致，否則要求 >= 4.0.0）
            rev_info = gas.check_revision() or {}
            ver = str(rev_info.get("version") or "").strip()
            if ver:
                self.set_cloud_gas_version(ver, auto_flush_if_pending=False)
            ver_mismatch = (
                (bool(self.expected_gas_version) and bool(ver) and not is_gas_version_exact_match(ver, self.expected_gas_version))
                or (not self.expected_gas_version and bool(ver) and not is_gas_v4_compatible(ver))
            )
            if ver_mismatch:
                req_ver = self.expected_gas_version or "4.0.0"
                msg = f"⛔ 雲端 Apps Script 版本（v{ver}）並非所需最新 GAS（v{req_ver}），已鎖定雲端寫入改動（本機 {len(ops)} 筆修改已安全暫存，請先更新部署新版 Code.gs）"
                with self._lock:
                    self._state = "upgrade_required"
                    self._last_error = msg
                if self.logger:
                    self.logger.warn("SYNC", "sync.upgrade_required", msg)
                return {
                    "ok": False,
                    "upgrade_required": True,
                    "gas_version_mismatch": True,
                    "cloud_gas_version": ver,
                    "expected_gas_version": req_ver,
                    "error": msg,
                    "status": self.get_status(),
                }

            # 先檢查雲端是否已有更新（增量變更日誌）
            cur_state = self.storage.get_kv("sheet_state") or {}
            local_rev = int(cur_state.get("revision") or 0)
            cloud_rev = int(rev_info.get("revision") or 0)
            remote_changes: List[Dict[str, Any]] = []
            if cloud_rev > local_rev:
                try:
                    ch_res = gas.get_changes_since(local_rev) or {}
                    remote_changes = list(ch_res.get("changes") or [])
                except Exception:
                    remote_changes = []

            # v4.4.2：智慧折疊連續 patch/batch_patch 並限制單批上限，避免超大批次鎖死 GAS
            send_ops, covered_id_groups = self._coalesce_ops_slice(ops, max_ops=20, max_patch_items=120)
            res = gas.apply_sync_batch(send_ops, source="desktop") or {}
            res_list = res.get("results") or []
            failed_ops = []
            failed_errors: List[str] = []
            ok_ids = set()
            local_del_ids = set()
            for s_op, cov_ids, r_item in zip(send_ops, covered_id_groups, res_list):
                if r_item.get("ok"):
                    for cid in cov_ids:
                        if cid:
                            ok_ids.add(cid)
                    if s_op.get("op_id"):
                        ok_ids.add(s_op.get("op_id"))
                    if str(s_op.get("op") or "").lower() == "delete":
                        if s_op.get("record_id"):
                            local_del_ids.add(s_op["record_id"])
                        if s_op.get("book_key"):
                            local_del_ids.add(s_op["book_key"])
                else:
                    failed_ops.append(s_op)
                    err_txt = str(r_item.get("error") or f"同步操作 {s_op.get('op') or 'unknown'} 失敗").strip()
                    if err_txt and err_txt not in failed_errors:
                        failed_errors.append(err_txt)
            if len(res_list) < len(send_ops):
                failed_ops.extend(send_ops[len(res_list):])
                if not failed_errors:
                    failed_errors.append("雲端回傳結果筆數不足")

            # 檢查推送期間是否又有新 op 進來（先鎖定檢查，避免回讀舊雲端洗掉連刷剛進本機的新書！）
            with self._lock:
                current_ops = self.get_outbox()
                remaining = [x for x in current_ops if x.get("op_id") not in ok_ids]
                self._save_outbox(remaining)

            if not remaining:
                # 所有本機佇列皆已成功上雲：
                # v5.0.10 依 02_系統流程圖標準時序：
                # - 若推送前 cloud_rev <= local_rev（期間無手機／外部改表），本機狀態即最新，直接更新 revision 即可（省去 2.75MB 全表重拉 30 秒！）
                # - 若推送前 cloud_rev > local_rev（有外部異動）或本機快取為空，仍完整拉取主表並執行異常消失列偵測。
                need_full_pull = (not cur_state) or (cloud_rev > local_rev) or (not res.get("revision"))
                if need_full_pull:
                    try:
                        fresh = gas.get_state()
                        if isinstance(fresh, dict):
                            if cur_state and fresh:
                                missing = detect_unexpected_missing_rows(
                                    cur_state, fresh, remote_changes, local_deleted_ids=local_del_ids
                                )
                                if missing:
                                    existing_m = self.get_missing_rows()
                                    seen_m = {(m.get("record_id") or m.get("book_key") or m.get("title")) for m in existing_m}
                                    for m in missing:
                                        sig = m.get("record_id") or m.get("book_key") or m.get("title")
                                        if sig not in seen_m:
                                            existing_m.append(m)
                                            seen_m.add(sig)
                                    self.storage.set_kv("unexpected_missing_rows", existing_m)
                                    if self.logger:
                                        self.logger.warn(
                                            "SYNC",
                                            "sync.unexpected_missing",
                                            f"偵測到 {len(missing)} 筆雲端異常消失列（無變更紀錄），已保留本機原列供您決定確認刪除或一鍵補回！",
                                        )
                            # 再次確認 get_state() 期間沒有新 op 插入，才覆寫本機快取
                            if not self.get_outbox():
                                self.storage.set_kv("sheet_state", fresh)
                                self.storage.set_kv("sheet_state_synced_at", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
                    except Exception:
                        if res.get("revision") and cur_state:
                            latest_cur = self.storage.get_kv("sheet_state") or cur_state
                            latest_cur["revision"] = res["revision"]
                            self.storage.set_kv("sheet_state", latest_cur)
                else:
                    latest_cur = self.storage.get_kv("sheet_state") or cur_state
                    if isinstance(latest_cur, dict):
                        latest_cur["revision"] = res["revision"]
                        self.storage.set_kv("sheet_state", latest_cur)
                    self.storage.set_kv("sheet_state_synced_at", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
            else:
                # 推送期間有新連刷操作或部分失敗：絕不以雲端舊狀態覆蓋本機，僅更新版本戳並排程續推
                if res.get("revision"):
                    latest_cur = self.storage.get_kv("sheet_state") or cur_state
                    if isinstance(latest_cur, dict):
                        latest_cur["revision"] = res["revision"]
                        self.storage.set_kv("sheet_state", latest_cur)

            # v4.12.1：若本批「完全無成功」且存在雲端拒絕失敗，改採指數退避並達上限自動暫停，徹底杜絕 1.5s 無限空轉卡死！
            if failed_ops and not ok_ids:
                err_summary = "；".join(failed_errors[:3]) or "雲端拒絕寫入"
                with self._lock:
                    self._consecutive_failures = min(self._consecutive_failures + 1, 6)
                    fails = self._consecutive_failures
                    self._last_error = f"同步推送失敗（第 {fails} 次）：{err_summary}"
                    self._state = "offline"
                    still_rem = self.get_outbox()
                    backoff_sec = min(120.0, 15.0 * (2 ** (fails - 1)))
                    if still_rem and fails < 5:
                        self._schedule_timer_locked(delay=backoff_sec)
                if self.logger:
                    retry_hint = f"{int(backoff_sec)}s 後自動重試" if fails < 5 else "已達重試上限並暫停自動推送，避免卡死"
                    self.logger.error(
                        "SYNC",
                        "sync.flush.op_failed",
                        f"批次推送被雲端拒絕（{len(failed_ops)} 筆失敗，{retry_hint}）：{err_summary}",
                    )
                return {
                    "ok": False,
                    "pushed": 0,
                    "error": err_summary,
                    "failed_count": len(failed_ops),
                    "status": self.get_status(),
                }

            with self._lock:
                still_rem = self.get_outbox()
                self._consecutive_failures = 0
                self._breaker_open = False
                self._last_sync_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                self._last_error = ("部分項目失敗：" + "；".join(failed_errors[:2])) if failed_errors else ""
                self._state = "pending" if still_rem else "synced"
                if still_rem:
                    # 仍有剩餘切塊佇列：若部分失敗改拉長至 8 秒，否則 1.5 秒後續推下一批
                    self._schedule_timer_locked(delay=(8.0 if failed_ops else 1.5))

            # 書單推完後，若其他通道（社團／設定備份等）也有排隊快照，同一 Worker 順手串行送完
            gw_after = self._queue_repo.list_pending()
            if not still_rem and gw_after:
                self._drain_gateway_channels_locked_worker(gw_after)

            pushed = max(int(res.get("applied") or 0), len(ok_ids))
            if self.logger and pushed > 0:
                self.logger.success(
                    "SYNC",
                    "sync.flush.done",
                    f"Local-First 批次同步完成：成功推送 {pushed} 筆變更至雲端（版本 v#{res.get('revision', '?')}）",
                )
            return {
                "ok": True,
                "pushed": pushed,
                "skipped_duplicates": int(res.get("skipped_duplicates") or 0),
                "revision": res.get("revision"),
                "status": self.get_status(),
            }
        except GasClientError as exc:
            with self._lock:
                self._consecutive_failures = min(self._consecutive_failures + 1, 6)
                self._state = "offline"
                self._last_error = str(exc)
                if self._consecutive_failures >= CIRCUIT_BREAKER_THRESHOLD:
                    self._breaker_open = True
                    self._state = "circuit_open"
                backoff_sec = min(60.0, 5.0 * (3 ** max(0, self._consecutive_failures - 1)))
                if self.get_outbox() and not self._breaker_open:
                    self._schedule_timer_locked(delay=backoff_sec)
            if self.logger:
                hint = (
                    "已觸發斷路器暫停自動推送（可於同步面板一鍵重試）"
                    if self._breaker_open
                    else f"{int(backoff_sec)}s 後自動重試"
                )
                self.logger.warn("SYNC", "sync.flush.offline", f"雲端暫時無法連線，已安全暫存於本機 SQLite（待上傳 {len(ops)} 筆，{hint}）：{exc}")
            return {"ok": False, "offline": True, "breaker_open": bool(self._breaker_open), "error": str(exc), "status": self.get_status()}
        finally:
            with self._lock:
                self._flushing = False

    def _drain_gateway_channels_locked_worker(self, gw_ops: List[Dict[str, Any]]) -> Dict[str, Any]:
        """單一寫入 Worker 串行處理非書單通道（同人社團、設定備份、追蹤系列、封面索引），嚴防互搶 GAS DocumentLock。"""
        from core.config import export_portable_rules

        gas = self.gas_factory()
        if not gas.is_configured():
            return {"ok": False, "pushed": 0, "error": "尚未設定 Google Apps Script 網址", "status": self.get_status()}

        ok_ids: List[str] = []
        failed_ids: List[str] = []
        last_err = ""

        # 同優先級之 hidden_table 維持穩定標準順序（全部 8 張雲端備份表完整收口）
        _hidden_order = {
            "signatures_public": 0,
            "signatures_private": 1,
            "persons": 2,
            "person_external_ids": 3,
            "decisions": 4,
            "series_relations": 5,
            "source_links": 6,
            "category_overrides": 7,
        }
        ordered_ops = sorted(
            gw_ops,
            key=lambda it: (
                int(it.get("priority") or 3),
                _hidden_order.get(str((it.get("payload") or {}).get("table_name") or ""), 99)
                if str(it.get("channel") or "").strip().lower() == "hidden_table"
                else 50,
            ),
        )

        for item in ordered_ops:
            oid = str(item.get("op_id") or "")
            ch = str(item.get("channel") or "").strip().lower()
            payload = item.get("payload") or {}
            reason = str(payload.get("reason") or ch)
            try:
                if ch == "doujin_circles":
                    cfg_latest = self.cfg_loader() or {}
                    circles = list(cfg_latest.get("doujin_circles") or [])
                    r_dc = gas.sync_doujin_circles(circles)
                    self._last_channel_results["doujin_circles"] = dict(r_dc) if isinstance(r_dc, dict) else {}
                    ok_ids.append(oid)
                    if self.logger:
                        self.logger.info(
                            "DOUJIN",
                            "doujin.circles.auto_sync",
                            f"☁️ 寫入閘道已回寫「同人社團」試算表分頁（{reason}）：共 {len(circles)} 個社團",
                        )
                elif ch == "settings_backup":
                    cfg_latest = self.cfg_loader() or {}
                    r_sb = gas.save_settings_backup(export_portable_rules(cfg_latest))
                    self._last_channel_results["settings_backup"] = dict(r_sb) if isinstance(r_sb, dict) else {}
                    ok_ids.append(oid)
                elif ch == "tracked_series":
                    series_list = payload.get("series_list") or []
                    t_res = gas.sync_tracked_series(series_list)
                    self._last_channel_results["tracked_series"] = dict(t_res) if isinstance(t_res, dict) else {}
                    if isinstance(t_res, dict) and t_res.get("revision"):
                        st_cur = self.storage.get_kv("sheet_state")
                        if isinstance(st_cur, dict):
                            st_cur["revision"] = t_res["revision"]
                            self.storage.set_kv("sheet_state", st_cur)
                    ok_ids.append(oid)
                elif ch == "cover_urls":
                    entries = payload.get("entries") or []
                    total_upd = 0
                    for i_c in range(0, len(entries), 500):
                        sl = entries[i_c:i_c + 500]
                        if sl:
                            r_c = gas.update_cover_urls(sl) or {}
                            total_upd += int(r_c.get("updated") or 0)
                    self._last_cover_urls_updated = total_upd
                    if entries:
                        st_cur = self.storage.get_kv("sheet_state")
                        if isinstance(st_cur, dict):
                            c_map = dict(st_cur.get("cover_urls") or {})
                            for e_c in entries:
                                if not isinstance(e_c, dict):
                                    continue
                                cu_c = str(e_c.get("cover_url") or "").strip()
                                if not cu_c:
                                    continue
                                for k_c in (e_c.get("record_id"), e_c.get("isbn"), e_c.get("book_key"), e_c.get("title")):
                                    ks = str(k_c or "").strip()
                                    if ks:
                                        c_map[ks] = cu_c
                            st_cur["cover_urls"] = c_map
                            self.storage.set_kv("sheet_state", st_cur)
                    if self.logger and entries:
                        self.logger.info(
                            "MEDIA",
                            "cover.cloud_push.done",
                            f"☁️ 寫入閘道已同步 {total_upd} 張封面網址至雲端手機精簡索引（共送出 {len(entries)} 筆｜{reason}）",
                        )
                    ok_ids.append(oid)
                elif ch == "mobile_newbooks":
                    snap = payload.get("snapshot") or {}
                    if snap:
                        gas.sync_mobile_newbooks(snap)
                        if self.logger:
                            self.logger.info(
                                "SYNC",
                                "mobile.newbooks_sync.done",
                                f"📱 寫入閘道已完成手機新書快照同步：共 {len(snap.get('newbooks') or [])} 本",
                            )
                    ok_ids.append(oid)
                elif ch == "hidden_table":
                    tname = str(payload.get("table_name") or "").strip()
                    if tname:
                        rows = payload.get("rows")
                        if rows is None:
                            rows = build_hidden_table_rows(tname)
                        gas.sync_hidden_table(tname, rows or [])
                        if self.logger:
                            log_mod = "COLLECTION" if tname in ("signatures_public", "signatures_private", "persons", "person_external_ids") else "SYNC"
                            self.logger.info(
                                log_mod,
                                "sync.hidden_table.done",
                                f"☁️ 寫入閘道已完成分頁同步 [{tname}]（{reason}）：共 {len(rows or [])} 筆",
                            )
                    ok_ids.append(oid)
                else:
                    ok_ids.append(oid)
            except Exception as exc:
                failed_ids.append(oid)
                last_err = str(exc)
                if self.logger:
                    self.logger.warn(
                        "SYNC",
                        "sync.gateway.channel_fail",
                        f"⚠️ 寫入閘道推送通道 [{ch}] 失敗（{reason}）：{exc}",
                    )
                break

        if ok_ids:
            self._queue_repo.delete_ops(ok_ids)
        if failed_ids:
            self._queue_repo.mark_retry(failed_ids)
            with self._lock:
                self._consecutive_failures = min(self._consecutive_failures + 1, 6)
                self._last_error = last_err
                if self._consecutive_failures >= CIRCUIT_BREAKER_THRESHOLD:
                    self._breaker_open = True
                    self._state = "circuit_open"
                else:
                    self._state = "offline"
                    backoff_sec = min(45.0, 5.0 * (3 ** max(0, self._consecutive_failures - 1)))
                    self._schedule_timer_locked(delay=backoff_sec)
            return {"ok": False, "pushed": len(ok_ids), "error": last_err, "breaker_open": bool(self._breaker_open), "status": self.get_status()}

        with self._lock:
            self._consecutive_failures = 0
            self._breaker_open = False
            self._last_sync_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            self._last_error = ""
            rem_any = self.has_any_gateway_pending()
            self._state = "pending" if rem_any else "synced"
            if rem_any:
                self._schedule_timer_locked(delay=1.5)
        return {"ok": True, "pushed": len(ok_ids), "status": self.get_status()}

    def flush_channel_now(self, channel: str, *, wait_timeout: float = 10.0) -> Tuple[bool, str]:
        """供手動即時同步或退出前沖刷使用：等待單一 Worker 空閒後立即沖刷指定通道。"""
        self.wait_until_idle(timeout_sec=wait_timeout)
        with self._lock:
            if self._flushing:
                return False, "同步閘道忙碌中"
            if self._timer is not None:
                try:
                    self._timer.cancel()
                except Exception:
                    pass
                self._timer = None
            gw_ops = self._queue_repo.list_pending(channel=channel)
            if not gw_ops:
                return True, ""
            self._flushing = True
        try:
            res = self._drain_gateway_channels_locked_worker(gw_ops)
            return bool(res.get("ok")), str(res.get("error") or "")
        finally:
            with self._lock:
                self._flushing = False


# v4.14.0 統一雲端寫入閘道正式別名
CloudWriteGateway = LocalFirstSyncEngine
