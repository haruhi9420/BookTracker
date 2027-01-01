"""v5.1.12 完整回歸與功能測試（100% 去識別化）：
- ISBN-10/13 校驗（放行 471/JAN）與誤植分流（不再誤標紅重複）
- 統一儲存路徑（data/backups/{db,sheets}、data/cache/scrapers、data/media/creators）
- RollbackManager 統一收斂（舊 kv 搬遷、系列群組編修／解散還原、一致化忽略還原）
- 創作者海報圖卡 Schema v4（最愛分群、獨立多平台贊助、12 平台、VIP 同步、3 款贊助徽章風格）
"""

from __future__ import annotations

import io
from pathlib import Path

from PIL import Image

from core.analytics import find_similar_book_groups
from core.db.migrations import CURRENT_SCHEMA_VERSION, ensure_db_migrated, reset_migration_cache
from core.db.repositories.collection_repo import CollectionRepository
from core.db.repositories.series_repo import SeriesRepository
from core.media_vault import save_media_image
from core.rollback_manager import RollbackManager
from core.rules.creators import normalize_support_platforms
from core.rules.title import validate_isbn_check_digit


def test_isbn_checksum_and_misentry_conflict_separation():
    # 合法 ISBN-13 / ISBN-10 與放行 471 / JAN 條碼
    assert validate_isbn_check_digit("978-986-470-123-0")["ok"] is True
    assert validate_isbn_check_digit("4710945551234")["ok"] is True
    assert validate_isbn_check_digit("4901234567890")["ok"] is True
    assert validate_isbn_check_digit("")["ok"] is True
    # 校驗碼錯誤應標記為格式異常
    bad = validate_isbn_check_digit("9789864701239")
    assert bad["ok"] is False and bad["kind"] == "isbn13_checksum"

    # 同系列不同集數（Vol.1 vs Vol.2）誤植相同 ISBN：必須標記 is_isbn_conflict，不可誤判為 is_dup！
    # 同系列同集數（Vol.3 x2）相同 ISBN：必須標記 is_dup！
    sheet_state = {
        "purchased": [
            {"書名": "測試物語 (01)", "集數": "1", "版本": "普通版", "ISBN": "9789864701230", "辨識鍵": "s::v1::n", "系統ID": "r1"},
            {"書名": "測試物語 (02)", "集數": "2", "版本": "普通版", "ISBN": "9789864701230", "辨識鍵": "s::v2::n", "系統ID": "r2"},
            {"書名": "測試物語 (03)", "集數": "3", "版本": "普通版", "ISBN": "9789864701247", "辨識鍵": "s::v3::n", "系統ID": "r3a"},
            {"書名": "測試物語 (03)", "集數": "3", "版本": "普通版", "ISBN": "9789864701247", "辨識鍵": "s::v3::n", "系統ID": "r3b"},
            {"書名": "另冊孤本 (01)", "集數": "1", "版本": "普通版", "ISBN": "9789864701239", "辨識鍵": "o::v1::n", "系統ID": "r4"},
        ],
        "wishlist": [],
        "ebook_wishlist": [],
    }
    res = find_similar_book_groups(sheet_state)
    by_rid = {b["record_id"]: b for b in res["all_books"]}
    assert by_rid["r1"]["is_isbn_conflict"] is True and by_rid["r1"]["is_dup"] is False
    assert by_rid["r2"]["is_isbn_conflict"] is True and by_rid["r2"]["is_dup"] is False
    assert by_rid["r3a"]["is_dup"] is True and by_rid["r3b"]["is_dup"] is True
    assert by_rid["r4"]["is_isbn_invalid"] is True
    assert res["isbn_anomaly_count"] == 3


