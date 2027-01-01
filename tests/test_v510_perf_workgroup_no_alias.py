"""
BookTracker v5.0.10 綜合驗證測試（100% 去識別化）：
1. 本地優先啟動與快取加速：os.scandir 單次封面索引、sheets 筆數即時更新、local_data_seq 遞增、sync_if_changed 非阻塞快返。
2. sync_engine.flush_now() 在 cloud_rev <= local_rev 時免重拉全表（cloud_rev > local_rev 仍完整對帳與異常消失列檢查）。
3. 手動錄入／套件入庫撞號誠實回報（duplicate_skipped + matched_existing_title）與去空白搜尋正規化。
4. 單筆編輯視窗 AB 作品群組（work_group）雙向同步 SeriesRepository ＋ 清單群組徽章。
5. 方案 B 徹底移除系列別名（series_aliases）：Schema v3 清空歷史 canonical_series_key 且 100% 保留作品群組／追更狀態／創作者別名。
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _setup_env(tmp_path, monkeypatch, fake_gas=None):
    import app as app_mod
    import core.config as cfg_mod
    import core.cover_vault as cv_mod
    import core.db.connection as conn_mod
    import core.db.memory_index as mem_mod
    import core.db.migrations as mig_mod
    import core.logger as log_mod
    import core.paths as paths_mod
    from core.storage import LocalStorage

    mem_mod.get_memory_index().clear_all()
    mig_mod.reset_migration_cache()

    monkeypatch.setattr(paths_mod, "get_app_root", lambda: tmp_path)
    monkeypatch.setattr(paths_mod, "get_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr(paths_mod, "get_logs_dir", lambda: tmp_path / "logs")
    monkeypatch.setattr(conn_mod, "get_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr(cv_mod, "get_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr(cfg_mod, "get_config_path", lambda: tmp_path / "config.json")
    monkeypatch.setattr(app_mod, "get_app_root", lambda: tmp_path)
    monkeypatch.setattr(app_mod, "get_logs_dir", lambda: tmp_path / "logs")
    monkeypatch.setattr(log_mod, "_GLOBAL_LOGGER", log_mod.ActionLogger(logs_dir=tmp_path / "logs"))

    if fake_gas is not None:
        monkeypatch.setattr(app_mod, "GasClient", lambda url, tok="": fake_gas)

    cfg_mod.save_config({
        "gas_url": "https://script.google.com/macros/s/demo/exec",
        "local_first": {"enabled": True, "debounce_sec": 30},
    })
    st = LocalStorage(str(tmp_path / "data" / "booktracker.db"))
    flask_app = app_mod.create_app()
    return flask_app, flask_app.test_client(), st


def test_v510_cover_scandir_index_and_search_normalization(tmp_path, monkeypatch):
    import core.cover_vault as cv_mod
    from core.rules import RuleEngine

    monkeypatch.setattr(cv_mod, "get_data_dir", lambda: tmp_path / "data")
    cov_dir = cv_mod.get_covers_dir()
    (cov_dir / "isbn_9789570000101.webp").write_bytes(b"RIFFdemo")

    idx = cv_mod.build_local_cover_index()
    assert "isbn_9789570000101" in idx
    u1 = cv_mod.get_local_cover_url(isbn="9789570000101")
    u2 = cv_mod.get_local_cover_url_from_index(idx, isbn="9789570000101")
    assert u1 == u2 and u2.startswith("/api/covers/isbn_9789570000101.webp?v=")

    # 去空白與全半形括號統一搜尋正規化
    assert RuleEngine.title.normalize_search_text("星辰旅人冒險譚 (01)") == RuleEngine.title.normalize_search_text("星辰旅人冒險譚(01)")
    assert RuleEngine.title.normalize_search_text("星辰旅人冒險譚（０１）") == RuleEngine.title.normalize_search_text("星辰旅人冒險譚 01")


def test_v510_local_sheet_counts_duplicate_skip_workgroup_and_nonblocking_sync(tmp_path, monkeypatch):
    import app as app_mod
    from core.db.repositories.series_repo import SeriesRepository

    gas_calls = {"get_state": 0, "check_revision": 0, "apply_sync_batch": 0}

    class _FakeGas:
        def is_configured(self):
            return True

        def check_revision(self):
            gas_calls["check_revision"] += 1
            return {"ok": True, "version": app_mod.REQUIRED_GAS_VERSION, "revision": 20}

        def apply_sync_batch(self, ops, source="desktop"):
            gas_calls["apply_sync_batch"] += 1
            return {
                "ok": True,
                "revision": 21,
                "results": [{"ok": True, "op_id": op.get("op_id", "")} for op in ops],
            }

        def get_state(self):
            gas_calls["get_state"] += 1
            return {
                "version": app_mod.REQUIRED_GAS_VERSION,
                "revision": 21,
                "purchased": [],
                "wishlist": [],
                "ebook_wishlist": [],
            }

    flask_app, client, st = _setup_env(tmp_path, monkeypatch, fake_gas=_FakeGas())
    st.set_kv("sheet_state", {
        "version": app_mod.REQUIRED_GAS_VERSION,
        "revision": 20,
        "sheets": [
            {"name": "待購買清單", "rows": 0},
            {"name": "電子書待購買清單", "rows": 0},
            {"name": "已購買清單(新)", "rows": 1},
        ],
        "wishlist": [],
        "ebook_wishlist": [],
        "purchased": [
            {
                "書名": "蒼藍星紀行 外傳 (全)",
                "系列名": "蒼藍星紀行 外傳",
                "集數": "全",
                "版本": "普通版",
                "ISBN": "9789570001111",
                "辨識鍵": "蒼藍星紀行外傳::v全::normal",
                "系統ID": "rec_existing_1",
                "載體類型": "實體書",
                "作品群組": "",
            }
        ],
        "tracked": [],
    })

    seq0 = client.get("/api/sync/status").get_json()["sync"]["local_data_seq"]

    # 1. 手動錄入撞到既有書的 ISBN → 誠實回報 duplicate_skipped=True（不冒充新增）
    r_dup = client.post("/api/barcode/commit_new", json={
        "mode": "new_purchased",
        "local_first": True,
        "book": {
            "title": "蒼藍星紀行 (01)",
            "volume_label": "1",
            "isbn": "9789570001111",
            "publisher": "東立",
        },
    })
    assert r_dup.status_code == 200
    d_dup = r_dup.get_json()
    assert d_dup["duplicate_skipped"] is True
    assert d_dup["matched_existing_title"] == "蒼藍星紀行 外傳 (全)"
    assert d_dup["matched_existing_isbn"] == "9789570001111"

    # 2. 正常錄入新書 → 本機 sheets 筆數即時 +1、local_data_seq 遞增
    r_ok = client.post("/api/barcode/commit_new", json={
        "mode": "new_purchased",
        "local_first": True,
        "book": {
            "title": "蒼藍星紀行 (01)",
            "volume_label": "1",
            "isbn": "9789570002222",
            "publisher": "東立",
        },
    })
    assert r_ok.status_code == 200 and r_ok.get_json()["duplicate_skipped"] is False
    cached_after = client.get("/api/sheet/cached_state").get_json()["state"]
    pur_sheet_meta = next(s for s in cached_after["sheets"] if s["name"] == "已購買清單(新)")
    assert pur_sheet_meta["rows"] == 2
    seq1 = client.get("/api/sync/status").get_json()["sync"]["local_data_seq"]
    assert seq1 > seq0

    # 3. 尚有待推 Outbox 時，被動 sync_if_changed (force_check=False) 應非阻塞快返且不打雲端 check_revision
    pre_chk = gas_calls["check_revision"]
    r_sic = client.post("/api/sheet/sync_if_changed", json={"force_check": False, "max_age_sec": 15})
    assert r_sic.status_code == 200
    sic_body = r_sic.get_json()
    assert sic_body["changed"] is False and sic_body["flushing"] is True
    assert gas_calls["check_revision"] == pre_chk

    # 4. 單筆編輯更新 AB 作品群組 → 同步更新本地列與 SeriesRepository
    r_upd = client.post("/api/sheet/update_book", json={
        "sheet_type": "purchased",
        "local_first": True,
        "record_id": "rec_existing_1",
        "book_key": "蒼藍星紀行外傳::v全::normal",
        "orig_title": "蒼藍星紀行 外傳 (全)",
        "updates": {"series_name": "蒼藍星紀行 外傳", "work_group": "蒼藍星紀行"},
    })
    assert r_upd.status_code == 200
    groups = SeriesRepository().list_groups_with_members()
    assert any(g["group_name"] == "蒼藍星紀行" for g in groups)
    st_now = st.get_kv("sheet_state")
    assert st_now["purchased"][0]["作品群組"] == "蒼藍星紀行"

    # 5. 套件一鍵入庫改走統一去重且遞增 local_data_seq
    r_ext1 = client.post("/api/books/ext_quick_add", json={
        "destination": "purchased",
        "local_first": True,
        "title": "蒼藍星紀行 (02)",
        "isbn": "9789570003333",
        "publisher": "東立",
    })
    assert r_ext1.status_code == 200 and r_ext1.get_json()["duplicate_skipped"] is False
    r_ext2 = client.post("/api/books/ext_quick_add", json={
        "destination": "purchased",
        "local_first": True,
        "title": "蒼藍星紀行 (02)",
        "isbn": "9789570003333",
        "publisher": "東立",
    })
    assert r_ext2.status_code == 200 and r_ext2.get_json()["duplicate_skipped"] is True

    # 6. flush_now() 在 cloud_rev <= local_rev 時只更新 revision，不重拉全表 gas.get_state()
    pre_batch = gas_calls["apply_sync_batch"]
    fl = flask_app.sync_engine.flush_now()
    assert fl["ok"] is True
    assert gas_calls["apply_sync_batch"] >= pre_batch + 1
    assert gas_calls["get_state"] == 0, "cloud_rev <= local_rev 時不應無謂重拉全表"
    assert st.get_kv("sheet_state")["revision"] == 21


def test_v510_scheme_b_retire_series_aliases_migration_and_ui(tmp_path, monkeypatch):
    from core.db.migrations import CURRENT_SCHEMA_VERSION, ensure_db_migrated, reset_migration_cache
    from core.db.repositories.series_repo import SeriesRepository

    db_file = tmp_path / "data" / "booktracker.db"
    db_file.parent.mkdir(parents=True, exist_ok=True)
    # 模擬 v2 資料庫：同時存在歷史別名、作品群組、追更狀態與創作者別名
    ensure_db_migrated(str(db_file))
    with sqlite3.connect(str(db_file)) as conn:
        conn.execute("DELETE FROM schema_migrations WHERE version >= 3")
        conn.execute(
            "INSERT INTO series_groups (group_id, group_name, group_key, note, updated_at) VALUES (?, ?, ?, ?, ?)",
            ("grp_1", "測試宇宙", "測試宇宙", "", "2026-01-01"),
        )
        conn.execute(
            "INSERT INTO series_relations (series_key, series_name, group_id, relation_type, sort_order, canonical_series_key, tracking_status, reviewed, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            ("old_alias", "舊別名系列", "grp_1", "spinoff", 1, "主系列名", "ongoing", 1, "2026-01-01"),
        )
        conn.execute(
            "INSERT INTO decisions (decision_key, decision_type, title_hash, payload_json, decided_at) VALUES (?, ?, ?, ?, ?)",
            ("pair:a|b", "series_merge", "", "{}", "2026-01-01"),
        )
        conn.execute(
            "INSERT INTO persons (person_id, display_name, roles_json, updated_at) VALUES (?, ?, ?, ?)",
            ("per_1", "測試繪師", '["繪師"]', "2026-01-01"),
        )
        conn.execute(
            "INSERT INTO person_aliases (person_id, alias_name, alias_key) VALUES (?, ?, ?)",
            ("per_1", "測試筆名", "測試筆名"),
        )

    reset_migration_cache()
    ver = ensure_db_migrated(str(db_file), force=True)
    assert ver == CURRENT_SCHEMA_VERSION and CURRENT_SCHEMA_VERSION >= 3

    with sqlite3.connect(str(db_file)) as conn:
        # 舊系列別名與 series_merge 決策已清空
        assert conn.execute("SELECT COUNT(*) FROM series_relations WHERE canonical_series_key != ''").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM decisions WHERE decision_type = 'series_merge'").fetchone()[0] == 0
        # 作品群組、追更狀態、創作者別名 100% 完整保留！
        assert conn.execute("SELECT COUNT(*) FROM series_groups").fetchone()[0] == 1
        assert conn.execute("SELECT tracking_status FROM series_relations WHERE series_key = 'old_alias'").fetchone()[0] == "ongoing"
        assert conn.execute("SELECT COUNT(*) FROM person_aliases").fetchone()[0] == 1

    assert SeriesRepository(str(db_file)).get_aliases() == {}

    # 檢查前端 UI 標記與方案 B 清除完整性
    html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    assert "v5.1.0" in html
    assert 'id="eb-work-group"' in html
    assert 'id="eb-series-group-hint"' in html
    assert "updateEditBookSeriesGroupHint" in html
    assert "normalizeSearchTextJs" in html
    assert "Promise.all([refreshRulesManifest(), loadCachedSheetState(), loadCachedBooks()])" in html
    assert 'id="merge-series-modal"' not in html
    assert 'id="btn-open-merge-wizard"' not in html

    hub_js = (ROOT / "web" / "js" / "series_hub.js").read_text(encoding="utf-8")
    assert "🧹 統一書名" in hub_js
    assert 'data-dec-type="series_merge"' not in hub_js

    # 後端拒絕舊 series_merge 決策並導向書名一致化
    _, client, _ = _setup_env(tmp_path / "app2", monkeypatch)
    r_410 = client.post("/api/series/decide", json={"decision_type": "series_merge", "series_a": "A", "series_b": "B"})
    assert r_410.status_code == 410
