"""
v5.1.3 專項測試：
1. 手機封面擴欄不清空（readExistingCoverUrlMap_ + 手機單冊迷你書封 + 簽名原書封面預覽）
2. 簽名書 ↔ 簽名收藏館連動：
   - 僅依「已購買且簽名書=是」導入（忽略未買待購）
   - 自動擷取 [活動:...] 與 書店來源（無來源亦可安全導入）
   - 一致化／編輯取消簽名書標記時：未上傳實拍圖者自動移除、已上傳實拍圖者安全保留
   - 一致化／編輯改書名時：自動同步更新簽名館物品名稱
   - /api/signatures 回傳 linked_book_cover_url 作為未補實拍前之原書封面預覽
"""

from __future__ import annotations

from pathlib import Path

from core.db.repositories.collection_repo import CollectionRepository


ROOT = Path(__file__).resolve().parent.parent


def _patch_isolated_env(tmp_path: Path, monkeypatch) -> None:
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    db_file = data_dir / "booktracker.db"
    monkeypatch.setattr("core.paths.get_app_root", lambda: tmp_path)
    monkeypatch.setattr("core.paths.get_data_dir", lambda: data_dir)
    monkeypatch.setattr("core.paths.get_logs_dir", lambda: tmp_path / "logs")
    monkeypatch.setattr("core.paths.get_config_path", lambda: tmp_path / "config.json")
    monkeypatch.setattr("core.config.get_config_path", lambda: tmp_path / "config.json")
    monkeypatch.setattr("core.cover_vault.get_data_dir", lambda: data_dir)
    monkeypatch.setattr("core.db.connection.get_db_path", lambda _p=None: db_file)
    monkeypatch.setattr("core.db.repositories.collection_repo.get_db_path", lambda _p=None: db_file)


def test_convert_signed_books_only_purchased_and_extracts_event_and_source(tmp_path, monkeypatch):
    _patch_isolated_env(tmp_path, monkeypatch)
    repo = CollectionRepository(tmp_path / "data" / "booktracker.db")
    sheet_state = {
        "purchased": [
            {
                "系統ID": "rec_signed_with_src",
                "書名": "測試簽名輕小說(01)",
                "作者": "作家甲",
                "繪師": "繪師乙",
                "簽名書": "是",
                "書店來源": "網路書店",
                "備註": "[活動:秋季簽名會] 限定特典",
                "購買日期": "2026-10-01",
                "書櫃位置": "A1",
                "書況": "全新",
            },
            {
                "系統ID": "rec_signed_no_src",
                "書名": "測試無來源簽名本",
                "作者": "作家丙",
                "繪師": "",
                "簽名書": "是",
                "書店來源": "",
                "備註": "",
                "購買日期": "2026-10-02",
            },
            {
                "系統ID": "rec_normal",
                "書名": "一般普通書籍",
                "作者": "作家丁",
                "簽名書": "",
            },
        ],
        "wishlist": [
            {
                "系統ID": "rec_wl_signed",
                "書名": "尚未購買的待購簽名書",
                "作者": "作家戊",
                "簽名書": "是",
            },
        ],
        "ebook_wishlist": [],
    }

    res = repo.convert_signed_books_to_signatures(sheet_state)
    assert res["created"] == 2
    assert res["skipped"] == 0

    sigs = repo.list_signatures(public_only=False)
    by_rid = {s["linked_record_id"]: s for s in sigs}
    assert set(by_rid.keys()) == {"rec_signed_with_src", "rec_signed_no_src"}
    assert "rec_wl_signed" not in by_rid

    s1 = by_rid["rec_signed_with_src"]
    assert s1["visibility"] == "public"
    assert s1["event_name"] == "秋季簽名會"
    assert s1["acquire_method"] == "網路書店"
    assert s1["item_title"] == "測試簽名輕小說(01)"

    s2 = by_rid["rec_signed_no_src"]
    assert s2["acquire_method"] == ""
    assert s2["event_name"] == ""
    assert s2["item_title"] == "測試無來源簽名本"

    # 冪等防重
    res2 = repo.convert_signed_books_to_signatures(sheet_state)
    assert res2["created"] == 0
    assert res2["skipped"] == 2