def test_schema_v4_creator_cards_and_unified_media_creators_zone(tmp_path):
    reset_migration_cache()
    db_file = tmp_path / "data" / "booktracker.db"
    ver = ensure_db_migrated(str(db_file))
    assert ver == CURRENT_SCHEMA_VERSION == 4

    assert normalize_support_platforms(["FANBOX", "fantia", "twitter", "fanbox", "invalid_xyz"]) == ["fanbox", "fantia", "x"]

    repo = CollectionRepository(db_path=str(db_file))
    saved = repo.upsert_person({
        "display_name": "範例繪師A",
        "roles": ["繪師"],
        "links": {"pixiv": "https://pixiv.net/users/1", "fanbox": "https://a.fanbox.cc", "discord": "https://discord.gg/abc"},
        "is_favorite": True,
        "favorite_group": "🌟 本命必收",
        "is_supporting": True,
        "support_platforms": ["fanbox", "patreon", "fantia"],
        "avatar_media": "per_avatar_1.webp",
        "banner_media": "per_banner_1.webp",
    })
    assert saved["is_favorite"] is True
    assert saved["favorite_group"] == "🌟 本命必收"
    assert saved["is_supporting"] is True
    assert saved["support_platforms"] == ["fanbox", "patreon", "fantia"]
    assert saved["avatar_media"] == "per_avatar_1.webp"
    assert saved["banner_media"] == "per_banner_1.webp"
    assert "🌟 本命必收" in repo.list_favorite_groups()

    # 部分更新（未帶擴充欄位）絕不可覆寫清空既有最愛／贊助／圖卡欄位
    partial = repo.upsert_person({"person_id": saved["person_id"], "display_name": "範例繪師A", "roles": ["繪師", "漫畫家"]})
    assert partial["is_favorite"] is True and partial["support_platforms"] == ["fanbox", "patreon", "fantia"]

    # 測試統一素材分區 data/media/creators/
    buf = io.BytesIO()
    Image.new("RGB", (64, 64), (120, 80, 220)).save(buf, format="PNG")
    res_m = save_media_image("creators", buf.getvalue(), preferred_key="test_av", data_dir=tmp_path / "data")
    assert res_m["zone"] == "creators"
    assert (tmp_path / "data" / "media" / "creators" / res_m["media_key"]).exists()


def test_unified_rollback_manager_and_series_group_replace(tmp_path):
    reset_migration_cache()
    db_file = tmp_path / "data" / "booktracker.db"
    ensure_db_migrated(str(db_file))

    mgr = RollbackManager(db_path=str(db_file))
    rec = mgr.record(
        op_type="series_group_save",
        module="SERIES",
        label="🧭 編修作品群組：星光系列",
        summary="成員 2 個",
        payload={"group_id": "grp_1", "count": 2},
        trace_id="tr_test01",
    )
    entries = mgr.list_entries(module="SERIES")
    assert len(entries) == 1 and entries[0]["id"] == rec["id"] and entries[0]["trace_id"] == "tr_test01"
    mgr.mark_restored(rec["id"])
    assert mgr.get_entry(rec["id"])["restored"] is True

    # 測試作品群組原位更名與精準替換／移出成員
    srepo = SeriesRepository(db_path=str(db_file))
    g1 = srepo.upsert_group("星光物語")
    srepo.replace_group_members(g1["group_id"], [
        {"series_name": "星光物語", "relation_type": "main"},
        {"series_name": "星光物語 2年級篇", "relation_type": "sequel"},
        {"series_name": "星光物語 外傳", "relation_type": "spinoff"},
    ])
    g2 = srepo.upsert_group("星光物語系列", note="含續篇", group_id=g1["group_id"])
    assert g2["group_id"] == g1["group_id"] and g2["group_name"] == "星光物語系列"
    rep = srepo.replace_group_members(g1["group_id"], [
        {"series_name": "星光物語", "relation_type": "main"},
        {"series_name": "星光物語 2年級篇", "relation_type": "sequel"},
    ])
    assert rep["removed_series"] == ["星光物語 外傳"]
    full_g = srepo.get_group_with_members(g1["group_id"])
    assert len(full_g["members"]) == 2


