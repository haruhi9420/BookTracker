"""
外附同人／收藏站點爬蟲標準介面（scrapers/doujin/__init__.py）。
打包時會連同 scrapers/ 完整複製到 BookTracker.exe 同層目錄，
哈密瓜／虎之穴頁面改版時，只需替換對應 .py 檔即可即時生效，無需重包 EXE。
"""

from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional


class DoujinScraperBase:
    """所有同人書店爬蟲模組共用介面基底類別。"""

    STORE_ID: str = ""
    STORE_NAME: str = ""
    SCRAPER_VERSION: str = "1.0.0"
    DESCRIPTION: str = ""

    def sanitize_cover_url(self, url: str) -> str:
        return str(url or "").strip()

    def parse_detail_html(
        self,
        html: str,
        product_id: str = "",
        *,
        commercial_overrides: Optional[Iterable[str]] = None,
    ) -> Dict[str, Any]:
        raise NotImplementedError

    def parse_circle_profile(self, html: str, circle_id: str = "") -> Dict[str, Any]:
        return {
            "circle_id": str(circle_id or ""),
            "authors": [],
            "pixiv_url": "",
            "twitter_url": "",
            "site_url": "",
        }

    def parse_circle_works(self, html: str) -> List[Dict[str, Any]]:
        return []

    def lookup_circle_meta(
        self,
        circle_name: str,
        circle_id: str = "",
        *,
        headers: Optional[Dict[str, str]] = None,
        timeout: int = 14,
    ) -> Dict[str, Any]:
        return {}


__all__ = ["DoujinScraperBase"]
