"""
博客來（books.com.tw）外附爬蟲模組
------------------------------------------------------------
說明：
  - 本模組直接發送標準 HTTP 請求讀取博客來公開頁面，不實作任何繞過 Cloudflare 驗證之機制。
  - 若遇 Cloudflare 驗證（HTTP 403 / cf-mitigated），會優雅提示而不影響誠品與金石堂。
  - 完整支援「匯入本機檔案」自動解析與去重合併：
      1. 瀏覽器開啟博客來新書頁後按 Ctrl+S 另存的 .html 檔
      2. 其他工具匯出的博客來 .csv 書單檔（如 books_export.csv / comic_books_export.csv）
  - 未來網站改版時只需修改本檔案即可，無須重包 BookTracker.exe。
"""

from __future__ import annotations

import csv
import io
import re
from typing import Any, Dict, List
import requests
from bs4 import BeautifulSoup

STORE_ID = "books"
STORE_NAME = "博客來"
VERSION = "1.2.0"
DESCRIPTION = "抓取博客來新書（對齊 2026-12 實測 DOM 結構）；遇 Cloudflare 時優雅提示，並支援瀏覽器套件一鍵同步與本機 HTML / CSV 匯入去重。"

CATEGORY_URLS = {
    "輕小說": "https://www.books.com.tw/web/books_nbtopm_15/",
    "漫畫": "https://www.books.com.tw/web/books_nbtopm_16/",
}

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "zh-TW,zh;q=0.9,en-US;q=0.8,en;q=0.7",
}


def _parse_price_text(text: str) -> tuple[int | None, int | None]:
    if not text:
        return None, None
    s = re.sub(r"\s+", "", str(text).replace("\xa0", ""))
    list_m = re.search(r"定價[^\d]{0,6}(\d{2,5})元", s)
    # 優先抓「XX折 118元」或「優惠價／特價：118元」（避免把折數 79 誤當金額）
    sale_m = re.search(r"(?:折|特價|優惠價)[^\d元]{0,6}(\d{2,5})元", s)
    disc_m = re.search(r"(\d{2})折", s)

    sale_price = int(sale_m.group(1)) if sale_m else None
    list_price = int(list_m.group(1)) if list_m else None
    if sale_price is None:
        nums = [int(n) for n in re.findall(r"(\d{2,5})元", s)]
        if nums:
            sale_price = nums[-1]
            if len(nums) >= 2 and list_price is None:
                list_price = max(nums)
    if list_price is None and sale_price and disc_m:
        disc = int(disc_m.group(1))
        if 50 <= disc <= 99:
            list_price = int(round(sale_price / (disc / 100.0)))
    return list_price, sale_price


def _normalize_date(raw_date: str) -> str:
    if not raw_date:
        return ""
    m = re.search(r"(20\d{2})[-/年](\d{1,2})[-/月](\d{1,2})", str(raw_date))
    if m:
        return f"{int(m.group(1)):04d}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    return ""


def parse_local_html(html_text: str, category_label: str = "") -> List[Dict[str, Any]]:
    """
    解析博客來新書頁／分類頁／搜尋頁 HTML（支援瀏覽器 Ctrl+S 另存檔）。
    支援 .item 卡片內的 h4/h3 書名、li.info（作者／出版社／出版日期）、.price .set2 與高清書封還原。
    """
    if not html_text:
        return []
    soup = BeautifulSoup(html_text, "lxml")
    books: List[Dict[str, Any]] = []
    seen_urls = set()

    cards = soup.select(".item, div.table-td")
    for card in cards:
        a_title = (
            card.select_one("div.msg h4 a[href*='/products/']")
            or card.select_one("h4 a[href*='/products/']")
            or card.select_one("h3 a[href*='/products/']")
            or next(
                (a for a in card.select("a[href*='/products/']") if (a.get("title") or a.get_text(" ", strip=True)).strip()),
                None,
            )
        )
        if not a_title:
            continue
        title = (a_title.get("title") or a_title.get_text(" ", strip=True)).strip()
        if not title or len(title) < 2:
            continue

        href = (a_title.get("href") or "").strip()
        if href.startswith("//"):
            href = "https:" + href
        elif href.startswith("/"):
            href = "https://www.books.com.tw" + href
        href = href.split("?")[0]
        if href in seen_urls:
            continue

        is_ebook = ("電子書" in title) or ("/products/E05" in href)

        # 解析 li.info（依實測 DOM：<li class="info"><a>作者</a><span>，<a>出版社</a>，出版日期：YYYY-MM-DD</span></li>）
        author = ""
        publisher = ""
        publish_date = ""
        info_li = card.select_one("li.info")
        if info_li:
            auth_a = info_li.select_one("a[href*='adv_author']") or info_li.select_one(":scope > a")
            if auth_a:
                author = auth_a.get_text(" ", strip=True)
            info_span = info_li.select_one("span")
            if info_span:
                pub_a = info_span.select_one("a")
                if pub_a:
                    publisher = pub_a.get_text(" ", strip=True)
                span_txt = info_span.get_text(" ", strip=True)
                publish_date = _normalize_date(span_txt)
            if not (author and publisher):
                parts = [p.strip() for p in info_li.get_text(" ", strip=True).split("，")]
                if not author and len(parts) >= 1 and ("作者" in parts[0] or len(parts) >= 2):
                    author = re.sub(r"^作者[：:\s]*", "", parts[0]).strip()
                if not publisher and len(parts) >= 2:
                    publisher = re.sub(r"^出版社[：:\s]*", "", parts[1]).strip()
                if not publish_date and len(parts) >= 3:
                    publish_date = _normalize_date(parts[-1])

        if not (author or publisher or publish_date):
            for li in card.select("ul.msg li, li"):
                t = li.get_text(" ", strip=True)
                if t.startswith("作者"):
                    author = re.sub(r"^作者[：:\s]*", "", t).strip()
                elif "出版社" in t or "出版日期" in t:
                    pm = re.search(r"出版社[：:\s]*([^\s,，]+)", t)
                    if pm:
                        publisher = pm.group(1).strip()
                    if not publish_date:
                        publish_date = _normalize_date(t)

        card_text = card.get_text(" ", strip=True)
        if not publish_date:
            publish_date = _normalize_date(card_text)

        price_el = card.select_one(".price .set2") or card.select_one(".price_a") or card.select_one(".price")
        list_price, sale_price = _parse_price_text(price_el.get_text(" ", strip=True) if price_el else card_text)

        img_el = card.select_one("img.cover") or card.select_one("img")
        image_url = ""
        if img_el:
            raw_img = img_el.get("data-original") or img_el.get("data-src") or img_el.get("src") or ""
            m_img = re.search(r"i=(https?://[^&]+)", raw_img)
            if m_img:
                image_url = f"https://im2.book.com.tw/image/getImage?i={m_img.group(1)}"
            else:
                image_url = raw_img.split("?")[0]

        seen_urls.add(href)
        from core.doujin import split_commercial_author_illustrator
        author_c, illustrator_c, _ = split_commercial_author_illustrator(author)
        books.append({
            "title": title,
            "author": author_c,
            "illustrator": illustrator_c,
            "publisher": publisher,
            "publish_date": publish_date,
            "list_price": list_price,
            "sale_price": sale_price,
            "store": STORE_NAME,
            "url": href,
            "image_url": image_url,
            "category": category_label,
            "is_ebook": is_ebook,
            "note": "",
        })

    return books


