"""
四層封面補圖引擎（core/cover_resolver.py，v3.0.0）
============================================================
四層補圖機制：
  - 改用 AniList GraphQL 單次批次查詢（每 8 本合併成 1 次 HTTP 請求），徹底消除 429 限流、速度提升 8 倍！
  - 同時涵蓋誠品遠期預購書（含韓漫、超長日文輕小說、英日夾雜原名），將白色「圖片尚未公開」佔位圖替換為真實原版封面。
  - 若遇暫時性 429／網路錯誤絕不寫入空快取，避免失敗狀態被永久鎖死。
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta
import json
from pathlib import Path
import re
import time
from typing import Any, Dict, List, Optional, Tuple
import xml.etree.ElementTree as ET
import requests

from core.cover_vault import extract_cover_url_from_page
from core.models import BookItem, is_placeholder_cover
from core.normalizer import parse_book_title
from core.paths import get_data_dir
from core.scraper_loader import LoadedScraper

CACHE_VERSION = 3
EMPTY_CACHE_TTL_SEC = 86400
JP_COVER_DOMAINS = ("anilist.co", "openbd.jp", "hanmoto.com", "ndl.go.jp")
JP_MONITOR_DAILY_DAYS = 180
JP_MONITOR_STOP_DAYS = 210
JP_RECHECK_DAILY_SEC = 86400
JP_RECHECK_WEEKLY_SEC = 7 * 86400


def is_jp_cover_url(url: str) -> bool:
    """判斷封面網址是否為日文原版臨時圖源（AniList / openBD / NDL）。"""
    u = (url or "").strip().lower()
    if not u:
        return False
    return any(dom in u for dom in JP_COVER_DOMAINS)


def _parse_iso_dt(raw: str) -> Optional[datetime]:
    s = str(raw or "").strip()
    if not s:
        return None
    try:
        return datetime.fromisoformat(s[:19])
    except Exception:
        try:
            return datetime.strptime(s[:10], "%Y-%m-%d")
        except Exception:
            return None


def evaluate_jp_monitor_schedule(
    first_seen_at: str,
    last_checked_at: str = "",
    *,
    now: Optional[datetime] = None,
) -> str:
    """
    評估日文封面監測排程狀態：
    - 超過 210 天（JP_MONITOR_STOP_DAYS）仍無法補台版 → 回傳 "retire"（停止監控巡檢）
    - 0～180 天：每 24 小時背景檢查一次 → 到期回傳 "check"，否則 "wait"
    - 180～210 天：降為每 7 天低頻檢查一次 → 到期回傳 "check"，否則 "wait"
    """
    cur = now or datetime.now()
    first_dt = _parse_iso_dt(first_seen_at) or cur
    age_days = max(0.0, (cur - first_dt).total_seconds() / 86400.0)
    if age_days >= JP_MONITOR_STOP_DAYS:
        return "retire"
    last_dt = _parse_iso_dt(last_checked_at)
    if last_dt is None:
        return "check"
    interval_sec = JP_RECHECK_WEEKLY_SEC if age_days >= JP_MONITOR_DAILY_DAYS else JP_RECHECK_DAILY_SEC
    if (cur - last_dt).total_seconds() >= interval_sec:
        return "check"
    return "wait"


def _cover_cache_path() -> Path:
    from core.paths import get_cache_dir
    return get_cache_dir("scrapers") / "cover_cache.json"


def _load_cover_cache() -> Dict[str, Any]:
    for p in (_cover_cache_path(), get_data_dir() / "cover_cache.json"):
        if p.exists():
            try:
                d = json.loads(p.read_text(encoding="utf-8"))
                if isinstance(d, dict) and d.get("_v") == CACHE_VERSION:
                    return d
            except Exception:
                pass
            pass
    return {"_v": CACHE_VERSION}


def _save_cover_cache(cache: Dict[str, Any]) -> None:
    try:
        cache["_v"] = CACHE_VERSION
        if len(cache) > 4000:
            keys = [k for k in cache.keys() if k != "_v"][-3999:]
            cache = {"_v": CACHE_VERSION, **{k: cache[k] for k in keys}}
        p = _cover_cache_path()
        tmp = p.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
        tmp.replace(p)
    except Exception:
        pass


def _is_kingstone_url_broken(url: str) -> bool:
    """檢查金石堂 /book/images/product/ 圖片是否回傳 HTTP 403 破圖（S3 尚未上傳封面）。"""
    u = (url or "").strip()
    if not u or "assets.kingstone.com.tw" not in u.lower():
        return False
    try:
        r = requests.head(u, headers={"User-Agent": "Mozilla/5.0"}, timeout=6)
        if r.status_code != 200:
            return True
        ctype = (r.headers.get("content-type") or "").lower()
        if ctype and "image" not in ctype:
            return True
        return False
    except Exception:
        return False


def _is_far_future_preorder(publish_date: str) -> bool:
    """遠期預購書（> 今天 + 10 天）在台灣書店常只有白色「圖片尚未公開」佔位圖。"""
    s = (publish_date or "").strip()
    if len(s) < 10:
        return False
    try:
        d = date.fromisoformat(s[:10])
        return d > (date.today() + timedelta(days=10))
    except Exception:
        return False


def _clean_anilist_query(original_name: str) -> str:
    """將誠品提供的日文／韓文原書名清理為最適合 AniList 檢索的查詢詞。"""
    s = (original_name or "").strip()
    if not s:
        return ""
    # 移除尾端孤立集數（如 '이세계 착각 헌터 1' -> '이세계 착각 헌터'）
    s = re.sub(r"\s*[\(\[（【]?\s*\d{1,3}\s*[\)\]）】]?\s*$", "", s).strip()
    # 若為英日夾雜且帶波浪號（如 'Redeem ~リディーム:たった一つの永遠~'），改留日韓主段或去波浪號全句
    if re.search(r"[~～]", s):
        parts = [p.strip() for p in re.split(r"[~～]+", s) if p.strip()]
        cjk_parts = [p for p in parts if re.search(r"[\u3040-\u30ff\u4e00-\u9fff\uac00-\ud7af]", p)]
        if cjk_parts:
            s = max(cjk_parts, key=len)
        else:
            s = parts[0]
    # 清除冒號與破折號為空白（保留完整字詞供搜尋）
    s = re.sub(r"[:：]+", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    # 超長日文輕小說書名（> 38 字）優先在空白處截出第一主句
    if len(s) > 38:
        first_clause = s.split(" ")[0].strip()
        if len(first_clause) >= 10:
            s = first_clause
        else:
            s = s[:38].strip()
    return s


def _batch_lookup_anilist(queries: List[str], batch_size: int = 8) -> Tuple[Dict[str, str], bool]:
    """
    使用 AniList GraphQL Page Alias 一次查 8 本，大幅降低請求次數並避開 429 限流。
    回傳 (query -> cover_url 對照表, 是否發生暫時性限流/錯誤)。
    """
    unique_qs = list(dict.fromkeys(q for q in queries if q and len(q) >= 2))
    found: Dict[str, str] = {}
    had_rate_limit = False

    for start in range(0, len(unique_qs), batch_size):
        chunk = unique_qs[start : start + batch_size]
        var_defs = []
        variables: Dict[str, Any] = {}
        parts = []
        for idx, q in enumerate(chunk):
            var_defs.append(f"$q{idx}: String")
            variables[f"q{idx}"] = q
            parts.append(
                f"b{idx}: Page(perPage: 1) {{ media(search: $q{idx}, type: MANGA) {{ title {{ native romaji }} coverImage {{ large medium }} }} }}"
            )
        gql = f"query ({', '.join(var_defs)}) {{ {' '.join(parts)} }}"
        try:
            r = requests.post(
                "https://graphql.anilist.co",
                json={"query": gql, "variables": variables},
                headers={"User-Agent": "BookTracker/2.3"},
                timeout=12,
            )
            if r.status_code == 429:
                had_rate_limit = True
                break
            if r.status_code != 200:
                continue
            data = (r.json() or {}).get("data") or {}
            for idx, q in enumerate(chunk):
                meds = (data.get(f"b{idx}") or {}).get("media") or []
                if not meds or not isinstance(meds[0], dict):
                    continue
                m = meds[0]
                native = re.sub(r"[\s~～:：\-–—]+", "", str((m.get("title") or {}).get("native") or "")).lower()
                romaji = re.sub(r"[\s~～:：\-–—]+", "", str((m.get("title") or {}).get("romaji") or "")).lower()
                q_norm = re.sub(r"[\s~～:：\-–—]+", "", q).lower()
                if native and q_norm:
                    head_q = q_norm[: min(4, len(q_norm))]
                    head_n = native[: min(4, len(native))]
                    has_kana = bool(re.search(r"[\u3040-\u30ff]", q_norm))
                    if head_q not in native and head_n not in q_norm and (not romaji or head_q not in romaji):
                        # 若查詢詞為繁體中文（無日文假名），放寬為檢查與日文原名至少 2 個以上漢字重疊（防誤判又不誤殺）
                        if has_kana:
                            continue
                        q_han = set(re.findall(r"[\u4e00-\u9fff]", q_norm))
                        n_han = set(re.findall(r"[\u4e00-\u9fff]", native))
                        if len(q_han & n_han) < 2:
                            continue
                ci = m.get("coverImage") or {}
                u = str(ci.get("large") or ci.get("medium") or "").strip()
                if u.startswith("http"):
                    found[q] = u
        except Exception:
            had_rate_limit = True
            continue
        if start + batch_size < len(unique_qs):
            time.sleep(0.35)

    return found, had_rate_limit


def _lookup_openbd_cover_by_jp_title(
    original_name: str,
    author: str = "",
    volume_num: Optional[float] = None,
) -> str:
    """備援：透過日本 NDL Search 查日版 ISBN，再向 openBD 查詢官方日版封面（優先精準帶集數查單行本）。"""
    clean_orig = _clean_anilist_query(original_name) or (original_name or "").strip()
    if not clean_orig or len(clean_orig) < 2:
        return ""
    search_titles: List[str] = []
    if volume_num is not None and float(volume_num).is_integer() and int(volume_num) > 0:
        search_titles.append(f"{clean_orig} {int(volume_num)}")
    if clean_orig not in search_titles:
        search_titles.append(clean_orig)

    for title_q in search_titles:
        try:
            params: Dict[str, Any] = {"title": title_q, "cnt": 6}
            if author:
                params["creator"] = author.split("/")[0].strip()
            r = requests.get("https://ndlsearch.ndl.go.jp/api/opensearch", params=params, timeout=8)
            if r.status_code != 200 or "<item>" not in r.text:
                continue
            root = ET.fromstring(r.text)
            isbns: List[str] = []
            for item in root.findall(".//item")[:6]:
                for el in item.findall("{http://purl.org/dc/elements/1.1/}identifier"):
                    clean = re.sub(r"[^0-9]", "", el.text or "")
                    if len(clean) == 13 and clean.startswith("978") and clean not in isbns:
                        isbns.append(clean)
            if not isbns:
                continue
            ob = requests.get("https://api.openbd.jp/v1/get", params={"isbn": ",".join(isbns[:6])}, timeout=8)
            if ob.status_code != 200:
                continue
            for rec in ob.json() or []:
                if isinstance(rec, dict):
                    cover = str((rec.get("summary") or {}).get("cover") or "").strip()
                    if cover.startswith("http"):
                        return cover
        except Exception:
            continue
    return ""


def _lookup_google_books_cover(query: str, api_key: str) -> str:
    """選配：若使用者有設定 Google Books API Key，以日文原書名或 ISBN 查詢封面。"""
    if not query or not api_key:
        return ""
    try:
        r = requests.get(
            "https://www.googleapis.com/books/v1/volumes",
            params={"q": query, "maxResults": 3, "key": api_key},
            timeout=8,
        )
        if r.status_code != 200:
            return ""
        for item in (r.json().get("items") or [])[:3]:
            links = (item.get("volumeInfo") or {}).get("imageLinks") or {}
            u = str(links.get("thumbnail") or links.get("smallThumbnail") or "").strip()
            if u:
                return u.replace("http://", "https://")
    except Exception:
        pass
    return ""


def _inspect_store_meta(
    book: BookItem,
    eslite_mod: Any,
    extra_tw_scrapers: Optional[List[LoadedScraper]] = None,
    *,
    force_tw_recheck: bool = False,
) -> Dict[str, Any]:
    """階段 1：檢查原商品頁、金石堂 403、誠品原書名與所有台灣網路書店（誠品／金石堂／墊腳石／博客來）是否已提供台版封面。"""
    info = {
        "ks_broken": False,
        "ks_valid": False,
        "eslite_cover": "",
        "tw_cover": "",
        "tw_source": "",
        "eslite_restricted": False,
        "original_name": book.original_name or "",
        "is_eslite_preorder": False,
    }

    # 1. 若目前已有非佔位、非日文版封面（且非強制重查台版），檢查是否有效
    if not force_tw_recheck and not is_placeholder_cover(book.image_url) and not book.cover_is_jp and not is_jp_cover_url(book.image_url):
        low_img = book.image_url.lower()
        if "assets.kingstone.com.tw" in low_img:
            if _is_kingstone_url_broken(book.image_url):
                info["ks_broken"] = True
            else:
                info["ks_valid"] = True
                return info
        elif "eslite.com" in low_img and _is_far_future_preorder(book.publish_date):
            info["eslite_cover"] = book.image_url
            info["is_eslite_preorder"] = True
        else:
            info["ks_valid"] = True
            return info

    # 1.5 原位置優先：若原商品連結（限單書詳情頁，排除首頁／索引／分類頁避免撈到出版社全站 LOGO）已提供真實台版封面，直接採用！
    _low_book_url = (book.url or "").strip().lower()
    _is_non_detail_url = bool(
        not _low_book_url
        or "eslite.com" in _low_book_url
        or re.search(r"(?:/novelindex/?|/search\d*\.aspx|/categories/|/product_list\.php|^https?://[^/]+/?$)", _low_book_url)
    )
    if book.url and book.url.startswith(("http://", "https://")) and not _is_non_detail_url:
        try:
            orig_page_img = extract_cover_url_from_page(book.url, timeout=7)
            if (
                orig_page_img
                and not is_placeholder_cover(orig_page_img)
                and not is_jp_cover_url(orig_page_img)
                and not _is_kingstone_url_broken(orig_page_img)
            ):
                info["tw_cover"] = orig_page_img
                info["tw_source"] = book.store or "原商品頁"
        except Exception:
            pass

    # 2. 誠品詳情 API
    if eslite_mod and book.url and "eslite.com" in book.url.lower() and (not info["original_name"] or not info["tw_cover"]):
        fn = getattr(eslite_mod, "fetch_product_by_url", None)
        if callable(fn):
            det = fn(book.url) or {}
            if det.get("original_name"):
                info["original_name"] = det["original_name"]
            if det.get("image_url") and not is_placeholder_cover(det["image_url"]) and not info["eslite_cover"]:
                info["eslite_cover"] = det["image_url"]
                info["eslite_restricted"] = bool(det.get("is_restricted"))
                if not _is_far_future_preorder(book.publish_date) and not info["tw_cover"]:
                    info["tw_cover"] = det["image_url"]
                    info["tw_source"] = "誠品線上"

    # 3. 誠品搜尋 API（依 ISBN 或書名＋集數）取原書名與誠品封面
    if eslite_mod and (not info["original_name"] or not info["eslite_cover"]):
        sfn = getattr(eslite_mod, "search_book", None)
        if callable(sfn):
            q_list: List[str] = []
            if book.isbn:
                q_list.append(book.isbn)
            if book.series_name:
                vol_s = f" {int(book.volume_num)}" if (book.volume_num is not None and float(book.volume_num).is_integer()) else ""
                q_name = f"{book.series_name}{vol_s}".strip()
                if q_name not in q_list:
                    q_list.append(q_name)
                # v5.0.6：追加純系列名查詢，協助搶先預告新卷從同系列舊集數借得日文原名 (original_name)
                if book.series_name.strip() and book.series_name.strip() not in q_list:
                    q_list.append(book.series_name.strip())
            for q in q_list:
                hits = sfn(q, config={}, limit=5) or []
                for h in hits:
                    h_isbn = re.sub(r"[^0-9Xx]", "", str(h.get("isbn") or "")).upper()
                    same_isbn = bool(book.isbn and h_isbn == book.isbn)
                    hp = parse_book_title(str(h.get("title") or ""))
                    same_series = bool(
                        book.series_key
                        and hp.series_key
                        and (
                            book.series_key == hp.series_key
                            or (
                                len(book.series_key) >= 4
                                and (hp.series_key.startswith(book.series_key) or book.series_key.startswith(hp.series_key))
                            )
                        )
                    )
                    same_vol = (
                        (book.volume_num is None and hp.volume_num is None)
                        or (
                            book.volume_num is not None
                            and hp.volume_num is not None
                            and abs(book.volume_num - hp.volume_num) <= 0.01
                        )
                    )
                    # v5.0.6：只要同系列即可先借日文原書名（去除舊集數尾數），絕不借錯集數的台版封面！
                    if same_series and h.get("original_name") and not info["original_name"]:
                        borrowed_orig = _clean_anilist_query(str(h["original_name"]).strip()) or str(h["original_name"]).strip()
                        if borrowed_orig:
                            info["original_name"] = borrowed_orig
                    if same_isbn or (same_series and same_vol):
                        if h.get("original_name"):
                            info["original_name"] = str(h["original_name"]).strip()
                        if h.get("image_url") and not is_placeholder_cover(h["image_url"]) and not info["eslite_cover"]:
                            info["eslite_cover"] = h["image_url"]
                            info["eslite_restricted"] = bool(h.get("is_restricted"))
                            if not _is_far_future_preorder(book.publish_date) and not info["tw_cover"]:
                                info["tw_cover"] = h["image_url"]
                                info["tw_source"] = "誠品線上"
                if info["eslite_cover"] and info["original_name"]:
                    break

    # 4. 其他台灣網路書店補查（金石堂／墊腳石／博客來，特別用於各出版社官網缺圖或日文版升級台版！）
    if not info["tw_cover"] and extra_tw_scrapers:
        q_cands: List[str] = []
        if book.isbn:
            q_cands.append(book.isbn)
        elif book.series_name:
            vol_s = f" {int(book.volume_num)}" if (book.volume_num is not None and float(book.volume_num).is_integer()) else ""
            q_cands.append(f"{book.series_name}{vol_s}".strip())
        for sc in extra_tw_scrapers:
            if not sc.module or sc.load_error or sc.store_id == "eslite":
                continue
            sfn = getattr(sc.module, "search_book", None)
            if not callable(sfn):
                continue
            for q in q_cands:
                try:
                    hits = sfn(q, config={}, limit=4) or []
                except Exception:
                    hits = []
                for h in hits:
                    u_img = str(h.get("image_url") or "").strip()
                    if not u_img or is_placeholder_cover(u_img) or is_jp_cover_url(u_img):
                        continue
                    h_isbn = re.sub(r"[^0-9Xx]", "", str(h.get("isbn") or "")).upper()
                    same_isbn = bool(book.isbn and h_isbn == book.isbn)
                    hp = parse_book_title(str(h.get("title") or ""))
                    same_series = bool(book.series_key and hp.series_key and (book.series_key == hp.series_key or (len(book.series_key) >= 4 and (hp.series_key.startswith(book.series_key) or book.series_key.startswith(hp.series_key)))))
                    same_vol = (book.volume_num is None and hp.volume_num is None) or (book.volume_num is not None and hp.volume_num is not None and abs(book.volume_num - hp.volume_num) <= 0.01)
                    if not (same_isbn or (same_series and same_vol)):
                        continue
                    if _is_kingstone_url_broken(u_img):
                        continue
                    info["tw_cover"] = u_img
                    info["tw_source"] = sc.store_name or sc.store_id
                    break
                if info["tw_cover"]:
                    break
            if info["tw_cover"]:
                break

    return info


def check_tw_cover_upgrade(meta: Dict[str, Any], scrapers: List[LoadedScraper]) -> Tuple[str, str]:
    """
    供背景監測呼叫：檢查單本目前使用日文版封面的書籍，其原出版社／書店頁或台灣網路書店是否已提供台版封面。
    回傳 (tw_cover_url, source_label)；尚未有台版封面時回傳 ("", "")。
    """
    item = BookItem.from_raw({
        "title": str(meta.get("title") or ""),
        "isbn": str(meta.get("isbn") or ""),
        "url": str(meta.get("url") or ""),
        "store": str(meta.get("store") or ""),
        "publisher": str(meta.get("publisher") or ""),
        "publish_date": str(meta.get("publish_date") or ""),
        "original_name": str(meta.get("original_name") or ""),
        "image_url": "",
    })
    eslite_sc = next((s for s in scrapers if s.store_id == "eslite" and s.module and not s.load_error), None)
    tw_scrapers = [s for s in scrapers if s.store_id in ("tcsb", "kingstone", "books") and s.module and not s.load_error]
    info = _inspect_store_meta(item, eslite_sc.module if eslite_sc else None, extra_tw_scrapers=tw_scrapers, force_tw_recheck=True)
    tw_u = str(info.get("tw_cover") or "").strip()
    if tw_u and not is_placeholder_cover(tw_u) and not is_jp_cover_url(tw_u):
        return tw_u, str(info.get("tw_source") or "台灣網路書店")
    # 非遠期預購時誠品封面亦為真實台版封面
    es_u = str(info.get("eslite_cover") or "").strip()
    if es_u and not is_placeholder_cover(es_u) and not is_jp_cover_url(es_u) and not _is_far_future_preorder(item.publish_date):
        return es_u, "誠品線上"
    return "", ""


def _resolve_one(book: BookItem, eslite_mod: Any, google_api_key: str = "") -> Dict[str, Any]:
    """單本解析輔助函式（供單元測試與單筆除錯使用）。"""
    info = _inspect_store_meta(book, eslite_mod)
    if info["ks_valid"]:
        return {"image_url": book.image_url, "cover_is_jp": False, "original_name": info["original_name"], "ks_broken": False}

    orig = info["original_name"]
    prefer_jp = (
        _is_far_future_preorder(book.publish_date)
        or info["ks_broken"]
        or info["is_eslite_preorder"]
        or book.is_restricted
        or info["eslite_restricted"]
        or not info["eslite_cover"]
    )
    if orig and prefer_jp:
        ob_u = _lookup_openbd_cover_by_jp_title(orig, book.author, volume_num=book.volume_num)
        if ob_u:
            return {"image_url": ob_u, "cover_is_jp": True, "original_name": orig, "ks_broken": info["ks_broken"]}
        q = _clean_anilist_query(orig)
        ani_map, _ = _batch_lookup_anilist([q])
        if q in ani_map:
            return {"image_url": ani_map[q], "cover_is_jp": True, "original_name": orig, "ks_broken": info["ks_broken"]}
        if google_api_key:
            gb_u = _lookup_google_books_cover(f'intitle:"{orig}"', google_api_key)
            if gb_u:
                return {"image_url": gb_u, "cover_is_jp": True, "original_name": orig, "ks_broken": info["ks_broken"]}

    if info["eslite_cover"]:
        return {"image_url": info["eslite_cover"], "cover_is_jp": False, "original_name": orig, "ks_broken": info["ks_broken"]}

    return {"image_url": "", "cover_is_jp": False, "original_name": orig, "ks_broken": info["ks_broken"]}


def resolve_missing_covers(
    books: List[BookItem],
    scrapers: List[LoadedScraper],
    config: Optional[Dict[str, Any]] = None,
    max_workers: int = 8,
    max_live_lookups: int = 180,
) -> int:
    """
    全書店＋全出版社統一封面補圖與日文版→台版升級引擎（v5.0.2）：
    1. 涵蓋全部 6 大出版社官網與全部網路書店：缺圖、佔位圖、限制級遮罩、金石堂 403 與誠品遠期預購圖，
       先找原商品頁與台灣網路書店台版圖，若尚無則以日文原版封面（AniList / openBD / Google Books）補位。
    2. 針對先前使用日文版封面（cover_is_jp=True）之快取項目，依「0–180 天每日、180–210 天每週、滿 210 天停檢」自動重查，
       一旦原網站或任一台灣書店上架台版封面即自動升級替換！
    """
    cfg = config or {}
    google_key = str(cfg.get("google_books_api_key") or "").strip()
    eslite_sc = next((s for s in scrapers if s.store_id == "eslite" and s.module and not s.load_error), None)
    eslite_mod = eslite_sc.module if eslite_sc else None
    tw_extra_scrapers = [s for s in scrapers if s.store_id in ("tcsb", "kingstone", "books") and s.module and not s.load_error]

    cache = _load_cover_cache()
    now_dt = datetime.now()
    now_iso = now_dt.isoformat(timespec="seconds")

    # 同系列原書名繼承字典（協助各出版社搶先預告書無誠品建檔時也能精準查到日文版封面！）
    series_orig_map: Dict[str, str] = {}
    for b in books:
        if b.series_key and b.original_name:
            series_orig_map.setdefault(b.series_key, b.original_name)
    for k_c, v_c in cache.items():
        if isinstance(v_c, dict) and v_c.get("series_key") and v_c.get("original_name"):
            series_orig_map.setdefault(str(v_c["series_key"]), str(v_c["original_name"]))

    targets: List[Tuple[str, BookItem, bool]] = []
    resolved_count = 0
    cache_dirty = False

    for b in books:
        if b.series_key and not b.original_name and b.series_key in series_orig_map:
            b.original_name = series_orig_map[b.series_key]

        low_img = (b.image_url or "").lower()
        # 若這次新抓到的書本已經帶有有效非佔位、非日文版封面，且快取裡原本是日文版 → 立刻升級快取！
        ck = b.isbn or b.book_key
        if (
            not is_placeholder_cover(b.image_url)
            and not b.cover_is_jp
            and not is_jp_cover_url(b.image_url)
            and "assets.kingstone.com.tw/book/images/product/" not in low_img
            and not ("eslite.com" in low_img and _is_far_future_preorder(b.publish_date))
        ):
            if ck in cache and isinstance(cache[ck], dict) and cache[ck].get("cover_is_jp"):
                cache[ck] = {
                    "image_url": b.image_url,
                    "cover_is_jp": False,
                    "original_name": b.original_name or cache[ck].get("original_name", ""),
                    "series_key": b.series_key,
                    "ks_broken": False,
                    "upgraded_at": now_iso,
                }
                cache_dirty = True
            continue

        needs_check = (
            is_placeholder_cover(b.image_url)
            or b.cover_is_jp
            or is_jp_cover_url(b.image_url)
            or ("assets.kingstone.com.tw/book/images/product/" in low_img)
            or ("eslite.com" in low_img and _is_far_future_preorder(b.publish_date))
        )
        if not needs_check:
            continue

        if ck in cache and isinstance(cache[ck], dict):
            c = cache[ck]
            if c.get("original_name") and not b.original_name:
                b.original_name = c["original_name"]
            if c.get("cover_is_jp") and not c.get("jp_retired"):
                sched = evaluate_jp_monitor_schedule(
                    str(c.get("first_jp_at") or now_iso),
                    str(c.get("last_checked_at") or ""),
                    now=now_dt,
                )
                if sched == "retire":
                    c["jp_retired"] = True
                    c["retired_at"] = now_iso
                    cache_dirty = True
                    if c.get("image_url"):
                        b.image_url = c["image_url"]
                        b.cover_is_jp = True
                        resolved_count += 1
                    continue
                if sched == "check":
                    # 到期重查是否有台版封面；保留舊日文版圖作失敗備援
                    if c.get("image_url") and is_placeholder_cover(b.image_url):
                        b.image_url = c["image_url"]
                        b.cover_is_jp = True
                    targets.append((ck, b, True))
                    continue
            if c.get("image_url") and not is_placeholder_cover(c["image_url"]):
                b.image_url = c["image_url"]
                b.cover_is_jp = bool(c.get("cover_is_jp", False))
                resolved_count += 1
            else:
                # v5.0.6 / v5.0.7：若快取內曾誤存出版社 LOGO（現在已被 is_placeholder_cover 攔截），
                # 或空快取已滿 24 小時 TTL（含舊版無時間戳者），自動重查並切換為日文版封面！
                cached_was_placeholder = bool(c.get("image_url") and is_placeholder_cover(c["image_url"]))
                empty_dt = _parse_iso_dt(str(c.get("empty_checked_at") or ""))
                if cached_was_placeholder or empty_dt is None or (now_dt - empty_dt).total_seconds() >= EMPTY_CACHE_TTL_SEC:
                    targets.append((ck, b, False))
                elif c.get("ks_broken"):
                    b.image_url = ""
        else:
            targets.append((ck, b, False))

    if targets:
        batch = targets[:max_live_lookups]
        # 階段 1：並行檢查原商品頁、金石堂 HEAD 狀態、誠品原書名與台灣網路書店
        meta_map: Dict[str, Dict[str, Any]] = {}
        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            fmap = {
                pool.submit(_inspect_store_meta, b, eslite_mod, tw_extra_scrapers, force_tw_recheck=is_recheck): (ck, b, is_recheck)
                for ck, b, is_recheck in batch
            }
            for fut in as_completed(fmap):
                ck, b, _ = fmap[fut]
                try:
                    meta_map[ck] = fut.result()
                except Exception:
                    meta_map[ck] = {"ks_valid": False, "ks_broken": False, "eslite_cover": "", "tw_cover": "", "original_name": b.original_name or ""}

        # 階段 2：凡尚未找到真實台版封面者，彙整查詢詞交給 AniList 批次查詢（支援原書名或清理後系列名）
        ani_queries: List[str] = []
        ck_to_query: Dict[str, str] = {}
        for ck, b, is_recheck in batch:
            info = meta_map.get(ck) or {}
            if info.get("ks_valid") or info.get("tw_cover"):
                continue
            if is_recheck and b.image_url and is_jp_cover_url(b.image_url):
                continue
            orig = info.get("original_name") or b.original_name or series_orig_map.get(b.series_key, "")
            prefer_jp = (
                _is_far_future_preorder(b.publish_date)
                or info.get("ks_broken")
                or info.get("is_eslite_preorder")
                or b.is_restricted
                or info.get("eslite_restricted")
                or not info.get("eslite_cover")
            )
            if prefer_jp:
                q_seed = orig or b.series_name
                q = _clean_anilist_query(q_seed) if q_seed else ""
                if q:
                    ck_to_query[ck] = q
                    ani_queries.append(q)

        ani_covers, had_rate_limit = _batch_lookup_anilist(ani_queries, batch_size=8) if ani_queries else ({}, False)

        # 階段 3：套用最佳封面並寫入快取（台版封面永遠優先於日文版！）
        unresolved_jp_details: List[Dict[str, str]] = []
        for ck, b, is_recheck in batch:
            info = meta_map.get(ck) or {}
            orig = info.get("original_name") or b.original_name or ""
            if orig and not b.original_name:
                b.original_name = orig
                if b.series_key:
                    series_orig_map.setdefault(b.series_key, orig)

            if info.get("ks_valid"):
                cache[ck] = {"image_url": b.image_url, "cover_is_jp": False, "original_name": orig, "series_key": b.series_key, "ks_broken": False}
                cache_dirty = True
                continue

            q = ck_to_query.get(ck, "")
            chosen_url = ""
            is_jp = False

            # 台版封面優先（原商品頁／誠品／金石堂／墊腳石／博客來）
            if info.get("tw_cover"):
                chosen_url = info["tw_cover"]
                is_jp = False
            elif info.get("eslite_cover") and not _is_far_future_preorder(b.publish_date) and not info.get("eslite_restricted") and not b.is_restricted:
                chosen_url = info["eslite_cover"]
                is_jp = False
            elif orig and (
                _is_far_future_preorder(b.publish_date)
                or info.get("ks_broken")
                or info.get("is_eslite_preorder")
                or b.is_restricted
                or info.get("eslite_restricted")
                or not info.get("eslite_cover")
            ):
                # v5.0.6：有日文原名時優先以「原書名＋集數」查 openBD/NDL 精準單集封面，再退回 AniList 系列圖
                ob_u = _lookup_openbd_cover_by_jp_title(orig, b.author, volume_num=b.volume_num)
                if ob_u:
                    chosen_url = ob_u
                    is_jp = True
                elif q and q in ani_covers:
                    chosen_url = ani_covers[q]
                    is_jp = True
                elif is_recheck and b.image_url and is_jp_cover_url(b.image_url):
                    chosen_url = b.image_url
                    is_jp = True
                elif info.get("eslite_cover"):
                    chosen_url = info["eslite_cover"]
                    is_jp = False
                elif google_key:
                    gb_u = _lookup_google_books_cover(f'intitle:"{orig}"', google_key)
                    if gb_u:
                        chosen_url = gb_u
                        is_jp = True
            elif q and q in ani_covers:
                chosen_url = ani_covers[q]
                is_jp = True
            elif is_recheck and b.image_url and is_jp_cover_url(b.image_url):
                chosen_url = b.image_url
                is_jp = True
            elif info.get("eslite_cover"):
                chosen_url = info["eslite_cover"]
                is_jp = False
            elif google_key and b.isbn:
                gb_u = _lookup_google_books_cover(f"isbn:{b.isbn}", google_key)
                if gb_u:
                    chosen_url = gb_u
                    is_jp = False

            if chosen_url and not is_placeholder_cover(chosen_url):
                prev_c = cache.get(ck) if isinstance(cache.get(ck), dict) else {}
                b.image_url = chosen_url
                b.cover_is_jp = is_jp
                resolved_count += 1
                entry = {
                    "image_url": chosen_url,
                    "cover_is_jp": is_jp,
                    "original_name": orig,
                    "series_key": b.series_key,
                    "ks_broken": bool(info.get("ks_broken")),
                    "last_checked_at": now_iso,
                }
                if is_jp:
                    entry["first_jp_at"] = str(prev_c.get("first_jp_at") or now_iso)
                    entry["jp_retired"] = False
                cache[ck] = entry
                cache_dirty = True
            else:
                if info.get("ks_broken"):
                    b.image_url = ""
                if not had_rate_limit:
                    cache[ck] = {
                        "image_url": "",
                        "cover_is_jp": False,
                        "original_name": orig,
                        "series_key": b.series_key,
                        "ks_broken": bool(info.get("ks_broken")),
                        "empty_checked_at": now_iso,
                    }
                    cache_dirty = True
                # v5.0.7：紀錄真的找不到台版且撈不到日文版封面的明細，統一寫入 MEDIA LOG
                reason_txt = (
                    f"已有日文原名「{orig[:36]}」，但 NDL/openBD/AniList 皆無對應封面"
                    if orig
                    else (
                        f"誠品查無同系列日文原名，且以「{q[:30]}」查 AniList 查無命中"
                        if q
                        else "無日文原名且無法建立查詢關鍵字"
                    )
                )
                unresolved_jp_details.append({
                    "title": b.title,
                    "publisher": b.publisher or "",
                    "store": b.store or "",
                    "isbn": b.isbn or "",
                    "publish_date": b.publish_date or "",
                    "original_name": orig,
                    "query": q,
                    "reason": reason_txt,
                })

        if unresolved_jp_details:
            try:
                from core.logger import get_action_logger
                preview = "；".join(
                    f"《{x['title'][:26]}》（{x['publisher'] or x['store']}：{x['reason']}）"
                    for x in unresolved_jp_details[:8]
                )
                more_hint = f"…等共 {len(unresolved_jp_details)} 本" if len(unresolved_jp_details) > 8 else ""
                detail_lines = "\n".join(
                    f"- 《{x['title']}》｜{x['publisher'] or x['store']}｜出版日:{x['publish_date'] or '-'}｜{x['reason']}"
                    for x in unresolved_jp_details[:50]
                )
                get_action_logger().warn(
                    "MEDIA",
                    "cover_resolver.jp_not_found",
                    f"⚠️ {len(unresolved_jp_details)} 本新書尚無台版且未撈到日文版封面：{preview}{more_hint}",
                    details=detail_lines,
                )
            except Exception:
                pass

    if cache_dirty:
        _save_cover_cache(cache)

    # Layer 4 補強：同系列＋同集數（優先取台版封面）互相共享給仍缺封面的普通版
    valid_by_vol: Dict[str, Tuple[str, bool]] = {}
    for b in books:
        if b.image_url and not is_placeholder_cover(b.image_url):
            cur_v = valid_by_vol.get(b.base_volume_key)
            if cur_v is None or (cur_v[1] and not b.cover_is_jp):
                valid_by_vol[b.base_volume_key] = (b.image_url, bool(b.cover_is_jp))
    for b in books:
        if is_placeholder_cover(b.image_url) and b.base_volume_key in valid_by_vol:
            u_v, jp_v = valid_by_vol[b.base_volume_key]
            b.image_url = u_v
            b.cover_is_jp = jp_v
            resolved_count += 1

    return resolved_count