def test_sync_linked_signatures_on_book_unmark_and_rename(tmp_path, monkeypatch):
    _patch_isolated_env(tmp_path, monkeypatch)
    repo = CollectionRepository(tmp_path / "data" / "booktracker.db")

    repo.upsert_signature({
        "item_title": "舊書名A（未補照）",
        "linked_record_id": "rid_auto_no_photo",
        "visibility": "public",
        "media_keys": [],
    })
    repo.upsert_signature({
        "item_title": "舊書名B（已上傳實拍）",
        "linked_record_id": "rid_with_photo",
        "visibility": "public",
        "media_keys": ["sig_photo_001.webp"],
    })
    repo.upsert_signature({
        "item_title": "舊書名C（保留簽名只改名）",
        "linked_record_id": "rid_rename_only",
        "visibility": "public",
        "media_keys": [],
    })

    res = repo.sync_linked_signatures_for_book_changes([
        {"record_id": "rid_auto_no_photo", "signed_book": "", "new_title": "舊書名A"},
        {"record_id": "rid_with_photo", "signed_book": "", "new_title": "新書名B"},
        {"record_id": "rid_rename_only", "signed_book": "是", "new_title": "整理後標準書名C(01)"},
    ])

    assert res["removed"] == 1
    assert res["preserved_with_media"] == 1
    assert res["renamed"] == 2

    remaining = {s["linked_record_id"]: s for s in repo.list_signatures(public_only=False)}
    assert "rid_auto_no_photo" not in remaining
    assert remaining["rid_with_photo"]["item_title"] == "新書名B"
    assert remaining["rid_rename_only"]["item_title"] == "整理後標準書名C(01)"


def test_signatures_api_attaches_linked_book_cover_url(tmp_path, monkeypatch):
    _patch_isolated_env(tmp_path, monkeypatch)
    import app as bt_app

    flask_app = bt_app.create_app()
    storage = flask_app.config["BT_CTX"]["storage"]
    storage.set_kv("sheet_state", {
        "purchased": [
            {
                "系統ID": "rid_cov_test",
                "書名": "測試封面連動簽名書(01)",
                "ISBN": "9789860000001",
                "辨識鍵": "bk_cov_test",
                "簽名書": "是",
            }
        ],
        "wishlist": [],
        "ebook_wishlist": [],
        "cover_urls": {
            "rid_cov_test": "https://example.com/covers/test_signed_01.jpg",
        },
    })

    repo = CollectionRepository(tmp_path / "data" / "booktracker.db")
    repo.convert_signed_books_to_signatures(storage.get_kv("sheet_state"))

    client = flask_app.test_client()
    resp = client.get("/api/signatures")
    assert resp.status_code == 200
    data = resp.get_json()
    assert data["ok"] is True
    assert len(data["signatures"]) == 1
    sig = data["signatures"][0]
    assert sig["linked_record_id"] == "rid_cov_test"
    assert sig["linked_book_cover_url"] == "https://example.com/covers/test_signed_01.jpg"


def test_mobile_single_book_thumbnails_and_signature_cover_preview():
    bs_js = (ROOT / "mobile_src" / "views" / "bookshelf.js").read_text(encoding="utf-8")
    col_js = (ROOT / "mobile_src" / "views" / "collection.js").read_text(encoding="utf-8")
    assert "msingle-cov-" in bs_js
    assert "_findLinkedBookCoverMob" in col_js
    assert "原書封面預覽" in col_js


def test_auto_heal_mobile_covers_triggers_on_sheet_state_and_gas_verify(tmp_path, monkeypatch):
    """v5.1.4：確認 /api/sheet/state（🔄 同步試算表）與 /api/gas/verify_version 解鎖後皆會自動透過 CloudWriteGateway P4 補推遺失的手機封面。"""
    _patch_isolated_env(tmp_path, monkeypatch)
    import app as bt_app
    import core.config as cfg_mod

    cfg_mod.save_config({"gas_url": "https://example.invalid/exec"})
    pur_rows = [
        {
            "系統ID": f"bt_heal_{i}",
            "書名": f"測試自癒書 ({i:02d})",
            "ISBN": f"9789860000{i:03d}",
            "辨識鍵": f"heal::{i}",
        }
        for i in range(12)
    ]
    src_map = {f"bt_heal_{i}": f"https://example.com/cov_{i}.jpg" for i in range(12)}

    class _FakeGasHeal:
        def is_configured(self):
            return True

        def check_revision(self):
            return {"ok": True, "version": bt_app.REQUIRED_GAS_VERSION, "revision": 100}

        def get_state(self):
            return {
                "version": bt_app.REQUIRED_GAS_VERSION,
                "revision": 100,
                "purchased": list(pur_rows),
                "wishlist": [],
                "ebook_wishlist": [],
                "tracked": [],
                "cover_urls": {},
            }

    monkeypatch.setattr(bt_app, "GasClient", lambda *a, **kw: _FakeGasHeal())

    # Case 1: /api/sheet/state triggers P4 cover_urls auto-heal
    app1 = bt_app.create_app()
    st1 = app1.config["BT_CTX"]["storage"]
    se1 = app1.config["BT_CTX"]["sync_engine"]
    st1.set_kv("cover_source_urls", src_map)
    enqueued1 = []
    monkeypatch.setattr(se1, "enqueue_cover_urls", lambda entries, **kw: enqueued1.append((len(entries), kw.get("reason"))))

    r1 = app1.test_client().get("/api/sheet/state")
    assert r1.status_code == 200
    assert enqueued1 and enqueued1[0][0] == 12
    assert "sheet_state" in str(enqueued1[0][1])

    # Case 2: /api/gas/verify_version unlocks and immediately triggers P4 cover_urls auto-heal
    app2 = bt_app.create_app()
    st2 = app2.config["BT_CTX"]["storage"]
    se2 = app2.config["BT_CTX"]["sync_engine"]
    st2.set_kv("sheet_state", {
        "version": "5.0.10",
        "revision": 99,
        "purchased": list(pur_rows),
        "wishlist": [],
        "ebook_wishlist": [],
        "cover_urls": {},
    })
    st2.set_kv("cover_source_urls", src_map)
    enqueued2 = []
    monkeypatch.setattr(se2, "enqueue_cover_urls", lambda entries, **kw: enqueued2.append((len(entries), kw.get("reason"))))

    r2 = app2.test_client().post("/api/gas/verify_version")
    assert r2.status_code == 200
    assert r2.get_json()["matched"] is True
    assert enqueued2 and enqueued2[0][0] == 12
    assert "gas_verify" in str(enqueued2[0][1])


