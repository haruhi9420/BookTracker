"""
外附書店爬蟲模組動態載入器。
執行時從外部 scrapers/ 資料夾即時載入所有 .py 模組，
因此網站改版時只需修改外部 .py 檔即可立即生效，完全不用重新編譯 .exe。
"""

from __future__ import annotations

import importlib.util
import sys
import threading
import traceback
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Any, Dict, List, Optional, Tuple

from core.paths import get_scrapers_dir


@dataclass
class LoadedDoujinScraper:
    store_id: str
    store_name: str
    file_path: Path
    module: Optional[ModuleType]
    scraper: Any = None
    version: str = "1.0.0"
    description: str = ""
    load_error: str = ""
    mtime_ns: int = 0

    def to_meta(self) -> Dict[str, Any]:
        return {
            "store_id": self.store_id,
            "store_name": self.store_name,
            "file_name": self.file_path.name,
            "file_path": str(self.file_path),
            "version": self.version,
            "description": self.description,
            "load_error": self.load_error,
            "ok": self.module is not None and not self.load_error,
        }


_DOUJIN_CACHE_LOCK = threading.Lock()
_DOUJIN_CACHE: Dict[str, LoadedDoujinScraper] = {}


def get_doujin_scrapers_dir() -> Path:
    return get_scrapers_dir() / "doujin"


def load_doujin_scrapers(force_reload: bool = False) -> List[LoadedDoujinScraper]:
    """掃描並動態載入 scrapers/doujin/ 內所有同人爬蟲模組（依 mtime 自動偵測熱更新，免重包 EXE）。"""
    d_dir = get_doujin_scrapers_dir()
    if not d_dir.exists():
        # 若執行時期外部目錄尚未建立，退回專案內建 scrapers/doujin
        fallback = Path(__file__).resolve().parents[1] / "scrapers" / "doujin"
        if fallback.exists():
            d_dir = fallback
        else:
            d_dir.mkdir(parents=True, exist_ok=True)

    loaded: List[LoadedDoujinScraper] = []
    with _DOUJIN_CACHE_LOCK:
        for py_file in sorted(d_dir.glob("*.py")):
            if py_file.name.startswith("_"):
                continue
            try:
                mtime_ns = py_file.stat().st_mtime_ns
            except Exception:
                mtime_ns = 0
            cache_key = str(py_file.resolve())
            cached = _DOUJIN_CACHE.get(cache_key)
            if cached is not None and not force_reload and cached.mtime_ns == mtime_ns and cached.module is not None:
                loaded.append(cached)
                continue

            mod_name = f"booktracker_ext_doujin_scraper_{py_file.stem}"
            try:
                if mod_name in sys.modules:
                    del sys.modules[mod_name]
                spec = importlib.util.spec_from_file_location(mod_name, str(py_file))
                if spec is None or spec.loader is None:
                    raise RuntimeError(f"無法建立同人爬蟲模組規格：{py_file}")
                mod = importlib.util.module_from_spec(spec)
                sys.modules[mod_name] = mod
                spec.loader.exec_module(mod)

                scraper_obj = getattr(mod, "SCRAPER", None)
                store_id = str(getattr(mod, "STORE_ID", getattr(scraper_obj, "STORE_ID", py_file.stem)))
                store_name = str(getattr(mod, "STORE_NAME", getattr(scraper_obj, "STORE_NAME", store_id)))
                version = str(
                    getattr(
                        mod,
                        "SCRAPER_VERSION",
                        getattr(mod, "VERSION", getattr(scraper_obj, "SCRAPER_VERSION", "1.0.0")),
                    )
                )
                description = str(getattr(mod, "DESCRIPTION", getattr(scraper_obj, "DESCRIPTION", "")))
                if not callable(getattr(mod, "parse_detail_html", None)) and not callable(
                    getattr(scraper_obj, "parse_detail_html", None)
                ):
                    raise AttributeError("同人爬蟲模組缺少必要函式 parse_detail_html(html, product_id)")

                item = LoadedDoujinScraper(
                    store_id=store_id,
                    store_name=store_name,
                    file_path=py_file,
                    module=mod,
                    scraper=scraper_obj or mod,
                    version=version,
                    description=description,
                    mtime_ns=mtime_ns,
                )
                _DOUJIN_CACHE[cache_key] = item
                loaded.append(item)
            except Exception as exc:
                item = LoadedDoujinScraper(
                    store_id=py_file.stem,
                    store_name=py_file.stem,
                    file_path=py_file,
                    module=None,
                    scraper=None,
                    load_error=f"{type(exc).__name__}: {exc}\n{traceback.format_exc(limit=3)}",
                    mtime_ns=mtime_ns,
                )
                _DOUJIN_CACHE[cache_key] = item
                loaded.append(item)
    return loaded


