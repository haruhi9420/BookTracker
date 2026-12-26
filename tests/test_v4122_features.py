"""v4.12.2 單元測試：
1. 書架自訂系列代表封面（POST /api/books/series_cover ＋ 設定可攜白名單）
2. Discord 速報→瀏覽器伴侶套件補全博客來商品詳情（ext_pending_enrich / ext_apply_enrich）
3. 統一「博客來」書源健康判定（未設 Discord 靜默跳過；直爬 0 筆但近期插件同步或 Discord 有資料即綠燈）
4. 手機端封面直連 no-referrer、Magic-byte 放行、updateMobileIndexCoverUrls_ 版本遞增與前端／套件靜態標記
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from core.config import DEFAULT_CONFIG, PORTABLE_RULE_KEYS
from core.storage import LocalStorage

REPO_ROOT = Path(__file__).resolve().parent.parent


def _patch_tmp_env(tmp_path, monkeypatch, app_mod):
    (tmp_path / "data").mkdir(parents=True, exist_ok=True)
    (tmp_path / "logs").mkdir(parents=True, exist_ok=True)
    cfg_file = tmp_path / "config.json"
    if not cfg_file.exists():
        cfg_file.write_text("{}", encoding="utf-8")
    monkeypatch.setattr("core.paths.get_app_root", lambda: tmp_path)
    monkeypatch.setattr("core.paths.get_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr("core.paths.get_logs_dir", lambda: tmp_path / "logs")
    monkeypatch.setattr("core.paths.get_config_path", lambda: cfg_file)
    monkeypatch.setattr("core.config.get_config_path", lambda: cfg_file)
    monkeypatch.setattr("core.storage.get_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr(app_mod, "get_app_root", lambda: tmp_path)
    monkeypatch.setattr(app_mod, "get_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr(app_mod, "get_logs_dir", lambda: tmp_path / "logs")


def test_v4122_series_cover_override_api(tmp_path, monkeypatch):
    import app as app_mod

    assert "series_cover_overrides" in DEFAULT_CONFIG
    assert "series_cover_overrides" in PORTABLE_RULE_KEYS

    _patch_tmp_env(tmp_path, monkeypatch, app_mod)
    flask_app = app_mod.create_app()
    client = flask_app.test_client()

    r_set = client.post(
        "/api/books/series_cover",
        json={
            "series_name": "星海物語",
            "book_uid": "bt_vol_03",
            "cover_key": "ck_03",
            "cover_url": "https://example.invalid/vol3.jpg",
        },
    )
    assert r_set.status_code == 200
    d_set = r_set.get_json()
    assert d_set["ok"] is True
    assert d_set["series_cover_overrides"]["星海物語"]["book_uid"] == "bt_vol_03"
    assert d_set["series_cover_overrides"]["星海物語"]["cover_url"] == "https://example.invalid/vol3.jpg"

    # clear=True 還原預設代表封面
    r_clr = client.post(
        "/api/books/series_cover",
        json={"series_name": "星海物語", "clear": True},
    )
    assert r_clr.status_code == 200
    assert r_clr.get_json()["series_cover_overrides"] == {}


def test_v4122_discord_ext_enrichment_pipeline(tmp_path, monkeypatch):
    import app as app_mod

    _patch_tmp_env(tmp_path, monkeypatch, app_mod)
    st = LocalStorage(tmp_path / "data" / "booktracker.db")
    st.set_kv(
        "latest_fetch",
        {
            "fetched_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "books": [
                {
                    "book_key": "test_dc_001",
                    "title": "蒼穹旅團 (05)",
                    "store": "博客來",
                    "from_discord": True,
                    "url": "https://www.books.com.tw/products/0010999888",
                    "isbn": "",
                    "author": "",
                    "publisher": "",
                    "publish_date": "",
                    "list_price": None,
                    "sale_price": None,
                    "image_url": "",
                },
                {
                    "book_key": "test_done_002",
                    "title": "完整新書 (01)",
                    "store": "博客來",
                    "from_discord": False,
                    "url": "https://www.books.com.tw/products/0010999777",
                    "isbn": "9786261234567",
                    "author": "測試作家",
                    "publisher": "東立",
                    "publish_date": "2026-12-20",
                    "list_price": 150,
                    "sale_price": 130,
                    "image_url": "https://example.invalid/c.jpg",
                },
            ],
            "reports": [],
        },
    )

    flask_app = app_mod.create_app()
    client = flask_app.test_client()

    # 1. 取得待補全清單（應僅回傳缺資訊的 Discord 博客來商品）
    r_pend = client.get("/api/books/ext_pending_enrich?limit=10")
    assert r_pend.status_code == 200
    pend = r_pend.get_json()
    assert pend["ok"] is True
    assert len(pend["items"]) == 1
    assert pend["items"][0]["book_key"] == "test_dc_001"
    assert pend["items"][0]["url"] == "https://www.books.com.tw/products/0010999888"

    # 2. 模擬瀏覽器伴侶套件補回完整詳細資料
    r_app = client.post(
        "/api/books/ext_apply_enrich",
        json={
            "items": [
                {
                    "book_key": "test_dc_001",
                    "url": "https://www.books.com.tw/products/0010999888",
                    "isbn": "9786269876543",
                    "author": "星野遙",
                    "publisher": "台灣角川",
                    "publish_date": "2026-12-25",
                    "list_price": 260,
                    "sale_price": 205,
                    "image_url": "https://im1.book.com.tw/image/getImage?i=https://www.books.com.tw/img/001/099/98/0010999888.jpg",
                }
            ]
        },
    )
    assert r_app.status_code == 200
    d_app = r_app.get_json()
    assert d_app["ok"] is True and d_app["enriched"] == 1

    latest_after = st.get_kv("latest_fetch") or {}
    b0 = next(b for b in latest_after["books"] if b["book_key"] == "test_dc_001")
    assert b0["isbn"] == "9786269876543"
    assert b0["author"] == "星野遙"
    assert b0["publisher"] == "台灣角川"
    assert b0["publish_date"] == "2026-12-25"
    assert b0["list_price"] == 260
    assert b0["sale_price"] == 205
    assert "0010999888.jpg" in b0["image_url"]

    # 補完後再查待補清單應為空
    assert client.get("/api/books/ext_pending_enrich?limit=10").get_json()["items"] == []


def test_v4122_unified_books_source_health_and_silent_discord_skip(tmp_path, monkeypatch):
    """未設 Discord 時靜默跳過；直爬 0 筆（Cloudflare）但近期瀏覽器套件有同步時，合併為單一綠燈「博客來」書源。"""
    import types
    import app as app_mod

    _patch_tmp_env(tmp_path, monkeypatch, app_mod)
    st = LocalStorage(tmp_path / "data" / "booktracker.db")
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    st.set_kv("ext_books_sync_meta", {"synced_at": now_str, "count": 12})
    st.set_kv(
        "latest_fetch",
        {
            "fetched_at": now_str,
            "books": [
                {
                    "title": "套件同步新書 (01)",
                    "store": "博客來",
                    "category": "輕小說",
                    "publisher": "東立",
                    "publish_date": "2026-12-24",
                    "url": "https://www.books.com.tw/products/0010888001",
                }
            ],
            "reports": [],
        },
    )

    fake_books_mod = types.SimpleNamespace(
        fetch_new_books=lambda **kw: {"books": [], "warning": "Cloudflare 驗證"}
    )
    fake_discord_mod = types.SimpleNamespace(
        fetch_new_books=lambda **kw: (_ for _ in ()).throw(AssertionError("未設定時不應呼叫 Discord"))
    )
    fake_eslite_mod = types.SimpleNamespace(
        fetch_new_books=lambda **kw: {
            "books": [{"title": "誠品新書 (01)", "store": "誠品線上", "publisher": "台灣角川", "publish_date": "2026-12-25"}]
        }
    )

    fake_scrapers = [
        types.SimpleNamespace(store_id="books", store_name="博客來", enabled=True, load_error="", module=fake_books_mod),
        types.SimpleNamespace(store_id="discord_books", store_name="博客來 (Discord 速報)", enabled=True, load_error="", module=fake_discord_mod),
        types.SimpleNamespace(store_id="eslite", store_name="誠品線上", enabled=True, load_error="", module=fake_eslite_mod),
    ]
    monkeypatch.setattr(app_mod, "load_external_scrapers", lambda *a, **kw: fake_scrapers)

    flask_app = app_mod.create_app()
    client = flask_app.test_client()
    r = client.post("/api/fetch")
    assert r.status_code == 200
    data = r.get_json()
    reps = data.get("reports") or []
    # 不得出現獨立的 discord_books 項目，且博客來應因近期套件同步呈綠燈 ok！
    assert all(rep.get("store_id") != "discord_books" for rep in reps)
    bkl_rep = next(rep for rep in reps if rep.get("store_id") == "books")
    assert bkl_rep["store_name"] == "博客來"
    assert bkl_rep["status"] == "ok"
    assert "瀏覽器套件" in (bkl_rep.get("warning") or "")
    assert any(b.get("title") == "套件同步新書 (01)" for b in data.get("books") or [])


def test_v4122_static_mobile_web_and_extension_markers():
    gas_src = (REPO_ROOT / "gas" / "Code.gs").read_text(encoding="utf-8")
    for token in (
        'const GAS_VERSION = "4.12.4";',
        "referrerpolicy='no-referrer'",
        "series_cover_overrides",
        "_seriesCovOv",
        "1572864",
        "(b0 === 0xff && b1 === 0xd8",
        "PROP_MOBILE_INDEX_REV",
    ):
        assert token in gas_src, f"gas/Code.gs 缺少 v4.12.2 標記：{token}"

    # 確認 updateMobileIndexCoverUrls_ 內已加上 bumpSheetRevision_()
    u_start = gas_src.index("function updateMobileIndexCoverUrls_(")
    u_chunk = gas_src[u_start : u_start + 1800]
    assert "bumpSheetRevision_()" in u_chunk

    html_src = (REPO_ROOT / "web" / "index.html").read_text(encoding="utf-8")
    for token in (
        "v4.12.4",
        'html[data-theme="light"] .legend-chip { background: var(--panel);',
        'id="filter-stale-days"',
        'id="input-stale-days-custom"',
        'id="chk-show-stale"',
        "bt_nb_stale_pref_v1",
        "setShelfSeriesCover",
        "ssm-set-cov-btn",
    ):
        assert token in html_src, f"web/index.html 缺少 v4.12.2 標記：{token}"
    assert 'id="btn-sync-discord"' not in html_src
    assert 'id="filter-store"' not in html_src

    manifest = json.loads((REPO_ROOT / "browser_extension" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["version"] == "4.12.3"
    bg_js = (REPO_ROOT / "browser_extension" / "background.js").read_text(encoding="utf-8")
    for token in (
        "enrichPendingBooksComFromBrowser",
        "runBooksComBackgroundPipeline",
        "bt_books_list_sync_ts",
        "bt_books_cf_blocked_ts",
        "skipEnrich: true",
        "/api/books/ext_pending_enrich",
        "/api/books/ext_apply_enrich",
    ):
        assert token in bg_js, f"background.js 缺少 v4.12.2/v4.12.3 標記：{token}"


def test_v4123_option_a_enrichment_and_two_stage_list_sync_signal(tmp_path, monkeypatch):
    """v4.12.3：選項 A 僅補核心欄位（不因僅缺 list_price 查單頁）、缺基本顯示資訊優先於僅缺 ISBN，且精準回報 needs_list_sync。"""
    from datetime import timedelta
    import app as app_mod

    _patch_tmp_env(tmp_path, monkeypatch, app_mod)
    st = LocalStorage(tmp_path / "data" / "booktracker.db")
    now = datetime.now()
    t_fetch = (now - timedelta(minutes=5)).strftime("%Y-%m-%d %H:%M:%S")
    t_ext_old = (now - timedelta(minutes=30)).strftime("%Y-%m-%d %H:%M:%S")
    t_ext_fresh = now.strftime("%Y-%m-%d %H:%M:%S")

    st.set_kv(
        "latest_fetch",
        {
            "fetched_at": t_fetch,
            "books": [
                # 1. 僅缺 list_price，但作者/出版社/出版日/封面/ISBN 全齊 → 選項 A 必須跳過不查！
                {
                    "book_key": "bk_no_listprice",
                    "title": "只缺定價書 (01)",
                    "store": "博客來",
                    "url": "https://www.books.com.tw/products/0010700001",
                    "isbn": "9786261000001",
                    "author": "作者甲",
                    "publisher": "東立",
                    "publish_date": "2026-12-20",
                    "list_price": None,
                    "sale_price": 130,
                    "image_url": "https://example.invalid/1.jpg",
                },
                # 2. 列表頁已有作者/出版社/出版日/封面，僅缺 ISBN → 排在次順位 isbn_only
                {
                    "book_key": "bk_isbn_only",
                    "title": "列表已齊缺ISBN (02)",
                    "store": "博客來",
                    "url": "https://www.books.com.tw/products/0010700002",
                    "isbn": "",
                    "author": "作者乙",
                    "publisher": "台灣角川",
                    "publish_date": "2026-12-21",
                    "list_price": None,
                    "sale_price": 200,
                    "image_url": "https://example.invalid/2.jpg",
                },
                # 3. Discord 速報缺作者與出版社 → 排在最高優先 core
                {
                    "book_key": "bk_core_missing",
                    "title": "Discord殘缺速報 (03)",
                    "store": "博客來",
                    "from_discord": True,
                    "url": "https://www.books.com.tw/products/0010700003",
                    "isbn": "",
                    "author": "",
                    "publisher": "",
                    "publish_date": "",
                    "list_price": None,
                    "sale_price": 190,
                    "image_url": "",
                },
            ],
            "reports": [],
        },
    )

    flask_app = app_mod.create_app()
    client = flask_app.test_client()

    # 情境 A：ext_books_sync_meta 比 latest_fetch 舊 → needs_list_sync 必為 True
    st.set_kv("ext_books_sync_meta", {"synced_at": t_ext_old, "count": 10})
    r1 = client.get("/api/books/ext_pending_enrich?limit=10").get_json()
    assert r1["ok"] is True
    assert r1["needs_list_sync"] is True
    keys = [x["book_key"] for x in r1["items"]]
    assert "bk_no_listprice" not in keys
    assert keys == ["bk_core_missing", "bk_isbn_only"]
    assert r1["items"][0]["priority"] == "core"
    assert r1["items"][1]["priority"] == "isbn_only"

    # 情境 B：列表剛同步完（新於 latest_fetch 且 < 2 小時）→ needs_list_sync 必為 False
    st.set_kv("ext_books_sync_meta", {"synced_at": t_ext_fresh, "count": 20})
    r2 = client.get("/api/books/ext_pending_enrich?limit=10").get_json()
    assert r2["needs_list_sync"] is False

    # 情境 C：距離上次列表同步已超過 2 小時 → needs_list_sync 必為 True
    t_ext_2h = (now - timedelta(hours=2, minutes=5)).strftime("%Y-%m-%d %H:%M:%S")
    st.set_kv("ext_books_sync_meta", {"synced_at": t_ext_2h, "count": 20})
    r3 = client.get("/api/books/ext_pending_enrich?limit=10").get_json()
    assert r3["needs_list_sync"] is True


def test_v4124_normalize_completed_toggle_series_done_and_mobile_fixes(tmp_path, monkeypatch):
    """v4.12.4：整理精靈步驟 2/3 完結標記（支援明確勾選與取消）＋系列自動完結連動＋手機封面縮圖/LRU/7 項修復驗證。"""
    import app as app_mod
    from core.analytics import find_similar_book_groups

    _patch_tmp_env(tmp_path, monkeypatch, app_mod)
    st = LocalStorage(tmp_path / "data" / "booktracker.db")
    seed_state = {
        "version": "4.12.4",
        "revision": 60,
        "purchased": [
            {
                "_row": 2,
                "書名": "星辰物語 05",
                "系列名": "星辰物語",
                "集數": "5",
                "版本": "普通版",
                "出版社": "東立",
                "載體類型": "實體書",
                "完結": "",
                "ISBN": "9786265550005",
                "辨識鍵": "star::5",
                "系統ID": "bt_st5",
            },
            {
                "_row": 3,
                "書名": "星辰物語 04 完結誤標",
                "系列名": "星辰物語",
                "集數": "4",
                "版本": "普通版",
                "出版社": "東立",
                "載體類型": "實體書",
                "完結": "是",
                "ISBN": "9786265550004",
                "辨識鍵": "star::4",
                "系統ID": "bt_st4",
            },
        ],
        "wishlist": [],
        "ebook_wishlist": [],
        "tracked": [],
    }
    st.set_kv("sheet_state", seed_state)

    # 1. find_similar_book_groups 應回傳 orig_completed 與 is_completed
    cand = find_similar_book_groups(seed_state, include_wishlist=False)
    by_id = {b["record_id"]: b for b in cand["all_books"]}
    assert by_id["bt_st5"]["orig_completed"] == "" and by_id["bt_st5"]["is_completed"] is False
    assert by_id["bt_st4"]["orig_completed"] == "是" and by_id["bt_st4"]["is_completed"] is True

    # 2. /api/sheet/normalize_books 支援明確標記完結、明確取消完結，以及自動連動追蹤系列為 completed
    class _FakeGas4124:
        def is_configured(self): return True
        def check_revision(self): return {"ok": True, "version": "4.12.4", "revision": 60}
        def batch_update_books(self, items): return {"ok": True, "updated": len(items), "revision": 61}
        def sync_tracked_series(self, tracked_list): return {"ok": True, "revision": 62}
        def save_settings_backup(self, payload): return {"ok": True}

    monkeypatch.setattr(app_mod, "GasClient", lambda *a, **kw: _FakeGas4124())
    flask_app = app_mod.create_app()
    client = flask_app.test_client()

    resp = client.post(
        "/api/sheet/normalize_books",
        json={
            "items": [
                {
                    "sheet_type": "purchased",
                    "row_num": 2,
                    "orig_title": "星辰物語 05",
                    "orig_isbn": "9786265550005",
                    "book_key": "star::5",
                    "new_title": "星辰物語 (05)",
                    "new_volume_label": "5",
                    "new_edition": "普通版",
                    "new_series": "星辰物語",
                    "completed_book": "是",
                },
                {
                    "sheet_type": "purchased",
                    "row_num": 3,
                    "orig_title": "星辰物語 04 完結誤標",
                    "orig_isbn": "9786265550004",
                    "book_key": "star::4",
                    "new_title": "星辰物語 (04)",
                    "new_volume_label": "4",
                    "new_edition": "普通版",
                    "new_series": "星辰物語",
                    "completed_book": "",
                },
            ],
            "delete_items": [],
            "mark_series_completed": True,
            "completed_series_name": "星辰物語",
            "sync_tracked": True,
        },
    )
    assert resp.status_code == 200
    d = resp.get_json()
    assert d["ok"] is True
    assert d["marked_series_completed"] == "星辰物語"
    assert d["series_statuses"]["星辰物語"] == "completed"

    after_pur = (st.get_kv("sheet_state") or {})["purchased"]
    r5 = next(r for r in after_pur if r["系統ID"] == "bt_st5")
    r4 = next(r for r in after_pur if r["系統ID"] == "bt_st4")
    assert r5["書名"] == "星辰物語 (05)" and r5["完結"] == "是"
    # 使用者明確取消完結時，絕不可被原書名「完結誤標」覆蓋回「是」！
    assert r4["書名"] == "星辰物語 (04)" and r4["完結"] == ""

    # 3. 驗證前端與手機端 v4.12.4 關鍵標記
    html_src = (REPO_ROOT / "web" / "index.html").read_text(encoding="utf-8")
    for token in (
        "v4.12.4",
        "toggleNbRowCompleted",
        "toggleNbStep3Completed",
        "chk-nb-mark-series-completed",
        "nb-series-done-banner",
    ):
        assert token in html_src, f"web/index.html 缺少 v4.12.4 標記：{token}"

    gas_src = (REPO_ROOT / "gas" / "Code.gs").read_text(encoding="utf-8")
    for token in (
        'const GAS_VERSION = "4.12.4";',
        "_compressDataUrlToThumb",
        "enableMobileCoversQuick",
        "refreshMobileShelfCovBar",
        "_findLiveMobileRow",
        "fmtDualCurrencyMob(sumNtd,sumJpy)",
        "id='add-cat'",
        "id='add-signed'",
        "id='add-completed'",
        "id='mpur-cov-bar'",
    ):
        assert token in gas_src, f"gas/Code.gs 缺少 v4.12.4 標記：{token}"
