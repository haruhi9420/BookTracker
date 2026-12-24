"""BookTracker v4.4.0 完整回歸測試（100% 去識別化）：
1. 跨分頁 GAS 版本解鎖與嚴格版本一致性（v4.4.0）
2. 24 欄獨立 X 欄「系列名」與書架／追蹤／斷集統一分組
3. 哈密瓜 R18 封面移除 &c=1 並帶入成年 Cookie
4. 同人社團自動補齊空白繪師與商業成人漫畫出版社／社團嚴格分離＋一鍵校正 API
5. 台幣 NT$ 與日圓 ¥ 分計＋自訂匯率試算＋台灣銀行日圓牌告匯率解析
6. 新書特裝按鈕防變形、背景作業 LOG 記錄與前端／擴充套件靜態完整性
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest.mock import patch

import openpyxl

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import app as app_mod
from core.analytics import compute_collection_stats, detect_volume_gaps, export_sheets_to_xlsx
from core.cover_vault import _build_cover_request_headers, sanitize_melonbooks_cover_url
from core.doujin import build_doujin_catalog
from core.normalizer import get_row_series_name, is_jpy_book
from core.organizer import build_sheet_index
from core.storage import LocalStorage
from core.sync_engine import LocalFirstSyncEngine


def test_v440_strict_version_alignment_and_sync_unlock(tmp_path):
    assert app_mod.APP_VERSION == "4.4.1"
    gas_text = (ROOT / "gas" / "Code.gs").read_text(encoding="utf-8")
    assert 'const GAS_VERSION = "4.4.1";' in gas_text
    assert "const COL_SERIES = 23;" in gas_text
    assert "function extractSeriesNameGas_" in gas_text

    manifest = json.loads((ROOT / "browser_extension" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["version"] == "4.4.1"

    html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    assert "v4.4.1" in html
    assert "bt_gas_version_unlocked" in html

    # 測試 set_cloud_gas_version 單一真相源可立刻清除舊版鎖定狀態
    storage = LocalStorage(tmp_path / "sync.db")
    engine = LocalFirstSyncEngine(
        storage,
        gas_factory=lambda: None,
        cfg_loader=lambda: {},
        expected_gas_version="4.4.1",
    )
    engine.set_cloud_gas_version("4.3.2")
    st_old = engine.get_status()
    assert st_old["gas_version_locked"] is True
    assert st_old["sheet_version"] == "4.3.2"

    engine.set_cloud_gas_version("4.4.1")
    st_new = engine.get_status()
    assert st_new["gas_version_locked"] is False
    assert st_new["state"] != "upgrade_required"
    assert st_new["sheet_version"] == "4.4.1"


def test_v440_independent_series_column_24cols(tmp_path):
    sheet_state = {
        "purchased": [
            {
                "購買日期": "2026-01-01",
                "書名": "測試幻想編年史 (01) 首刷附錄版",
                "集數": "1",
                "版本": "首刷附錄版",
                "作者": "作者甲",
                "出版社": "東立",
                "定價": 240,
                "優惠價": 210,
                "系列名": "測試幻想編年史",
                "系統ID": "bt_s1",
            },
            {
                "購買日期": "2026-02-01",
                "書名": "測試幻想編年史 小說 2 附書卡",
                "集數": "2",
                "版本": "附書卡",
                "作者": "作者甲",
                "出版社": "東立",
                "定價": 240,
                "優惠價": 210,
                "系列名": "測試幻想編年史",
                "系統ID": "bt_s2",
            },
            {
                "購買日期": "2026-03-01",
                "書名": "測試幻想編年史 (04)",
                "集數": "4",
                "版本": "普通版",
                "作者": "作者甲",
                "出版社": "東立",
                "定價": 240,
                "優惠價": 210,
                "系列名": "測試幻想編年史",
                "系統ID": "bt_s4",
            },
        ],
        "wishlist": [],
        "ebook_wishlist": [],
        "tracked": [],
    }

    assert get_row_series_name(sheet_state["purchased"][1])[0] == "測試幻想編年史"

    idx = build_sheet_index(sheet_state)
    assert len(idx["tracked_list"]) == 1
    assert idx["tracked_list"][0]["series_name"] == "測試幻想編年史"
    assert idx["tracked_list"][0]["bought_count"] == 3
    assert idx["tracked_list"][0]["max_volume_num"] == 4

    gaps = detect_volume_gaps(sheet_state)
    assert len(gaps) == 1
    assert gaps[0]["series_name"] == "測試幻想編年史"
    assert gaps[0]["missing_vols"] == [3]

    out_xlsx = tmp_path / "export_v440.xlsx"
    export_sheets_to_xlsx(sheet_state, out_xlsx)
    wb = openpyxl.load_workbook(out_xlsx)
    ws_pur = wb["已購買清單(新)"]
    headers = [ws_pur.cell(1, c).value for c in range(1, ws_pur.max_column + 1)]
    assert len(headers) == 24
    assert headers[23] == "系列名"
    assert ws_pur.cell(2, 24).value == "測試幻想編年史"


def test_v440_melonbooks_r18_cover_sanitizer():
    censored = "//melonbooks.akamaized.net/user_data/packages/resize_image.php?image=212001234567.jpg&width=300&c=1&aa=1"
    clean = sanitize_melonbooks_cover_url(censored)
    assert clean.startswith("https://melonbooks.akamaized.net/")
    assert "c=1" not in clean
    assert "aa=1" not in clean
    assert "image=212001234567.jpg" in clean

    assert sanitize_melonbooks_cover_url("https://www.melonbooks.co.jp/images/now_printing.jpg") == ""
    assert sanitize_melonbooks_cover_url("https://www.melonbooks.co.jp/images/18ban_caution.png") == ""

    hdrs = _build_cover_request_headers("https://melonbooks.akamaized.net/user_data/packages/resize_image.php?image=1.jpg")
    assert "AUTH_ADULT=1" in hdrs.get("Cookie", "")


def test_v440_doujin_illustrator_backfill():
    sheet_state = {
        "purchased": [
            {
                "書名": "星塵畫集 (01)",
                "作者": "測試繪師K",
                "社團": "星塵同人社",
                "出版社": "星塵同人社",
                "書店來源": "Melonbooks",
            }
        ],
        "wishlist": [],
        "ebook_wishlist": [],
    }
    saved_circles = [
        {"circle_name": "星塵同人社", "authors": [], "melon_circle_id": "12345"},
    ]
    works_cache = {
        "melon_999": {
            "store": "melonbooks",
            "circle_name": "星塵同人社",
            "title": "星塵畫集 (02)",
            "author": "合作繪師M",
            "url": "https://www.melonbooks.co.jp/detail/detail.php?product_id=999",
        }
    }
    cat = build_doujin_catalog(sheet_state, saved_circles, works_cache)
    assert len(cat["circles"]) == 1
    authors = cat["circles"][0]["authors"]
    assert "測試繪師K" in authors
    assert "合作繪師M" in authors


def test_v440_jpy_twd_currency_and_bot_rate(tmp_path, monkeypatch):
    tw_book = {"書名": "台灣輕小說 (01)", "出版社": "東立", "定價": 240, "優惠價": 200, "購買日期": "2026-12-01"}
    jp_book = {
        "書名": "測試同人誌",
        "出版社": "星塵社",
        "社團": "星塵社",
        "書店來源": "Melonbooks",
        "連結": "https://www.melonbooks.co.jp/detail/detail.php?product_id=1001",
        "定價": 1100,
        "優惠價": 1100,
        "購買日期": "2026-12-05",
    }
    assert is_jpy_book(tw_book) is False
    assert is_jpy_book(jp_book) is True

    stats = compute_collection_stats(
        {"purchased": [tw_book, jp_book], "wishlist": [jp_book], "ebook_wishlist": []},
        monthly_budget_limit=1000,
        today_str="2026-12-10",
        jpy_to_twd_rate=0.22,
    )
    assert stats["purchased_total_cost"] == 200
    assert stats["purchased_total_jpy"] == 1100
    assert stats["purchased_total_twd_ref"] == 200 + round(1100 * 0.22)
    assert stats["physical_wishlist_cost"] == 0
    assert stats["physical_wishlist_jpy"] == 1100
    assert stats["monthly_budget"]["spent"] == 200
    assert stats["monthly_budget"]["spent_jpy"] == 1100

    # 測試 BOT 台銀牌告 CSV 解析
    fake_csv = (
        "幣別,匯率,現金,即期,遠期10天,遠期30天,遠期60天,遠期90天,遠期120天,遠期150天,遠期180天,匯率,現金,即期\n"
        "USD,本行買入,32.10,32.45,0,0,0,0,0,0,0,本行賣出,32.77,32.55\n"
        "JPY,本行買入,0.2050,0.2120,0,0,0,0,0,0,0,本行賣出,0.2178,0.2160\n"
    )

    class _FakeResp:
        status_code = 200
        text = fake_csv
        content = fake_csv.encode("utf-8")

        def raise_for_status(self):
            return None

    (tmp_path / "data").mkdir(parents=True, exist_ok=True)
    (tmp_path / "logs").mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr("core.paths.get_app_root", lambda: tmp_path)
    monkeypatch.setattr("core.paths.get_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr("core.paths.get_logs_dir", lambda: tmp_path / "logs")
    monkeypatch.setattr("core.paths.get_config_path", lambda: tmp_path / "config.json")
    monkeypatch.setattr("core.config.get_config_path", lambda: tmp_path / "config.json")
    monkeypatch.setattr("core.storage.get_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr(app_mod, "get_app_root", lambda: tmp_path)
    monkeypatch.setattr(app_mod, "get_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr(app_mod, "get_logs_dir", lambda: tmp_path / "logs")

    flask_app = app_mod.create_app()
    flask_app.testing = True
    client = flask_app.test_client()

    with patch("app.requests.get", return_value=_FakeResp()):
        r_fx = client.get("/api/fx/bot_jpy?force=1")
    assert r_fx.status_code == 200
    fx = r_fx.get_json()
    assert fx["ok"] is True
    assert fx["spot_sell"] == 0.216
    assert fx["cash_sell"] == 0.2178

    r_set = client.post("/api/fx/rate", json={"jpy_to_twd_rate": 0.225})
    assert r_set.status_code == 200
    assert r_set.get_json()["jpy_to_twd_rate"] == 0.225


def test_v440_commercial_vs_doujin_import_and_store_audit(tmp_path, monkeypatch):
    (tmp_path / "data").mkdir(parents=True, exist_ok=True)
    (tmp_path / "logs").mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr("core.paths.get_app_root", lambda: tmp_path)
    monkeypatch.setattr("core.paths.get_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr("core.paths.get_logs_dir", lambda: tmp_path / "logs")
    monkeypatch.setattr("core.paths.get_config_path", lambda: tmp_path / "config.json")
    monkeypatch.setattr("core.config.get_config_path", lambda: tmp_path / "config.json")
    monkeypatch.setattr("core.storage.get_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr(app_mod, "get_app_root", lambda: tmp_path)
    monkeypatch.setattr(app_mod, "get_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr(app_mod, "get_logs_dir", lambda: tmp_path / "logs")

    class _FakeGas:
        def is_configured(self):
            return True

        def check_revision(self):
            return {"ok": True, "version": app_mod.APP_VERSION, "revision": 10}

        def apply_sync_batch(self, ops, source="desktop"):
            return {"ok": True, "applied": len(ops), "revision": 11, "results": [{"op_id": o.get("op_id"), "ok": True} for o in ops]}

    monkeypatch.setattr(app_mod, "GasClient", lambda url, tok="": _FakeGas())
    (tmp_path / "config.json").write_text(
        json.dumps({
            "gas_url": "https://example.invalid/exec",
            "local_first": {"enabled": True, "debounce_sec": 30},
            "doujin_circles": [{"circle_name": "ワニマガジン社", "authors": []}],
        }),
        encoding="utf-8",
    )
    storage = LocalStorage(tmp_path / "data" / "booktracker.db")
    storage.set_kv("sheet_state", {
        "version": app_mod.APP_VERSION,
        "revision": 10,
        "purchased": [
            {
                "系統ID": "bt_err_adult1",
                "購買日期": "2026-10-01",
                "書名": "測試商業成人單行本",
                "集數": "1",
                "版本": "同人誌",
                "作者": "",
                "出版社": "ワニマガジン社",
                "社團": "ワニマガジン社",
                "書店來源": "Melonbooks",
                "連結": "https://www.melonbooks.co.jp/detail/detail.php?product_id=555555",
                "辨識鍵": "測試商業成人單行本::v1::special",
            }
        ],
        "wishlist": [],
        "ebook_wishlist": [],
    })

    flask_app = app_mod.create_app()
    flask_app.testing = True
    client = flask_app.test_client()

    # 1. 新匯入一筆商業成人漫畫 ＋ 一筆真正同人本：確認嚴格分開
    r_imp = client.post("/api/doujin/import_orders", json={
        "destination": "purchased",
        "items": [
            {
                "title": "新商業漫畫單行本",
                "author": "商業作家A",
                "publisher": "コアマガジン",
                "circle": "",
                "is_commercial": True,
                "store": "Melonbooks",
                "price": 1320,
                "url": "https://www.melonbooks.co.jp/detail/detail.php?product_id=666666",
            },
            {
                "title": "新同人本作品",
                "author": "同人繪師B",
                "circle": "測試真社團",
                "is_commercial": False,
                "store": "Melonbooks",
                "price": 880,
                "url": "https://www.melonbooks.co.jp/detail/detail.php?product_id=777777",
            },
        ],
    })
    assert r_imp.status_code == 200
    imp_data = r_imp.get_json()
    assert imp_data["ok"] is True and imp_data["added"] == 2

    cfg_after_imp = json.loads((tmp_path / "config.json").read_text(encoding="utf-8"))
    circle_names = [c["circle_name"] for c in cfg_after_imp.get("doujin_circles", [])]
    assert "測試真社團" in circle_names
    assert "コアマガジン" not in circle_names

    # 2. 掃描並一鍵校正既有的誤分類商業漫畫（清空社團、補上作者、移出 doujin_circles）
    r_t = client.get("/api/doujin/store_audit_targets")
    assert r_t.status_code == 200
    targets = r_t.get_json()["targets"]
    assert any(t["record_id"] == "bt_err_adult1" for t in targets)

    r_fix = client.post("/api/doujin/apply_store_audit", json={
        "items": [
            {
                "sheet_type": "purchased",
                "record_id": "bt_err_adult1",
                "orig_title": "測試商業成人單行本",
                "is_commercial": True,
                "publisher": "ワニマガジン社",
                "circle": "",
                "author": "補齊作者Z",
                "edition": "成人漫畫",
            }
        ]
    })
    assert r_fix.status_code == 200
    fix_data = r_fix.get_json()
    assert fix_data["ok"] is True
    assert fix_data["fixed_commercial"] == 1
    assert fix_data["fixed_authors"] == 1
    assert fix_data["removed_circles"] == 1

    st_after = storage.get_kv("sheet_state", {})
    fixed_row = next(r for r in st_after["purchased"] if r["系統ID"] == "bt_err_adult1")
    assert fixed_row["社團"] == ""
    assert fixed_row["作者"] == "補齊作者Z"
    assert fixed_row["出版社"] == "ワニマガジン社"
    assert fixed_row["版本"] == "普通版"

    cfg_after_fix = json.loads((tmp_path / "config.json").read_text(encoding="utf-8"))
    assert all(c["circle_name"] != "ワニマガジン社" for c in cfg_after_fix.get("doujin_circles", []))


def test_v440_frontend_and_extension_integrity():
    html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    # 確認特裝按鈕不再掛 status-pill（徹底解決點擊後變小橢圓形）
    assert 'id="btn-nb-special-only" class="special-toggle-pill"' in html
    assert '#status-filter-bar .status-pill[data-status]' in html
    # 確認 24 欄系列名輸入框、系列解析、日圓函式與台銀匯率條皆已就緒
    for marker in ("eb-series", "getRowSeriesNameJs", "resolveSeriesAliasJs", "isJpyBookJs", "stats-fx-bar", "saveStatsJpyRate", "applyBotSpotJpyRate"):
        assert marker in html

    melon_js = (ROOT / "browser_extension" / "content_melonbooks.js").read_text(encoding="utf-8")
    assert "cleanMelonCoverUrl" in melon_js
    assert "サークル名" in melon_js and "出版社" in melon_js

    bg_js = (ROOT / "browser_extension" / "background.js").read_text(encoding="utf-8")
    assert "startAuditStoreBooksBg" in bg_js
    assert "bt_audit_keepalive" in bg_js
    assert "/api/doujin/store_audit_targets" in bg_js
    assert "/api/doujin/apply_store_audit" in bg_js
    assert "btn-dj-local-audit" in html
    assert "startLocalDoujinAudit" in html
    assert "local_data_seq" in html


def test_v441_author_role_filter_and_commercial_wishlist_isolation():
    """v4.4.1：過濾原作／作画／イラスト等職稱偽作者，且商業書待購清單絕不膨脹同人待購數量。"""
    from core.doujin import is_row_doujin_book, split_author_names

    cleaned = split_author_names("原作：測試原案 / 作画：測試畫師A、キャラクター原案：測試繪師B / イラスト / ネーム構成 / 他")
    assert cleaned == ["測試原案", "測試畫師A", "測試繪師B"]

    commercial_tw_wl = {
        "書名": "台灣商業漫畫 (01)",
        "作者": "原作：某作家 / 作画：測試畫師A",
        "出版社": "東立",
        "社團": "",
        "版本": "普通版",
        "書店來源": "博客來",
    }
    commercial_melon = {
        "書名": "商業成人單行本",
        "作者": "測試畫師A",
        "出版社": "ワニマガジン社",
        "社團": "",
        "版本": "普通版",
        "書店來源": "Melonbooks",
        "連結": "https://www.melonbooks.co.jp/detail/detail.php?product_id=1234",
    }
    real_doujin_wl = {
        "書名": "測試同人新刊",
        "作者": "測試畫師A",
        "出版社": "星塵社",
        "社團": "星塵社",
        "版本": "同人誌",
        "書店來源": "Melonbooks",
    }
    assert is_row_doujin_book(commercial_tw_wl) is False
    assert is_row_doujin_book(commercial_melon) is False
    assert is_row_doujin_book(real_doujin_wl) is True

    cat = build_doujin_catalog(
        sheet_state={
            "purchased": [commercial_melon],
            "wishlist": [commercial_tw_wl, real_doujin_wl],
            "ebook_wishlist": [],
        },
        circles_cfg=[
            {"circle_name": "星塵社", "authors": ["原作", "作画", "イラスト", "測試畫師A"]},
        ],
    )
    assert len(cat["circles"]) == 1
    c0 = cat["circles"][0]
    assert c0["authors"] == ["測試畫師A"]
    # 僅計入真正的同人待購（1 本），絕不混算商業台灣待購與商業哈密瓜單行本！
    assert c0["wishlist_count"] == 1
    assert c0["owned_count"] == 0
    assert cat["summary"]["total_wishlist_doujin"] == 1

