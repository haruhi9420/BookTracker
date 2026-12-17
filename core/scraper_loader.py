"""
外附書店爬蟲模組動態載入器。
執行時從外部 scrapers/ 資料夾即時載入所有 .py 模組，
因此網站改版時只需修改外部 .py 檔即可立即生效，完全不用重新編譯 .exe。
"""

from __future__ import annotations

import importlib.util
import sys
import traceback
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Any, Dict, List, Optional

from core.paths import get_scrapers_dir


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
