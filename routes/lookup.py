"""
跨書庫反查與瀏覽器伴侶套件「博客來即時搜尋代搜」中繼路由（routes/lookup.py，v5.0.4）：
- 提供執行緒安全的短暫等待佇列，讓電腦端條碼掃描／手動錄入查書時可將條碼或書名交由線上 Chrome/Edge 擴充套件
  使用使用者真實瀏覽器 Session 代搜博客來（完全避開 Cloudflare 403）。
- 若擴充套件未啟動或離線，零延遲自動跳過不阻塞電腦端其他書源反查。
"""

from __future__ import annotations

import threading
import time
import uuid
from typing import Any, Dict, List, Optional, Tuple

from flask import Blueprint, current_app, jsonify, request

from core.logger import get_action_logger
from core.models import BookItem
from core.normalizer import normalize_isbn, normalize_publisher

bp = Blueprint("bt_lookup", __name__)


class BooksExtSearchRelay:
    """電腦端 ↔ 瀏覽器伴侶套件之博客來即時搜尋中繼（非阻塞、逾時自動釋放）。"""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._pending: List[Dict[str, Any]] = []
        self._waiters: Dict[str, Dict[str, Any]] = {}
        self._last_ext_seen_ts: float = 0.0
        self._last_poll_ts: float = 0.0

    def touch_heartbeat(self, *, from_search_poller: bool = False) -> None:
        now = time.time()
        with self._lock:
            self._last_ext_seen_ts = now
            if from_search_poller:
                self._last_poll_ts = now

    def is_online(self, max_age_sec: float = 90.0) -> bool:
        with self._lock:
            return self._last_poll_ts > 0 and (time.time() - self._last_poll_ts) <= max_age_sec

    def enqueue_and_wait(
        self,
        query: str,
        isbn: str = "",
        *,
        timeout_sec: float = 6.5,
        force_wait: bool = False,
    ) -> Tuple[List[Dict[str, Any]], str]:
        q = str(query or "").strip()
        if not q:
            return [], "empty_query"
        if not force_wait and not self.is_online():
            return [], "extension_offline"

        req_id = f"bks_{uuid.uuid4().hex[:10]}"
        ev = threading.Event()
        now = time.time()
        entry = {
            "req_id": req_id,
            "query": q,
            "isbn": normalize_isbn(isbn),
            "created_at": now,
        }
        waiter = {
            "event": ev,
            "items": [],
            "status": "timeout",
            "created_at": now,
        }
        with self._lock:
            # 清理超過 30 秒的過期佇列項
            self._pending = [p for p in self._pending if (now - float(p.get("created_at") or 0)) < 30.0]
            self._pending.append(entry)
            self._waiters[req_id] = waiter

        ev.wait(timeout=max(0.2, float(timeout_sec)))

        with self._lock:
            w = self._waiters.pop(req_id, waiter)
            self._pending = [p for p in self._pending if p.get("req_id") != req_id]
        return list(w.get("items") or []), str(w.get("status") or "timeout")

    def pop_pending(self, limit: int = 3) -> List[Dict[str, Any]]:
        self.touch_heartbeat(from_search_poller=True)
        now = time.time()
        with self._lock:
            self._pending = [p for p in self._pending if (now - float(p.get("created_at") or 0)) < 30.0]
            taken = self._pending[:max(1, min(10, int(limit or 3)))]
            self._pending = self._pending[len(taken):]
            return taken

    def submit_result(
        self,
        req_id: str,
        items: List[Dict[str, Any]],
        *,
        status: str = "ok",
    ) -> bool:
        self.touch_heartbeat(from_search_poller=True)
        rid = str(req_id or "").strip()
        if not rid:
            return False
        with self._lock:
            w = self._waiters.get(rid)
            if not w:
                return False
            w["items"] = list(items or [])
            w["status"] = str(status or "ok")
            w["event"].set()
            return True


_GLOBAL_RELAY = BooksExtSearchRelay()


def get_books_ext_search_relay() -> BooksExtSearchRelay:
    return _GLOBAL_RELAY


def _logger():
    ctx = current_app.config.get("BT_CTX") or {}
    return ctx.get("logger") or get_action_logger()


