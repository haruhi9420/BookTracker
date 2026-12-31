"""
v5.0.2 綜合整合測試（100% 去識別化）：
1. SQLite Schema v2 獨立表 person_external_ids（CRUD、合併人物自動轉移、刪除級聯清除、API 路由）
2. 規則 #11 擴表後首次重啟自動同步雲端（創作人主檔公開 ＋ _人物外部ID 隱藏 ＋ 公開/私密簽名，免手動按同步）
3. 全出版社／全書店日文版封面補位 ＋ 背景自動換台版監測（0–180 天每日、180–210 天每週、滿 210 天自動停止巡檢、回溯書架、尊重手動鎖定封面）
4. MemoryIndex 快速批次比對（150 筆上限）＋ 繪師外部 ID 精準比對（即使列表頁名字被截斷成 ... 仍精準命中）
"""

from __future__ import annotations

from datetime import datetime, timedelta
import io
from pathlib import Path

from PIL import Image

import app as app_mod
import core.config as cfg_mod
from core.cover_resolver import evaluate_jp_monitor_schedule, is_jp_cover_url
from core.cover_vault import cover_key_for_book, save_cover_bytes
from core.db.migrations import CURRENT_SCHEMA_VERSION, get_schema_version
from core.db.repositories.collection_repo import CollectionRepository
from core.doujin import match_doujin_item
import core.logger as log_mod
from core.models import BookItem, deduplicate_books, is_placeholder_cover
import core.paths as paths_mod
from core.storage import LocalStorage

ROOT = Path(__file__).resolve().parents[1]


def _make_webp_png_bytes(color=(60, 140, 220)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (48, 64), color=color).save(buf, format="PNG")
    return buf.getvalue()


