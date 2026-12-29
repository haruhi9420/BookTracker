"""
統一背景任務調度中心（core/job_manager.py，v4.14.0）：
- 管理所有長時間執行的背景工作，取代散落臨時裸 threading.Thread
- 提供資源互斥鎖（lock_key）、統一進度追蹤、安全停止訊號（stop_event）
- 全程綁定 LOG 中心 trace_id，讓背景任務每一步驟皆可在 LOG 中心完整追蹤
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
import threading
import traceback
import uuid
from typing import Any, Callable, Dict, List, Optional

from core.logger import get_action_logger, new_trace_id, trace_context


@dataclass
class JobHandle:
    job_id: str
    kind: str
    label: str
    lock_key: str = ""
    trace_id: str = ""
    status: str = "queued"  # queued / running / completed / stopped / failed
    done: int = 0
    total: int = 0
    message: str = ""
    error: str = ""
    result: Any = None
    meta: Dict[str, Any] = field(default_factory=dict)
    created_at: str = field(default_factory=lambda: datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    started_at: str = ""
    finished_at: str = ""
    stop_event: threading.Event = field(default_factory=threading.Event, repr=False)

    def should_stop(self) -> bool:
        return self.stop_event.is_set()

    def update(
        self,
        *,
        done: Optional[int] = None,
        total: Optional[int] = None,
        message: Optional[str] = None,
        meta: Optional[Dict[str, Any]] = None,
    ) -> None:
        if done is not None:
            self.done = int(done)
        if total is not None:
            self.total = int(total)
        if message is not None:
            self.message = str(message)
        if isinstance(meta, dict):
            self.meta.update(meta)

    def to_dict(self, *, include_result: bool = False) -> Dict[str, Any]:
        pct = 0
        if self.total > 0:
            pct = min(100, int(round(self.done * 100.0 / self.total)))
        elif self.status == "completed":
            pct = 100
        out: Dict[str, Any] = {
            "job_id": self.job_id,
            "kind": self.kind,
            "label": self.label,
            "lock_key": self.lock_key,
            "trace_id": self.trace_id,
            "status": self.status,
            "done": self.done,
            "total": self.total,
            "percent": pct,
            "message": self.message,
            "error": self.error,
            "meta": dict(self.meta),
            "created_at": self.created_at,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "stop_requested": self.stop_event.is_set(),
        }
        if include_result and self.status not in ("queued", "running"):
            out["result"] = self.result
        return out


class JobManager:
    """線程安全的統一背景任務管理器，支援互斥鎖、進度查詢與安全停止。"""

    def __init__(self, max_history: int = 80):
        self._lock = threading.RLock()
        self._jobs: Dict[str, JobHandle] = {}
        self._order: List[str] = []
        self._active_locks: Dict[str, str] = {}  # lock_key -> job_id
        self._max_history = max(20, int(max_history))

    def submit(
        self,
        kind: str,
        label: str,
        fn: Callable[[JobHandle], Any],
        *,
        lock_key: str = "",
        trace_id: str = "",
        module: str = "SYSTEM",
    ) -> Dict[str, Any]:
        """提交背景任務。若同一 lock_key 已有執行中任務，立即回傳 busy=True 不重複啟動。"""
        lk = str(lock_key or "").strip()
        with self._lock:
            if lk and lk in self._active_locks:
                existing_id = self._active_locks[lk]
                existing = self._jobs.get(existing_id)
                if existing and existing.status in ("queued", "running"):
                    return {
                        "ok": True,
                        "started": False,
                        "busy": True,
                        "job": existing.to_dict(),
                        "message": f"已有同類背景任務執行中（{existing.label}）",
                    }

            jid = f"job_{uuid.uuid4().hex[:10]}"
            tid = str(trace_id or "").strip() or new_trace_id("job")
            handle = JobHandle(
                job_id=jid,
                kind=str(kind or "generic"),
                label=str(label or kind or "背景任務"),
                lock_key=lk,
                trace_id=tid,
                status="queued",
                message="排入執行中...",
            )
            self._jobs[jid] = handle
            self._order.append(jid)
            if lk:
                self._active_locks[lk] = jid
            self._prune_history_locked()

        def _runner() -> None:
            logger = get_action_logger()
            with trace_context(handle.trace_id):
                with self._lock:
                    handle.status = "running"
                    handle.started_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                logger.info(module, f"job.{handle.kind}.start", f"啟動背景任務：{handle.label}")
                try:
                    res = fn(handle)
                    with self._lock:
                        handle.result = res
                        handle.finished_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                        if handle.stop_event.is_set():
                            handle.status = "stopped"
                            if not handle.message:
                                handle.message = "已安全暫停"
                        else:
                            handle.status = "completed"
                            if not handle.message:
                                handle.message = "已完成"
                    if handle.status == "stopped":
                        logger.warn(module, f"job.{handle.kind}.stopped", f"背景任務已手動停止：{handle.label}")
                    else:
                        logger.success(module, f"job.{handle.kind}.done", f"背景任務完成：{handle.label}（{handle.message}）")
                except Exception as exc:
                    tb = traceback.format_exc(limit=4)
                    with self._lock:
                        handle.status = "failed"
                        handle.error = f"{type(exc).__name__}: {exc}"
                        handle.message = f"執行失敗：{exc}"
                        handle.finished_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                    logger.error(module, f"job.{handle.kind}.error", f"背景任務失敗：{handle.label} — {exc}", details=tb)
                finally:
                    with self._lock:
                        if lk and self._active_locks.get(lk) == jid:
                            self._active_locks.pop(lk, None)

        t = threading.Thread(target=_runner, name=f"bt-{handle.kind}-{jid[-4:]}", daemon=True)
        t.start()
        return {"ok": True, "started": True, "busy": False, "job": handle.to_dict()}

    def stop_job(self, job_id: str) -> Dict[str, Any]:
        with self._lock:
            h = self._jobs.get(str(job_id or "").strip())
            if not h:
                return {"ok": False, "error": f"找不到任務：{job_id}"}
            h.stop_event.set()
            if h.status == "running":
                h.message = "已送出安全停止訊號，等待目前步驟存檔..."
            return {"ok": True, "job": h.to_dict()}

    def get_job(self, job_id: str, *, include_result: bool = True) -> Optional[Dict[str, Any]]:
        with self._lock:
            h = self._jobs.get(str(job_id or "").strip())
            return h.to_dict(include_result=include_result) if h else None

    def list_jobs(self, *, active_only: bool = False, limit: int = 30) -> List[Dict[str, Any]]:
        with self._lock:
            out: List[Dict[str, Any]] = []
            for jid in reversed(self._order):
                h = self._jobs.get(jid)
                if not h:
                    continue
                if active_only and h.status not in ("queued", "running"):
                    continue
                out.append(h.to_dict())
                if len(out) >= limit:
                    break
            return out

    def _prune_history_locked(self) -> None:
        if len(self._order) <= self._max_history:
            return
        keep: List[str] = []
        removable: List[str] = []
        for jid in self._order:
            h = self._jobs.get(jid)
            if h and h.status in ("queued", "running"):
                keep.append(jid)
            else:
                removable.append(jid)
        excess = max(0, (len(keep) + len(removable)) - self._max_history)
        for jid in removable[:excess]:
            self._jobs.pop(jid, None)
        surviving = set(keep) | set(removable[excess:])
        self._order = [j for j in self._order if j in surviving]


_GLOBAL_JOB_MANAGER: Optional[JobManager] = None
_JM_LOCK = threading.Lock()


def get_job_manager() -> JobManager:
    global _GLOBAL_JOB_MANAGER
    with _JM_LOCK:
        if _GLOBAL_JOB_MANAGER is None:
            _GLOBAL_JOB_MANAGER = JobManager()
        return _GLOBAL_JOB_MANAGER
