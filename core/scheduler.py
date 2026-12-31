"""自動刷新引擎：支援方案 A（啟動自動刷新）與方案 B（程式內建定時器）。"""

from __future__ import annotations

import os
import re
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from core.config import load_config
from core.logger import ActionLogger, get_action_logger
from core.paths import get_data_dir
from core.storage import LocalStorage

_TIME_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")


def _parse_hhmm(raw: str, default: str = "20:00") -> str:
    s = str(raw or "").strip()
    if _TIME_RE.match(s):
        return s
    return default


def _parse_dt(ts_str: str) -> Optional[datetime]:
    if not ts_str:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(ts_str.strip()[:19], fmt)
        except Exception:
            continue
    return None


def should_trigger_startup_refresh(
    last_fetched_at: str,
    stale_hours: float,
    now: Optional[datetime] = None,
) -> tuple[bool, str]:
    """純函式：判斷方案 A（啟動自動刷新）是否應該執行。"""
    now = now or datetime.now()
    last_dt = _parse_dt(last_fetched_at)
    if last_dt is None:
        return True, "尚無歷史抓取紀錄，觸發首次自動抓書"
    hours = max(0.0, float(stale_hours or 0))
    if hours == 0:
        if last_dt.date() < now.date():
            return True, f"上次抓取為 {last_dt.strftime('%Y-%m-%d %H:%M')}（非今日），觸發今日自動抓書"
        return False, f"今日已於 {last_dt.strftime('%H:%M')} 抓過新書，本次啟動略過"
    elapsed_h = (now - last_dt).total_seconds() / 3600.0
    if elapsed_h >= hours:
        return True, f"距離上次抓取已過 {elapsed_h:.1f} 小時（門檻 {hours:g} 小時），觸發自動抓書"
    return False, f"距離上次抓取僅 {elapsed_h:.1f} 小時（未達門檻 {hours:g} 小時），本次啟動略過"


def should_trigger_in_app_refresh(
    ar_cfg: Dict[str, Any],
    last_fetched_at: str,
    last_daily_run_date: str,
    now: Optional[datetime] = None,
) -> tuple[bool, str, str]:
    """純函式：判斷方案 B（程式內建定時器）是否到達執行時間，並計算下次預估時間。"""
    now = now or datetime.now()
    if not ar_cfg.get("in_app_enabled"):
        return False, "未啟用程式內建定時器", ""

    mode = str(ar_cfg.get("in_app_mode") or "daily")
    last_dt = _parse_dt(last_fetched_at)

    if mode == "interval":
        interval_h = max(1.0, min(72.0, float(ar_cfg.get("in_app_interval_hours") or 6)))
        if last_dt is None:
            return True, f"內建間隔排程（每 {interval_h:g} 小時）：尚無抓取紀錄，立即執行", now.strftime("%Y-%m-%d %H:%M")
        next_dt = last_dt + timedelta(hours=interval_h)
        if now >= next_dt:
            return (
                True,
                f"內建間隔排程（每 {interval_h:g} 小時）：已達排程時間（上次 {last_dt.strftime('%H:%M')}）",
                (now + timedelta(hours=interval_h)).strftime("%Y-%m-%d %H:%M"),
            )
        return False, "", next_dt.strftime("%Y-%m-%d %H:%M")

    # daily mode
    hhmm = _parse_hhmm(ar_cfg.get("in_app_daily_time") or "20:00", "20:00")
    hh, mm = int(hhmm[:2]), int(hhmm[3:5])
    today_target = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
    today_str = now.strftime("%Y-%m-%d")

    if now >= today_target:
        already_done_today = (last_daily_run_date == today_str) or (last_dt is not None and last_dt >= today_target)
        tomorrow_target = today_target + timedelta(days=1)
        if not already_done_today:
            return True, f"內建每日排程（{hhmm}）時間已到，開始自動抓取新書", tomorrow_target.strftime("%Y-%m-%d %H:%M")
        return False, "", tomorrow_target.strftime("%Y-%m-%d %H:%M")
    return False, "", today_target.strftime("%Y-%m-%d %H:%M")