def _setup_v502_env(tmp_path, monkeypatch, fake_gas=None):
    monkeypatch.setattr(paths_mod, "get_app_root", lambda: tmp_path)
    monkeypatch.setattr(paths_mod, "get_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr(paths_mod, "get_logs_dir", lambda: tmp_path / "logs")
    monkeypatch.setattr(cfg_mod, "get_config_path", lambda: tmp_path / "config.json")
    monkeypatch.setattr(app_mod, "get_app_root", lambda: tmp_path)
    monkeypatch.setattr(app_mod, "get_logs_dir", lambda: tmp_path / "logs")
    monkeypatch.setattr(log_mod, "_GLOBAL_LOGGER", log_mod.ActionLogger(logs_dir=tmp_path / "logs"))
    cfg_mod.save_config({"gas_url": "https://script.google.com/macros/s/demo/exec"})
    st = LocalStorage()
    st.set_kv("sheet_state", {
        "version": app_mod.REQUIRED_GAS_VERSION,
        "revision": 50,
        "wishlist": [],
        "ebook_wishlist": [],
        "purchased": [
            {
                "系統ID": "rec_v502_1",
                "書名": "蒼藍星紀 (01)",
                "作者": "青空測試作者",
                "繪師": "星野測試繪師",
                "出版社": "台灣角川",
                "ISBN": "9786264008811",
                "辨識鍵": "蒼藍星紀::v1::normal",
                "連結": "https://www.kadokawa.com.tw/products/9786264008811",
                "載體類型": "實體書",
                "簽名書": "是",
            },
            {
                "系統ID": "rec_v502_2",
                "書名": "星屑畫集 01",
                "作者": "",
                "繪師": "星野測試繪師",
                "社團": "星屑測試社",
                "出版社": "同人誌",
                "載體類型": "實體書",
                "簽名書": "是",
            },
        ],
        "tracked": [],
    })
    if fake_gas is not None:
        monkeypatch.setattr(app_mod, "GasClient", lambda url, tok="": fake_gas)
    flask_app = app_mod.create_app()
    return flask_app, flask_app.test_client(), st


def test_v502_schema_v2_person_external_ids_and_rule11_startup_auto_sync(tmp_path, monkeypatch):
    synced_tables = []

    class _FakeGas502:
        def is_configured(self):
            return True

        def check_revision(self):
            return {"ok": True, "version": app_mod.REQUIRED_GAS_VERSION, "revision": 50}

        def sync_hidden_table(self, table_key, rows):
            synced_tables.append((table_key, list(rows)))
            return {"ok": True, "rows": len(rows)}

    flask_app, client, st = _setup_v502_env(tmp_path, monkeypatch, fake_gas=_FakeGas502())
    assert CURRENT_SCHEMA_VERSION >= 2
    assert get_schema_version() == CURRENT_SCHEMA_VERSION

    # 1. 規則 #11：首次重啟自動同步雲端（一次完成全庫創作人匯入 ＋ 寫入 4 張雲端分頁）
    synced_tables.clear()
    boot_res = flask_app.run_startup_schema_cloud_sync(False)
    assert boot_res["ok"] is True
    assert boot_res["persons_synced"] >= 2
    expected_tables = ["signatures_public", "signatures_private", "persons", "person_external_ids"]
    synced_keys = [k for k, _ in synced_tables]
    for tbl in expected_tables:
        assert tbl in synced_keys, f"首次啟動同步缺少分頁：{tbl}（實際：{synced_keys}）"
    assert synced_keys[:4] == expected_tables
    for extra_tbl in ("decisions", "series_relations", "source_links", "category_overrides"):
        assert extra_tbl in synced_keys, f"v5.0.14 首次啟動同步缺少隱藏表：{extra_tbl}"
    assert st.get_kv("collection_cloud_synced_schema_v") == CURRENT_SCHEMA_VERSION

    # 第二次啟動自動略過（不重複浪費雲端配額）
    boot_res2 = flask_app.run_startup_schema_cloud_sync(False)
    assert boot_res2.get("skipped") is True

    # 2. 綁定繪師外部站點 ID（獨立表 person_external_ids）並驗證精準命中截斷名稱！
    r_ext = client.post("/api/persons/external_ids", json={
        "artist_name": "星野測試繪師",
        "platform": "melonbooks",
        "external_id": "id:998877",
        "profile_url": "https://www.melonbooks.co.jp/search/search.php?name=test&text_type=author",
    }).get_json()
    assert r_ext["ok"] is True and r_ext["count"] == 1
    ext_row_id = r_ext["saved"][0]["id"]

    # 3. 驗證列表頁繪師名即使被截斷成「星野測...」，靠 external_id 依然 O(1) 精準命中繪師與簽名數！
    r_match = client.post("/api/doujin/match", json={
        "items": [
            {
                "store": "melonbooks",
                "product_id": "1234567",
                "title": "全新合作簽名本",
                "circle_name": "全新未知社團",
                "authors": ["星野測..."],
                "author_external_ids": [{"platform": "melonbooks", "external_id": "id:998877"}],
            }
        ]
    }).get_json()
    assert r_match["ok"] is True
    m0 = r_match["results"][0]
    assert m0["match_scope"] == "artist_only"
    assert m0["artist_owned_count"] >= 2
    assert m0["artist_signed_count"] >= 2

    # 4. 合併兩位人物時，person_external_ids 自動轉移不脫鉤
    p_new = client.post("/api/persons", json={"display_name": "星野合併目標", "roles": ["繪師"]}).get_json()["person"]
    p_src = CollectionRepository().find_person_by_external_id("melonbooks", "id:998877")
    assert p_src is not None
    mg = client.post("/api/persons/merge", json={
        "keep_person_id": p_new["person_id"],
        "absorb_person_id": p_src["person_id"],
    }).get_json()
    assert mg["ok"] is True
    p_after = CollectionRepository().find_person_by_external_id("melonbooks", "id:998877")
    assert p_after is not None and p_after["person_id"] == p_new["person_id"]

    # 5. 刪除外部 ID
    assert client.delete(f"/api/persons/external_ids/{ext_row_id}").get_json()["deleted"] is True


def test_v502_jp_cover_monitor_schedule_upgrade_and_210_day_retire(tmp_path, monkeypatch):
    # 1. 驗證排程邏輯：0–180 天每 24h、180–210 天每 7 天、滿 210 天停止巡檢 ("retire")
    now = datetime(2026, 12, 29, 12, 0, 0)
    assert evaluate_jp_monitor_schedule((now - timedelta(days=5)).isoformat(), "", now=now) == "check"
    assert evaluate_jp_monitor_schedule((now - timedelta(days=5)).isoformat(), (now - timedelta(hours=12)).isoformat(), now=now) == "wait"
    assert evaluate_jp_monitor_schedule((now - timedelta(days=5)).isoformat(), (now - timedelta(hours=25)).isoformat(), now=now) == "check"
    assert evaluate_jp_monitor_schedule((now - timedelta(days=190)).isoformat(), (now - timedelta(days=3)).isoformat(), now=now) == "wait"
    assert evaluate_jp_monitor_schedule((now - timedelta(days=190)).isoformat(), (now - timedelta(days=8)).isoformat(), now=now) == "check"
    assert evaluate_jp_monitor_schedule((now - timedelta(days=211)).isoformat(), (now - timedelta(days=1)).isoformat(), now=now) == "retire"

    # 2. 驗證佔位圖識別與台版封面優先壓過日文版封面
    assert is_placeholder_cover("https://example.com/adult-mask.jpg") is True
    assert is_placeholder_cover("https://example.com/now_printing.png") is True
    assert is_jp_cover_url("https://s4.anilist.co/file/anilistcdn/media/manga/cover/large/bx1.jpg") is True

    b_jp = BookItem.from_raw({
        "title": "測試台日封面合併 (01)",
        "isbn": "9786264008822",
        "publisher": "東立",
        "sale_price": 120,
        "store": "東立官網",
        "image_url": "https://s4.anilist.co/file/anilistcdn/media/manga/cover/large/bx1.jpg",
        "cover_is_jp": True,
    })
    b_tw = BookItem.from_raw({
        "title": "測試台日封面合併 (01)",
        "isbn": "9786264008822",
        "publisher": "東立",
        "sale_price": 130,
        "store": "誠品線上",
        "image_url": "https://s.eslite.com/upload/product/tw_real_cover.jpg",
        "cover_is_jp": False,
    })
    merged = deduplicate_books([b_jp, b_tw])
    assert len(merged) == 1
    assert merged[0].image_url == "https://s.eslite.com/upload/product/tw_real_cover.jpg"
    assert merged[0].cover_is_jp is False

    # 3. 驗證書架回溯監測 ＋ 自動換台版 ＋ 滿 210 天自動停止 ＋ 嚴格跳過手動鎖定封面
    flask_app, client, st = _setup_v502_env(tmp_path, monkeypatch)
    ck1 = cover_key_for_book(isbn="9786264008811", book_key="蒼藍星紀::v1::normal", title="蒼藍星紀 (01)")
    save_cover_bytes(_make_webp_png_bytes((200, 50, 50)), ck1)
    st.set_kv("cover_source_urls", {
        ck1: "https://s4.anilist.co/file/anilistcdn/media/manga/cover/large/bx99.jpg",
    })
    # 預先塞一筆已滿 215 天的舊監測項目，以及一筆手動鎖定封面項目
    st.set_kv("custom_cover_keys", ["isbn_9786264000009"])
    st.set_kv("jp_cover_watchlist", {
        "isbn_9786264000008": {
            "cover_key": "isbn_9786264000008",
            "title": "超齡215天舊書 (01)",
            "isbn": "9786264000008",
            "first_seen_at": (datetime.now() - timedelta(days=215)).isoformat(timespec="seconds"),
            "last_checked_at": "",
            "retired": False,
        },
        "isbn_9786264000009": {
            "cover_key": "isbn_9786264000009",
            "title": "手動鎖定書 (01)",
            "isbn": "9786264000009",
            "first_seen_at": datetime.now().isoformat(timespec="seconds"),
            "last_checked_at": "",
            "retired": False,
        },
    })

    # Mock 台灣書店已補上台版封面
    monkeypatch.setattr(
        app_mod,
        "check_tw_cover_upgrade",
        lambda entry, scrapers: ("https://www.kadokawa.com.tw/tw_cover_ok.jpg", "台灣角川官網")
        if entry.get("cover_key") == ck1
        else ("", ""),
    )
    monkeypatch.setattr(app_mod, "save_cover_from_url", lambda url, key, overwrite=False: True)

    res = client.post("/api/covers/jp_monitor/run", json={"force_all": True}).get_json()
    assert res["ok"] is True
    assert res["upgraded"] == 1
    assert res["retired_now"] == 1
    assert res["active_count"] == 0
    assert res["retired_count"] == 1

    # 驗證 cover_source_urls 已升級為台版網址、且手動鎖定項目已被移出監測
    assert st.get_kv("cover_source_urls")[ck1] == "https://www.kadokawa.com.tw/tw_cover_ok.jpg"
    wl_after = st.get_kv("jp_cover_watchlist") or {}
    assert ck1 not in wl_after
    assert "isbn_9786264000009" not in wl_after
    assert wl_after["isbn_9786264000008"]["retired"] is True

    # 驗證 /api/covers/stats 回傳 jp_monitor 統計
    st_r = client.get("/api/covers/stats").get_json()
    assert st_r["ok"] is True and st_r["jp_monitor"]["retired_count"] == 1
    se = flask_app.config["BT_CTX"]["sync_engine"]
    if getattr(se, "_timer", None):
        se._timer.cancel()
