"""Milestone 0-C (v4.14.0) 整合測試：JobManager、MediaVault 隱私隔離、精簡 DB 加密備份、Drive 分塊與 GAS 28 欄配額。"""

from __future__ import annotations

import base64
from io import BytesIO
from pathlib import Path
import sqlite3
import threading
import time
import zipfile

from PIL import Image
import pytest

import app as app_mod
import core.config as cfg_mod
import core.logger as log_mod
import core.paths as paths_mod
from core.book_lookup import is_valid_ean13, merge_lookup_candidates, normalize_isbn
from core.export_service import (
    create_slim_sqlite_backup,
    decrypt_backup_bytes,
    encrypt_backup_bytes,
    list_local_backups,
    restore_backup_to_path,
    run_daily_backup_pipeline,
)
from core.job_manager import JobManager
from core.media_vault import (
    get_media_vault_stats,
    list_exportable_public_media,
    move_media_between_privacy_zones,
    resolve_media_path,
    save_media_image,
)

ROOT = Path(__file__).resolve().parents[1]


def _make_png_bytes(color=(120, 180, 240)) -> bytes:
    buf = BytesIO()
    Image.new("RGB", (64, 64), color).save(buf, format="PNG")
    return buf.getvalue()


def test_job_manager_mutex_stop_and_trace_id(tmp_path, monkeypatch):
    monkeypatch.setattr(log_mod, "_GLOBAL_LOGGER", log_mod.ActionLogger(logs_dir=tmp_path / "logs"))
    jm = JobManager()
    started = threading.Event()
    proceed = threading.Event()

    def worker(h):
        h.update(done=0, total=2, message="步驟一")
        started.set()
        proceed.wait(timeout=3.0)
        if h.should_stop():
            return "stopped_early"
        h.update(done=2, total=2, message="全部完成")
        return "ok"

    r1 = jm.submit("demo_sync", "測試長任務", worker, lock_key="demo_lock", trace_id="tr_jm_01")
    assert r1["started"] is True and r1["busy"] is False
    assert started.wait(timeout=2.0)

    # 同一 lock_key 不可重複啟動
    r2 = jm.submit("demo_sync", "重複任務", worker, lock_key="demo_lock")
    assert r2["started"] is False and r2["busy"] is True

    # 測試停止訊號
    st_stop = jm.stop_job(r1["job"]["job_id"])
    assert st_stop["ok"] is True
    proceed.set()

    for _ in range(30):
        cur = jm.get_job(r1["job"]["job_id"])
        if cur and cur["status"] in ("stopped", "completed", "failed"):
            break
        time.sleep(0.05)
    final_job = jm.get_job(r1["job"]["job_id"])
    assert final_job is not None and final_job["status"] == "stopped"
    assert final_job["trace_id"] == "tr_jm_01"


def test_media_vault_physical_privacy_isolation(tmp_path):
    png = _make_png_bytes()
    pub = save_media_image("collection_public", png, preferred_key="sig_pub_01", data_dir=tmp_path)
    prv = save_media_image("collection_private", png, preferred_key="sig_prv_01", data_dir=tmp_path)
    assert pub["ok"] is True and prv["ok"] is True

    # 公開展示模式下嚴格封鎖 collection_private
    assert resolve_media_path("collection_public", "sig_pub_01.webp", public_display_mode=True, data_dir=tmp_path) is not None
    assert resolve_media_path("collection_private", "sig_prv_01.webp", public_display_mode=True, data_dir=tmp_path) is None
    assert resolve_media_path("collection_private", "sig_prv_01.webp", public_display_mode=False, data_dir=tmp_path) is not None

    # 乾淨分享包名單物理排除私密區
    exportable = [p.name for p in list_exportable_public_media(data_dir=tmp_path)]
    assert "sig_pub_01.webp" in exportable
    assert "sig_prv_01.webp" not in exportable

    # 切換公開 ↔ 私密同步搬移實體圖檔
    mv = move_media_between_privacy_zones(
        "sig_prv_01.webp",
        from_zone="collection_private",
        to_zone="collection_public",
        data_dir=tmp_path,
    )
    assert mv["ok"] is True and mv["moved"] is True
    assert resolve_media_path("collection_public", "sig_prv_01.webp", public_display_mode=True, data_dir=tmp_path) is not None

    stats_pub = get_media_vault_stats(include_private=False, data_dir=tmp_path)
    assert "collection_private" not in stats_pub["zones"]


