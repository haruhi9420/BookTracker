"""
外附同人爬蟲模組：メロンブックス（Melonbooks / 哈密瓜）。
支援熱抽換：網站改版時直接編輯本檔即可生效，免重新編譯 BookTracker.exe。
"""

from __future__ import annotations

from collections import Counter
import re
from typing import Any, Dict, Iterable, List, Optional, Set
from urllib.parse import quote

import requests
from bs4 import BeautifulSoup

from core.cover_vault import sanitize_melonbooks_cover_url
from core.rules.doujin import (
    clean_circle_name,
    is_commercial_imprint_name,
    normalize_doujin_key,
    split_author_names,
    strip_jp_furigana_paren,
)
from scrapers.doujin import DoujinScraperBase

STORE_ID = "melonbooks"
STORE_NAME = "メロンブックス（哈密瓜）"
SCRAPER_VERSION = "1.0.0"
VERSION = SCRAPER_VERSION
DESCRIPTION = "解析哈密瓜商品詳情頁、社團主頁、社團作品清單與無遮罩封面網址"


class MelonbooksScraper(DoujinScraperBase):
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
        """精準解析哈密瓜商品詳情頁：嚴格區分 サークル名 vs 出版社／レーベル，僅抓取 .item-img 商品主圖。"""
        soup = BeautifulSoup(html or "", "html.parser")
        circle_name = ""
        melon_circle_id = ""
        publisher = ""
        label_name = ""
        authors: List[str] = []
        release_date = ""

        for tr in soup.select("table tr"):
            th = tr.find("th")
            td = tr.find("td")
            if not th or not td:
                continue
            th_t = th.get_text(" ", strip=True)
            td_t = td.get_text(" ", strip=True)
            if not th_t or not td_t:
                continue
            if "サークル名" in th_t:
                a = td.find("a", href=re.compile(r"circle_id=\d+", re.I))
                if a:
                    mc = re.search(r"circle_id=(\d+)", str(a.get("href") or ""), re.I)
                    if mc:
                        melon_circle_id = mc.group(1)
                    circle_name = clean_circle_name(a.get_text(" ", strip=True))
                else:
                    circle_name = clean_circle_name(td_t)
            elif "出版社" in th_t:
                a = td.find("a")
                publisher = clean_circle_name(a.get_text(" ", strip=True) if a else td_t)
            elif "レーベル" in th_t:
                a = td.find("a")
                label_name = clean_circle_name(a.get_text(" ", strip=True) if a else td_t)
            elif "作家名" in th_t:
                a_links = td.find_all("a", href=re.compile(r"text_type=author", re.I))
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
        is_commercial = ((not circle_name) and bool(publisher or label_name)) or is_commercial_imprint_name(
            circle_name, comm_ov
        )
        final_pub = publisher or (label_name if is_commercial else "") or (circle_name if is_commercial else "")
        cover_url = ""
        for img in soup.select(".item-img .slider figure img, .item-img figure img, .item-img img"):
            src = str(img.get("src") or img.get("data-src") or "").strip()
            if "resize_image.php" in src or "/packages/" in src:
                cu = self.sanitize_cover_url(src)
                if cu:
                    cover_url = cu
                    break
        if not cover_url:
            og = soup.find("meta", attrs={"property": "og:image"})
            if og and og.get("content"):
                cover_url = self.sanitize_cover_url(str(og.get("content")))

        return {
            "store_id": STORE_ID,
            "product_id": str(product_id or ""),
            "is_commercial": is_commercial,
            "circle_name": "" if is_commercial else circle_name,
            "melon_circle_id": "" if is_commercial else melon_circle_id,
            "publisher": final_pub,
            "authors": split_author_names(authors),
            "release_date": release_date,
            "cover_url": cover_url,
        }

    def parse_circle_profile(self, html: str, circle_id: str = "") -> Dict[str, Any]:
        """解析哈密瓜社團主頁 HTML（/circle/index.php?circle_id=...）。"""
        soup = BeautifulSoup(html or "", "html.parser")
        profile_authors: List[str] = []
        pixiv_url = ""
        twitter_url = ""
        site_url = ""

        for tr in soup.select("table tr"):
            th = tr.find("th")
            td = tr.find("td")
            if not th or not td:
                continue
            th_t = th.get_text(" ", strip=True)
            td_t = td.get_text(" ", strip=True)
            if any(k in th_t for k in ("ペンネーム", "作家")):
                if td_t and td_t != "-":
                    for seg in re.split(r"[,，、/\n;；|｜]+", td_t):
                        cleaned = strip_jp_furigana_paren(seg)
                        profile_authors.extend(split_author_names(cleaned))
            for a in td.find_all("a", href=True):
                href = str(a.get("href") or "").strip()
                if not href.startswith("http"):
                    continue
                hl = href.lower()
                if ("pixiv.net" in hl or "pixiv.me" in hl) and not pixiv_url:
                    pixiv_url = href
                elif ("twitter.com" in hl or "x.com" in hl) and not twitter_url:
                    twitter_url = href
                elif "ホームページ" in th_t and not site_url:
                    site_url = href
            if not pixiv_url and ("pixiv.net" in td_t.lower() or "pixiv.me" in td_t.lower()):
                mp = re.search(r"https?://[^\s<>\"']+", td_t)
                if mp:
                    pixiv_url = mp.group(0)
            if not twitter_url and ("twitter.com" in td_t.lower() or "x.com" in td_t.lower()):
                mt = re.search(r"https?://[^\s<>\"']+", td_t)
                if mt:
                    twitter_url = mt.group(0)
            if not site_url and "ホームページ" in th_t and td_t.startswith("http"):
                ms = re.search(r"https?://[^\s<>\"']+", td_t)
                if ms:
                    site_url = ms.group(0)

        final_authors = split_author_names(profile_authors)
        if not final_authors:
            freq: Counter = Counter()
            display_by_key: Dict[str, str] = {}
            for a in soup.select('a[href*="text_type=author"]'):
                for nm in split_author_names(strip_jp_furigana_paren(a.get_text(" ", strip=True))):
                    ak = normalize_doujin_key(nm)
                    if not ak:
                        continue
                    freq[ak] += 1
                    if ak not in display_by_key:
                        display_by_key[ak] = nm
            if freq:
                ranked = freq.most_common(6)
                multi = [display_by_key[k] for k, cnt in ranked if cnt >= 2][:3]
                final_authors = multi if multi else [display_by_key[k] for k, _ in ranked[:2]]

        return {
            "melon_circle_id": re.sub(r"[^\d]", "", str(circle_id or "")),
            "authors": final_authors,
            "pixiv_url": pixiv_url,
            "twitter_url": twitter_url,
            "site_url": site_url,
        }

    def parse_circle_works(self, html: str) -> List[Dict[str, Any]]:
        """解析哈密瓜社團主頁／搜尋頁作品卡片清單與無遮罩封面網址。"""
        soup = BeautifulSoup(html or "", "html.parser")
        works: List[Dict[str, Any]] = []
        seen_pid: Set[str] = set()
        for li in soup.select("li"):
            a = li.select_one('a[href*="product_id="]')
            if not a:
                continue
            href = str(a.get("href") or "")
            pm = re.search(r"product_id=(\d+)", href, re.I)
            if not pm:
                continue
            pid = pm.group(1)
            if pid in seen_pid:
                continue
            title_el = li.select_one(".item-name, .product_title, p.title")
            title = (title_el or a).get_text(" ", strip=True)
            if not title:
                continue
            img = li.select_one("img")
            raw_src = str((img.get("data-src") or img.get("src") or "") if img else "").strip()
            cover_url = self.sanitize_cover_url(raw_src)
            seen_pid.add(pid)
            works.append(
                {
                    "store": STORE_ID,
                    "product_id": pid,
                    "title": title,
                    "url": f"https://www.melonbooks.co.jp/detail/detail.php?product_id={pid}",
                    "cover_url": cover_url,
                }
            )
        return works

    def lookup_circle_meta(
        self,
        circle_name: str,
        circle_id: str = "",
        *,
        headers: Optional[Dict[str, str]] = None,
        timeout: int = 14,
    ) -> Dict[str, Any]:
        """透過哈密瓜社團搜尋（text_type=circle）與社團主頁反查繪師、circle_id、社群連結與作品清單。"""
        cname = clean_circle_name(circle_name)
        cid = re.sub(r"[^\d]", "", str(circle_id or ""))
        if not cname and not cid:
            return {}
        hdrs = dict(headers or {})
        hdrs.setdefault(
            "User-Agent",
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
        )
        hdrs.setdefault("Referer", "https://www.melonbooks.co.jp/")
        hdrs["Accept"] = "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"

        if not cid and cname:
            try:
                search_url = (
                    "https://www.melonbooks.co.jp/search/search.php"
                    f"?mode=search&search_disp=&category_id=0&text_type=circle&name={quote(cname)}"
                )
                rs = requests.get(search_url, headers=hdrs, timeout=timeout, allow_redirects=True)
                if rs.status_code == 200 and rs.text:
                    soup = BeautifulSoup(rs.text, "html.parser")
                    want_k = normalize_doujin_key(cname)
                    exact_counts: Counter = Counter()
                    for a in soup.select('a[href*="circle_id="]'):
                        m_id = re.search(r"circle_id=(\d+)", str(a.get("href") or ""), re.I)
                        if not m_id:
                            continue
                        a_txt = clean_circle_name(a.get_text(" ", strip=True))
                        if normalize_doujin_key(a_txt) == want_k:
                            exact_counts[m_id.group(1)] += 1
                    if exact_counts:
                        cid = exact_counts.most_common(1)[0][0]
            except Exception:
                pass

        if not cid:
            return {}

        try:
            c_url = f"https://www.melonbooks.co.jp/circle/index.php?circle_id={cid}"
            rc = requests.get(c_url, headers=hdrs, timeout=timeout, allow_redirects=True)
            if rc.status_code == 200 and rc.text:
                parsed = self.parse_circle_profile(rc.text, circle_id=cid)
                parsed["circle_name"] = cname
                parsed["works"] = self.parse_circle_works(rc.text)
                return parsed
        except Exception:
            pass
        return {"melon_circle_id": cid, "circle_name": cname, "authors": [], "works": []}


SCRAPER = MelonbooksScraper()

parse_detail_html = SCRAPER.parse_detail_html
parse_circle_profile = SCRAPER.parse_circle_profile
parse_circle_works = SCRAPER.parse_circle_works
lookup_circle_meta = SCRAPER.lookup_circle_meta
sanitize_cover_url = SCRAPER.sanitize_cover_url
