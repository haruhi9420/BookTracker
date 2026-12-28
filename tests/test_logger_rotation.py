"""Milestone 0-B LOG 中心升級測試：12 模組枚舉、trace_id、大小輪轉壓縮 .zip、超量策略與串流檢索。"""

from __future__ import annotations

import zipfile

import app as app_mod
import core.config as cfg_mod
import core.logger as log_mod
import core.paths as paths_mod
from core.logger import ActionLogger, STANDARD_MODULES, normalize_module, trace_context


def test_logger_12_modules_and_trace_context(tmp_path):
    assert len(STANDARD_MODULES) == 12
    assert normalize_module("試算表") == ("SYNC", "雲端同步")
    assert normalize_module("條碼槍") == ("BARCODE", "條碼掃描")
    assert normalize_module("EXTENSION") == ("EXTENSION", "瀏覽器套件")

    logger = ActionLogger(logs_dir=tmp_path / "logs")
    with trace_context("tr_batch_01") as tid:
        assert tid == "tr_batch_01"
        logger.info("試算表", "sync.push.start", "開始同步雲端批次")
        logger.success("同人", "doujin.circle.save", "已儲存社團資料")

    res_trace = logger.query(trace_id="tr_batch_01")
    assert res_trace["filtered_count"] == 2
    assert {e["module"] for e in res_trace["entries"]} == {"SYNC", "DOUJIN"}

    # 舊別名與新標準模組代碼皆可查詢命中
    assert logger.query(category="試算表")["filtered_count"] == 1
    assert logger.query(module="SYNC")["filtered_count"] == 1
    assert logger.query(category="同人社團")["filtered_count"] == 1


def test_logger_size_rotation_zip_and_streaming_search(tmp_path):
    # 設定極小輪轉門檻（2 KB）與封存上限（10 KB），快速驗證自動壓縮與串流檢索
    logger = ActionLogger(
        logs_dir=tmp_path / "logs",
        max_file_bytes=2048,
        max_archive_total_bytes=10240,
        archive_overflow_policy="prune_oldest",
    )

    for i in range(40):
        logger.info(
            "DOUJIN",
            "doujin.crawl.step",
            f"背景巡檢測試訊息 #{i:02d} " + ("X" * 80),
            trace_id="tr_rot_01" if i == 5 else "",
        )

    arch = logger.list_archives()
    assert arch["archive_count"] >= 1
    first_zip_name = arch["archives"][-1]["filename"]
    assert first_zip_name.startswith("BookTracker_LOG_") and first_zip_name.endswith(".zip")

    # 確認壓縮包內含 activity.jsonl 與 activity.log
    zip_path = logger.archive_dir / first_zip_name
    with zipfile.ZipFile(zip_path, "r") as zf:
        names = set(zf.namelist())
        assert "activity.jsonl" in names
        assert "activity.log" in names

    # 串流搜尋指定封存檔（並防範目錄穿越）
    bad = logger.search_archive("../evil.zip")
    assert bad["ok"] is False

    found_any = False
    for a in arch["archives"]:
        s_res = logger.search_archive(a["filename"], keyword="#05", trace_id="tr_rot_01")
        if s_res["ok"] and s_res["filtered_count"] >= 1:
            found_any = True
            assert s_res["entries"][0]["trace_id"] == "tr_rot_01"
            break
    assert found_any is True


def test_logger_archive_overflow_policies_and_api(tmp_path, monkeypatch):
    monkeypatch.setattr(paths_mod, "get_app_root", lambda: tmp_path)
    monkeypatch.setattr(paths_mod, "get_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr(paths_mod, "get_logs_dir", lambda: tmp_path / "logs")
    monkeypatch.setattr(cfg_mod, "get_config_path", lambda: tmp_path / "config.json")
    monkeypatch.setattr(app_mod, "get_app_root", lambda: tmp_path)
    monkeypatch.setattr(app_mod, "get_logs_dir", lambda: tmp_path / "logs")

    # warn_only 策略：超量時不刪舊檔但標記 overflow_warning=True
    test_logger = ActionLogger(
        logs_dir=tmp_path / "logs",
        max_file_bytes=1536,
        max_archive_total_bytes=600,
        archive_overflow_policy="warn_only",
    )
    monkeypatch.setattr(log_mod, "_GLOBAL_LOGGER", test_logger)

    client = app_mod.create_app().test_client()

    # 測試 /api/logs/ingest（擴充套件回報事件）
    r_ing = client.post(
        "/api/logs/ingest",
        json={
            "source": "browser_extension",
            "module": "EXTENSION",
            "level": "WARN",
            "action": "extension.melon.parse",
            "message": "測試擴充套件事件回報",
            "details": "商品頁未偵測到發行日",
        },
    ).get_json()
    assert r_ing["ok"] is True and r_ing["written"] == 1

    # 寫入足夠資料後手動封存兩次，檢查 warn_only 保留檔案且觸發 overflow_warning
    for idx in range(15):
        test_logger.info("SYSTEM", "system.test.fill", f"填充封存資料 {idx} " + ("Y" * 120))
    r_rot1 = client.post("/api/logs/rotate_now").get_json()
    assert r_rot1["ok"] is True and r_rot1["rotated"] is True

    r_arch = client.get("/api/logs/archives").get_json()
    assert r_arch["ok"] is True and r_arch["archive_count"] >= 1
    assert r_arch["overflow_warning"] is True

    zip_name = r_arch["archives"][0]["filename"]
    r_search = client.get(f"/api/logs/archives/{zip_name}?keyword=填充封存資料").get_json()
    assert r_search["ok"] is True and r_search["filtered_count"] >= 1

    # GET & POST /api/logs/config 切換大小上限與策略
    r_cfg_set = client.post(
        "/api/logs/config",
        json={"max_file_mb": 60, "max_archive_total_mb": 600, "archive_overflow_policy": "prune_oldest"},
    ).get_json()
    assert r_cfg_set["ok"] is True
    assert r_cfg_set["config"]["max_file_mb"] == 60
    assert r_cfg_set["config"]["max_archive_total_mb"] == 600
    assert r_cfg_set["config"]["archive_overflow_policy"] == "prune_oldest"

    r_cfg_get = client.get("/api/logs/config").get_json()
    assert r_cfg_get["ok"] is True
    assert r_cfg_get["config"]["max_file_mb"] == 60