def test_delete_and_revert_signed_book_syncs_signature_gallery(tmp_path, monkeypatch):
    """v5.1.5：驗證刪除書籍 (/api/sheet/delete_book) 與退回待購 (/api/sheet/revert_purchased) 皆自動連動簽名館：未補實拍移除、已補實拍保留。"""
    _patch_isolated_env(tmp_path, monkeypatch)
    import app as bt_app
    import core.config as cfg_mod

    cfg_mod.save_config({"gas_url": "https://example.invalid/exec"})
    flask_app = bt_app.create_app()
    storage = flask_app.config["BT_CTX"]["storage"]
    storage.set_kv("sheet_state", {
        "version": bt_app.REQUIRED_GAS_VERSION,
        "revision": 50,
        "purchased": [
            {"_row": 2, "系統ID": "rid_del_auto", "書名": "測試刪除簽名書(01)", "辨識鍵": "del::1", "簽名書": "是"},
            {"_row": 3, "系統ID": "rid_rev_auto", "書名": "測試退回簽名書(01)", "辨識鍵": "rev::1", "簽名書": "是"},
            {"_row": 4, "系統ID": "rid_del_photo", "書名": "測試刪除有照簽名書(01)", "辨識鍵": "delp::1", "簽名書": "是"},
        ],
        "wishlist": [],
        "ebook_wishlist": [],
    })
    repo = CollectionRepository(tmp_path / "data" / "booktracker.db")
    repo.upsert_signature({"item_title": "測試刪除簽名書(01)", "linked_record_id": "rid_del_auto", "media_keys": []})
    repo.upsert_signature({"item_title": "測試退回簽名書(01)", "linked_record_id": "rid_rev_auto", "media_keys": []})
    repo.upsert_signature({"item_title": "測試刪除有照簽名書(01)", "linked_record_id": "rid_del_photo", "media_keys": ["real_sig.webp"]})

    client = flask_app.test_client()
    r_del = client.post("/api/sheet/delete_book", json={"sheet_type": "purchased", "book_key": "del::1", "title": "測試刪除簽名書(01)", "local_first": True})
    assert r_del.status_code == 200 and r_del.get_json()["ok"] is True

    r_rev = client.post("/api/sheet/revert_purchased", json={"book_key": "rev::1", "title": "測試退回簽名書(01)", "local_first": True})
    assert r_rev.status_code == 200 and r_rev.get_json()["ok"] is True

    r_delp = client.post("/api/sheet/delete_book", json={"sheet_type": "purchased", "book_key": "delp::1", "title": "測試刪除有照簽名書(01)", "local_first": True})
    assert r_delp.status_code == 200 and r_delp.get_json()["ok"] is True

    rem_rids = {s["linked_record_id"] for s in repo.list_signatures(public_only=False)}
    assert "rid_del_auto" not in rem_rids
    assert "rid_rev_auto" not in rem_rids
    assert "rid_del_photo" in rem_rids
    se = flask_app.config["BT_CTX"]["sync_engine"]
    if getattr(se, "_timer", None):
        se._timer.cancel()


