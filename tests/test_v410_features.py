"""BookTracker v4.1.0 全新功能與修復回歸測試（23 欄對齊・封面修正・整理排除・同人社團與擴充套件・IME 效能）。"""

from __future__ import annotations

import base64
import io
import json
from pathlib import Path
from unittest.mock import patch

import openpyxl
from PIL import Image

import app as app_module
from core.analytics import export_sheets_to_xlsx, find_similar_book_groups
from core.cover_vault import cover_key_for_book, extract_cover_url_from_page, reconcile_orphan_covers, save_cover_bytes
from core.doujin import (
    build_doujin_catalog,
    detect_circle_new_releases,
    extract_product_id_from_url,
    filter_active_doujin_new_releases,
    match_doujin_item,
    merge_doujin_circle_records,
    merge_doujin_works_cache,
)

ROOT = Path(__file__).resolve().parent.parent


def _make_sample_png_bytes(color=(30, 120, 220)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (120, 180), color=color).save(buf, format="PNG")
    return buf.getvalue()


def test_export_sheets_to_xlsx_has_all_23_columns(tmp_path):
    state = {
        "wishlist": [
            {
                "已購買": False, "書名": "測試輕小說 (01)", "集數": "1", "版本": "普通版",
                "作者": "作者甲", "出版社": "東立", "出版日": "2026-10-01",
                "定價": 240, "優惠價": 204, "書店來源": "博客來", "連結": "https://example.com/1",
                "加入日期": "2026-10-01", "備註": "純筆記",
                "載體類型": "實體書", "閱讀進度": "", "個人評分": "", "書櫃位置": "",
                "書況": "", "借閱狀態": "", "社團": "測試社團A",
                "ISBN": "9786260000011", "辨識鍵": "test1::v1::normal", "系統ID": "bt_aaa111",
            }
        ],
        "ebook_wishlist": [],
        "purchased": [
            {
                "購買日期": "2026-10-02", "書名": "測試同人誌", "集數": "", "版本": "同人誌",
                "作者": "繪師乙", "出版社": "測試社團A", "出版日": "2026-08-15",
                "定價": 500, "優惠價": 500, "書店來源": "Melonbooks", "連結": "https://www.melonbooks.co.jp/detail/detail.php?product_id=123456",
                "加入日期": "2026-10-02", "備註": "簽名本",
                "載體類型": "實體書", "閱讀進度": "已讀", "個人評分": 5, "書櫃位置": "A櫃-1層",
                "書況": "全新", "借閱狀態": "朋友甲 | 2026-10-05", "社團": "測試社團A",
                "ISBN": "", "辨識鍵": "doujin1::v0::special", "系統ID": "bt_bbb222",
            }
        ],
        "tracked": [],
    }
    out_xlsx = tmp_path / "export_v410.xlsx"
    export_sheets_to_xlsx(state, out_xlsx)
    wb = openpyxl.load_workbook(out_xlsx)
    ws_pur = wb["已購買清單(新)"]
    headers = [ws_pur.cell(1, c).value for c in range(1, ws_pur.max_column + 1)]
    assert len(headers) == 28
    for col_name in ("載體類型", "閱讀進度", "個人評分", "書櫃位置", "書況", "借閱狀態", "社團", "ISBN", "辨識鍵", "系統ID", "系列名", "簽名書", "完結", "繪師", "作品群組"):
        assert col_name in headers
    assert ws_pur.cell(2, headers.index("社團") + 1).value == "測試社團A"
    assert ws_pur.cell(2, headers.index("系統ID") + 1).value == "bt_bbb222"


def test_normalize_groups_exclude_and_resurface_on_new_duplicate():
    state = {
        "purchased": [
            {"書名": "測試物語 1", "集數": "1", "版本": "普通版", "ISBN": ""},
            {"書名": "測試物語(2)", "集數": "2", "版本": "普通版", "ISBN": ""},
        ],
        "wishlist": [],
        "ebook_wishlist": [],
    }
    r1 = find_similar_book_groups(state, include_wishlist=False)
    assert len(r1["groups"]) == 1
    gkey = r1["groups"][0]["group_key"]

    # 排除後不再顯示
    r2 = find_similar_book_groups(
        state,
        include_wishlist=False,
        ignored_groups=[{"key": gkey, "label": "測試物語", "book_count": 2, "dup_count": 0}],
    )
    assert len(r2["groups"]) == 0
    assert r2["skipped_ignored_count"] == 1

    # 若之後出現新的重複錄入（第 2 集出現兩筆），自動重新浮出提醒
    state["purchased"].append({"書名": "測試物語 (02)", "集數": "2", "版本": "普通版", "ISBN": ""})
    r3 = find_similar_book_groups(
        state,
        include_wishlist=False,
        ignored_groups=[{"key": gkey, "label": "測試物語", "book_count": 2, "dup_count": 0}],
    )
    assert len(r3["groups"]) == 1
    assert r3["groups"][0]["has_duplicates"] is True


def test_extract_cover_url_direct_and_og_image():
    direct = "https://im1.book.com.tw/image/getImage?i=https://www.books.com.tw/img/001/075/09/0010750956.jpg&w=348"
    assert extract_cover_url_from_page(direct) == direct

    class _FakeResp:
        status_code = 200
        url = "https://www.books.com.tw/products/0010750956"
        headers = {"Content-Type": "text/html; charset=utf-8"}
        text = '<html><head><meta property="og:image" content="https://im1.book.com.tw/image/getImage?i=https://www.books.com.tw/img/001/075/09/0010750956.jpg"/></head></html>'

    with patch("core.cover_vault.requests.get", return_value=_FakeResp()):
        got = extract_cover_url_from_page("https://www.books.com.tw/products/0010750956")
        assert "0010750956.jpg" in got


