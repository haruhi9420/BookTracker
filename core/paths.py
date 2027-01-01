"""執行路徑解析：同時相容 Python 開發模式與 PyInstaller 打包後的 .exe 模式（v5.1.13 全路徑唯一真相源）。"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path
from typing import Dict, List, Optional


def get_app_root() -> Path:
    """
    回傳應用程式外部根目錄（放置 config.json、scrapers/、data/、gas/、exports/、logs/ 的位置）。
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
    統一備份收容目錄（v5.1.12+ 唯一對口）：
    - data/backups/         : 每日與自訂結構化備份包（.db.zip / .zip / .btenc）
    - data/backups/db/      : SQLite Schema 升級前／一鍵恢復覆寫前自動備份 .bak
    - data/backups/sheets/  : 全表重寫前本機 JSON 快照
    - data/backups/config/  : 設定檔覆寫前備份與舊版 config.legacy.json 歸檔
    """
    base = (Path(data_dir) if data_dir is not None else get_data_dir()) / "backups"
    cat = str(category or "").strip().lower()
    target = (base / cat) if cat else base
    target.mkdir(parents=True, exist_ok=True)
    return target


def get_cache_dir(category: str = "", data_dir: Optional[Path] = None) -> Path:
    """
    統一暫存快取收容目錄（v5.1.12+ 唯一對口，可隨時安全清除重抓）：
    - data/cache/scrapers/  : 書店詳情與封面解析暫存檔
    """
    base = (Path(data_dir) if data_dir is not None else get_data_dir()) / "cache"
    cat = str(category or "").strip().lower()
    target = (base / cat) if cat else base
    target.mkdir(parents=True, exist_ok=True)
    return target


def get_exports_dir() -> Path:
    """統一手動匯出目錄（Excel、ICS、乾淨分享包）。"""
    d = get_app_root() / "exports"
    d.mkdir(parents=True, exist_ok=True)
    return d


def get_logs_dir() -> Path:
    d = get_app_root() / "logs"
    d.mkdir(parents=True, exist_ok=True)
    return d


def get_config_path() -> Path:
    return get_app_root() / "config.json"


def tidy_legacy_data_files(data_dir: Optional[Path] = None) -> Dict[str, List[str]]:
    """
    v5.1.13 啟動自動無痛歸位（零刪除、不覆蓋較新目標）：
    - data/{cover_cache.json, *_detail_cache.json} → data/cache/scrapers/
    - data/booktracker.db.pre_*.bak                → data/backups/db/
    """
    base = Path(data_dir) if data_dir is not None else get_data_dir()
    moved: Dict[str, List[str]] = {"cache": [], "db_backups": []}
    if not base.exists() or not base.is_dir():
        return moved

    scraper_cache_dir = get_cache_dir("scrapers", data_dir=base)
    db_bak_dir = get_backups_dir("db", data_dir=base)

    for fp in sorted(base.iterdir()):
        if not fp.is_file():
            continue
        name = fp.name
        if name == "cover_cache.json" or name.endswith("_detail_cache.json"):
            dst = scraper_cache_dir / name
            try:
                if not dst.exists():
                    shutil.move(str(fp), str(dst))
                    moved["cache"].append(name)
            except OSError:
                pass
        elif name.startswith("booktracker.db.pre_") and name.endswith(".bak"):
            dst = db_bak_dir / name
            try:
                if not dst.exists():
                    shutil.move(str(fp), str(dst))
                    moved["db_backups"].append(name)
            except OSError:
                pass

    return moved