def parse_local_csv(csv_text: str, category_label: str = "") -> List[Dict[str, Any]]:
    """
    解析本機博客來 CSV 書單（例如 books_export.csv / comic_books_export.csv）。
    支援欄位：書名、作者、出版社、出版日期、價格、連結、封面圖。
    """
    if not csv_text:
        return []
    text = csv_text.lstrip("\ufeff")
    reader = csv.DictReader(io.StringIO(text))
    books: List[Dict[str, Any]] = []
    for row in reader:
        title = str(row.get("書名") or row.get("title") or "").strip()
        # 移除推播腳本可能加上的「🔥[關注] 」前綴
        title = re.sub(r"^(?:🔥\s*)?\[關注\]\s*", "", title).strip()
        if not title:
            continue
        author = str(row.get("作者") or row.get("author") or "").strip()
        if author == "未知":
            author = ""
        publisher = str(row.get("出版社") or row.get("publisher") or "").strip()
        if publisher == "未知":
            publisher = ""
        publish_date = _normalize_date(row.get("出版日期") or row.get("出版日") or row.get("publish_date") or "")
        list_price, sale_price = _parse_price_text(row.get("價格") or row.get("優惠價") or "")
        url = str(row.get("連結") or row.get("url") or "").strip().split("?")[0]
        image_url = str(row.get("封面圖") or row.get("image_url") or "").strip()
        is_ebook = ("電子書" in title) or ("/products/E05" in url)

        books.append({
            "title": title,
            "author": author,
            "publisher": publisher,
            "publish_date": publish_date,
            "list_price": list_price,
            "sale_price": sale_price,
            "store": STORE_NAME,
            "url": url,
            "image_url": image_url,
            "category": category_label,
            "is_ebook": is_ebook,
            "note": "",
        })
    return books


def fetch_new_books(
    categories: List[str] | None = None,
    limit_per_category: int = 60,
    config: Dict[str, Any] | None = None,
) -> Dict[str, Any]:
    """嘗試標準 HTTP 讀取博客來新書；遇 Cloudflare 防護時優雅提示改用 HTML / CSV 匯入。"""
    cats = categories or ["輕小說", "漫畫"]
    session = requests.Session()
    session.headers.update(HEADERS)

    collected: List[Dict[str, Any]] = []
    cf_blocked = False
    warnings: List[str] = []

    for cat_name in cats:
        url = CATEGORY_URLS.get(cat_name)
        if not url:
            continue
        try:
            resp = session.get(url, timeout=12)
            if resp.status_code == 403 and (
                resp.headers.get("cf-mitigated")
                or "cloudflare" in (resp.headers.get("Server") or "").lower()
            ):
                cf_blocked = True
                break
            if resp.status_code != 200:
                warnings.append(f"{cat_name}頁面回傳 HTTP {resp.status_code}")
                continue
            parsed = parse_local_html(resp.text, category_label=cat_name)
            collected.extend([b for b in parsed if not b.get("is_ebook")][:limit_per_category])
        except Exception as exc:
            warnings.append(f"抓取博客來 {cat_name} 失敗：{exc}")

    if cf_blocked:
        return {
            "books": collected,
            "warning": (
                "博客來目前啟用 Cloudflare 防護，背景自動讀取受限（不影響誠品與金石堂）。"
                "你可直接點擊上方「匯入博客來 HTML / CSV」匯入瀏覽器另存的 HTML 或既有的 books_export.csv / comic_books_export.csv 自動合併去重！"
            ),
        }

    return {
        "books": collected,
        "warning": "；".join(warnings) if warnings else "",
    }
