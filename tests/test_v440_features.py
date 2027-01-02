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
    assert app_mod.APP_VERSION == "5.1.22"
    assert app_mod.REQUIRED_GAS_VERSION == "5.0.21"
    gas_text = (ROOT / "gas" / "Code.gs").read_text(encoding="utf-8")
    assert 'const GAS_VERSION = "5.0.21";' in gas_text
    assert "const COL_SERIES = 23;" in gas_text
    assert "const COL_SIGNED = 24;" in gas_text
    assert "const COL_COMPLETED = 25;" in gas_text
    assert "function extractSeriesNameGas_" in gas_text

    manifest = json.loads((ROOT / "browser_extension" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["version"] == "5.0.7"

    html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    assert "v5.1.0" in html
    assert "bt_gas_version_unlocked" in html

    # 測試 set_cloud_gas_version 單一真相源可立刻清除舊版鎖定狀態
    storage = LocalStorage(tmp_path / "sync.db")
    engine = LocalFirstSyncEngine(
        storage,
        gas_factory=lambda: None,
        cfg_loader=lambda: {},
        expected_gas_version=app_mod.REQUIRED_GAS_VERSION,
    )
    engine.set_cloud_gas_version("4.3.2")
    st_old = engine.get_status()
    assert st_old["gas_version_locked"] is True
    assert st_old["sheet_version"] == "4.3.2"

    engine.set_cloud_gas_version(app_mod.REQUIRED_GAS_VERSION)
    st_new = engine.get_status()
    assert st_new["gas_version_locked"] is False
    assert st_new["state"] != "upgrade_required"
    assert st_new["sheet_version"] == app_mod.REQUIRED_GAS_VERSION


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
    assert len(headers) == 29
    assert headers[23] == "系列名"
    assert headers[24] == "簽名書"
    assert headers[25] == "完結"
    assert headers[26] == "繪師"
    assert headers[27] == "作品群組"
    assert headers[28] == "閱讀心得"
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
            return {"ok": True, "version": app_mod.REQUIRED_GAS_VERSION, "revision": 10}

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
        "version": app_mod.REQUIRED_GAS_VERSION,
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

    from core.config import load_config as _load_cfg_v440

    cfg_after_imp = _load_cfg_v440()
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

    cfg_after_fix = _load_cfg_v440()
    assert all(c["circle_name"] != "ワニマガジン社" for c in cfg_after_fix.get("doujin_circles", []))


def test_v440_frontend_and_extension_integrity():
    html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    # 確認特裝按鈕不再掛 status-pill（徹底解決點擊後變小橢圓形）
    assert 'id="btn-nb-special-only" class="special-toggle-pill"' in html
    assert '#status-filter-bar .status-pill[data-status]' in html
    # 確認 24 欄系列名輸入框、AB 作品群組、系列解析、日圓函式與台銀匯率條皆已就緒（v5.0.10 方案 B 已廢除 resolveSeriesAliasJs）
    for marker in ("eb-series", "eb-work-group", "getRowSeriesNameJs", "isJpyBookJs", "stats-fx-bar", "saveStatsJpyRate", "applyBotSpotJpyRate"):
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


def test_v442_clean_circle_name_and_commercial_imprint_classifier():
    """v4.4.2：社團名剝除 (作品数:N) 雜訊、合併重複社團，並精準辨識 404 商業書系不誤傷真實同人社團。"""
    from core.doujin import (
        clean_circle_name,
        is_commercial_imprint_name,
        merge_doujin_circle_records,
    )

    assert clean_circle_name("測試社團A\xa0(作品数:64)") == "測試社團A"
    assert clean_circle_name("測試社團B（作品数：33229）") == "測試社團B"
    assert clean_circle_name("測試社團C (12作品)") == "測試社團C"
    # 保留真正社團別名括號
    assert clean_circle_name("範例社團(別名)") == "範例社團(別名)"

    # 應辨識為商業書系／出版社
    for pub in (
        "GA文庫",
        "電撃文庫",
        "BAVEL COMICS",
        "WANIMAGAZINE COMICS SPECIAL",
        "メガストアコミックス",
        "まんがタイムKRコミックス",
        "まんがタイムKRコミックス フォワードシリーズ",
        "MFC キューンシリーズ",
        "メロンブックス (作品数:33229)",
    ):
        assert is_commercial_imprint_name(pub) is True, f"應判定為商業書系：{pub}"

    # 絕不可誤傷真實同人社團
    for real_circle in ("範例書店社團", "範例堂社團", "範例社團(別名出版)", "TEST_CIRCLE"):
        assert is_commercial_imprint_name(real_circle) is False, f"不應誤判同人社團：{real_circle}"

    # 使用者自訂白名單可即時擴充冷門商業書系
    assert is_commercial_imprint_name("NICHE_BRAND_X") is False
    assert is_commercial_imprint_name("NICHE_BRAND_X", extra_overrides=["NICHE_BRAND_X"]) is True

    # 重複社團（無作品數＋有作品數）自動合併保留兩邊作者與 ID
    merged, _, _ = merge_doujin_circle_records(
        [
            {"circle_name": "TEST_CIRCLE", "authors": ["繪師A"]},
            {"circle_name": "TEST_CIRCLE (作品数:47)", "authors": ["繪師B"], "melon_circle_id": "9999"},
        ],
        [],
    )
    assert len(merged) == 1
    assert merged[0]["circle_name"] == "TEST_CIRCLE"
    assert set(merged[0]["authors"]) == {"繪師A", "繪師B"}
    assert merged[0]["melon_circle_id"] == "9999"


def test_v442_offline_sweep_and_promote_commercial_api(tmp_path, monkeypatch):
    """v4.4.2：背景校正第 0 步離線清理 404 商業書系與 (作品数:N)，並支援一鍵改歸商業社永久記住。"""
    import app as app_mod
    from core.storage import LocalStorage

    monkeypatch.setattr("core.paths.get_app_root", lambda: tmp_path)
    monkeypatch.setattr("core.paths.get_config_path", lambda: tmp_path / "config.json")
    monkeypatch.setattr("core.paths.get_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr("core.paths.get_logs_dir", lambda: tmp_path / "logs")
    monkeypatch.setattr("core.config.get_config_path", lambda: tmp_path / "config.json")
    monkeypatch.setattr(app_mod, "get_app_root", lambda: tmp_path)
    monkeypatch.setattr(app_mod, "get_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr(app_mod, "get_logs_dir", lambda: tmp_path / "logs")

    (tmp_path / "data").mkdir(parents=True, exist_ok=True)
    (tmp_path / "config.json").write_text(
        json.dumps(
            {
                "gas_url": "https://script.google.com/macros/s/test/exec",
                "local_first": {"enabled": True, "debounce_sec": 30},
                "doujin_circles": [
                    {"circle_name": "GA文庫", "authors": ["輕小說作者"]},
                    {"circle_name": "メロンブックス (作品数:33229)", "authors": ["繪師M"]},
                    {"circle_name": "測試社團X", "authors": ["繪師X1"]},
                    {"circle_name": "測試社團X (作品数:42)", "authors": ["繪師X2"], "melon_circle_id": "777"},
                    {"circle_name": "NICHE_IMPRINT", "authors": ["商業漫作者"]},
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    storage = LocalStorage(tmp_path / "data" / "booktracker.db")
    flask_app = app_mod.create_app()
    client = flask_app.test_client()
    storage.set_kv(
        "sheet_state",
        {
            "version": app_mod.REQUIRED_GAS_VERSION,
            "revision": 5,
            "purchased": [
                {
                    "書名": "測試輕小說 (01)",
                    "集數": "1",
                    "版本": "同人誌",
                    "作者": "輕小說作者",
                    "出版社": "GA文庫",
                    "社團": "GA文庫",
                    "書店來源": "Melonbooks",
                    "連結": "",
                    "系統ID": "bt_ga_01",
                    "辨識鍵": "ga::1",
                },
                {
                    "書名": "測試同人本 (01)",
                    "集數": "1",
                    "版本": "同人誌",
                    "作者": "繪師X1",
                    "出版社": "測試社團X (作品数:42)",
                    "社團": "測試社團X (作品数:42)",
                    "書店來源": "Melonbooks",
                    "連結": "",
                    "系統ID": "bt_dj_01",
                    "辨識鍵": "dj::1",
                },
                {
                    "書名": "冷門商業書系漫 (01)",
                    "集數": "1",
                    "版本": "同人誌",
                    "作者": "商業漫作者",
                    "出版社": "NICHE_IMPRINT",
                    "社團": "NICHE_IMPRINT",
                    "書店來源": "Melonbooks",
                    "連結": "",
                    "系統ID": "bt_niche_01",
                    "辨識鍵": "niche::1",
                },
            ],
            "wishlist": [],
            "ebook_wishlist": [],
            "tracked": [],
        },
    )

    # 啟動背景校正（無連結時直接完成第 0 步離線大掃除；封鎖測試期外網請求）
    class _Dummy404:
        status_code = 404
        text = ""

    monkeypatch.setattr("requests.get", lambda *a, **kw: _Dummy404())
    r_sw = client.post("/api/doujin/start_local_audit")
    assert r_sw.status_code == 200
    sw_d = r_sw.get_json()
    assert sw_d["ok"] is True
    assert sw_d["sweep"]["fixed_commercial"] == 1
    assert sw_d["sweep"]["cleaned_suffix"] == 1
    assert sw_d["sweep"]["removed_circles"] == 2
    assert sw_d["sweep"]["merged_circles"] == 1
    client.post("/api/doujin/stop_local_audit")

    st1 = storage.get_kv("sheet_state", {})
    row_ga = next(r for r in st1["purchased"] if r["系統ID"] == "bt_ga_01")
    row_dj = next(r for r in st1["purchased"] if r["系統ID"] == "bt_dj_01")
    assert row_ga["社團"] == ""
    assert row_ga["出版社"] == "GA文庫"
    assert row_ga["版本"] == "普通版"
    assert row_dj["社團"] == "測試社團X"
    assert row_dj["出版社"] == "測試社團X"

    # 一鍵將冷門商業書系改歸商業出版社
    r_pr = client.post("/api/doujin/promote_commercial", json={"circle_name": "NICHE_IMPRINT"})
    assert r_pr.status_code == 200
    pr_d = r_pr.get_json()
    assert pr_d["ok"] is True
    assert pr_d["fixed_commercial"] == 1
    assert pr_d["removed_circles"] == 1

    st2 = storage.get_kv("sheet_state", {})
    row_n = next(r for r in st2["purchased"] if r["系統ID"] == "bt_niche_01")
    assert row_n["社團"] == ""
    assert row_n["版本"] == "普通版"
    cfg_now = json.loads((tmp_path / "config.json").read_text(encoding="utf-8"))
    assert "NICHE_IMPRINT" in cfg_now.get("commercial_imprint_overrides", [])
    assert all(c["circle_name"] != "NICHE_IMPRINT" for c in cfg_now.get("doujin_circles", []))


def test_v442_sync_engine_coalesces_14_batch_patches_into_safe_chunks(tmp_path):
    """v4.4.2：14 筆 batch_patch（共 129 本）自動折疊合併並依上限安全切塊，徹底杜絕 GAS 鎖死風暴。"""
    from core.storage import LocalStorage
    from core.sync_engine import LocalFirstSyncEngine

    storage = LocalStorage(tmp_path / "sync_coalesce.db")
    storage.set_kv("sheet_state", {"version": "4.4.2", "revision": 10, "purchased": [], "wishlist": [], "ebook_wishlist": []})

    sent_batches = []

    class FakeGas:
        def is_configured(self):
            return True

        def check_revision(self):
            return {"version": "4.4.2", "revision": 10}

        def get_changes_since(self, rev):
            return {"changes": []}

        def apply_sync_batch(self, ops, source="desktop"):
            sent_batches.append(ops)
            return {
                "applied": len(ops),
                "skipped_duplicates": 0,
                "revision": 10 + len(sent_batches),
                "results": [{"op_id": o.get("op_id"), "ok": True} for o in ops],
            }

        def get_state(self):
            return {"version": "4.4.2", "revision": 12, "purchased": [], "wishlist": [], "ebook_wishlist": []}

    engine = LocalFirstSyncEngine(
        storage=storage,
        gas_factory=lambda: FakeGas(),
        cfg_loader=lambda: {"local_first": {"enabled": True, "debounce_sec": 30}},
        expected_gas_version="4.4.2",
    )

    # 模擬 14 筆 batch_patch（共 129 本書）塞入 Outbox
    seq = 0
    for b_idx in range(14):
        cnt = 9 if b_idx in (0, 4, 10) else (2 if b_idx == 13 else 10)
        items = []
        for _ in range(cnt):
            seq += 1
            items.append({
                "sheet_type": "purchased",
                "record_id": f"bt_rec_{seq:03d}",
                "updates": {"author": f"作者{seq}"},
            })
        engine.enqueue({"op": "batch_patch", "sheet_type": "purchased", "items": items}, delay_override=30.0)

    assert len(engine.get_outbox()) == 14

    # 呼叫 flush_before_pull_or_heavy_op 應分 2 批安全沖刷完畢（第 1 批 ≤120 本，第 2 批剩餘 12 本）
    res = engine.flush_before_pull_or_heavy_op()
    assert res["ok"] is True
    assert res["pending_count"] == 0
    assert len(engine.get_outbox()) == 0
    assert len(sent_batches) == 2
    assert len(sent_batches[0]) == 1
    assert len(sent_batches[0][0]["items"]) <= 120
    assert len(sent_batches[0][0]["items"]) + len(sent_batches[1][0]["items"]) == 129

    # 同步驗證 gas/Code.gs 已經合併改走 batchUpdateBooks_ 並對齊 REQUIRED_GAS_VERSION
    gs_src = (ROOT / "gas" / "Code.gs").read_text(encoding="utf-8")
    assert f'const GAS_VERSION = "{app_mod.REQUIRED_GAS_VERSION}";' in gs_src
    assert "getProcessedOpIdSet_" in gs_src
    assert "batchUpdateBooks_(flatItems)" in gs_src


def test_v443_decoupled_app_and_required_gas_version_gate(tmp_path, monkeypatch):
    """v4.4.3：主程式 APP_VERSION 與所需最新雲端 REQUIRED_GAS_VERSION 解耦：主程式單獨進版不逼重貼 GAS，但舊版 GAS 仍嚴格鎖定。"""
    import app as app_mod_local

    # 模擬未來主程式升到 4.4.9 但 Code.gs 未更動（REQUIRED_GAS_VERSION 維持 4.4.3）
    monkeypatch.setattr(app_mod_local, "APP_VERSION", "4.4.9")
    monkeypatch.setattr(app_mod_local, "REQUIRED_GAS_VERSION", "4.4.3")
    monkeypatch.setattr("core.paths.get_app_root", lambda: tmp_path)
    monkeypatch.setattr("core.paths.get_config_path", lambda: tmp_path / "config.json")
    monkeypatch.setattr("core.paths.get_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr("core.paths.get_logs_dir", lambda: tmp_path / "logs")
    monkeypatch.setattr("core.config.get_config_path", lambda: tmp_path / "config.json")
    monkeypatch.setattr(app_mod_local, "get_app_root", lambda: tmp_path)
    monkeypatch.setattr(app_mod_local, "get_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr(app_mod_local, "get_logs_dir", lambda: tmp_path / "logs")

    (tmp_path / "data").mkdir(parents=True, exist_ok=True)
    (tmp_path / "config.json").write_text(
        json.dumps({"gas_url": "https://script.google.com/macros/s/test/exec"}, ensure_ascii=False),
        encoding="utf-8",
    )
    st = LocalStorage(tmp_path / "data" / "booktracker.db")
    st.set_kv("sheet_state", {"version": "4.4.3", "revision": 1, "purchased": [], "wishlist": [], "ebook_wishlist": []})

    flask_app = app_mod_local.create_app()
    client = flask_app.test_client()
    cfg_r = client.get("/api/config").get_json()
    assert cfg_r["app_version"] == "4.4.9"
    assert cfg_r["required_gas_version"] == "4.4.3"

    # 雲端 4.4.3 == REQUIRED_GAS_VERSION 4.4.3 → 放行解鎖（即使 APP_VERSION 是 4.4.9！）
    sync_r = client.get("/api/sync/status").get_json()
    assert sync_r["sync"]["gas_version_locked"] is False
    assert sync_r["sync"]["required_gas_version"] == "4.4.3"

    # 雲端若是舊版 4.4.2 != REQUIRED_GAS_VERSION 4.4.3 → 仍嚴格鎖定！
    st.set_kv("sheet_state", {"version": "4.4.2", "revision": 1, "purchased": [], "wishlist": [], "ebook_wishlist": []})
    flask_app2 = app_mod_local.create_app()
    client2 = flask_app2.test_client()
    sync_r2 = client2.get("/api/sync/status").get_json()
    assert sync_r2["sync"]["gas_version_locked"] is True
    assert sync_r2["sync"]["state"] == "upgrade_required"


def test_v443_melon_circle_profile_parser_and_furigana_strip():
    """v4.4.3：社團主頁解析器支援去假名讀音括號、Pixiv／X／官網與無 ペンネーム 時依作品卡片頻率選主力繪師。"""
    from core.doujin import parse_melon_circle_profile_html, strip_jp_furigana_paren

    assert strip_jp_furigana_paren("測試畫師 (テストガシ)") == "測試畫師"
    assert strip_jp_furigana_paren("ArtistRow (ロー)") == "ArtistRow"
    assert strip_jp_furigana_paren("畫師A\u3000子 (ガシエーコ)") == "畫師A 子"
    assert strip_jp_furigana_paren("畫師B (別名XYZ)") == "畫師B (別名XYZ)"

    html_with_pen = """
    <table>
      <tr><th>サークル名</th><td>範例社團 (ハンレイ)</td></tr>
      <tr><th>ペンネーム</th><td>測試畫師 (テストガシ)</td></tr>
      <tr><th>PixivID</th><td><a href="https://www.pixiv.net/users/12345">pixiv</a></td></tr>
      <tr><th>X(Twitter) URL</th><td>https://x.com/test_artist</td></tr>
      <tr><th>サークル ホームページ</th><td>https://example.invalid/circle</td></tr>
    </table>
    <a href="/search/search.php?text_type=author&name=客座1">客座1</a>
    """
    p1 = parse_melon_circle_profile_html(html_with_pen, circle_id="32937")
    assert p1["melon_circle_id"] == "32937"
    assert p1["authors"] == ["測試畫師"]
    assert p1["pixiv_url"] == "https://www.pixiv.net/users/12345"
    assert p1["twitter_url"] == "https://x.com/test_artist"
    assert p1["site_url"] == "https://example.invalid/circle"

    html_no_pen = """
    <table>
      <tr><th>サークル名</th><td>無筆名社團</td></tr>
      <tr><th>ペンネーム</th><td></td></tr>
    </table>
    <a href="/search/search.php?text_type=author&name=A">主力繪師</a>
    <a href="/search/search.php?text_type=author&name=A">主力繪師</a>
    <a href="/search/search.php?text_type=author&name=A">主力 繪師</a>
    <a href="/search/search.php?text_type=author&name=B">他</a>
    <a href="/search/search.php?text_type=author&name=C">單次客座</a>
    """
    p2 = parse_melon_circle_profile_html(html_no_pen, circle_id="110063")
    assert p2["authors"] == ["主力繪師"]


def test_v444_doujin_affix_hiding_wildcards_and_auto_detect():
    """v4.4.4：同人前後綴非破壞性隱藏（支援精準字串＋* 萬用字元）與高頻候選自動偵測。"""
    from core.doujin import detect_doujin_title_affix_candidates, strip_doujin_title_affixes

    disp, meta = strip_doujin_title_affixes(
        "【第6回秋葉原超同人祭+サイン本】星之畫集 2【C107】【特典付】",
        prefixes=["【*サイン*】"],
        suffixes=["【C*】", "【特典付】"],
    )
    assert disp == "星之畫集 2"
    assert meta["is_signed"] is True

    # 保護：絕不把整個書名刪成空白
    disp2, _ = strip_doujin_title_affixes("【サイン本】", prefixes=["【サイン本】"])
    assert disp2 == "【サイン本】"

    cands = detect_doujin_title_affix_candidates({
        "purchased": [
            {"書名": "【サイン本】作品A【C107】", "社團": "社團1"},
            {"書名": "【サイン本】作品B【C108】", "社團": "社團1"},
            {"書名": "【当選者用】作品C【コミティア156】", "社團": "社團2"},
            {"書名": "【当選者用】作品D【コミティア153】", "社團": "社團2"},
        ],
        "wishlist": [],
        "ebook_wishlist": [],
    })
    pref_tags = [x["tag"] for x in cands["prefixes"]]
    suff_tags = [x["tag"] for x in cands["suffixes"]]
    assert "【*サイン*】" in pref_tags
    assert "【サイン本】" in pref_tags
    assert "【C*】" in suff_tags
    assert "【コミティア*】" in suff_tags


def test_v444_melon_circle_works_parser_and_signed_book_cover_matching():
    """v4.4.4：解析哈密瓜社團作品清單 HTML 並將簽名本精準配對至一般版無遮罩封面。"""
    from core.doujin import match_clean_title_to_circle_works, parse_melon_circle_works_html

    circle_html = """
    <ul class="item-list">
      <li>
        <a href="/detail/detail.php?product_id=111111">
          <img data-src="https://melonbooks.akamaized.net/user_data/packages/resize_image.php?image=212001111111.jpg&amp;c=1&amp;width=320" />
          <p class="title">銀河畫集總集篇</p>
        </a>
      </li>
      <li>
        <a href="/detail/detail.php?product_id=222222">
          <img src="https://melonbooks.akamaized.net/user_data/packages/resize_image.php?image=212002222222.jpg" />
          <p class="title">完全無關之他作</p>
        </a>
      </li>
    </ul>
    """
    works = parse_melon_circle_works_html(circle_html)
    assert len(works) == 2
    assert "&c=1" not in works[0]["cover_url"]
    assert "212001111111.jpg" in works[0]["cover_url"]

    hit = match_clean_title_to_circle_works(
        "【サイン本】銀河畫集總集篇【C107】",
        works,
        prefixes=["【サイン本】"],
        suffixes=["【C*】"],
    )
    assert hit is not None
    assert hit["product_id"] == "111111"
    assert "212001111111.jpg" in hit["cover_url"]


def test_v444_mobile_gas_read_through_cache_and_cloud_cover_push_api(tmp_path, monkeypatch):
    """v4.4.4：驗證 /api/covers/push_to_cloud 彙整推送封面網址與 GAS 手機端自動快取＋自訂 MB 上限＋同步隱藏。"""
    import app as app_mod_local

    monkeypatch.setattr("core.paths.get_app_root", lambda: tmp_path)
    monkeypatch.setattr("core.paths.get_config_path", lambda: tmp_path / "config.json")
    monkeypatch.setattr("core.paths.get_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr("core.paths.get_logs_dir", lambda: tmp_path / "logs")
    monkeypatch.setattr("core.config.get_config_path", lambda: tmp_path / "config.json")
    monkeypatch.setattr(app_mod_local, "get_app_root", lambda: tmp_path)
    monkeypatch.setattr(app_mod_local, "get_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr(app_mod_local, "get_logs_dir", lambda: tmp_path / "logs")

    (tmp_path / "data").mkdir(parents=True, exist_ok=True)
    (tmp_path / "config.json").write_text(
        json.dumps({"gas_url": "https://script.google.com/macros/s/test/exec"}, ensure_ascii=False),
        encoding="utf-8",
    )
    st = LocalStorage(tmp_path / "data" / "booktracker.db")
    st.set_kv("sheet_state", {
        "version": app_mod_local.REQUIRED_GAS_VERSION,
        "revision": 2,
        "purchased": [
            {
                "書名": "測試電子書 (01)",
                "系統ID": "bt_bw_1",
                "辨識鍵": "bw::1",
                "ISBN": "",
                "連結": "https://www.bookwalker.com.tw/product/123456",
            },
            {
                "書名": "測試博客來實體書 (01)",
                "系統ID": "bt_bks_1",
                "辨識鍵": "bks::1",
                "ISBN": "9786260000001",
                "連結": "https://www.books.com.tw/products/0010750956",
            },
        ],
        "wishlist": [],
        "ebook_wishlist": [],
    })

    pushed_payloads = []

    class FakeGas:
        def is_configured(self):
            return True

        def update_cover_urls(self, items):
            pushed_payloads.extend(items)
            return {"updated": len(items)}

    monkeypatch.setattr(app_mod_local, "GasClient", lambda *a, **k: FakeGas())
    flask_app = app_mod_local.create_app()
    client = flask_app.test_client()
    r = client.post("/api/covers/push_to_cloud", json={})
    assert r.status_code == 200
    d = r.get_json()
    assert d["ok"] is True
    assert d["updated"] == 2
    urls_pushed = {x["record_id"]: x["cover_url"] for x in pushed_payloads}
    assert urls_pushed["bt_bw_1"] == "https://taiwan-image.bookwalker.com.tw/product/123456/123456_1.jpg"
    assert urls_pushed["bt_bks_1"] == "https://www.books.com.tw/img/001/075/09/0010750956.jpg"

    gs_src = (ROOT / "gas" / "Code.gs").read_text(encoding="utf-8")
    for marker in ("formatMobileDisplayTitle", "_proxyFetchAndCache", "m-cov-maxmb", "doujin_affix_rules", "AUTH_ADULT=1"):
        assert marker in gs_src


def test_v445_decoupled_version_covers_only_mode_and_collapsible_ui(tmp_path, monkeypatch):
    """v4.4.5：驗證主程式進版 4.4.5 免動 GAS 4.4.4、covers_only 獨立反查簽名書封面、擴充套件交棒與全站長清單收合＋自動儲存防洗白。"""
    import app as app_mod_local
    import time as _time

    assert app_mod_local.APP_VERSION == "5.1.22"
    assert app_mod_local.REQUIRED_GAS_VERSION == "5.0.21"
    gs_src = (ROOT / "gas" / "Code.gs").read_text(encoding="utf-8")
    assert 'const GAS_VERSION = "5.0.21";' in gs_src

    monkeypatch.setattr("core.paths.get_app_root", lambda: tmp_path)
    monkeypatch.setattr("core.paths.get_config_path", lambda: tmp_path / "config.json")
    monkeypatch.setattr("core.paths.get_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr("core.paths.get_logs_dir", lambda: tmp_path / "logs")
    monkeypatch.setattr("core.config.get_config_path", lambda: tmp_path / "config.json")
    monkeypatch.setattr(app_mod_local, "get_app_root", lambda: tmp_path)
    monkeypatch.setattr(app_mod_local, "get_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr(app_mod_local, "get_logs_dir", lambda: tmp_path / "logs")

    (tmp_path / "data").mkdir(parents=True, exist_ok=True)
    (tmp_path / "config.json").write_text(
        json.dumps(
            {
                "gas_url": "https://script.google.com/macros/s/test/exec",
                "doujin_settings": {
                    "hide_title_affixes_enabled": True,
                    "hidden_title_prefixes": ["【サイン本】"],
                    "hidden_title_suffixes": ["【C*】"],
                },
                "doujin_circles": [
                    {"circle_name": "星光社團", "authors": ["星光繪師"], "melon_circle_id": "9988"},
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    st = LocalStorage(tmp_path / "data" / "booktracker.db")
    assert st.get_kv("sheet_state") is None or True
    st.set_kv("sheet_state", {
        "version": "5.0.21",
        "revision": 3,
        "purchased": [
            {
                "書名": "【サイン本】星河畫集總集篇【C107】",
                "社團": "星光社團",
                "版本": "同人誌",
                "系統ID": "bt_sign_1",
                "辨識鍵": "sign::1",
                "ISBN": "",
                "連結": "https://www.melonbooks.co.jp/detail/detail.php?product_id=999999",
            },
        ],
        "wishlist": [],
        "ebook_wishlist": [],
    })
    # 預先放進本機 works_cache 讓階段 3 第 1 層即可離線命中一般版封面
    st.set_kv("doujin_works_cache", {
        "melonbooks:123456": {
            "store": "melonbooks",
            "product_id": "123456",
            "circle_name": "星光社團",
            "title": "星河畫集總集篇",
            "cover_url": "https://melonbooks.akamaized.net/user_data/packages/resize_image.php?image=21200123456.jpg",
        }
    })

    saved_calls = []
    monkeypatch.setattr(
        app_mod_local,
        "save_cover_from_url_or_page",
        lambda url, ckey, overwrite=True: (saved_calls.append((url, ckey)) or (f"/api/covers/{ckey}.webp", url)),
    )
    flask_app = app_mod_local.create_app()
    client = flask_app.test_client()
    r = client.post("/api/doujin/start_local_audit", json={"mode": "covers_only"})
    assert r.status_code == 200
    d = r.get_json()
    assert d["ok"] is True
    assert d["started"] is True
    assert d["mode"] == "covers_only"
    # 等背景執行緒迅速完成（純本機快取命中，無外網請求）
    for _ in range(30):
        st_res = client.get("/api/doujin/local_audit_status").get_json()
        if not st_res["audit"].get("running"):
            break
        _time.sleep(0.05)
    assert len(saved_calls) == 1
    assert "21200123456.jpg" in saved_calls[0][0]

    html_src = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    for marker in (
        "renderCollapsibleChipList",
        "toggleChipListExpand",
        "_applyAndScheduleAffixSave",
        "state._djAffixDirty",
        "toggleDoujinAffixEnabled",
        "startDoujinMissingCoversRecovery",
        "btn-dj-covers-only",
        "btn-shelf-dj-covers-only",
    ):
        assert marker in html_src

    ext_bg = (ROOT / "browser_extension" / "background.js").read_text(encoding="utf-8")
    assert 'mode: "post_audit"' in ext_bg


def test_v446_extension_deploy_guardrails_and_version_alerts(tmp_path, monkeypatch):
    """v4.4.6：驗證瀏覽器套件路徑防呆攔截、一鍵複製覆蓋更新與三方版本防呆提醒（copy / reload / ok）。"""
    import shutil as _shutil
    import app as app_mod_local

    # 準備隔離環境並複製專案 browser_extension 作為隨附來源
    (tmp_path / "data").mkdir(parents=True, exist_ok=True)
    (tmp_path / "logs").mkdir(parents=True, exist_ok=True)
    _shutil.copytree(ROOT / "browser_extension", tmp_path / "browser_extension")
    (tmp_path / "config.json").write_text("{}", encoding="utf-8")

    monkeypatch.setattr("core.paths.get_app_root", lambda: tmp_path)
    monkeypatch.setattr("core.paths.get_bundle_root", lambda: tmp_path)
    monkeypatch.setattr("core.paths.get_config_path", lambda: tmp_path / "config.json")
    monkeypatch.setattr("core.paths.get_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr("core.paths.get_logs_dir", lambda: tmp_path / "logs")
    monkeypatch.setattr("core.config.get_config_path", lambda: tmp_path / "config.json")
    monkeypatch.setattr(app_mod_local, "get_app_root", lambda: tmp_path)
    monkeypatch.setattr(app_mod_local, "get_bundle_root", lambda: tmp_path)
    monkeypatch.setattr(app_mod_local, "get_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr(app_mod_local, "get_logs_dir", lambda: tmp_path / "logs")

    flask_app = app_mod_local.create_app()
    client = flask_app.test_client()

    # 1. 安全防呆：拒絕覆蓋內含其他個人檔案的非空資料夾
    unsafe_dir = tmp_path / "my_personal_docs"
    unsafe_dir.mkdir()
    (unsafe_dir / "notes.txt").write_text("important", encoding="utf-8")
    r_bad = client.post("/api/extension/deploy", json={"target_dir": str(unsafe_dir)})
    assert r_bad.status_code == 400
    assert "安全防呆攔截" in r_bad.get_json()["error"]
    assert not (unsafe_dir / "manifest.json").exists()

    # 2. 既有舊版 BookTracker 套件資料夾 → 狀態應亮 alert_level='copy'
    custom_ext = tmp_path / "chrome_ext_copy"
    custom_ext.mkdir()
    (custom_ext / "manifest.json").write_text(
        json.dumps({"manifest_version": 3, "name": "BookTracker 追書伴侶", "version": "4.4.3"}),
        encoding="utf-8",
    )
    (tmp_path / "config.json").write_text(json.dumps({"extension_install_dir": str(custom_ext)}), encoding="utf-8")
    st1 = client.get("/api/extension/status").get_json()
    assert st1["needs_copy_update"] is True
    assert st1["alert_level"] == "copy"
    assert st1["target_manifest_version"] == "4.4.3"

    # 3. 一鍵複製覆蓋更新 → 成功覆蓋全部檔案為 4.4.7，但尚未收到瀏覽器報到前必須呈現 unverified（不可誤報綠燈 ok！）
    r_ok = client.post("/api/extension/deploy", json={"target_dir": str(custom_ext)})
    assert r_ok.status_code == 200
    d_ok = r_ok.get_json()
    assert d_ok["ok"] is True and d_ok["copied"] >= 6
    assert d_ok["status"]["needs_copy_update"] is False
    assert d_ok["status"]["target_manifest_version"] == "5.0.7"
    assert d_ok["status"]["browser_verified"] is False
    assert d_ok["status"]["alert_level"] == "unverified"
    assert (custom_ext / "background.js").exists()

    # 4a. 模擬舊版套件（≤ v4.4.5，無 X-BookTracker-Ext-Version 標頭）連線 → 立刻揪出 legacy 舊版亮 alert_level='reload'
    client.get("/api/doujin/ping", headers={"Origin": "chrome-extension://testoldext"})
    st_leg = client.get("/api/extension/status").get_json()
    assert st_leg["is_legacy_running"] is True
    assert st_leg["needs_browser_reload"] is True
    assert st_leg["alert_level"] == "reload"

    # 4b. 模擬瀏覽器仍執行舊版 4.4.7 → 亮 alert_level='reload'
    client.get("/api/doujin/ping", headers={"X-BookTracker-Ext-Version": "4.4.7"})
    st2 = client.get("/api/extension/status").get_json()
    assert st2["is_legacy_running"] is False
    assert st2["needs_browser_reload"] is True
    assert st2["alert_level"] == "reload"
    assert st2["running_version"] == "4.4.7"

    # 5. 模擬瀏覽器按 ↻ 重載後 onInstalled 自動報到 4.15.1 → 全面綠燈 alert_level='ok'
    client.get("/api/doujin/ping", headers={"X-BookTracker-Ext-Version": "5.0.7"})
    st3 = client.get("/api/extension/status").get_json()
    assert st3["browser_verified"] is True
    assert st3["needs_browser_reload"] is False
    assert st3["alert_level"] == "ok"

    # 5b. v5.1.9 回歸：若未設定外部資料夾且瀏覽器報到舊版，deploy 必須明確回報 needs_dir_config=True（不再假報覆蓋成功）
    client.get("/api/doujin/ping", headers={"X-BookTracker-Ext-Version": "5.0.6"})
    r_empty = client.post("/api/extension/deploy", json={"target_dir": ""})
    assert r_empty.status_code == 200
    d_empty = r_empty.get_json()
    assert d_empty["copied"] == 0 and d_empty["needs_dir_config"] is True and "尚未指定外部套件資料夾" in d_empty["message"]

    # 6. 靜態確認前端與擴充套件自動報到標記皆就位
    html_src = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    for m in ("ext-update-banner", "cfg-ext-install-dir", "deployExtensionNow", "browseExtensionInstallDir", "loadExtensionStatus", "is_legacy_running"):
        assert m in html_src
    ext_bg_src = (ROOT / "browser_extension" / "background.js").read_text(encoding="utf-8")
    assert "X-BookTracker-Ext-Version" in ext_bg_src
    assert "onStartup" in ext_bg_src
    assert 'callLocalApi("/api/doujin/ping", "GET")' in ext_bg_src


def test_v450_commercial_theme_calendar_mobile_parity_and_signed_badge():
    """v4.5.0：驗證商業級深淺雙主題、大字日曆磚、眉標列、書架右下角簽名徽章、全站流程簡化與手機端 24 欄／書櫃／雙幣修復。"""
    html_src = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    for marker in (
        'id="btn-theme-toggle"',
        "toggleThemeMode",
        'html[data-theme="light"]',
        "book-eyebrow",
        "shelf-cov-signed",
        "shelf-cov-br",
        'id="reports-details"',
        'id="reports-summary"',
        "quick-jump-bar",
        "scheduleTrackedToggleSave",
        'id="dj-add-circle-details"',
        "updatePurchasedSelCount",
    ):
        assert marker in html_src, f"web/index.html 缺少 v4.5.0 標記：{marker}"
    # 確認已移除重複的條碼區同步鈕
    assert 'id="btn-barcode-sync-sheet"' not in html_src

    gas_src = (ROOT / "gas" / "Code.gs").read_text(encoding="utf-8")
    for marker in (
        'const GAS_VERSION = "5.0.21";',
        "function mobileDeleteBook(",
        "series_statuses: seriesStatuses",
        "toggleMobileDarkLight",
        "mshelf-cabinet",
        "openMobileShelfStyleSheet",
        "bk-signed-pill",
        "bk-gap-pill",
        "bk-done-pill",
        "openMobileCalDaySheet",
        "fmtDualCurrencyMob",
        "deleteBookFromModal",
        "儲存變更至雲端 29 欄",
    ):
        assert marker in gas_src, f"gas/Code.gs 缺少 v4.5.0 標記：{marker}"
    # 確認 mobileQuickAddBook 寫入完整 26 欄（含 seriesName、signedBook 與 completedBook）
    assert 'mediaType, "", "", "", "", "", circle, cleanIsbn, t, recId, seriesName, signedBook, completedBook' in gas_src


def test_v451_custom_cover_protection_and_fast_commercial_backfill(tmp_path, monkeypatch):
    """v4.5.1（方案 A）：驗證商業高速並發補圖排除同人本、100% 鎖定手動上傳封面（含校正與訂單匯入）、以及 /api/drip/stop。"""
    import app as app_mod_local
    from core.cover_vault import cover_key_for_book

    (tmp_path / "data").mkdir(parents=True, exist_ok=True)
    (tmp_path / "logs").mkdir(parents=True, exist_ok=True)
    (tmp_path / "config.json").write_text("{}", encoding="utf-8")

    monkeypatch.setattr("core.paths.get_app_root", lambda: tmp_path)
    monkeypatch.setattr("core.paths.get_config_path", lambda: tmp_path / "config.json")
    monkeypatch.setattr("core.paths.get_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr("core.paths.get_logs_dir", lambda: tmp_path / "logs")
    monkeypatch.setattr("core.config.get_config_path", lambda: tmp_path / "config.json")
    monkeypatch.setattr("core.cover_vault.get_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr(app_mod_local, "get_app_root", lambda: tmp_path)
    monkeypatch.setattr(app_mod_local, "get_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr(app_mod_local, "get_logs_dir", lambda: tmp_path / "logs")

    st = LocalStorage(tmp_path / "data" / "booktracker.db")
    manual_ckey = cover_key_for_book(isbn="9786261000001", book_key="manual::1", title="手動封面書 (01)", record_id="bt_m1")
    comm_ckey = cover_key_for_book(isbn="9786261000002", book_key="comm::2", title="一般商業書 (02)", record_id="bt_c2")
    dj_ckey = cover_key_for_book(isbn="", book_key="dj::3", title="測試同人本", record_id="bt_d3")
    st.set_kv("custom_cover_keys", [manual_ckey])
    st.set_kv("sheet_state", {
        "version": "5.0.8",
        "revision": 10,
        "purchased": [
            {
                "書名": "手動封面書 (01)", "出版社": "東立", "作者": "作者A", "出版日": "2026-01-01",
                "ISBN": "9786261000001", "辨識鍵": "manual::1", "系統ID": "bt_m1",
                "連結": "https://www.books.com.tw/products/0010000001",
            },
            {
                "書名": "一般商業書 (02)", "出版社": "台灣角川", "作者": "作者B", "出版日": "2026-01-02",
                "ISBN": "9786261000002", "辨識鍵": "comm::2", "系統ID": "bt_c2",
                "連結": "https://www.books.com.tw/products/0010000002",
            },
            {
                "書名": "測試同人本", "社團": "星光社團", "版本": "同人誌", "書店來源": "哈密瓜書店",
                "ISBN": "", "辨識鍵": "dj::3", "系統ID": "bt_d3",
                "連結": "https://www.melonbooks.co.jp/detail/detail.php?product_id=12345",
            },
        ],
        "wishlist": [],
        "ebook_wishlist": [],
    })

    extracted_urls = []
    saved_covers = []
    monkeypatch.setattr(app_mod_local, "load_external_scrapers", lambda *a, **kw: [])
    monkeypatch.setattr(app_mod_local, "extract_cover_url_from_page", lambda u, timeout=8: (extracted_urls.append(u) or "https://img.example/fast.jpg"))
    monkeypatch.setattr(app_mod_local, "save_cover_from_url", lambda url, ckey, overwrite=False: (saved_covers.append((url, ckey, overwrite)) or f"/api/covers/{ckey}.webp"))
    monkeypatch.setattr(app_mod_local, "save_cover_from_url_detailed", lambda url, ckey, overwrite=False: (saved_covers.append((url, ckey, overwrite)) or (f"/api/covers/{ckey}.webp", "ok")))
    monkeypatch.setattr(app_mod_local, "resolve_missing_covers", lambda *a, **kw: None)

    flask_app = app_mod_local.create_app()
    res = flask_app.run_daily_drip_backfill(force=True, unlimited=True, mode="fast_covers", ignore_cooldown=True)
    assert res["ok"] is True
    # 必須排除同人本（skipped_doujin == 1）且略過手動鎖定封面（skipped_custom == 1），只處理「一般商業書 (02)」！
    assert res["skipped_doujin"] == 1
    assert res["skipped_custom"] == 1
    assert res["processed"] == 1
    assert res["covers_saved"] == 1
    assert len(saved_covers) == 1
    assert saved_covers[0][1] == comm_ckey
    assert saved_covers[0][2] is False
    # 確認快車道直接透過連結抓封面，完全沒碰同人本與手動封面書
    assert extracted_urls == ["https://www.books.com.tw/products/0010000002"]

    # 驗證 /api/doujin/apply_store_audit 亦絕對不覆蓋手動鎖定封面（custom_cover_keys）
    audit_overwrite_calls = []
    monkeypatch.setattr(
        app_mod_local,
        "save_cover_from_url_or_page",
        lambda url, ckey, overwrite=True: (audit_overwrite_calls.append((url, ckey)) or (f"/api/covers/{ckey}.webp", url)),
    )
    client = flask_app.test_client()
    r_aud = client.post("/api/doujin/apply_store_audit", json={
        "items": [{
            "sheet_type": "purchased",
            "record_id": "bt_m1",
            "book_key": "manual::1",
            "orig_title": "手動封面書 (01)",
            "orig_isbn": "9786261000001",
            "cover_url": "https://melonbooks.akamaized.net/user_data/packages/resize_image.php?image=999.jpg",
        }]
    })
    assert r_aud.status_code == 200
    assert audit_overwrite_calls == [], "背景校正不得覆蓋手動鎖定封面！"

    # 驗證 /api/drip/stop 端點與前端 UI 標記存在
    r_stop = client.post("/api/drip/stop")
    assert r_stop.status_code == 200 and r_stop.get_json()["ok"] is True
    html_src = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    for m in ("triggerFastCommercialCoversNow", "stopDripBackfillNow", "btn-shelf-drip-stop", "shelf-drip-fill"):
        assert m in html_src


def test_v460_four_commercial_themes_and_layout_system():
    """v4.6.0 / v5.1.17：驗證電腦端（web/css/themes.css 唯一配色檔）與手機端完整實裝 4 大商業視覺主題 × 深淺雙色 × 側欄／網格自由混搭。"""
    html_src = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    themes_css = (ROOT / "web" / "css" / "themes.css").read_text(encoding="utf-8")
    for marker in (
        'html[data-style="eslite"]',
        'html[data-style="eslite"][data-theme="light"]',
        'html[data-style="linear"]',
        'html[data-style="linear"][data-theme="light"]',
        'html[data-style="bookwalker"]',
        'html[data-style="bookwalker"][data-theme="light"]',
        'html[data-style="gallery"]',
        'html[data-style="gallery"][data-theme="light"]',
    ):
        assert marker in themes_css, f"web/css/themes.css 缺少主題標記：{marker}"
    for marker in (
        '/static/css/themes.css?v=',
        'html[data-layout="sidebar"]',
        'html[data-nb-view="grid"]',
        'id="sel-theme-style"',
        'id="btn-layout-toggle"',
        'id="btn-nb-view-list"',
        'id="btn-nb-view-grid"',
        'id="cfg-sec-appearance"',
        'data-style-card="eslite"',
        'data-style-card="linear"',
        'data-style-card="bookwalker"',
        'data-style-card="gallery"',
        "BT_STYLE_PRESETS",
        "window.setThemeStyle",
        "window.setLayoutMode",
        "window.setNbViewMode",
    ):
        assert marker in html_src, f"web/index.html 缺少 v4.6.0 主題標記：{marker}"

    gas_src = (ROOT / "gas" / "Code.gs").read_text(encoding="utf-8")
    for marker in (
        'const GAS_VERSION = "5.0.21";',
        "html[data-style='eslite']",
        "html[data-style='linear']",
        "html[data-style='bookwalker']",
        "html[data-style='gallery']",
        "id='m-style-sel'",
        "function setMobileThemeStyle(",
        "bt_mobile_style",
        ".bk-cov::after",
    ):
        assert marker in gas_src, f"gas/Code.gs 缺少 v4.6.0 手機主題標記：{marker}"


def test_v470_unified_category_sync_and_multi_field_batch_edit(tmp_path, monkeypatch):
    """v4.7.0：驗證全入口同步書籍分類標籤（[分類:輕小說/漫畫/同人本]＋系列預設分類記憶）與多欄位批次修改屬性 API／UI／手機同步。"""
    import app as app_mod_local
    from core.normalizer import parse_book_note_tags, update_book_note_tags

    # 1. 驗證備註標籤雙向讀寫 [分類:...] 同時完整保留既有 [電子書]／[借出:...]／自訂備註
    n1 = update_book_note_tags("特裝預購 [電子書] [借出:好友|2026-12-01]", book_category="novel")
    assert "[分類:輕小說]" in n1 and "[電子書]" in n1 and "[借出:好友|2026-12-01]" in n1
    p1 = parse_book_note_tags(n1)
    assert p1["book_category"] == "novel" and p1["is_ebook"] is True and p1["clean_note"] == "特裝預購"
    n2 = update_book_note_tags(n1, book_category="doujin")
    assert "[分類:同人本]" in n2 and "[分類:輕小說]" not in n2
    n3 = update_book_note_tags(n2, book_category="")
    assert "[分類:" not in n3 and "特裝預購" in n3

    # 2. 驗證 /api/sheet/batch_update_books 一次批次更改分類＋系列記憶＋多屬性（載體／閱讀／評分／書櫃／書況／出版社／作者／系列名／版本）並留還原點
    (tmp_path / "data").mkdir(parents=True, exist_ok=True)
    (tmp_path / "logs").mkdir(parents=True, exist_ok=True)
    (tmp_path / "config.json").write_text("{}", encoding="utf-8")

    monkeypatch.setattr("core.paths.get_app_root", lambda: tmp_path)
    monkeypatch.setattr("core.paths.get_config_path", lambda: tmp_path / "config.json")
    monkeypatch.setattr("core.paths.get_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr("core.paths.get_logs_dir", lambda: tmp_path / "logs")
    monkeypatch.setattr("core.config.get_config_path", lambda: tmp_path / "config.json")
    monkeypatch.setattr(app_mod_local, "get_app_root", lambda: tmp_path)
    monkeypatch.setattr(app_mod_local, "get_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr(app_mod_local, "get_logs_dir", lambda: tmp_path / "logs")

    st = LocalStorage(tmp_path / "data" / "booktracker.db")
    st.set_kv("sheet_state", {
        "version": "5.0.8",
        "revision": 20,
        "purchased": [
            {
                "書名": "異界旅人編年史 (01)", "系列名": "異界旅人編年史", "出版社": "東立",
                "作者": "舊作者", "版本": "普通版", "備註": "初版", "載體類型": "實體書",
                "閱讀進度": "未看", "個人評分": "", "書櫃位置": "", "書況": "", "社團": "",
                "ISBN": "9786269000001", "辨識鍵": "k1", "系統ID": "bt_b1",
            },
            {
                "書名": "異界旅人編年史 (02)", "系列名": "異界旅人編年史", "出版社": "東立",
                "作者": "舊作者", "版本": "普通版", "備註": "", "載體類型": "實體書",
                "閱讀進度": "未看", "個人評分": "", "書櫃位置": "", "書況": "", "社團": "",
                "ISBN": "9786269000002", "辨識鍵": "k2", "系統ID": "bt_b2",
            },
        ],
        "wishlist": [
            {
                "書名": "異界旅人編年史 (03)", "系列名": "異界旅人編年史", "出版社": "東立",
                "作者": "", "版本": "普通版", "備註": "", "載體類型": "實體書",
                "ISBN": "9786269000003", "辨識鍵": "k3", "系統ID": "bt_w3",
            },
        ],
        "ebook_wishlist": [],
    })

    flask_app = app_mod_local.create_app()
    client = flask_app.test_client()

    resp = client.post("/api/sheet/batch_update_books", json={
        "sheet_type": "purchased",
        "local_first": True,
        "book_category": "novel",
        "apply_series_category": True,
        "media_type": "實體+電子",
        "read_status": "read",
        "rating": 5,
        "location": "A櫃-2層",
        "condition": "全新未拆",
        "publisher": "台灣角川",
        "author": "白川悠",
        "series_name": "異界旅人編年史",
        "edition": "首刷限定版",
        "items": [
            {"record_id": "bt_b1", "book_key": "k1", "orig_title": "異界旅人編年史 (01)"},
            {"record_id": "bt_b2", "book_key": "k2", "orig_title": "異界旅人編年史 (02)"},
        ],
    })
    assert resp.status_code == 200
    j = resp.get_json()
    assert j["ok"] is True and j["updated"] == 2
    assert j["book_category_overrides"]["bt_b1"] == "novel"
    assert j["series_category_overrides"]["異界旅人編年史"] == "novel"

    after = st.get_kv("sheet_state")["purchased"]
    for row in after:
        assert "[分類:輕小說]" in row["備註"]
        assert row["載體類型"] == "實體+電子"
        assert row["閱讀進度"] == "已讀"
        assert str(row["個人評分"]) == "5"
        assert row["書櫃位置"] == "A櫃-2層"
        assert row["書況"] == "全新未拆"
        assert row["出版社"] == "台灣角川"
        assert row["作者"] == "白川悠"
        assert row["版本"] == "首刷限定版"
    assert "初版" in after[0]["備註"]

    # 待購買清單亦支援批次改分類與出版社／作者
    resp_wl = client.post("/api/sheet/batch_update_books", json={
        "sheet_type": "physical",
        "local_first": True,
        "book_category": "novel",
        "publisher": "台灣角川",
        "author": "白川悠",
        "items": [{"record_id": "bt_w3", "book_key": "k3", "orig_title": "異界旅人編年史 (03)"}],
    })
    assert resp_wl.status_code == 200 and resp_wl.get_json()["ok"] is True
    wl_row = st.get_kv("sheet_state")["wishlist"][0]
    assert "[分類:輕小說]" in wl_row["備註"] and wl_row["出版社"] == "台灣角川" and wl_row["作者"] == "白川悠"

    # 3. 驗證前端四大入口與手機端同步標記齊全
    html_src = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    for marker in (
        'id="batch-edit-modal"',
        'id="shelf-batch-bar"',
        'id="btn-shelf-select-mode"',
        'id="btn-pur-batch-edit"',
        'id="btn-wl-batch-edit"',
        'id="ssm-batch-bar"',
        "openUnifiedBatchEditModal",
        "submitUnifiedBatchEdit",
        "toggleShelfSelectMode",
        "quickSeriesDrawerCategory",
        "pur-cat-pill",
        "series_category_overrides",
    ):
        assert marker in html_src, f"web/index.html 缺少 v4.7.0 標記：{marker}"

    gas_src = (ROOT / "gas" / "Code.gs").read_text(encoding="utf-8")
    for marker in (
        'const GAS_VERSION = "5.0.21";',
        "book_category_overrides: bookCatOverrides",
        "series_category_overrides: seriesCatOverrides",
        "parseMobileNoteCat",
        "applyMobileNoteCat",
        "id='ed-cat'",
    ):
        assert marker in gas_src, f"gas/Code.gs 缺少 v4.7.0 手機同步標記：{marker}"


def test_v480_tw_bookstores_extension_and_version_decoupling(tmp_path, monkeypatch):
    """v4.8.0：驗證插件版本獨立解綁（popup.js 不再比對 app_version）、博客來新書攝取、三大書店商品頁查重與一鍵入庫。"""
    import app as app_mod_local
    from scrapers.books import parse_local_html as parse_books_html

    (tmp_path / "data").mkdir(parents=True, exist_ok=True)
    (tmp_path / "logs").mkdir(parents=True, exist_ok=True)
    (tmp_path / "config.json").write_text("{}", encoding="utf-8")

    monkeypatch.setattr("core.paths.get_app_root", lambda: tmp_path)
    monkeypatch.setattr("core.paths.get_config_path", lambda: tmp_path / "config.json")
    monkeypatch.setattr("core.paths.get_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr("core.paths.get_logs_dir", lambda: tmp_path / "logs")
    monkeypatch.setattr("core.config.get_config_path", lambda: tmp_path / "config.json")
    monkeypatch.setattr("core.cover_vault.get_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr(app_mod_local, "get_app_root", lambda: tmp_path)
    monkeypatch.setattr(app_mod_local, "get_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr(app_mod_local, "get_logs_dir", lambda: tmp_path / "logs")

    st = LocalStorage(tmp_path / "data" / "booktracker.db")
    st.set_kv("sheet_state", {
        "version": "5.0.8",
        "revision": 30,
        "purchased": [
            {
                "書名": "蒼藍之翼編年史 (01)", "系列名": "蒼藍之翼編年史", "集數": "1", "版本": "普通版",
                "出版社": "東立", "載體類型": "實體書", "書櫃位置": "A櫃-2層", "購買日期": "2026-11-01",
                "ISBN": "9786261111111", "辨識鍵": "bluewing::1", "系統ID": "bt_bw1",
            },
        ],
        "wishlist": [
            {
                "書名": "蒼藍之翼編年史 (02)", "系列名": "蒼藍之翼編年史", "集數": "2", "版本": "首刷限定版",
                "出版社": "東立", "載體類型": "實體書",
                "ISBN": "9786261111112", "辨識鍵": "bluewing::2", "系統ID": "bt_bw2",
            },
        ],
        "ebook_wishlist": [],
    })

    flask_app = app_mod_local.create_app()
    client = flask_app.test_client()

    # 1. /api/doujin/ping 明確回傳獨立 required_extension_version，且 popup.js 不再比對 app_version
    rp = client.get("/api/doujin/ping", headers={"X-BookTracker-Ext-Version": "5.0.7"}).get_json()
    assert rp["ok"] is True and rp["required_extension_version"] == "5.0.7"
    popup_js = (ROOT / "browser_extension" / "popup.js").read_text(encoding="utf-8")
    assert "required_extension_version" in popup_js
    assert "extVer === r.app_version" not in popup_js

    # 2. /api/books/ext_match 精準比對已購（含書櫃位置）、待購、與未收錄（附同系列已收範圍）
    m_pur = client.post("/api/books/ext_match", json={"title": "蒼藍之翼編年史 (01)", "isbn": "9786261111111", "store": "博客來"}).get_json()
    assert m_pur["ok"] is True and m_pur["status"] == "purchased"
    assert m_pur["matched_purchased"][0]["location"] == "A櫃-2層"
    assert m_pur["series_summary"]["owned_count"] == 1

    m_wl = client.post("/api/books/ext_match", json={"title": "蒼藍之翼編年史 (02)", "isbn": "9786261111112", "store": "誠品線上"}).get_json()
    assert m_wl["ok"] is True and m_wl["status"] == "wishlist"

    m_new = client.post("/api/books/ext_match", json={"title": "蒼藍之翼編年史 (03)", "isbn": "9786261111113", "store": "金石堂"}).get_json()
    assert m_new["ok"] is True and m_new["status"] == "none"
    assert m_new["series_summary"]["owned_count"] == 1 and "第 1 集" in m_new["series_summary"]["vol_range"]

    # 3. /api/books/ext_quick_add 一鍵入庫至待購買（依出版社自動分流）與已購買
    qa_wl = client.post("/api/books/ext_quick_add", json={
        "destination": "wishlist_auto",
        "local_first": True,
        "store": "誠品線上",
        "title": "蒼藍之翼編年史 (03)",
        "publisher": "東立",
        "author": "霧島蓮",
        "isbn": "9786261111113",
        "list_price": 150,
        "sale_price": 135,
        "category": "漫畫",
    }).get_json()
    assert qa_wl["ok"] is True and qa_wl["target_sheet"] == "physical"
    assert len(st.get_kv("sheet_state")["wishlist"]) == 2

    # 4. /api/books/ingest_store_newbooks 接收博客來新書清單並併入 latest_fetch
    ing = client.post("/api/books/ingest_store_newbooks", json={
        "store": "博客來",
        "store_id": "books",
        "items": [
            {
                "title": "星穹旅人的魔導書 (08)",
                "author": "白川悠",
                "publisher": "台灣角川",
                "publish_date": "2026-12-28",
                "list_price": 260,
                "sale_price": 234,
                "url": "https://www.books.com.tw/products/0019999999",
                "category": "輕小說",
            }
        ],
    }).get_json()
    assert ing["ok"] is True and ing["received"] == 1 and ing["total_books"] >= 1
    lf = st.get_kv("latest_fetch") or {}
    assert any(b.get("title") == "星穹旅人的魔導書 (08)" for b in (lf.get("books") or []))

    # 5. 驗證 scrapers/books.py 對齊 2026-12 實測博客來 li.info DOM 結構
    sample_html = '''
      <div class="item">
        <a href="https://www.books.com.tw/products/0018888888?loc=P_0005_001" class="special_border_a">
          <img class="cover" data-original="https://im2.book.com.tw/image/getImage?i=https://www.books.com.tw/img/001/888/88/0018888888.jpg&w=170&h=170" />
        </a>
        <div class="msg">
          <h4><a href="https://www.books.com.tw/products/0018888888?loc=P_0005_001">異界測試誌 (05)</a></h4>
          <ul class="list clearfix">
            <li class="info"><a href="//search.books.com.tw/adv_author/1/">森野楓</a><span>，<a href="https://www.books.com.tw/web/sys_puballb/books/?pubid=kdw">台灣角川</a>，出版日期：2026-12-26</span></li>
          </ul>
        </div>
        <div class="price_box"><ul class="price"><li class="set2">優惠價：<strong>9</strong>折 <strong>216</strong>元</li></ul></div>
      </div>
    '''
    parsed = parse_books_html(sample_html, category_label="輕小說")
    assert len(parsed) == 1
    assert parsed[0]["author"] == "森野楓" and parsed[0]["publisher"] == "台灣角川"
    assert parsed[0]["publish_date"] == "2026-12-26" and parsed[0]["sale_price"] == 216

    # 6. 驗證擴充套件三大書店腳本與背景同步標記完整
    tw_js = (ROOT / "browser_extension" / "content_tw_bookstores.js").read_text(encoding="utf-8")
    for m in ("parseBooksProductPage", "parseBooksListPage", "parseEsliteProductPage", "waitAndRenderEsliteProduct", "MutationObserver", "ldMatchesCurrent", "parseKingstoneProductPage", "/api/books/ext_match", "/api/books/ext_quick_add", "/api/books/ingest_store_newbooks"):
        assert m in tw_js
    bg_js = (ROOT / "browser_extension" / "background.js").read_text(encoding="utf-8")
    assert "syncBooksComNewbooksFromBrowser" in bg_js and "sync_books_newbooks" in bg_js


def test_v490_signed_book_col_and_commercial_affixes(tmp_path, monkeypatch):
    """v4.9.0（方案 B）：驗證 25 欄獨立 Y 簽名書全入口寫入／批次修改／Excel 匯出，與輕小說／漫畫前後綴非破壞性隱藏＋破壞性批次刪除預覽寫回與還原。"""
    import app as app_mod_local
    from core.analytics import export_sheets_to_xlsx
    from core.doujin import detect_commercial_title_affix_candidates
    from core.normalizer import extract_row_structured_fields

    (tmp_path / "data").mkdir(parents=True, exist_ok=True)
    (tmp_path / "logs").mkdir(parents=True, exist_ok=True)
    (tmp_path / "config.json").write_text("{}", encoding="utf-8")

    monkeypatch.setattr("core.paths.get_app_root", lambda: tmp_path)
    monkeypatch.setattr("core.paths.get_config_path", lambda: tmp_path / "config.json")
    monkeypatch.setattr("core.paths.get_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr("core.paths.get_logs_dir", lambda: tmp_path / "logs")
    monkeypatch.setattr("core.config.get_config_path", lambda: tmp_path / "config.json")
    monkeypatch.setattr("core.cover_vault.get_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr(app_mod_local, "get_app_root", lambda: tmp_path)
    monkeypatch.setattr(app_mod_local, "get_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr(app_mod_local, "get_logs_dir", lambda: tmp_path / "logs")

    # 1. 驗證 core/normalizer.py 抽出第 25 欄簽名書與 Excel 匯出 25 欄
    f_signed = extract_row_structured_fields({"書名": "銀月紀事 (01)", "簽名書": "是"})
    assert f_signed["signed_book"] == "是" and f_signed["is_signed"] is True
    f_plain = extract_row_structured_fields({"書名": "銀月紀事 (02)", "簽名書": ""})
    assert f_plain["signed_book"] == "" and f_plain["is_signed"] is False

    sheet_seed = {
        "version": "5.0.8",
        "revision": 40,
        "purchased": [
            {
                "書名": "【首刷限定】銀月紀事 (01) 首刷附錄版", "系列名": "【首刷限定】銀月紀事", "集數": "1",
                "版本": "首刷附錄版", "作者": "青木雪", "出版社": "台灣角川", "載體類型": "實體書",
                "簽名書": "", "ISBN": "9786262222221", "辨識鍵": "silver::1", "系統ID": "bt_sv1",
            },
            {
                "書名": "銀月紀事 (02) 特裝版", "系列名": "銀月紀事", "集數": "2",
                "版本": "特裝版", "作者": "青木雪", "出版社": "台灣角川", "載體類型": "實體書",
                "簽名書": "", "ISBN": "9786262222222", "辨識鍵": "silver::2", "系統ID": "bt_sv2",
            },
            {
                "書名": "【サイン本】測試同人本 (01)", "系列名": "測試同人本", "集數": "1",
                "版本": "同人誌", "社團": "微光社團", "載體類型": "實體書",
                "簽名書": "是", "ISBN": "", "辨識鍵": "dj::1", "系統ID": "bt_dj1",
            },
        ],
        "wishlist": [
            {
                "書名": "【首刷限定】銀月紀事 (03) 首刷附錄版", "系列名": "銀月紀事", "集數": "3",
                "版本": "首刷附錄版", "作者": "青木雪", "出版社": "台灣角川", "載體類型": "實體書",
                "簽名書": "", "ISBN": "9786262222223", "辨識鍵": "silver::3", "系統ID": "bt_sv3",
            },
        ],
        "ebook_wishlist": [],
    }
    out_xlsx_490 = tmp_path / "export_v490.xlsx"
    export_sheets_to_xlsx(sheet_seed, out_xlsx_490)
    assert out_xlsx_490.exists() and out_xlsx_490.stat().st_size > 500
    wb_490 = openpyxl.load_workbook(out_xlsx_490)
    ws_pur_490 = wb_490["已購買清單(新)"]
    hdrs_490 = [ws_pur_490.cell(1, c).value for c in range(1, ws_pur_490.max_column + 1)]
    assert len(hdrs_490) == 29 and hdrs_490[24] == "簽名書" and hdrs_490[25] == "完結" and hdrs_490[26] == "繪師" and hdrs_490[27] == "作品群組" and hdrs_490[28] == "閱讀心得"
    assert ws_pur_490.cell(4, 25).value == "是"

    # 2. 驗證商業書候選偵測排除同人本與純集數 (01)
    cands = detect_commercial_title_affix_candidates(sheet_seed)
    pref_texts = [x["tag"] for x in cands["prefixes"]]
    suff_texts = [x["tag"] for x in cands["suffixes"]]
    assert "【首刷限定】" in pref_texts
    assert "【サイン本】" not in pref_texts
    assert "首刷附錄版" in suff_texts
    assert "(01)" not in suff_texts and "(02)" not in suff_texts

    st = LocalStorage(tmp_path / "data" / "booktracker.db")
    st.set_kv("sheet_state", sheet_seed)
    flask_app = app_mod_local.create_app()
    client = flask_app.test_client()

    # 3. 驗證單筆編輯 & 統一批次修改 API 寫入與清除第 25 欄「簽名書」
    r_upd = client.post("/api/sheet/update_book", json={
        "sheet_type": "purchased",
        "record_id": "bt_sv1",
        "book_key": "silver::1",
        "orig_title": "【首刷限定】銀月紀事 (01) 首刷附錄版",
        "updates": {"signed_book": "是"},
    }).get_json()
    assert r_upd["ok"] is True
    assert st.get_kv("sheet_state")["purchased"][0]["簽名書"] == "是"

    r_bat = client.post("/api/sheet/batch_update_books", json={
        "sheet_type": "purchased",
        "signed_book": "是",
        "items": [{"record_id": "bt_sv2", "book_key": "silver::2", "orig_title": "銀月紀事 (02) 特裝版"}],
    }).get_json()
    assert r_bat["ok"] is True and r_bat["updated"] == 1
    assert st.get_kv("sheet_state")["purchased"][1]["簽名書"] == "是"

    # 4. 驗證輕小說／漫畫非破壞性前後綴設定 GET/POST
    r_cfg_post = client.post("/api/books/affix/settings", json={
        "hide_title_affixes_enabled": True,
        "hidden_title_prefixes": ["【首刷限定】"],
        "hidden_title_suffixes": ["首刷附錄版"],
    }).get_json()
    assert r_cfg_post["ok"] is True
    r_cfg_get = client.get("/api/books/affix/settings").get_json()
    assert r_cfg_get["commercial_affix_settings"]["hidden_title_prefixes"] == ["【首刷限定】"]
    assert r_cfg_get["commercial_affix_settings"]["hidden_title_suffixes"] == ["首刷附錄版"]

    # 5. 驗證破壞性批次刪除：先唯讀預覽（不改資料且排除同人本）→ 再正式寫回（更新書名與辨識鍵並留還原點）
    r_prev = client.post("/api/books/affix/preview_strip", json={
        "sheet_types": ["purchased", "physical"],
        "prefixes": ["【首刷限定】"],
        "suffixes": ["首刷附錄版", "特裝版"],
    }).get_json()
    assert r_prev["ok"] is True and r_prev["count"] == 3
    assert all(it["record_id"] != "bt_dj1" for it in r_prev["items"])
    m_by_id = {it["record_id"]: it for it in r_prev["items"]}
    assert m_by_id["bt_sv1"]["new_title"] == "銀月紀事 (01)"
    assert m_by_id["bt_sv1"]["orig_series"] == "【首刷限定】銀月紀事"
    assert m_by_id["bt_sv1"]["new_series"] == "銀月紀事"
    assert m_by_id["bt_sv2"]["new_title"] == "銀月紀事 (02)"
    # 預覽期間不應改動本機資料
    assert st.get_kv("sheet_state")["purchased"][0]["書名"] == "【首刷限定】銀月紀事 (01) 首刷附錄版"

    r_com = client.post("/api/books/affix/commit_strip", json={
        "local_first": True,
        "sync_series": True,
        "items": [m_by_id["bt_sv1"], m_by_id["bt_sv2"]],
    }).get_json()
    assert r_com["ok"] is True and r_com["updated"] == 2
    after_state = st.get_kv("sheet_state")
    after_pur = after_state["purchased"]
    assert after_pur[0]["書名"] == "銀月紀事 (01)"
    assert after_pur[0]["系列名"] == "銀月紀事"
    assert after_pur[1]["書名"] == "銀月紀事 (02)"
    assert after_pur[1]["系列名"] == "銀月紀事"
    # 驗證 bt_sv1 與 bt_sv2 在追蹤系列中自動合併成同一個「銀月紀事」系列！
    idx_after = build_sheet_index({"purchased": [after_pur[0], after_pur[1]], "wishlist": [], "ebook_wishlist": []})
    assert len(idx_after["tracked_list"]) == 1
    assert idx_after["tracked_list"][0]["series_name"] == "銀月紀事"
    assert idx_after["tracked_list"][0]["bought_count"] == 2
    undo_hist = client.get("/api/sheet/undo_history").get_json()["history"]
    assert any("批次刪除商業書前後綴" in (u.get("label") or "") for u in undo_hist)

    # 6. 驗證桌面前端與手機端 v4.9.0 關鍵 UI／同步標記
    html_src = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    for marker in (
        "v4.13.0",
        'id="eb-signed-book"',
        'id="be-signed-book"',
        'id="btn-shelf-signed-only"',
        'id="btn-pur-signed-only"',
        'id="comm-affix-modal"',
        "openCommAffixModal",
        "previewCommAffixStrip",
        "commitCommAffixStrip",
        "isRowSignedBookJs",
    ):
        assert marker in html_src, f"web/index.html 缺少 v4.9.0 標記：{marker}"

    gas_src = (ROOT / "gas" / "Code.gs").read_text(encoding="utf-8")
    for marker in (
        'const GAS_VERSION = "5.0.21";',
        "const COL_SIGNED = 24;",
        "const COL_COMPLETED = 25;",
        "function normalizeSignedJs_(",
        "function normalizeCompletedJs_(",
        "function isFinalVolumeTitleJs_(",
        "commercial_affix_rules",
        "isMobileSignedBook",
        "isMobileCompletedBook",
        "id='ed-signed'",
        "id='ed-completed'",
    ):
        assert marker in gas_src, f"gas/Code.gs 缺少 v4.9.0/v4.10.0 標記：{marker}"


def test_v4100_completed_col_tracked_prune_and_merged_col(tmp_path, monkeypatch):
    """v4.10.0：驗證 26 欄獨立 Z 完結（含單行本(全)自動偵測、整理前永久鎖存防遺失）、9 欄追蹤系列（獨立 I 已合併舊名稱＋100%純個人備註）、徹底清除 0 本幽靈追蹤列，以及斷集偵測嚴格忽略舊已購買。"""
    import app as app_mod_local
    from core.analytics import detect_volume_gaps, export_sheets_to_xlsx
    from core.normalizer import extract_row_structured_fields, is_final_volume_title

    # 1. 驗證 is_final_volume_title 同時涵蓋單行本 (全)／【全】／全一冊 與一般完結標記
    for t_yes in (
        "星海短篇集 (全)",
        "星海短篇集（全）",
        "星海短篇集【全】",
        "星海短篇集 全一冊",
        "蒼藍劍紀 (13)完",
        "蒼藍劍紀 (12) END",
        "蒼藍劍紀 完結篇",
        "蒼藍劍紀 最終卷",
    ):
        assert is_final_volume_title(t_yes) is True, f"應判為完結：{t_yes}"
    assert is_final_volume_title("蒼藍劍紀 (01)") is False

    f_comp = extract_row_structured_fields({"書名": "蒼藍劍紀 (13)", "完結": "是"})
    assert f_comp["completed_book"] == "是" and f_comp["is_completed"] is True
    f_auto_full = extract_row_structured_fields({"書名": "短篇傑作選 (全)", "完結": ""})
    assert f_auto_full["is_completed"] is True

    # 2. 驗證 build_sheet_index：自動清除 0 本幽靈舊追蹤列、僅保留手動新增空列、純淨備註不混入系統標籤、獨立 merged_aliases_str
    ghost_state = {
        "purchased": [
            {"書名": "銀月紀事 (01)", "系列名": "銀月紀事", "完結": "", "系統ID": "bt_g1"},
            {"書名": "銀月紀事 (02)完", "系列名": "銀月紀事", "完結": "是", "系統ID": "bt_g2"},
        ],
        "wishlist": [],
        "ebook_wishlist": [],
        "tracked": [
            # 改名前遺留的 0 本幽靈列（來源為已購買清單(新)）→ 必須被自動清除！
            {"啟用追蹤": True, "系列名": "銀月紀事 END", "追蹤來源": "已購買清單(新)", "備註": ""},
            {"啟用追蹤": True, "系列名": "銀月紀事 愛藏版", "追蹤來源": "舊已購買", "備註": ""},
            # 使用者真正手動新增的空系列 → 必須保留！
            {"啟用追蹤": True, "系列名": "未來想追的新作", "追蹤來源": "手動新增", "備註": "明年上市 [已巡視]"},
            # 既有主系列帶舊系統標籤 → 還原為 100% 純個人備註！
            {"啟用追蹤": True, "系列名": "銀月紀事", "追蹤來源": "已購買清單(新)", "備註": "神作必收 [已合併: 銀月紀事副標] [已巡視]"},
        ],
    }
    idx = build_sheet_index(
        ghost_state,
        series_aliases={"銀月紀事副標": "銀月紀事"},
        reviewed_series=["銀月紀事"],
    )
    t_names = [x["series_name"] for x in idx["tracked_list"]]
    assert "銀月紀事" in t_names
    assert "未來想追的新作" in t_names
    assert "銀月紀事 END" not in t_names
    assert "銀月紀事 愛藏版" not in t_names

    tr_main = next(x for x in idx["tracked_list"] if x["series_name"] == "銀月紀事")
    assert tr_main["note"] == "神作必收"
    assert "[已合併" not in tr_main["note"] and "[已巡視]" not in tr_main["note"]
    assert tr_main["merged_aliases"] == ["銀月紀事副標"]
    assert tr_main["merged_aliases_str"] == "銀月紀事副標"
    assert tr_main["has_completed_book"] is True
    assert tr_main["is_reviewed"] is True

    tr_manual = next(x for x in idx["tracked_list"] if x["series_name"] == "未來想追的新作")
    assert tr_manual["note"] == "明年上市" and tr_manual["is_reviewed"] is True

    # 3. 驗證斷集偵測嚴格遵守 extra_sheet_roles["已購買"] == "ignore"
    gap_state = {
        "purchased": [{"書名": "測試連載 (01)", "系列名": "測試連載"}],
        "wishlist": [],
        "ebook_wishlist": [],
        "legacy_bought_titles": ["測試連載 (04)"],
    }
    gaps_with_legacy = detect_volume_gaps(gap_state, extra_sheet_roles={})
    assert len(gaps_with_legacy) == 1 and gaps_with_legacy[0]["missing_vols"] == [2, 3]
    gaps_ignored = detect_volume_gaps(gap_state, extra_sheet_roles={"已購買": "ignore"})
    assert gaps_ignored == []

    # 4. 驗證書名整理／前後綴批次刪除前自動永久鎖存第 26 欄「Z 完結 = 是」，即使新書名移除「完結」也不遺失
    (tmp_path / "data").mkdir(parents=True, exist_ok=True)
    (tmp_path / "logs").mkdir(parents=True, exist_ok=True)
    (tmp_path / "config.json").write_text("{}", encoding="utf-8")

    monkeypatch.setattr("core.paths.get_app_root", lambda: tmp_path)
    monkeypatch.setattr("core.paths.get_config_path", lambda: tmp_path / "config.json")
    monkeypatch.setattr("core.paths.get_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr("core.paths.get_logs_dir", lambda: tmp_path / "logs")
    monkeypatch.setattr("core.config.get_config_path", lambda: tmp_path / "config.json")
    monkeypatch.setattr("core.cover_vault.get_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr(app_mod_local, "get_app_root", lambda: tmp_path)
    monkeypatch.setattr(app_mod_local, "get_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr(app_mod_local, "get_logs_dir", lambda: tmp_path / "logs")

    st = LocalStorage(tmp_path / "data" / "booktracker.db")
    st.set_kv("sheet_state", {
        "version": "5.0.8",
        "revision": 50,
        "purchased": [
            {
                "書名": "白銀誓約 (10) 完結篇", "系列名": "白銀誓約 完結篇", "集數": "10",
                "版本": "普通版", "出版社": "東立", "載體類型": "實體書", "完結": "",
                "ISBN": "9786263333331", "辨識鍵": "silverp::10", "系統ID": "bt_end1",
            },
            {
                "書名": "白銀誓約 (09)", "系列名": "白銀誓約", "集數": "9",
                "版本": "普通版", "出版社": "東立", "載體類型": "實體書", "完結": "",
                "ISBN": "9786263333330", "辨識鍵": "silverp::9", "系統ID": "bt_end0",
            },
        ],
        "wishlist": [],
        "ebook_wishlist": [],
        "tracked": [
            {"啟用追蹤": True, "系列名": "白銀誓約 完結篇", "追蹤來源": "已購買清單(新)", "備註": ""},
            {"啟用追蹤": True, "系列名": "白銀誓約", "追蹤來源": "已購買清單(新)", "備註": ""},
        ],
    })

    flask_app = app_mod_local.create_app()
    client = flask_app.test_client()

    # 批次移除後綴「完結篇」後：書名變乾淨、系列名合併、追蹤列縮減為 1 個、且 Z 完結欄永久鎖存為 "是"！
    r_prev = client.post("/api/books/affix/preview_strip", json={
        "sheet_types": ["purchased"],
        "suffixes": ["完結篇"],
    }).get_json()
    assert r_prev["ok"] is True and r_prev["count"] == 1
    assert r_prev["items"][0]["new_title"] == "白銀誓約 (10)"

    r_com = client.post("/api/books/affix/commit_strip", json={
        "local_first": True,
        "sync_series": True,
        "items": r_prev["items"],
    }).get_json()
    assert r_com["ok"] is True and r_com["tracked_count"] == 1
    after = st.get_kv("sheet_state")
    assert after["purchased"][0]["書名"] == "白銀誓約 (10)"
    assert after["purchased"][0]["系列名"] == "白銀誓約"
    assert after["purchased"][0]["完結"] == "是"
    assert len(after["tracked"]) == 1 and after["tracked"][0]["系列名"] == "白銀誓約"

    # 驗證單筆／批次 API 可手動開關 Z 完結
    r_b = client.post("/api/sheet/batch_update_books", json={
        "sheet_type": "purchased",
        "completed_book": "是",
        "items": [{"record_id": "bt_end0", "book_key": "silverp::9", "orig_title": "白銀誓約 (09)"}],
    }).get_json()
    assert r_b["ok"] is True and st.get_kv("sheet_state")["purchased"][1]["完結"] == "是"

    # 驗證 Excel 匯出含 26 欄「完結」與 9 欄追蹤系列「已合併舊名稱」
    out_xlsx = tmp_path / "export_v4100.xlsx"
    export_sheets_to_xlsx(st.get_kv("sheet_state"), out_xlsx)
    wb = openpyxl.load_workbook(out_xlsx)
    ws_tr = wb["追蹤系列"]
    tr_hdrs = [ws_tr.cell(1, c).value for c in range(1, ws_tr.max_column + 1)]
    assert len(tr_hdrs) == 10 and tr_hdrs[8] == "已合併舊名稱" and tr_hdrs[9] == "作品群組"

    # 驗證前端 UI 標記完整
    html_src = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    for m in ('id="eb-completed-book"', 'id="be-completed-book"', 'id="btn-shelf-completed-only"', 'id="btn-pur-completed-only"', "isRowCompletedBookJs", "<th>🧭 所屬作品群組</th>"):
        assert m in html_src, f"web/index.html 缺少 v4.10.0 標記：{m}"


def test_v4110_tcsb_scraper_and_eslite_spa_fix():
    """v4.11.0：驗證墊腳石（tcsb.com.tw）外附爬蟲 API JSON／SSR x-template v-html 詳情解析、自動載入與設定整合，以及誠品 Vue SPA 自適應等待修正。"""
    from core.config import DEFAULT_CONFIG
    from core.normalizer import is_jpy_book, normalize_publisher
    from core.scraper_loader import load_external_scrapers
    from scrapers.tcsb import parse_api_item, parse_detail_html

    # 1. 驗證預設設定已納入「墊腳石」與 tcsb 爬蟲
    assert "墊腳石" in DEFAULT_CONFIG["store_priority"]
    assert DEFAULT_CONFIG["enabled_scrapers"].get("tcsb") is True
    assert is_jpy_book({"書店來源": "墊腳石", "定價": 250}) is False

    # 2. 驗證外部爬蟲載入器可無誤載入 scrapers/tcsb.py
    loaded = load_external_scrapers(DEFAULT_CONFIG["enabled_scrapers"])
    tcsb_sc = next((s for s in loaded if s.store_id == "tcsb"), None)
    assert tcsb_sc is not None and tcsb_sc.load_error == "" and tcsb_sc.store_name == "墊腳石"

    # 3. 驗證墊腳石 /api/products JSON 解析（含【預購】前綴清理、SKU ISBN 擷取、特裝版無折扣價）
    item1 = parse_api_item(
        {
            "id": 244580,
            "sku": "9786264686594",
            "name": "【預購】星穹魔法錄 (05)【特裝版】",
            "url_key": "9786264686594",
            "base_image": {"large_image_url": "https://www.tcsb.com.tw/media/product/244580/demo-large.webp"},
            "prices": {"regular": {"price": 270}, "final": {"price": 243}},
        },
        category_label="輕小說",
    )
    assert item1 is not None
    assert item1["title"] == "星穹魔法錄 (05)【特裝版】"
    assert item1["note"] == "預購"
    assert item1["isbn"] == "9786264686594"
    assert item1["list_price"] == 270 and item1["sale_price"] == 243
    assert item1["url"] == "https://www.tcsb.com.tw/product/9786264686594"
    assert item1["store"] == "墊腳石" and item1["category"] == "輕小說"

    # 4. 驗證墊腳石 SSR <script type="text/x-template"> 內 v-html JSON 字串詳情解析（含出版社倉別碼清理與全形日期斜線）
    sample_ssr = (
        '<script type="application/ld+json">'
        '{"@type":"Product","sku":"9786264686594","image":["https://www.tcsb.com.tw/media/product/244580/demo-large.webp"]}'
        '</script>'
        '<script type="text/x-template" id="v-prod-template">'
        '<div class="text-sm leading-6 text-zinc-500 capitalize">銷售重點</div>\n'
        '<div class="text-sm leading-6 text-black" v-html=\'"\\u4f5c\\u8005: \\u003Ca href=\\u0022#\\u0022\\u003E\\u9752\\u6728\\u96ea\\u003C\\/a\\u003E\\n\\u7cfb\\u5217: Kadokawa Fantastic Novels\\n\\u51fa\\u7248\\u793e: \\u53f0\\u7063\\u89d2\\u5ddd\\u66f8\\u5e97C\\n\\u51fa\\u7248\\u65e5\\u671f: 2026\\uff0f12\\uff0f16\\nISBN: 9786264686594\\n\\u9801\\u6578: 292"\'></div>'
        '</script>'
    )
    det = parse_detail_html(sample_ssr)
    assert det["author"] == "青木雪"
    assert det["publisher"] == "台灣角川書店"
    assert normalize_publisher(det["publisher"]) == "台灣角川"
    assert det["publish_date"] == "2026-12-16"
    assert det["isbn"] == "9786264686594"
    assert det["image_url"].endswith("demo-large.webp")

    # 5. 驗證 v4.11.1 淺色模式高對比規則（v4.12.2 已簡化移除每日新書獨立書店下拉選單）
    html_src = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    for m in (
        "html[data-theme=\"light\"] .btn-outline-green",
        "html[data-theme=\"light\"] .wl-rel-pill.active-all",
        "html[data-theme=\"light\"] .btn-toggle-active",
        "html[data-theme=\"light\"] .nb-changed-input",
        "html[data-theme=\"light\"] .nb-step-pill.done",
        "html[data-theme=\"light\"] [style*=\"color:#e2e8f0\" i]",
    ):
        assert m in html_src, f"web/index.html 缺少 v4.11.1 淺色高對比樣式：{m}"











