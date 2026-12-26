"""v4.3.3 電腦端全面 Local-First 毫秒入庫與三道跨端防呆鎖單元測試（100% 去識別化）。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import app as app_mod
from core.config import DEFAULT_CONFIG
from core.gas_client import GasClientError
from core.storage import LocalStorage
from core.sync_engine import LocalFirstSyncEngine


def _make_v433_env(tmp_path, monkeypatch, fake_gas):
    (tmp_path / "data").mkdir(parents=True, exist_ok=True)
    (tmp_path / "logs").mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr("core.paths.get_app_root", lambda: tmp_path)
    monkeypatch.setattr("core.paths.get_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr("core.paths.get_logs_dir", lambda: tmp_path / "logs")
    monkeypatch.setattr("core.paths.get_config_path", lambda: tmp_path / "config.json")
    monkeypatch.setattr("core.config.get_config_path", lambda: tmp_path / "config.json")
    monkeypatch.setattr("core.storage.get_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr(app_mod, "get_app_root", lambda: tmp_path)
    monkeypatch.setattr(app_mod, "get_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr(app_mod, "get_logs_dir", lambda: tmp_path / "logs")
    monkeypatch.setattr(app_mod, "GasClient", lambda url, tok="": fake_gas)
    (tmp_path / "config.json").write_text(
        json.dumps({
            "gas_url": "https://example.invalid/exec",
            "gas_token": "",
            "local_first": {"enabled": True, "debounce_sec": 30},
        }),
        encoding="utf-8",
    )
    storage = LocalStorage(tmp_path / "data" / "booktracker.db")
    storage.set_kv("sheet_state", {
        "version": app_mod.REQUIRED_GAS_VERSION,
        "revision": 50,
        "purchased": [
            {
                "系統ID": "rec_p1",
                "購買日期": "2026-01-10",
                "書名": "測試輕小說系列 (01)",
                "集數": "1",
                "版本": "普通版",
                "作者": "測試作者A",
                "出版社": "東立",
                "載體類型": "實體書",
                "ISBN": "9789860000001",
                "辨識鍵": "測試輕小說系列::v1::normal",
            }
        ],
        "wishlist": [
            {
                "系統ID": "rec_w1",
                "書名": "測試輕小說系列 (02)",
                "集數": "2",
                "版本": "普通版",
                "作者": "測試作者A",
                "出版社": "東立",
                "載體類型": "實體書",
                "ISBN": "9789860000002",
                "辨識鍵": "測試輕小說系列::v2::normal",
            }
        ],
        "ebook_wishlist": [
            {
                "系統ID": "rec_e1",
                "書名": "測試電子書系列 (01)",
                "集數": "1",
                "版本": "普通版",
                "作者": "測試作者B",
                "出版社": "台灣角川",
                "載體類型": "電子書",
                "ISBN": "9789860000003",
                "辨識鍵": "測試電子書系列::v1::normal",
            }
        ],
    })
    flask_app = app_mod.create_app()
    flask_app.testing = True
    return flask_app, storage


class _MockCloudGas:
    def __init__(self, *, offline: bool = False):
        self.offline = offline
        self.calls: list[tuple[str, object]] = []
        self.revision = 50
        self.cloud_state = {
            "version": app_mod.REQUIRED_GAS_VERSION,
            "revision": 51,
            "purchased": [],
            "wishlist": [],
            "ebook_wishlist": [],
        }

    def is_configured(self):
        return True

    def check_revision(self):
        self.calls.append(("check_revision", None))
        if self.offline:
            raise GasClientError("離線模擬：無法連線 GAS")
        return {"ok": True, "version": app_mod.REQUIRED_GAS_VERSION, "revision": self.revision}

    def get_changes_since(self, rev):
        self.calls.append(("get_changes_since", rev))
        return {"ok": True, "changes": []}

    def apply_sync_batch(self, ops, source="desktop"):
        self.calls.append(("apply_sync_batch", list(ops)))
        if self.offline:
            raise GasClientError("離線模擬：批次推送失敗")
        self.revision += 1
        return {
            "ok": True,
            "applied": len(ops),
            "skipped_duplicates": 0,
            "revision": self.revision,
            "results": [{"op_id": op.get("op_id"), "ok": True} for op in ops],
        }

    def get_state(self):
        self.calls.append(("get_state", None))
        if self.offline:
            raise GasClientError("離線模擬：讀取表單失敗")
        st = dict(self.cloud_state)
        st["revision"] = self.revision
        return st

    def merge_purchased(self, books):
        self.calls.append(("merge_purchased", books))
        return {"ok": True, "added": len(books)}

    def add_books(self, books, target_sheet="auto", force_allow_duplicates=False):
        self.calls.append(("add_books", books))
        return {"ok": True, "added": len(books)}

    def transfer_purchased(self, book_keys, source_sheet="both"):
        self.calls.append(("transfer_purchased", book_keys))
        return {"ok": True, "transferred": len(book_keys)}

    def reset_purchased_media(self, preserve_bookwalker=True):
        self.calls.append(("reset_purchased_media", preserve_bookwalker))
        self.revision += 1
        return {"ok": True, "updated": 1, "revision": self.revision}


def test_v433_barcode_and_daily_writes_are_local_first(tmp_path, monkeypatch):
    """v4.3.3：條碼入庫、新書寫入、轉已購、退回待購、搬移、批次編輯、刪除與 BW 匯入全部毫秒本機寫入並排入 Outbox。"""
    gas = _MockCloudGas()
    flask_app, storage = _make_v433_env(tmp_path, monkeypatch, gas)
    client = flask_app.test_client()

    # 1. 條碼核對入庫（清單外新書）→ 0 次同步阻塞 GAS 寫入，立即進本機 + Outbox
    r1 = client.post("/api/barcode/commit_new", json={
        "mode": "new_purchased",
        "book": {
            "title": "測試條碼新書 (01)",
            "publisher": "東立",
            "isbn": "9789860099991",
            "sale_price": 140,
        },
    })
    j1 = r1.get_json()
    assert r1.status_code == 200 and j1["ok"] is True
    assert j1["local_first"] is True
    assert j1["sync_status"]["pending_count"] == 1
    assert not any(c[0] in ("merge_purchased", "add_books") for c in gas.calls)

    # 2. 條碼確認轉移待購書 → 立即從本機 wishlist 移到 purchased
    r2 = client.post("/api/barcode/commit_new", json={
        "mode": "transfer_wishlist",
        "book_key": "測試輕小說系列::v2::normal",
        "source_sheet": "physical",
        "title": "測試輕小說系列 (02)",
    })
    j2 = r2.get_json()
    assert r2.status_code == 200 and j2["local_first"] is True
    st = storage.get_kv("sheet_state")
    assert len(st["wishlist"]) == 0
    assert any("測試輕小說系列 (02)" in x["書名"] for x in st["purchased"])

    # 3. 誤刷退回待購 → 毫秒退回
    r3 = client.post("/api/sheet/revert_purchased", json={
        "book_key": "測試輕小說系列::v2::normal",
        "title": "測試輕小說系列 (02)",
        "target_sheet": "physical",
    })
    assert r3.status_code == 200 and r3.get_json()["local_first"] is True
    assert len(storage.get_kv("sheet_state")["wishlist"]) == 1

    # 4. 單筆待購互轉（實體 -> 電子）
    r4 = client.post("/api/sheet/move_wishlist", json={
        "from_sheet": "physical",
        "to_sheet": "ebook",
        "book_key": "測試輕小說系列::v2::normal",
        "title": "測試輕小說系列 (02)",
    })
    assert r4.status_code == 200 and r4.get_json()["local_first"] is True
    assert len(storage.get_kv("sheet_state")["ebook_wishlist"]) == 2

    # 5. 新書勾選批次寫入
    r5 = client.post("/api/books/submit", json={
        "target_sheet": "physical",
        "books": [{
            "title": "測試新書勾選 (03)",
            "publisher": "東立",
            "book_key": "測試新書勾選::v3::normal",
            "isbn": "9789860099993",
        }],
    })
    assert r5.status_code == 200 and r5.get_json()["local_first"] is True

    # 6. 批次更新閱讀進度
    r6 = client.post("/api/sheet/batch_update_books", json={
        "sheet_type": "purchased",
        "items": [{"book_key": "測試輕小說系列::v1::normal", "orig_title": "測試輕小說系列 (01)"}],
        "read_status": "read",
    })
    assert r6.status_code == 200 and r6.get_json()["local_first"] is True

    # 7. 擴充套件匯入 BOOK☆WALKER 同書 → 本機立即自動升級「實體+電子」雙版本！
    r7 = client.post("/api/doujin/import_orders", json={
        "source_kind": "bookwalker",
        "destination": "purchased",
        "items": [{"title": "測試輕小說系列 (01)", "store": "BOOK☆WALKER", "is_ebook": True}],
    })
    j7 = r7.get_json()
    assert r7.status_code == 200 and j7["local_first"] is True
    assert j7["upgraded_dual"] == 1
    hit_p1 = next(x for x in storage.get_kv("sheet_state")["purchased"] if x["辨識鍵"] == "測試輕小說系列::v1::normal")
    assert hit_p1["載體類型"] == "實體+電子"

    # 8. 刪除單筆 → 秒刪並建立本機還原點 + Outbox 附 rollback_row
    r8 = client.post("/api/sheet/delete_book", json={
        "sheet_type": "purchased",
        "book_key": "測試條碼新書::v1::normal",
        "title": "測試條碼新書 (01)",
    })
    j8 = r8.get_json()
    assert r8.status_code == 200 and j8["local_first"] is True and j8["undo_id"]

    # 全部 8 個動作零阻塞直寫 GAS，都在 Outbox 排隊等 1 次打包送出
    outbox = flask_app.sync_engine.get_outbox()
    assert len(outbox) == 8
    assert [o["op"] for o in outbox] == [
        "upsert", "transfer", "revert", "move", "upsert", "batch_patch", "upsert", "delete"
    ]
    # 手動觸發立即推送 → 1 次 apply_sync_batch 全數送完
    fl = flask_app.sync_engine.flush_now()
    assert fl["ok"] is True and fl["pushed"] == 8
    assert len(flask_app.sync_engine.get_outbox()) == 0


def test_v433_push_before_pull_protects_pending_local_edits(tmp_path, monkeypatch):
    """v4.3.3 防呆補強 ①：拉雲端前必先推 Outbox；若離線推送失敗，絕不以雲端舊表覆蓋本機未送出的新書！"""
    gas = _MockCloudGas(offline=False)
    flask_app, storage = _make_v433_env(tmp_path, monkeypatch, gas)
    client = flask_app.test_client()

    # 先刷入一本新書進本機 + Outbox
    r_add = client.post("/api/barcode/commit_new", json={
        "mode": "new_purchased",
        "book": {"title": "離線防蓋保護測試書 (01)", "publisher": "東立", "isbn": "9789860088881"},
    })
    assert r_add.status_code == 200 and r_add.get_json()["local_first"] is True
    assert len(flask_app.sync_engine.get_outbox()) == 1

    # 模擬突然斷網，此時按下「🔄 同步試算表」(/api/sheet/state) 或切分頁自動檢查 (/api/sheet/sync_if_changed)
    gas.offline = True
    r_st = client.get("/api/sheet/state")
    j_st = r_st.get_json()
    assert r_st.status_code == 200 and j_st["ok"] is True
    assert j_st.get("protected_local_pending") is True
    assert any("離線防蓋保護測試書 (01)" in x["書名"] for x in j_st["state"]["purchased"])

    r_chk = client.post("/api/sheet/sync_if_changed", json={"force_check": True})
    assert r_chk.status_code == 200 and r_chk.get_json()["changed"] is False
    assert any("離線防蓋保護測試書 (01)" in x["書名"] for x in storage.get_kv("sheet_state")["purchased"])

    # 網路恢復後再呼叫 /api/sheet/state → 必須先 apply_sync_batch 再 get_state！
    gas.offline = False
    gas.calls.clear()
    r_st2 = client.get("/api/sheet/state")
    assert r_st2.status_code == 200 and r_st2.get_json()["ok"] is True
    call_names = [c[0] for c in gas.calls]
    assert "apply_sync_batch" in call_names and "get_state" in call_names
    assert call_names.index("apply_sync_batch") < call_names.index("get_state")
    assert len(flask_app.sync_engine.get_outbox()) == 0


def test_v433_heavy_op_flushes_outbox_first_and_blocks_if_offline(tmp_path, monkeypatch):
    """v4.3.3 防呆補強 ③：重量級全表操作（如重設實體書）執行前先強制沖刷 Outbox；離線時中止防覆蓋。"""
    gas = _MockCloudGas(offline=False)
    flask_app, _storage = _make_v433_env(tmp_path, monkeypatch, gas)
    client = flask_app.test_client()

    # 排入 1 筆待傳變更
    r_add = client.post("/api/barcode/commit_new", json={
        "mode": "new_purchased",
        "book": {"title": "重操作前置沖刷測試 (01)", "publisher": "東立"},
    })
    assert r_add.status_code == 200

    # 離線狀態呼叫重操作 → 必須回 409 並拒絕覆蓋，且不觸發 reset_purchased_media
    gas.offline = True
    r_blk = client.post("/api/sheet/reset_purchased_media", json={"preview_only": False})
    assert r_blk.status_code == 409
    assert r_blk.get_json()["pending_flush_failed"] is True
    assert not any(c[0] == "reset_purchased_media" for c in gas.calls)

    # 恢復連線再呼叫 → 自動先推 Outbox 再執行 reset_purchased_media！
    gas.offline = False
    gas.calls.clear()
    r_ok = client.post("/api/sheet/reset_purchased_media", json={"preview_only": False})
    assert r_ok.status_code == 200 and r_ok.get_json()["ok"] is True
    call_names = [c[0] for c in gas.calls]
    assert call_names.index("apply_sync_batch") < call_names.index("reset_purchased_media")


def test_v433_mid_flight_new_op_not_overwritten_during_flush(tmp_path):
    """v4.3.3：批次推送進行中若有連刷第 2 本插入 Outbox，flush_now 不可用雲端舊表覆蓋本機第 2 本。"""
    st = LocalStorage(tmp_path / "mid.db")
    st.set_kv("sheet_state", {"version": app_mod.APP_VERSION, "revision": 10, "purchased": [{"書名": "第1本"}]})

    eng_holder = []

    class _MidFlightGas:
        def is_configured(self): return True
        def check_revision(self): return {"ok": True, "version": app_mod.APP_VERSION, "revision": 10}
        def get_changes_since(self, rev): return {"ok": True, "changes": []}
        def apply_sync_batch(self, ops, source="desktop"):
            # 模擬正在推送第 1 本時，使用者連刷第 2 本進本機 + Outbox
            cur = st.get_kv("sheet_state")
            cur["purchased"].append({"書名": "連刷第2本"})
            st.set_kv("sheet_state", cur)
            eng_holder[0].enqueue({"op": "upsert", "sheet_type": "purchased", "book": {"title": "連刷第2本"}})
            return {
                "ok": True,
                "applied": len(ops),
                "revision": 11,
                "results": [{"op_id": op["op_id"], "ok": True} for op in ops],
            }
        def get_state(self):
            # 雲端此時還沒有第 2 本
            return {"version": app_mod.APP_VERSION, "revision": 11, "purchased": [{"書名": "第1本"}]}

    eng = LocalFirstSyncEngine(
        st,
        lambda: _MidFlightGas(),
        lambda: {"local_first": {"enabled": True, "debounce_sec": 30}},
        expected_gas_version=app_mod.APP_VERSION,
    )
    eng_holder.append(eng)
    eng.enqueue({"op": "upsert", "sheet_type": "purchased", "book": {"title": "第1本"}})
    res = eng.flush_now()
    assert res["ok"] is True
    # 本機快取必須完整保留「連刷第2本」，且 Outbox 仍有第 2 本待推！
    assert any(x["書名"] == "連刷第2本" for x in st.get_kv("sheet_state")["purchased"])
    assert len(eng.get_outbox()) == 1


def test_v434_single_click_unlock_persists_across_all_tabs(tmp_path, monkeypatch):
    """v4.3.4：模擬版本不符鎖定後升級雲端 GAS，驗證點一次同步／重驗後切換所有分頁絕不再反覆跳回紅框鎖定！"""
    gas = _MockCloudGas(offline=False)
    flask_app, storage = _make_v433_env(tmp_path, monkeypatch, gas)
    client = flask_app.test_client()

    # 1. 故意讓本機快取與 sync_engine 記憶體卡在舊版 4.3.2（重現切分頁反覆跳紅條 Bug 條件）
    st_old = storage.get_kv("sheet_state")
    st_old["version"] = "4.3.2"
    storage.set_kv("sheet_state", st_old)
    flask_app.sync_engine.set_cloud_gas_version("4.3.2")
    assert flask_app.sync_engine.get_status()["gas_version_locked"] is True
    assert flask_app.sync_engine.get_status()["state"] == "upgrade_required"

    # 2. 雲端已升級成最新版 APP_VERSION，使用者點一次「同步試算表」(/api/sheet/state)
    r_state = client.get("/api/sheet/state").get_json()
    assert r_state["ok"] is True
    assert r_state["sync_status"]["gas_version_locked"] is False
    assert r_state["sync_status"]["state"] != "upgrade_required"

    # 3. 連續切換「待購買／已購買／表單管理」觸發 /api/sheet/sync_if_changed、/api/sheet/cached_state、/api/sync/status
    for ep, method in (
        ("/api/sheet/sync_if_changed", "POST"),
        ("/api/sheet/cached_state", "GET"),
        ("/api/sync/status", "GET"),
    ):
        resp = (client.post(ep, json={"force_check": True}) if method == "POST" else client.get(ep)).get_json()
        sync_obj = resp.get("sync_status") or resp.get("sync")
        assert sync_obj["gas_version_locked"] is False, f"{ep} 不應殘留版本鎖定！"
        assert sync_obj["gas_version_matched"] is True
        assert sync_obj["state"] != "upgrade_required"

    # 4. 即使沒按同步，只要切分頁觸發 check_revision（revision 相同不重載全表），也能自動同步新版號並全站解鎖！
    flask_app.sync_engine.set_cloud_gas_version("4.3.2")
    assert flask_app.sync_engine.get_status()["gas_version_locked"] is True
    r_chk = client.post("/api/sheet/sync_if_changed", json={"force_check": True}).get_json()
    assert r_chk["sync_status"]["gas_version_locked"] is False
    assert r_chk["sync_status"]["cloud_gas_version"] == app_mod.REQUIRED_GAS_VERSION


def test_v433_version_sync_and_guards_present():
    """v4.12.2：嚴格檢查主程式、REQUIRED_GAS_VERSION、GAS、擴充套件、前端與預設 3 秒防抖、跨分頁廣播全數對齊。"""
    assert app_mod.APP_VERSION == "4.12.2"
    assert app_mod.REQUIRED_GAS_VERSION == "4.12.2"
    assert DEFAULT_CONFIG["local_first"]["debounce_sec"] == 3
    gas_src = (ROOT / "gas" / "Code.gs").read_text(encoding="utf-8")
    assert 'const GAS_VERSION = "4.12.2";' in gas_src
    assert 'curKind === "batch_patch"' in gas_src
    assert "Array.isArray(op.books)" in gas_src
    assert "Array.isArray(op.items)" in gas_src
    manifest = json.loads((ROOT / "browser_extension" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["version"] == "4.12.2"
    html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    assert "v4.12.2" in html
    assert 'addEventListener("beforeunload"' in html
    assert "bt_gas_version_unlocked" in html