class AutoRefreshManager:
    """協調方案 A（啟動自動抓）與方案 B（背景定時抓），確保同時只會執行一次抓取。"""

    def __init__(
        self,
        storage: LocalStorage,
        fetch_fn: Callable[[str], Dict[str, Any]],
        logger: Optional[ActionLogger] = None,
    ):
        self._storage = storage
        self._fetch_fn = fetch_fn
        self._logger = logger or get_action_logger()
        self._fetch_lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._is_fetching = False
        self._current_trigger = ""
        self._last_daily_run_date = ""
        self._last_auto_note = ""

    @property
    def is_fetching(self) -> bool:
        return self._is_fetching

    def _acquire_cross_process_lock(self, trigger: str) -> Optional[Path]:
        lock_path = get_data_dir() / "fetch.lock"
        try:
            if lock_path.exists():
                age = time.time() - lock_path.stat().st_mtime
                if age > 900:  # 超過 15 分鐘視為殘留鎖，自動清除
                    lock_path.unlink(missing_ok=True)
                else:
                    return None
            fd = os.open(str(lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            try:
                os.write(fd, f"{os.getpid()}|{trigger}|{datetime.now().isoformat()}".encode("utf-8"))
            finally:
                os.close(fd)
            return lock_path
        except FileExistsError:
            return None
        except Exception:
            return lock_path

    def run_fetch_exclusive(self, trigger: str = "manual") -> Dict[str, Any]:
        """受執行緒鎖＋跨行程檔案鎖雙重保護的抓書入口，避免主程式與 Windows 排程同時重複抓書。"""
        if not self._fetch_lock.acquire(blocking=False):
            self._logger.warn(
                "FETCH",
                "fetch.skipped_busy",
                f"已有抓取任務正在執行中（來源：{self._current_trigger}），略過重複觸發（{trigger}）",
            )
            return {"busy": True, "current_trigger": self._current_trigger}
        lock_file = self._acquire_cross_process_lock(trigger)
        if lock_file is None:
            self._fetch_lock.release()
            self._logger.warn(
                "FETCH",
                "fetch.skipped_cross_process",
                f"偵測到另一支 BookTracker 行程正在抓書（data/fetch.lock），略過重複觸發（{trigger}）",
            )
            return {"busy": True, "current_trigger": "other_process"}
        self._is_fetching = True
        self._current_trigger = trigger
        try:
            return self._fetch_fn(trigger)
        finally:
            self._is_fetching = False
            self._current_trigger = ""
            try:
                lock_file.unlink(missing_ok=True)
            except Exception:
                pass
            self._fetch_lock.release()

    def start(self) -> None:
        """啟動方案 A 延遲檢查與方案 B 背景定時迴圈（不阻塞主伺服器啟動）。"""
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        threading.Thread(target=self._run_startup_check, daemon=True, name="BT-StartupRefresh").start()
        self._thread = threading.Thread(target=self._in_app_loop, daemon=True, name="BT-InAppScheduler")
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()

    def _get_last_fetched_at(self) -> str:
        latest = self._storage.get_kv("latest_fetch") or {}
        return str(latest.get("fetched_at") or "")

    def _run_startup_check(self) -> None:
        # 稍候 2.5 秒讓本機伺服器與瀏覽器先完成初始化
        if self._stop_event.wait(2.5):
            return
        try:
            cfg = load_config()
            ar = cfg.get("auto_refresh") or {}
            if not ar.get("on_startup_enabled", True):
                self._last_auto_note = "方案 A（啟動自動刷新）已關閉"
                self._logger.info("SYSTEM", "startup_refresh.disabled", "方案 A（啟動自動刷新）目前為關閉狀態")
                return
            last_at = self._get_last_fetched_at()
            stale_h = ar.get("on_startup_stale_hours", 12)
            should_run, reason = should_trigger_startup_refresh(last_at, stale_h)
            self._last_auto_note = reason
            if should_run:
                self._logger.info("SYSTEM", "startup_refresh.trigger", f"方案 A 觸發：{reason}")
                self.run_fetch_exclusive("startup_auto")
            else:
                self._logger.info("SYSTEM", "startup_refresh.skip", f"方案 A 檢查：{reason}")
        except Exception as exc:
            self._logger.error("SYSTEM", "startup_refresh.error", f"方案 A 啟動檢查發生例外：{exc}")

    def _in_app_loop(self) -> None:
        while not self._stop_event.wait(30.0):
            try:
                cfg = load_config()
                ar = cfg.get("auto_refresh") or {}
                last_at = self._get_last_fetched_at()
                should_run, reason, _ = should_trigger_in_app_refresh(ar, last_at, self._last_daily_run_date)
                if should_run:
                    self._last_daily_run_date = datetime.now().strftime("%Y-%m-%d")
                    self._last_auto_note = reason
                    self._logger.info("SYSTEM", "in_app_scheduler.trigger", f"方案 B 觸發：{reason}")
                    self.run_fetch_exclusive("in_app_timer")
            except Exception as exc:
                self._logger.error("SYSTEM", "in_app_scheduler.error", f"方案 B 內建排程迴圈發生例外：{exc}")

    def get_status(self) -> Dict[str, Any]:
        cfg = load_config()
        ar = cfg.get("auto_refresh") or {}
        last_at = self._get_last_fetched_at()
        _, _, next_in_app = should_trigger_in_app_refresh(ar, last_at, self._last_daily_run_date)
        return {
            "is_fetching": self._is_fetching,
            "current_trigger": self._current_trigger,
            "last_fetched_at": last_at,
            "on_startup_enabled": bool(ar.get("on_startup_enabled", True)),
            "on_startup_stale_hours": ar.get("on_startup_stale_hours", 12),
            "in_app_enabled": bool(ar.get("in_app_enabled", False)),
            "in_app_mode": ar.get("in_app_mode", "daily"),
            "in_app_daily_time": ar.get("in_app_daily_time", "20:00"),
            "in_app_interval_hours": ar.get("in_app_interval_hours", 6),
            "next_in_app_run": next_in_app,
            "last_auto_note": self._last_auto_note,
        }
