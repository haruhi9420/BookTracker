"""BookTracker v5.0.15 統一書籍旗標註冊表（BOOK_FLAG_FIELDS）與全寫入入口端到端測試（100% 去識別化）。"""

from __future__ import annotations

from pathlib import Path
import sys
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import app as app_mod
import core.config as cfg_mod
import core.paths as paths_mod
from core.analytics import find_similar_book_groups
from core.storage import LocalStorage


class _SpyGasV515:
    def __init__(self) -> None:
        self.calls: List[tuple[str, Any]] = []
        self.rev = 10

    def is_configured(self) -> bool:
        return True

    def check_revision(self) -> Dict[str, Any]:
        return {"ok": True, "revision": self.rev, "version": app_mod.REQUIRED_GAS_VERSION}

    def apply_sync_batch(self, ops: List[Dict[str, Any]], expected_rev: int = 0, **_kw) -> Dict[str, Any]:
        self.calls.append(("apply_sync_batch", list(ops)))
        self.rev += 1
        return {
            "ok": True,
            "revision": self.rev,
            "results": [{"op_id": op.get("op_id"), "ok": True} for op in ops],
        }

    def sync_hidden_table(self, table_name: str, rows: List[Dict[str, Any]]) -> Dict[str, Any]:
        self.calls.append(("sync_hidden_table", (table_name, list(rows))))
        return {"ok": True, "table": table_name, "count": len(rows)}

    def sync_tracked_series(self, tracked_list: List[Dict[str, Any]]) -> Dict[str, Any]:
        self.calls.append(("sync_tracked_series", list(tracked_list)))
        return {"ok": True, "revision": self.rev, "count": len(tracked_list)}

    def save_settings_backup(self, snapshot: Dict[str, Any]) -> Dict[str, Any]:
        self.calls.append(("save_settings_backup", snapshot))
        return {"ok": True}


def _setup_isolated_client(tmp_path: Path, monkeypatch, state_override: Dict[str, Any]):
    monkeypatch.setattr(paths_mod, "get_app_root", lambda: tmp_path)
    monkeypatch.setattr(paths_mod, "get_bundle_root", lambda: ROOT)
    monkeypatch.setattr(app_mod, "get_app_root", lambda: tmp_path)
    monkeypatch.setattr(app_mod, "get_bundle_root", lambda: ROOT)
    monkeypatch.setattr(cfg_mod, "get_config_path", lambda: tmp_path / "config.json")
    (tmp_path / "data").mkdir(parents=True, exist_ok=True)
    cfg_mod.save_config({
        "gas_url": "https://script.google.com/macros/s/DEMO/exec",
        "gas_token": "demo_token",
        "local_first": {"enabled": True, "debounce_sec": 300},
    })
    spy_gas = _SpyGasV515()
    monkeypatch.setattr(app_mod, "GasClient", lambda *a, **kw: spy_gas)
    storage = LocalStorage()
    storage.set_kv("sheet_state", state_override)
    flask_app = app_mod.create_app()
    flask_app.config["TESTING"] = True
    return flask_app.test_client(), storage, spy_gas


def test_find_similar_book_groups_exposes_signed_flags():
    """find_similar_book_groups 必回傳 orig_signed 與嚴格 is_signed，且不誤判当選者用。"""
    sheet_state = {
        "purchased": [
            {"書名": "【サイン本】範例作品A (01)", "集數": "1", "版本": "普通版", "簽名書": "", "完結": "", "系統ID": "rec_s1"},
            {"書名": "【当選者用】範例作品B (01)", "集數": "1", "版本": "普通版", "簽名書": "", "完結": "", "系統ID": "rec_s2"},
            {"書名": "範例作品C (01)", "集數": "1", "版本": "普通版", "簽名書": "是", "完結": "", "系統ID": "rec_s3"},
        ],
        "wishlist": [],
        "ebook_wishlist": [],
    }
    res = find_similar_book_groups(sheet_state)
    by_rid = {b["record_id"]: b for b in res["all_books"]}
    assert by_rid["rec_s1"]["orig_signed"] == ""
    assert by_rid["rec_s1"]["is_signed"] is True
    assert by_rid["rec_s2"]["orig_signed"] == ""
    assert by_rid["rec_s2"]["is_signed"] is False
    assert by_rid["rec_s3"]["orig_signed"] == "是"
    assert by_rid["rec_s3"]["is_signed"] is True