@bp.route("/api/books/ext_search_books_queue", methods=["GET"])
def api_ext_search_books_queue():
    """供瀏覽器伴侶擴充套件輪詢領取「電腦端即時搜尋博客來」請求。"""
    try:
        limit = int(request.args.get("limit", "3") or 3)
    except Exception:
        limit = 3
    tasks = _GLOBAL_RELAY.pop_pending(limit=limit)
    return jsonify({"ok": True, "tasks": tasks})


@bp.route("/api/books/ext_search_books_result", methods=["POST"])
def api_ext_search_books_result():
    """接收瀏覽器伴侶擴充套件代搜博客來的解析結果，即時喚醒電腦端反查。"""
    data = request.get_json(silent=True) or {}
    req_id = str(data.get("req_id") or "").strip()
    if not req_id:
        return jsonify({"ok": False, "error": "缺少 req_id"}), 400
    raw_items = data.get("items") if isinstance(data.get("items"), list) else []
    status = str(data.get("status") or ("blocked" if data.get("blocked") else "ok")).strip()
    normalized: List[Dict[str, Any]] = []
    for raw in raw_items[:8]:
        if not isinstance(raw, dict):
            continue
        title = str(raw.get("title") or "").strip()
        if not title:
            continue
        b = BookItem.from_raw(
            {
                "title": title,
                "author": str(raw.get("author") or "").strip(),
                "illustrator": str(raw.get("illustrator") or "").strip(),
                "publisher": normalize_publisher(str(raw.get("publisher") or "").strip()),
                "publish_date": str(raw.get("publish_date") or "").strip(),
                "list_price": raw.get("list_price"),
                "sale_price": raw.get("sale_price") or raw.get("list_price"),
                "isbn": normalize_isbn(str(raw.get("isbn") or "")),
                "store": "博客來(套件代搜)",
                "url": str(raw.get("url") or "").strip(),
                "image_url": str(raw.get("image_url") or "").strip(),
            },
            default_store="博客來(套件代搜)",
        )
        normalized.append(b.to_dict())

    matched = _GLOBAL_RELAY.submit_result(req_id, normalized, status=status)
    _logger().info(
        "EXTENSION",
        "extension.books_search.result",
        f"🧩 擴充套件博客來代搜回報（{req_id}｜狀態：{status}｜命中 {len(normalized)} 筆）",
    )
    return jsonify({"ok": True, "matched": matched, "count": len(normalized)})


@bp.route("/api/books/ext_search_books_request", methods=["POST"])
def api_ext_search_books_request():
    """電腦端主動請求線上擴充套件代搜博客來（供測試或前端一鍵觸發）。"""
    data = request.get_json(silent=True) or {}
    q = str(data.get("query") or "").strip()
    isbn = str(data.get("isbn") or "").strip()
    if not q:
        return jsonify({"ok": False, "error": "請提供搜尋關鍵字或 ISBN"}), 400
    timeout_sec = max(0.5, min(12.0, float(data.get("timeout_sec") or 6.5)))
    force_wait = bool(data.get("force_wait", False))
    items, status = _GLOBAL_RELAY.enqueue_and_wait(q, isbn, timeout_sec=timeout_sec, force_wait=force_wait)
    return jsonify({
        "ok": True,
        "status": status,
        "extension_online": _GLOBAL_RELAY.is_online(),
        "items": items,
        "count": len(items),
    })


