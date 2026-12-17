"""測試全動作流程 LOG 系統（筆數上限與遮罩）與方案 A/B 自動刷新排程邏輯。"""

from __future__ import annotations

import threading
import time
from datetime import datetime, timedelta

from core.logger import ActionLogger
from core.scheduler import (
    AutoRefreshManager,
    should_trigger_in_app_refresh,
    should_trigger_startup_refresh,
)
from core.storage import LocalStorage


def test_action_logger_cap_and_disk_trim(tmp_path):
    log = ActionLogger(logs_dir=tmp_path / "logs", max_entries=100)
    for i in range(160):
        log.info("抓書", "test.step", f"第 {i} 筆測試紀錄", details=f"詳細資料 {i}")

    res = log.query(limit=500)
    assert res["total_count"] == 100
    assert res["max_entries"] == 100
    assert res["entries"][0]["message"] == "第 159 筆測試紀錄"
    assert res["entries"][-1]["message"] == "第 60 筆測試紀錄"

    # 磁碟上的兩個檔案（jsonl 與 .log）都必須受上限控制，不無限成長
    jsonl_lines = log.jsonl_path.read_text(encoding="utf-8").splitlines()
    plain_lines = log.plain_path.read_text(encoding="utf-8").splitlines()
    assert len(jsonl_lines) <= 125
    assert len(plain_lines) <= 125

    # 重新載入同一個目錄時應還原最新 100 筆
    log2 = ActionLogger(logs_dir=tmp_path / "logs", max_entries=100)
    assert log2.query(limit=500)["total_count"] == 100

    # 動態調降上限應立即裁切磁碟檔案
    applied = log2.set_max_entries(100)
    assert applied == 100
    assert len(log2.jsonl_path.read_text(encoding="utf-8").splitlines()) == 100
    assert len(log2.plain_path.read_text(encoding="utf-8").splitlines()) == 100


def test_action_logger_redacts_secrets_and_filters(tmp_path):
    log = ActionLogger(logs_dir=tmp_path / "logs", max_entries=200)
    log.error(
        "Discord",
        "discord.fail",
        "連線失敗 Authorization: Bot MTIzNDU2Nzg5MDEyMzQ1Njc4.ABCDEF.secret_value_here",
        details="token=super_secret_token_123456",
    )
    log.warn("試算表", "preflight.warn", "偵測到重複書目")
    log.success("抓書", "fetch.done", "抓書完成")

    err_only = log.query(level="ERROR")
    assert err_only["filtered_count"] == 1
    msg = err_only["entries"][0]["message"]
    det = err_only["entries"][0]["details"]
    assert "secret_value_here" not in msg
    assert "super_secret_token_123456" not in det
    assert "***REDACTED***" in msg
    assert "***REDACTED***" in det

    # 關鍵字與分類篩選
    assert log.query(category="試算表")["filtered_count"] == 1
    assert log.query(keyword="重複書目")["filtered_count"] == 1

    # 清空後僅剩清空紀錄那 1 筆
    cleared = log.clear()
    assert cleared["total_count"] == 1


def test_startup_refresh_scheme_a():
    now = datetime(2026, 12, 17, 21, 0, 0)

    # 尚無歷史紀錄 -> 必觸發
    run, _ = should_trigger_startup_refresh("", 12, now=now)
    assert run is True

    # stale_hours=0（今日未抓才抓）
    run_today, _ = should_trigger_startup_refresh("2026-12-17 08:00:00", 0, now=now)
    assert run_today is False
    run_yday, _ = should_trigger_startup_refresh("2026-12-16 23:50:00", 0, now=now)
    assert run_yday is True

    # stale_hours=12
    run_recent, _ = should_trigger_startup_refresh("2026-12-17 15:00:00", 12, now=now)
    assert run_recent is False
    run_stale, _ = should_trigger_startup_refresh("2026-12-17 08:00:00", 12, now=now)
    assert run_stale is True


def test_in_app_scheduler_scheme_b():
    now = datetime(2026, 12, 17, 20, 5, 0)
    cfg_daily = {"in_app_enabled": True, "in_app_mode": "daily", "in_app_daily_time": "20:00"}

    # 今日 20:00 後且上次抓取早於 20:00 -> 觸發
    run, _, nxt = should_trigger_in_app_refresh(cfg_daily, "2026-12-17 10:00:00", "", now=now)
    assert run is True
    assert nxt.startswith("2026-12-18 20:00")

    # 今日 20:00 後已抓過 -> 不重複觸發
    run2, _, _ = should_trigger_in_app_refresh(cfg_daily, "2026-12-17 20:01:00", "", now=now)
    assert run2 is False

    # 今日 20:00 前 -> 不觸發，下次應為今日 20:00
    before = datetime(2026, 12, 17, 19, 30, 0)
    run3, _, nxt3 = should_trigger_in_app_refresh(cfg_daily, "2026-12-17 10:00:00", "", now=before)
    assert run3 is False
    assert nxt3 == "2026-12-17 20:00"

    # 間隔模式（每 6 小時）
    cfg_int = {"in_app_enabled": True, "in_app_mode": "interval", "in_app_interval_hours": 6}
    r_i1, _, _ = should_trigger_in_app_refresh(cfg_int, (now - timedelta(hours=4)).strftime("%Y-%m-%d %H:%M:%S"), "", now=now)
    assert r_i1 is False
    r_i2, _, _ = should_trigger_in_app_refresh(cfg_int, (now - timedelta(hours=7)).strftime("%Y-%m-%d %H:%M:%S"), "", now=now)
    assert r_i2 is True


def test_scheduler_exclusive_lock(tmp_path):
    storage = LocalStorage(db_path=str(tmp_path / "test.db"))
    logger = ActionLogger(logs_dir=tmp_path / "logs", max_entries=100)
    started = threading.Event()
    release = threading.Event()

    def slow_fetch(trigger: str):
        started.set()
        release.wait(timeout=2.0)
        return {"trigger": trigger, "raw_count": 1, "deduped_count": 1, "reports": []}

    mgr = AutoRefreshManager(storage=storage, fetch_fn=slow_fetch, logger=logger)
    t = threading.Thread(target=mgr.run_fetch_exclusive, args=("manual",))
    t.start()
    assert started.wait(timeout=1.0)
    busy_res = mgr.run_fetch_exclusive("in_app_timer")
    assert busy_res.get("busy") is True
    release.set()
    t.join(timeout=2.0)