def test_export_service_slim_backup_encrypt_decrypt_and_drive_upload(tmp_path):
    # 建立模擬 SQLite（含應排除的 latest_fetch 大型暫存資料與應保留的正規資料）
    db_file = tmp_path / "booktracker.db"
    conn = sqlite3.connect(str(db_file))
    conn.execute("CREATE TABLE kv (key TEXT PRIMARY KEY, value TEXT)")
    conn.execute("INSERT INTO kv VALUES ('sheet_state', '{\"purchased\": [1,2,3]}')")
    conn.execute("INSERT INTO kv VALUES ('latest_fetch', ?)", ("X" * 120000,))
    conn.commit()
    conn.close()

    # 1. 明文加密解密與竄改偵測
    secret_bytes = b"BookTracker Backup Payload"
    enc = encrypt_backup_bytes(secret_bytes, "MyStrongPass#2026")
    assert decrypt_backup_bytes(enc, "MyStrongPass#2026") == secret_bytes
    with pytest.raises(ValueError):
        decrypt_backup_bytes(enc, "WrongPassword")
    tampered = bytearray(enc)
    tampered[-1] ^= 0xFF
    with pytest.raises(ValueError):
        decrypt_backup_bytes(bytes(tampered), "MyStrongPass#2026")

    # 2. 產出精簡加密快照並驗證 ephemeral key 已排除且可完整還原
    bdir = tmp_path / "backups"
    res = create_slim_sqlite_backup(
        db_path=db_file,
        backups_dir=bdir,
        local_keep_count=2,
        encrypt_password="DemoPassword123",
        date_tag="2026-12-29",
    )
    assert res["ok"] is True
    assert res["encrypted"] is True
    assert res["filename"].endswith(".db.zip.btenc")
    assert res["slim_db_bytes"] < res["source_db_bytes"]

    restored_db = tmp_path / "restored.db"
    r_res = restore_backup_to_path(Path(res["file_path"]), restored_db, password="DemoPassword123")
    assert r_res["ok"] is True
    c2 = sqlite3.connect(str(restored_db))
    rows = dict(c2.execute("SELECT key, value FROM kv").fetchall())
    c2.close()
    assert "sheet_state" in rows
    assert "latest_fetch" not in rows

    # 3. 驗證本機只留最新 2 份
    create_slim_sqlite_backup(db_path=db_file, backups_dir=bdir, local_keep_count=2, date_tag="2026-12-27")
    create_slim_sqlite_backup(db_path=db_file, backups_dir=bdir, local_keep_count=2, date_tag="2026-12-28")
    assert len(list_local_backups(bdir)) == 2

    # 4. 驗證分塊上傳呼叫流程（mock gas_client）
    uploaded_calls = []

    class _FakeDriveGas:
        def is_configured(self):
            return True

        def drive_backup_upload_file(self, fp, folder_name="BookTracker_Backups", keep_count=30):
            uploaded_calls.append((Path(fp).name, folder_name, keep_count))
            return {"ok": True, "file_id": "drv_file_001", "filename": Path(fp).name}

    pipe = run_daily_backup_pipeline(
        gas_client=_FakeDriveGas(),
        cfg={"drive_backup": {"local_keep_count": 7, "drive_keep_count": 30, "folder_name": "BookTracker_Backups"}},
        db_path=db_file,
        backups_dir=bdir,
        upload_to_drive=True,
    )
    assert pipe["ok"] is True
    assert pipe["drive"]["uploaded"] is True
    assert uploaded_calls[0][1] == "BookTracker_Backups"


def test_v414_routes_and_gas_schema_28_cols(tmp_path, monkeypatch):
    assert normalize_isbn("978-957-00-0001-2") == "9789570000012"
    assert is_valid_ean13("9786263789265") is True
    merged = merge_lookup_candidates([{"store": "A", "title": "測試書"}, {"store": "B", "publisher": "東立", "isbn": "978-626-378-926-5"}])
    assert merged["title"] == "測試書" and merged["publisher"] == "東立" and merged["isbn"] == "9786263789265"

    # 檢查 GAS v4.14.0 28 欄、隱藏鎖定備份表、配額與 Drive 分塊函式皆齊備
    gas_src = (ROOT / "gas" / "Code.gs").read_text(encoding="utf-8")
    for token in (
        'const GAS_VERSION = "5.0.23";',
        '"作品群組"',
        "const COL_WORK_GROUP = 27;",
        'const SHEET_SIGNATURES_PUBLIC = "簽名收藏";',
        'const SHEET_SIGNATURES_PRIVATE = "_簽名收藏_私密";',
        'const SHEET_CATEGORY_OVERRIDES = "_分類覆寫";',
        'const SHEET_SERIES_RELATIONS = "_系列關係";',
        'const SHEET_DECISIONS = "_決策紀錄";',
        'const SHEET_SOURCE_LINKS = "_來源指紋";',
        'const SHEET_PERSONS = "創作人主檔";',
        'const SHEET_PERSON_EXTERNAL_IDS = "_人物外部ID";',
        "function getSheetQuota_(",
        "function driveBackupUpload_(",
        "function driveBackupFinalize_(",
        "function syncHiddenTable_(",
    ):
        assert token in gas_src, f"gas/Code.gs 缺少 v4.14.0 必要項目：{token}"

    # 測試 /api/jobs、/api/media/stats、/api/backup/status、/api/sheet/quota
    monkeypatch.setattr(paths_mod, "get_app_root", lambda: tmp_path)
    monkeypatch.setattr(paths_mod, "get_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr(paths_mod, "get_logs_dir", lambda: tmp_path / "logs")
    monkeypatch.setattr(cfg_mod, "get_config_path", lambda: tmp_path / "config.json")
    monkeypatch.setattr(app_mod, "get_app_root", lambda: tmp_path)
    monkeypatch.setattr(app_mod, "get_logs_dir", lambda: tmp_path / "logs")
    monkeypatch.setattr(log_mod, "_GLOBAL_LOGGER", log_mod.ActionLogger(logs_dir=tmp_path / "logs"))

    cfg_mod.save_config({"gas_url": "https://script.google.com/macros/s/demo/exec"})

    class _FakeQuotaGas:
        def is_configured(self):
            return True

        def get_sheet_quota(self):
            return {"used_cells": 125000, "max_cells": 5000000, "usage_pct": 2.5, "warning": False, "critical": False, "sheet_count": 12}

    monkeypatch.setattr(app_mod, "GasClient", lambda url, tok="": _FakeQuotaGas())
    client = app_mod.create_app().test_client()

    assert client.get("/api/jobs").get_json()["ok"] is True
    assert client.get("/api/media/stats?public_mode=1").get_json()["private_included"] is False
    assert client.get("/api/backup/status").get_json()["ok"] is True
    q_res = client.get("/api/sheet/quota").get_json()
    assert q_res["ok"] is True and q_res["quota"]["usage_pct"] == 2.5