def get_doujin_scraper(store_id: str, force_reload: bool = False) -> Optional[Any]:
    """依 store_id（如 'melonbooks' / 'toranoana'）取得已載入的同人爬蟲實例。"""
    target = str(store_id or "").strip().lower()
    if not target:
        return None
    for item in load_doujin_scrapers(force_reload=force_reload):
        if item.store_id.lower() == target and item.scraper is not None and not item.load_error:
            return item.scraper
    return None


@dataclass
class LoadedScraper:
    store_id: str
    store_name: str
    file_path: Path
    module: Optional[ModuleType]
    enabled: bool = True
    load_error: str = ""
    supports_search: bool = False
    supports_html_import: bool = False
    version: str = "1.0"
    description: str = ""

    def to_meta(self) -> Dict[str, Any]:
        return {
            "store_id": self.store_id,
            "store_name": self.store_name,
            "file_name": self.file_path.name,
            "file_path": str(self.file_path),
            "enabled": self.enabled,
            "load_error": self.load_error,
            "supports_search": self.supports_search,
            "supports_html_import": self.supports_html_import,
            "version": self.version,
            "description": self.description,
        }


def load_external_scrapers(enabled_map: Optional[Dict[str, bool]] = None) -> List[LoadedScraper]:
    """掃描並動態重新載入 scrapers/ 內所有非底線開頭的 .py 檔。"""
    scrapers_dir = get_scrapers_dir()
    scrapers_dir.mkdir(parents=True, exist_ok=True)
    enabled_map = enabled_map or {}

    loaded: List[LoadedScraper] = []
    for py_file in sorted(scrapers_dir.glob("*.py")):
        if py_file.name.startswith("_"):
            continue
        mod_name = f"booktracker_ext_scraper_{py_file.stem}"
        try:
            # 每次重載清除快取，確保使用者改完外部 .py 檔免重啟即可生效
            if mod_name in sys.modules:
                del sys.modules[mod_name]
            spec = importlib.util.spec_from_file_location(mod_name, str(py_file))
            if spec is None or spec.loader is None:
                raise RuntimeError(f"無法建立模組規格：{py_file}")
            mod = importlib.util.module_from_spec(spec)
            sys.modules[mod_name] = mod
            spec.loader.exec_module(mod)

            store_id = str(getattr(mod, "STORE_ID", py_file.stem))
            store_name = str(getattr(mod, "STORE_NAME", store_id))
            version = str(getattr(mod, "VERSION", "1.0"))
            description = str(getattr(mod, "DESCRIPTION", ""))
            if not hasattr(mod, "fetch_new_books"):
                raise AttributeError("模組缺少必要函式 fetch_new_books(categories, limit, config)")

            loaded.append(
                LoadedScraper(
                    store_id=store_id,
                    store_name=store_name,
                    file_path=py_file,
                    module=mod,
                    enabled=enabled_map.get(store_id, True),
                    supports_search=callable(getattr(mod, "search_book", None)),
                    supports_html_import=callable(getattr(mod, "parse_local_html", None)),
                    version=version,
                    description=description,
                )
            )
        except Exception as exc:
            loaded.append(
                LoadedScraper(
                    store_id=py_file.stem,
                    store_name=py_file.stem,
                    file_path=py_file,
                    module=None,
                    enabled=False,
                    load_error=f"{type(exc).__name__}: {exc}\n{traceback.format_exc(limit=3)}",
                )
            )
    return loaded
