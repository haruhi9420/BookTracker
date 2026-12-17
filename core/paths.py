"""執行路徑解析：同時相容 Python 開發模式與 PyInstaller 打包後的 .exe 模式。"""

from __future__ import annotations

import sys
from pathlib import Path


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
    d = get_app_root() / "data"
    d.mkdir(parents=True, exist_ok=True)
    return d


def get_logs_dir() -> Path:
    d = get_app_root() / "logs"
    d.mkdir(parents=True, exist_ok=True)
    return d


def get_config_path() -> Path:
    return get_app_root() / "config.json"
