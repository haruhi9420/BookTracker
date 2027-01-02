"""
Telegram 雙軌追書機器人與拍照條碼查書引擎（core/telegram_bot.py，v5.1.18）：
- 整合 3 種查書與掃碼體驗：
  1. Bot 選單一鍵開啟 GAS 手機掃碼 Web App（24H 雲端相機掃描）
  2. 直接於聊天室傳送書籍條碼照片 → 本機純 Pillow 離線解碼 EAN-13/ISBN-13 並即時反查書庫＋線上書源
  3. 直接輸入 ISBN／書名或指令（/week、/gap、/stats、/circle、/author）查詢並透過互動按鈕一鍵入庫
- 安全白名單：預設 fail-closed，僅允許設定檔 `telegram_chat_id` 與 `telegram_allowed_chat_ids` 內之對話 ID。
- 所有書籍寫入一律經由主程式注入的 `quick_add_fn`（內部走 CloudWriteGateway + undo_snapshots），絕不繞道寫表單。
"""

from __future__ import annotations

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
    {"command": "start", "description": "開啟歡迎說明與手機掃碼入口"},
    {"command": "help", "description": "查看所有查書與追書指令"},
    {"command": "week", "description": "查詢本週即將發售新書"},
    {"command": "gap", "description": "檢查收藏斷集與缺卷清單"},
    {"command": "stats", "description": "查看書庫藏書統計總覽"},
    {"command": "circle", "description": "查詢同人社團（例：/circle 社團名）"},
    {"command": "author", "description": "查詢作者／繪師作品（例：/author 名字）"},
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
    """設定 Telegram Bot 指令列表與左下角 Menu Button（直開 GAS 手機掃碼 Web App）。"""
    cmd_res = _tg_call(token, "setMyCommands", {"commands": BOT_COMMANDS})
    menu_res: Dict[str, Any] = {"ok": True, "skipped": True}
    clean_url = str(scanner_url or "").strip()
    if clean_url.startswith("https://"):
        menu_res = _tg_call(
            token,
            "setChatMenuButton",
            {
                "menu_button": {
                    "type": "web_app",
                    "text": "📷 掃碼查書",
                    "web_app": {"url": clean_url},
                }
            },
        )
    return {
        "ok": bool(cmd_res.get("ok") and menu_res.get("ok")),
        "commands": cmd_res,
        "menu_button": menu_res,
        "scanner_url": clean_url,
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


def _build_scanner_markup(scanner_url: str) -> Optional[Dict[str, Any]]:
    if not scanner_url or not scanner_url.startswith("https://"):
        return None
    return {
        "inline_keyboard": [
            [{"text": "📷 開啟手機掃碼查書頁（24H）", "web_app": {"url": scanner_url}}]
        ]
    }


def _build_book_action_markup(tok: str, scanner_url: str = "") -> Dict[str, Any]:
    rows: List[List[Dict[str, Any]]] = [
        [
            {"text": "📦 加實體待購", "callback_data": f"add:physical:{tok}"},
            {"text": "📱 加電子待購", "callback_data": f"add:ebook:{tok}"},
        ],
        [
            {"text": "✅ 記為已購買", "callback_data": f"add:purchased:{tok}"},
        ],
    ]
    if scanner_url and scanner_url.startswith("https://"):
        rows.append([{"text": "📷 開啟手機掃碼頁", "web_app": {"url": scanner_url}}])
    return {"inline_keyboard": rows}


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

    if cmd in ("/start", "/help"):
        help_txt = (
            "📚 <b>BookTracker 追書小幫手機器人</b>\n"
            "您可以用三種方式隨時查書與入庫：\n"
            "1️⃣ 點下方按鈕開啟 <b>手機相機掃碼頁</b>（24H 雲端直連）\n"
            "2️⃣ 直接<b>拍下書背條碼傳圖</b>（電腦開機時自動離線解碼查書）\n"
            "3️⃣ 直接輸入 <b>ISBN 或書名關鍵字</b> 立即查已買／待購並一鍵入庫\n\n"
            "<b>快捷指令：</b>\n"
            "• <code>/week</code> — 本週即將發售新書\n"
            "• <code>/gap</code> — 收藏斷集與缺卷清單\n"
            "• <code>/stats</code> — 書庫藏書統計總覽\n"
            "• <code>/circle 社團名</code> — 查同人社團藏書\n"
            "• <code>/author 作者名</code> — 查作者／繪師作品"
        )
        return _reply(chat_id, help_txt, reply_markup=_build_scanner_markup(scanner_url))

    if cmd == "/week":
        upcoming = compute_upcoming_releases(
            state,
            latest.get("books") or [],
            days_ahead=7,
            vip_cfg=cfg.get("vip_watch"),
        )
        if not upcoming:
            return _reply(chat_id, "📅 未來 7 天內暫無待購或關注書籍發售。")
        lines = [f"📅 <b>未來 7 天即將發售（共 {len(upcoming)} 本）</b>"]
        for it in upcoming[:15]:
            dt = str(it.get("publish_date") or "")
            t = _html.escape(str(it.get("title") or ""))
            src = _html.escape(str(it.get("source_label") or it.get("publisher") or ""))
            lines.append(f"• <code>{dt}</code> 《{t}》({src})")
        if len(upcoming) > 15:
            lines.append(f"…其餘 {len(upcoming) - 15} 本請開啟 BookTracker 檢視")
        return _reply(chat_id, "\n".join(lines))

    if cmd == "/gap":
        gaps = detect_volume_gaps(state)
        if not gaps:
            return _reply(chat_id, "🎉 太棒了！目前藏書中沒有偵測到明顯斷集缺卷。")
        lines = [f"🧩 <b>偵測到 {len(gaps)} 組系列有缺卷</b>"]
        for g in gaps[:12]:
            sn = _html.escape(str(g.get("series_name") or ""))
            miss = ", ".join(str(x) for x in (g.get("missing_volumes") or [])[:8])
            lines.append(f"• <b>{sn}</b>：缺第 {miss} 集")
        if len(gaps) > 12:
            lines.append(f"…共 {len(gaps)} 組系列")
        return _reply(chat_id, "\n".join(lines))

    if cmd == "/stats":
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
        return _reply(chat_id, txt)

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
        markup = _build_book_action_markup(tok, scanner_url=scanner_url)
        return reply_fn(
            chat_id,
            "\n".join(lines),
            reply_markup=markup,
            photo_url=str(online_best.get("image_url") or ""),
        )

    return reply_fn(chat_id, "\n".join(lines), reply_markup=_build_scanner_markup(scanner_url))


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
            if not token or not ncfg.get("telegram_enabled") or not ncfg.get("telegram_polling_enabled"):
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