def test_v5113_selective_structured_backup_export_inspect_and_one_click_restore(tmp_path, monkeypatch):
    """v5.1.13 測試：自訂選擇性備份（DB＋個人圖片＋全部書封＋內嵌 backup_manifest.json）、認證加密與一鍵智慧恢復。"""
    import json
    import sqlite3
    import zipfile
    import app as app_mod
    import core.config as cfg_mod
    import core.db.connection as conn_mod
    import core.export_service as exp_mod
    import core.logger as log_mod
    import core.paths as paths_mod
    import routes.backup as bak_route_mod

    src_data = tmp_path / "src_data"
    src_db = src_data / "booktracker.db"
    reset_migration_cache()
    ensure_db_migrated(str(src_db))

    # 寫入測試人物、custom_cover_keys 與暫存快取（應於備份時被精簡清除）
    repo_src = CollectionRepository(db_path=str(src_db))
    saved_p = repo_src.upsert_person({
        "person_id": "per_bak_1",
        "display_name": "範例老師X",
        "roles": ["繪師"],
        "is_favorite": True,
        "favorite_group": "🌟 本命必收",
    })
    assert saved_p["person_id"] == "per_bak_1"
    conn = sqlite3.connect(str(src_db))
    conn.execute(
        "INSERT OR REPLACE INTO kv_cache (key, value_json, updated_at) VALUES (?, ?, '2026-01-01 00:00:00')",
        ("custom_cover_keys", json.dumps(["cov_custom_1"])),
    )
    conn.execute(
        "INSERT OR REPLACE INTO kv_cache (key, value_json, updated_at) VALUES (?, ?, '2026-01-01 00:00:00')",
        ("latest_fetch", json.dumps({"heavy": "ephemeral"})),
    )
    conn.commit()
    conn.close()

    # 建立四類圖片素材
    (src_data / "media" / "creators").mkdir(parents=True)
    (src_data / "media" / "collection_public").mkdir(parents=True)
    (src_data / "media" / "collection_private").mkdir(parents=True)
    (src_data / "covers").mkdir(parents=True)
    (src_data / "media" / "creators" / "av1.webp").write_bytes(b"CREATOR_AVATAR_BYTES")
    (src_data / "media" / "collection_public" / "pub1.webp").write_bytes(b"SIG_PUB_BYTES")
    (src_data / "media" / "collection_private" / "priv1.webp").write_bytes(b"SIG_PRIV_BYTES")
    (src_data / "covers" / "cov_custom_1.jpg").write_bytes(b"CUSTOM_COV_BYTES")
    (src_data / "covers" / "cov_auto_2.jpg").write_bytes(b"AUTO_COV_BYTES")

    # 1. 預設結構化快照（DB＋個人圖片＋自訂書封，不含一般自動書封），且帶加密密碼
    bak_dir = src_data / "backups"
    res_enc = exp_mod.create_slim_sqlite_backup(
        db_path=src_db,
        backups_dir=bak_dir,
        data_dir=src_data,
        encrypt_password="demo-secret-pass",
        date_tag="2026-05-01_120000",
        include_db=True,
        include_personal_media=True,
        include_private_media=True,
        include_all_covers=False,
        filename_prefix="BookTracker_Backup_",
        prune_old=False,
    )
    assert res_enc["ok"] is True and res_enc["encrypted"] is True
    assert res_enc["manifest"]["schema"] == "booktracker_backup_bundle_v2"
    assert res_enc["manifest"]["counts"] == {
        "creators_media": 1,
        "collection_public": 1,
        "collection_private": 1,
        "custom_covers": 1,
        "all_covers": 0,
    }
    enc_bytes = Path(res_enc["file_path"]).read_bytes()

    # 2. 預檢（錯密碼必報錯，正密碼正確回報結構）
    try:
        exp_mod.inspect_backup_bytes(enc_bytes, filename=res_enc["filename"], password="wrong")
        assert False, "錯誤密碼應拋出 ValueError"
    except ValueError:
        pass
    insp = exp_mod.inspect_backup_bytes(enc_bytes, filename=res_enc["filename"], password="demo-secret-pass")
    assert insp["ok"] is True and insp["has_database"] is True and insp["total_media_files"] == 4

    # 3. 模擬換新電腦 / 既有資料庫覆寫前自動備份 + 一鍵智慧恢復
    dst_data = tmp_path / "dst_data"
    dst_db = dst_data / "booktracker.db"
    reset_migration_cache()
    ensure_db_migrated(str(dst_db))  # 建立一份既有舊 DB 驗證覆寫前會自動留存 .bak
    restored = exp_mod.restore_backup_bytes(
        enc_bytes,
        dst_db,
        filename=res_enc["filename"],
        password="demo-secret-pass",
        data_dir=dst_data,
    )
    assert restored["ok"] is True and restored["restored_db"] is True
    assert restored["pre_restore_backup"] and Path(restored["pre_restore_backup"]).exists()
    assert restored["restored_media_total"] == 4
    assert (dst_data / "media" / "creators" / "av1.webp").read_bytes() == b"CREATOR_AVATAR_BYTES"
    assert (dst_data / "media" / "collection_public" / "pub1.webp").read_bytes() == b"SIG_PUB_BYTES"
    assert (dst_data / "media" / "collection_private" / "priv1.webp").read_bytes() == b"SIG_PRIV_BYTES"
    assert (dst_data / "covers" / "cov_custom_1.jpg").read_bytes() == b"CUSTOM_COV_BYTES"
    assert not (dst_data / "covers" / "cov_auto_2.jpg").exists()

    # 驗證還原後 DB 含人物資料且暫存快取 latest_fetch 已被精簡移除
    c2 = sqlite3.connect(str(dst_db))
    row_p = c2.execute("SELECT display_name, favorite_group FROM persons WHERE person_id='per_bak_1'").fetchone()
    row_ep = c2.execute("SELECT value_json FROM kv_cache WHERE key='latest_fetch'").fetchone()
    c2.close()
    assert row_p == ("範例老師X", "🌟 本命必收")
    assert row_ep is None

    # 4. 驗證完整 Flask API：/api/backup/export → /api/backup/download/<fn> → /api/backup/inspect → /api/backup/restore（含全部書封）
    api_root = tmp_path / "api_env"
    api_data = api_root / "data"
    api_db = api_data / "booktracker.db"
    reset_migration_cache()
    ensure_db_migrated(str(api_db))
    (api_data / "covers").mkdir(parents=True, exist_ok=True)
    (api_data / "covers" / "all_1.jpg").write_bytes(b"ALL_COV_1")

    monkeypatch.setattr(paths_mod, "get_app_root", lambda *a, **kw: api_root)
    monkeypatch.setattr(paths_mod, "get_data_dir", lambda *a, **kw: api_data)
    monkeypatch.setattr(paths_mod, "get_logs_dir", lambda *a, **kw: api_root / "logs")
    monkeypatch.setattr(cfg_mod, "get_config_path", lambda *a, **kw: api_root / "config.json")
    monkeypatch.setattr(app_mod, "get_app_root", lambda *a, **kw: api_root)
    monkeypatch.setattr(app_mod, "get_logs_dir", lambda *a, **kw: api_root / "logs")
    monkeypatch.setattr(conn_mod, "get_db_path", lambda *a, **kw: api_db)
    monkeypatch.setattr(bak_route_mod, "get_db_path", lambda *a, **kw: api_db)
    monkeypatch.setattr(exp_mod, "get_data_dir", lambda *a, **kw: api_data)
    monkeypatch.setattr(log_mod, "_GLOBAL_LOGGER", log_mod.ActionLogger(logs_dir=api_root / "logs"))

    client = app_mod.create_app().test_client()
    r_exp = client.post(
        "/api/backup/export",
        json={"include_db": True, "include_personal_media": True, "include_private_media": False, "include_all_covers": True, "encrypt": False},
    )
    assert r_exp.status_code == 200
    exp_body = r_exp.get_json()
    assert exp_body["ok"] is True and exp_body["download_url"].startswith("/api/backup/download/")
    assert exp_body["manifest"]["counts"]["all_covers"] == 1

    r_dl = client.get(exp_body["download_url"])
    assert r_dl.status_code == 200
    dl_bytes = r_dl.data
    with zipfile.ZipFile(io.BytesIO(dl_bytes), "r") as zf:
        assert "backup_manifest.json" in zf.namelist()
        assert "covers/all_1.jpg" in zf.namelist()

    # 刪除書封後透過上傳 /api/backup/inspect ＋ /api/backup/restore 一鍵歸位
    (api_data / "covers" / "all_1.jpg").unlink()
    r_insp = client.post(
        "/api/backup/inspect",
        data={"file": (io.BytesIO(dl_bytes), exp_body["filename"])},
        content_type="multipart/form-data",
    )
    assert r_insp.status_code == 200, r_insp.get_json()
    assert r_insp.get_json()["counts"]["all_covers"] == 1

    r_res = client.post(
        "/api/backup/restore",
        data={"file": (io.BytesIO(dl_bytes), exp_body["filename"])},
        content_type="multipart/form-data",
    )
    assert r_res.status_code == 200, r_res.get_json()
    assert r_res.get_json()["restored_media_total"] == 1
    assert (api_data / "covers" / "all_1.jpg").read_bytes() == b"ALL_COV_1"