def test_doujin_catalog_and_signature_any_owned_alert():
    assert extract_product_id_from_url("https://www.melonbooks.co.jp/detail/detail.php?product_id=2500123") == ("melonbooks", "2500123")
    assert extract_product_id_from_url("https://ec.toranoana.jp/tora_r/ec/item/040031122334/") == ("toranoana", "040031122334")

    circles, added, updated = merge_doujin_circle_records(
        [],
        [
            {"circle_name": "星光畫房", "authors": ["星野繪師"], "melon_circle_id": "10088"},
            {"circle_name": "星光畫房", "authors": ["星野繪師", "別名A"], "tora_circle_id": "20099"},
        ],
    )
    assert added == 1 and updated == 1
    assert len(circles) == 1
    assert set(circles[0]["authors"]) == {"星野繪師", "別名A"}

    sheet_state = {
        "purchased": [
            {
                "書名": "星光畫集 Vol.1", "作者": "星野繪師", "社團": "星光畫房",
                "連結": "https://www.melonbooks.co.jp/detail/detail.php?product_id=990001",
                "購買日期": "2026-08-20", "優惠價": 1100,
            }
        ],
        "wishlist": [],
        "ebook_wishlist": [],
    }
    works, w_added = merge_doujin_works_cache(
        {},
        [
            {"store": "melonbooks", "product_id": "990001", "title": "星光畫集 Vol.1", "circle_name": "星光畫房", "melon_circle_id": "10088"},
            {"store": "melonbooks", "product_id": "990002", "title": "星光畫集 Vol.2", "circle_name": "星光畫房", "melon_circle_id": "10088"},
        ],
    )
    assert w_added == 2

    cat = build_doujin_catalog(sheet_state, circles, works, {"notify_any_owned_circle_author": True})
    assert cat["summary"]["total_circles"] == 1
    assert cat["circles"][0]["owned_count"] == 1
    assert cat["circles"][0]["known_works_count"] == 2
    assert cat["circles"][0]["completion_pct"] == 50.0

    # 新書沒買過，但同作者／同社團買過任一本 -> 簽名本模式應觸發 any_owned_alert
    m = match_doujin_item(
        {"store": "toranoana", "product_id": "040099999999", "title": "星光畫集 Vol.2", "circle_name": "星光畫房", "authors": ["別名A"]},
        sheet_state,
        circles,
        {"notify_any_owned_circle_author": True},
    )
    assert m["status"] == "none"
    assert m["any_owned_alert"] is True
    assert m["creator_owned_count"] == 1


