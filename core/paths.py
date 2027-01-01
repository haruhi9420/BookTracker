"""執行路徑解析：同時相容 Python 開發模式與 PyInstaller 打包後的 .exe 模式。"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Optional


def get_app_root() -> Path:
    """
    回傳應用程式外部根目錄（放置 config.json、scrapers/、data/、gas/ 的位置）。
    - PyInstaller 打包後：指向 BookTracker.exe 所在的資料夾（非 _internal / _MEIPASS）
    - 開發執行模式：指向 BookTracker 專案根目錄
    """
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def get_bundle_root() -> Path:
    """回傳內建靜態資源（如 web/ 前端檔案）目錄。"""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS)
    return Path(__file__).resolve().parent.parent


def get_scrapers_dir() -> Path:
    return get_app_root() / "scrapers"


def get_data_dir() -> Path:
    """唯一使用者個人資料總根目錄（data/，發布與乾淨分享包一刀切排除）。"""
    d = get_app_root() / "data"
    d.mkdir(parents=True, exist_ok=True)
    return d


def get_backups_dir(category: str = "", data_dir: Optional[Path] = None) -> Path:
    """
    統一備份收容目錄（v5.1.12 規範）：
    - data/backups/db/      : SQLite Schema 升級前自動備份 .bak
    - data/backups/sheets/  : 全表重寫前本機 JSON 快照
    - data/backups/config/  : 舊版設定歸檔
    """
    base = (Path(data_dir) if data_dir is not None else get_data_dir()) / "backups"
    cat = str(category or "").strip().lower()
    target = (base / cat) if cat else base
    target.mkdir(parents=True, exist_ok=True)
    return target


def get_cache_dir(category: str = "", data_dir: Optional[Path] = None) -> Path:
    """
    統一暫存快取收容目錄（v5.1.12 規範，可隨時安全清除重抓）：
    - data/cache/scrapers/  : 書店詳情與封面解析暫存檔
    """
    base = (Path(data_dir) if data_dir is not None else get_data_dir()) / "cache"
    cat = str(category or "").strip().lower()
    target = (base / cat) if cat else base
    target.mkdir(parents=True, exist_ok=True)
    return target


def get_logs_dir() -> Path:
    d = get_app_root() / "logs"
    d.mkdir(parents=True, exist_ok=True)
    return d


def get_config_path() -> Path:
    return get_app_root() / "config.json"
