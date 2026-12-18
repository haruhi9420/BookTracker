"""
東立出版社官網外掛爬蟲模組（scrapers/tongli_official.py）
============================================================
搶先抓取東立官方：
1. 「最新上架（輕小說／漫畫）」並補齊詳情頁出版日期、定價與 13 碼 ISBN；
2. 「東立小說官方 Google 行事曆（tongli.novels@gmail.com .ics）」搶先取得未來 1～3 個月精準預計發售日與官方書系分類（含紫界 BL／華文原創）；
3. 「預定出書表（Search1.aspx）」補齊其餘尚未排上行事曆的預定刊物。
內建 Keep-Alive Session ＋ 20 秒逾時 ＋ 失敗自動重試 2 次，網站若改版時直接編輯本檔即可生效！
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, timedelta
import re
import time
from typing import Any, Dict, List, Optional
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup
from core.analytics import extract_genre_tags

STORE_ID = "tongli_official"
STORE_NAME = "東立官網"
VERSION = "1.1.0"
DESCRIPTION = "東立官方預定出書表＋小說未來行事曆(.ics)＋最新上架（含自動重試與詳情頁 ISBN）"
SUPPORTS_SEARCH = False
SUPPORTS_HTML_IMPORT = False

BASE_URL = "https://www.tongli.com.tw/"
NOVEL_CALENDAR_ICS_URL = (
    "https://calendar.google.com/calendar/ical/"
    "tongli.novels%40gmail.com/public/basic.ics"
)
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Referer": BASE_URL,
}


def _make_session() -> requests.Session:
    sess = requests.Session()
    sess.headers.update(HEADERS)
    return sess


def _get_with_retry(
    sess: requests.Session,
    url: str,
    timeout: int = 20,
    retries: int = 2,
    retry_delay: float = 1.2,
) -> requests.Response:
    last_exc: Optional[Exception] = None
    for attempt in range(retries + 1):
        try:
            r = sess.get(url, timeout=timeout)
            r.raise_for_status()
            return r
        except Exception as exc:
            last_exc = exc
            if attempt < retries:
                time.sleep(retry_delay)
    assert last_exc is not None
    raise last_exc


def _clean_date(raw: str) -> str:
    m = re.search(r"(20\d{2})[/-](\d{1,2})[/-](\d{1,2})", str(raw or ""))
    if not m:
        return ""
    return f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"


def _unfold_ics_lines(raw_text: str) -> List[str]:
    """依 RFC 5545 將折行（CRLF + 空白／Tab）還原為完整單行。"""
    lines: List[str] = []
    for line in str(raw_text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if line.startswith((" ", "\t")) and lines:
            lines[-1] += line[1:]
        else:
            lines.append(line)
    return lines


def _unescape_ics_text(text: str) -> str:
    return (
        str(text or "")
        .replace("\\n", " ")
        .replace("\\N", " ")
        .replace("\\,", ",")
        .replace("\\;", ";")
        .replace("\\\\", "\\")
        .strip()
    )


def _parse_novel_calendar_ics(
    ics_text: str,
    today: Optional[date] = None,
    past_days: int = 14,
    future_days: int = 90,
) -> List[Dict[str, Any]]:
    """解析東立小說官方 Google Calendar .ics，擷取近期與未來 90 天精準發售日與官方書系標籤。"""
    ref_day = today or date.today()
    min_day = ref_day - timedelta(days=past_days)
    max_day = ref_day + timedelta(days=future_days)

    books: List[Dict[str, Any]] = []
    in_event = False
    ev_date = ""
    ev_summary = ""

    for line in _unfold_ics_lines(ics_text):
        if line == "BEGIN:VEVENT":
            in_event = True
            ev_date = ""
            ev_summary = ""
            continue
        if line == "END:VEVENT":
            if in_event and ev_date and ev_summary:
                try:
                    d_obj = date(int(ev_date[:4]), int(ev_date[4:6]), int(ev_date[6:8]))
                except Exception:
                    d_obj = None
                if d_obj and min_day <= d_obj <= max_day:
                    pub_date = d_obj.strftime("%Y-%m-%d")
                    summary = _unescape_ics_text(ev_summary)
                    # 解析官方書系前綴：【輕】、【原輕】、【炫】、【躍】、【紫】、【原紫】等
                    imprint_prefix = ""
                    m_pre = re.match(r"^【([^】]{1,8})】\s*(.+)$", summary)
                    if m_pre:
                        imprint_prefix = m_pre.group(1).strip()
                        title = m_pre.group(2).strip()
                    else:
                        title = summary
                    # 排除明顯非書籍公告（例如休刊、活動）
                    if title and not re.search(r"休刊|公休|展場|簽名會|截稿", title):
                        imprint_hint = ""
                        if "紫" in imprint_prefix:
                            imprint_hint = "紫界"
                        elif "原輕" in imprint_prefix or "原" in imprint_prefix:
                            imprint_hint = "華文原創"
                        elif "炫" in imprint_prefix:
                            imprint_hint = "炫小說"
                        elif "躍" in imprint_prefix:
                            imprint_hint = "躍小說"
                        else:
                            imprint_hint = "輕小說"

                        tags = extract_genre_tags(
                            series_imprint=imprint_hint,
                            raw_genre_path=imprint_hint,
                        )
                        if "原" in imprint_prefix and "華文／原創" not in tags:
                            tags.append("華文／原創")

                        rec: Dict[str, Any] = {
                            "title": title,
                            "author": "",
                            "publisher": "東立",
                            "category": "輕小說",
                            "publish_date": pub_date,
                            "list_price": None,
                            "sale_price": None,
                            "store": STORE_NAME,
                            "url": urljoin(BASE_URL, "NovelIndex/"),
                            "image_url": "",
                            "isbn": "",
                            "note": f"東立小說官方行事曆（{imprint_prefix or '預定出書'}）",
                        }
                        if tags:
                            rec["raw_genre"] = f"東立小說行事曆:{imprint_prefix or imprint_hint}"
                            rec["genre_tags"] = tags
                        books.append(rec)
            in_event = False
            continue

        if not in_event:
            continue
        if line.startswith("DTSTART"):
            m_d = re.search(r":(\d{8})", line)
            if m_d:
                ev_date = m_d.group(1)
        elif line.startswith("SUMMARY"):
            idx = line.find(":")
            if idx >= 0:
                ev_summary = line[idx + 1:].strip()

    books.sort(key=lambda x: x.get("publish_date") or "", reverse=True)
    return books


def _scrape_novel_calendar_ics(sess: requests.Session) -> List[Dict[str, Any]]:
    r = _get_with_retry(sess, NOVEL_CALENDAR_ICS_URL, timeout=15, retries=1, retry_delay=0.8)
    r.encoding = "utf-8"
    return _parse_novel_calendar_ics(r.text)


def _fetch_detail_fields(url: str) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    if not url:
        return out
    try:
        r = requests.get(url, headers=HEADERS, timeout=12)
        if r.status_code != 200:
            return out
        txt = BeautifulSoup(r.text, "lxml").get_text(" ", strip=True)
        m_date = re.search(r"出版日期[：:]\s*(20\d{2}[/-]\d{1,2}[/-]\d{1,2})", txt)
        if m_date:
            out["publish_date"] = _clean_date(m_date.group(1))
        m_isbn = re.search(r"ISBN[：:]\s*([0-9Xx\-]{10,18})", txt)
        if m_isbn:
            digits = re.sub(r"[^0-9Xx]", "", m_isbn.group(1)).upper()
            if len(digits) in (10, 13):
                out["isbn"] = digits
        m_price = re.search(r"(?:新台幣|定價|售價)[：:\s]*(\d{2,5})\s*元?", txt)
        if m_price:
            out["list_price"] = int(m_price.group(1))
        m_ser = re.search(r"(?:系列|書系|分類)[：:]\s*([^\s｜|]{2,20})", txt)
        is_restr = ("限制級" in txt) or ("18禁" in txt)
        imprint = m_ser.group(1).strip() if m_ser else ""
        if "紫界" in txt and "紫界" not in imprint:
            imprint = f"{imprint} 紫界".strip()
        tags = extract_genre_tags(series_imprint=imprint, is_restricted=is_restr)
        if tags:
            out["raw_genre"] = f"東立書系:{imprint}" if imprint else "東立官網"
            out["genre_tags"] = tags
            if is_restr:
                out["is_restricted"] = True
    except Exception:
        pass
    return out


def _scrape_listing_page(sess: requests.Session, path: str, category: str, limit: int) -> List[Dict[str, Any]]:
    books: List[Dict[str, Any]] = []
    r = _get_with_retry(sess, urljoin(BASE_URL, path), timeout=20, retries=2, retry_delay=1.2)
    soup = BeautifulSoup(r.text, "lxml")

    for card in soup.select(".b_package")[:limit]:
        a_tag = card.select_one("a[href*='BooksDetail']") or card.select_one("a[href]")
        href = urljoin(BASE_URL, a_tag.get("href", "")) if a_tag else ""
        img_tag = card.select_one("img")
        img_src = urljoin(BASE_URL, img_tag.get("src", "")) if img_tag and img_tag.get("src") else ""

        parts = [t.strip() for t in card.stripped_strings if t.strip()]
        if not parts:
            continue
        title = parts[0]
        author = ""
        vol_txt = ""
        for p in parts[1:]:
            if re.search(r"第?\s*\d+\s*集|全\s*$", p):
                vol_txt = p
            elif not author:
                author = p
        if vol_txt and vol_txt not in title:
            m_v = re.search(r"(\d+)", vol_txt)
            if m_v and not re.search(rf"(?:^|\D)0*{m_v.group(1)}(?:\D|$)", title):
                title = f"{title}({m_v.group(1)})"

        books.append({
            "title": title,
            "author": author,
            "publisher": "東立",
            "category": category,
            "publish_date": "",
            "list_price": None,
            "sale_price": None,
            "store": STORE_NAME,
            "url": href,
            "image_url": img_src,
            "isbn": "",
        })
    return books


def _scrape_expected_table(sess: requests.Session, categories: List[str], limit: int) -> List[Dict[str, Any]]:
    books: List[Dict[str, Any]] = []
    try:
        r = _get_with_retry(sess, urljoin(BASE_URL, "Search1.aspx?Page=1"), timeout=18, retries=1, retry_delay=1.0)
        soup = BeautifulSoup(r.text, "lxml")
        for tr in soup.select("tr"):
            tds = [td.get_text(" ", strip=True) for td in tr.select("td")]
            if len(tds) < 4:
                continue
            title = tds[0]
            if not title or title in ("書名", "商品名稱"):
                continue
            author = tds[1] if len(tds) > 1 else ""
            series_type = tds[2] if len(tds) > 2 else ""
            cat = "輕小說" if ("小說" in series_type or "炫小說" in series_type) else "漫畫"
            if cat not in categories:
                continue
            price_val: Optional[int] = None
            for col in tds[3:]:
                if re.fullmatch(r"\d{2,5}", col):
                    price_val = int(col)
                    break
            a_tag = tr.select_one("a[href]")
            href = urljoin(BASE_URL, a_tag.get("href", "")) if a_tag else urljoin(BASE_URL, "Search1.aspx?Page=1")
            books.append({
                "title": title,
                "author": author,
                "publisher": "東立",
                "category": cat,
                "publish_date": "",
                "list_price": price_val,
                "sale_price": price_val,
                "store": STORE_NAME,
                "url": href,
                "image_url": "",
                "isbn": "",
                "note": "東立官方預定出書",
            })
            if len(books) >= limit:
                break
    except Exception:
        pass
    return books


def fetch_new_books(
    categories: List[str] | None = None,
    limit_per_category: int = 40,
    config: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    cats = categories or ["輕小說", "漫畫"]
    limit = max(10, min(int(limit_per_category or 40), 48))
    collected: List[Dict[str, Any]] = []
    warnings: List[str] = []
    sess = _make_session()

    if "輕小說" in cats:
        try:
            collected.extend(_scrape_listing_page(sess, "NovelDetail.aspx?page=1&s=1", "輕小說", min(limit, 24)))
        except Exception as exc:
            warnings.append(f"輕小說頁失敗: {exc}")
    if "漫畫" in cats:
        try:
            collected.extend(_scrape_listing_page(sess, "webpagebooks.aspx?page=1&s=1", "漫畫", min(limit, 24)))
        except Exception as exc:
            warnings.append(f"漫畫頁失敗: {exc}")

    # 並發補齊詳情頁的出版日、定價與 ISBN（取前 24 筆保持速度）
    detail_targets = [b for b in collected if "BooksDetail.aspx" in (b.get("url") or "")][:24]
    if detail_targets:
        with ThreadPoolExecutor(max_workers=6) as pool:
            fmap = {pool.submit(_fetch_detail_fields, b["url"]): b for b in detail_targets}
            for fut in as_completed(fmap):
                b = fmap[fut]
                try:
                    info = fut.result()
                    if info.get("publish_date"):
                        b["publish_date"] = info["publish_date"]
                    if info.get("isbn"):
                        b["isbn"] = info["isbn"]
                    if info.get("list_price"):
                        b["list_price"] = info["list_price"]
                        b["sale_price"] = info["list_price"]
                    if info.get("genre_tags"):
                        b["genre_tags"] = info["genre_tags"]
                        b["raw_genre"] = info.get("raw_genre", "")
                    if info.get("is_restricted"):
                        b["is_restricted"] = True
                except Exception:
                    pass

    def _norm_t(s: str) -> str:
        return re.sub(r"[\s()（）\[\]【】]", "", str(s or "").lower())

    seen_titles = {_norm_t(b["title"]) for b in collected if b.get("title")}

    # 整併東立小說官方 Google 行事曆（含未來 1～3 個月精準預計發售日）
    if "輕小說" in cats:
        try:
            for cal_b in _scrape_novel_calendar_ics(sess):
                nt = _norm_t(cal_b["title"])
                if nt and nt not in seen_titles:
                    seen_titles.add(nt)
                    collected.append(cal_b)
        except Exception as exc:
            warnings.append(f"小說行事曆失敗: {exc}")

    # 加上預定出書表（搶先預告其餘漫畫與小說）
    for exp in _scrape_expected_table(sess, cats, min(limit, 30)):
        nt = _norm_t(exp["title"])
        if nt and nt not in seen_titles:
            seen_titles.add(nt)
            collected.append(exp)

    return {
        "books": collected,
        "warning": "；".join(warnings) if warnings else "",
    }
