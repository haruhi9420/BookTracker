"""BookTracker pytest 共用清理夾具：確保每個測試結束後完整取消背景同步計時器，杜絕跨測試外洩競態。"""

from __future__ import annotations

import pytest

from core.sync_engine import LocalFirstSyncEngine


@pytest.fixture(autouse=True)
def _cleanup_sync_engine_timers(monkeypatch):
    """追蹤測試期間建立的 LocalFirstSyncEngine，於 teardown 安全取消防抖 Timer 並等執行中排程結束。"""
    created: list[LocalFirstSyncEngine] = []
    orig_init = LocalFirstSyncEngine.__init__

    def _tracked_init(self, *args, **kwargs):
        orig_init(self, *args, **kwargs)
        created.append(self)

    monkeypatch.setattr(LocalFirstSyncEngine, "__init__", _tracked_init)
    yield
    for se in created:
        for _ in range(2):
            with se._lock:
                t = getattr(se, "_timer", None)
                if t is not None:
                    try:
                        t.cancel()
                    except Exception:
                        pass
                    se._timer = None
            if se.is_flushing():
                se.wait_until_idle(timeout_sec=2.0)