def test_normalize_books_signed_flag_and_undo_restore_roundtrip(tmp_path, monkeypatch):
    """書名一致化標記簽名書（含自動鎖存與明確勾選）寫入本地＋sheet_undo_history，且一鍵還原完整復原 Y 簽名書。"""
    client, storage, _spy = _setup_isolated_client(
        tmp_path,
        monkeypatch,
        {
            "version": app_mod.REQUIRED_GAS_VERSION,
            "revision": 10,
            "purchased": [
                {
                    "書名": "【直筆サイン入り】範例輕小說 (01)",
                    "集數": "1",
                    "版本": "普通版",
                    "系列名": "範例輕小說",
                    "辨識鍵": "範例輕小說::v1::normal",
                    "系統ID": "rec_norm_sign_1",
                    "ISBN": "9780000000101",
                    "簽名書": "",
                    "完結": "",
                },
                {
                    "書名": "【当選者用】範例抽獎本 (01)",
                    "集數": "1",
                    "版本": "普通版",
                    "系列名": "範例抽獎本",
                    "辨識鍵": "範例抽獎本::v1::normal",
                    "系統ID": "rec_norm_raffle_2",
                    "ISBN": "9780000000102",
                    "簽名書": "",
                    "完結": "",
                },
            ],
            "wishlist": [],
            "ebook_wishlist": [],
            "tracked": [],
        },
    )

    resp = client.post(
        "/api/sheet/normalize_books",
        json={
            "local_first": True,
            "sync_tracked": False,
            "items": [
                {
                    "sheet_type": "purchased",
                    "orig_title": "【直筆サイン入り】範例輕小說 (01)",
                    "orig_isbn": "9780000000101",
                    "book_key": "範例輕小說::v1::normal",
                    "new_title": "範例輕小說 (01)",
                    "new_volume_label": "1",
                    "new_edition": "普通版",
                    "new_series": "範例輕小說",
                    "signed_book": "是",
                    "completed_book": "",
                },
                {
                    "sheet_type": "purchased",
                    "orig_title": "【当選者用】範例抽獎本 (01)",
                    "orig_isbn": "9780000000102",
                    "book_key": "範例抽獎本::v1::normal",
                    "new_title": "範例抽獎本 (01)",
                    "new_volume_label": "1",
                    "new_edition": "普通版",
                    "new_series": "範例抽獎本",
                },
            ],
            "delete_items": [],
        },
    )
    assert resp.status_code == 200
    body = resp.get_json()
    assert body["ok"] is True
    undo_id = body.get("undo_id")
    assert undo_id

    st_after = storage.get_kv("sheet_state")
    rows_by_id = {r["系統ID"]: r for r in st_after["purchased"]}
    assert rows_by_id["rec_norm_sign_1"]["書名"] == "範例輕小說 (01)"
    assert rows_by_id["rec_norm_sign_1"]["簽名書"] == "是"
    # 當選者用未明確傳入 signed_book，絕不可被誤判標亮
    assert rows_by_id["rec_norm_raffle_2"]["書名"] == "範例抽獎本 (01)"
    assert rows_by_id["rec_norm_raffle_2"]["簽名書"] == ""

    # 執行還原中心一鍵還原，書名與 Y 簽名書必同步退回原值
    resp_undo = client.post("/api/sheet/undo_restore", json={"id": undo_id, "local_first": True})
    assert resp_undo.status_code == 200
    assert resp_undo.get_json()["ok"] is True
    st_restored = storage.get_kv("sheet_state")
    rows_restored = {r["系統ID"]: r for r in st_restored["purchased"]}
    assert rows_restored["rec_norm_sign_1"]["書名"] == "【直筆サイン入り】範例輕小說 (01)"
    assert rows_restored["rec_norm_sign_1"]["簽名書"] == ""


