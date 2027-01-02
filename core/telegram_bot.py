"""
Telegram 雙軌追書機器人與拍照條碼查書引擎（core/telegram_bot.py，v5.1.24）：
- 整合 3 種查書與掃碼體驗：
  1. Bot 原生互動功能主選單（近期發售 5 段天數 7/14/30/60/全部未來含翻頁、待購清單 5 篩選×5 排序、新書清單 4 範圍×4 時間含未來未發售×4 排序、統一「出版 舊→新／新→舊」、自訂每頁筆數）
  2. 直接於聊天室傳送書籍條碼照片 → 本機純 Pillow 離線解碼 EAN-13/ISBN-13 並即時反查書庫＋線上書源
  3. 直接輸入 ISBN／書名或指令（/menu、/week、/gap、/stats、/circle、/author）查詢並透過互動按鈕一鍵入庫
- 支援預設自動接力互動模式（auto：開機本機拍照輪詢 ⇄ 關機 5 秒自動交棒 24H GAS 雲端 Webhook）、固定 24H 雲端與關閉三模式。
- 安全白名單：預設 fail-closed，僅允許設定檔 `telegram_chat_id` 與 `telegram_allowed_chat_ids` 內之對話 ID。
- 所有書籍寫入一律經由主程式注入的 `quick_add_fn`（內部走 CloudWriteGateway + undo_snapshots），絕不繞道寫表單。
"""

from __future__ import annotations

from collections import Counter
from datetime import datetime
import html as _html
import secrets
import threading
import time
import urllib.parse
from typing import Any, Callable, Dict, List, Optional, Tuple

import requests

from core.analytics import compute_collection_stats, compute_upcoming_releases, detect_volume_gaps
from core.barcode_decoder import extract_best_isbn_from_image_bytes
from core.logger import get_action_logger
from core.normalizer import normalize_isbn
from core.rules.title import is_confirmed_signed_book

_TG_API_BASE = "https://api.telegram.org/bot{token}/{method}"
_TG_FILE_BASE = "https://api.telegram.org/file/bot{token}/{file_path}"

BOT_COMMANDS = [
    {"command": "menu", "description": "開啟原生互動功能主選單"},
    {"command": "start", "description": "開啟追書主選單與使用說明"},
    {"command": "week", "description": "查詢本週即將發售新書"},
    {"command": "gap", "description": "檢查收藏斷集與缺卷清單"},
    {"command": "stats", "description": "查看書庫藏書統計總覽"},
    {"command": "circle", "description": "查詢同人社團（例：/circle 社團名）"},
    {"command": "author", "description": "查詢作者／繪師作品（例：/author 名字）"},
    {"command": "help", "description": "查看所有查書與追書指令"},
]


def parse_allowed_chat_ids(cfg: Dict[str, Any]) -> List[str]:
    """整理允許操作 Bot 的所有 Chat ID 清單（含主要通知 Chat ID 與白名單欄位）。"""
    ncfg = cfg.get("notifications") or {}
    out: List[str] = []
    main_id = str(ncfg.get("telegram_chat_id") or "").strip()
    if main_id:
        out.append(main_id)
    raw = ncfg.get("telegram_allowed_chat_ids")
    if isinstance(raw, list):
        items = [str(x).strip() for x in raw]
    else:
        items = [x.strip() for x in str(raw or "").replace(";", ",").replace("\n", ",").split(",")]
    for cid in items:
        if cid and cid not in out:
            out.append(cid)
    return out


def is_chat_allowed(cfg: Dict[str, Any], chat_id: Any) -> bool:
    """嚴格白名單校驗（fail-closed：未設定任何白名單時一律拒絕）。"""
    cid = str(chat_id or "").strip()
    if not cid:
        return False
    allowed = parse_allowed_chat_ids(cfg)
    return bool(allowed) and (cid in allowed)


def resolve_scanner_webapp_url(cfg: Dict[str, Any]) -> str:
    """取得 GAS 手機掃碼頁網址（與主程式 mobile_url 唯一規則對齊：強制附帶 ?page=mobile，若有 gas_token 則附帶 &token=...）。"""
    ncfg = cfg.get("notifications") or {}
    gas_tok = str(cfg.get("gas_token") or "").strip()

    def _ensure_mobile_params(raw_u: str) -> str:
        u = str(raw_u or "").strip()
        if not u.startswith("https://"):
            return ""
        # 若為 GAS /exec 網址且未帶 page=mobile，自動補齊（防止誤回傳連線狀態 JSON）
        if "script.google.com/macros/" in u and "page=mobile" not in u.lower():
            sep = "&" if "?" in u else "?"
            u = f"{u}{sep}page=mobile"
        if gas_tok and "script.google.com/macros/" in u and "token=" not in u.lower():
            sep = "&" if "?" in u else "?"
            u = f"{u}{sep}token={urllib.parse.quote(gas_tok)}"
        return u

    custom = str(ncfg.get("telegram_menu_webapp_url") or "").strip()
    if custom.startswith("https://"):
        return _ensure_mobile_params(custom)
    gas_url = str(cfg.get("gas_url") or "").strip()
    if gas_url.startswith("https://"):
        return _ensure_mobile_params(gas_url)
    return ""


_RECENT_CHATS_LOCK = threading.Lock()
_RECENT_SEEN_CHATS: List[Dict[str, Any]] = []


def _record_seen_chat(chat_obj: Dict[str, Any]) -> None:
    """於記憶體暫存最近傳訊息給 Bot 的對話 ID（最多 10 筆，不寫入磁碟，供設定頁一鍵偵測 Chat ID）。"""
    if not isinstance(chat_obj, dict):
        return
    cid = str(chat_obj.get("id") or "").strip()
    if not cid:
        return
    ctype = str(chat_obj.get("type") or "private")
    name_parts = [str(chat_obj.get("first_name") or "").strip(), str(chat_obj.get("last_name") or "").strip()]
    label = str(chat_obj.get("title") or " ".join(p for p in name_parts if p) or chat_obj.get("username") or cid).strip()
    entry = {
        "chat_id": cid,
        "type": ctype,
        "label": label,
        "username": str(chat_obj.get("username") or "").strip(),
        "seen_at": int(time.time()),
    }
    with _RECENT_CHATS_LOCK:
        _RECENT_SEEN_CHATS[:] = [x for x in _RECENT_SEEN_CHATS if x.get("chat_id") != cid]
        _RECENT_SEEN_CHATS.insert(0, entry)
        del _RECENT_SEEN_CHATS[10:]


def detect_recent_chat_ids(token: str, polling_running: bool = False) -> Dict[str, Any]:
    """
    偵測最近曾對 Bot 傳送 /start 或任意訊息之 Chat ID 清單：
    - 優先合併本機輪詢已捕獲之記憶體對話清單；
    - 若本機輪詢未啟動，呼叫一次短期 getUpdates（無 Webhook 衝突時）即時擷取。
    """
    tok = str(token or "").strip()
    if not tok:
        return {"ok": False, "error": "請先輸入 Telegram Bot Token", "chats": []}
    remote_err = ""
    if not polling_running:
        wh = get_webhook_info(tok)
        wh_url = str(((wh.get("result") or {}).get("url") if wh.get("ok") else "") or "").strip()
        if wh_url:
            remote_err = "目前正在使用 24H GAS Webhook 模式，無法同時以 getUpdates 抓取；若要自動偵測，請先暫停 Webhook 或改啟動本機輪詢後對 Bot 傳送 /start。"
        else:
            res = _tg_call(tok, "getUpdates", {"timeout": 1, "limit": 20}, timeout=8)
            if res.get("ok"):
                for upd in (res.get("result") or []):
                    m = upd.get("message") or upd.get("edited_message") or ((upd.get("callback_query") or {}).get("message") or {})
                    if isinstance(m, dict) and isinstance(m.get("chat"), dict):
                        _record_seen_chat(m.get("chat"))
            else:
                remote_err = str(res.get("error") or "")
    with _RECENT_CHATS_LOCK:
        chats = [dict(x) for x in _RECENT_SEEN_CHATS]
    return {"ok": True, "chats": chats, "hint": remote_err}


def _tg_call(token: str, method: str, payload: Optional[Dict[str, Any]] = None, timeout: int = 12) -> Dict[str, Any]:
    tok = str(token or "").strip()
    if not tok:
        return {"ok": False, "error": "尚未設定 Telegram Bot Token"}
    url = _TG_API_BASE.format(token=tok, method=method)
    try:
        r = requests.post(url, json=payload or {}, timeout=timeout)
        data = r.json() if (r.text or "").strip().startswith("{") else {}
        if r.status_code == 200 and data.get("ok"):
            return {"ok": True, "result": data.get("result")}
        desc = str(data.get("description") or f"HTTP {r.status_code}")
        return {"ok": False, "error": desc, "status_code": r.status_code}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def get_bot_info(token: str) -> Dict[str, Any]:
    """透過 Telegram getMe 驗證 Bot Token 並取得機器人帳號資訊。"""
    return _tg_call(token, "getMe", timeout=10)


def get_webhook_info(token: str) -> Dict[str, Any]:
    """查詢目前 Telegram Bot 的 Webhook 綁定狀態。"""
    return _tg_call(token, "getWebhookInfo", timeout=10)


def configure_bot_commands_and_menu(token: str, scanner_url: str = "") -> Dict[str, Any]:
    """設定 Telegram Bot 原生指令選單（點左下角 Menu 直接列出 /menu 主選單與各快捷功能，手機掃碼則以原生選單外部瀏覽器連結開啟）。"""
    cmd_res = _tg_call(token, "setMyCommands", {"commands": BOT_COMMANDS})
    menu_res = _tg_call(token, "setChatMenuButton", {"menu_button": {"type": "commands"}})
    return {
        "ok": bool(cmd_res.get("ok") and menu_res.get("ok")),
        "commands": cmd_res,
        "menu_button": menu_res,
        "scanner_url": str(scanner_url or "").strip(),
    }