class KadokawaExtFetchRelay:
    """電腦端 ↔ 瀏覽器伴侶套件之台灣角川官網分類代抓中繼（v5.0.6：直連遇 403 時自動委由 Chrome Session 抓取）。"""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._pending: List[Dict[str, Any]] = []
        self._waiters: Dict[str, Dict[str, Any]] = {}
        self._last_poll_ts: float = 0.0

    def touch_heartbeat(self) -> None:
        with self._lock:
            self._last_poll_ts = time.time()

    def is_online(self, max_age_sec: float = 90.0) -> bool:
        with self._lock:
            return self._last_poll_ts > 0 and (time.time() - self._last_poll_ts) <= max_age_sec

    def enqueue_and_wait(
        self,
        plan: List[Tuple[str, str]],
        *,
        limit: int = 24,
        timeout_sec: float = 11.0,
        force_wait: bool = False,
    ) -> Tuple[List[Dict[str, Any]], str]:
        if not plan:
            return [], "empty_plan"
        if not force_wait and not self.is_online():
            return [], "extension_offline"

        req_id = f"kado_{uuid.uuid4().hex[:10]}"
        ev = threading.Event()
        now = time.time()
        entry = {
            "req_id": req_id,
            "plan": [{"slug": str(slug), "label": str(label)} for slug, label in plan],
            "limit": max(8, min(36, int(limit or 24))),
            "created_at": now,
        }
        waiter = {
            "event": ev,
            "items": [],
            "status": "timeout",
            "created_at": now,
        }
        with self._lock:
            self._pending = [p for p in self._pending if (now - float(p.get("created_at") or 0)) < 45.0]
            self._pending.append(entry)
            self._waiters[req_id] = waiter

        ev.wait(timeout=max(0.2, float(timeout_sec)))

        with self._lock:
            w = self._waiters.pop(req_id, waiter)
            self._pending = [p for p in self._pending if p.get("req_id") != req_id]
        return list(w.get("items") or []), str(w.get("status") or "timeout")

    def pop_pending(self, limit: int = 2) -> List[Dict[str, Any]]:
        self.touch_heartbeat()
        now = time.time()
        with self._lock:
            self._pending = [p for p in self._pending if (now - float(p.get("created_at") or 0)) < 45.0]
            taken = self._pending[:max(1, min(5, int(limit or 2)))]
            self._pending = self._pending[len(taken):]
            return taken

    def submit_result(
        self,
        req_id: str,
        items: List[Dict[str, Any]],
        *,
        status: str = "ok",
    ) -> bool:
        self.touch_heartbeat()
        rid = str(req_id or "").strip()
        if not rid:
            return False
        with self._lock:
            w = self._waiters.get(rid)
            if not w:
                return False
            w["items"] = list(items or [])
            w["status"] = str(status or "ok")
            w["event"].set()
            return True


_KADOKAWA_RELAY = KadokawaExtFetchRelay()


def get_kadokawa_ext_fetch_relay() -> KadokawaExtFetchRelay:
    return _KADOKAWA_RELAY


@bp.route("/api/books/ext_fetch_kadokawa_queue", methods=["GET"])
def api_ext_fetch_kadokawa_queue():
    """供瀏覽器伴侶擴充套件輪詢領取「台灣角川官網 403 降級代抓」任務。"""
    try:
        limit = int(request.args.get("limit", "2") or 2)
    except Exception:
        limit = 2
    tasks = _KADOKAWA_RELAY.pop_pending(limit=limit)
    return jsonify({"ok": True, "tasks": tasks})


@bp.route("/api/books/ext_fetch_kadokawa_result", methods=["POST"])
def api_ext_fetch_kadokawa_result():
    """接收瀏覽器伴侶擴充套件代抓台灣角川官網的解析書單，喚醒等待中的爬蟲。"""
    data = request.get_json(silent=True) or {}
    req_id = str(data.get("req_id") or "").strip()
    if not req_id:
        return jsonify({"ok": False, "error": "缺少 req_id"}), 400
    raw_items = data.get("items") if isinstance(data.get("items"), list) else []
    status = str(data.get("status") or ("blocked" if data.get("blocked") else "ok")).strip()
    cleaned: List[Dict[str, Any]] = []
    seen_urls = set()
    for raw in raw_items[:96]:
        if not isinstance(raw, dict):
            continue
        title = str(raw.get("title") or "").strip()
        url = str(raw.get("url") or "").strip()
        if not title or (url and url in seen_urls):
            continue
        if url:
            seen_urls.add(url)
        cleaned.append({
            "title": title,
            "author": str(raw.get("author") or "").strip(),
            "publisher": "台灣角川",
            "category": str(raw.get("category") or "輕小說").strip(),
            "publish_date": str(raw.get("publish_date") or "").strip(),
            "list_price": raw.get("list_price"),
            "sale_price": raw.get("sale_price") or raw.get("list_price"),
            "store": "台灣角川官網(套件同步)",
            "url": url,
            "image_url": str(raw.get("image_url") or "").strip(),
            "isbn": normalize_isbn(str(raw.get("isbn") or "")),
        })

    matched = _KADOKAWA_RELAY.submit_result(req_id, cleaned, status=status)
    _logger().info(
        "EXTENSION",
        "extension.kadokawa_fetch.result",
        f"🧩 擴充套件台灣角川官網代抓回報（{req_id}｜狀態：{status}｜取得 {len(cleaned)} 筆）",
    )
    return jsonify({"ok": True, "matched": matched, "count": len(cleaned)})
