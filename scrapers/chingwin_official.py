"""
青文出版社官網外掛爬蟲模組（scrapers/chingwin_official.py）
============================================================
搶先抓取青文官方「每月預定出書表」與官網商城「漫畫／輕小說（含預購品）」，
並並發補齊詳情頁精準出版日期、13 碼 ISBN／471 條碼、日文原書名（供 AniList 補圖）、
作家、分級（限制級）與書系官方分類。
網站若改版時直接編輯本檔，無須重新打包 BookTracker.exe！
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
import re
from typing import Any, Dict, List, Optional
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup
from core.analytics import extract_genre_tags

STORE_ID = "chingwin_official"
STORE_NAME = "青文官網"
VERSION = "1.0.0"
DESCRIPTION = "青文官方每月預定出書表＋官網預購與最新上架（含日文原名與 ISBN）"
SUPPORTS_SEARCH = False
SUPPORTS_HTML_IMPORT = False

BASE_URL = "https://www.ching-win.com.tw/"
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "zh-TW,zh;q=0.9",
    "Referer": BASE_URL,
}

_BAD_IMG_WORDS = ("logo", "taiwan.jpg", "icon", "banner", "default", "loading")


def _clean_date(raw: str) -> str:
    m = re.search(r"(20\d{2})[/-](\d{1,2})[/-](\d{1,2})", str(raw or ""))
    if not m:
        return ""
    return f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"


def _clean_title(raw: str) -> str:
    s = str(raw or "").strip()
    s = re.sub(r"^\s*[\(（【\[]?\s*預購\s*[\)）】\]]?\s*", "", s)
    s = re.sub(r"^\s*輕小說\s+", "", s)
    s = re.sub(r"※.*$", "", s)
    return re.sub(r"\s+", " ", s).strip()


def _infer_category(raw_cat: str, title: str, url: str = "") -> str:
    txt = f"{raw_cat} {title}"
    if "小說" in txt or "文庫" in txt or "/product-detail/4" in url:
        return "輕小說"
    return "漫畫"


def _fetch_detail(url: str) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    if not url:
        return out
    try:
        r = requests.get(url, headers=HEADERS, timeout=10)
        if r.status_code != 200:
            return out
        soup = BeautifulSoup(r.text, "lxml")
        main = soup.select_one(".article-main") or soup
        txt = main.get_text(" ", strip=True)

        # 標題與日文原書名
        h1 = main.select_one("h1.title") or soup.select_one("h1")
        if h1:
            t_clean = _clean_title(h1.get_text(" ", strip=True))
            if t_clean:
                out["title"] = t_clean
            # 青文詳情頁 h1 後方常緊接日文原書名（h2 / p / .subtitle）
            sib = h1.find_next_sibling()
            if sib:
                st = sib.get_text(" ", strip=True)
                if st and len(st) <= 120 and not any(k in st for k in ("產品編號", "分享", "作家", "定價", "NT$")):
                    if re.search(r"[\u3040-\u30ff\uac00-\ud7af]", st):
                        out["original_name"] = st

        # 作者與繪者
        m_au = re.search(r"作家[：:]\s*(.+?)(?=\s*(?:繪者[：:]|插畫[：:]|譯者[：:]|集數[：:]|包裝[：:]|級別[：:]|開本[：:]|出版日期[：:]|ISBN[：:]|定價|$))", txt)
        if m_au:
            out["author"] = re.sub(r"\s+", " ", m_au.group(1)).strip()
        m_il = re.search(r"(?:繪者|插畫|繪師)[：:]\s*(.+?)(?=\s*(?:作家[：:]|作者[：:]|譯者[：:]|集數[：:]|包裝[：:]|級別[：:]|開本[：:]|出版日期[：:]|ISBN[：:]|定價|$))", txt)
        if m_il:
            out["illustrator"] = re.sub(r"\s+", " ", m_il.group(1)).strip()

        # 出版日期（若缺則退回預購到貨時間）
        m_date = re.search(r"出版日期[：:]\s*(20\d{2}[/-]\d{1,2}[/-]\d{1,2})", txt)
        if not m_date:
            m_date = re.search(r"(?:到貨時間|上市日期)[：:]\s*(20\d{2}[/-]\d{1,2}[/-]\d{1,2})", txt)
        if m_date:
            out["publish_date"] = _clean_date(m_date.group(1))

        # ISBN / EAN
        m_isbn = re.search(r"(?:ISBN|EAN|條碼)[：:\s]*((?:97[89]|471)[0-9Xx\-]{10,16})", txt, re.I)
        if m_isbn:
            digits = re.sub(r"[^0-9Xx]", "", m_isbn.group(1)).upper()
            if len(digits) in (10, 13):
                out["isbn"] = digits

        # 定價與優惠價
        m_lp = re.search(r"定價\s*NT\$\s*([\d,]+)", txt)
        if m_lp:
            out["list_price"] = int(m_lp.group(1).replace(",", ""))
        m_sp = re.search(r"優惠價\s*NT\$\s*([\d,]+)", txt)
        if m_sp:
            out["sale_price"] = int(m_sp.group(1).replace(",", ""))

        # 分級（限 / 限制級）與所屬書系官方分類（避免誤抓全站導覽列）
        m_rate = re.search(r"級別[：:]\s*(\S+)", txt)
        is_restr = bool(m_rate and ("限" in m_rate.group(1) or "18" in m_rate.group(1)))
        bc = soup.select_one(".breadcrumb, .breadcrumbs, ul.path, .path")
        bc_txt = bc.get_text(" ", strip=True) if bc else ""
        if len(bc_txt) > 120:
            bc_txt = ""
        tags = extract_genre_tags(raw_genre_path=bc_txt, is_restricted=is_restr)
        if tags:
            out["genre_tags"] = tags
            out["raw_genre"] = f"青文:{bc_txt[:40]}" if bc_txt else "青文官網"
            if is_restr:
                out["is_restricted"] = True

        # 封面圖片（優先 /prodpic/ 主圖或 og:image，排除國旗與網站 icon）
        img_url = ""
        og = soup.select_one("meta[property='og:image']")
        if og and og.get("content") and "/prodpic/" in og.get("content"):
            img_url = og.get("content").strip()
        if not img_url:
            for img in soup.select("img"):
                src = (img.get("data-src") or img.get("src") or "").strip()
                if "/prodpic/" in src and "recommend-pic" not in (img.get("class") or []):
                    img_url = urljoin(BASE_URL, src)
                    break
        if img_url:
            out["image_url"] = urljoin(BASE_URL, img_url)
    except Exception:
        pass
    return out


def _scrape_monthly_schedules(categories: List[str], limit: int) -> List[Dict[str, Any]]:
    """從 /about-news/ 抓取最新 1～2 期《青文出版社》YYYY年MM月預定出書表。"""
    books: List[Dict[str, Any]] = []
    try:
        r = requests.get(urljoin(BASE_URL, "/about-news/"), headers=HEADERS, timeout=12)
        r.raise_for_status()
        soup = BeautifulSoup(r.text, "lxml")

        news_urls: List[str] = []
        seen_news = set()
        for a in soup.select("a[href*='about-news-detail']"):
            txt = a.get_text(" ", strip=True)
            href = urljoin(BASE_URL, a.get("href") or "")
            if href in seen_news:
                continue
            if "預定出書表" in txt and "青文出版社" in txt and "電子書" not in txt:
                seen_news.add(href)
                news_urls.append(href)
            if len(news_urls) >= 2:
                break

        for nurl in news_urls:
            nr = requests.get(nurl, headers=HEADERS, timeout=12)
            if nr.status_code != 200:
                continue
            nsoup = BeautifulSoup(nr.text, "lxml")
            # 從文章標題推斷出書年月（作為詳情頁若無日期時的保底）
            h_txt = nsoup.get_text(" ", strip=True)[:300]
            m_ym = re.search(r"(20\d{2})\s*年\s*(\d{1,2})\s*月", h_txt)
            fallback_date = f"{m_ym.group(1)}-{int(m_ym.group(2)):02d}-15" if m_ym else ""

            for row in nsoup.select(".tagtable-tr"):
                cells = row.select(".tagtable-td")
                if len(cells) < 3:
                    continue
                kv: Dict[str, str] = {}
                href = ""
                for cell in cells:
                    sub = cell.select_one(".tagtable-subtitle")
                    key = sub.get_text(strip=True).rstrip("：:") if sub else ""
                    val = cell.get_text(" ", strip=True)
                    if sub:
                        val = val.replace(sub.get_text(strip=True), "", 1).strip()
                    if key:
                        kv[key] = val
                    a_tag = cell.select_one("a[href*='product-detail']")
                    if a_tag and not href:
                        href = urljoin(BASE_URL, a_tag.get("href") or "")

                raw_title = kv.get("書名", "").strip()
                if not raw_title or raw_title == "書名":
                    continue
                raw_cat = kv.get("類別", "")
                imprint = kv.get("書系", "")
                cat = _infer_category(f"{raw_cat} {imprint}", raw_title, href)
                if categories and cat not in categories:
                    continue

                price_m = re.search(r"(\d{2,5})", kv.get("定價", ""))
                list_price = int(price_m.group(1)) if price_m else None
                tags = extract_genre_tags(raw_genre_path=raw_cat, series_imprint=imprint)

                books.append({
                    "title": _clean_title(raw_title),
                    "author": kv.get("作者", "").strip(),
                    "publisher": "青文",
                    "category": cat,
                    "publish_date": fallback_date,
                    "list_price": list_price,
                    "sale_price": None,
                    "store": STORE_NAME,
                    "url": href,
                    "image_url": "",
                    "isbn": "",
                    "raw_genre": f"青文書系:{imprint}" if imprint else "",
                    "genre_tags": tags,
                })
                if len(books) >= limit:
                    break
    except Exception:
        pass
    return books


def _scrape_store_listing(path: str, category: str, limit: int) -> List[Dict[str, Any]]:
    books: List[Dict[str, Any]] = []
    r = requests.get(urljoin(BASE_URL, path), headers=HEADERS, timeout=14)
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "lxml")

    seen = set()
    for a in soup.select("a[href*='/product-detail/']"):
        href = urljoin(BASE_URL, a.get("href") or "")
        if href in seen:
            continue
        card = a.find_parent(["li", "div", "article"]) or a.parent
        card_txt = card.get_text(" ", strip=True) if card else a.get_text(" ", strip=True)
        raw_title = a.get_text(" ", strip=True)
        if not raw_title or len(raw_title) < 2:
            # 可能是包住圖片的連結，往同張卡片找文字連結
            if card:
                for sub_a in card.select("a[href*='/product-detail/']"):
                    t = sub_a.get_text(" ", strip=True)
                    if len(t) >= 2:
                        raw_title = t
                        break
        title = _clean_title(raw_title)
        if not title or any(bad in title for bad in ("周邊", "壓克力", "掛軸", "抱枕", "滑鼠墊", "立牌")):
            continue

        seen.add(href)
        m_lp = re.search(r"定價\s*NT\$\s*([\d,]+)", card_txt)
        m_sp = re.search(r"優惠價\s*NT\$\s*([\d,]+)", card_txt)
        list_price = int(m_lp.group(1).replace(",", "")) if m_lp else None
        sale_price = int(m_sp.group(1).replace(",", "")) if m_sp else None

        img_url = ""
        if card:
            img = card.select_one("img")
            if img:
                src = (img.get("data-src") or img.get("src") or "").strip()
                if src and not any(b in src.lower() for b in _BAD_IMG_WORDS):
                    img_url = urljoin(BASE_URL, src)

        books.append({
            "title": title,
            "author": "",
            "publisher": "青文",
            "category": category,
            "publish_date": "",
            "list_price": list_price,
            "sale_price": sale_price,
            "store": STORE_NAME,
            "url": href,
            "image_url": img_url,
            "isbn": "",
        })
        if len(books) >= limit:
            break
    return books


def fetch_new_books(
    categories: List[str],
    limit_per_category: int = 40,
    config: Optional[Dict[str, Any]] = None,
    limit: Optional[int] = None,
) -> List[Dict[str, Any]]:
    eff_limit = limit if limit is not None else limit_per_category
    per_cat = max(12, min(eff_limit, 40))
    all_books: List[Dict[str, Any]] = []
    seen_keys = set()

    def _add(item: Dict[str, Any]) -> None:
        key = item.get("url") or f"{item.get('title')}::{item.get('category')}"
        if key in seen_keys:
            return
        seen_keys.add(key)
        all_books.append(item)

    # 1. 先抓最新預定出書表（搶先掌握未來 1 個月排程）
    for b in _scrape_monthly_schedules(categories, limit=per_cat * 2):
        _add(b)

    # 2. 再補官網商城（預購品與最新上架）
    tasks = []
    if not categories or "輕小說" in categories:
        tasks.append(("/products/chingwin/books/novel/?page=1", "輕小說"))
    if not categories or "漫畫" in categories:
        tasks.append(("/products/chingwin/books/comic/?page=1", "漫畫"))

    for path, cat in tasks:
        try:
            for b in _scrape_store_listing(path, cat, limit=per_cat):
                _add(b)
        except Exception:
            continue

    # 3. 並發補抓詳情頁（出版日、ISBN、日文原名、作家、官方分類與封面）
    targets = [b for b in all_books if b.get("url")][: min(len(all_books), 60)]
    if targets:
        with ThreadPoolExecutor(max_workers=8) as ex:
            fut_map = {ex.submit(_fetch_detail, b["url"]): b for b in targets}
            for fut in as_completed(fut_map):
                b = fut_map[fut]
                try:
                    info = fut.result()
                except Exception:
                    continue
                if info.get("publish_date"):
                    b["publish_date"] = info["publish_date"]
                if info.get("isbn"):
                    b["isbn"] = info["isbn"]
                if info.get("original_name"):
                    b["original_name"] = info["original_name"]
                if info.get("author") and not b.get("author"):
                    b["author"] = info["author"]
                if info.get("illustrator") and not b.get("illustrator"):
                    b["illustrator"] = info["illustrator"]
                if info.get("list_price") and not b.get("list_price"):
                    b["list_price"] = info["list_price"]
                if info.get("sale_price") and not b.get("sale_price"):
                    b["sale_price"] = info["sale_price"]
                if info.get("image_url") and not b.get("image_url"):
                    b["image_url"] = info["image_url"]
                if info.get("genre_tags"):
                    merged_tags = sorted(set((b.get("genre_tags") or []) + list(info["genre_tags"])))
                    b["genre_tags"] = merged_tags
                    if not b.get("raw_genre") and info.get("raw_genre"):
                        b["raw_genre"] = info["raw_genre"]
                    if info.get("is_restricted"):
                        b["is_restricted"] = True

    return all_books