def configure_gas_webhook(token: str, gas_url: str, secret: str) -> Dict[str, Any]:
    """將 Telegram Webhook 指向 Google Apps Script `/exec`，啟用 24H 免開電腦雲端接手模式。"""
    clean_gas = str(gas_url or "").strip()
    clean_sec = str(secret or "").strip()
    if not clean_gas.startswith("https://"):
        return {"ok": False, "error": "GAS 網址必須為有效的 https:// 連結"}
    if not clean_sec:
        return {"ok": False, "error": "缺少 Webhook 驗證密鑰（tg_secret）"}
    sep = "&" if "?" in clean_gas else "?"
    wh_url = f"{clean_gas}{sep}tg_webhook=1&tg_secret={urllib.parse.quote(clean_sec)}"
    res = _tg_call(
        token,
        "setWebhook",
        {
            "url": wh_url,
            "allowed_updates": ["message", "callback_query"],
            "drop_pending_updates": False,
        },
        timeout=15,
    )
    res["webhook_url_masked"] = f"{clean_gas}{sep}tg_webhook=1&tg_secret=***"
    return res


def clear_webhook(token: str, drop_pending: bool = False) -> Dict[str, Any]:
    """解除 Telegram Webhook（切換回本機長輪詢模式前必呼叫）。"""
    return _tg_call(token, "deleteWebhook", {"drop_pending_updates": bool(drop_pending)}, timeout=10)


def _download_telegram_file(token: str, file_id: str) -> bytes:
    info = _tg_call(token, "getFile", {"file_id": file_id}, timeout=12)
    if not info.get("ok"):
        return b""
    fpath = str((info.get("result") or {}).get("file_path") or "").strip()
    if not fpath:
        return b""
    url = _TG_FILE_BASE.format(token=str(token or "").strip(), file_path=fpath)
    try:
        r = requests.get(url, timeout=15)
        if r.status_code == 200:
            return r.content
    except Exception:
        pass
    return b""


def _search_local_sheet(state: Dict[str, Any], query: str, norm_isbn: str = "") -> List[Tuple[str, Dict[str, Any]]]:
    """在本地快取試算表狀態（已購買／實體待購／電子待購）中比對 ISBN 或書名關鍵字。"""
    q_low = str(query or "").strip().lower()
    hits: List[Tuple[str, Dict[str, Any]]] = []
    buckets = (
        ("✅ 已購買", state.get("purchased") or []),
        ("📦 實體待購", state.get("wishlist") or []),
        ("📱 電子待購", state.get("ebook_wishlist") or []),
    )
    for label, rows in buckets:
        for r in rows:
            if not isinstance(r, dict):
                continue
            r_isbn = normalize_isbn(str(r.get("ISBN") or ""))
            r_title = str(r.get("書名") or "")
            r_series = str(r.get("系列名") or "")
            matched = False
            if norm_isbn and r_isbn and r_isbn == norm_isbn:
                matched = True
            elif q_low and (q_low in r_title.lower() or (r_series and q_low in r_series.lower())):
                matched = True
            if matched:
                hits.append((label, r))
    return hits