def test_v5113_dual_track_config_backup_and_tidy_legacy_data_files(tmp_path):
    """v5.1.13 測試：雙軌設定檔備份（去密鑰 config_portable.json 合併保留本機密鑰 vs 強制加密完整 config.json）＋ 啟動舊散檔自動歸位。"""
    import json
    import zipfile
    import core.export_service as exp_mod
    from core.paths import tidy_legacy_data_files

    src_root = tmp_path / "src"
    src_data = src_root / "data"
    src_db = src_data / "booktracker.db"
    src_cfg = src_root / "config.json"
    reset_migration_cache()
    ensure_db_migrated(str(src_db))

    src_cfg.write_text(
        json.dumps(
            {
                "gas_url": "https://script.google.com/macros/s/SRC_SECRET/exec",
                "gas_token": "tok_src_123",
                "monthly_budget_limit": 4500,
                "ui_prefs": {"theme_style": "kyoto_moss", "theme_mode": "light"},
                "notifications": {
                    "windows_toast_enabled": True,
                    "discord_webhook_url": "https://discord.com/api/webhooks/src_wh",
                },
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    # 1. v5.1.14 獨立開關：勾選完整系統設定 config.json 但不加密（本機恢復免密碼）→ 合法產出 .zip 且無需密碼即可還原
    plain_full = exp_mod.create_slim_sqlite_backup(
        db_path=src_db,
        data_dir=src_data,
        config_path=src_cfg,
        include_db=False,
        include_personal_media=False,
        include_portable_config=False,
        include_full_config=True,
        encrypt_password="",
        date_tag="2026-05-02_000000",
        filename_prefix="BookTracker_Backup_",
        prune_old=False,
    )
    assert plain_full["ok"] is True and plain_full["encrypted"] is False
    assert plain_full["manifest"]["contents"]["full_config"] is True

    # 2. 預設去密鑰純設定檔（config_portable.json）絕不含密鑰，還原時保留目標本機密鑰並先備份原設定至 data/backups/config/
    port_res = exp_mod.create_slim_sqlite_backup(
        db_path=src_db,
        data_dir=src_data,
        config_path=src_cfg,
        include_db=True,
        include_personal_media=False,
        include_portable_config=True,
        include_full_config=False,
        date_tag="2026-05-02_010000",
        filename_prefix="BookTracker_Backup_",
        prune_old=False,
    )
    assert port_res["ok"] is True and port_res["manifest"]["contents"]["portable_config"] is True
    port_bytes = Path(port_res["file_path"]).read_bytes()
    with zipfile.ZipFile(io.BytesIO(port_bytes), "r") as zf:
        port_json = json.loads(zf.read("config_portable.json").decode("utf-8"))
        assert "gas_url" not in port_json and "gas_token" not in port_json
        assert "discord_webhook_url" not in (port_json.get("notifications") or {})
        assert port_json["monthly_budget_limit"] == 4500

    dst_root = tmp_path / "dst"
    dst_data = dst_root / "data"
    dst_db = dst_data / "booktracker.db"
    dst_cfg = dst_root / "config.json"
    dst_root.mkdir(parents=True)
    dst_cfg.write_text(
        json.dumps(
            {
                "gas_url": "https://script.google.com/macros/s/LOCAL_KEEP/exec",
                "gas_token": "tok_local_keep",
                "monthly_budget_limit": 1000,
                "notifications": {"discord_webhook_url": "https://discord.com/api/webhooks/local_wh"},
            }
        ),
        encoding="utf-8",
    )
    r_port = exp_mod.restore_backup_bytes(
        port_bytes,
        dst_db,
        filename=port_res["filename"],
        data_dir=dst_data,
        config_path=dst_cfg,
    )
    assert r_port["ok"] is True and r_port["restored_config_mode"] == "portable"
    assert r_port["pre_restore_config_backup"] and Path(r_port["pre_restore_config_backup"]).exists()
    merged = json.loads(dst_cfg.read_text(encoding="utf-8"))
    assert merged["gas_url"] == "https://script.google.com/macros/s/LOCAL_KEEP/exec"
    assert merged["gas_token"] == "tok_local_keep"
    assert merged["notifications"]["discord_webhook_url"] == "https://discord.com/api/webhooks/local_wh"
    assert merged["monthly_budget_limit"] == 4500
    assert merged["ui_prefs"]["theme_style"] == "kyoto_moss"

    # 3. 完整 config.json ＋ 強制加密 .btenc → 完整還原密鑰與設定
    full_res = exp_mod.create_slim_sqlite_backup(
        db_path=src_db,
        data_dir=src_data,
        config_path=src_cfg,
        include_db=False,
        include_personal_media=False,
        include_full_config=True,
        encrypt_password="strong-move-password",
        date_tag="2026-05-02_020000",
        filename_prefix="BookTracker_Backup_",
        prune_old=False,
    )
    assert full_res["ok"] is True and full_res["encrypted"] is True and full_res["manifest"]["contents"]["full_config"] is True
    full_bytes = Path(full_res["file_path"]).read_bytes()
    insp_f = exp_mod.inspect_backup_bytes(full_bytes, filename=full_res["filename"], password="strong-move-password")
    assert insp_f["ok"] is True and insp_f["has_full_config"] is True
    r_full = exp_mod.restore_backup_bytes(
        full_bytes,
        dst_db,
        filename=full_res["filename"],
        password="strong-move-password",
        data_dir=dst_data,
        config_path=dst_cfg,
    )
    assert r_full["ok"] is True and r_full["restored_config_mode"] == "full"
    restored_full = json.loads(dst_cfg.read_text(encoding="utf-8"))
    assert restored_full["gas_url"] == "https://script.google.com/macros/s/SRC_SECRET/exec"

    # 4. 啟動自動無痛歸位舊散檔（data/*_cache.json → data/cache/scrapers/；data/booktracker.db.pre_*.bak → data/backups/db/）
    legacy_dir = tmp_path / "legacy_data"
    legacy_dir.mkdir()
    (legacy_dir / "cover_cache.json").write_text("{}", encoding="utf-8")
    (legacy_dir / "kingstone_detail_cache.json").write_text("{}", encoding="utf-8")
    (legacy_dir / "booktracker.db.pre_v2.bak").write_bytes(b"BAK2")
    moved = tidy_legacy_data_files(legacy_dir)
    assert sorted(moved["cache"]) == ["cover_cache.json", "kingstone_detail_cache.json"]
    assert moved["db_backups"] == ["booktracker.db.pre_v2.bak"]
    assert (legacy_dir / "cache" / "scrapers" / "cover_cache.json").exists()
    assert (legacy_dir / "backups" / "db" / "booktracker.db.pre_v2.bak").exists()


def test_v5114_dual_track_cloud_light_and_local_full_backup_pipeline(tmp_path):
    """v5.1.14 雙軌自動備份測試：雲端輕量包 0 圖片（獨立密鑰／加密開關）＋ 本地完整路徑含全部 4 區圖片實體（預設不加密免密碼恢復）。"""
    import json
    import core.export_service as exp_mod

    root = tmp_path / "env"
    data_dir = root / "data"
    db_file = data_dir / "booktracker.db"
    cfg_file = root / "config.json"
    ext_full_dir = tmp_path / "my_synced_drive_folder"
    reset_migration_cache()
    ensure_db_migrated(str(db_file))

    cfg_obj = {
        "gas_url": "https://script.google.com/macros/s/DEMO_URL/exec",
        "gas_token": "tok_demo_999",
        "monthly_budget_limit": 6600,
        "drive_backup_password": "shared-pwd-123",
        "drive_backup": {
            "enabled": True,
            "local_keep_count": 7,
            "drive_keep_count": 30,
            "encrypt_enabled": True,
            "include_full_config": True,
            "local_full_backup_dir": str(ext_full_dir),
            "local_full_keep_count": 2,
            "local_full_include_full_config": True,
            "local_full_encrypt": False,
        },
    }
    cfg_file.write_text(json.dumps(cfg_obj, ensure_ascii=False), encoding="utf-8")

    # 準備 4 區實體圖片
    (data_dir / "covers").mkdir(parents=True)
    (data_dir / "media" / "creators").mkdir(parents=True)
    (data_dir / "media" / "collection_public").mkdir(parents=True)
    (data_dir / "media" / "collection_private").mkdir(parents=True)
    (data_dir / "covers" / "c1.webp").write_bytes(b"COV1")
    (data_dir / "covers" / "c2.webp").write_bytes(b"COV2")
    (data_dir / "media" / "creators" / "av.webp").write_bytes(b"AV1")
    (data_dir / "media" / "collection_public" / "pub.webp").write_bytes(b"PUB1")
    (data_dir / "media" / "collection_private" / "priv.webp").write_bytes(b"PRIV1")

    # 1. 容量即時統計
    summary = exp_mod.get_backup_storage_summary(db_path=db_file, data_dir=data_dir)
    assert summary["covers"]["count"] == 2
    assert summary["creators"]["count"] == 1
    assert summary["collection_public"]["count"] == 1
    assert summary["collection_private"]["count"] == 1

    # 2. 執行雙軌自動備份管線
    res = exp_mod.run_daily_backup_pipeline(
        gas_client=None,
        cfg=cfg_obj,
        db_path=db_file,
        config_path=cfg_file,
        upload_to_drive=False,
    )
    assert res["ok"] is True

    # 驗證軌 1（雲端輕量核心包）：0 圖片、已依開關加密並含完整系統設定
    assert res["encrypted"] is True
    assert res["manifest"]["total_media_files"] == 0
    assert res["manifest"]["contents"]["full_config"] is True

    # 驗證軌 2（本地完整備份路徑）：不加密 .zip、含全部 4 區共 5 檔圖片實體＋完整 config.json
    lf = res["local_full"]
    assert lf["enabled"] is True and lf["ok"] is True and lf["encrypted"] is False
    assert lf["filename"].startswith("BookTracker_Full_") and lf["filename"].endswith(".zip")
    assert lf["manifest"]["total_media_files"] == 5
    assert lf["manifest"]["counts"]["all_covers"] == 2
    assert lf["manifest"]["counts"]["creators_media"] == 1
    assert lf["manifest"]["counts"]["collection_public"] == 1
    assert lf["manifest"]["counts"]["collection_private"] == 1
    assert lf["manifest"]["contents"]["full_config"] is True

    # 3. 驗證本地完整包「不填密碼一鍵恢復」至全新資料夾
    fresh_root = tmp_path / "fresh_pc"
    fresh_data = fresh_root / "data"
    fresh_db = fresh_data / "booktracker.db"
    fresh_cfg = fresh_root / "config.json"
    restored = exp_mod.restore_backup_to_path(
        Path(lf["file_path"]),
        fresh_db,
        password="",
        data_dir=fresh_data,
        config_path=fresh_cfg,
    )
    assert restored["ok"] is True and restored["restored_db"] is True
    assert restored["restored_config_mode"] == "full"
    assert restored["restored_media_total"] == 5
    assert (fresh_data / "covers" / "c2.webp").read_bytes() == b"COV2"
    assert (fresh_data / "media" / "creators" / "av.webp").read_bytes() == b"AV1"
    assert (fresh_data / "media" / "collection_private" / "priv.webp").read_bytes() == b"PRIV1"
    assert json.loads(fresh_cfg.read_text(encoding="utf-8"))["gas_token"] == "tok_demo_999"
