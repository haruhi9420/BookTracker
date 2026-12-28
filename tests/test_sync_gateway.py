"""0-A 測試：統一雲端寫入閘道（CloudWriteGateway）、快照摺疊、防迴圈、斷路器、非阻塞收錄與記憶體索引加速。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import app as app_mod
import core.config as cfg_mod
import core.doujin as doujin_mod
from core.db.legacy_migrator import reset_legacy_migration_cache
from core.db.memory_index import get_memory_index
from core.db.migrations import reset_migration_cache
from core.gas_client import GasClientError
from core.storage import LocalStorage
from core.sync_engine import CIRCUIT_BREAKER_THRESHOLD, CloudWriteGateway


def test_gateway_coalescing_anti_loop_and_circuit_breaker(tmp_path):
    reset_migration_cache()
    db_path = tmp_path / "data" / "booktracker.db"
    st = LocalStorage(str(db_path))
    call_log = []
    should_fail = {"flag": False}

    class _FakeGas:
        def is_configured(self):
            return True

        def sync_doujin_circles(self, circles):
            if should_fail["flag"]:
                raise GasClientError("模擬 GAS 暫時忙碌")
            call_log.append(("sync_doujin_circles", len(circles)))
            return {"ok": True}

        def save_settings_backup(self, _snap):
            call_log.append(("save_settings_backup", 1))
            return {"ok": True}

    gw = CloudWriteGateway(
        storage=st,
        gas_factory=lambda: _FakeGas(),
        cfg_loader=lambda: {"doujin_circles": [{"circle_name": "C1"}, {"circle_name": "C2"}]},
        expected_gas_version="4.15.0",
    )

    # 1. 防迴圈：source="cloud" 絕不入列
    res_loop = gw.enqueue_snapshot(channel="doujin_circles", source="cloud", reason="pull_merge")
    assert res_loop is None
    assert gw.get_channel_counts() == {}

    # 2. 快照摺疊：連續入列 5 次同人社團更新 → SQLite 佇列自動摺疊為 1 筆
    for i in range(5):
        gw.enqueue_snapshot(
            channel="doujin_circles",
            priority=3,
            coalesce_key="doujin_circles_latest",
            delay_sec=30.0,
            reason=f"batch_{i}",
        )
    assert gw.get_channel_counts().get("doujin_circles") == 1

    # 3. 單一寫入 Worker 一次推送完成
    fl = gw.flush_now()
    assert fl["ok"] is True
    assert call_log == [("sync_doujin_circles", 2)]
    assert gw.get_channel_counts() == {}

    # 4. 斷路器：連續失敗 3 次開啟斷路器，佇列仍安全留在 SQLite；reset_breaker 後可恢復推送
    should_fail["flag"] = True
    gw.enqueue_snapshot(channel="doujin_circles", delay_sec=30.0, reason="fail_test")
    for _ in range(CIRCUIT_BREAKER_THRESHOLD):
        r = gw.flush_now()
        assert r["ok"] is False
    st_open = gw.get_status()
    assert st_open["breaker_open"] is True
    assert st_open["state"] == "circuit_open"
    assert gw.get_channel_counts().get("doujin_circles") == 1

    should_fail["flag"] = False
    gw.reset_breaker(auto_flush=False)
    assert gw.get_status()["breaker_open"] is False
    fl2 = gw.flush_now()
    assert fl2["ok"] is True
    assert gw.get_channel_counts() == {}


def test_async_nonblocking_ingest_and_memory_index_match(tmp_path, monkeypatch):
    reset_migration_cache()
    reset_legacy_migration_cache()
    get_memory_index().clear_all()

    cfg_path = tmp_path / "config.json"
    cfg_path.write_text(
        json.dumps({"gas_url": "https://script.google.com/macros/s/dummy/exec", "gas_token": "tok"}, ensure_ascii=False),
        encoding="utf-8",
    )
    monkeypatch.setattr(cfg_mod, "get_config_path", lambda: cfg_path)
    monkeypatch.setattr("core.paths.get_app_root", lambda: tmp_path)
    monkeypatch.setattr("core.paths.get_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr("core.storage.get_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr(app_mod, "get_data_dir", lambda: tmp_path / "data")

    gas_sync_calls = []

    class _DummyGas:
        def is_configured(self):
            return True

        def sync_doujin_circles(self, circles):
            gas_sync_calls.append(len(circles))
            return {"ok": True}

        def save_settings_backup(self, _snap):
            return {"ok": True}

    monkeypatch.setattr(app_mod, "GasClient", lambda *_a, **_kw: _DummyGas())

    # 追蹤 _collect_sheet_doujin_index 呼叫次數，確認多次 /api/doujin/match 只建一次索引！
    build_count = {"n": 0}
    orig_builder = app_mod._collect_sheet_doujin_index

    def _counted_builder(st):
        build_count["n"] += 1
        return orig_builder(st)

    monkeypatch.setattr(app_mod, "_collect_sheet_doujin_index", _counted_builder)

    flask_app = app_mod.create_app()
    flask_app.config["TESTING"] = True
    client = flask_app.test_client()

    st = LocalStorage(str(tmp_path / "data" / "booktracker.db"))
    st.set_kv("sheet_state", {
        "version": "4.15.0",
        "revision": 1,
        "purchased": [
            {"書名": "測試同人本 (01)", "社團": "FastCircle", "繪師": "FastArtist", "連結": "https://www.melonbooks.co.jp/detail/detail.php?product_id=111"},
        ],
        "wishlist": [],
        "ebook_wishlist": [],
    })

    # 連打 5 次 /api/doujin/match，MemoryIndex 應只建立 1 次索引
    for _ in range(5):
        rm = client.post("/api/doujin/match", json={"circle_name": "FastCircle", "title": "測試同人本 (01)"}).get_json()
        assert rm["ok"] is True and rm["status"] == "purchased"
    assert build_count["n"] == 1

    # 非阻塞批次收錄（async_sync=True）：毫秒落地 SQLite 並排入寫入閘道，立即回傳 queued_for_sync=True
    r_async = client.post(
        "/api/doujin/works/ingest",
        json={
            "source": "manual_browse",
            "sync_sheet_now": True,
            "async_sync": True,
            "circles": [{"circle_name": "BurstCircle1", "melon_circle_id": "9001"}],
            "works": [],
        },
    ).get_json()
    assert r_async["ok"] is True
    assert r_async["queued_for_sync"] is True
    assert r_async["circles_added"] == 1

    # 驗證 /api/sync/reset_breaker 端點可正常呼叫
    r_rst = client.post("/api/sync/reset_breaker", json={"auto_flush": False}).get_json()
    assert r_rst["ok"] is True and r_rst["sync"]["breaker_open"] is False
