"""
外附同人爬蟲模組：とらのあな（Toranoana / 虎之穴）。
支援熱抽換：網站改版時直接編輯本檔即可生效，免重新編譯 BookTracker.exe。
"""

from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Optional

from bs4 import BeautifulSoup

from core.cover_vault import sanitize_melonbooks_cover_url
from core.rules.doujin import (
    clean_circle_name,
    is_commercial_imprint_name,
    split_author_names,
)
from scrapers.doujin import DoujinScraperBase

STORE_ID = "toranoana"
STORE_NAME = "とらのあな（虎之穴）"
SCRAPER_VERSION = "1.0.0"
VERSION = SCRAPER_VERSION
DESCRIPTION = "解析虎之穴商品詳情頁、社團與作家資訊及封面網址"


class ToranoanaScraper(DoujinScraperBase):
    STORE_ID = STORE_ID
    STORE_NAME = STORE_NAME
    SCRAPER_VERSION = SCRAPER_VERSION
    DESCRIPTION = DESCRIPTION

    def sanitize_cover_url(self, url: str) -> str:
        return sanitize_melonbooks_cover_url(url)

    def parse_detail_html(
        self,
        html: str,
        product_id: str = "",
        *,
        commercial_overrides: Optional[Iterable[str]] = None,
    ) -> Dict[str, Any]:
        """精準解析虎之穴商品詳情頁（區分 サークル vs 出版社／メーカー／レーベル）。"""
        soup = BeautifulSoup(html or "", "html.parser")
        circle_name = ""
        tora_circle_id = ""
        publisher = ""
        authors: List[str] = []
        release_date = ""

        for tr in soup.select("table tr"):
            cells = tr.find_all(["th", "td"])
            if len(cells) < 2:
                continue
            th_t = cells[0].get_text(" ", strip=True)
            td = cells[1]
            td_t = td.get_text(" ", strip=True)
            if "サークル" in th_t:
                a = td.find("a", href=re.compile(r"/cot/circle/\d+", re.I))
                if a:
                    mc = re.search(r"/cot/circle/(\d+)", str(a.get("href") or ""), re.I)
                    if mc:
                        tora_circle_id = mc.group(1)
                    circle_name = clean_circle_name(a.get_text(" ", strip=True))
                else:
                    circle_name = clean_circle_name(td_t)
            elif any(k in th_t for k in ("出版社", "メーカー", "レーベル")):
                if not publisher:
                    publisher = clean_circle_name(td_t)
            elif "作家" in th_t:
                a_links = td.find_all("a")
                if a_links:
                    for al in a_links:
                        authors.extend(split_author_names(al.get_text(" ", strip=True)))
                else:
                    authors.extend(split_author_names(td_t))
            elif "発行日" in th_t and not release_date:
                md = re.search(r"(20\d{2}|19\d{2})[/\-年](\d{1,2})[/\-月](\d{1,2})", td_t)
                if md:
                    release_date = f"{md.group(1)}-{int(md.group(2)):02d}-{int(md.group(3)):02d}"

        comm_ov = list(commercial_overrides or [])
        is_commercial = ((not circle_name) and bool(publisher)) or is_commercial_imprint_name(circle_name, comm_ov)
        if is_commercial and not publisher and circle_name:
            publisher = circle_name

        cover_url = ""
        for img in soup.select(".product-detail-image img, .item-img img, img"):
            src = str(img.get("src") or img.get("data-src") or "").strip()
            if "ecdnimg.toranoana.jp" in src:
                cover_url = self.sanitize_cover_url(src)
                if cover_url:
                    break

        return {
            "store_id": STORE_ID,
            "product_id": str(product_id or ""),
            "is_commercial": is_commercial,
            "circle_name": "" if is_commercial else circle_name,
            "tora_circle_id": "" if is_commercial else tora_circle_id,
            "publisher": publisher,
            "authors": split_author_names(authors),
            "release_date": release_date,
            "cover_url": cover_url,
        }

    def parse_circle_profile(self, html: str, circle_id: str = "") -> Dict[str, Any]:
        """解析虎之穴社團頁面基本資訊（作家／社群連結）。"""
        soup = BeautifulSoup(html or "", "html.parser")
        authors: List[str] = []
        pixiv_url = ""
        twitter_url = ""
        site_url = ""
        for a in soup.select('a[href*="/cot/author/"], a[href*="author"]'):
            txt = a.get_text(" ", strip=True)
            if txt:
                authors.extend(split_author_names(txt))
        for a in soup.find_all("a", href=True):
            href = str(a.get("href") or "").strip()
            hl = href.lower()
            if not href.startswith("http"):
                continue
            if ("pixiv.net" in hl or "pixiv.me" in hl) and not pixiv_url:
                pixiv_url = href
            elif ("twitter.com" in hl or "x.com" in hl) and not twitter_url:
                twitter_url = href
        return {
            "tora_circle_id": re.sub(r"[^\d]", "", str(circle_id or "")),
            "authors": split_author_names(authors),
            "pixiv_url": pixiv_url,
            "twitter_url": twitter_url,
            "site_url": site_url,
        }


SCRAPER = ToranoanaScraper()

parse_detail_html = SCRAPER.parse_detail_html
parse_circle_profile = SCRAPER.parse_circle_profile
parse_circle_works = SCRAPER.parse_circle_works
lookup_circle_meta = SCRAPER.lookup_circle_meta
sanitize_cover_url = SCRAPER.sanitize_cover_url
