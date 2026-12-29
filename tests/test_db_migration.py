"""0-A 測試：SQLite schema_version 遷移、config.json 瘦身與唯讀 config.legacy.json、MemoryIndex 快取與精簡備份。"""

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import core.config as cfg_mod
from core.db.connection import vacuum_snapshot_db
from core.db.legacy_migrator import MIGRATED_CONFIG_DATA_KEYS, reset_legacy_migration_cache
from core.db.memory_index import get_memory_index
from core.db.migrations import CURRENT_SCHEMA_VERSION, ensure_db_migrated, get_schema_version, reset_migration_cache
from core.db.repositories.circles_repo import CirclesRepository
from core.db.repositories.source_links_repo import SourceLinksRepository
from core.storage import LocalStorage


def test_sqlite_schema_migrations_and_vacuum_snapshot(tmp_path):
    reset_migration_cache()
    db_file = tmp_path / "data" / "booktracker.db"
    ver = ensure_db_migrated(str(db_file))
    assert ver == CURRENT_SCHEMA_VERSION
    assert get_schema_version(str(db_file)) == CURRENT_SCHEMA_VERSION

    # 驗證 13 張核心正規表全部建立
    conn = sqlite3.connect(str(db_file))
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
    conn.close()
    for expected in (
        "schema_migrations",
        "doujin_circles",
        "category_overrides",
        "series_groups",
        "series_relations",
        "source_links",
        "decisions",
        "persons",
        "person_aliases",
        "signatures",
        "signature_signers",
        "cloud_write_queue",
        "undo_snapshots",
    ):
        assert expected in tables, f"缺少核心資料表：{expected}"

    # 寫入臨時快取與正式社團資料，驗證 vacuum_snapshot_db 排除臨時抓書快取但保留正式資料
    st = LocalStorage(str(db_file))
    st.set_kv("latest_fetch", {"books": [{"title": "temp"}] * 100})
    st.set_enrich_cache("bk_temp", {"author": "x"}, found=True)
    CirclesRepository(str(db_file)).upsert_many([{"circle_name": "SnapCircle", "melon_circle_id": "777"}])

    snap_file = tmp_path / "backups" / "clean.db"
    vacuum_snapshot_db(snap_file, db_path=str(db_file), exclude_ephemeral_kv=True)
    assert snap_file.exists()

    sconn = sqlite3.connect(str(snap_file))
    assert sconn.execute("SELECT COUNT(*) FROM kv_cache WHERE key='latest_fetch'").fetchone()[0] == 0
    assert sconn.execute("SELECT COUNT(*) FROM enrich_cache").fetchone()[0] == 0
    assert sconn.execute("SELECT COUNT(*) FROM doujin_circles WHERE circle_name='SnapCircle'").fetchone()[0] == 1
    sconn.close()


def test_legacy_config_migrates_to_sqlite_and_slims_config_json(tmp_path, monkeypatch):
    reset_migration_cache()
    reset_legacy_migration_cache()
    get_memory_index().clear_all()

    cfg_path = tmp_path / "config.json"
    monkeypatch.setattr(cfg_mod, "get_config_path", lambda: cfg_path)

    legacy_payload = {
        "port": 8765,
        "physical_publishers": ["東立"],
        "doujin_circles": [
            {
                "id": "cir_001",
                "circle_name": "AlphaCircle",
                "authors": ["ArtistAlpha"],
                "melon_circle_id": "12345",
                "notify_new_releases": True,
                "watch_signature": True,
            },
            {
                "id": "cir_002",
                "circle_name": "BetaCircle",
                "authors": ["ArtistBeta"],
                "tora_circle_id": "67890",
                "notify_new_releases": False,
                "watch_signature": True,
            },
        ],
        "book_category_overrides": {"bt_rec_1": "漫畫", "bt_rec_2": "輕小說"},
        "series_category_overrides": {"SampleSeries": "漫畫"},
        "series_cover_overrides": {
            "SampleSeries": {"book_uid": "bt_rec_1", "cover_key": "isbn_9780000000001", "cover_url": "https://example.invalid/1.jpg"}
        },
        "series_target_overrides": {"SampleSeries": "physical"},
        "series_aliases": {"OldName": "NewName"},
        "series_statuses": {"NewName": "completed"},
        "reviewed_series": ["NewName"],
        "normalized_ignored_groups": [{"key": "sampleseries", "label": "SampleSeries", "book_count": 3, "dup_count": 0}],
        "ignored_similar_pairs": [["SeriesA", "SeriesB"]],
    }
    cfg_path.write_text(json.dumps(legacy_payload, ensure_ascii=False, indent=2), encoding="utf-8")
    before_size = cfg_path.stat().st_size

    # 1. load_config 觸發自動遷移並回傳 100% 完整相容資料
    loaded = cfg_mod.load_config()
    assert len(loaded["doujin_circles"]) == 2
    assert loaded["book_category_overrides"]["bt_rec_1"] == "漫畫"
    assert loaded["series_cover_overrides"]["SampleSeries"]["book_uid"] == "bt_rec_1"
    # v5.0.10 方案 B：series_aliases 已停用，遷移瘦身後恆回傳空字典
    assert loaded["series_aliases"] == {}
    assert loaded["series_statuses"]["NewName"] == "completed"
    assert "NewName" in loaded["reviewed_series"]
    assert loaded["normalized_ignored_groups"][0]["key"] == "sampleseries"
    assert loaded["ignored_similar_pairs"] == [["SeriesA", "SeriesB"]]

    # 2. config.legacy.json 嚴格唯讀留存，且磁碟上的 config.json 已瘦身不含已搬遷資料鍵
    legacy_bak = tmp_path / "config.legacy.json"
    assert legacy_bak.exists()
    legacy_mtime = legacy_bak.stat().st_mtime_ns
    disk_slim = json.loads(cfg_path.read_text(encoding="utf-8"))
    for k in MIGRATED_CONFIG_DATA_KEYS:
        assert k not in disk_slim, f"瘦身後 config.json 不應再含 {k}"
    assert cfg_path.stat().st_size < before_size

    # 3. 後續僅更新 doujin_circles：寫入 SQLite，不觸碰 config.json 也不改動 config.legacy.json
    slim_mtime = cfg_path.stat().st_mtime_ns
    cfg_mod.save_config({
        "doujin_circles": loaded["doujin_circles"] + [{"circle_name": "GammaCircle", "melon_circle_id": "55555"}]
    })
    assert cfg_path.stat().st_mtime_ns == slim_mtime
    assert legacy_bak.stat().st_mtime_ns == legacy_mtime
    reloaded = cfg_mod.load_config()
    assert len(reloaded["doujin_circles"]) == 3
    assert any(c["circle_name"] == "GammaCircle" for c in reloaded["doujin_circles"])


def test_source_links_tombstone_lookup(tmp_path):
    db_file = tmp_path / "data" / "booktracker.db"
    repo = SourceLinksRepository(str(db_file))
    repo.add_link(
        record_id="bt_main_1",
        source_type="bookwalker",
        source_key="bw_998877",
        source_url="https://www.bookwalker.com.tw/product/998877",
        media_type="電子書",
        is_tombstone=True,
        merged_from_record_id="bt_old_bw_1",
    )
    hit = repo.find_by_source("bookwalker", "bw_998877")
    assert hit is not None
    assert hit["record_id"] == "bt_main_1"
    assert hit["is_tombstone"] == 1
    assert hit["merged_from_record_id"] == "bt_old_bw_1"
