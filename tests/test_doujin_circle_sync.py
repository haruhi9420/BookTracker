"""v4.13.1 測試：同人社團所有異動路徑之立即同步與防抖自動回寫 Google 試算表。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import app as app_mod
import core.config as cfg_mod


class _DummyGas:
    """模擬已連線的 GAS 用戶端，記錄所有 sync_doujin_circles 呼叫。"""

    def __init__(self, calls: list):
        self._calls = calls

    def is_configured(self) -> bool:
        return True

    def sync_doujin_circles(self, circles):
        self._calls.append([dict(c) for c in (circles or [])])
        return {"ok": True, "count": len(circles or [])}

    def save_settings_backup(self, _snap):
        return {"ok": True}

    def batch_update_books(self, items):
        return {"ok": True, "updated": len(items or []), "revision": 2}

    def merge_purchased(self, books):
        return {"ok": True, "added": len(books or []), "skipped": 0, "upgraded_dual": 0}


@pytest.fixture()
def isolated_app(tmp_path, monkeypatch):
    cfg_path = tmp_path / "config.json"
    cfg_path.write_text(
        json.dumps(
            {
                "gas_url": "https://script.google.com/macros/s/dummy/exec",
                "gas_token": "tok_test",
                "doujin_circles": [
                    {
                        "id": "c_alpha",
                        "circle_name": "TestCircleA",
                        "authors": ["ArtistA"],
                        "melon_circle_id": "1001",
                        "notify_new_releases": False,
                        "watch_signature": True,
                    },
                    {
                        "id": "c_comm",
                        "circle_name": "FakeImprintPress",
                        "authors": [],
                        "notify_new_releases": False,
                        "watch_signature": True,
                    },
                ],
                "local_first": {"enabled": False},
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (tmp_path / "data").mkdir(parents=True, exist_ok=True)
    (tmp_path / "logs").mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr("core.paths.get_app_root", lambda: tmp_path)
    monkeypatch.setattr("core.paths.get_config_path", lambda: cfg_path)
    monkeypatch.setattr("core.paths.get_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr("core.paths.get_logs_dir", lambda: tmp_path / "logs")
    monkeypatch.setattr(cfg_mod, "get_config_path", lambda: cfg_path)
    monkeypatch.setattr(app_mod, "get_app_root", lambda: tmp_path)
    monkeypatch.setattr(app_mod, "get_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr(app_mod, "get_logs_dir", lambda: tmp_path / "logs")

    sync_calls: list = []
    monkeypatch.setattr(app_mod, "GasClient", lambda *_a, **_kw: _DummyGas(sync_calls))

    flask_app = app_mod.create_app()
    flask_app.config["TESTING"] = True
    return flask_app, sync_calls


def test_manual_extension_circle_save_syncs_immediately_and_preserves_authors(isolated_app):
    flask_app, sync_calls = isolated_app
    client = flask_app.test_client()

    resp = client.post(
        "/api/doujin/circles",
        json={
            "circle_name": "TestCircleA",
            "authors": ["ArtistB"],
            "melon_circle_id": "1001",
            "sync_sheet_now": True,
        },
    )
    data = resp.get_json()
    assert resp.status_code == 200
    assert data["ok"] is True
    assert data["sheet_synced"] is True
    assert len(sync_calls) == 1
    synced_a = next(c for c in sync_calls[0] if c["circle_name"] == "TestCircleA")
    # 非 manual_edit 時應保留原本繪師並合併新繪師
    assert set(synced_a["authors"]) == {"ArtistA", "ArtistB"}


def test_directory_batch_ingest_syncs_immediately_and_filters_commercial(isolated_app):
    flask_app, sync_calls = isolated_app
    client = flask_app.test_client()

    resp = client.post(
        "/api/doujin/works/ingest",
        json={
            "source": "manual_browse",
            "sync_sheet_now": True,
            "circles": [
                {"circle_name": "メロンブックス", "melon_circle_id": "16213"},
                {"circle_name": "NewCircleOne", "melon_circle_id": "2001"},
                {"circle_name": "NewCircleTwo", "melon_circle_id": "2002"},
            ],
            "works": [],
        },
    )
    data = resp.get_json()
    assert resp.status_code == 200
    assert data["ok"] is True
    assert data["circles_added"] == 2
    assert data["sheet_synced"] is True
    assert len(sync_calls) == 1
    names = {c["circle_name"] for c in sync_calls[0]}
    assert "NewCircleOne" in names
    assert "NewCircleTwo" in names
    assert "メロンブックス" not in names


def test_auto_browse_ingest_schedules_debounced_sync_and_flushes(isolated_app):
    flask_app, sync_calls = isolated_app
    client = flask_app.test_client()

    resp = client.post(
        "/api/doujin/works/ingest",
        json={
            "source": "manual_browse",
            "circles": [{"circle_name": "AutoCollectedCircle", "melon_circle_id": "3003"}],
            "works": [],
        },
    )
    data = resp.get_json()
    assert resp.status_code == 200
    assert data["circles_added"] == 1
    # 未帶 sync_sheet_now 時走防抖計時器，尚未立即打 GAS
    assert len(sync_calls) == 0

    # 模擬退出前或批次結束沖刷
    flushed = flask_app.flush_doujin_circles_sync(wait=True)
    assert flushed is True
    assert len(sync_calls) == 1
    assert any(c["circle_name"] == "AutoCollectedCircle" for c in sync_calls[0])


def test_promote_commercial_immediately_syncs_circles_sheet(isolated_app):
    flask_app, sync_calls = isolated_app
    client = flask_app.test_client()

    resp = client.post(
        "/api/doujin/promote_commercial",
        json={"circle_name": "FakeImprintPress"},
    )
    data = resp.get_json()
    assert resp.status_code == 200
    assert data["ok"] is True
    assert data["removed_circles"] == 1
    assert data["circles_sheet_synced"] is True
    assert len(sync_calls) == 1
    names = {c["circle_name"] for c in sync_calls[0]}
    assert "FakeImprintPress" not in names
    assert "TestCircleA" in names


def test_import_orders_schedules_debounced_circle_sync(isolated_app):
    flask_app, sync_calls = isolated_app
    client = flask_app.test_client()

    resp = client.post(
        "/api/doujin/import_orders",
        json={
            "destination": "purchased",
            "items": [
                {
                    "title": "Sample Doujin Book 01",
                    "circle_name": "ImportedOrderCircle",
                    "melon_circle_id": "4004",
                    "authors": ["OrderArtist"],
                    "store": "Melonbooks",
                    "url": "https://www.melonbooks.co.jp/detail/detail.php?product_id=999001",
                }
            ],
        },
    )
    data = resp.get_json()
    assert resp.status_code == 200
    assert data["ok"] is True
    flushed = flask_app.flush_doujin_circles_sync(wait=True)
    assert flushed is True
    assert len(sync_calls) == 1
    assert any(c["circle_name"] == "ImportedOrderCircle" for c in sync_calls[0])
