"""Stage 1 (v4.15.0) 🧭 系列關係中心整合測試：雙版本合併＋墓碑防重、作品群組＋斷集排除外傳、決策紀錄、健康檢查與 Drive 優化。"""

from __future__ import annotations

from pathlib import Path

import app as app_mod
import core.config as cfg_mod
import core.logger as log_mod
import core.paths as paths_mod
from core.analytics import detect_volume_gaps, find_similar_book_groups
from core.db.repositories.decisions_repo import DecisionsRepository
from core.db.repositories.series_repo import SeriesRepository
from core.db.repositories.source_links_repo import SourceLinksRepository
from core.storage import LocalStorage

ROOT = Path(__file__).resolve().parents[1]


def _setup_env(tmp_path, monkeypatch):
    monkeypatch.setattr(paths_mod, "get_app_root", lambda: tmp_path)
    monkeypatch.setattr(paths_mod, "get_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr(paths_mod, "get_logs_dir", lambda: tmp_path / "logs")
    monkeypatch.setattr(cfg_mod, "get_config_path", lambda: tmp_path / "config.json")
    monkeypatch.setattr(app_mod, "get_app_root", lambda: tmp_path)
    monkeypatch.setattr(app_mod, "get_logs_dir", lambda: tmp_path / "logs")
    monkeypatch.setattr(log_mod, "_GLOBAL_LOGGER", log_mod.ActionLogger(logs_dir=tmp_path / "logs"))
    cfg_mod.save_config({"gas_url": "https://script.google.com/macros/s/demo/exec"})
    return LocalStorage()


def test_dual_media_merge_and_tombstone_prevents_reimport(tmp_path, monkeypatch):
    st = _setup_env(tmp_path, monkeypatch)
    st.set_kv("sheet_state", {
        "version": app_mod.REQUIRED_GAS_VERSION,
        "revision": 20,
        "wishlist": [],
        "ebook_wishlist": [],
        "purchased": [
            {
                "購買日期": "2026-01-10",
                "書名": "蒼穹冒險譚 (01)",
                "集數": "1",
                "版本": "普通版",
                "作者": "範例作者",
                "出版社": "東立",
                "書店來源": "誠品線上",
                "連結": "https://www.eslite.com/product/1001",
                "載體類型": "實體書",
                "ISBN": "9789570000101",
                "辨識鍵": "蒼穹冒險譚::v1::normal",
                "系統ID": "rec_phys_01",
                "系列名": "蒼穹冒險譚",
            },
            {
                "購買日期": "2026-02-01",
                "書名": "蒼穹冒險譚 (01)",
                "集數": "1",
                "版本": "普通版",
                "作者": "範例作者",
                "出版社": "東立",
                "書店來源": "BOOK☆WALKER",
                "連結": "https://www.bookwalker.com.tw/product/888123",
                "載體類型": "電子書",
                "ISBN": "",
                "辨識鍵": "蒼穹冒險譚::v1::normal",
                "系統ID": "rec_bw_01",
                "系列名": "蒼穹冒險譚",
            },
        ],
    })

    client = app_mod.create_app().test_client()

    # 1. /api/series/hub 自動揪出實體＋BW 重複配對
    hub = client.get("/api/series/hub").get_json()
    assert hub["ok"] is True and hub["dual_count"] == 1
    cand = hub["dual_candidates"][0]
    assert cand["keep"]["record_id"] == "rec_phys_01"
    assert cand["absorb"]["record_id"] == "rec_bw_01"

    # 2. 一鍵合併為「實體+電子」並寫入永久防重墓碑
    m_res = client.post(
        "/api/series/merge_dual",
        json={
            "keep_record_id": "rec_phys_01",
            "absorb_record_id": "rec_bw_01",
            "keep_sheet_type": "purchased",
            "absorb_sheet_type": "purchased",
        },
    ).get_json()
    assert m_res["ok"] is True
    assert m_res["merged_book"]["載體類型"] == "實體+電子"
    assert "BOOK☆WALKER" in m_res["merged_book"]["書店來源"]
    assert m_res["tombstone_links"] >= 1

    # 3. 驗證本地書單已縮減為 1 本且墓碑已建檔
    after_state = st.get_kv("sheet_state")
    assert len(after_state["purchased"]) == 1
    hit_tomb = SourceLinksRepository().find_by_source("bookwalker", "888123")
    assert hit_tomb is not None and hit_tomb["is_tombstone"] == 1

    # 4. 模擬再次從 BOOK☆WALKER 匯入同一本書 → 必須被 Tombstone 自動略過，絕不重複收錄！
    re_imp = client.post(
        "/api/doujin/import_orders",
        json={
            "source_kind": "bookwalker",
            "destination": "purchased",
            "items": [
                {
                    "title": "蒼穹冒險譚 (01)",
                    "store": "BOOK☆WALKER",
                    "url": "https://www.bookwalker.com.tw/product/888123",
                    "is_ebook": True,
                }
            ],
        },
    ).get_json()
    assert re_imp["ok"] is True
    assert re_imp["added"] == 0
    assert re_imp["tombstone_skipped"] == 1
    assert len(st.get_kv("sheet_state")["purchased"]) == 1


def test_work_group_spinoff_does_not_trigger_volume_gap_and_decisions_stop_repeats(tmp_path, monkeypatch):
    st = _setup_env(tmp_path, monkeypatch)
    st.set_kv("sheet_state", {
        "version": app_mod.REQUIRED_GAS_VERSION,
        "revision": 30,
        "wishlist": [],
        "ebook_wishlist": [],
        "purchased": [
            {"書名": "銀翼戰記 (01)", "集數": "1", "系統ID": "rec_m1", "系列名": "銀翼戰記", "出版社": "台灣角川"},
            {"書名": "銀翼戰記 (02)", "集數": "2", "系統ID": "rec_m2", "系列名": "銀翼戰記", "出版社": "台灣角川"},
            {"書名": "銀翼戰記 外傳 零 (01)", "集數": "1", "系統ID": "rec_s1", "系列名": "銀翼戰記 外傳 零", "出版社": "台灣角川"},
            {"書名": "銀翼戰記 外傳 零 (03)", "集數": "3", "系統ID": "rec_s3", "系列名": "銀翼戰記 外傳 零", "出版社": "台灣角川"},
        ],
    })

    client = app_mod.create_app().test_client()

    # 1. 建立作品群組並標記外傳（AB 作品群組同步寫入本地書籍）
    g_res = client.post(
        "/api/series/group",
        json={
            "group_name": "銀翼戰記宇宙",
            "members": [
                {"series_name": "銀翼戰記", "relation_type": "main", "sort_order": 0},
                {"series_name": "銀翼戰記 外傳 零", "relation_type": "spinoff", "sort_order": 1},
            ],
        },
    ).get_json()
    assert g_res["ok"] is True
    assert g_res["updated_books"] == 4
    assert all(r.get("作品群組") == "銀翼戰記宇宙" for r in st.get_kv("sheet_state")["purchased"])

    # 2. 斷集偵測自動排除標記為 spinoff 的外傳（本篇 1,2 無缺集 → 0 筆斷集誤報）
    gaps = detect_volume_gaps(st.get_kv("sheet_state"))
    assert all(g["series_name"] != "銀翼戰記 外傳 零" for g in gaps)

    # 3. 決策紀錄（record_id + title_hash）：標記一致化後不再重複出現，改書名後自動重新浮出
    state_norm = {
        "purchased": [
            {"書名": "星海旅人 1", "集數": "1", "系統ID": "rec_n1", "系列名": "星海旅人"},
            {"書名": "星海旅人 (02)", "集數": "2", "系統ID": "rec_n2", "系列名": "星海旅人"},
        ]
    }
    before = find_similar_book_groups(state_norm, include_wishlist=False)
    assert len(before["groups"]) == 1

    d_res = client.post(
        "/api/series/decide",
        json={
            "decision_type": "book_normalized",
            "books": [
                {"record_id": "rec_n1", "title": "星海旅人 1", "series_name": "星海旅人", "volume": "1"},
                {"record_id": "rec_n2", "title": "星海旅人 (02)", "series_name": "星海旅人", "volume": "2"},
            ],
        },
    ).get_json()
    assert d_res["ok"] is True and d_res["marked_count"] == 2

    hashes = DecisionsRepository().get_normalized_book_hashes()
    after = find_similar_book_groups(state_norm, include_wishlist=False, normalized_book_hashes=hashes)
    assert len(after["groups"]) == 0

    # 修改其中一本書名 → hash 變動 → 自動重新浮出提醒！
    state_norm["purchased"][0]["書名"] = "星海旅人 1 修訂版"
    after_edit = find_similar_book_groups(state_norm, include_wishlist=False, normalized_book_hashes=hashes)
    assert len(after_edit["groups"]) == 1


def test_health_check_cleanup_legacy_and_drive_backup_ux(tmp_path, monkeypatch):
    st = _setup_env(tmp_path, monkeypatch)
    st.set_kv("sheet_state", {"purchased": [{"書名": "單冊測試書 (01)", "系統ID": ""}]})
    legacy = tmp_path / "config.legacy.json"
    legacy.write_text('{"legacy": true}', encoding="utf-8")

    client = app_mod.create_app().test_client()
    h = client.get("/api/series/health").get_json()
    assert h["ok"] is True
    assert h["issues"]["missing_record_id_count"] == 1
    assert h["issues"]["legacy_config_exists"] is True

    # 未 confirm 不可刪；明確 confirm=true 才安全歸檔並移除
    bad = client.post("/api/series/health/cleanup_legacy_config", json={"confirm": False})
    assert bad.status_code == 400 and legacy.exists()
    ok = client.post("/api/series/health/cleanup_legacy_config", json={"confirm": True}).get_json()
    assert ok["ok"] is True and ok["removed"] is True and not legacy.exists()
    assert Path(ok["archived_path"]).exists()

    # 驗證 GAS v4.15.0 具備公開 authorizeDriveBackup() 與 folder_url 回傳
    gas_src = (ROOT / "gas" / "Code.gs").read_text(encoding="utf-8")
    assert 'const GAS_VERSION = "5.0.15";' in gas_src
    assert "function authorizeDriveBackup()" in gas_src
    assert "folder_url: folder.getUrl()" in gas_src


def test_sync_engine_normalizes_legacy_op_type_for_outbox_self_heal(tmp_path):
    """v4.15.1 回歸測試：outbox 中殘留的 op_type='update'/'delete' 必自動自癒轉為標準 op 並折疊為 batch_patch。"""
    from core.sync_engine import LocalFirstSyncEngine

    st = LocalStorage(db_path=str(tmp_path / "heal.db"))
    eng = LocalFirstSyncEngine(storage=st, gas_factory=lambda: None, cfg_loader=lambda: {})
    legacy_ops = [
        {"op_id": "op_1", "op_type": "update", "sheet_type": "purchased", "record_id": "r1", "updates": {"work_group": "G"}},
        {"op_id": "op_2", "op_type": "update", "sheet_type": "purchased", "record_id": "r2", "updates": {"work_group": "G"}},
        {"op_id": "op_3", "op_type": "delete", "sheet_type": "purchased", "record_id": "r3", "isbn": "9781234567890"},
    ]
    send_ops, covered = eng._coalesce_ops_slice(legacy_ops)
    assert len(send_ops) == 2
    assert send_ops[0]["op"] == "batch_patch"
    assert len(send_ops[0]["items"]) == 2
    assert send_ops[1]["op"] == "delete"
    assert send_ops[1]["orig_isbn"] == "9781234567890"
    assert covered[0] == ["op_1", "op_2"]