class _CandidateCache:
    """短期記憶候選書本資料，供 Telegram inline button（64 bytes 上限）回呼時安全還原。"""

    def __init__(self, ttl_sec: int = 1800, max_items: int = 200) -> None:
        self._lock = threading.Lock()
        self._ttl = ttl_sec
        self._max = max_items
        self._store: Dict[str, Tuple[float, Dict[str, Any]]] = {}

    def put(self, book: Dict[str, Any]) -> str:
        now = time.time()
        tok = secrets.token_hex(5)  # 10 chars
        with self._lock:
            expired = [k for k, (ts, _) in self._store.items() if now - ts > self._ttl]
            for k in expired:
                self._store.pop(k, None)
            if len(self._store) >= self._max:
                oldest = sorted(self._store.items(), key=lambda kv: kv[1][0])[: max(1, len(self._store) // 4)]
                for k, _ in oldest:
                    self._store.pop(k, None)
            self._store[tok] = (now, dict(book))
        return tok

    def get(self, tok: str) -> Optional[Dict[str, Any]]:
        now = time.time()
        with self._lock:
            entry = self._store.get(tok)
            if not entry:
                return None
            if now - entry[0] > self._ttl:
                self._store.pop(tok, None)
                return None
            return dict(entry[1])


_CANDIDATE_CACHE = _CandidateCache()


def is_group_chat_id(chat_id: Any) -> bool:
    """群組／超級群組／頻道的 Telegram Chat ID 恆為負數。"""
    return str(chat_id or "").strip().startswith("-")


def build_scanner_button(scanner_url: str, chat_id: Any = None, label: str = "🌐 外部瀏覽器開啟手機版") -> Optional[Dict[str, Any]]:
    """
    統一手機掃碼頁連結按鈕產生器（個人與群組 100% 相容）：
    一律使用標準 `url` 按鈕直接以外部瀏覽器開啟手機版（避免 Telegram 群組報 BUTTON_TYPE_INVALID，也避免內嵌小視窗難操作）。
    """
    u = str(scanner_url or "").strip()
    if not u.startswith("https://"):
        return None
    return {"text": label, "url": u}


TG_WL_FILTERS: Tuple[str, ...] = ("phys", "eb", "rel", "unrel", "all")
TG_WL_FILTER_LABELS: Dict[str, str] = {
    "phys": "📦 實體待購",
    "eb": "📱 電子待購",
    "rel": "🔥 已發售待買",
    "unrel": "⏳ 未來未發售",
    "all": "📚 全部待購",
}
TG_WL_SORTS: Tuple[str, ...] = ("pub_asc", "pub_desc", "added_desc", "publisher", "title")
TG_WL_SORT_LABELS: Dict[str, str] = {
    "pub_asc": "📅 出版 舊→新",
    "pub_desc": "📅 出版 新→舊",
    "added_desc": "🆕 加入新→舊",
    "publisher": "🏢 出版社",
    "title": "🔤 書名",
}

TG_NB_FILTERS: Tuple[str, ...] = ("focus", "vip", "tracked", "all")
TG_NB_FILTER_LABELS: Dict[str, str] = {
    "focus": "👑 關注+追蹤",
    "vip": "👑 僅特別關注",
    "tracked": "⭐ 僅追蹤續集",
    "all": "🆕 全部新書",
}
TG_NB_TIMES: Tuple[str, ...] = ("all", "future", "month", "released")
TG_NB_TIME_LABELS: Dict[str, str] = {
    "all": "📅 全部時間",
    "future": "⏳ 未來未發售",
    "month": "📆 本月發售",
    "released": "✅ 已發售",
}
TG_NB_SORTS: Tuple[str, ...] = ("vip_first", "pub_asc", "pub_desc", "publisher")
TG_NB_SORT_LABELS: Dict[str, str] = {
    "vip_first": "👑 關注優先",
    "pub_asc": "📅 出版 舊→新",
    "pub_desc": "📅 出版 新→舊",
    "publisher": "🏢 出版社",
}
TG_UPCOMING_DAYS: Tuple[int, ...] = (7, 14, 30, 60, 365)
TG_UPCOMING_DAY_LABELS: Dict[int, str] = {
    7: "7 天內",
    14: "14 天內",
    30: "30 天內",
    60: "60 天內",
    365: "全部未來",
}
TG_PAGE_SIZES: Tuple[int, ...] = (5, 10, 15, 20)


def get_telegram_display_prefs(cfg: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """讀取並正規化 Telegram 待購清單／新書清單／近期發售預設顯示規則（本機輪詢與 24H GAS 雲端共用契約）。"""
    ncfg = (cfg or {}).get("notifications") or {}
    wl_filter = str(ncfg.get("telegram_wishlist_default_filter") or "phys").strip().lower()
    if wl_filter not in TG_WL_FILTERS:
        wl_filter = "phys"
    wl_sort = str(ncfg.get("telegram_wishlist_default_sort") or "pub_asc").strip().lower()
    if wl_sort not in TG_WL_SORTS:
        wl_sort = "pub_asc"
    nb_filter = str(ncfg.get("telegram_newbooks_default_filter") or "focus").strip().lower()
    if nb_filter not in TG_NB_FILTERS:
        nb_filter = "focus"
    nb_time = str(ncfg.get("telegram_newbooks_default_time") or "all").strip().lower()
    if nb_time not in TG_NB_TIMES:
        nb_time = "all"
    nb_sort = str(ncfg.get("telegram_newbooks_default_sort") or "vip_first").strip().lower()
    if nb_sort not in TG_NB_SORTS:
        nb_sort = "vip_first"
    try:
        upcoming_days = int(ncfg.get("telegram_upcoming_default_days") or 30)
    except (TypeError, ValueError):
        upcoming_days = 30
    if upcoming_days not in TG_UPCOMING_DAYS:
        upcoming_days = 30
    try:
        page_size = int(ncfg.get("telegram_page_size") or 10)
    except (TypeError, ValueError):
        page_size = 10
    if page_size not in TG_PAGE_SIZES:
        page_size = 10
    return {
        "wl_filter": wl_filter,
        "wl_sort": wl_sort,
        "nb_filter": nb_filter,
        "nb_time": nb_time,
        "nb_sort": nb_sort,
        "upcoming_days": upcoming_days,
        "page_size": page_size,
    }


def _next_in_seq(cur: str, seq: Tuple[str, ...]) -> str:
    return seq[(seq.index(cur) + 1) % len(seq)] if cur in seq else seq[0]


def _sort_wishlist_items(items: List[Tuple[str, Dict[str, Any], int]], sort_by: str) -> List[Tuple[str, Dict[str, Any], int]]:
    """對待購清單 (來源徽章, 書本列, 原索引) 依指定規則排序。"""
    def _pd(r: Dict[str, Any]) -> str:
        return str(r.get("出版日") or "").strip()[:10]

    def _title(r: Dict[str, Any]) -> str:
        return str(r.get("書名") or "").strip().lower()

    if sort_by == "pub_desc":
        dated = [it for it in items if _pd(it[1])]
        undated = [it for it in items if not _pd(it[1])]
        dated.sort(key=lambda it: (_pd(it[1]), _title(it[1])), reverse=True)
        undated.sort(key=lambda it: _title(it[1]))
        return dated + undated
    if sort_by == "added_desc":
        return sorted(
            items,
            key=lambda it: (str(it[1].get("新增日期") or it[1].get("更新時間") or "").strip(), it[2]),
            reverse=True,
        )
    if sort_by == "publisher":
        return sorted(
            items,
            key=lambda it: (
                str(it[1].get("出版社") or "").strip() or "\uffff",
                _pd(it[1]) or "9999-99-99",
                _title(it[1]),
            ),
        )
    if sort_by == "title":
        return sorted(items, key=lambda it: (_title(it[1]), _pd(it[1]) or "9999-99-99"))
    # default: pub_asc
    return sorted(
        items,
        key=lambda it: (0 if _pd(it[1]) else 1, _pd(it[1]) or "9999-99-99", _title(it[1])),
    )


def _sort_newbook_items(items: List[Dict[str, Any]], sort_by: str) -> List[Dict[str, Any]]:
    """對新書清單依指定規則排序。"""
    def _pd(b: Dict[str, Any]) -> str:
        return str(b.get("publish_date") or "").strip()[:10]

    def _title(b: Dict[str, Any]) -> str:
        return str(b.get("title") or "").strip().lower()

    def _rank(b: Dict[str, Any]) -> int:
        if b.get("is_vip"):
            return 0
        if b.get("is_tracked") or b.get("status") == "tracked":
            return 1
        return 2

    if sort_by == "pub_asc":
        return sorted(items, key=lambda b: (0 if _pd(b) else 1, _pd(b) or "9999-99-99", _rank(b), _title(b)))
    if sort_by == "pub_desc":
        dated = [b for b in items if _pd(b)]
        undated = [b for b in items if not _pd(b)]
        dated.sort(key=lambda b: (_pd(b), -_rank(b), _title(b)), reverse=True)
        undated.sort(key=lambda b: (_rank(b), _title(b)))
        return dated + undated
    if sort_by == "publisher":
        return sorted(
            items,
            key=lambda b: (
                str(b.get("publisher") or "").strip() or "\uffff",
                _pd(b) or "9999-99-99",
                _title(b),
            ),
        )
    # default: vip_first
    return sorted(items, key=lambda b: (_rank(b), 0 if _pd(b) else 1, _pd(b) or "9999-99-99", _title(b)))


def build_main_menu_markup(scanner_url: str = "", chat_id: Any = None) -> Dict[str, Any]:
    """產生 BookTracker Telegram 原生互動功能主選單（個人／群組全相容）。"""
    rows: List[List[Dict[str, Any]]] = [
        [
            {"text": "📅 近期發售新書", "callback_data": "m:week"},
            {"text": "🛒 待購清單總覽", "callback_data": "m:wl"},
        ],
        [
            {"text": "🧩 斷集缺卷清單", "callback_data": "m:gap:0"},
            {"text": "📊 書庫統計總覽", "callback_data": "m:stats"},
        ],
        [
            {"text": "🆕 新書清單總覽", "callback_data": "m:new"},
            {"text": "✍️ 簽名書清單", "callback_data": "m:sig:0"},
        ],
        [
            {"text": "🔍 查書與拍照說明", "callback_data": "m:search"},
            {"text": "🎨 社團／創作者", "callback_data": "m:creators"},
        ],
    ]
    btn_url = build_scanner_button(scanner_url, chat_id=chat_id)
    if btn_url:
        rows.append([btn_url])
    return {"inline_keyboard": rows}


def _build_scanner_markup(scanner_url: str, chat_id: Any = None) -> Dict[str, Any]:
    rows: List[List[Dict[str, Any]]] = [[{"text": "🏠 開啟功能主選單", "callback_data": "m:home"}]]
    btn_url = build_scanner_button(scanner_url, chat_id=chat_id)
    if btn_url:
        rows.append([btn_url])
    return {"inline_keyboard": rows}


def _build_book_action_markup(tok: str, scanner_url: str = "", chat_id: Any = None) -> Dict[str, Any]:
    rows: List[List[Dict[str, Any]]] = [
        [
            {"text": "📦 加實體待購", "callback_data": f"add:physical:{tok}"},
            {"text": "📱 加電子待購", "callback_data": f"add:ebook:{tok}"},
        ],
        [
            {"text": "✅ 記為已購買", "callback_data": f"add:purchased:{tok}"},
            {"text": "🏠 返回主選單", "callback_data": "m:home"},
        ],
    ]
    btn_url = build_scanner_button(scanner_url, chat_id=chat_id, label="🌐 開啟手機掃碼頁")
    if btn_url:
        rows.append([btn_url])
    return {"inline_keyboard": rows}


def _collect_top_creators_and_circles(state: Dict[str, Any]) -> Tuple[List[Tuple[str, int]], List[Tuple[str, int]]]:
    au_cnt: Counter = Counter()
    cir_cnt: Counter = Counter()
    for fld in ("purchased", "wishlist", "ebook_wishlist"):
        for r in (state.get(fld) or []):
            if not isinstance(r, dict):
                continue
            for raw_k in ("作者", "繪師"):
                val = str(r.get(raw_k) or "").strip()
                if val:
                    for part in val.replace("／", "/").split("/"):
                        name = part.strip()
                        if len(name) >= 2:
                            au_cnt[name] += 1
            cir = str(r.get("社團") or "").strip()
            if len(cir) >= 2:
                cir_cnt[cir] += 1
    return au_cnt.most_common(6), cir_cnt.most_common(4)


def render_menu_view(
    route_key: str,
    *,
    state: Dict[str, Any],
    latest: Dict[str, Any],
    cfg: Dict[str, Any],
    scanner_url: str = "",
    chat_id: Any = None,
) -> Tuple[str, Dict[str, Any]]:
    """
    統一原生選單視圖產生器（全部委派 core/analytics.py 與 core/rules/title.py 唯一真相源，純唯讀零副作用）。
    回傳 (html_text, inline_keyboard_markup)。
    """
    parts = str(route_key or "m:home").split(":")
    sec = parts[1] if len(parts) > 1 else "home"
    home_row = [{"text": "🏠 返回主選單", "callback_data": "m:home"}]

    if sec == "home":
        txt = (
            "📚 <b>BookTracker 追書小幫手選單</b>\n"
            "點下方按鈕直接在聊天室瀏覽書庫與新書，或直接輸入 <b>ISBN／書名</b>／<b>傳條碼照片</b> 立即查書入庫！"
        )
        return txt, build_main_menu_markup(scanner_url=scanner_url, chat_id=chat_id)

    if sec == "week":
        prefs = get_telegram_display_prefs(cfg)
        days = prefs["upcoming_days"]
        if len(parts) > 2:
            raw_d = str(parts[2] or "").strip().lower()
            if raw_d == "all":
                days = 365
            else:
                try:
                    cand_d = int(raw_d)
                    if cand_d in TG_UPCOMING_DAYS:
                        days = cand_d
                except ValueError:
                    pass
        try:
            page = max(0, int(parts[3])) if len(parts) > 3 else 0
        except ValueError:
            page = 0
        upcoming = compute_upcoming_releases(
            state,
            latest.get("books") or [],
            days_ahead=days,
            vip_cfg=cfg.get("vip_watch"),
        )
        day_lbl = TG_UPCOMING_DAY_LABELS.get(days, f"{days} 天內")
        per_page = prefs["page_size"]
        total = len(upcoming)
        max_page = max(0, (total - 1) // per_page)
        page = min(page, max_page)
        chunk = upcoming[page * per_page : (page + 1) * per_page]
        if not chunk:
            txt = f"📅 <b>近期發售（{day_lbl}・0 本）</b>\n目前此區間內暫無待購或關注書籍發售，可點下方按鈕拉長天數或切換查看全部新書。"
        else:
            lines = [f"📅 <b>近期發售（{day_lbl}・共 {total} 本・第 {page + 1}/{max_page + 1} 頁）</b>"]
            for idx, it in enumerate(chunk, start=page * per_page + 1):
                dt = str(it.get("publish_date") or "")
                t = _html.escape(str(it.get("title") or ""))
                src = _html.escape(str(it.get("source_label") or it.get("publisher") or ""))
                lines.append(f"{idx}. <code>{dt}</code> 《{t}》({src})")
            txt = "\n".join(lines)
        day_row: List[Dict[str, Any]] = [
            {"text": ("• 7天" if days == 7 else "7天"), "callback_data": "m:week:7:0"},
            {"text": ("• 14天" if days == 14 else "14天"), "callback_data": "m:week:14:0"},
            {"text": ("• 30天" if days == 30 else "30天"), "callback_data": "m:week:30:0"},
            {"text": ("• 60天" if days == 60 else "60天"), "callback_data": "m:week:60:0"},
            {"text": ("• 全部" if days == 365 else "全部"), "callback_data": "m:week:365:0"},
        ]
        nav_w: List[Dict[str, Any]] = []
        if page > 0:
            nav_w.append({"text": "⬅️ 上頁", "callback_data": f"m:week:{days}:{page - 1}"})
        if page < max_page:
            nav_w.append({"text": "➡️ 下頁", "callback_data": f"m:week:{days}:{page + 1}"})
        nav_w.append(home_row[0])
        return txt, {
            "inline_keyboard": [
                day_row,
                [{"text": "🆕 改看新書清單總覽（可切全部／未來）", "callback_data": "m:new"}],
                nav_w,
            ]
        }

    if sec == "wl":
        prefs = get_telegram_display_prefs(cfg)
        kind = prefs["wl_filter"]
        sort_by = prefs["wl_sort"]
        page = 0
        if len(parts) == 3 and parts[2] in TG_WL_FILTERS:
            kind = parts[2]
        elif len(parts) == 4:
            if parts[2] in TG_WL_FILTERS:
                kind = parts[2]
            if parts[3] in TG_WL_SORTS:
                sort_by = parts[3]
            else:
                try:
                    page = max(0, int(parts[3]))
                except ValueError:
                    page = 0
        elif len(parts) >= 5:
            if parts[2] in TG_WL_FILTERS:
                kind = parts[2]
            if parts[3] in TG_WL_SORTS:
                sort_by = parts[3]
            try:
                page = max(0, int(parts[4]))
            except ValueError:
                page = 0

        today_s = datetime.now().strftime("%Y-%m-%d")
        phys_items = [("📦", r, i) for i, r in enumerate(state.get("wishlist") or []) if isinstance(r, dict)]
        eb_items = [("📱", r, i + 100000) for i, r in enumerate(state.get("ebook_wishlist") or []) if isinstance(r, dict)]
        mixed_items = phys_items + eb_items
        if kind == "eb":
            rows_src = eb_items
        elif kind == "rel":
            rows_src = [
                it for it in mixed_items
                if str(it[1].get("出版日") or "").strip()[:10]
                and str(it[1].get("出版日") or "").strip()[:10] <= today_s
            ]
        elif kind == "unrel":
            rows_src = [
                it for it in mixed_items
                if str(it[1].get("出版日") or "").strip()[:10]
                and str(it[1].get("出版日") or "").strip()[:10] > today_s
            ]
        elif kind == "all":
            rows_src = mixed_items
        else:
            kind = "phys"
            rows_src = phys_items

        rows_sorted = _sort_wishlist_items(rows_src, sort_by)
        lbl = TG_WL_FILTER_LABELS.get(kind, "📦 實體待購")
        sort_lbl = TG_WL_SORT_LABELS.get(sort_by, "📅 出版近→遠")
        per_page = prefs["page_size"]
        total = len(rows_sorted)
        max_page = max(0, (total - 1) // per_page)
        page = min(page, max_page)
        chunk = rows_sorted[page * per_page : (page + 1) * per_page]
        show_badge = kind in ("rel", "unrel", "all")
        if not chunk:
            txt = f"🛒 <b>{lbl}（0 本）</b>\n<i>排序：{sort_lbl}</i>\n目前沒有符合此條件的待購書籍，可點下方按鈕切換篩選。"
        else:
            lines = [f"🛒 <b>{lbl}（共 {total} 本・第 {page + 1}/{max_page + 1} 頁）</b>\n<i>排序：{sort_lbl}</i>"]
            for idx, (badge, r, _orig) in enumerate(chunk, start=page * per_page + 1):
                t = _html.escape(str(r.get("書名") or ""))
                pub = _html.escape(str(r.get("出版社") or ""))
                pd = str(r.get("出版日") or "")[:10]
                pr = r.get("優惠價") or r.get("定價") or ""
                meta = "｜".join(x for x in (pub, pd, f"${pr}" if pr else "") if x)
                prefix = f"{badge} " if show_badge else ""
                lines.append(f"{idx}. {prefix}《{t}》" + (f"\n   <i>{meta}</i>" if meta else ""))
            txt = "\n".join(lines)

        next_kind = _next_in_seq(kind, TG_WL_FILTERS)
        next_sort = _next_in_seq(sort_by, TG_WL_SORTS)
        kb: List[List[Dict[str, Any]]] = [
            [
                {"text": ("• 📦 實體" if kind == "phys" else "📦 實體"), "callback_data": f"m:wl:phys:{sort_by}:0"},
                {"text": ("• 📱 電子" if kind == "eb" else "📱 電子"), "callback_data": f"m:wl:eb:{sort_by}:0"},
                {"text": ("• 🔥 已發售" if kind == "rel" else "🔥 已發售"), "callback_data": f"m:wl:rel:{sort_by}:0"},
                {"text": ("• ⏳ 未發售" if kind == "unrel" else "⏳ 未發售"), "callback_data": f"m:wl:unrel:{sort_by}:0"},
            ],
            [
                {"text": f"📚 篩選：{lbl} ▸", "callback_data": f"m:wl:{next_kind}:{sort_by}:0"},
                {"text": f"🔄 {sort_lbl} ▸", "callback_data": f"m:wl:{kind}:{next_sort}:0"},
            ],
        ]
        nav: List[Dict[str, Any]] = []
        if page > 0:
            nav.append({"text": "⬅️ 上頁", "callback_data": f"m:wl:{kind}:{sort_by}:{page - 1}"})
        if page < max_page:
            nav.append({"text": "➡️ 下頁", "callback_data": f"m:wl:{kind}:{sort_by}:{page + 1}"})
        nav.append(home_row[0])
        kb.append(nav)
        return txt, {"inline_keyboard": kb}

    if sec == "new":
        prefs = get_telegram_display_prefs(cfg)
        scope = prefs["nb_filter"]
        t_win = prefs["nb_time"]
        sort_by = prefs["nb_sort"]
        page = 0
        if len(parts) == 3:
            if parts[2] in TG_NB_FILTERS:
                scope = parts[2]
            else:
                try:
                    page = max(0, int(parts[2]))
                except ValueError:
                    page = 0
        elif len(parts) >= 6:
            if parts[2] in TG_NB_FILTERS:
                scope = parts[2]
            if parts[3] in TG_NB_TIMES:
                t_win = parts[3]
            if parts[4] in TG_NB_SORTS:
                sort_by = parts[4]
            try:
                page = max(0, int(parts[5]))
            except ValueError:
                page = 0

        today_s = datetime.now().strftime("%Y-%m-%d")
        month_s = today_s[:7]
        all_nb = [b for b in (latest.get("books") or []) if isinstance(b, dict)]
        if scope == "vip":
            scoped = [b for b in all_nb if b.get("is_vip")]
        elif scope == "tracked":
            scoped = [b for b in all_nb if b.get("is_tracked") or b.get("status") == "tracked"]
        elif scope == "all":
            scoped = [
                b for b in all_nb
                if str(b.get("status") or "") not in ("purchased", "wishlist")
                and not b.get("dismissed")
                and not b.get("is_blacklisted")
            ]
        else:
            scope = "focus"
            scoped = [b for b in all_nb if b.get("is_vip") or b.get("is_tracked") or b.get("status") == "tracked"]

        if t_win == "future":
            timed = [b for b in scoped if str(b.get("publish_date") or "").strip()[:10] > today_s]
        elif t_win == "month":
            timed = [b for b in scoped if str(b.get("publish_date") or "").strip()[:7] == month_s]
        elif t_win == "released":
            timed = [
                b for b in scoped
                if str(b.get("publish_date") or "").strip()[:10]
                and str(b.get("publish_date") or "").strip()[:10] <= today_s
            ]
        else:
            t_win = "all"
            timed = scoped

        show_list = _sort_newbook_items(timed, sort_by)
        scope_lbl = TG_NB_FILTER_LABELS.get(scope, "👑 關注+追蹤")
        time_lbl = TG_NB_TIME_LABELS.get(t_win, "📅 全部時間")
        sort_lbl = TG_NB_SORT_LABELS.get(sort_by, "👑 關注優先")
        per_page = prefs["page_size"]
        total = len(show_list)
        max_page = max(0, (total - 1) // per_page)
        page = min(page, max_page)
        chunk = show_list[page * per_page : (page + 1) * per_page]
        fetched_at = str(latest.get("fetched_at") or "尚無紀錄")
        if not chunk:
            txt = (
                f"🆕 <b>{scope_lbl}｜{time_lbl}（0 本）</b>\n"
                f"<i>排序：{sort_lbl}｜更新：{_html.escape(fetched_at)}</i>\n"
                "目前沒有符合此條件的新書，可點下方按鈕切換範圍或時間區間。"
            )
        else:
            lines = [
                f"🆕 <b>{scope_lbl}｜{time_lbl}（共 {total} 本・第 {page + 1}/{max_page + 1} 頁）</b>\n"
                f"<i>排序：{sort_lbl}｜更新：{_html.escape(fetched_at)}</i>"
            ]
            for idx, b in enumerate(chunk, start=page * per_page + 1):
                tag = "👑" if b.get("is_vip") else ("⭐" if (b.get("is_tracked") or b.get("status") == "tracked") else "•")
                t = _html.escape(str(b.get("title") or ""))
                pub = _html.escape(str(b.get("publisher") or ""))
                pd = str(b.get("publish_date") or "")[:10]
                lines.append(f"{idx}. {tag}《{t}》" + (f"（{pub} {pd}）" if (pub or pd) else ""))
            txt = "\n".join(lines)

        next_time = _next_in_seq(t_win, TG_NB_TIMES)
        next_sort = _next_in_seq(sort_by, TG_NB_SORTS)
        kb_n: List[List[Dict[str, Any]]] = [
            [
                {"text": ("• 👑 關注+追蹤" if scope == "focus" else "👑 關注+追蹤"), "callback_data": f"m:new:focus:{t_win}:{sort_by}:0"},
                {"text": ("• 👑 VIP" if scope == "vip" else "👑 VIP"), "callback_data": f"m:new:vip:{t_win}:{sort_by}:0"},
                {"text": ("• ⭐ 續集" if scope == "tracked" else "⭐ 續集"), "callback_data": f"m:new:tracked:{t_win}:{sort_by}:0"},
                {"text": ("• 🆕 全部" if scope == "all" else "🆕 全部"), "callback_data": f"m:new:all:{t_win}:{sort_by}:0"},
            ],
            [
                {"text": f"{time_lbl} ▸", "callback_data": f"m:new:{scope}:{next_time}:{sort_by}:0"},
                {"text": f"🔄 {sort_lbl} ▸", "callback_data": f"m:new:{scope}:{t_win}:{next_sort}:0"},
            ],
        ]
        nav = []
        if page > 0:
            nav.append({"text": "⬅️ 上頁", "callback_data": f"m:new:{scope}:{t_win}:{sort_by}:{page - 1}"})
        if page < max_page:
            nav.append({"text": "➡️ 下頁", "callback_data": f"m:new:{scope}:{t_win}:{sort_by}:{page + 1}"})
        nav.append(home_row[0])
        kb_n.append(nav)
        return txt, {"inline_keyboard": kb_n}

    if sec == "gap":
        prefs = get_telegram_display_prefs(cfg)
        try:
            page = max(0, int(parts[2])) if len(parts) > 2 else 0
        except ValueError:
            page = 0
        gaps = detect_volume_gaps(state)
        per_page = prefs["page_size"]
        total = len(gaps)
        max_page = max(0, (total - 1) // per_page)
        page = min(page, max_page)
        chunk = gaps[page * per_page : (page + 1) * per_page]
        if not chunk:
            txt = "🎉 太棒了！目前藏書中沒有偵測到明顯斷集缺卷。"
        else:
            lines = [f"🧩 <b>斷集缺卷清單（共 {total} 組系列・第 {page + 1}/{max_page + 1} 頁）</b>"]
            for idx, g in enumerate(chunk, start=page * per_page + 1):
                sn = _html.escape(str(g.get("series_name") or ""))
                miss = ", ".join(str(x) for x in (g.get("missing_volumes") or g.get("missing_vols") or [])[:8])
                lines.append(f"{idx}. <b>{sn}</b>：缺第 {miss} 集")
            txt = "\n".join(lines)
        nav = []
        if page > 0:
            nav.append({"text": "⬅️ 上頁", "callback_data": f"m:gap:{page - 1}"})
        if page < max_page:
            nav.append({"text": "➡️ 下頁", "callback_data": f"m:gap:{page + 1}"})
        nav.append(home_row[0])
        return txt, {"inline_keyboard": [nav]}

    if sec == "stats":
        st = compute_collection_stats(state)
        ov = st.get("overview") or {}
        purchased_n = int(ov.get("purchased_count") or len(state.get("purchased") or []))
        phys_n = int(ov.get("physical_wishlist_count") or len(state.get("wishlist") or []))
        ebook_n = int(ov.get("ebook_wishlist_count") or len(state.get("ebook_wishlist") or []))
        total_spend = int(ov.get("total_spent") or 0)
        signed_n = sum(
            1
            for k in ("purchased", "wishlist", "ebook_wishlist")
            for r in (state.get(k) or [])
            if isinstance(r, dict) and is_confirmed_signed_book(r)
        )
        txt = (
            "📊 <b>BookTracker 書庫統計總覽</b>\n"
            f"• ✅ 已購買藏書：<b>{purchased_n}</b> 本\n"
            f"• 📦 實體待購買：<b>{phys_n}</b> 本\n"
            f"• 📱 電子待購買：<b>{ebook_n}</b> 本\n"
            f"• ✍️ 簽名書收藏：<b>{signed_n}</b> 本\n"
            f"• 💰 累計已購金額：<b>NT$ {total_spend:,}</b>"
        )
        return txt, {"inline_keyboard": [[
            {"text": "🛒 看待購清單", "callback_data": "m:wl"},
            {"text": "✍️ 看簽名書", "callback_data": "m:sig:0"},
        ], home_row]}

    if sec == "sig":
        prefs = get_telegram_display_prefs(cfg)
        try:
            page = max(0, int(parts[2])) if len(parts) > 2 else 0
        except ValueError:
            page = 0
        # 嚴格只認 Y 欄（簽名書 == "是"），絕不存取私密簽名收藏
        signed_rows = [
            (lbl, r)
            for lbl, fld in (("✅ 已購", "purchased"), ("📦 待購", "wishlist"), ("📱 電子待購", "ebook_wishlist"))
            for r in (state.get(fld) or [])
            if isinstance(r, dict) and is_confirmed_signed_book(r)
        ]
        per_page = prefs["page_size"]
        total = len(signed_rows)
        max_page = max(0, (total - 1) // per_page)
        page = min(page, max_page)
        chunk = signed_rows[page * per_page : (page + 1) * per_page]
        if not chunk:
            txt = "✍️ <b>簽名書清單（0 本）</b>\n書單中尚無 Y 欄已標記「簽名書=是」的書籍。"
        else:
            lines = [f"✍️ <b>簽名書清單（共 {total} 本・第 {page + 1}/{max_page + 1} 頁）</b>"]
            for idx, (lbl, r) in enumerate(chunk, start=page * per_page + 1):
                t = _html.escape(str(r.get("書名") or ""))
                au = _html.escape(str(r.get("作者") or r.get("繪師") or ""))
                lines.append(f"{idx}. {lbl}《{t}》" + (f"（{au}）" if au else ""))
            txt = "\n".join(lines)
        nav = []
        if page > 0:
            nav.append({"text": "⬅️ 上頁", "callback_data": f"m:sig:{page - 1}"})
        if page < max_page:
            nav.append({"text": "➡️ 下頁", "callback_data": f"m:sig:{page + 1}"})
        nav.append(home_row[0])
        return txt, {"inline_keyboard": [nav]}

    if sec == "search":
        txt = (
            "🔍 <b>聊天室直接查書與拍照掃碼說明</b>\n"
            "• <b>文字查書</b>：直接在聊天室輸入 <b>13 碼 ISBN</b> 或 <b>書名關鍵字</b>，馬上比對你的已購／待購書庫並線上反查，直接點按鈕一鍵入庫！\n"
            "• <b>拍條碼查書</b>：電腦開機並啟用「本機輪詢」時，直接拍下書背條碼傳圖，會離線解碼 ISBN 立即查書！\n"
            "• <b>群組使用提示</b>：在群組內可直接按按鈕或輸入 <code>/menu</code>、<code>/circle 社團</code>、<code>/author 作者</code>；若要在群組直接貼書名／傳條碼照，請於 @BotFather 設定 <code>/setprivacy → Disable</code>。"
        )
        rows_s: List[List[Dict[str, Any]]] = [home_row]
        btn_u = build_scanner_button(scanner_url, chat_id=chat_id)
        if btn_u:
            rows_s.insert(0, [btn_u])
        return txt, {"inline_keyboard": rows_s}

    if sec == "creators":
        top_au, top_cir = _collect_top_creators_and_circles(state)
        kb_c: List[List[Dict[str, Any]]] = []
        au_row: List[Dict[str, Any]] = []
        for idx, (name, cnt) in enumerate(top_au):
            au_row.append({"text": f"🖋️ {name[:12]} ({cnt})", "callback_data": f"m:cr_a:{idx}"})
            if len(au_row) == 2:
                kb_c.append(au_row)
                au_row = []
        if au_row:
            kb_c.append(au_row)
        cir_row: List[Dict[str, Any]] = []
        for idx, (name, cnt) in enumerate(top_cir):
            cir_row.append({"text": f"🎨 {name[:12]} ({cnt})", "callback_data": f"m:cr_c:{idx}"})
            if len(cir_row) == 2:
                kb_c.append(cir_row)
                cir_row = []
        if cir_row:
            kb_c.append(cir_row)
        kb_c.append(home_row)
        txt = (
            "🎨 <b>熱門創作者與同人社團快選</b>\n"
            "點下方按鈕直接查看藏書清單，或直接輸入：\n"
            "• <code>/author 創作者名</code>\n"
            "• <code>/circle 社團名稱</code>"
        )
        return txt, {"inline_keyboard": kb_c}

    if sec in ("cr_a", "cr_c"):
        try:
            idx = int(parts[2]) if len(parts) > 2 else 0
        except ValueError:
            idx = 0
        top_au, top_cir = _collect_top_creators_and_circles(state)
        src_arr = top_au if sec == "cr_a" else top_cir
        if 0 <= idx < len(src_arr):
            target_name = src_arr[idx][0]
            kw = target_name.lower()
            hits_c: List[str] = []
            for lbl, fld in (("✅ 已購", "purchased"), ("📦 待購", "wishlist"), ("📱 電子待購", "ebook_wishlist")):
                for r in (state.get(fld) or []):
                    if not isinstance(r, dict):
                        continue
                    hay = (f"{r.get('作者') or ''} {r.get('繪師') or ''}" if sec == "cr_a" else str(r.get("社團") or "")).lower()
                    if kw in hay:
                        hits_c.append(f"• {lbl}《{_html.escape(str(r.get('書名') or ''))}》")
            icon = "🖋️ 創作者" if sec == "cr_a" else "🎨 同人社團"
            txt = f"{icon}<b>「{_html.escape(target_name)}」藏書（共 {len(hits_c)} 本）</b>\n" + ("\n".join(hits_c[:15]) or "查無紀錄")
            if len(hits_c) > 15:
                txt += f"\n…尚有 {len(hits_c) - 15} 本"
        else:
            txt = "找不到指定的創作者或社團項目，請返回重選。"
        return txt, {"inline_keyboard": [[{"text": "🔙 回到熱門列表", "callback_data": "m:creators"}, home_row[0]]]}

    return render_menu_view("m:home", state=state, latest=latest, cfg=cfg, scanner_url=scanner_url, chat_id=chat_id)


def handle_telegram_update(
    update: Dict[str, Any],
    *,
    cfg: Dict[str, Any],
    storage: Any,
    lookup_fn: Optional[Callable[[str, str, Dict[str, Any]], Dict[str, Any]]] = None,
    quick_add_fn: Optional[Callable[[Dict[str, Any], str], Dict[str, Any]]] = None,
    send_reply: bool = True,
) -> Dict[str, Any]:
    """
    處理單筆 Telegram Update（message 或 callback_query）。
    支援純函式單元測試（send_reply=False 時回傳擬送出的回覆內容，不實際發網路請求）。
    """
    ncfg = cfg.get("notifications") or {}
    token = str(ncfg.get("telegram_bot_token") or "").strip()
    scanner_url = resolve_scanner_webapp_url(cfg)
    log = get_action_logger()

    def _reply(chat_id: Any, text_html: str, reply_markup: Optional[Dict[str, Any]] = None, photo_url: str = "") -> Dict[str, Any]:
        out = {
            "handled": True,
            "chat_id": str(chat_id),
            "text_html": text_html,
            "reply_markup": reply_markup,
            "photo_url": photo_url,
        }
        if not send_reply or not token:
            return out
        if photo_url and photo_url.startswith("http"):
            payload_p: Dict[str, Any] = {
                "chat_id": str(chat_id),
                "photo": photo_url,
                "caption": text_html[:1000],
                "parse_mode": "HTML",
            }
            if reply_markup:
                payload_p["reply_markup"] = reply_markup
            rp = _tg_call(token, "sendPhoto", payload_p)
            if rp.get("ok"):
                out["sent"] = True
                return out
        payload: Dict[str, Any] = {
            "chat_id": str(chat_id),
            "text": text_html[:4000],
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        }
        if reply_markup:
            payload["reply_markup"] = reply_markup
        r = _tg_call(token, "sendMessage", payload)
        out["sent"] = bool(r.get("ok"))
        return out

    # 1. 處理互動按鈕回呼（callback_query）
    cb = update.get("callback_query")
    if isinstance(cb, dict):
        cb_id = str(cb.get("id") or "")
        msg_obj = cb.get("message") or {}
        chat_id = (msg_obj.get("chat") or {}).get("id") or (cb.get("from") or {}).get("id")
        if not is_chat_allowed(cfg, chat_id):
            if send_reply and token and cb_id:
                _tg_call(token, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "未授權的對話 ID", "show_alert": True})
            return {"handled": False, "rejected": True, "reason": "unauthorized"}

        cb_data = str(cb.get("data") or "")
        parts = cb_data.split(":")
        # 1a. 原生互動功能選單切換（原地編輯訊息不洗版）
        if parts and parts[0] == "m":
            state_m = (storage.get_kv("sheet_state") or {}) if storage else {}
            latest_m = (storage.get_kv("latest_fetch") or {}) if storage else {}
            txt_m, mk_m = render_menu_view(
                cb_data,
                state=state_m,
                latest=latest_m,
                cfg=cfg,
                scanner_url=scanner_url,
                chat_id=chat_id,
            )
            msg_id = msg_obj.get("message_id")
            if send_reply and token:
                if cb_id:
                    _tg_call(token, "answerCallbackQuery", {"callback_query_id": cb_id})
                if msg_id:
                    ed = _tg_call(
                        token,
                        "editMessageText",
                        {
                            "chat_id": str(chat_id),
                            "message_id": msg_id,
                            "text": txt_m[:4000],
                            "parse_mode": "HTML",
                            "disable_web_page_preview": True,
                            "reply_markup": mk_m,
                        },
                    )
                    if ed.get("ok") or "message is not modified" in str(ed.get("error") or "").lower():
                        return {"handled": True, "edited": True, "chat_id": str(chat_id), "text_html": txt_m, "reply_markup": mk_m}
                return _reply(chat_id, txt_m, reply_markup=mk_m)
            return {"handled": True, "edited": bool(msg_id), "chat_id": str(chat_id), "text_html": txt_m, "reply_markup": mk_m}

        if len(parts) == 3 and parts[0] == "add":
            dest_code, tok = parts[1], parts[2]
            book = _CANDIDATE_CACHE.get(tok)
            if not book:
                if send_reply and token and cb_id:
                    _tg_call(token, "answerCallbackQuery", {"callback_query_id": cb_id, "text": "此查詢已逾時，請重新查詢後再加入", "show_alert": True})
                return {"handled": True, "expired": True}
            dest_map = {
                "physical": "wishlist_physical",
                "ebook": "wishlist_ebook",
                "purchased": "purchased",
            }
            dest_arg = dest_map.get(dest_code, "wishlist_physical")
            res_add = quick_add_fn(book, dest_arg) if callable(quick_add_fn) else {"ok": False, "error": "未掛載入庫通道"}
            if res_add.get("ok"):
                if res_add.get("duplicate_skipped"):
                    toast_t = f"書單已有《{res_add.get('matched_existing_title') or book.get('title')}》"
                    msg_t = f"ℹ️ <b>已略過重複入庫</b>\n《{_html.escape(str(book.get('title') or ''))}》已在 {res_add.get('destination', '清單')} 中。"
                else:
                    toast_t = f"已加入 {res_add.get('destination', '書單')}！"
                    msg_t = (
                        f"✅ <b>入庫完成</b>\n"
                        f"書名：《{_html.escape(str(book.get('title') or ''))}》\n"
                        f"目標：{_html.escape(str(res_add.get('destination') or dest_code))}\n"
                        f"（已透過統一雲端寫入閘道排程同步並建立回滾快照）"
                    )
                log.success("BOOKS", "books.telegram.quick_add", f"🤖 Telegram 一鍵入庫：《{book.get('title', '')}》→ {dest_arg}")
            else:
                toast_t = f"入庫失敗：{res_add.get('error', '未知錯誤')}"[:180]
                msg_t = f"❌ 入庫失敗：{_html.escape(str(res_add.get('error') or '未知錯誤'))}"
            if send_reply and token and cb_id:
                _tg_call(token, "answerCallbackQuery", {"callback_query_id": cb_id, "text": toast_t[:180]})
            return _reply(chat_id, msg_t)
        return {"handled": False, "reason": "unknown_callback"}

    # 2. 處理一般訊息（文字、指令、條碼相片）
    msg = update.get("message") or update.get("edited_message")
    if not isinstance(msg, dict):
        return {"handled": False, "reason": "no_message"}
    chat_obj = msg.get("chat") or {}
    _record_seen_chat(chat_obj)
    chat_id = chat_obj.get("id")
    if not is_chat_allowed(cfg, chat_id):
        log.warn(
            "SYSTEM",
            "system.telegram.chat_unauthorized",
            f"🤖 收到未在白名單內的 Telegram 訊息（已安全攔截），請至設定頁點「🔍 自動抓取我的 Chat ID」確認並加入白名單。",
        )
        return {"handled": False, "rejected": True, "reason": "unauthorized", "chat_id": str(chat_id or "")}

    state = (storage.get_kv("sheet_state") or {}) if storage else {}
    latest = (storage.get_kv("latest_fetch") or {}) if storage else {}

    # 2a. 條碼相片離線解碼
    photos = msg.get("photo")
    if isinstance(photos, list) and photos:
        best_photo = photos[-1]
        file_id = str(best_photo.get("file_id") or "")
        img_bytes = update.get("_test_photo_bytes")
        if not isinstance(img_bytes, (bytes, bytearray)) and file_id and token:
            img_bytes = _download_telegram_file(token, file_id)
        isbn_decoded = extract_best_isbn_from_image_bytes(bytes(img_bytes or b""))
        if not isbn_decoded:
            return _reply(
                chat_id,
                "📷 <b>暫時未能從照片辨識出清楚的 EAN-13 / ISBN 條碼</b>\n"
                "建議：\n"
                "• 讓條碼保持水平、填滿畫面中央並避免反光重拍一次\n"
                "• 或點下方按鈕開啟「手機即時相機掃碼頁」連續掃描！",
                reply_markup=_build_scanner_markup(scanner_url),
            )
        log.info("BARCODE", "barcode.telegram.decode_photo", f"🤖 Telegram 條碼相片解碼成功：{isbn_decoded}")
        return _handle_book_query(
            chat_id=chat_id,
            query=isbn_decoded,
            state=state,
            cfg=cfg,
            scanner_url=scanner_url,
            lookup_fn=lookup_fn,
            reply_fn=_reply,
            prefix_note=f"📷 已從照片解碼條碼：<code>{isbn_decoded}</code>\n",
        )

    text = str(msg.get("text") or "").strip()
    if not text:
        return {"handled": False, "reason": "empty_text"}

    cmd_parts = text.split(None, 1)
    cmd = cmd_parts[0].lower().split("@")[0]
    arg = cmd_parts[1].strip() if len(cmd_parts) > 1 else ""

    if cmd in ("/start", "/menu", "/help"):
        txt_home, mk_home = render_menu_view(
            "m:home",
            state=state,
            latest=latest,
            cfg=cfg,
            scanner_url=scanner_url,
            chat_id=chat_id,
        )
        return _reply(chat_id, txt_home, reply_markup=mk_home)

    if cmd == "/week":
        txt_w, mk_w = render_menu_view("m:week", state=state, latest=latest, cfg=cfg, scanner_url=scanner_url, chat_id=chat_id)
        return _reply(chat_id, txt_w, reply_markup=mk_w)

    if cmd == "/gap":
        txt_g, mk_g = render_menu_view("m:gap:0", state=state, latest=latest, cfg=cfg, scanner_url=scanner_url, chat_id=chat_id)
        return _reply(chat_id, txt_g, reply_markup=mk_g)

    if cmd == "/stats":
        txt_s, mk_s = render_menu_view("m:stats", state=state, latest=latest, cfg=cfg, scanner_url=scanner_url, chat_id=chat_id)
        return _reply(chat_id, txt_s, reply_markup=mk_s)

    if cmd == "/circle":
        if not arg:
            return _reply(chat_id, "請輸入社團關鍵字，例如：<code>/circle 社團名</code>")
        kw = arg.lower()
        rows_hit: List[str] = []
        for lbl, fld in (("✅ 已購", "purchased"), ("📦 待購", "wishlist"), ("📱 電子待購", "ebook_wishlist")):
            for r in (state.get(fld) or []):
                if not isinstance(r, dict):
                    continue
                c_txt = str(r.get("社團") or "")
                if kw in c_txt.lower():
                    rows_hit.append(f"• {lbl}《{_html.escape(str(r.get('書名') or ''))}》（{_html.escape(c_txt)}）")
        if not rows_hit:
            return _reply(chat_id, f"🎨 書單中尚未找到社團含「{_html.escape(arg)}」的作品。")
        body = f"🎨 <b>社團「{_html.escape(arg)}」相關藏書（{len(rows_hit)} 本）</b>\n" + "\n".join(rows_hit[:15])
        return _reply(chat_id, body)

    if cmd == "/author":
        if not arg:
            return _reply(chat_id, "請輸入作者或繪師關鍵字，例如：<code>/author 名字</code>")
        kw = arg.lower()
        rows_hit = []
        for lbl, fld in (("✅ 已購", "purchased"), ("📦 待購", "wishlist"), ("📱 電子待購", "ebook_wishlist")):
            for r in (state.get(fld) or []):
                if not isinstance(r, dict):
                    continue
                a_txt = f"{r.get('作者') or ''} {r.get('繪師') or ''}"
                if kw in a_txt.lower():
                    rows_hit.append(f"• {lbl}《{_html.escape(str(r.get('書名') or ''))}》")
        if not rows_hit:
            return _reply(chat_id, f"🖋️ 書單中尚未找到作者／繪師含「{_html.escape(arg)}」的作品。")
        body = f"🖋️ <b>創作者「{_html.escape(arg)}」相關藏書（{len(rows_hit)} 本）</b>\n" + "\n".join(rows_hit[:15])
        return _reply(chat_id, body)

    # 2b. 一般輸入：ISBN 或書名查詢
    return _handle_book_query(
        chat_id=chat_id,
        query=text,
        state=state,
        cfg=cfg,
        scanner_url=scanner_url,
        lookup_fn=lookup_fn,
        reply_fn=_reply,
    )


def _handle_book_query(
    *,
    chat_id: Any,
    query: str,
    state: Dict[str, Any],
    cfg: Dict[str, Any],
    scanner_url: str,
    lookup_fn: Optional[Callable[[str, str, Dict[str, Any]], Dict[str, Any]]],
    reply_fn: Callable[..., Dict[str, Any]],
    prefix_note: str = "",
) -> Dict[str, Any]:
    norm_isbn = normalize_isbn(query)
    local_hits = _search_local_sheet(state, query, norm_isbn=norm_isbn)

    lines: List[str] = []
    if prefix_note:
        lines.append(prefix_note.strip())

    if local_hits:
        lines.append(f"📚 <b>你的書庫命中 {len(local_hits)} 筆：</b>")
        for lbl, row in local_hits[:6]:
            t = _html.escape(str(row.get("書名") or ""))
            vol = _html.escape(str(row.get("集數") or ""))
            pub = _html.escape(str(row.get("出版社") or ""))
            suffix = f" ({vol})" if vol and vol not in str(row.get("書名") or "") else ""
            pub_part = f"｜{pub}" if pub else ""
            lines.append(f"• {lbl}《{t}{suffix}》{pub_part}")
    else:
        lines.append(f"🔍 書庫尚未收錄「{_html.escape(query)}」")

    online_best = None
    if callable(lookup_fn):
        try:
            res = lookup_fn(query, norm_isbn, cfg) or {}
            online_best = res.get("best")
        except Exception:
            online_best = None

    if isinstance(online_best, dict) and online_best.get("title"):
        t_on = _html.escape(str(online_best.get("title") or ""))
        au_on = _html.escape(str(online_best.get("author") or "未知"))
        pub_on = _html.escape(str(online_best.get("publisher") or "未知"))
        dt_on = _html.escape(str(online_best.get("publish_date") or "未知"))
        pr_on = online_best.get("sale_price") or online_best.get("list_price") or ""
        st_on = _html.escape(str(online_best.get("store") or ""))
        isbn_on = _html.escape(str(online_best.get("isbn") or norm_isbn or ""))
        lines.append("")
        lines.append(f"🌐 <b>線上書目反查（{st_on}）：</b>")
        lines.append(f"《<b>{t_on}</b>》")
        meta_parts = [f"作者：{au_on}", f"出版社：{pub_on}"]
        if dt_on and dt_on != "未知":
            meta_parts.append(f"出版日：{dt_on}")
        if pr_on:
            meta_parts.append(f"價格：NT${pr_on}")
        if isbn_on:
            meta_parts.append(f"ISBN：<code>{isbn_on}</code>")
        lines.append("｜".join(meta_parts))
        tok = _CANDIDATE_CACHE.put(online_best)
        markup = _build_book_action_markup(tok, scanner_url=scanner_url, chat_id=chat_id)
        return reply_fn(
            chat_id,
            "\n".join(lines),
            reply_markup=markup,
            photo_url=str(online_best.get("image_url") or ""),
        )

    return reply_fn(chat_id, "\n".join(lines), reply_markup=_build_scanner_markup(scanner_url, chat_id=chat_id))


class TelegramPollingService:
    """本機 Telegram Bot 長輪詢背景服務（供電腦開機時即時處理條碼照片解碼與互動查書）。"""

    def __init__(
        self,
        *,
        cfg_loader: Callable[[], Dict[str, Any]],
        storage: Any,
        lookup_fn: Callable[[str, str, Dict[str, Any]], Dict[str, Any]],
        quick_add_fn: Callable[[Dict[str, Any], str], Dict[str, Any]],
    ) -> None:
        self._cfg_loader = cfg_loader
        self._storage = storage
        self._lookup_fn = lookup_fn
        self._quick_add_fn = quick_add_fn
        self._lock = threading.Lock()
        self._stop_ev = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._running = False
        self._last_error = ""
        self._offset = 0
        self._processed_count = 0

    def status(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "running": self._running,
                "last_error": self._last_error,
                "processed_count": self._processed_count,
            }

    def start(self) -> Dict[str, Any]:
        cfg = self._cfg_loader()
        ncfg = cfg.get("notifications") or {}
        token = str(ncfg.get("telegram_bot_token") or "").strip()
        if not token:
            return {"ok": False, "error": "尚未填入 Telegram Bot Token"}
        if not parse_allowed_chat_ids(cfg):
            return {"ok": False, "error": "請先設定至少一組允許的 Telegram Chat ID（安全白名單）"}
        with self._lock:
            if self._running and self._thread and self._thread.is_alive():
                return {"ok": True, "already_running": True}
            self._stop_ev.clear()
            self._last_error = ""
            # 啟動本機長輪詢前先清除舊 Webhook（Telegram 禁止同時啟用 Webhook 與 getUpdates）
            clear_webhook(token, drop_pending=False)
            self._running = True
            self._thread = threading.Thread(target=self._loop, name="BookTracker-TelegramPolling", daemon=True)
            self._thread.start()
        get_action_logger().info("SYSTEM", "system.telegram.polling_start", "🤖 已啟動 Telegram Bot 本機長輪詢（支援條碼拍照離線解碼）")
        return {"ok": True, "running": True}

    def stop(self) -> Dict[str, Any]:
        with self._lock:
            self._stop_ev.set()
            self._running = False
        return {"ok": True, "running": False}

    def _loop(self) -> None:
        log = get_action_logger()
        while not self._stop_ev.is_set():
            cfg = self._cfg_loader()
            ncfg = cfg.get("notifications") or {}
            token = str(ncfg.get("telegram_bot_token") or "").strip()
            mode_cur = normalize_interaction_mode(cfg)
            if not token or not ncfg.get("telegram_enabled") or (mode_cur != "auto" and not ncfg.get("telegram_polling_enabled")):
                self._stop_ev.wait(2.5)
                continue
            try:
                res = _tg_call(
                    token,
                    "getUpdates",
                    {
                        "offset": self._offset,
                        "timeout": 20,
                        "allowed_updates": ["message", "callback_query"],
                    },
                    timeout=26,
                )
                if not res.get("ok"):
                    err_s = str(res.get("error") or "輪詢失敗")
                    with self._lock:
                        self._last_error = err_s
                    self._stop_ev.wait(5.0)
                    continue
                with self._lock:
                    self._last_error = ""
                updates = res.get("result") or []
                for upd in updates:
                    uid = int(upd.get("update_id") or 0)
                    if uid >= self._offset:
                        self._offset = uid + 1
                    try:
                        handle_telegram_update(
                            upd,
                            cfg=cfg,
                            storage=self._storage,
                            lookup_fn=self._lookup_fn,
                            quick_add_fn=self._quick_add_fn,
                            send_reply=True,
                        )
                        with self._lock:
                            self._processed_count += 1
                    except Exception as exc:
                        log.error("SYSTEM", "system.telegram.update_error", f"處理 Telegram 訊息異常：{exc}")
            except Exception as exc:
                with self._lock:
                    self._last_error = str(exc)
                self._stop_ev.wait(5.0)
        with self._lock:
            self._running = False


TELEGRAM_INTERACTION_MODES = ("auto", "cloud_24h", "off")


def normalize_interaction_mode(cfg: Dict[str, Any]) -> str:
    """
    正規化 Telegram 互動模式（預設 'auto'）：
    - 'auto'      ：自動接力（開機啟用本機拍照條碼輪詢；正常關機／右鍵結束時自動交棒 24H GAS 雲端 Webhook）
    - 'cloud_24h' ：固定 24H 雲端接手（全天候 GAS Webhook，不開本機輪詢）
    - 'off'       ：關閉互動（僅發送主動推播通知）
    """
    ncfg = (cfg or {}).get("notifications") or {}
    raw = str(ncfg.get("telegram_interaction_mode") or "").strip().lower()
    if raw in TELEGRAM_INTERACTION_MODES:
        return raw
    return "auto"


def next_interaction_mode(current_mode: str) -> str:
    """點擊整合狀態鈕時依序循環：auto → cloud_24h → off → auto。"""
    cur = current_mode if current_mode in TELEGRAM_INTERACTION_MODES else "auto"
    idx = TELEGRAM_INTERACTION_MODES.index(cur)
    return TELEGRAM_INTERACTION_MODES[(idx + 1) % len(TELEGRAM_INTERACTION_MODES)]


def _sync_and_enable_cloud_webhook(
    cfg: Dict[str, Any],
    *,
    get_gas_fn: Optional[Callable[[], Any]] = None,
    save_cfg_fn: Optional[Callable[[Dict[str, Any]], Any]] = None,
    token_override: str = "",
    sync_commands: bool = True,
) -> Dict[str, Any]:
    """統一同步憑證至 GAS Script Properties 並向 Telegram 註冊 24H Webhook。"""
    ncfg = cfg.get("notifications") or {}
    tok = str(token_override or ncfg.get("telegram_bot_token") or "").strip()
    if not tok:
        return {"ok": False, "error": "請先輸入 Telegram Bot Token"}
    gas_url = str(cfg.get("gas_url") or "").strip()
    if not gas_url.startswith("https://"):
        return {"ok": False, "error": "請先於「連線、書源與外掛」設定有效的 GAS Web App 網址"}
    allowed = parse_allowed_chat_ids(cfg)
    if not allowed:
        return {"ok": False, "error": "請先填入 Telegram Chat ID（或點「🔍 自動抓 Chat ID」）"}

    sec = str(ncfg.get("telegram_webhook_secret") or "").strip() or secrets.token_hex(16)
    if callable(save_cfg_fn) and sec != str(ncfg.get("telegram_webhook_secret") or "").strip():
        save_cfg_fn({"notifications": {"telegram_webhook_secret": sec}})

    if callable(get_gas_fn):
        try:
            gas = get_gas_fn()
            r_gas = gas.save_telegram_settings(
                bot_token=tok,
                allowed_chat_ids=allowed,
                webhook_secret=sec,
                scanner_url=resolve_scanner_webapp_url(cfg),
                display_prefs=get_telegram_display_prefs(cfg),
            )
            if not bool((r_gas or {}).get("ok", True)):
                return {"ok": False, "error": f"同步憑證至 GAS 失敗：{r_gas.get('error', '未知錯誤')}"}
        except Exception as exc:
            return {"ok": False, "error": f"同步憑證至 GAS 失敗（請確認已部署最新 Code.gs）：{exc}"}

    wh_res = configure_gas_webhook(tok, gas_url, sec)
    if wh_res.get("ok") and sync_commands:
        configure_bot_commands_and_menu(tok, scanner_url=resolve_scanner_webapp_url(cfg))
    return wh_res


def apply_interaction_mode(
    target_mode: str,
    *,
    cfg: Dict[str, Any],
    polling_service: Optional[TelegramPollingService],
    get_gas_fn: Optional[Callable[[], Any]] = None,
    save_cfg_fn: Optional[Callable[[Dict[str, Any]], Any]] = None,
    token_override: str = "",
) -> Dict[str, Any]:
    """
    全系統唯一 Telegram 互動模式切換控制入口（auto / cloud_24h / off）：
    確保任何切換都不會造成本機輪詢與 24H Webhook 互相打架。
    """
    mode = target_mode if target_mode in TELEGRAM_INTERACTION_MODES else "auto"
    ncfg = cfg.get("notifications") or {}
    tok = str(token_override or ncfg.get("telegram_bot_token") or "").strip()
    log = get_action_logger()

    if mode == "off":
        if polling_service:
            polling_service.stop()
        if tok:
            clear_webhook(tok, drop_pending=False)
        if callable(save_cfg_fn):
            save_cfg_fn({"notifications": {"telegram_interaction_mode": "off", "telegram_polling_enabled": False}})
        log.info("SYSTEM", "system.telegram.mode_off", "🤖 已切換 Telegram 為「⏸️ 關閉互動（僅主動推播）」模式")
        return {"ok": True, "interaction_mode": "off", "runtime_mode": "push_only"}

    if mode == "cloud_24h":
        if polling_service:
            polling_service.stop()
        res_wh = _sync_and_enable_cloud_webhook(
            cfg,
            get_gas_fn=get_gas_fn,
            save_cfg_fn=save_cfg_fn,
            token_override=tok,
            sync_commands=True,
        )
        if not res_wh.get("ok"):
            return res_wh
        if callable(save_cfg_fn):
            save_cfg_fn({"notifications": {"telegram_interaction_mode": "cloud_24h", "telegram_polling_enabled": False}})
        log.success("SYSTEM", "system.telegram.mode_cloud", "🤖 已切換 Telegram 為「☁️ 固定 24H 雲端接手」模式")
        return {"ok": True, "interaction_mode": "cloud_24h", "runtime_mode": "webhook", "webhook": res_wh}

    # mode == "auto"（預設自動接力：開機立即啟用本機輪詢，正常關機時交棒 24H 雲端）
    if callable(save_cfg_fn):
        save_cfg_fn({
            "notifications": {
                "telegram_interaction_mode": "auto",
                "telegram_polling_enabled": True,
                "telegram_enabled": True if tok else bool(ncfg.get("telegram_enabled")),
            }
        })
    if polling_service and tok and parse_allowed_chat_ids(cfg):
        st_res = polling_service.start()
        if not st_res.get("ok"):
            return st_res
        log.success("SYSTEM", "system.telegram.mode_auto", "🤖 已切換 Telegram 為「🔁 自動接力（開機本機拍照輪詢 ⇄ 關機自動交棒 24H 雲端）」模式")
        return {"ok": True, "interaction_mode": "auto", "runtime_mode": "polling"}
    return {
        "ok": True,
        "interaction_mode": "auto",
        "runtime_mode": "push_only",
        "hint": "已設為預設自動接力；填妥 Token 與 Chat ID 後將自動啟動本機輪詢。",
    }


def handoff_to_cloud_webhook_on_shutdown(
    cfg: Dict[str, Any],
    *,
    polling_service: Optional[TelegramPollingService],
    get_gas_fn: Optional[Callable[[], Any]] = None,
    save_cfg_fn: Optional[Callable[[Dict[str, Any]], Any]] = None,
    timeout_sec: float = 5.0,
) -> Dict[str, Any]:
    """
    v5.1.22 優雅關機自動交棒（系統匣右鍵結束或 /api/system/shutdown）：
    - 先立即停止本機輪詢；
    - 若 telegram_enabled 為 True 且互動模式為 'auto'，在限時內（預設 5 秒）自動將 Webhook 交棒給 24H GAS 雲端（電腦離線模式），
      逾時或離線絕不阻塞關機！
    """
    if polling_service:
        try:
            polling_service.stop()
        except Exception:
            pass
    ncfg = (cfg or {}).get("notifications") or {}
    if not ncfg.get("telegram_enabled"):
        return {"ok": True, "skipped": True, "reason": "disabled"}
    if normalize_interaction_mode(cfg) != "auto":
        return {"ok": True, "skipped": True, "reason": "not_auto_mode"}
    tok = str(ncfg.get("telegram_bot_token") or "").strip()
    gas_url = str((cfg or {}).get("gas_url") or "").strip()
    if not tok or not gas_url.startswith("https://") or not parse_allowed_chat_ids(cfg):
        return {"ok": True, "skipped": True, "reason": "incomplete_config"}

    result_box: Dict[str, Any] = {"ok": False, "timeout": True}

    def _do_handoff():
        try:
            res = _sync_and_enable_cloud_webhook(
                cfg,
                get_gas_fn=get_gas_fn,
                save_cfg_fn=save_cfg_fn,
                sync_commands=False,
            )
            result_box.clear()
            result_box.update(res)
        except Exception as exc:
            result_box.clear()
            result_box.update({"ok": False, "error": str(exc)})

    th = threading.Thread(target=_do_handoff, name="BookTracker-TelegramHandoff", daemon=True)
    th.start()
    th.join(timeout=max(1.0, float(timeout_sec)))
    log = get_action_logger()
    if result_box.get("ok"):
        log.success("SYSTEM", "system.telegram.handoff_cloud", "🤖 優雅關機前已自動交棒 Telegram 至「☁️ 24H GAS 雲端離線接手」模式")
    else:
        log.warn("SYSTEM", "system.telegram.handoff_skip", f"🤖 關機交棒 24H 雲端未完成（不阻擋關機）：{result_box.get('error') or '逾時'}")
    return result_box
