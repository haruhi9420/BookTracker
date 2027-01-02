"""Google Apps Script（GAS）Web App 橋接客戶端。"""

from __future__ import annotations

import time
from typing import Any, Dict, List, Optional
import requests

_RETRYABLE_STATUS = {429, 500, 502, 503, 504}
_SAFE_RETRY_ACTIONS = {
    "ping", "check_revision", "get_state", "get_legacy_data",
    "init_sheets", "sort_sheets", "get_changes_since", "get_cloud_rollback",
}
_HEAVY_WRITE_ACTIONS = {
    "init_sheets", "replace_wishlist", "merge_purchased", "refresh_and_fix_sheets",
    "add_books", "sync_tracked_series", "sync_doujin_circles", "apply_sync_batch",
    "sync_hidden_table", "batch_normalize_and_delete", "batch_delete_books",
    "batch_update_books", "reset_purchased_media", "drive_backup_finalize",
}


class GasClientError(RuntimeError):
    pass


class GasClient:
    def __init__(self, gas_url: str, token: str = "", timeout: int = 45):
        self.gas_url = (gas_url or "").strip()
        self.token = (token or "").strip()
        self.timeout = timeout

    def is_configured(self) -> bool:
        return bool(self.gas_url and self.gas_url.startswith("http"))

    def _post(self, action: str, payload: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        if not self.is_configured():
            raise GasClientError("尚未設定 Google Apps Script 網頁應用程式網址（請先至「系統設定」填入）。")

        body: Dict[str, Any] = {"action": action, "token": self.token}
        if payload:
            body.update(payload)

        max_attempts = 3 if action in _SAFE_RETRY_ACTIONS else 2
        req_timeout = max(self.timeout, 120) if action in _HEAVY_WRITE_ACTIONS else self.timeout
        last_err: Optional[Exception] = None

        for attempt in range(1, max_attempts + 1):
            try:
                resp = requests.post(
                    self.gas_url,
                    json=body,
                    headers={"Content-Type": "application/json; charset=utf-8"},
                    timeout=req_timeout,
                    allow_redirects=True,
                )
            except requests.RequestException as exc:
                last_err = exc
                # 重型寫入若為逾時（GAS 可能仍在伺服器端持有 DocumentLock 執行中），絕不立即重試疊鎖！
                if isinstance(exc, requests.Timeout) and action in _HEAVY_WRITE_ACTIONS:
                    raise GasClientError(f"Google Apps Script 寫入回應逾時（已停止重試避免疊鎖，將由背景稍後重推）：{exc}") from exc
                if attempt < max_attempts:
                    time.sleep(1.5 * attempt)
                    continue
                raise GasClientError(f"無法連線到 Google Apps Script（重試 {max_attempts} 次仍失敗）：{exc}") from exc

            if resp.status_code in _RETRYABLE_STATUS and attempt < max_attempts:
                time.sleep(1.5 * attempt)
                continue
            if resp.status_code != 200:
                raise GasClientError(f"Google Apps Script 回傳 HTTP {resp.status_code}：{resp.text[:250]}")

            try:
                data = resp.json()
            except Exception as exc:
                raise GasClientError(
                    "Google Apps Script 回傳非 JSON 內容（請確認部署時「誰可以存取」已選「所有人」並使用 /exec 網址）。"
                    f"\n回應片段：{resp.text[:200]}"
                ) from exc

            if not data.get("ok"):
                raise GasClientError(data.get("error") or "Google Apps Script 回傳失敗")
            return data

        raise GasClientError(f"無法連線到 Google Apps Script：{last_err}")

    def ping(self) -> Dict[str, Any]:
        return self._post("ping")

    def check_revision(self) -> Dict[str, Any]:
        """v3.0.2：極輕量雲端版本戳查詢（不讀取任何試算表儲存格，回應 < 80 bytes）。"""
        return self._post("check_revision").get("result", {})

    def init_sheets(self) -> Dict[str, Any]:
        return self._post("init_sheets").get("result", {})

    def get_legacy_data(self) -> Dict[str, Any]:
        return self._post("get_legacy_data").get("result", {})

    def get_state(self) -> Dict[str, Any]:
        return self._post("get_state").get("result", {})

    def add_books(
        self,
        books: List[Dict[str, Any]],
        target_sheet: str = "auto",
        force_allow_duplicates: bool = False,
    ) -> Dict[str, Any]:
        return self._post(
            "add_books",
            {
                "books": books,
                "target_sheet": target_sheet,
                "force_allow_duplicates": bool(force_allow_duplicates),
            },
        ).get("result", {})

    def replace_wishlist(
        self,
        physical_books: List[Dict[str, Any]],
        ebook_books: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        return self._post(
            "replace_wishlist",
            {"physical_books": physical_books, "ebook_books": ebook_books if ebook_books is not None else []},
        ).get("result", {})

    def transfer_purchased(
        self,
        book_keys: Optional[List[str]] = None,
        source_sheet: str = "both",
    ) -> Dict[str, Any]:
        return self._post(
            "transfer_purchased",
            {"book_keys": book_keys or [], "source_sheet": source_sheet},
        ).get("result", {})

    def sync_tracked_series(self, series_list: List[Dict[str, Any]]) -> Dict[str, Any]:
        return self._post("sync_tracked_series", {"series_list": series_list}).get("result", {})

    def sync_doujin_circles(self, circles: List[Dict[str, Any]]) -> Dict[str, Any]:
        """v4.13.0：將同人社團名單與新刊通知開關同步寫入公開分頁「同人社團」。"""
        return self._post("sync_doujin_circles", {"circles": circles or []}).get("result", {})

    def get_doujin_circles(self) -> Dict[str, Any]:
        """v4.13.0：從試算表「同人社團」分頁讀取最新社團名單。"""
        return self._post("get_doujin_circles").get("result", {})

    def sort_sheets(self) -> Dict[str, Any]:
        return self._post("sort_sheets").get("result", {})

    def refresh_and_fix_sheets(
        self,
        physical_publishers: Optional[List[str]] = None,
        ebook_publishers: Optional[List[str]] = None,
        default_target_sheet: str = "ebook",
        series_target_overrides: Optional[Dict[str, str]] = None,
    ) -> Dict[str, Any]:
        """一鍵刷新並修正現有試算表：移除系列名欄位、統一出版社名稱、依系列專屬釘選＋雙向出版社規則自動分流並重排。"""
        return self._post(
            "refresh_and_fix_sheets",
            {
                "physical_publishers": physical_publishers if physical_publishers is not None else ["東立"],
                "ebook_publishers": ebook_publishers or [],
                "default_target_sheet": default_target_sheet or "ebook",
                "series_target_overrides": series_target_overrides or {},
            },
        ).get("result", {})

    def merge_purchased(self, books: List[Dict[str, Any]]) -> Dict[str, Any]:
        """將整理好的歷史「已購買」書單合併寫入「已購買清單(新)」（去重、15 欄對齊並依集數排序）。"""
        return self._post("merge_purchased", {"books": books}).get("result", {})

    def revert_purchased(
        self,
        book_keys: Optional[List[str]] = None,
        title: str = "",
        isbn: str = "",
        target_sheet: str = "auto",
        physical_publishers: Optional[List[str]] = None,
        ebook_publishers: Optional[List[str]] = None,
        default_target_sheet: str = "ebook",
    ) -> Dict[str, Any]:
        """將誤移入「已購買清單(新)」的書籍一鍵退回「待購買清單」或「電子書待購買清單」。"""
        return self._post(
            "revert_purchased",
            {
                "book_keys": book_keys or [],
                "title": title or "",
                "isbn": isbn or "",
                "target_sheet": target_sheet or "auto",
                "physical_publishers": physical_publishers if physical_publishers is not None else ["東立"],
                "ebook_publishers": ebook_publishers or [],
                "default_target_sheet": default_target_sheet or "ebook",
            },
        ).get("result", {})

    def delete_books(
        self,
        sheet_type: str,
        book_keys: Optional[List[str]] = None,
        titles: Optional[List[str]] = None,
        isbns: Optional[List[str]] = None,
        row_num: int = 0,
        record_id: str = "",
        orig_date: str = "",
        orig_price: Any = "",
        orig_note: str = "",
        single_only: bool = True,
    ) -> Dict[str, Any]:
        """從指定分頁（physical / ebook / purchased）安全精準刪除單筆書籍並維持格式與排序。"""
        payload: Dict[str, Any] = {
            "sheet_type": sheet_type,
            "book_keys": book_keys or [],
            "titles": titles or [],
            "isbns": isbns or [],
            "single_only": bool(single_only),
        }
        if row_num:
            payload["row_num"] = int(row_num)
        if record_id:
            payload["record_id"] = str(record_id)
        if orig_date:
            payload["orig_date"] = str(orig_date)
        if orig_price not in (None, ""):
            payload["orig_price"] = orig_price
        if orig_note:
            payload["orig_note"] = str(orig_note)
        return self._post("delete_books", payload).get("result", {})

    def batch_delete_books(self, items: List[Dict[str, Any]]) -> Dict[str, Any]:
        """v3.0.4：單次請求跨分頁批次精準刪除指定單列書籍（每筆嚴格最多刪 1 列）。"""
        return self._post("batch_delete_books", {"items": items or []}).get("result", {})

    def batch_normalize_and_delete(
        self,
        update_items: List[Dict[str, Any]],
        delete_items: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        """v3.0.5：單次原子請求同時執行精準單列刪除與書名集數規格化改名，杜絕半套寫入風險。"""
        return self._post(
            "batch_normalize_and_delete",
            {"update_items": update_items or [], "delete_items": delete_items or []},
        ).get("result", {})

    def restore_rows(self, items: List[Dict[str, Any]]) -> Dict[str, Any]:
        """v3.0.5：一鍵補回先前刪除的完整 15 欄原始資料列（Undo 還原中心專用）。"""
        return self._post("restore_rows", {"items": items or []}).get("result", {})

    def update_book(
        self,
        sheet_type: str,
        book_key: str = "",
        orig_title: str = "",
        orig_isbn: str = "",
        updates: Optional[Dict[str, Any]] = None,
        record_id: str = "",
    ) -> Dict[str, Any]:
        """單筆即時編輯指定分頁的書籍欄位（支援 v4.0 23 欄與系統ID 精準鎖定）。"""
        return self._post(
            "update_book",
            {
                "sheet_type": sheet_type,
                "book_key": book_key or "",
                "orig_title": orig_title or "",
                "orig_isbn": orig_isbn or "",
                "record_id": record_id or "",
                "updates": updates or {},
            },
        ).get("result", {})

    def move_wishlist_target(
        self,
        from_sheet: str,
        to_sheet: str,
        book_key: str = "",
        title: str = "",
        isbn: str = "",
        record_id: str = "",
    ) -> Dict[str, Any]:
        """將待購書籍於「待購買清單（實體）」⇄「電子書待購買清單」間安全搬移。"""
        return self._post(
            "move_wishlist_target",
            {
                "from_sheet": from_sheet,
                "to_sheet": to_sheet,
                "book_key": book_key or "",
                "title": title or "",
                "isbn": isbn or "",
                "record_id": record_id or "",
            },
        ).get("result", {})

    def read_extra_sheets(self, sheet_names: List[str]) -> Dict[str, Any]:
        """v3.0.0：動態讀取使用者在設定頁勾選歸類的任意額外自訂分頁。"""
        return self._post("read_extra_sheets", {"sheet_names": sheet_names or []}).get("result", {})

    def batch_update_books(self, items: List[Dict[str, Any]]) -> Dict[str, Any]:
        """v3.0.0：單次請求批次更新多筆書籍欄位（閱讀狀態／評分／書櫃位置／備註等）。"""
        return self._post("batch_update_books", {"items": items or []}).get("result", {})

    def batch_move_wishlist(
        self,
        from_sheet: str,
        to_sheet: str,
        items: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        """v3.0.0：單次請求批次互轉多筆實體⇄電子待購書籍。"""
        return self._post(
            "batch_move_wishlist",
            {"from_sheet": from_sheet, "to_sheet": to_sheet, "items": items or []},
        ).get("result", {})

    def save_settings_backup(self, snapshot: Dict[str, Any]) -> Dict[str, Any]:
        """v3.0.0：將不含密鑰的個人規則快照備份至試算表隱藏分頁。"""
        return self._post("save_settings_backup", {"snapshot": snapshot or {}}).get("result", {})

    def load_settings_backup(self) -> Dict[str, Any]:
        """v3.0.0：從試算表隱藏分頁還原個人規則快照。"""
        return self._post("load_settings_backup").get("result", {})

    # ── v4.0.0 Local-First 雙向同步・保護鎖・回滾庫・行動封面與新書 ──────────────────

    def apply_sync_batch(self, ops: List[Dict[str, Any]], source: str = "desktop") -> Dict[str, Any]:
        """v4.0.0：批次推送具 op_id 冪等保護的欄位級變更至雲端主表。"""
        return self._post("apply_sync_batch", {"ops": ops or [], "source": source}).get("result", {})

    def get_changes_since(self, since_rev: int = 0) -> Dict[str, Any]:
        """v4.0.0：向雲端 `_BookTracker同步日誌` 增量拉取 `revision > since_rev` 之變更紀錄。"""
        return self._post("get_changes_since", {"since_rev": int(since_rev or 0)}).get("result", {})

    def get_cloud_rollback(self, limit: int = 40) -> Dict[str, Any]:
        """v4.0.0：讀取 `_BookTracker雲端回滾庫` 近期快照（含試算表手動勾選與手機異動）。"""
        return self._post("get_cloud_rollback", {"limit": int(limit or 40)}).get("result", {})

    def restore_cloud_rollback(self, row_num: int) -> Dict[str, Any]:
        """v4.0.0：一鍵還原 `_BookTracker雲端回滾庫` 指定列之 23 欄完整資料。"""
        return self._post("restore_cloud_rollback", {"row_num": int(row_num)}).get("result", {})

    def set_sheet_protection(self, enabled: bool) -> Dict[str, Any]:
        """v4.0.0：一鍵啟用或暫時解除試算表分頁保護鎖（待購清單放行 A 欄勾選）。"""
        return self._post("set_sheet_protection", {"enabled": bool(enabled)}).get("result", {})

    def update_cover_urls(self, items: List[Dict[str, Any]]) -> Dict[str, Any]:
        """v4.0.0：批次寫回封面網址至 `_BookTracker手機精簡索引`（供手機端書架顯示）。"""
        return self._post("update_cover_urls", {"items": items or []}).get("result", {})

    def sync_mobile_newbooks(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        """v4.0.0：將電腦端已抓到的特別關注／追蹤／當月新書與預算摘要同步至雲端供手機檢視。"""
        return self._post("sync_mobile_newbooks", {"payload": payload or {}}).get("result", {})

    def reset_purchased_media(self, preserve_bookwalker: bool = True) -> Dict[str, Any]:
        """v4.3.1：將既有「已購買清單(新)」重設為實體書（預設保留 BOOK☆WALKER 來源與明確手動電子書）。"""
        return self._post(
            "reset_purchased_media",
            {"preserve_bookwalker": bool(preserve_bookwalker)},
        ).get("result", {})

    # ── v4.14.0 試算表 500 萬格配額監控、隱藏鎖定表與 Google Drive 分塊備份 ──────────

    def get_sheet_quota(self) -> Dict[str, Any]:
        """v4.14.0：即時計算 Google 試算表所有分頁總儲存格數與 500 萬格上限佔比。"""
        return self._post("get_sheet_quota", {}).get("result", {})

    def drive_backup_list(self, folder_name: str = "BookTracker_Backups") -> Dict[str, Any]:
        """v4.14.0：列出 Google Drive 備份資料夾內的歷史 SQLite 備份清單。"""
        return self._post("drive_backup_list", {"folder_name": folder_name}).get("result", {})

    def drive_backup_upload_file(
        self,
        file_path: Any,
        *,
        folder_name: str = "BookTracker_Backups",
        keep_count: int = 30,
        chunk_size_bytes: int = 3 * 1024 * 1024,
    ) -> Dict[str, Any]:
        """
        v4.14.0：上傳本機精簡 SQLite 備份檔至 Google Drive（單檔超過 3 MB 自動採分塊上傳以相容 GAS 限制）。
        """
        import base64
        from pathlib import Path
        import uuid

        fp = Path(file_path)
        raw = fp.read_bytes()
        total_size = len(raw)
        if total_size <= chunk_size_bytes:
            b64 = base64.b64encode(raw).decode("ascii")
            return self._post(
                "drive_backup_upload",
                {
                    "filename": fp.name,
                    "folder_name": folder_name,
                    "keep_count": int(keep_count or 30),
                    "content_b64": b64,
                    "total_bytes": total_size,
                },
            ).get("result", {})

        # 分塊上傳協議：init → chunk(0..N-1) → finalize
        upload_id = f"up_{uuid.uuid4().hex[:12]}"
        total_chunks = (total_size + chunk_size_bytes - 1) // chunk_size_bytes
        self._post(
            "drive_backup_init",
            {
                "upload_id": upload_id,
                "filename": fp.name,
                "folder_name": folder_name,
                "total_chunks": total_chunks,
                "total_bytes": total_size,
            },
        )
        for idx in range(total_chunks):
            chunk = raw[idx * chunk_size_bytes : (idx + 1) * chunk_size_bytes]
            self._post(
                "drive_backup_chunk",
                {
                    "upload_id": upload_id,
                    "chunk_index": idx,
                    "content_b64": base64.b64encode(chunk).decode("ascii"),
                },
            )
        return self._post(
            "drive_backup_finalize",
            {
                "upload_id": upload_id,
                "filename": fp.name,
                "folder_name": folder_name,
                "keep_count": int(keep_count or 30),
                "total_chunks": total_chunks,
            },
        ).get("result", {})

    def sync_hidden_table(self, table_name: str, rows: List[Dict[str, Any]]) -> Dict[str, Any]:
        """v4.14.0：將 SQLite 正規表同步至對應之 Google 試算表隱藏鎖定備份分頁。"""
        return self._post(
            "sync_hidden_table",
            {"table_name": str(table_name or ""), "rows": rows or []},
        ).get("result", {})

    def save_telegram_settings(
        self,
        *,
        bot_token: str,
        allowed_chat_ids: List[str],
        webhook_secret: str,
        scanner_url: str = "",
        display_prefs: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """v5.1.23：將 Telegram Bot Token、白名單、Webhook 密鑰與清單預設顯示規則安全存至 GAS Script Properties（供 24H 雲端接手模式使用）。"""
        payload: Dict[str, Any] = {
            "bot_token": str(bot_token or "").strip(),
            "allowed_chat_ids": list(allowed_chat_ids or []),
            "webhook_secret": str(webhook_secret or "").strip(),
            "scanner_url": str(scanner_url or "").strip(),
        }
        if isinstance(display_prefs, dict):
            payload["display_prefs"] = dict(display_prefs)
        return self._post("save_telegram_settings", payload).get("result", {})