def test_flask_v410_routes_cover_override_global_search_batch_cn_and_doujin(tmp_path, monkeypatch):
    monkeypatch.setattr("core.paths.get_app_root", lambda: tmp_path)
    monkeypatch.setattr("core.paths.get_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr("core.paths.get_config_path", lambda: tmp_path / "config.json")
    monkeypatch.setattr("core.config.get_config_path", lambda: tmp_path / "config.json")
    monkeypatch.setattr("core.cover_vault.get_data_dir", lambda: tmp_path / "data")

    flask_app = app_module.create_app()
    client = flask_app.test_client()

    # 預先寫入 v4 23 欄試算表快取
    st = app_module.LocalStorage()
    st.set_kv("sheet_state", {
        "version": "4.1.0",
        "revision": 5,
        "purchased": [
            {
                "購買日期": "2026-12-01", "書名": "測試藏書 (01)", "集數": "1", "版本": "普通版",
                "作者": "測試作者", "出版社": "東立", "出版日": "2026-11-15",
                "定價": 200, "優惠價": 180, "備註": "純個人備註",
                "載體類型": "電子書", "閱讀進度": "已讀", "個人評分": 5,
                "書櫃位置": "Z櫃-9層", "書況": "全新", "借閱狀態": "阿明 | 2026-12-10",
                "社團": "微光社團", "ISBN": "9786261111111", "辨識鍵": "testbook::v1::normal", "系統ID": "bt_test1",
            }
        ],
        "wishlist": [],
        "ebook_wishlist": [],
    })

    # 1. Ctrl+K 後端 /api/search/global 支援搜尋與回傳 23 欄欄位
    r_gs = client.get("/api/search/global?q=Z櫃-9層").get_json()
    assert r_gs["ok"] is True
    assert len(r_gs["purchased"]) == 1
    assert r_gs["purchased"][0]["is_ebook"] is True
    assert r_gs["purchased"][0]["rating"] == 5
    assert r_gs["purchased"][0]["location"] == "Z櫃-9層"
    assert r_gs["purchased"][0]["circle"] == "微光社團"
    assert r_gs["purchased"][0]["loan"]["borrower"] == "阿明"

    # 2. 手動上傳圖片修正封面並鎖定 custom_cover_keys
    b64_png = base64.b64encode(_make_sample_png_bytes()).decode("ascii")
    r_cov = client.post(
        "/api/covers/override",
        json={"title": "測試藏書 (01)", "isbn": "9786261111111", "book_key": "testbook::v1::normal", "image_base64": b64_png},
    ).get_json()
    assert r_cov["ok"] is True
    assert r_cov["local_cover_url"].startswith("/api/covers/isbn_9786261111111.webp?v=")
    assert cover_key_for_book(isbn="9786261111111") in (st.get_kv("custom_cover_keys") or [])

    # 3. 整理精靈群組排除與還原 API
    r_ig1 = client.post("/api/sheet/normalize_ignore", json={"action": "add", "key": "testgrp", "label": "測試群組", "book_count": 3}).get_json()
    assert r_ig1["ok"] is True and len(r_ig1["ignored_groups"]) == 1
    r_ig2 = client.post("/api/sheet/normalize_ignore", json={"action": "remove", "key": "testgrp", "label": "測試群組"}).get_json()
    assert r_ig2["ok"] is True and len(r_ig2["ignored_groups"]) == 0

    # 4. 同人 API（ping / circles / match / CORS header）
    resp_ping = client.get("/api/doujin/ping", headers={"Origin": "https://www.melonbooks.co.jp"})
    assert resp_ping.status_code == 200
    assert resp_ping.headers.get("Access-Control-Allow-Origin") == "https://www.melonbooks.co.jp"
    assert resp_ping.get_json()["app_version"] == "5.0.14"

    r_dc = client.post("/api/doujin/circles", json={"circle_name": "微光社團", "authors": ["測試作者"], "melon_circle_id": "7777"}).get_json()
    assert r_dc["ok"] is True and r_dc["added"] == 1

    r_dm = client.post("/api/doujin/match", json={"title": "新刊測試本", "circle_name": "微光社團"}).get_json()
    assert r_dm["ok"] is True and r_dm["any_owned_alert"] is True


def test_browser_extension_and_web_ui_v410_structure():
    ext_dir = ROOT / "browser_extension"
    manifest = json.loads((ext_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["manifest_version"] == 3
    assert manifest["version"] == "5.0.6"
    for fname in ("background.js", "content_melonbooks.js", "content_toranoana.js", "content_bookwalker.js", "content_tw_bookstores.js", "content_style.css", "popup.html", "popup.js", "README.md"):
        assert (ext_dir / fname).exists()

    melon_js = (ext_dir / "content_melonbooks.js").read_text(encoding="utf-8")
    tora_js = (ext_dir / "content_toranoana.js").read_text(encoding="utf-8")
    assert "isCancelledStatus" in melon_js and "入荷状況" in melon_js and "キャンセル" in melon_js and "skippedCancelled" in melon_js
    assert "isCancelledStatus" in tora_js and "キャンセル" in tora_js and "skippedCancelled" in tora_js

    html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    assert "9 大書源｜Local-First 23 欄藏書書架管家" not in html
    assert 'id="btn-sync-sheet-top"' in html
    assert 'data-tab="doujin"' in html
    assert "function bindSmartSearch(" in html
    assert "compositionstart" in html and "compositionend" in html
    assert ".shelf-cov.has-cover .shelf-cov-fb" in html
    assert 'id="undo-tab-cloud"' in html
    assert 'id="eb-cover-url-input"' in html
    assert 'id="eb-cover-search-query"' in html
    assert 'id="shelf-circle-search"' in html
    assert 'id="btn-shelf-safe-mode"' in html
    assert 'id="btn-shelf-missing-cover"' in html
    assert 'id="btn-nb-search-ignore"' in html
    assert 'id="chk-nb-auto-ignore-done"' in html
    assert 'id="dj-auth-status-bar"' in html
    assert 'id="dj-new-releases-box"' in html
    assert 'id="btn-shelf-mode-cabinet"' in html
    assert 'id="btn-nb-special-only"' in html
    assert 'id="btn-wl-special-only"' in html
    assert 'id="cfg-beta-photo-enabled"' in html
    assert 'id="beta-photo-modal"' in html
    assert "media-pill-ebook" in html and "media-pill-physical" in html

    gs = (ROOT / "gas" / "Code.gs").read_text(encoding="utf-8")
    assert 'const GAS_VERSION = "5.0.8";' in gs
    assert ".bk-cov.has-cover .bk-cov-fb{display:none}" in gs
    assert "setMobileShelfCat" in gs and "toggleMobileSafeMode" in gs and "bdg-eb" in gs and "bdg-ph" in gs
    assert "function mergeMediaTypeJs_(" in gs and "function resetPurchasedMediaType_(" in gs and "實體+電子" in gs


def test_v411_cover_search_priority_custom_query_and_edit_auto_refresh(tmp_path, monkeypatch):
    """v4.1.1 回歸測試：自訂關鍵字搜圖、商品連結置頂＋獨立純 ISBN 查詢、更新商品連結／ISBN 存檔自動刷新與手動封面遷移。"""
    monkeypatch.setattr("core.paths.get_app_root", lambda: tmp_path)
    monkeypatch.setattr("core.paths.get_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr("core.paths.get_config_path", lambda: tmp_path / "config.json")
    monkeypatch.setattr("core.config.get_config_path", lambda: tmp_path / "config.json")
    monkeypatch.setattr("core.cover_vault.get_data_dir", lambda: tmp_path / "data")

    flask_app = app_module.create_app()
    client = flask_app.test_client()
    st = app_module.LocalStorage()
    st.set_kv("sheet_state", {
        "version": "4.1.1",
        "revision": 9,
        "purchased": [
            {
                "購買日期": "2026-12-01", "書名": "測試符號 ~範例書名~(02)", "集數": "2", "版本": "普通版",
                "作者": "作者甲", "出版社": "東立", "出版日": "2026-01-01",
                "連結": "", "ISBN": "", "辨識鍵": "sample_book_02", "系統ID": "bt_cov411",
            }
        ],
        "wishlist": [],
        "ebook_wishlist": [],
    })
    old_ckey = cover_key_for_book(isbn="", book_key="sample_book_02", title="測試符號 ~範例書名~(02)", record_id="bt_cov411")
    st.set_kv("drip_cooldown", {old_ckey: "2026-12-20"})

    # 1. /api/covers/search：自動模式應將商品連結主圖放第 1 張，且單獨以純 ISBN 查詢（不被書名蓋掉）
    seen_queries = []

    class _FakeImgResp:
        status_code = 200
        url = "https://www.books.com.tw/products/0010750956"
        headers = {"Content-Type": "image/png"}
        content = _make_sample_png_bytes((200, 60, 60))

    class _FakePageResp:
        status_code = 200
        url = "https://www.books.com.tw/products/0010750956"
        headers = {"Content-Type": "text/html; charset=utf-8"}
        text = '<html><head><meta property="og:image" content="https://im1.book.com.tw/image/getImage?i=https://www.books.com.tw/img/001/075/09/0010750956.jpg"/></head></html>'

    def _fake_requests_get(url, *args, **kwargs):
        if "/products/0010750956" in str(url):
            return _FakePageResp()
        return _FakeImgResp()

    with patch("core.cover_vault.requests.get", side_effect=_fake_requests_get), \
         patch("app.extract_cover_url_from_page", return_value="https://im1.book.com.tw/image/getImage?i=https://www.books.com.tw/img/001/075/09/0010750956.jpg"):
        # Mock 外部書店搜圖：驗證同時收到純 ISBN 與書名，或自訂關鍵字
        orig_scrapers = app_module.load_external_scrapers

        class _DummyMod:
            @staticmethod
            def search_book(q, limit=6):
                seen_queries.append(q)
                if q == "9789861112223":
                    return [{"title": "ISBN 精準書", "image_url": "https://img.example.com/isbn_hit.jpg", "isbn": "9789861112223"}]
                if q == "精簡關鍵字 2":
                    return [{"title": "自訂關鍵字書", "image_url": "https://img.example.com/custom_hit.jpg", "isbn": ""}]
                return [{"title": "書名模糊書", "image_url": "https://img.example.com/title_hit.jpg", "isbn": ""}]

        class _DummyScraper:
            enabled = True
            supports_search = True
            load_error = ""
            store_name = "測試書店"
            module = _DummyMod

        with patch("app.load_external_scrapers", return_value=[_DummyScraper()]), \
             patch("app.requests.get") as mock_app_get:
            mock_app_get.return_value.status_code = 404
            r_auto = client.post("/api/covers/search", json={
                "query": "測試符號 ~範例書名~(02)",
                "isbn": "9789861112223",
                "product_url": "https://www.books.com.tw/products/0010750956",
            }).get_json()
            assert r_auto["ok"] is True
            assert r_auto["used_mode"] == "auto"
            assert r_auto["candidates"][0]["match_type"] == "product_url"
            assert "0010750956.jpg" in r_auto["candidates"][0]["image_url"]
            assert any(c["match_type"] == "isbn" and "isbn_hit.jpg" in c["image_url"] for c in r_auto["candidates"])
            assert "9789861112223" in seen_queries

            # 自訂關鍵字模式：以 custom_query 為主搜尋
            seen_queries.clear()
            r_custom = client.post("/api/covers/search", json={
                "custom_query": "精簡關鍵字 2",
                "query": "測試符號 ~範例書名~(02)",
                "isbn": "9789861112223",
                "product_url": "https://www.books.com.tw/products/0010750956",
            }).get_json()
            assert r_custom["ok"] is True
            assert r_custom["used_mode"] == "custom"
            assert r_custom["used_query"] == "精簡關鍵字 2"
            assert r_custom["candidates"][0]["match_type"] == "product_url"
            assert any(c["match_type"] == "custom" and "custom_hit.jpg" in c["image_url"] for c in r_custom["candidates"])
            assert "精簡關鍵字 2" in seen_queries

    # 2. 更新「商品連結」＋「ISBN」存檔 -> 自動抓新封面、解除滴灌冷卻、寫入新 ISBN 鍵
    # 2. 更新「商品連結」＋「ISBN」存檔 -> v5.0.10 毫秒儲存並交由 JobManager 背景抓新封面、解除滴灌冷卻、寫入新 ISBN 鍵
    import time as _t_wait
    with patch("core.cover_vault.requests.get", side_effect=_fake_requests_get):
        r_upd = client.post("/api/sheet/update_book", json={
            "sheet_type": "purchased",
            "local_first": True,
            "record_id": "bt_cov411",
            "book_key": "sample_book_02",
            "orig_title": "測試符號 ~範例書名~(02)",
            "orig_isbn": "",
            "updates": {
                "title": "測試符號 ~範例書名~(02)",
                "isbn": "9789861112223",
                "url": "https://www.books.com.tw/products/0010750956",
            },
        }).get_json()
        assert r_upd["ok"] is True
        assert r_upd.get("cover_refresh_queued") is True and r_upd.get("cover_job_id")
        # 等待 JobManager 背景封面刷新任務完成
        job_id = r_upd["cover_job_id"]
        job_res = {}
        for _ in range(40):
            jr = client.get(f"/api/jobs/{job_id}").get_json()
            if jr.get("ok") and (jr.get("job") or {}).get("status") in ("completed", "failed"):
                job_res = (jr.get("job") or {}).get("result") or {}
                break
            _t_wait.sleep(0.05)
        assert job_res.get("refreshed") is True
        assert str(job_res.get("local_cover_url") or "").startswith("/api/covers/isbn_9789861112223.webp?v=")
        assert old_ckey not in (st.get_kv("drip_cooldown") or {})

    # 3. 已手動鎖定封面後僅更改 ISBN（未換商品連結）-> 自動遷移本機 WebP 至新 ISBN 鍵不脫鉤
    r_upd2 = client.post("/api/sheet/update_book", json={
        "sheet_type": "purchased",
        "local_first": True,
        "record_id": "bt_cov411",
        "book_key": "sample_book_02",
        "orig_title": "測試符號 ~範例書名~(02)",
        "orig_isbn": "9789861112223",
        "updates": {
            "title": "測試符號 ~範例書名~(02)",
            "isbn": "9789869998887",
            "url": "https://www.books.com.tw/products/0010750956",
        },
    }).get_json()
    assert r_upd2["ok"] is True
    assert r_upd2["cover_refreshed"] is True
    assert r_upd2["cover_source"] == "migrated_custom"
    assert r_upd2["local_cover_url"].startswith("/api/covers/isbn_9789869998887.webp?v=")


def test_doujin_purge_cancelled_check_and_delete_protects_reordered(tmp_path, monkeypatch):
    """驗證 /api/doujin/purge_cancelled：精準偵測先前誤匯之取消書、保護同頁重訂有效商品、並寫入還原點後剔除。"""
    monkeypatch.setattr("core.paths.get_app_root", lambda: tmp_path)
    monkeypatch.setattr("core.paths.get_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr("core.paths.get_config_path", lambda: tmp_path / "config.json")
    monkeypatch.setattr("core.config.get_config_path", lambda: tmp_path / "config.json")
    monkeypatch.setattr("core.cover_vault.get_data_dir", lambda: tmp_path / "data")

    flask_app = app_module.create_app()
    client = flask_app.test_client()
    st = app_module.LocalStorage()
    st.set_kv("sheet_state", {
        "version": "4.1.1",
        "revision": 12,
        "purchased": [
            {
                "_row": 2, "購買日期": "2026-12-01", "書名": "誤匯取消同人本A", "社團": "社團甲",
                "書店來源": "Melonbooks", "連結": "https://www.melonbooks.co.jp/detail/detail.php?product_id=111001",
                "辨識鍵": "cancel_a", "系統ID": "bt_c1",
            },
            {
                "_row": 3, "購買日期": "2026-12-02", "書名": "重訂成功同人本B", "社團": "社團乙",
                "書店來源": "Melonbooks", "連結": "https://www.melonbooks.co.jp/detail/detail.php?product_id=111002",
                "辨識鍵": "reorder_b", "系統ID": "bt_c2",
            },
        ],
        "wishlist": [],
        "ebook_wishlist": [],
    })

    payload = {
        "items": [
            {"store": "Melonbooks", "product_id": "111001", "title": "誤匯取消同人本A", "url": "https://www.melonbooks.co.jp/detail/detail.php?product_id=111001"},
            {"store": "Melonbooks", "product_id": "111002", "title": "重訂成功同人本B", "url": "https://www.melonbooks.co.jp/detail/detail.php?product_id=111002"},
        ],
        "valid_product_ids": ["111002"],
        "check_only": True,
    }
    r_chk = client.post("/api/doujin/purge_cancelled", json=payload).get_json()
    assert r_chk["ok"] is True
    assert r_chk["matched_count"] == 1
    assert r_chk["matched"][0]["title"] == "誤匯取消同人本A"

    # 正式執行剔除：刪除 111001、保留重訂成功的 111002、且寫入還原中心
    payload["check_only"] = False
    r_del = client.post("/api/doujin/purge_cancelled", json=payload).get_json()
    assert r_del["ok"] is True
    assert r_del["deleted"] == 1
    assert r_del["undo_id"]
    rem = (st.get_kv("sheet_state") or {}).get("purchased") or []
    assert len(rem) == 1 and rem[0]["書名"] == "重訂成功同人本B"
    hist = st.get_kv("sheet_undo_history") or []
    assert len(hist) >= 1 and hist[0]["id"] == r_del["undo_id"]


def test_v420_orphan_covers_48h_schedule_and_rescue(tmp_path, monkeypatch):
    """v4.2.0：孤兒封面空書單防呆、48 小時排程登記、期間救回自動取消、逾時永久刪除。"""
    monkeypatch.setattr("core.cover_vault.get_data_dir", lambda: tmp_path / "data")
    png = _make_sample_png_bytes((50, 180, 90))
    p_used = save_cover_bytes(png, "isbn_9780000000001", overwrite=True)
    p_orphan = save_cover_bytes(png, "isbn_9780000000002", overwrite=True)
    assert p_used and p_orphan and p_orphan.exists()

    # 1. 安全防呆：active_keys 為空時不排程也不刪檔
    r_empty = reconcile_orphan_covers([], {}, grace_hours=48, now_ts=100000.0)
    assert r_empty["skipped"] is True and p_orphan.exists()

    # 2. 首次偵測孤兒封面 -> 進入 48 小時排程（不立刻刪）
    r1 = reconcile_orphan_covers(["isbn_9780000000001"], {}, grace_hours=48, now_ts=100000.0)
    assert r1["newly_scheduled"] == 1 and r1["deleted_count"] == 0 and p_orphan.exists()
    sched = r1["schedule_map"]

    # 3. 24 小時後仍在緩衝期（不刪）
    r2 = reconcile_orphan_covers(["isbn_9780000000001"], sched, grace_hours=48, now_ts=100000.0 + 24 * 3600)
    assert r2["deleted_count"] == 0 and r2["pending_count"] == 1 and p_orphan.exists()

    # 4. 期間若書被救回 -> 自動移出排程
    r_rescue = reconcile_orphan_covers(["isbn_9780000000001", "isbn_9780000000002"], sched, grace_hours=48, now_ts=100000.0 + 30 * 3600)
    assert r_rescue["rescued"] == 1 and r_rescue["pending_count"] == 0

    # 5. 重新排程後滿 48 小時 -> 自動刪除釋放空間
    r_re = reconcile_orphan_covers(["isbn_9780000000001"], {}, grace_hours=48, now_ts=200000.0)
    r_del = reconcile_orphan_covers(["isbn_9780000000001"], r_re["schedule_map"], grace_hours=48, now_ts=200000.0 + 49 * 3600)
    assert r_del["deleted_count"] == 1 and not p_orphan.exists() and p_used.exists()


def test_v420_normalize_subtitle_no_false_dup_and_search_group_key():
    """v4.2.0：本傳 vs 續篇副標同集數不再誤判紅字重複，且 all_books 每筆皆附帶 group_key 供搜尋頁忽略。"""
    state = {
        "purchased": [
            {"書名": "測試物語 (01)", "集數": "1", "版本": "普通版", "ISBN": ""},
            {"書名": "測試物語 (02)", "集數": "2", "版本": "普通版", "ISBN": ""},
            {"書名": "測試物語-after the end (01)", "集數": "1", "版本": "普通版", "ISBN": ""},
            {"書名": "測試物語-after the end (02)", "集數": "2", "版本": "普通版", "ISBN": ""},
        ],
        "wishlist": [],
        "ebook_wishlist": [],
    }
    res = find_similar_book_groups(state, include_wishlist=False)
    assert all(not b["is_dup"] for b in res["all_books"])
    assert all(b.get("group_key") for b in res["all_books"])


def test_v420_doujin_new_releases_baseline_auth_and_category_override(tmp_path, monkeypatch):
    """v4.2.0：同人社團新刊防初次轟炸基準線、登入狀態回報、藏書類別覆寫與批次整理忽略 API。"""
    monkeypatch.setattr("core.paths.get_app_root", lambda: tmp_path)
    monkeypatch.setattr("core.paths.get_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr("core.paths.get_config_path", lambda: tmp_path / "config.json")
    monkeypatch.setattr("core.config.get_config_path", lambda: tmp_path / "config.json")
    monkeypatch.setattr("core.cover_vault.get_data_dir", lambda: tmp_path / "data")

    flask_app = app_module.create_app()
    client = flask_app.test_client()

    # 登錄關注社團（v4.13.0：明確開啟白名單 notify_new_releases=True）
    client.post("/api/doujin/circles", json={"circle_name": "夜空工坊", "authors": ["夜空"], "melon_circle_id": "55501", "notify_new_releases": True})

    # 第 1 次掃描（建基準線，不觸發新刊通知）
    r1 = client.post("/api/doujin/works/ingest", json={
        "source": "scheduled_crawl",
        "works": [{"store": "melonbooks", "product_id": "800001", "title": "夜空舊刊1", "circle_name": "夜空工坊", "melon_circle_id": "55501"}]
    }).get_json()
    assert r1["ok"] is True and r1["new_releases_count"] == 0

    # 第 2 次掃描冒出全新 product_id -> 觸發新刊通知
    r2 = client.post("/api/doujin/works/ingest", json={
        "source": "scheduled_crawl",
        "works": [
            {"store": "melonbooks", "product_id": "800001", "title": "夜空舊刊1", "circle_name": "夜空工坊", "melon_circle_id": "55501"},
            {"store": "melonbooks", "product_id": "800002", "title": "夜空全新刊2", "circle_name": "夜空工坊", "melon_circle_id": "55501"},
        ]
    }).get_json()
    assert r2["ok"] is True and r2["new_releases_count"] == 1
    assert r2["new_releases"][0]["title"] == "夜空全新刊2"

    # 登入與 R18 狀態回報
    ra = client.post("/api/doujin/auth_status", json={"store": "melonbooks", "logged_in": True, "r18_ok": True, "reason": "正常"}).get_json()
    assert ra["ok"] is True and ra["store_auth"]["melonbooks"]["logged_in"] is True

    # overview 應同時包含新刊提醒與登入狀態
    ov = client.get("/api/doujin/overview").get_json()
    assert len(ov["new_releases"]) == 1 and ov["store_auth"]["melonbooks"]["r18_ok"] is True

    # 標記已看過新刊
    rd = client.post("/api/doujin/new_releases/dismiss", json={"key": "melonbooks::800002"}).get_json()
    assert rd["ok"] is True and rd["remaining"] == 0

    # 書架藏書類別手動覆寫
    rc = client.post("/api/books/category_override", json={"key": "bt_test1", "category": "novel"}).get_json()
    assert rc["ok"] is True and rc["book_category_overrides"]["bt_test1"] == "novel"

    # 批次整理精靈忽略 API
    rig = client.post("/api/sheet/normalize_ignore", json={
        "action": "add",
        "groups": [{"key": "grp_a", "label": "系列A", "book_count": 5, "dup_count": 0}],
    }).get_json()
    assert rig["ok"] is True and rig["added_count"] == 1


def test_v430_photo_recognizer_and_beta_photo_api(tmp_path, monkeypatch):
    """v4.3.0：[Beta] 拍照辨識三層解析、預設關閉 403 鎖定、開啟上傳辨識與實拍存封面、去識別化檢查。"""
    from core.config import get_sanitized_config
    from core.photo_recognizer import clean_ocr_to_search_queries, extract_isbn_candidates, recognize_book_photo

    # 1. 純規則解析測試
    isbns = extract_isbn_candidates("條碼 ISBN 978-626-400-123-4 與活動碼 4711289634416")
    assert "9786264001234" in isbns and "4711289634416" in isbns
    qs = clean_ocr_to_search_queries("台灣角川\n測試異世界物語 05\nNT$ 260\n作者甲")
    assert any("測試異世界物語" in q for q in qs)

    # 2. 去識別化必須遮罩 beta_photo.gemini_api_key 與 access_token
    san = get_sanitized_config({
        "beta_photo": {
            "enabled": True,
            "lan_enabled": True,
            "access_token": "SECRET_LAN_TOK_999",
            "gemini_api_key": "AIzaSyDEMO_SECRET_KEY_12345",
        }
    })
    assert "SECRET_LAN_TOK_999" not in str(san)
    assert "AIzaSyDEMO_SECRET_KEY_12345" not in str(san)

    # 3. Beta API 預設關閉回傳 403，開啟後可完整走完上傳 → 佇列 → 確認入庫並存成永久封面
    monkeypatch.setattr("core.paths.get_app_root", lambda: tmp_path)
    monkeypatch.setattr("core.paths.get_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr("core.paths.get_config_path", lambda: tmp_path / "config.json")
    monkeypatch.setattr("core.config.get_config_path", lambda: tmp_path / "config.json")
    monkeypatch.setattr("core.cover_vault.get_data_dir", lambda: tmp_path / "data")

    flask_app = app_module.create_app()
    client = flask_app.test_client()

    r_off = client.get("/api/beta/photo/status").get_json()
    assert r_off["ok"] is True and r_off["enabled"] is False
    assert client.get("/api/beta/photo/queue").status_code == 403
    assert client.post("/api/beta/photo/upload").status_code == 403

    # 啟用 Beta
    cfg = app_module.load_config()
    cfg["beta_photo"]["enabled"] = True
    app_module.save_config(cfg)

    r_on = client.get("/api/beta/photo/status").get_json()
    assert r_on["enabled"] is True and r_on["access_token"]

    fake_img = tmp_path / "sample.png"
    raw_png = _make_sample_png_bytes((40, 120, 220))
    fake_img.write_bytes(raw_png)
    with patch("core.photo_recognizer.run_windows_native_ocr", return_value={"ok": True, "text": "測試異世界物語 05\nISBN 9786264001234"}):
        rec = recognize_book_photo(fake_img, raw_png, ocr_lang="zh-Hant", gemini_api_key="")
        assert "Windows 原生 OCR" in (rec.get("engines_used") or [])
        assert rec["isbn"] == "9786264001234"

    class _FakeMod:
        @staticmethod
        def search_book(q, limit=6):
            return [{"title": "測試異世界物語 (05)", "author": "作者甲", "publisher": "台灣角川", "isbn": "9786264001234", "sale_price": 220}]

    class _FakeSc:
        enabled = True
        supports_search = True
        load_error = ""
        store_name = "誠品線上"
        module = _FakeMod

    with patch("app.recognize_book_photo", return_value={
        "ok": True, "engines_used": ["Windows 原生 OCR"], "ocr_text": "測試異世界物語 05",
        "isbn": "9786264001234", "queries": ["測試異世界物語 05"], "ai_meta": {},
    }), patch("app.load_external_scrapers", return_value=[_FakeSc()]), \
        patch("app.requests.get") as mock_req:
        mock_req.return_value.status_code = 404
        import io as _io
        r_up = client.post(
            "/api/beta/photo/upload",
            data={"file": (_io.BytesIO(_make_sample_png_bytes((90, 60, 180))), "book.png")},
            content_type="multipart/form-data",
        ).get_json()
        assert r_up["ok"] is True
        pid = r_up["item"]["id"]
        assert len(r_up["item"]["candidates"]) >= 1

    r_q = client.get("/api/beta/photo/queue").get_json()
    assert r_q["ok"] is True and len(r_q["items"]) == 1

    # 確認入庫並勾選實拍當封面
    r_cfm = client.post("/api/beta/photo/confirm", json={
        "id": pid,
        "destination": "purchased_physical",
        "use_photo_as_cover": True,
        "book": {"title": "測試異世界物語 (05)", "volume": "5", "edition": "普通版", "author": "作者甲", "publisher": "台灣角川", "isbn": "9786264001234"},
    }).get_json()
    assert r_cfm["ok"] is True
    assert r_cfm["saved_cover"].startswith("/api/covers/isbn_9786264001234.webp")
    assert len(client.get("/api/beta/photo/queue").get_json()["items"]) == 0


def test_v430_bookwalker_ebook_newbooks_ingest_and_cross_match(tmp_path, monkeypatch):
    """v4.3.0：BOOK☆WALKER 擴充套件同步電子新書（與實體新書跨載體比對＋新增獨立電子新書）與 CORS 驗證。"""
    monkeypatch.setattr("core.paths.get_app_root", lambda: tmp_path)
    monkeypatch.setattr("core.paths.get_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr("core.paths.get_config_path", lambda: tmp_path / "config.json")
    monkeypatch.setattr("core.config.get_config_path", lambda: tmp_path / "config.json")
    monkeypatch.setattr("core.cover_vault.get_data_dir", lambda: tmp_path / "data")

    flask_app = app_module.create_app()
    client = flask_app.test_client()
    st = app_module.LocalStorage()
    st.set_kv("latest_fetch", {
        "fetched_at": "2026-12-25 10:00:00",
        "raw_count": 1,
        "deduped_count": 1,
        "books": [
            {
                "book_key": "測試輕小說::v3::normal",
                "series_key": "測試輕小說",
                "series_name": "測試輕小說",
                "title": "測試輕小說 (03)",
                "volume_label": "3",
                "edition": "普通版",
                "publisher": "東立",
                "store": "博客來",
                "target_sheet": "physical",
                "publish_date": "2026-12-28",
            }
        ],
        "reports": [],
    })

    resp = client.post(
        "/api/books/ingest_ebook_newbooks",
        headers={"Origin": "https://www.bookwalker.com.tw"},
        json={
            "items": [
                {
                    "title": "測試輕小說 (03)",
                    "author": "作者甲",
                    "publisher": "東立",
                    "sale_price": 180,
                    "url": "https://www.bookwalker.com.tw/product/111111",
                    "category": "輕小說",
                    "store": "BOOK☆WALKER",
                },
                {
                    "title": "獨佔電子漫畫 (01)",
                    "author": "作者乙",
                    "publisher": "台灣角川",
                    "sale_price": 115,
                    "url": "https://www.bookwalker.com.tw/product/222222",
                    "category": "漫畫",
                    "store": "BOOK☆WALKER",
                },
            ]
        },
    )
    assert resp.status_code == 200
    assert resp.headers.get("Access-Control-Allow-Origin") == "https://www.bookwalker.com.tw"
    data = resp.get_json()
    assert data["ok"] is True
    assert data["matched_existing"] == 1
    assert data["added"] == 1

    saved_books = (st.get_kv("latest_fetch") or {}).get("books") or []
    assert len(saved_books) == 2
    phys = next(b for b in saved_books if b["store"] == "博客來")
    assert phys["has_ebook_release"] is True
    assert phys["ebook_url"] == "https://www.bookwalker.com.tw/product/111111"
    eb = next(b for b in saved_books if b["store"] == "BOOK☆WALKER")
    assert eb["target_sheet"] == "ebook" and eb["has_ebook_release"] is True

    # 驗證 manifest.json 含有 bookwalker 網域權限
    manifest = json.loads((ROOT / "browser_extension" / "manifest.json").read_text(encoding="utf-8"))
    hp = manifest.get("host_permissions") or []
    assert any("www.bookwalker.com.tw" in h for h in hp)
    assert any("member.bookwalker.com.tw" in h for h in hp)


def test_v431_dual_media_and_reset_purchased_physical(tmp_path, monkeypatch):
    """v4.3.1：實體+電子雙版本解析、方案 2.A 一鍵重設歷史已購為實體書（含還原點＋保留 BW）、BW 匯入回傳 upgraded_dual。"""
    from core.normalizer import extract_row_structured_fields

    # 1. 雙版本結構化欄位解析
    f_dual = extract_row_structured_fields({"書名": "測試雙版本 (01)", "載體類型": "實體+電子"})
    assert f_dual["media_type"] == "實體+電子"
    assert f_dual["is_dual"] is True and f_dual["is_physical"] is True and f_dual["is_ebook"] is True

    # 2. /api/sheet/reset_purchased_media 預覽與執行（方案 2.A）
    monkeypatch.setattr("core.paths.get_app_root", lambda: tmp_path)
    monkeypatch.setattr("core.paths.get_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr("core.paths.get_config_path", lambda: tmp_path / "config.json")
    monkeypatch.setattr("core.config.get_config_path", lambda: tmp_path / "config.json")
    monkeypatch.setattr("core.cover_vault.get_data_dir", lambda: tmp_path / "data")

    flask_app = app_module.create_app()
    client = flask_app.test_client()
    st = app_module.LocalStorage()
    st.set_kv("sheet_state", {
        "version": "4.3.1",
        "revision": 20,
        "purchased": [
            {"_row": 2, "書名": "角川舊實體書 (01)", "出版社": "台灣角川", "書店來源": "舊表匯入", "載體類型": "電子書", "備註": "書櫃A", "系統ID": "bt_p1"},
            {"_row": 3, "書名": "東立舊實體書 (01)", "出版社": "東立", "書店來源": "舊表匯入", "載體類型": "實體書", "備註": "", "系統ID": "bt_p2"},
            {"_row": 4, "書名": "BW已購電子書 (01)", "出版社": "台灣角川", "書店來源": "BOOK☆WALKER", "連結": "https://www.bookwalker.com.tw/product/999", "載體類型": "電子書", "備註": "", "系統ID": "bt_p3"},
        ],
        "wishlist": [],
        "ebook_wishlist": [],
    })

    r_pre = client.post("/api/sheet/reset_purchased_media", json={"preview_only": True, "preserve_bookwalker": True}).get_json()
    assert r_pre["ok"] is True
    assert r_pre["total"] == 3 and r_pre["will_reset"] == 1 and r_pre["already_physical"] == 1 and r_pre["will_preserve_bw"] == 1

    r_exec = client.post("/api/sheet/reset_purchased_media", json={"preview_only": False, "preserve_bookwalker": True}).get_json()
    assert r_exec["ok"] is True
    assert r_exec["updated"] == 1 and r_exec["preserved"] == 1 and r_exec["undo_id"]

    after_pur = (st.get_kv("sheet_state") or {}).get("purchased") or []
    assert after_pur[0]["載體類型"] == "實體書" and after_pur[0]["備註"] == "書櫃A"
    assert after_pur[1]["載體類型"] == "實體書"
    assert after_pur[2]["載體類型"] == "電子書"  # BW 來源完整保留

    # 3. 驗證前端與插件具備 1.A 與雙版本升級標記（v5.0.3 已移除過時的一次性 btn-reset-pur-physical 按鈕）
    html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    assert 'id="subtab-pur-dual"' in html and "media-pill-dual" in html
    assert 'id="btn-banner-copy-gas"' in html and 'id="btn-banner-verify-gas"' in html
    bw_js = (ROOT / "browser_extension" / "content_bookwalker.js").read_text(encoding="utf-8")
    assert "upgraded_dual" in bw_js


def test_v432_strict_gas_version_gate_blocks_writes_and_unlocks(tmp_path, monkeypatch):
    """v4.3.2（方案 A）：雲端 GAS 版本與主程式不符時全面攔截所有表單寫入（回 409），唯讀放行；更新版本並重驗後自動解鎖！"""
    from core.sync_engine import is_gas_version_exact_match

    assert is_gas_version_exact_match("4.10.0", "4.10.0") is True
    assert is_gas_version_exact_match("4.9.0", "4.10.0") is False
    assert is_gas_version_exact_match("4.2.0", "4.10.0") is False
    assert is_gas_version_exact_match("", "4.10.0") is False

    monkeypatch.setattr("core.paths.get_app_root", lambda: tmp_path)
    monkeypatch.setattr("core.paths.get_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr("core.paths.get_config_path", lambda: tmp_path / "config.json")
    monkeypatch.setattr("core.config.get_config_path", lambda: tmp_path / "config.json")
    monkeypatch.setattr("core.cover_vault.get_data_dir", lambda: tmp_path / "data")

    app_module.save_config({"gas_url": "https://example.invalid/exec"})
    flask_app = app_module.create_app()
    client = flask_app.test_client()
    st = app_module.LocalStorage()
    st.set_kv("sheet_state", {
        "version": "4.3.0",  # 故意設為舊版，與 4.3.4 不符！
        "revision": 30,
        "purchased": [{"_row": 2, "書名": "測試書 (01)", "載體類型": "電子書", "系統ID": "bt_lock1"}],
        "wishlist": [],
        "ebook_wishlist": [],
    })

    # 1. /api/sync/status 回報 gas_version_locked = True
    r_st = client.get("/api/sync/status").get_json()
    assert r_st["sync"]["gas_version_locked"] is True
    assert r_st["sync"]["sheet_version"] == "4.3.0"
    assert r_st["sync"]["expected_gas_version"] == "5.0.8"

    # 2. 所有寫入端點皆被 409 攔截，且本機快取資料完全沒被改動！
    for path, payload in (
        ("/api/sheet/update_book", {"sheet_type": "purchased", "record_id": "bt_lock1", "updates": {"title": "不該被改"}}),
        ("/api/sheet/delete_book", {"sheet_type": "purchased", "record_id": "bt_lock1", "title": "測試書 (01)"}),
        ("/api/sheet/reset_purchased_media", {"preview_only": False, "preserve_bookwalker": True}),
        ("/api/doujin/import_orders", {"source_kind": "bookwalker", "destination": "purchased", "items": [{"title": "新書"}]}),
        ("/api/books/submit", {"books": [{"title": "新書"}]}),
    ):
        resp = client.post(path, json=payload)
        assert resp.status_code == 409, f"{path} 應回傳 409 但得到 {resp.status_code}"
        j = resp.get_json()
        assert j["ok"] is False and j["gas_version_mismatch"] is True
        assert j["cloud_gas_version"] == "4.3.0" and j["expected_gas_version"] == "5.0.8"

    # 確認測試書未被任何寫入汙染
    assert (st.get_kv("sheet_state") or {})["purchased"][0]["載體類型"] == "電子書"

    # 3. 唯讀預覽（preview_only=True）與查詢不受鎖定影響
    r_pre = client.post("/api/sheet/reset_purchased_media", json={"preview_only": True}).get_json()
    assert r_pre["ok"] is True and r_pre["will_reset"] == 1

    # 4. 使用者在 Apps Script 升級為 4.3.4 後點「重驗版本解鎖」-> 自動解鎖放行！
    class _FakeGas432:
        def is_configured(self): return True
        def check_revision(self): return {"ok": True, "version": "5.0.8", "revision": 31}
        def reset_purchased_media(self, preserve_bookwalker=True): return {"updated": 1, "preserved": 0, "revision": 32}

    monkeypatch.setattr(app_module, "GasClient", lambda *a, **kw: _FakeGas432())
    r_ver = client.post("/api/gas/verify_version").get_json()
    assert r_ver["ok"] is True and r_ver["matched"] is True and r_ver["locked"] is False

    # 解鎖後寫入順利放行！
    r_ok = client.post("/api/sheet/reset_purchased_media", json={"preview_only": False, "preserve_bookwalker": True})
    assert r_ok.status_code == 200 and r_ok.get_json()["ok"] is True


def test_v432_bookwalker_enrichment_preserves_price_and_fixes_placeholder_pub():
    """v4.3.2：BOOK☆WALKER 匯入書補齊空白資訊時，假出版社 BOOK☆WALKER 應被替換為真正出版社，且絕不覆蓋 BW 價錢與連結。"""
    from core.models import BookItem
    from core.organizer import _apply_enrichment

    bw_book = BookItem.from_raw(
        {
            "title": "測試電子輕小說 (03)",
            "publisher": "BOOK☆WALKER",
            "list_price": 175,
            "sale_price": 175,
            "store": "BOOK☆WALKER",
            "url": "https://www.bookwalker.com.tw/product/555666",
            "target_sheet": "ebook",
        },
        default_store="BOOK☆WALKER",
    )
    _apply_enrichment(
        bw_book,
        {
            "author": "測試作者",
            "publisher": "台灣角川",
            "publish_date": "2026-12-20",
            "list_price": 260,  # 實體定價較高，絕不覆蓋 BW 電子書價格
            "sale_price": 221,
            "store": "誠品線上",
            "url": "https://www.eslite.com/product/999",
            "isbn": "9786264009999",
        },
    )
    assert bw_book.publisher == "台灣角川"
    assert bw_book.author == "測試作者"
    assert bw_book.publish_date == "2026-12-20"
    assert bw_book.isbn == "9786264009999"
    assert bw_book.list_price == 175 and bw_book.sale_price == 175
    assert bw_book.store == "BOOK☆WALKER"
    assert bw_book.url == "https://www.bookwalker.com.tw/product/555666"