def test_affix_commit_strip_auto_locks_signed_and_preserves_undo(tmp_path, monkeypatch):
    """前後綴批次清理去除【サイン本】時，必自動鎖存 Y 簽名書並記入 sheet_undo_history，但絕不誤標【当選者用】。"""
    client, storage, _spy = _setup_isolated_client(
        tmp_path,
        monkeypatch,
        {
            "version": app_mod.REQUIRED_GAS_VERSION,
            "revision": 11,
            "purchased": [
                {
                    "書名": "【サイン本】範例漫畫 (03) (完)",
                    "集數": "3",
                    "版本": "普通版",
                    "系列名": "範例漫畫",
                    "辨識鍵": "範例漫畫::v3::normal",
                    "系統ID": "rec_aff_1",
                    "ISBN": "9780000000201",
                    "簽名書": "",
                    "完結": "",
                },
                {
                    "書名": "【当選者用】範例周邊冊",
                    "集數": "",
                    "版本": "普通版",
                    "系列名": "範例周邊冊",
                    "辨識鍵": "範例周邊冊::v0::normal",
                    "系統ID": "rec_aff_2",
                    "ISBN": "9780000000202",
                    "簽名書": "",
                    "完結": "",
                },
            ],
            "wishlist": [],
            "ebook_wishlist": [],
            "tracked": [],
        },
    )

    resp = client.post(
        "/api/books/affix/commit_strip",
        json={
            "local_first": True,
            "items": [
                {
                    "sheet_type": "purchased",
                    "record_id": "rec_aff_1",
                    "book_key": "範例漫畫::v3::normal",
                    "orig_title": "【サイン本】範例漫畫 (03) (完)",
                    "new_title": "範例漫畫 (03)",
                    "orig_isbn": "9780000000201",
                },
                {
                    "sheet_type": "purchased",
                    "record_id": "rec_aff_2",
                    "book_key": "範例周邊冊::v0::normal",
                    "orig_title": "【当選者用】範例周邊冊",
                    "new_title": "範例周邊冊",
                    "orig_isbn": "9780000000202",
                },
            ],
        },
    )
    assert resp.status_code == 200
    body = resp.get_json()
    assert body["ok"] is True

    st_after = storage.get_kv("sheet_state")
    by_id = {r["系統ID"]: r for r in st_after["purchased"]}
    assert by_id["rec_aff_1"]["書名"] == "範例漫畫 (03)"
    assert by_id["rec_aff_1"]["簽名書"] == "是"
    assert by_id["rec_aff_1"]["完結"] == "是"
    assert by_id["rec_aff_2"]["簽名書"] == ""

    # 還原快照必須含 signed_book 與 completed_book 原值（v5.1.12 統一收斂於 SQLite undo_snapshots）
    from core.rollback_manager import get_rollback_manager
    entries = get_rollback_manager().list_entries()
    assert entries
    full_snap = get_rollback_manager().get_entry(entries[0]["id"])
    rev_map = {u["record_id"]: u["updates"] for u in full_snap["payload"]["revert_updates"]}
    assert rev_map["rec_aff_1"]["signed_book"] == ""
    assert rev_map["rec_aff_1"]["completed_book"] == ""


def test_barcode_commit_new_respects_unified_flags(tmp_path, monkeypatch):
    """條碼／會場手動核對入庫完整寫入 signed_book（Y 簽名書）與 completed_book（Z 完結）。"""
    client, storage, _spy = _setup_isolated_client(
        tmp_path,
        monkeypatch,
        {
            "version": app_mod.REQUIRED_GAS_VERSION,
            "revision": 12,
            "purchased": [],
            "wishlist": [],
            "ebook_wishlist": [],
            "tracked": [],
        },
    )

    resp = client.post(
        "/api/barcode/commit_new",
        json={
            "mode": "new_purchased",
            "local_first": True,
            "book": {
                "title": "會場限定測試書 (10)",
                "volume_label": "10",
                "edition": "限定版",
                "publisher": "範例出版社",
                "isbn": "9780000000301",
                "signed_book": "是",
                "completed_book": "是",
            },
        },
    )
    assert resp.status_code == 200
    body = resp.get_json()
    assert body["ok"] is True
    assert body["book"]["signed_book"] == "是"
    assert body["book"]["completed_book"] == "是"

    st = storage.get_kv("sheet_state")
    assert len(st["purchased"]) == 1
    assert st["purchased"][0]["簽名書"] == "是"
    assert st["purchased"][0]["完結"] == "是"
