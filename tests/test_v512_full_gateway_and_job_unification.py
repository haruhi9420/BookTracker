"""
BookTracker v5.0.12 全站雲端寫入閘道與背景任務統一收斂測試（100% 去識別化）：
1. /api/sheet/normalize_books Local-First 秒存（P2 batch_patch + delete with rollback_row、P3 tracked_series + settings_backup、decisions + undo_snapshots）
2. /api/sheet/tracked/update Local-First 秒存與 flush_now 推送驗證
3. /api/sheet/undo_restore 純欄位還原 Local-First 驗證
4. /api/doujin/purge_cancelled Local-First 刪除與回滾快照驗證
5. CloudWriteGateway P3/P4 通道（settings_backup、cover_urls 合併去重、mobile_newbooks）與 Category 3 路由驗證
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import app as app_mod
import core.config as cfg_mod
import core.paths as paths_mod
from core.db.repositories.decisions_repo import DecisionsRepository
from core.db.repositories.sync_queue_repo import SyncQueueRepository
from core.storage import LocalStorage


class _SpyGas:
    """記錄所有被直接或經由 CloudWriteGateway 呼叫的 GAS 方法（不連網）。"""

    def __init__(self) -> None:
        self.calls: List[tuple[str, Any]] = []
        self.rev = 10

    def is_configured(self) -> bool:
        return True

    def check_revision(self) -> Dict[str, Any]:
        self.calls.append(("check_revision", None))
        return {"ok": True, "revision": self.rev, "version": app_mod.REQUIRED_GAS_VERSION}

    def get_state(self) -> Dict[str, Any]:
        self.calls.append(("get_state", None))
        return {
            "ok": True,
            "version": app_mod.REQUIRED_GAS_VERSION,
            "revision": self.rev,
            "purchased": [],
            "wishlist": [],
            "ebook_wishlist": [],
            "tracked": [],
        }

    def apply_sync_batch(self, ops: List[Dict[str, Any]], expected_rev: int = 0, **_kw) -> Dict[str, Any]:
        self.calls.append(("apply_sync_batch", list(ops)))
        self.rev += 1
        return {
            "ok": True,
            "revision": self.rev,
            "results": [{"op_id": op.get("op_id"), "ok": True} for op in ops],
        }

    def sync_tracked_series(self, tracked_list: List[Dict[str, Any]]) -> Dict[str, Any]:
        self.calls.append(("sync_tracked_series", list(tracked_list)))
        self.rev += 1
        return {"ok": True, "revision": self.rev, "count": len(tracked_list)}

    def save_settings_backup(self, snapshot: Dict[str, Any]) -> Dict[str, Any]:
        self.calls.append(("save_settings_backup", snapshot))
        return {"ok": True}

    def update_cover_urls(self, items: List[Dict[str, Any]]) -> Dict[str, Any]:
        self.calls.append(("update_cover_urls", list(items)))
        return {"ok": True, "updated": len(items)}

    def sync_mobile_newbooks(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        self.calls.append(("sync_mobile_newbooks", payload))
        return {"ok": True}

    def sync_hidden_table(self, table_name: str, rows: List[Dict[str, Any]]) -> Dict[str, Any]:
        self.calls.append(("sync_hidden_table", (table_name, list(rows))))
        return {"ok": True, "table": table_name, "count": len(rows)}

    def batch_update_books(self, items: List[Dict[str, Any]]) -> Dict[str, Any]:
        self.calls.append(("batch_update_books", list(items)))
        return {"ok": True, "updated": len(items)}

    def batch_delete_books(self, items: List[Dict[str, Any]]) -> Dict[str, Any]:
        self.calls.append(("batch_delete_books", list(items)))
        return {"ok": True, "deleted": len(items)}

    def batch_normalize_and_delete(self, updates: List[Dict[str, Any]], deletes: List[Dict[str, Any]]) -> Dict[str, Any]:
        self.calls.append(("batch_normalize_and_delete", (list(updates), list(deletes))))
        return {"ok": True, "updated": len(updates), "deleted": len(deletes)}


def _setup_env(tmp_path: Path, monkeypatch, state_override: Dict[str, Any] | None = None):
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
    spy_gas = _SpyGas()
    monkeypatch.setattr(app_mod, "GasClient", lambda *a, **kw: spy_gas)

    st = {
        "version": app_mod.REQUIRED_GAS_VERSION,
        "revision": 10,
        "sheets": [
            {"name": "已購買清單(新)", "rows": 2},
            {"name": "待購買清單", "rows": 1},
            {"name": "電子書待購買清單", "rows": 0},
            {"name": "追蹤系列", "rows": 1},
        ],
        "purchased": [
            {
                "購買日期": "2026-01-10",
                "書名": "星辰旅記 1",
                "集數": "第1集",
                "版本": "普通版",
                "作者": "架空作者甲",
                "繪師": "",
                "出版社": "星海出版",
                "出版日": "2026-01-01",
                "定價": "220",
                "優惠價": "198",
                "書店來源": "範例書店",
                "連結": "",
                "備註": "",
                "載體類型": "實體書",
                "社團": "",
                "ISBN": "9780000000101",
                "辨識鍵": "9780000000101",
                "系統ID": "rec-norm-001",
                "系列名": "星辰旅記",
                "簽名書": "",
                "完結": "",
                "作品群組": "",
            },
            {
                "購買日期": "2026-01-12",
                "書名": "星辰旅記(01)",
                "集數": "第1集",
                "版本": "普通版",
                "作者": "架空作者甲",
                "繪師": "",
                "出版社": "星海出版",
                "出版日": "2026-01-01",
                "定價": "220",
                "優惠價": "198",
                "書店來源": "範例書店",
                "連結": "",
                "備註": "",
                "載體類型": "實體書",
                "社團": "",
                "ISBN": "",
                "辨識鍵": "星辰旅記|1",
                "系統ID": "rec-norm-dup",
                "系列名": "星辰旅記",
                "簽名書": "",
                "完結": "",
                "作品群組": "",
            },
        ],
        "wishlist": [
            {
                "書名": "白雪茶屋記 (02)",
                "集數": "第2集",
                "版本": "普通版",
                "作者": "架空作者乙",
                "出版社": "星海出版",
                "ISBN": "9780000000202",
                "辨識鍵": "9780000000202",
                "系統ID": "rec-wl-002",
                "系列名": "白雪茶屋記",
                "連結": "https://www.melonbooks.co.jp/detail/detail.php?product_id=999888",
                "社團": "星塵工坊",
                "備註": "",
            }
        ],
        "ebook_wishlist": [],
        "tracked": [
            {
                "系列名": "星辰旅記",
                "狀態": "追更中",
                "優先出版社": "星海出版",
                "最後集數": "1",
                "追蹤來源": "已購買清單(新)",
                "待買冊數": 0,
                "已買冊數": 2,
                "最新更新日": "2026-01-12",
                "備註": "",
            }
        ],
    }
    if state_override:
        st.update(state_override)

    storage = LocalStorage()
    storage.set_kv("sheet_state", st)
    flask_app = app_mod.create_app()
    flask_app.config["TESTING"] = True
    return flask_app, spy_gas, storage


def test_normalize_books_local_first_enqueues_gateway_without_blocking_gas(tmp_path, monkeypatch):
    flask_app, spy_gas, storage = _setup_env(tmp_path, monkeypatch)
    client = flask_app.test_client()

    resp = client.post(
        "/api/sheet/normalize_books",
        json={
            "items": [
                {
                    "sheet_type": "purchased",
                    "record_id": "rec-norm-001",
                    "book_key": "9780000000101",
                    "orig_title": "星辰旅記 1",
                    "orig_isbn": "9780000000101",
                    "new_title": "星辰旅記 (01)",
                    "new_volume_label": "第1集",
                    "completed_book": "是",
                }
            ],
            "delete_items": [
                {
                    "sheet_type": "purchased",
                    "record_id": "rec-norm-dup",
                    "book_key": "星辰旅記|1",
                    "orig_title": "星辰旅記(01)",
                    "orig_isbn": "",
                }
            ],
            "mark_series_completed": "星辰旅記",
        },
    )
    assert resp.status_code == 200
    body = resp.get_json()
    assert body["ok"] is True
    assert body["local_first"] is True
    assert body["updated"] == 1
    assert body["deleted"] == 1
    assert body["marked_series_completed"] == "星辰旅記"
    assert "sync_status" in body

    # 絕不直接在 HTTP handler 同步呼叫 GAS 寫入
    direct_writes = [
        name for name, _ in spy_gas.calls
        if name in ("batch_update_books", "batch_delete_books", "batch_normalize_and_delete", "sync_tracked_series", "save_settings_backup")
    ]
    assert direct_writes == [], f"Local-First normalize_books 不得直呼 GAS：{direct_writes}"

    # 驗證本機 sheet_state 已即時更新與刪除
    st_after = storage.get_kv("sheet_state")
    assert len(st_after["purchased"]) == 1
    assert st_after["purchased"][0]["書名"] == "星辰旅記 (01)"
    assert st_after["purchased"][0]["完結"] == "是"

    # 驗證 undo_snapshots（RollbackManager 單一真相源）與 decisions 已寫入
    undos = client.get("/api/rollback/list").get_json()["entries"]
    assert any(u.get("op_type") == "normalize" for u in undos)
    dec_repo = DecisionsRepository()
    norm_decs = dec_repo.list_by_type("book_normalized")
    assert any(d.get("decision_key") == "book:rec-norm-001" for d in norm_decs)

    # 驗證 P2 Outbox（含 delete+rollback_row 與 batch_patch）與 P3 通道（tracked_series + settings_backup）皆已排入
    outbox = storage.get_kv("sync_outbox") or []
    ops = [x.get("op") for x in outbox]
    assert "delete" in ops
    assert "batch_patch" in ops
    del_op = next(x for x in outbox if x.get("op") == "delete")
    assert del_op.get("record_id") == "rec-norm-dup"
    assert del_op.get("single_only") is True
    assert isinstance(del_op.get("rollback_row"), dict)

    q_items = SyncQueueRepository().list_pending()
    q_channels = {x["channel"] for x in q_items}
    assert "tracked_series" in q_channels
    assert "settings_backup" in q_channels

    # 實際 flush 驗證整條閘道皆順利推送至 GAS
    sync_engine = flask_app.config["BT_CTX"]["sync_engine"]
    fl = sync_engine.flush_now()
    assert fl["ok"] is True
    call_names = [name for name, _ in spy_gas.calls]
    assert "apply_sync_batch" in call_names
    assert "sync_tracked_series" in call_names
    assert "save_settings_backup" in call_names
    if getattr(sync_engine, "_timer", None):
        sync_engine._timer.cancel()


def test_tracked_update_and_undo_restore_and_purge_cancelled_local_first(tmp_path, monkeypatch):
    flask_app, spy_gas, storage = _setup_env(tmp_path, monkeypatch)
    client = flask_app.test_client()

    # 1. /api/sheet/tracked/update → Local-First + P3 tracked_series
    r_tr = client.post(
        "/api/sheet/tracked/update",
        json={"series_list": [{"series_name": "星辰旅記", "enabled": False, "note": "完結確認"}]},
    )
    assert r_tr.status_code == 200
    j_tr = r_tr.get_json()
    assert j_tr["ok"] is True and j_tr["local_first"] is True
    assert not any(c[0] == "sync_tracked_series" for c in spy_gas.calls)
    st_after = storage.get_kv("sheet_state")
    assert st_after["tracked"][0]["啟用追蹤"] is False
    assert st_after["tracked"][0]["備註"] == "完結確認"

    # 2. /api/sheet/undo_restore（純 revert_updates）→ Local-First + P2 batch_patch
    storage.set_kv("sheet_undo_history", [{
        "id": "undo-demo-1",
        "op_type": "edit",
        "label": "測試編輯",
        "summary": "星辰旅記",
        "restore_rows": [],
        "revert_updates": [{
            "sheet_type": "purchased",
            "record_id": "rec-norm-001",
            "book_key": "9780000000101",
            "orig_title": "星辰旅記 1",
            "orig_isbn": "9780000000101",
            "updates": {"title": "星辰旅記（復原）"},
        }],
        "revert_moves": [],
        "restored": False,
    }])
    r_un = client.post("/api/sheet/undo_restore", json={"id": "undo-demo-1"})
    assert r_un.status_code == 200
    j_un = r_un.get_json()
    assert j_un["ok"] is True and j_un["local_first"] is True
    assert not any(c[0] == "batch_update_books" for c in spy_gas.calls)
    st_after = storage.get_kv("sheet_state")
    assert st_after["purchased"][0]["書名"] == "星辰旅記（復原）"

    # 3. /api/doujin/purge_cancelled → Local-First + P2 delete with rollback_row
    r_pg = client.post(
        "/api/doujin/purge_cancelled",
        json={
            "check_only": False,
            "items": [{"product_id": "999888", "title": "白雪茶屋記 (02)", "store": "melonbooks"}],
            "valid_product_ids": [],
        },
    )
    assert r_pg.status_code == 200
    j_pg = r_pg.get_json()
    assert j_pg["ok"] is True and j_pg["local_first"] is True and j_pg["deleted"] == 1
    assert not any(c[0] == "batch_delete_books" for c in spy_gas.calls)
    st_after = storage.get_kv("sheet_state")
    assert len(st_after["wishlist"]) == 0
    # 清理背景防抖計時器避免影響後續測試
    se = flask_app.config["BT_CTX"]["sync_engine"]
    if getattr(se, "_timer", None):
        se._timer.cancel()


def test_category3_routes_and_gateway_cover_urls_merge_and_mobile_newbooks(tmp_path, monkeypatch):
    flask_app, spy_gas, _storage = _setup_env(tmp_path, monkeypatch)
    client = flask_app.test_client()
    sync_engine = flask_app.config["BT_CTX"]["sync_engine"]

    # Category 3 路由皆不可直呼 save_settings_backup，必須走 P3 settings_backup 佇列
    assert client.post("/api/books/category_override", json={"series_name": "星辰旅記", "category": "novel"}).status_code == 200
    assert client.post("/api/books/custom_categories", json={"action": "add", "name": "精裝畫冊", "icon": "🎨", "color": "indigo"}).status_code == 200
    assert client.post("/api/books/series_cover", json={"series_name": "星辰旅記", "cover_key": "ck1", "cover_url": "https://example.com/a.jpg"}).status_code == 200
    assert client.post("/api/books/affix/settings", json={"hidden_title_prefixes": ["【測試】"]}).status_code == 200
    assert not any(c[0] == "save_settings_backup" for c in spy_gas.calls)

    # P4 cover_urls 合併去重驗證
    sync_engine.enqueue_cover_urls([{"record_id": "r1", "book_key": "b1", "isbn": "", "title": "書一", "cover_url": "https://example.com/1.jpg"}], reason="t1")
    sync_engine.enqueue_cover_urls([
        {"record_id": "r1", "book_key": "b1", "isbn": "", "title": "書一", "cover_url": "https://example.com/1_new.jpg"},
        {"record_id": "r2", "book_key": "b2", "isbn": "", "title": "書二", "cover_url": "https://example.com/2.jpg"},
    ], reason="t2")

    # P4 mobile_newbooks 驗證
    sync_engine.enqueue_mobile_newbooks({"updated_at": "2026-12-30 12:00", "newbooks": [{"title": "星辰旅記 3"}], "budget": {"monthly_limit": 3000}}, reason="test")

    fl = sync_engine.flush_now()
    assert fl["ok"] is True

    # 應只呼叫一次 save_settings_backup（4 次操作已折疊成最新 1 份快照）
    sb_calls = [c for c in spy_gas.calls if c[0] == "save_settings_backup"]
    assert len(sb_calls) == 1

    # cover_urls 應已去重合併為 2 筆（r1 取最新網址 + r2）
    cov_calls = [c[1] for c in spy_gas.calls if c[0] == "update_cover_urls"]
    assert len(cov_calls) == 1
    by_rid = {x["record_id"]: x["cover_url"] for x in cov_calls[0]}
    assert by_rid == {"r1": "https://example.com/1_new.jpg", "r2": "https://example.com/2.jpg"}

    # mobile_newbooks 應成功推送
    mob_calls = [c[1] for c in spy_gas.calls if c[0] == "sync_mobile_newbooks"]
    assert len(mob_calls) == 1
    assert mob_calls[0]["newbooks"][0]["title"] == "星辰旅記 3"
    if getattr(sync_engine, "_timer", None):
        sync_engine._timer.cancel()
