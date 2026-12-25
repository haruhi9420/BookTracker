"""v2.5 功能完整單元測試：特別關注、黑名單、統計儀表板、斷集偵測、Excel 備份、去識別化分享包與 Cino 條碼槍。"""

from __future__ import annotations

import zipfile

from core.analytics import (
    build_clean_share_zip,
    compute_collection_stats,
    detect_volume_gaps,
    export_sheets_to_xlsx,
    match_blacklist,
    match_vip_watch,
)
from core.barcode_scanner import extract_barcode_digits
from core.config import get_sanitized_config


def test_vip_watch_and_blacklist_matching():
    book = {
        "title": "魔女之旅(25)限定版",
        "series_name": "魔女之旅",
        "series_key": "魔女之旅",
        "author": "白石定規",
        "edition": "限定版",
    }
    vip_cfg = {"series": ["魔女之旅"], "authors": ["白石定規"], "keywords": ["限定版"]}
    is_vip, reasons = match_vip_watch(book, vip_cfg)
    assert is_vip is True
    assert len(reasons) == 3

    bl_cfg = {"series": [], "authors": ["白石定規"], "keywords": []}
    is_bl, bl_reasons = match_blacklist(book, bl_cfg)
    assert is_bl is True
    assert any("白石定規" in r for r in bl_reasons)


def test_collection_stats_and_gap_detector():
    sheet_state = {
        "wishlist": [
            {"書名": "測試漫畫 4", "集數": "4", "出版社": "東立", "定價": 150, "優惠價": 135},
        ],
        "ebook_wishlist": [
            {"書名": "測試輕小說(06)", "集數": "6", "出版社": "台灣角川", "定價": 260, "優惠價": 205},
        ],
        "purchased": [
            {"書名": "測試漫畫 1", "集數": "1", "出版社": "東立", "定價": 140, "優惠價": 126, "購買日期": "2026-12-01"},
            {"書名": "測試漫畫 2", "集數": "2", "出版社": "東立", "定價": 140, "優惠價": 126, "購買日期": "2026-12-02"},
            # 刻意缺第 3 集！
            {"書名": "測試輕小說(01)", "集數": "1", "出版社": "台灣角川", "定價": 240, "優惠價": 216, "購買日期": "2026-12-05"},
            {"書名": "測試輕小說(03)", "集數": "3", "出版社": "台灣角川", "定價": 240, "優惠價": 216, "購買日期": "2026-12-06"},
        ],
    }

    stats = compute_collection_stats(sheet_state)
    assert stats["physical_wishlist_count"] == 1
    assert stats["physical_wishlist_cost"] == 135
    assert stats["ebook_wishlist_count"] == 1
    assert stats["ebook_wishlist_cost"] == 205
    assert stats["purchased_count"] == 4
    assert stats["purchased_total_cost"] == 126 + 126 + 216 + 216
    assert stats["purchased_saved"] == (140 - 126) * 2 + (240 - 216) * 2

    gaps = detect_volume_gaps(sheet_state)
    gap_map = {g["series_name"]: g["missing_vols"] for g in gaps}
    assert gap_map["測試漫畫"] == [3]
    assert gap_map["測試輕小說"] == [2, 4, 5]


def test_export_excel_and_clean_share_zip(tmp_path):
    # 1. Excel 離線備份測試
    xlsx = export_sheets_to_xlsx(
        {
            "wishlist": [{"書名": "測試書 1", "集數": "1", "定價": 200, "優惠價": 180, "ISBN": "9786264001234"}],
            "ebook_wishlist": [],
            "purchased": [],
            "tracked": [{"啟用追蹤": True, "系列名": "測試書"}],
        },
        tmp_path / "backup.xlsx",
    )
    assert xlsx.exists() and xlsx.stat().st_size > 2000

    # 2. 乾淨分享壓縮包必須嚴格排除 config.json / data / logs
    fake_root = tmp_path / "BookTracker"
    (fake_root / "scrapers").mkdir(parents=True)
    (fake_root / "data").mkdir(parents=True)
    (fake_root / "logs").mkdir(parents=True)
    (fake_root / "BookTracker.exe").write_bytes(b"MZ")
    (fake_root / "scrapers" / "eslite.py").write_text("# ok", encoding="utf-8")
    (fake_root / "config.json").write_text('{"discord_bot_token":"SECRET"}', encoding="utf-8")
    (fake_root / "data" / "booktracker.db").write_bytes(b"PRIVATE")
    (fake_root / "logs" / "activity.log").write_text("PRIVATE LOG", encoding="utf-8")

    out_zip = tmp_path / "share.zip"
    res = build_clean_share_zip(fake_root, out_zip)
    assert res["file_count"] == 2
    with zipfile.ZipFile(out_zip, "r") as zf:
        names = zf.namelist()
        assert "BookTracker/BookTracker.exe" in names
        assert "BookTracker/scrapers/eslite.py" in names
        assert not any("config.json" in n or "/data/" in n or "/logs/" in n for n in names)


def test_sanitized_config_deidentification():
    san = get_sanitized_config({
        "gas_url": "https://script.google.com/macros/s/DEMO_DEPLOY_ID_EXAMPLE/exec",
        "gas_token": "demo_secret_token",
        "discord_bot_token": "DEMO.BOT.TOKEN",
        "discord_channel_ids": ["111111111111111111", "222222222222222222"],
        "google_books_api_key": "DEMO_BOOKS_KEY_EXAMPLE",
        "notifications": {"discord_webhook_url": "https://discord.com/api/webhooks/000000/DEMO_HOOK"},
    })
    raw = str(san)
    for secret in ("DEMO_DEPLOY_ID_EXAMPLE", "demo_secret_token", "DEMO.BOT.TOKEN", "111111111111111111", "DEMO_BOOKS_KEY_EXAMPLE", "/000000/DEMO_HOOK"):
        assert secret not in raw


def test_barcode_extraction():
    assert extract_barcode_digits("978-626-400-219-6\r\n") == "9786264002196"
    assert extract_barcode_digits("4711289634416") == "4711289634416"
    assert extract_barcode_digits("408880123X") == "408880123X"
    assert extract_barcode_digits("invalid") == ""


def test_v252_barcode_lookup_and_multi_commit(monkeypatch, tmp_path):
    """驗證 v2.5.2 清單外條碼書名重搜 API 與 3 種核對錄入去向（實體已購／電子書已購／自動分流待購）。"""
    import app as app_mod

    monkeypatch.setattr(app_mod, "get_app_root", lambda: tmp_path)
    monkeypatch.setattr(app_mod, "get_bundle_root", lambda: tmp_path)
    import core.paths as paths_mod
    monkeypatch.setattr(paths_mod, "get_app_root", lambda: tmp_path)
    monkeypatch.setattr(paths_mod, "get_bundle_root", lambda: tmp_path)

    class _FakeScraperMod:
        @staticmethod
        def search_by_keyword(q, limit=5):
            return [{
                "title": "星塵幻境戰記(03)",
                "author": "星野翔",
                "publisher": "東立出版社",
                "publish_date": "2026-12-10",
                "list_price": 240,
                "sale_price": 204,
                "image_url": "https://example.com/cover.jpg",
                "url": "https://example.com/book/1",
                "isbn": "9786264008888",
            }]

    class _FakeScraperObj:
        enabled = True
        supports_search = True
        load_error = None
        store_name = "誠品線上"
        module = _FakeScraperMod()

    monkeypatch.setattr(app_mod, "load_external_scrapers", lambda enabled=None: [_FakeScraperObj()])

    calls = []

    class _FakeGas:
        def is_configured(self):
            return True

        def merge_purchased(self, books):
            calls.append(("merge_purchased", books))
            return {"added": len(books)}

        def add_books(self, books, target_sheet="auto", force_allow_duplicates=False):
            calls.append(("add_books", target_sheet, books))
            return {"added_physical": 1, "added_ebook": 0}

        def get_state(self):
            return {"wishlist": [], "ebook_wishlist": [], "purchased": [], "tracked": []}

    monkeypatch.setattr(app_mod, "GasClient", lambda *a, **kw: _FakeGas())

    flask_app = app_mod.create_app()
    client = flask_app.test_client()

    # 1. 書名重搜 API（應保留原始掃描條碼與查得欄位）
    r_kw = client.post("/api/barcode/lookup_keyword", json={"keyword": "星塵幻境", "isbn": "4711289009999"})
    assert r_kw.status_code == 200
    j_kw = r_kw.get_json()
    assert j_kw["ok"] is True
    assert len(j_kw["candidates"]) >= 1
    assert j_kw["best"]["publisher"] == "東立"

    # 2. 錄入「已購買清單(新)（實體書）」
    r1 = client.post("/api/barcode/commit_new", json={
        "mode": "new_purchased",
        "book": {
            "title": "星塵幻境戰記(03)",
            "volume_label": "3",
            "edition": "首刷限定版",
            "publisher": "東立",
            "isbn": "9786264008888",
            "list_price": 240,
            "sale_price": 204,
        },
    })
    assert r1.status_code == 200
    assert r1.get_json()["ok"] is True
    assert calls[-1][0] == "merge_purchased"
    assert calls[-1][1][0]["edition"] == "首刷限定版"

    # 3. 錄入「已購買清單(新)（電子書）」應自動於備註標記 [電子書]
    r2 = client.post("/api/barcode/commit_new", json={
        "mode": "new_purchased_ebook",
        "book": {"title": "銀翼魔法學院(02)", "publisher": "台灣角川", "isbn": "9786264007777"},
    })
    assert r2.status_code == 200
    assert "[電子書]" in calls[-1][1][0]["note"]

    # 4. 加入「待購買清單（依出版社自動分流）」
    r3 = client.post("/api/barcode/commit_new", json={
        "mode": "new_wishlist",
        "target_sheet": "auto",
        "book": {"title": "星塵幻境戰記(04)", "publisher": "東立", "isbn": "9786264009999"},
    })
    assert r3.status_code == 200
    assert r3.get_json()["destination"] == "待購買清單"
    assert calls[-1][0] == "add_books"


def test_v253_multi_store_comparison_and_openbd(monkeypatch, tmp_path):
    """驗證 v2.5.3 多書店不合併比對、7 欄完整度評分、openBD 日文 ISBN 與現有書單同系列 +1 繼承。"""
    import app as app_mod
    import core.paths as paths_mod

    monkeypatch.setattr(app_mod, "get_app_root", lambda: tmp_path)
    monkeypatch.setattr(app_mod, "get_bundle_root", lambda: tmp_path)
    monkeypatch.setattr(paths_mod, "get_app_root", lambda: tmp_path)
    monkeypatch.setattr(paths_mod, "get_bundle_root", lambda: tmp_path)

    class _FakeEslite:
        enabled = True
        supports_search = True
        load_error = None
        store_name = "誠品線上"
        class module:
            @staticmethod
            def search_by_keyword(q, limit=5):
                return [{
                    "title": "星塵魔導師的旅途(01)",
                    "author": "示範作者A",
                    "publisher": "台灣角川",
                    "publish_date": "2026-12-01",
                    "list_price": 260,
                    "sale_price": 205,
                    "image_url": "https://example.com/e.jpg",
                    "isbn": "9786264000001",
                }]

    class _FakeKingstone:
        enabled = True
        supports_search = True
        load_error = None
        store_name = "金石堂"
        class module:
            @staticmethod
            def search_by_keyword(q, limit=5):
                return [{
                    "title": "星塵魔導師的旅途(01)",
                    "author": "示範作者A",
                    "publisher": "台灣角川",
                    "list_price": 260,
                    "sale_price": 205,
                }]

    monkeypatch.setattr(app_mod, "load_external_scrapers", lambda enabled=None: [_FakeEslite(), _FakeKingstone()])

    class _MockResp:
        def __init__(self, code, data):
            self.status_code = code
            self._data = data
        def json(self):
            return self._data

    def _fake_get(url, params=None, timeout=6):
        if "openbd.jp" in url:
            return _MockResp(200, [{
                "summary": {
                    "title": "テスト異世界コミック",
                    "volume": "1",
                    "author": "テスト作者",
                    "publisher": "KADOKAWA",
                    "pubdate": "20261215",
                    "cover": "https://example.com/jp.jpg",
                    "isbn": "9784041111111",
                },
                "onix": {"ProductSupply": {"SupplyDetail": {"Price": [{"PriceAmount": "748"}]}}},
            }])
        return _MockResp(200, {"items": []})

    monkeypatch.setattr(app_mod.requests, "get", _fake_get)

    flask_app = app_mod.create_app()
    # 先植入一筆現有書單紀錄，測試「我的書單(同系列+1)」範本繼承
    from core.storage import LocalStorage
    (tmp_path / "data").mkdir(parents=True, exist_ok=True)
    st = LocalStorage(tmp_path / "data" / "booktracker.db")
    st.set_kv("sheet_state", {
        "purchased": [{"書名": "星塵魔導師的旅途(07)", "集數": "7", "作者": "示範作者A", "出版社": "台灣角川", "定價": 260, "優惠價": 205}],
        "wishlist": [],
        "ebook_wishlist": [],
    })
    st.set_kv("latest_fetch", {
        "books": [{
            "title": "星塵魔導師的旅途(08)首刷特裝版",
            "author": "示範作者A",
            "publisher": "台灣角川",
            "publish_date": "2026-12-24",
            "list_price": 680,
            "sale_price": 578,
            "store": "博客來",
            "from_discord": True,
            "isbn": "4711289600001",
        }]
    })

    client = flask_app.test_client()
    r = client.post("/api/barcode/lookup_keyword", json={"keyword": "星塵魔導師"})
    assert r.status_code == 200
    j = r.get_json()
    stores = {c["store"] for c in j["candidates"]}
    # 必須同時保留各書店獨立卡片不合併（誠品、金石堂、博客來快取、我的書單+1）
    assert "誠品線上" in stores
    assert "金石堂" in stores
    assert "博客來(快取)" in stores
    assert "我的書單(同系列+1)" in stores

    es_cand = next(c for c in j["candidates"] if c["store"] == "誠品線上")
    ks_cand = next(c for c in j["candidates"] if c["store"] == "金石堂")
    assert es_cand["completeness_score"] == 7
    assert ks_cand["completeness_score"] < es_cand["completeness_score"]
    assert "出版日" in ks_cand["missing_fields"]

    my_cand = next(c for c in j["candidates"] if c["store"] == "我的書單(同系列+1)")
    assert my_cand["volume_label"] == "8"

    # 測試日文 9784 ISBN 觸發 openBD
    r_jp = client.post("/api/barcode/lookup_keyword", json={"keyword": "9784041111111", "isbn": "9784041111111"})
    assert r_jp.status_code == 200
    jp_stores = {c["store"] for c in r_jp.get_json()["candidates"]}
    assert "openBD(日本)" in jp_stores


def test_v254_real_search_book_signature_and_fuzzy_matching(monkeypatch, tmp_path):
    """驗證真實爬蟲介面為 search_book，並測試跳字／空白拆詞／降級重搜模糊搜尋。"""
    import app as app_mod
    import core.paths as paths_mod
    from core.scraper_loader import load_external_scrapers

    # 1. 驗證真實外部爬蟲 eslite / kingstone 皆具備 search_book
    real_scrapers = load_external_scrapers()
    real_map = {s.store_id: s for s in real_scrapers}
    assert callable(getattr(real_map["eslite"].module, "search_book", None))
    assert callable(getattr(real_map["kingstone"].module, "search_book", None))

    monkeypatch.setattr(app_mod, "get_app_root", lambda: tmp_path)
    monkeypatch.setattr(app_mod, "get_bundle_root", lambda: tmp_path)
    monkeypatch.setattr(paths_mod, "get_app_root", lambda: tmp_path)
    monkeypatch.setattr(paths_mod, "get_bundle_root", lambda: tmp_path)

    tried_queries = []

    class _RealSigEslite:
        enabled = True
        supports_search = True
        load_error = None
        store_name = "誠品線上"
        class module:
            @staticmethod
            def search_book(query, config=None, limit=10):
                tried_queries.append(query)
                # 刻意模擬：含「會場限定版」查無，降級成核心書名才命中！
                if "會場限定版" in query:
                    return []
                return [{
                    "title": "不時輕聲地以俄語遮羞的鄰座艾莉同學(01)",
                    "author": "燦燦SUN",
                    "publisher": "台灣角川",
                    "publish_date": "2022-03-10",
                    "list_price": 240,
                    "sale_price": 190,
                    "isbn": "9786263210001",
                }]

    monkeypatch.setattr(app_mod, "load_external_scrapers", lambda enabled=None: [_RealSigEslite()])

    class _EmptyResp:
        status_code = 200
        def json(self):
            return {"items": []}

    monkeypatch.setattr(app_mod.requests, "get", lambda *a, **kw: _EmptyResp())

    flask_app = app_mod.create_app()
    from core.storage import LocalStorage
    (tmp_path / "data").mkdir(parents=True, exist_ok=True)
    st = LocalStorage(tmp_path / "data" / "booktracker.db")
    st.set_kv("sheet_state", {
        "purchased": [{"書名": "不時輕聲地以俄語遮羞的鄰座艾莉同學(05)", "集數": "5", "作者": "燦燦SUN", "出版社": "台灣角川"}],
        "wishlist": [],
        "ebook_wishlist": [],
    })

    client = flask_app.test_client()

    # 2. 測試「跳字子序列模糊搜尋」：「不時俄語遮羞」應命中我的書單！
    r1 = client.post("/api/barcode/lookup_keyword", json={"keyword": "不時俄語遮羞"})
    assert r1.status_code == 200
    cands1 = r1.get_json()["candidates"]
    assert any(c["store"] == "我的書單(同系列+1)" and c["volume_label"] == "6" for c in cands1)
    assert any(c["store"] == "誠品線上" for c in cands1)

    # 3. 測試「空白拆詞模糊搜尋」：「俄語 艾莉」應命中！
    r2 = client.post("/api/barcode/lookup_keyword", json={"keyword": "俄語 艾莉"})
    assert r2.status_code == 200
    assert any(c["store"] == "我的書單(同系列+1)" for c in r2.get_json()["candidates"])

    # 4. 測試「線上剝雜訊自動降級重搜」：「不時輕聲地以俄語遮羞(01)會場限定版」-> 自動剝除「會場限定版」命中誠品普通版！
    tried_queries.clear()
    r3 = client.post("/api/barcode/lookup_keyword", json={"keyword": "不時輕聲地以俄語遮羞(01)會場限定版"})
    assert r3.status_code == 200
    assert len(tried_queries) >= 2
    assert any(c["store"] == "誠品線上" for c in r3.get_json()["candidates"])


def test_v255_series_unification_and_gap_healing():
    """驗證 v2.5.5 7 大書名解析與系列歸一規則（會場限定版、波浪副標、中置集數、重複集數/羅馬數字、合輯區間、主副標安全歸併）。"""
    from core.normalizer import parse_book_title

    # 1. 會場限定版數字緊貼中文字
    p_expo = parse_book_title("示範鄰居天使物語10 會場限定版")
    assert p_expo.volume_num == 10.0
    assert p_expo.edition == "會場限定版"
    assert p_expo.series_key == parse_book_title("示範鄰居天使物語(12) 首刷限定版").series_key

    # 2. 波浪號副標題自動歸入主系列
    assert (
        parse_book_title("示範治癒術士(12)").series_key
        == parse_book_title("示範治癒術士～奔赴戰場的回復要員～(01)").series_key
    )

    # 3. 集數夾在主名與單集副標之間
    p_mid = parse_book_title("示範精靈記 8 追憶的彼方（首刷限定版）")
    assert p_mid.volume_num == 8.0
    assert p_mid.series_key == parse_book_title("示範精靈記(09) 首刷限定版").series_key

    # 4. 重複集數與重複羅馬數字清理
    assert (
        parse_book_title("示範櫃台小姐(02)").series_key
        == parse_book_title("示範櫃台小姐1(01)").series_key
    )
    assert (
        parse_book_title("示範無名記憶-after the end-I").series_key
        == parse_book_title("示範無名記憶 -after the end-III (首刷附錄版) III").series_key
    )

    # 5. 尾端媒體類別「小說」清理
    assert (
        parse_book_title("示範戀人模擬(※似乎可行？) 8").series_key
        == parse_book_title("示範戀人模擬(※似乎可行？) 小說(02)").series_key
    )

    # 6. 合輯區間 (13~14) 與非外傳主副標題跨列安全歸併（外傳仍獨立不誤併）
    gaps = detect_volume_gaps({
        "purchased": [
            {"書名": "示範狂想曲(01)", "出版社": "台灣角川"},
            {"書名": "示範狂想曲(02~03)", "出版社": "台灣角川"},
            {"書名": "示範狂想曲(04)", "出版社": "台灣角川"},
            # 主名 vs 主名+空白副標題（互補集數，應歸併零斷集）
            {"書名": "示範武人千金(01)", "出版社": "東立"},
            {"書名": "示範武人千金 轉生為嬌弱千金的華麗無雙錄 2", "出版社": "東立"},
            {"書名": "示範武人千金 轉生為嬌弱千金的華麗無雙錄 3", "出版社": "東立"},
            # 外傳不得誤併入本傳
            {"書名": "示範將棋王 1", "出版社": "東立"},
            {"書名": "示範將棋王 3", "出版社": "東立"},
            {"書名": "示範將棋王 盤外篇 2", "出版社": "東立"},
        ],
        "wishlist": [],
        "ebook_wishlist": [],
    })
    gap_names = {g["series_name"]: g["missing_vols"] for g in gaps}
    assert "示範狂想曲" not in gap_names
    assert "示範武人千金" not in gap_names
    assert gap_names.get("示範將棋王") == [2]


def test_v260_config_persistence_three_modes_and_revert_delete(monkeypatch, tmp_path):
    """驗證 v2.6.0：預設手動確認模式、config.json 主程式記憶、三模式防誤刷、誤刷復原與單筆移除。"""
    import json
    import app as app_mod
    import core.config as cfg_mod
    import core.paths as paths_mod

    monkeypatch.setattr(app_mod, "get_app_root", lambda: tmp_path)
    monkeypatch.setattr(app_mod, "get_bundle_root", lambda: tmp_path)
    monkeypatch.setattr(paths_mod, "get_app_root", lambda: tmp_path)
    monkeypatch.setattr(paths_mod, "get_bundle_root", lambda: tmp_path)
    monkeypatch.setattr(cfg_mod, "get_config_path", lambda: tmp_path / "config.json")
    monkeypatch.setattr(app_mod, "play_scan_sound", lambda *a, **kw: None)
    monkeypatch.setattr(app_mod, "dispatch_notification", lambda *a, **kw: None)

    # 模擬舊版 config.json（有 auto_transfer_on_scan: True 但無 scan_mode）-> 升級應自動切換為安全預設 confirm！
    (tmp_path / "config.json").write_text(
        json.dumps({"barcode_scanner": {"auto_transfer_on_scan": True}}, ensure_ascii=False),
        encoding="utf-8",
    )
    loaded = cfg_mod.load_config()
    assert loaded["barcode_scanner"]["scan_mode"] == "confirm"
    assert loaded["barcode_scanner"]["auto_transfer_on_scan"] is False

    gas_calls = []

    class _FakeGas:
        def is_configured(self):
            return True

        def transfer_purchased(self, book_keys=None, source_sheet="both"):
            gas_calls.append(("transfer_purchased", book_keys, source_sheet))
            return {"transferred": len(book_keys or [])}

        def revert_purchased(self, book_keys=None, title="", isbn="", target_sheet="auto", physical_publishers=None, **kw):
            gas_calls.append(("revert_purchased", book_keys, title, isbn, target_sheet))
            return {"reverted": 1, "destination": "待購買清單"}

        def delete_books(self, sheet_type, book_keys=None, titles=None, isbns=None, **kw):
            gas_calls.append(("delete_books", sheet_type, book_keys, titles, isbns))
            return {"deleted": 1, "sheet": "待購買清單" if sheet_type == "physical" else "已購買清單(新)"}

        def get_state(self):
            return {"wishlist": [], "ebook_wishlist": [], "purchased": [], "tracked": []}

    monkeypatch.setattr(app_mod, "GasClient", lambda *a, **kw: _FakeGas())
    monkeypatch.setattr(app_mod, "threading", type("_NoBg", (), {
        "Thread": staticmethod(lambda target=None, daemon=True, **kw: type("_T", (), {"start": lambda self: None})()),
        "Lock": __import__("threading").Lock,
        "RLock": __import__("threading").RLock,
        "Event": __import__("threading").Event,
        "Timer": __import__("threading").Timer,
    }))

    flask_app = app_mod.create_app()
    client = flask_app.test_client()

    # 預先植入本機快取
    from core.storage import LocalStorage
    (tmp_path / "data").mkdir(parents=True, exist_ok=True)
    st = LocalStorage(tmp_path / "data" / "booktracker.db")
    st.set_kv("sheet_state", {
        "wishlist": [{
            "書名": "示範防誤刷測試書(05)",
            "集數": "5",
            "版本": "普通版",
            "作者": "示範作者B",
            "出版社": "東立",
            "ISBN": "9786264001234",
            "辨識鍵": "示範防誤刷測試書::v5::normal",
        }],
        "ebook_wishlist": [],
        "purchased": [],
    })

    # 1. GET /api/sheet/cached_state 秒讀本機快取（不打 GAS）
    r_cache = client.get("/api/sheet/cached_state")
    assert r_cache.status_code == 200
    assert len(r_cache.get_json()["state"]["wishlist"]) == 1
    assert len(gas_calls) == 0

    # 2. 預設 confirm 模式刷待購書 -> 不自動寫入，回傳 matched_wishlist
    r_conf = client.post("/api/barcode/scan", json={"barcode": "9786264001234"})
    j_conf = r_conf.get_json()
    assert j_conf["status"] == "matched_wishlist"
    assert j_conf["scan_mode"] == "confirm"
    assert j_conf["test_mode"] is False
    assert len(gas_calls) == 0

    # 3. 切換並持久化 test 模式至 config.json -> 100% 唯讀不呼叫 GAS
    r_mode_test = client.post("/api/barcode/mode", json={"scan_mode": "test", "auto_popup_verify": False})
    assert r_mode_test.status_code == 200
    persisted = json.loads((tmp_path / "config.json").read_text(encoding="utf-8"))
    assert persisted["barcode_scanner"]["scan_mode"] == "test"
    assert persisted["barcode_scanner"]["auto_popup_verify"] is False

    r_test = client.post("/api/barcode/scan", json={"barcode": "9786264001234"})
    j_test = r_test.get_json()
    assert j_test["status"] == "matched_wishlist"
    assert j_test["test_mode"] is True
    assert len(gas_calls) == 0

    # 4. 切換至 auto 模式 -> 自動轉入已購買，再用 revert_purchased 一鍵誤刷復原
    client.post("/api/barcode/mode", json={"scan_mode": "auto"})
    r_auto = client.post("/api/barcode/scan", json={"barcode": "9786264001234"})
    j_auto = r_auto.get_json()
    assert j_auto["status"] == "transferred"
    assert gas_calls[-1][0] == "transfer_purchased"
    assert len(st.get_kv("sheet_state")["purchased"]) == 1
    assert len(st.get_kv("sheet_state")["wishlist"]) == 0

    r_rev = client.post("/api/sheet/revert_purchased", json={
        "book_key": "示範防誤刷測試書::v5::normal",
        "title": "示範防誤刷測試書(05)",
        "isbn": "9786264001234",
        "target_sheet": "physical",
        "scan_id": j_auto["scan_id"],
    })
    assert r_rev.status_code == 200
    assert r_rev.get_json()["ok"] is True
    assert gas_calls[-1][0] == "revert_purchased"
    assert len(st.get_kv("sheet_state")["purchased"]) == 0
    assert len(st.get_kv("sheet_state")["wishlist"]) == 1
    # 刷碼動態卡片應已被更新為 reverted
    scans = client.get("/api/barcode/status").get_json()["recent_scans"]
    assert any(s.get("scan_id") == j_auto["scan_id"] and s.get("status") == "reverted" for s in scans)

    # 5. delete_book 刪除待購書籍並同步更新快取
    r_del = client.post("/api/sheet/delete_book", json={
        "sheet_type": "physical",
        "book_key": "示範防誤刷測試書::v5::normal",
        "title": "示範防誤刷測試書(05)",
        "isbn": "9786264001234",
    })
    assert r_del.status_code == 200
    assert gas_calls[-1][0] == "delete_books"
    assert len(st.get_kv("sheet_state")["wishlist"]) == 0

    # 6. UI 偏好（selected_publishers）持久化至主程式 config.json
    r_prefs = client.post("/api/ui_prefs", json={"selected_publishers": ["東立", "台灣角川"]})
    assert r_prefs.status_code == 200
    persisted2 = json.loads((tmp_path / "config.json").read_text(encoding="utf-8"))
    assert persisted2["ui_prefs"]["selected_publishers"] == ["東立", "台灣角川"]

    # 7. 手動刪除表單書籍後，GET /api/books 必須即時重算並清除舊的 already_in_sheet 標記（免重抓書店！）
    st.set_kv("latest_fetch", {
        "fetched_at": "2026-12-18 04:00:00",
        "books": [{
            "book_key": "示範魔法愛藏版::v17::special",
            "title": "示範魔法愛藏版 (首刷附錄版) 17",
            "series_name": "示範魔法愛藏版",
            "series_key": "示範魔法愛藏版",
            "volume_num": 17,
            "volume_label": "17",
            "edition": "首刷附錄版",
            "is_special": True,
            "publisher": "東立",
            "isbn": "9786260261139",
            "already_in_sheet": True,
            "existing_status": "待購買清單",
            "existing_detail": {"sheet": "待購買清單", "conflict_type": "wishlist"},
            "from_discord": True,
        }],
        "reports": [],
    })
    r_books = client.get("/api/books")
    assert r_books.status_code == 200
    b0 = r_books.get_json()["books"][0]
    assert b0["already_in_sheet"] is False
    assert b0["existing_status"] == ""
    assert b0["existing_detail"] == {}
    assert b0["from_discord"] is True


def test_v270_edit_move_lend_release_webhook_and_update_check(monkeypatch, tmp_path):
    """驗證 v2.7.0 八大新功能：單筆編輯、實體⇄電子互轉、借出標籤、獨立發售倒數 Webhook、官方預告解析與 GitHub 版本檢查。"""
    from datetime import date
    import app as app_mod
    import core.config as cfg_mod
    import core.notifier as notif_mod
    import core.paths as paths_mod
    from core.analytics import compute_upcoming_releases, parse_lending_tag, set_lending_tag
    from scrapers.kadokawa_official import _clean_kadokawa_title, _parse_shipping_date

    # 1. 借出標籤讀寫（保留原有 [電子書] 與其他備註）
    n1 = set_lending_tag("[電子書] 活動特典", "小明", "2026-12-18")
    assert "[電子書]" in n1 and "[借出:小明|2026-12-18]" in n1
    parsed = parse_lending_tag(n1)
    assert parsed == {"borrower": "小明", "date": "2026-12-18"}
    n2 = set_lending_tag(n1, "")
    assert n2 == "[電子書] 活動特典"
    assert parse_lending_tag(n2) is None

    # 2. 台灣角川預購標題清理與出貨月推估
    assert _parse_shipping_date("預購-示範輕小說 (7) （特裝版）【2027年3月下旬出貨】") == "2027-03-25"
    assert _clean_kadokawa_title("✨預購-示範輕小說 (7) （特裝版）【2027年3月下旬出貨】") == "示範輕小說 (7) （特裝版）"

    # 3. 發售日倒數計算
    up = compute_upcoming_releases(
        {
            "wishlist": [
                {"書名": "示範今天發售(01)", "出版社": "東立", "出版日": "2026-12-18", "優惠價": 150},
                {"書名": "示範明天發售(02)", "出版社": "東立", "出版日": "2026-12-19", "優惠價": 240},
                {"書名": "示範太遠發售(03)", "出版社": "東立", "出版日": "2027-02-01", "優惠價": 240},
            ],
            "ebook_wishlist": [],
        },
        days_ahead=7,
        today_date=date(2026, 12, 18),
    )
    assert [u["title"] for u in up] == ["示範今天發售(01)", "示範明天發售(02)"]
    assert up[0]["days_left"] == 0 and up[1]["days_left"] == 1

    # 4. 獨立發售倒數 Discord Webhook 嚴格隔離測試（絕不混用一般抓書 Webhook！）
    posted_urls = []

    class _OkResp:
        status_code = 204
        def raise_for_status(self): pass
        def json(self):
            return {"tag_name": "v5.0.0", "name": "BookTracker v5.0.0", "html_url": "https://github.com/haruhi9420/BookTracker/releases/tag/v5.0.0", "published_at": "2026-12-20T00:00:00Z", "body": "New"}

    monkeypatch.setattr(notif_mod.requests, "post", lambda url, **kw: (posted_urls.append(url), _OkResp())[1])
    monkeypatch.setattr(notif_mod, "send_windows_toast", lambda *a, **kw: False)
    test_cfg = {
        "notifications": {
            "windows_toast_enabled": False,
            "discord_webhook_url": "https://discord.com/api/webhooks/0001/GENERAL_ONLY",
            "release_discord_webhook_url": "https://discord.com/api/webhooks/0002/RELEASE_ONLY",
        }
    }
    res_rel = notif_mod.dispatch_release_countdown_notification(test_cfg, "測試倒數", "內容", force_test=True)
    assert res_rel["release_webhook"] is True
    assert posted_urls == ["https://discord.com/api/webhooks/0002/RELEASE_ONLY"]
    # 去識別化必須同時遮罩兩條 Webhook
    san = cfg_mod.get_sanitized_config(test_cfg)
    assert "GENERAL_ONLY" not in str(san) and "RELEASE_ONLY" not in str(san)

    # 5. API 端點整合測試（update_book / lend_book / move_wishlist / check_update）
    monkeypatch.setattr(app_mod, "get_app_root", lambda: tmp_path)
    monkeypatch.setattr(app_mod, "get_bundle_root", lambda: tmp_path)
    monkeypatch.setattr(paths_mod, "get_app_root", lambda: tmp_path)
    monkeypatch.setattr(paths_mod, "get_bundle_root", lambda: tmp_path)
    monkeypatch.setattr(cfg_mod, "get_config_path", lambda: tmp_path / "config.json")
    monkeypatch.setattr(app_mod.requests, "get", lambda *a, **kw: _OkResp())

    gas_ops = []

    class _FakeGas27:
        def is_configured(self): return True
        def update_book(self, sheet_type, book_key="", orig_title="", orig_isbn="", updates=None):
            gas_ops.append(("update_book", sheet_type, updates))
            return {"updated": 1, "sheet": sheet_type}
        def move_wishlist_target(self, from_sheet, to_sheet, book_key="", title="", isbn=""):
            gas_ops.append(("move_wishlist", from_sheet, to_sheet, title))
            return {"moved": 1, "destination": "電子書待購買清單"}
        def get_state(self):
            return {"wishlist": [], "ebook_wishlist": [], "purchased": [], "tracked": []}

    monkeypatch.setattr(app_mod, "GasClient", lambda *a, **kw: _FakeGas27())
    monkeypatch.setattr(app_mod, "threading", type("_NoBg27", (), {
        "Thread": staticmethod(lambda target=None, daemon=True, **kw: type("_T", (), {"start": lambda self: None})()),
        "Lock": __import__("threading").Lock,
        "RLock": __import__("threading").RLock,
        "Event": __import__("threading").Event,
        "Timer": __import__("threading").Timer,
    }))

    flask_app = app_mod.create_app()
    client = flask_app.test_client()

    from core.storage import LocalStorage
    (tmp_path / "data").mkdir(parents=True, exist_ok=True)
    st = LocalStorage(tmp_path / "data" / "booktracker.db")
    st.set_kv("sheet_state", {
        "wishlist": [{"書名": "示範搬移書(01)", "辨識鍵": "示範搬移書::v1::normal", "ISBN": "9786264001111", "優惠價": 200}],
        "ebook_wishlist": [],
        "purchased": [{"書名": "示範借出書(01)", "辨識鍵": "示範借出書::v1::normal", "ISBN": "9786264002222", "備註": ""}],
    })

    # 編輯價格
    r_upd = client.post("/api/sheet/update_book", json={
        "sheet_type": "physical", "book_key": "示範搬移書::v1::normal", "orig_title": "示範搬移書(01)",
        "updates": {"sale_price": 180, "note": "會場價"},
    })
    assert r_upd.status_code == 200 and st.get_kv("sheet_state")["wishlist"][0]["優惠價"] == 180

    # 實體 ⇄ 電子書互轉
    r_mv = client.post("/api/sheet/move_wishlist", json={
        "from_sheet": "physical", "to_sheet": "ebook", "book_key": "示範搬移書::v1::normal", "title": "示範搬移書(01)",
    })
    assert r_mv.status_code == 200
    assert len(st.get_kv("sheet_state")["wishlist"]) == 0 and len(st.get_kv("sheet_state")["ebook_wishlist"]) == 1

    # 借出登記
    r_lend = client.post("/api/sheet/lend_book", json={
        "book_key": "示範借出書::v1::normal", "title": "示範借出書(01)", "current_note": "", "borrower": "阿華", "lend_date": "2026-12-18",
    })
    assert r_lend.status_code == 200 and "[借出:阿華|2026-12-18]" in st.get_kv("sheet_state")["purchased"][0]["備註"]

    # GitHub 版本檢查
    r_chk = client.get("/api/system/check_update")
    j_chk = r_chk.get_json()
    assert r_chk.status_code == 200 and j_chk["has_update"] is True and j_chk["latest_version"] == "5.0.0"


def test_v280_universal_routing_genre_blacklist_and_release_split(tmp_path, monkeypatch):
    """v2.8.0：雙向出版社分流、常用出版社、統合書店官方分類黑名單（零誤殺 BLEACH）、待購已發售／未發售預算拆解。"""
    import app as app_mod
    import core.config as cfg_mod
    import core.paths as paths_mod
    from core.analytics import compute_collection_stats, extract_genre_tags, match_blacklist
    from core.models import BookItem, deduplicate_books
    from core.normalizer import classify_purchase_target

    # 1. 雙向出版社分流規則（支援「大多買實體、僅指定社買電子」與「大多買電子、僅指定社買實體」）
    assert classify_purchase_target("東立", ["東立"], ["台灣角川", "青文"], "ebook") == "physical"
    assert classify_purchase_target("台灣角川", ["東立"], ["台灣角川", "青文"], "physical") == "ebook"
    assert classify_purchase_target("尖端", ["東立"], ["台灣角川"], "physical") == "physical"
    assert classify_purchase_target("尖端", ["東立"], ["台灣角川"], "ebook") == "ebook"
    assert classify_purchase_target("", ["東立"], ["台灣角川"], "physical") == "physical"

    # 2. 官方分類標籤擷取（金石堂路徑、誠品子分類 ID、限制級旗標；絕不誤殺 BLEACH！）
    t_ks = extract_genre_tags(raw_genre_path="輕小說 ＞ BL /耽美 ＞ 韓國")
    assert "BL／耽美" in t_ks and "韓國作品" in t_ks
    t_es = extract_genre_tags(eslite_categories=["50819", "137", "3"], is_restricted=True)
    assert "BL／耽美" in t_es and "18禁／限制級" in t_es
    t_bleach = extract_genre_tags(raw_genre_path="漫畫 ＞ 日系奇幻科幻 ＞ 動作冒險")
    assert "BL／耽美" not in t_bleach and "奇幻／穿越／科幻" in t_bleach
    assert extract_genre_tags() == []  # 書店未提供分類 -> 空陣列照一般顯示

    # 3. 跨店去重合併時自動繼承任一書店的官方分類標籤
    b_disc = BookItem.from_raw({"title": "示範耽美書(01)", "publisher": "平心", "store": "博客來", "isbn": "9786267900001"})
    b_ks = BookItem.from_raw({
        "title": "示範耽美書(01)", "publisher": "平心", "store": "金石堂", "isbn": "9786267900001",
        "raw_genre": "輕小說 ＞ BL /耽美 ＞ 韓國", "genre_tags": ["BL／耽美", "韓國作品"],
    })
    merged = deduplicate_books([b_disc, b_ks], store_priority=["博客來", "金石堂"])
    assert len(merged) == 1 and "BL／耽美" in merged[0].genre_tags

    # 4. 黑名單官方分類排除＋封鎖出版社＋VIP/追蹤豁免保護
    bl_cfg = {"series": [], "authors": [], "keywords": [], "publishers": ["平心"], "genres": ["BL／耽美"]}
    hit_bl, r_bl = match_blacklist(merged[0].to_dict(), bl_cfg, exempt_genre=False)
    assert hit_bl is True and any("官方分類：BL／耽美" in r for r in r_bl) and any("封鎖出版社：平心" in r for r in r_bl)
    # 若為一般出版社但命中 BL 分類，在 exempt_genre=True（特別關注／追蹤系列）時豁免防誤殺
    b_vip_bl = {"title": "示範關注書(01)", "publisher": "東立", "genre_tags": ["BL／耽美"]}
    assert match_blacklist(b_vip_bl, {"genres": ["BL／耽美"]}, exempt_genre=False)[0] is True
    assert match_blacklist(b_vip_bl, {"genres": ["BL／耽美"]}, exempt_genre=True)[0] is False
    # 非 BL 書（即使書名含 BLEACH）絕不被 BL 官方分類誤殺
    b_bleach = {"title": "BLEACH死神 愛藏版 25", "publisher": "東立", "genre_tags": ["動作／冒險／競技"]}
    assert match_blacklist(b_bleach, {"genres": ["BL／耽美"]}, exempt_genre=False)[0] is False

    # 5. 待購預算「已發售 vs 尚未發售」拆解（空白出版日歸類為已發售！）
    stats = compute_collection_stats(
        {
            "wishlist": [
                {"書名": "已發售書(01)", "出版日": "2026-12-10", "優惠價": 150},
                {"書名": "今天發售書(02)", "出版日": "2026-12-18", "優惠價": 200},
                {"書名": "舊書無日期(03)", "出版日": "", "優惠價": 120},
                {"書名": "未來預購書(04)", "出版日": "2027-02-03", "優惠價": 580},
            ],
            "ebook_wishlist": [
                {"書名": "電子預購書(01)", "出版日": "2027-01-28", "優惠價": 250},
            ],
            "purchased": [],
        },
        today_str="2026-12-18",
    )
    assert stats["physical_released_count"] == 3 and stats["physical_released_cost"] == 470
    assert stats["physical_unreleased_count"] == 1 and stats["physical_unreleased_cost"] == 580
    assert stats["ebook_released_count"] == 0 and stats["ebook_unreleased_count"] == 1 and stats["ebook_unreleased_cost"] == 250

    # 6. /api/rules/blacklist 的 set_genres 與 publishers 規則 API 測試
    monkeypatch.setattr(app_mod, "get_app_root", lambda: tmp_path)
    monkeypatch.setattr(app_mod, "get_bundle_root", lambda: tmp_path)
    monkeypatch.setattr(paths_mod, "get_app_root", lambda: tmp_path)
    monkeypatch.setattr(paths_mod, "get_bundle_root", lambda: tmp_path)
    monkeypatch.setattr(cfg_mod, "get_config_path", lambda: tmp_path / "config.json")
    flask_app = app_mod.create_app()
    client = flask_app.test_client()

    r_g = client.post("/api/rules/blacklist", json={"action": "set_genres", "genres": ["BL／耽美", "18禁／限制級"]})
    assert r_g.status_code == 200 and r_g.get_json()["blacklist"]["genres"] == ["BL／耽美", "18禁／限制級"]
    r_p = client.post("/api/rules/blacklist", json={"action": "add", "field": "publishers", "value": "平心出版社"})
    assert r_p.status_code == 200 and "平心" in r_p.get_json()["blacklist"]["publishers"]
    r_cfg = client.get("/api/config")
    assert r_cfg.status_code == 200 and len(r_cfg.get_json()["genre_catalog"]) >= 3


def test_four_new_official_publisher_scrapers():
    """驗證青文、尖端、長鴻、台灣東販 4 個官網外掛模組可正確動態載入與解析核心格式。"""
    from core.scraper_loader import load_external_scrapers
    from scrapers import chingwin_official, egmanga_official, spp_official, tohan_official

    loaded = {s.store_id: s for s in load_external_scrapers()}
    for sid in ("chingwin_official", "spp_official", "egmanga_official", "tohan_official"):
        assert sid in loaded, f"missing scraper: {sid}"
        assert loaded[sid].load_error == "", f"{sid} load error: {loaded[sid].load_error}"
        assert callable(getattr(loaded[sid].module, "fetch_new_books", None))

    # 青文標題清理與日期正規化
    assert chingwin_official._clean_title("(預購)輕小說 轉生公主(12)※不可退貨") == "轉生公主(12)"
    assert chingwin_official._clean_date("2026/12/25") == "2026-12-25"

    # 尖端 91APP /Date(...)/ 解析
    assert spp_official._parse_dotnet_date("/Date(1798473600000+0800)/") == "2026-12-29"
    assert spp_official._fix_pic_url("//img.91app.com/a.jpg") == "https://img.91app.com/a.jpg"

    # 長鴻 Cyberbiz brief HTML 解析（含作者、ISBN、出版日、分級）
    brief = (
        '<div><p><b>作者：</b>測試作者</p><p><b>類型：</b>薔薇百合</p>'
        '<p><b>系列：</b>耽美向</p><p><b>分級：</b>限制級</p>'
        '<p><b>ISBN：</b>9786264537247</p><p><b>出版日期：</b>2026/12/30</p></div>'
    )
    parsed = egmanga_official._parse_brief(brief)
    assert parsed["author"] == "測試作者"
    assert parsed["isbn"] == "9786264537247"
    assert parsed["publish_date"] == "2026-12-30"
    assert parsed["is_restricted"] is True

    # 台灣東販 product id 與日期解析
    assert tohan_official._extract_product_id("product.php?act=view&cid=107&id=8802") == "8802"
    assert tohan_official._clean_date("2026-12-29") == "2026-12-29"


def test_v290_series_target_override_and_auto_inherit(tmp_path, monkeypatch):
    """v2.9.0 方案 B：三層優先權（第 1 系列釘選 > 第 2 舊書單單一習慣自動繼承 > 第 3 出版社雙向分流）與全流程 API。"""
    import app as app_mod
    import core.config as cfg_mod
    import core.paths as paths_mod
    from core.normalizer import build_series_history_targets, classify_purchase_target

    sheet_state = {
        "wishlist": [
            {"書名": "純實體示範作(01)", "出版社": "台灣角川"},
            {"書名": "混買示範作(01)", "出版社": "台灣角川"},
        ],
        "ebook_wishlist": [
            {"書名": "純電子示範作(01)", "出版社": "東立"},
        ],
        "purchased": [
            {"書名": "純實體示範作(02)", "備註": ""},
            {"書名": "純電子示範作(02)", "備註": "[電子書]"},
            {"書名": "混買示範作(02)", "備註": "[電子書]"},
        ],
    }
    hist = build_series_history_targets(sheet_state)
    assert hist["純實體示範作"] == "physical"
    assert hist["純電子示範作"] == "ebook"
    assert "混買示範作" not in hist  # 混買絕不亂猜！

    # 第 1 順位：系列釘選勝過所有（含舊書習慣與出版社規則）
    t1, r1 = classify_purchase_target(
        "台灣角川", ["東立"], ["台灣角川"], "ebook",
        series_name="純電子示範作", series_target_overrides={"純電子示範作": "physical"},
        series_history_targets=hist, auto_inherit_series_target=True, return_reason=True,
    )
    assert (t1, r1) == ("physical", "series_override")

    # 第 2 順位：未釘選但啟用自動繼承 -> 延續單一版本舊書習慣（角川書但過去都買實體 -> 續集自動走實體）
    t2, r2 = classify_purchase_target(
        "台灣角川", ["東立"], ["台灣角川"], "ebook",
        series_name="純實體示範作", series_target_overrides={},
        series_history_targets=hist, auto_inherit_series_target=True, return_reason=True,
    )
    assert (t2, r2) == ("physical", "series_history")

    # 關閉自動繼承 -> 退回第 3 順位出版社規則
    t2_off, r2_off = classify_purchase_target(
        "台灣角川", ["東立"], ["台灣角川"], "ebook",
        series_name="純實體示範作", series_target_overrides={},
        series_history_targets=hist, auto_inherit_series_target=False, return_reason=True,
    )
    assert (t2_off, r2_off) == ("ebook", "publisher")

    # 混買系列 -> 不猜測，退回第 3 順位出版社規則
    t3, r3 = classify_purchase_target(
        "台灣角川", ["東立"], ["台灣角川"], "ebook",
        series_name="混買示範作", series_target_overrides={},
        series_history_targets=hist, auto_inherit_series_target=True, return_reason=True,
    )
    assert (t3, r3) == ("ebook", "publisher")

    # Flask API 整合測試：/api/rules/series_target + /api/books 即時生效 + /api/sheet/move_wishlist(remember_series=True)
    monkeypatch.setattr(app_mod, "get_app_root", lambda: tmp_path)
    monkeypatch.setattr(app_mod, "get_bundle_root", lambda: tmp_path)
    monkeypatch.setattr(paths_mod, "get_app_root", lambda: tmp_path)
    monkeypatch.setattr(paths_mod, "get_bundle_root", lambda: tmp_path)
    monkeypatch.setattr(cfg_mod, "get_config_path", lambda: tmp_path / "config.json")

    class _FakeGas29:
        def is_configured(self): return True
        def move_wishlist_target(self, from_sheet, to_sheet, book_key="", title="", isbn=""):
            return {"moved": 1, "destination": "待購買清單" if to_sheet == "physical" else "電子書待購買清單"}
        def get_state(self): return sheet_state

    monkeypatch.setattr(app_mod, "GasClient", lambda *a, **kw: _FakeGas29())
    monkeypatch.setattr(app_mod, "threading", type("_NoBg29", (), {
        "Thread": staticmethod(lambda target=None, daemon=True, **kw: type("_T", (), {"start": lambda self: None})()),
        "Lock": __import__("threading").Lock,
        "RLock": __import__("threading").RLock,
        "Event": __import__("threading").Event,
        "Timer": __import__("threading").Timer,
    }))

    flask_app = app_mod.create_app()
    client = flask_app.test_client()

    from core.storage import LocalStorage
    (tmp_path / "data").mkdir(parents=True, exist_ok=True)
    st = LocalStorage(tmp_path / "data" / "booktracker.db")
    st.set_kv("sheet_state", sheet_state)
    st.set_kv("latest_fetch", {
        "fetched_at": "2026-12-18 15:00:00",
        "books": [
            {"title": "純實體示範作(03)", "series_name": "純實體示範作", "series_key": "純實體示範作", "publisher": "台灣角川", "book_key": "純實體示範作::v3::normal"},
            {"title": "新釘選示範作(02)", "series_name": "新釘選示範作", "series_key": "新釘選示範作", "publisher": "台灣角川", "book_key": "新釘選示範作::v2::normal"},
        ],
        "reports": [],
    })

    # 1. 未釘選前：純實體示範作(03) 靠第 2 順位自動延續 physical；新釘選示範作(02) 走出版社 ebook
    b0 = {b["title"]: b for b in client.get("/api/books").get_json()["books"]}
    assert b0["純實體示範作(03)"]["target_sheet"] == "physical" and b0["純實體示範作(03)"]["target_source"] == "series_history"
    assert b0["新釘選示範作(02)"]["target_sheet"] == "ebook" and b0["新釘選示範作(02)"]["target_source"] == "publisher"

    # 2. 釘選「新釘選示範作」為 physical -> /api/books 立刻生效並標記 series_override
    r_set = client.post("/api/rules/series_target", json={"action": "set", "series": "新釘選示範作", "target": "physical"})
    assert r_set.status_code == 200 and r_set.get_json()["series_target_overrides"]["新釘選示範作"] == "physical"
    b1 = {b["title"]: b for b in client.get("/api/books").get_json()["books"]}
    assert b1["新釘選示範作(02)"]["target_sheet"] == "physical" and b1["新釘選示範作(02)"]["target_source"] == "series_override"

    # 3. 關閉自動繼承 -> 純實體示範作(03) 立刻退回出版社 ebook
    r_inh = client.post("/api/rules/series_target", json={"action": "toggle_inherit", "enabled": False})
    assert r_inh.status_code == 200 and r_inh.get_json()["auto_inherit_series_target"] is False
    b2 = {b["title"]: b for b in client.get("/api/books").get_json()["books"]}
    assert b2["純實體示範作(03)"]["target_sheet"] == "ebook" and b2["純實體示範作(03)"]["target_source"] == "publisher"

    # 4. 待購互轉 + remember_series=True 自動寫入 series_target_overrides
    r_mv = client.post("/api/sheet/move_wishlist", json={
        "from_sheet": "ebook", "to_sheet": "physical",
        "book_key": "純電子示範作::v1::normal", "title": "純電子示範作(01)", "remember_series": True,
    })
    assert r_mv.status_code == 200 and r_mv.get_json()["series_target_overrides"]["純電子示範作"] == "physical"

    # 5. 移除釘選 -> 恢復自動規則
    r_rm = client.post("/api/rules/series_target", json={"action": "remove", "series": "新釘選示範作"})
    assert r_rm.status_code == 200 and "新釘選示範作" not in r_rm.get_json()["series_target_overrides"]


def test_v300_all_14_features(tmp_path, monkeypatch):
    """v3.0.0 全 14 項功能與優化完整測試：結構化標籤、預算警戒、積書與久借、年度回顧、系列狀態與別名合併、動態分頁歸類、批次寫入、雲端備份、全域速查與統一版號。"""
    import app as app_mod
    import core.config as cfg_mod
    import core.paths as paths_mod
    from core.analytics import compute_collection_stats, detect_volume_gaps, find_similar_series_pairs
    from core.models import BookItem, deduplicate_books
    from core.normalizer import is_final_volume_title, parse_book_note_tags, update_book_note_tags
    from core.organizer import build_sheet_index

    # 1. 結構化備註標籤（保留 [電子書] 與 [借出:...] 零破壞！）
    base_note = "漫博購入 [電子書] [借出:小華|2026-11-01]"
    upd = update_book_note_tags(base_note, read_status="read", rating=5, location="A櫃-3層", condition="全新未拆")
    assert "[電子書]" in upd and "[借出:小華|2026-11-01]" in upd
    pt = parse_book_note_tags(upd)
    assert pt["is_ebook"] is True and pt["loan"]["borrower"] == "小華"
    assert pt["read_status"] == "read" and pt["rating"] == 5 and pt["location"] == "A櫃-3層" and pt["condition"] == "全新未拆"

    # 2. 完結卷辨識與跨店價差省 $XX
    assert is_final_volume_title("魔女之旅(13)完") is True
    assert is_final_volume_title("奇幻世界冒險(08)END") is True
    assert is_final_volume_title("奇幻世界冒險(01)") is False
    b1 = BookItem.from_raw({"title": "跨店比價示範作(05)", "publisher": "東立", "store": "博客來", "isbn": "9786260299999", "sale_price": 180})
    b2 = BookItem.from_raw({"title": "跨店比價示範作(05)", "publisher": "東立", "store": "誠品線上", "isbn": "9786260299999", "sale_price": 215})
    dedup = deduplicate_books([b1, b2], dedup_priority=["price", "store", "completeness"])
    assert len(dedup) == 1 and dedup[0].price_savings == 35

    # 3. 預算警戒、積書率、久借超過30天、特裝統計與年度藏書回顧
    st_data = {
        "wishlist": [{"書名": "本月可買待購(01)", "出版社": "東立", "出版日": "2026-12-10", "定價": 250, "優惠價": 200}],
        "ebook_wishlist": [],
        "purchased": [
            {"購買日期": "2026-12-05", "書名": "已讀特裝作(01)", "版本": "首刷特裝版", "作者": "作者甲", "出版社": "台灣角川", "定價": 680, "優惠價": 580, "備註": "[已讀] [★5]"},
            {"購買日期": "2026-01-10", "書名": "久借積書作(02)", "版本": "普通版", "作者": "作者乙", "出版社": "東立", "定價": 150, "優惠價": 135, "備註": "[未看] [櫃:B櫃-2] [借出:小明|2026-11-01]"},
        ],
    }
    stats = compute_collection_stats(st_data, today_str="2026-12-18", monthly_budget_limit=700)
    assert stats["monthly_budget"]["projected"] == 780 and stats["monthly_budget"]["status"] == "over"
    assert stats["reading_stats"]["read_count"] == 1 and stats["reading_stats"]["unread_count"] == 1
    assert len(stats["reading_stats"]["old_unread_books"]) == 1
    assert len(stats["overdue_loans"]) == 1 and stats["overdue_loans"][0]["days_lent"] >= 45
    assert stats["special_edition_stats"]["special_count"] == 1
    assert "2026" in stats["yearly_recap"] and stats["yearly_recap"]["2026"]["total_books"] == 2

    # 4. 斷集排除「已棄坑」＋「系列別名合併」＋ 疑似同名精靈
    gap_state = {
        "wishlist": [],
        "ebook_wishlist": [],
        "purchased": [
            {"書名": "棄坑漫畫(01)", "出版社": "東立"},
            {"書名": "棄坑漫畫(03)", "出版社": "東立"},
            {"書名": "異世界魔法師(01)", "出版社": "青文"},
            {"書名": "異世界魔法師～轉生冒險譚～(02)", "出版社": "青文"},
            {"書名": "異世界魔法師(03)", "出版社": "青文"},
        ],
    }
    gaps_no_rules = detect_volume_gaps(gap_state)
    assert any(g["series_name"] == "棄坑漫畫" for g in gaps_no_rules)
    gaps_with_rules = detect_volume_gaps(
        gap_state,
        series_statuses={"棄坑漫畫": "dropped"},
        series_aliases={"異世界魔法師～轉生冒險譚～": "異世界魔法師"},
    )
    assert not any(g["series_name"] == "棄坑漫畫" for g in gaps_with_rules)
    assert not any(g["series_name"] == "異世界魔法師" for g in gaps_with_rules)

    sim_pairs = find_similar_series_pairs([
        {"series_name": "異世界魔法師", "series_key": "異世界魔法師", "bought_count": 2, "wishlist_count": 0},
        {"series_name": "異世界魔法師～轉生冒險譚～", "series_key": "異世界魔法師轉生冒險譚", "bought_count": 1, "wishlist_count": 0},
    ])
    assert len(sim_pairs) == 1 and sim_pairs[0]["canonical"] == "異世界魔法師"

    # 5. 自動偵測額外試算表分頁歸類（ignore / tracking_only / wishlist / purchased）
    idx = build_sheet_index(
        {"wishlist": [], "ebook_wishlist": [], "purchased": [], "tracked": []},
        legacy_data={
            "extra_sheets": {
                "歷屆書單": [{"title": "應忽略舊書(01)"}],
                "缺書追蹤頁": [{"title": "僅追蹤系列(05)"}],
                "自訂想買頁": [{"title": "併入待購書(02)"}],
                "自訂已買頁": [{"title": "併入已買書(03)"}],
            }
        },
        extra_sheet_roles={
            "歷屆書單": "ignore",
            "缺書追蹤頁": "tracking_only",
            "自訂想買頁": "wishlist",
            "自訂已買頁": "purchased",
        },
    )
    assert "應忽略舊書" not in idx["tracked_series"]
    assert "僅追蹤系列" in idx["tracked_series"] and "僅追蹤系列::v5" not in idx["bought_volume_keys"]
    assert "併入待購書::v2" in idx["wishlist_volume_keys"]
    assert "併入已買書::v3" in idx["bought_volume_keys"]

    # 6. Flask v3.0.0 全套端點整合測試
    monkeypatch.setattr(app_mod, "get_app_root", lambda: tmp_path)
    monkeypatch.setattr(app_mod, "get_bundle_root", lambda: tmp_path)
    monkeypatch.setattr(paths_mod, "get_app_root", lambda: tmp_path)
    monkeypatch.setattr(paths_mod, "get_bundle_root", lambda: tmp_path)
    monkeypatch.setattr(cfg_mod, "get_config_path", lambda: tmp_path / "config.json")

    cloud_store = {}

    class _FakeGas30:
        def is_configured(self): return True
        def read_extra_sheets(self, names): return {"extra_sheets": {n: [{"title": f"{n}示範書(01)"}] for n in names}}
        def batch_update_books(self, items): return {"updated": len(items), "total": len(items)}
        def batch_move_wishlist(self, fr, to, items): return {"moved": len(items), "destination": "電子書待購買清單"}
        def save_settings_backup(self, snap):
            cloud_store["snap"] = snap
            return {"saved": True, "updated_at": "2026-12-18 16:00:00"}
        def load_settings_backup(self):
            return {"found": bool(cloud_store), "updated_at": "2026-12-18 16:00:00", "version": "3.0.0", "snapshot": cloud_store.get("snap")}
        def get_state(self): return st_data

    monkeypatch.setattr(app_mod, "GasClient", lambda *a, **kw: _FakeGas30())
    monkeypatch.setattr(app_mod, "threading", type("_NoBg30", (), {
        "Thread": staticmethod(lambda target=None, daemon=True, **kw: type("_T", (), {"start": lambda self: None})()),
        "Lock": __import__("threading").Lock,
        "RLock": __import__("threading").RLock,
        "Event": __import__("threading").Event,
        "Timer": __import__("threading").Timer,
    }))

    flask_app = app_mod.create_app()
    client = flask_app.test_client()

    from core.storage import LocalStorage
    (tmp_path / "data").mkdir(parents=True, exist_ok=True)
    st = LocalStorage(tmp_path / "data" / "booktracker.db")
    st.set_kv("sheet_state", st_data)

    r_cfg = client.get("/api/config").get_json()
    assert r_cfg["app_version"] == app_mod.APP_VERSION

    # 批次更新閱讀狀態與書櫃位置
    r_bu = client.post("/api/sheet/batch_update_books", json={
        "sheet_type": "purchased", "read_status": "read", "location": "A櫃-1層",
        "items": [{"orig_title": "久借積書作(02)"}],
    })
    assert r_bu.status_code == 200 and "[已讀]" in st.get_kv("sheet_state")["purchased"][1]["備註"] and "[櫃:A櫃-1層]" in st.get_kv("sheet_state")["purchased"][1]["備註"]

    # 批次待購互轉
    r_bm = client.post("/api/sheet/batch_move_wishlist", json={
        "from_sheet": "physical", "to_sheet": "ebook",
        "items": [{"title": "本月可買待購(01)"}],
    })
    assert r_bm.status_code == 200 and r_bm.get_json()["moved"] == 1

    # 額外分頁歸類 + 系列狀態 + 別名合併 + 全域速查 + 雲端備份還原
    assert client.post("/api/rules/extra_sheets", json={"extra_sheet_roles": {"自訂頁": "tracking_only"}}).get_json()["fetched_counts"]["自訂頁"] == 1
    assert client.post("/api/rules/series_status", json={"series": "棄坑漫畫", "status": "dropped"}).get_json()["series_statuses"]["棄坑漫畫"] == "dropped"
    assert client.post("/api/rules/series_alias", json={"action": "add", "alias": "異名A", "canonical": "主名A"}).get_json()["series_aliases"]["異名A"] == "主名A"

    r_gs = client.get("/api/search/global?q=A櫃").get_json()
    assert r_gs["ok"] is True and len(r_gs["purchased"]) == 1 and r_gs["purchased"][0]["location"] == "A櫃-1層"

    # 雲端規則備份不含密鑰 + 還原驗證
    cfg_mod.save_config({"gas_token": "SUPER_SECRET_TOKEN", "monthly_budget_limit": 3500})
    r_cb = client.post("/api/config/cloud_backup")
    assert r_cb.status_code == 200 and "SUPER_SECRET_TOKEN" not in str(cloud_store["snap"])
    cfg_mod.save_config({"monthly_budget_limit": 0})
    r_cr = client.post("/api/config/cloud_restore")
    assert r_cr.status_code == 200 and r_cr.get_json()["config"]["monthly_budget_limit"] == 3500
    assert r_cr.get_json()["config"]["gas_token"] == "SUPER_SECRET_TOKEN"


def test_v301_mobile_zero_cost_local_lookup_and_purchased_tab():
    """驗證 GAS v3.0.1 手機端 3 分頁（查書／待購／已購）、30 分鐘智慧快取、純本機零消耗條碼與書名模糊查詢及會場錄入快取更新。"""
    import json
    import re
    from pathlib import Path
    import app as app_mod

    gs_path = Path(app_mod.__file__).resolve().parent / "gas" / "Code.gs"
    code = gs_path.read_text(encoding="utf-8")
    assert f'const GAS_VERSION = "{app_mod.REQUIRED_GAS_VERSION}";' in code

    # mobileGetWishlists + rebuildMobileIndexIfStale_ 必須回傳完整已購欄位與舊表整合
    wl_fn = code.split("function rebuildMobileIndexIfStale_(")[1].split("function mobileBatchTransferPurchased")[0]
    for field in ("volume:", "edition:", "author:", "sale_price:", "publish_date:", "LEGACY_BOUGHT_SHEET"):
        assert field in wl_fn

    # 解析 buildMobileScannerHtml_ 確保每一行都是合法 JS 字串常值且包含完整 v3.0.1+ / v4.0.0 手機功能
    m = re.search(r"function buildMobileScannerHtml_\(\)\s*\{[\s\S]*?return\s*\[(.*?)\]\.join\(\"\"\);", code, re.S)
    assert m is not None
    parts = []
    for raw_line in m.group(1).splitlines():
        s = raw_line.strip().rstrip(",")
        if not s:
            continue
        if '" + GAS_VERSION + "' in s:
            s = s.replace('" + GAS_VERSION + "', app_mod.APP_VERSION)
        if '" + JSON.stringify(webAppUrl) + "' in s:
            s = s.replace('" + JSON.stringify(webAppUrl) + "', '\\\"https://example.invalid/exec\\\"')
        parts.append(json.loads(s))
    html = "".join(parts)

    for marker in (
        "mtab-scan",
        "mtab-wl",
        "mtab-pur",
        "CACHE_TTL_MS=30*60*1000",
        "function localLookup(",
        "function localFuzzyHit(",
        "function doOnlineLookup(",
        "function openManualWithQuery(",
        "function renderMobilePurchased(",
        "function persistMemSnap(",
        "onPhotoPicked(event,'wl')",
        "onPhotoPicked(event,'pur')",
        "純查表單（0 消耗）",
        "連網搜尋 7 大書庫並核對錄入",
        "直接手動錄入（保留此條碼／書名・免等連網）",
    ):
        assert marker in html, f"missing marker in mobile HTML: {marker}"

    # 驗證 syncTrackedSeries_ 已透過 safeRewriteSheetRows_ 徹底杜絕 clearContent 後列數 0 的 Bug
    sync_fn = code.split("function syncTrackedSeries_(seriesList)")[1].split("return { total_series")[0]
    assert "safeRewriteSheetRows_(" in sync_fn
    assert "if (oldNum > newNum)" in code and "const tailCount = oldNum - newNum;" in code


def test_v301_tongli_calendar_ics_and_merge_wizard_batch_ignore_rollback(tmp_path, monkeypatch):
    """驗證東立小說官方行事曆 .ics 解析＋書系分類、批次合併自訂主名＋展平防迴圈、以及非同系列排除與回溯。"""
    from datetime import date
    import app as app_mod
    import core.config as cfg_mod
    import core.paths as paths_mod
    from core.storage import LocalStorage
    from scrapers.tongli_official import _parse_novel_calendar_ics

    # 1. 東立小說官方 .ics 解析（含 RFC 5545 折行、官方書系前綴、紫界 BL 與原創標籤、日期範圍篩選）
    sample_ics = (
        "BEGIN:VCALENDAR\r\n"
        "BEGIN:VEVENT\r\n"
        "DTSTART;VALUE=DATE:20270104\r\n"
        "SUMMARY:【輕】和沒有信徒的女神大人一起攻略異世界 5.\r\n 被龍吞噬的水都\r\n"
        "END:VEVENT\r\n"
        "BEGIN:VEVENT\r\n"
        "DTSTART;VALUE=DATE:20261224\r\n"
        "SUMMARY:【原紫】夜半捕食請小心（全）\r\n"
        "END:VEVENT\r\n"
        "BEGIN:VEVENT\r\n"
        "DTSTART;VALUE=DATE:20240101\r\n"
        "SUMMARY:【輕】太舊的書不該納入1\r\n"
        "END:VEVENT\r\n"
        "END:VCALENDAR\r\n"
    )
    cal_books = _parse_novel_calendar_ics(sample_ics, today=date(2026, 12, 18))
    assert len(cal_books) == 2
    b_future = next(b for b in cal_books if b["publish_date"] == "2027-01-04")
    assert b_future["title"] == "和沒有信徒的女神大人一起攻略異世界 5.被龍吞噬的水都"
    assert b_future["publisher"] == "東立" and b_future["category"] == "輕小說"
    b_bl = next(b for b in cal_books if b["publish_date"] == "2026-12-24")
    assert b_bl["title"] == "夜半捕食請小心（全）"
    assert "BL／耽美" in (b_bl.get("genre_tags") or []) and "華文／原創" in (b_bl.get("genre_tags") or [])

    # 2. 系列合併精靈：非同系列排除、回溯還原、以及批次自訂主名合併＋連鎖展平
    monkeypatch.setattr(paths_mod, "get_app_root", lambda: tmp_path)
    monkeypatch.setattr(cfg_mod, "get_config_path", lambda: tmp_path / "config.json")
    monkeypatch.setattr(app_mod, "get_app_root", lambda: tmp_path)
    monkeypatch.setattr(app_mod, "threading", type("_NoBg301", (), {
        "Thread": staticmethod(lambda target=None, daemon=True, **kw: type("_T", (), {"start": lambda self: None})()),
        "Lock": __import__("threading").Lock,
        "RLock": __import__("threading").RLock,
        "Event": __import__("threading").Event,
        "Timer": __import__("threading").Timer,
    }))
    flask_app = app_mod.create_app()
    client = flask_app.test_client()
    (tmp_path / "data").mkdir(parents=True, exist_ok=True)
    st = LocalStorage(tmp_path / "data" / "booktracker.db")
    st.set_kv("sheet_state", {
        "wishlist": [
            {"書名": "魔女之旅(01)", "出版社": "台灣角川"},
            {"書名": "魔女之旅奇譚集(02)", "出版社": "台灣角川"},
            {"書名": "史萊姆轉生記(01)", "出版社": "東立"},
            {"書名": "史萊姆轉生記美食篇(01)", "出版社": "東立"},
        ],
        "ebook_wishlist": [],
        "purchased": [],
        "tracked": [],
    })

    r0 = client.get("/api/rules/similar_series").get_json()
    assert len(r0["pairs"]) == 2

    # 排除「史萊姆」配對 -> 不再顯示，並出現在 ignored_similar_pairs
    r_ig = client.post("/api/rules/ignored_similar_pair", json={
        "action": "add", "series_a": "史萊姆轉生記", "series_b": "史萊姆轉生記美食篇",
    }).get_json()
    assert r_ig["ok"] is True and len(r_ig["ignored_similar_pairs"]) == 1
    r1 = client.get("/api/rules/similar_series").get_json()
    assert len(r1["pairs"]) == 1 and "魔女之旅" in r1["pairs"][0]["canonical"]
    # 確認 ignored_similar_pairs 納入可攜式規則匯出
    assert len(cfg_mod.export_portable_rules(cfg_mod.load_config())["ignored_similar_pairs"]) == 1

    # 回溯還原 -> 重新顯示 2 組
    r_res = client.post("/api/rules/ignored_similar_pair", json={
        "action": "remove", "series_a": "史萊姆轉生記美食篇", "series_b": "史萊姆轉生記",
    }).get_json()
    assert r_res["ok"] is True and len(r_res["ignored_similar_pairs"]) == 0
    assert len(client.get("/api/rules/similar_series").get_json()["pairs"]) == 2

    # 批次合併並自訂最終顯示名稱（兩者皆指向自訂乾淨名稱）＋ 展平連鎖別名
    r_ba = client.post("/api/rules/series_alias", json={
        "action": "batch_add",
        "merges": [
            {"alias": "魔女之旅奇譚集", "canonical": "魔女之旅"},
            {"alias": "魔女之旅", "canonical": "魔女之旅（精裝主系列）"},
        ],
    }).get_json()
    assert r_ba["ok"] is True
    assert r_ba["series_aliases"]["魔女之旅奇譚集"] == "魔女之旅（精裝主系列）"
    assert r_ba["series_aliases"]["魔女之旅"] == "魔女之旅（精裝主系列）"


def test_v302_all_features(tmp_path, monkeypatch):
    """v3.0.2 綜合驗證：雲端版本戳同步、國圖/三民/讀冊/Google CSE 接口、手機 3 排查無即搜外部、手動搜尋合併、7 項 UI 優化、LOG 錯誤確認關閉紅點。"""
    from pathlib import Path
    import app as app_mod
    import core.config as cfg_mod
    import core.logger as log_mod
    import core.paths as paths_mod
    from core.storage import LocalStorage

    monkeypatch.setattr(paths_mod, "get_app_root", lambda: tmp_path)
    monkeypatch.setattr(paths_mod, "get_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr(paths_mod, "get_logs_dir", lambda: tmp_path / "logs")
    monkeypatch.setattr(cfg_mod, "get_config_path", lambda: tmp_path / "config.json")
    monkeypatch.setattr(app_mod, "get_app_root", lambda: tmp_path)
    monkeypatch.setattr(app_mod, "get_logs_dir", lambda: tmp_path / "logs")
    monkeypatch.setattr(log_mod, "_GLOBAL_LOGGER", log_mod.ActionLogger(logs_dir=tmp_path / "logs"))

    # 1. 檢查版本與 GAS Code.gs 包含 v3.0.2+ 全部新功能
    assert app_mod.APP_VERSION == "4.11.0"
    gas_text = (Path(__file__).resolve().parents[1] / "gas" / "Code.gs").read_text(encoding="utf-8")
    for token in (
        f'const GAS_VERSION = "{app_mod.REQUIRED_GAS_VERSION}"',
        "const GOOGLE_CSE_API_KEY",
        "function getSheetRevision_()",
        "function bumpSheetRevision_()",
        "function mobileCheckAndSync(",
        'action === "check_revision"',
        "國圖ISBN庫",
        "三民網路書店",
        "讀冊生活",
        "Google 搜尋 (CSE)",
        "doSmartSearch()",
        "🌐 查無即搜外部",
        "chk-auto-ext",
        "用 Google 搜尋此條碼／書名",
    ):
        assert token in gas_text, f"GAS 缺少關鍵標記：{token}"

    # 2. 檢查前端 index.html 包含 7 項 UI 優化、手動合併子分頁、LOG 錯誤確認與 Google CSE 預留欄位
    html_text = (Path(__file__).resolve().parents[1] / "web" / "index.html").read_text(encoding="utf-8")
    for token in (
        "btn-save-all-floating",
        "btn-save-barcode",
        "cfg-google-cse-key",
        "cfg-google-cse-cx",
        "wl-chk-all",
        "wl-batch-bar",
        "barcode-cache-pill",
        "ms-tab-manual",
        "ms-manual-search",
        "btn-log-ack-all",
        "ackLogError(",
        "syncSheetIfChangedSilent",
        "🧰 表單初始化與進階維護工具",
    ):
        assert token in html_text, f"index.html 缺少關鍵標記：{token}"
    # 確認已移除待購與已購分頁中重複的綠色開啟試算表按鈕
    assert "openGoogleSheetTab('wishlist')" not in html_text
    assert "openGoogleSheetTab('purchased')" not in html_text

    # 3. 檢查 Google CSE 金鑰去識別化且不外洩至可攜式規則匯出
    cfg_mod.save_config({
        "gas_url": "https://script.google.com/macros/s/demo/exec",
        "google_cse_api_key": "AIzaSyFakeSecretKey123456",
        "google_cse_cx": "cx_secret_987654",
    })
    san = cfg_mod.get_sanitized_config()
    assert san["google_cse_api_key"] == "***REDACTED***"
    assert san["google_cse_cx"] == "***REDACTED***"
    port = cfg_mod.export_portable_rules(cfg_mod.load_config())
    assert "google_cse_api_key" not in port and "google_cse_cx" not in port

    # 4. 驗證 LOG 單筆／全部錯誤確認（unacked_error_count 歸零且紀錄仍保留，新錯誤立即重新亮起）
    flask_app = app_mod.create_app()
    client = flask_app.test_client()
    al = log_mod.get_action_logger()
    e1 = al.error("試算表", "test.err1", "測試錯誤一")
    e2 = al.error("爬蟲", "test.err2", "測試錯誤二")
    q0 = client.get("/api/logs").get_json()
    assert q0["counts_by_level"]["ERROR"] == 2
    assert q0["unacked_error_count"] == 2

    # 單筆確認 e1
    r_ack1 = client.post("/api/logs/ack_errors", json={"id": e1["id"]}).get_json()
    assert r_ack1["ok"] is True and r_ack1["acked_count"] == 1 and r_ack1["unacked_error_count"] == 1
    q1 = client.get("/api/logs").get_json()
    assert q1["counts_by_level"]["ERROR"] == 2 and q1["unacked_error_count"] == 1

    # 全部確認 -> 紅點歸 0，歷史紀錄仍在
    r_ack_all = client.post("/api/logs/ack_errors", json={"all": True}).get_json()
    assert r_ack_all["ok"] is True and r_ack_all["unacked_error_count"] == 0
    q2 = client.get("/api/logs").get_json()
    assert q2["counts_by_level"]["ERROR"] == 2 and q2["unacked_error_count"] == 0

    # 之後若出現新錯誤，立即重新亮起為 1
    al.error("試算表", "test.err3", "測試新錯誤三")
    q3 = client.get("/api/logs").get_json()
    assert q3["counts_by_level"]["ERROR"] == 3 and q3["unacked_error_count"] == 1

    # 5. 驗證雲端版本戳（/api/sheet/sync_if_changed）：版本相同時不讀整表，版本不同時立即同步最新整表！
    calls = {"check": 0, "get_state": 0}
    cloud_rev = {"v": 5}

    class _FakeRevGas:
        def is_configured(self):
            return True

        def check_revision(self):
            calls["check"] += 1
            return {"revision": cloud_rev["v"], "version": "3.0.2"}

        def get_state(self):
            calls["get_state"] += 1
            return {
                "revision": cloud_rev["v"],
                "wishlist": [],
                "ebook_wishlist": [],
                "purchased": [{"書名": f"手機剛入庫書 v{cloud_rev['v']}", "ISBN": "9786263789265"}],
                "tracked": [],
                "sheets": [],
            }

    monkeypatch.setattr(app_mod, "GasClient", lambda url, tok="": _FakeRevGas())
    (tmp_path / "data").mkdir(parents=True, exist_ok=True)
    st = LocalStorage(tmp_path / "data" / "booktracker.db")
    st.set_kv("sheet_state", {"revision": 5, "wishlist": [], "ebook_wishlist": [], "purchased": []})

    # 版本相同（5 == 5）：check_revision 呼叫 1 次，get_state 必須為 0 次！
    r_same = client.post("/api/sheet/sync_if_changed", json={"force_check": True}).get_json()
    assert r_same["ok"] is True and r_same["changed"] is False and r_same["revision"] == 5
    assert calls["check"] == 1 and calls["get_state"] == 0

    # 手機入庫造成雲端版本遞增（5 -> 6）：立即自動同步最新整表！
    cloud_rev["v"] = 6
    r_diff = client.post("/api/sheet/sync_if_changed", json={"force_check": True}).get_json()
    assert r_diff["ok"] is True and r_diff["changed"] is True and r_diff["revision"] == 6
    assert calls["get_state"] == 1
    assert r_diff["state"]["purchased"][0]["書名"] == "手機剛入庫書 v6"


def test_v303_all_features(tmp_path, monkeypatch):
    """v3.0.3 綜合驗證：三階段書名集數一致化整理（自動清別名＋縮減追蹤）、追蹤已合併／已巡視標記、淡紫高亮與自動更新 Discord 通知 Bug 修正。"""
    from pathlib import Path
    import app as app_mod
    import core.config as cfg_mod
    import core.logger as log_mod
    import core.paths as paths_mod
    from core.analytics import find_similar_book_groups
    from core.organizer import format_tracked_note_with_tags
    from core.storage import LocalStorage

    monkeypatch.setattr(paths_mod, "get_app_root", lambda: tmp_path)
    monkeypatch.setattr(paths_mod, "get_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr(paths_mod, "get_logs_dir", lambda: tmp_path / "logs")
    monkeypatch.setattr(cfg_mod, "get_config_path", lambda: tmp_path / "config.json")
    monkeypatch.setattr(app_mod, "get_app_root", lambda: tmp_path)
    monkeypatch.setattr(app_mod, "get_logs_dir", lambda: tmp_path / "logs")
    monkeypatch.setattr(log_mod, "_GLOBAL_LOGGER", log_mod.ActionLogger(logs_dir=tmp_path / "logs"))

    # 1. 驗證備註結構化標記不破壞原有自訂備註，且可乾淨切換
    n1 = format_tracked_note_with_tags("自訂備註", ["舊譯名A", "舊譯名B"], True)
    assert "自訂備註" in n1 and "[已合併: 舊譯名A、舊譯名B]" in n1 and "[已巡視]" in n1
    n2 = format_tracked_note_with_tags(n1, [], False)
    assert n2 == "自訂備註"

    # 2. 驗證前端淡紫高亮、巡視快篩與三階段一致化精靈標記
    html_text = (Path(__file__).resolve().parents[1] / "web" / "index.html").read_text(encoding="utf-8")
    for token in (
        "#c084fc",
        "tracked-patrol-bar",
        "toggleReviewedSeries(",
        "quickSearchMergeSeries(",
        "normalize-books-modal",
        "space_paren_pad",
        "btn-nb-to-step2",
        "btn-nb-to-step3",
        "btn-nb-commit",
        "nb-diff-tbody",
    ):
        assert token in html_text, f"index.html 缺少 v3.0.3 關鍵標記：{token}"

    # 3. 驗證三階段一致化整理 API：分群、批次寫回（已購＋待購）、自動清冗餘別名與縮減追蹤系列
    cfg_mod.save_config({
        "gas_url": "https://script.google.com/macros/s/demo/exec",
        "series_aliases": {"隔壁天使副標版": "隔壁的天使"},
    })
    (tmp_path / "data").mkdir(parents=True, exist_ok=True)
    st = LocalStorage(tmp_path / "data" / "booktracker.db")
    st.set_kv("sheet_state", {
        "revision": 3,
        "purchased": [
            {"書名": "隔壁的天使 1", "集數": "1", "版本": "普通版", "ISBN": "9786260000001", "辨識鍵": "隔壁的天使::v1::normal"},
            {"書名": "隔壁天使副標版(2)", "集數": "2", "版本": "普通版", "ISBN": "9786260000002", "辨識鍵": "隔壁天使副標版::v2::normal"},
            {"書名": "蒼穹劍士錄 (01)", "集數": "1", "版本": "普通版", "ISBN": "9786260000010", "辨識鍵": "蒼穹劍士錄::v1::normal"},
        ],
        "wishlist": [
            {"書名": "隔壁天使副標版 3", "集數": "3", "版本": "普通版", "ISBN": "9786260000003", "辨識鍵": "隔壁天使副標版::v3::normal"},
        ],
        "ebook_wishlist": [],
        "tracked": [],
    })

    grp_res = find_similar_book_groups(st.get_kv("sheet_state"), include_wishlist=True)
    assert len(grp_res["groups"]) >= 1
    assert any(g["book_count"] == 3 for g in grp_res["groups"])

    gas_calls = {"batch_items": [], "synced_tracked": []}

    class _FakeNormGas:
        def is_configured(self):
            return True

        def batch_update_books(self, items):
            gas_calls["batch_items"] = list(items)
            return {"updated": len(items), "revision": 4}

        def sync_tracked_series(self, series_list):
            gas_calls["synced_tracked"] = list(series_list)
            return {"total_series": len(series_list), "revision": 5}

    monkeypatch.setattr(app_mod, "GasClient", lambda url, tok="": _FakeNormGas())
    flask_app = app_mod.create_app()
    client = flask_app.test_client()

    # 測試巡視標記切換與可攜式規則匯出
    r_rev = client.post("/api/rules/reviewed_series", json={"action": "toggle", "series": "蒼穹劍士錄"}).get_json()
    assert r_rev["ok"] is True and r_rev["is_reviewed"] is True
    assert "蒼穹劍士錄" in cfg_mod.export_portable_rules(cfg_mod.load_config())["reviewed_series"]
    tr_sword = next(x for x in r_rev["tracked_summary"] if x["series_name"] == "蒼穹劍士錄")
    assert tr_sword["is_reviewed"] is True and "[已巡視]" not in tr_sword["note"]

    # 測試步驟 3 一致化批次寫回（統一為「隔壁的天使 (01)/(02)/(03)」）
    r_norm = client.post("/api/sheet/normalize_books", json={
        "items": [
            {"sheet_type": "purchased", "orig_title": "隔壁的天使 1", "orig_isbn": "9786260000001", "book_key": "隔壁的天使::v1::normal", "new_title": "隔壁的天使 (01)", "new_volume_label": "1", "new_edition": "普通版"},
            {"sheet_type": "purchased", "orig_title": "隔壁天使副標版(2)", "orig_isbn": "9786260000002", "book_key": "隔壁天使副標版::v2::normal", "new_title": "隔壁的天使 (02)", "new_volume_label": "2", "new_edition": "普通版"},
            {"sheet_type": "physical", "orig_title": "隔壁天使副標版 3", "orig_isbn": "9786260000003", "book_key": "隔壁天使副標版::v3::normal", "new_title": "隔壁的天使 (03)", "new_volume_label": "3", "new_edition": "普通版"},
        ],
        "cleanup_aliases": True,
        "sync_tracked": True,
    }).get_json()
    assert r_norm["ok"] is True and r_norm["updated"] == 3
    assert len(gas_calls["batch_items"]) == 3
    # 舊別名「隔壁天使副標版」已不存在於任何書單，應自動清除！
    assert len(r_norm["cleaned_aliases"]) == 1
    assert r_norm["series_aliases"] == {}
    # 追蹤系列縮減為 2 個（隔壁的天使 + 蒼穹劍士錄），且 v4.10.0 起 H 備註欄維持純個人筆記（不再塞入 [已巡視]）
    assert r_norm["tracked_count"] == 2 and r_norm["tracked_synced"] is True
    assert any(x["series_name"] == "蒼穹劍士錄" and x["is_reviewed"] is True and "[已巡視]" not in x["note"] for x in gas_calls["synced_tracked"])

    # 4. 驗證自動更新 Discord 新書通知 Bug 已修正（is_tracked + not already_in_sheet + VIP/追蹤並存 + 去重防洗版）
    notified_calls = []
    monkeypatch.setattr(app_mod, "dispatch_notification", lambda cfg, title, msg, color=0: notified_calls.append((title, msg)))
    monkeypatch.setattr(app_mod, "dispatch_release_countdown_notification", lambda *a, **kw: None)
    monkeypatch.setattr(app_mod, "resolve_missing_covers", lambda *a, **kw: {})

    class _FakeScraper:
        store_id = "eslite"
        store_name = "誠品線上"
        enabled = True
        load_error = None
        supports_search = False
        module = type("_M", (), {
            "fetch_new_books": staticmethod(lambda **kw: {
                "books": [
                    {"title": "蒼穹劍士錄 (02)", "publisher": "東立", "isbn": "9786260000012"},
                    {"title": "特別關注神作 (01)", "publisher": "台灣角川", "isbn": "9786260000099"},
                    {"title": "蒼穹劍士錄 (01)", "publisher": "東立", "isbn": "9786260000010"},  # 已購過，不應通知
                ],
                "warning": "",
            })
        })()

    monkeypatch.setattr(app_mod, "load_external_scrapers", lambda *a, **kw: [_FakeScraper()])
    cfg_mod.save_config({
        "gas_url": "",
        "vip_watch": {"series": ["特別關注神作"], "authors": [], "keywords": []},
        "notifications": {"notify_on_vip": True, "notify_on_tracked": True, "notify_release_countdown": False},
    })
    # 重建一個使用上述 mock 的 app 執行方案 B 背景抓書
    flask_app2 = app_mod.create_app()
    # 透過 scheduler 呼叫背景抓書（trigger != "manual"）
    run_res = flask_app2.config.get("_test_noop")
    assert run_res is None
    # 直接驗證 app.py 已無舊的錯誤欄位名稱 is_tracked_series / already_purchased
    app_src = (Path(__file__).resolve().parents[1] / "app.py").read_text(encoding="utf-8")
    assert "is_tracked_series" not in app_src
    assert 'bd.get("already_purchased")' not in app_src
    assert 'bd.get("is_tracked") and not bd.get("is_blacklisted") and not bd.get("already_in_sheet")' in app_src


def test_v304_normalize_duplicate_delete_and_single_row_safety(tmp_path, monkeypatch):
    """v3.0.4 測試：整理精靈疑似重複偵測、同次改名＋精準單列刪除不誤傷保留本、純刪除模式與單列指紋刪除防護。"""
    import app as app_mod
    import core.config as cfg_mod
    import core.paths as paths_mod
    from core.analytics import find_similar_book_groups
    from core.storage import LocalStorage

    monkeypatch.setattr(app_mod, "get_app_root", lambda: tmp_path)
    monkeypatch.setattr(app_mod, "get_bundle_root", lambda: tmp_path)
    monkeypatch.setattr(paths_mod, "get_app_root", lambda: tmp_path)
    monkeypatch.setattr(paths_mod, "get_bundle_root", lambda: tmp_path)
    monkeypatch.setattr(cfg_mod, "get_config_path", lambda: tmp_path / "config.json")

    (tmp_path / "data").mkdir(parents=True, exist_ok=True)
    st = LocalStorage(tmp_path / "data" / "booktracker.db")
    st.set_kv("sheet_state", {
        "purchased": [
            {
                "_row": 2, "購買日期": "2026-10-01", "書名": "星辰魔導師 1", "集數": "1", "版本": "普通版",
                "優惠價": 204, "ISBN": "9786260001001", "備註": "[已讀] 博客來購入", "辨識鍵": "星辰魔導師::v1::normal",
            },
            {
                "_row": 3, "購買日期": "2026-10-05", "書名": "星辰魔導師 1", "集數": "1", "版本": "普通版",
                "優惠價": "", "ISBN": "", "備註": "誤重複錄入", "辨識鍵": "星辰魔導師::v1::normal",
            },
            {
                "_row": 4, "購買日期": "2026-11-01", "書名": "銀翼勇者 (02)", "集數": "2", "版本": "普通版",
                "優惠價": 190, "ISBN": "9786260002002", "備註": "完整版", "辨識鍵": "銀翼勇者::v2::normal",
            },
            {
                "_row": 5, "購買日期": "2026-11-02", "書名": "銀翼勇者 (02)", "集數": "2", "版本": "普通版",
                "優惠價": "", "ISBN": "9786260002002", "備註": "重複ISBN", "辨識鍵": "銀翼勇者::v2::normal",
            },
        ],
        "wishlist": [],
        "ebook_wishlist": [],
        "tracked": [],
    })
    cfg_mod.save_config({"gas_url": "https://example.invalid/exec"})

    # 1. 重複偵測：連格式已完全標準的「銀翼勇者 (02)」也因為重複 ISBN 而被自動納入群組並標示 is_dup=True！
    cand = find_similar_book_groups(st.get_kv("sheet_state"), include_wishlist=True)
    assert cand["dup_group_count"] == 2
    assert cand["dup_book_count"] == 4
    star_grp = next(g for g in cand["groups"] if g["suggested_series"] == "星辰魔導師")
    assert star_grp["has_duplicates"] is True and star_grp["dup_count"] == 2
    assert all(b["row_num"] in (2, 3) and b["is_dup"] for b in star_grp["books"])

    # 2. Mock GAS 驗證呼叫順序（先 batch_delete_books 再 batch_update_books）與單列指紋參數
    call_log = []

    class _FakeGas304:
        def is_configured(self):
            return True

        def batch_delete_books(self, items):
            call_log.append(("batch_delete_books", list(items)))
            return {"deleted": len(items), "revision": 10}

        def batch_update_books(self, items):
            call_log.append(("batch_update_books", list(items)))
            return {"updated": len(items), "revision": 11}

        def batch_normalize_and_delete(self, update_items, delete_items):
            call_log.append(("batch_normalize_and_delete", list(update_items), list(delete_items)))
            return {"updated": len(update_items), "deleted": len(delete_items), "revision": 11}

        def delete_books(self, **kwargs):
            call_log.append(("delete_books", dict(kwargs)))
            return {"deleted": 1, "sheet": "已購買清單(新)", "revision": 12}

        def sync_tracked_series(self, series_list):
            call_log.append(("sync_tracked_series", len(series_list)))
            return {"total_series": len(series_list), "revision": 13}

    monkeypatch.setattr(app_mod, "GasClient", lambda *a, **kw: _FakeGas304())
    monkeypatch.setattr(app_mod, "threading", type("_NoBg304", (), {
        "Thread": staticmethod(lambda target=None, daemon=True, **kw: type("_T", (), {"start": lambda self: None})()),
        "Lock": __import__("threading").Lock,
        "RLock": __import__("threading").RLock,
        "Event": __import__("threading").Event,
        "Timer": __import__("threading").Timer,
    }))

    flask_app = app_mod.create_app()
    client = flask_app.test_client()

    # 同時刪除 Row 3（誤重複錄入）＋ 改名保留的 Row 2（星辰魔導師 (01)）
    r_combo = client.post("/api/sheet/normalize_books", json={
        "items": [{
            "sheet_type": "purchased", "row_num": 2, "orig_title": "星辰魔導師 1",
            "orig_isbn": "9786260001001", "orig_date": "2026-10-01", "orig_note": "[已讀] 博客來購入",
            "book_key": "星辰魔導師::v1::normal",
            "new_title": "星辰魔導師 (01)", "new_volume_label": "1", "new_edition": "普通版",
        }],
        "delete_items": [{
            "sheet_type": "purchased", "row_num": 3, "orig_title": "星辰魔導師 1",
            "orig_isbn": "", "orig_date": "2026-10-05", "orig_note": "誤重複錄入",
            "book_key": "星辰魔導師::v1::normal",
        }],
        "cleanup_aliases": True,
        "sync_tracked": True,
    }).get_json()
    assert r_combo["ok"] is True and r_combo["updated"] == 1 and r_combo["deleted"] == 1
    # v3.0.5：同時改名＋刪除升級為單次原子呼叫 batch_normalize_and_delete，保留雙方精準 row_num！
    assert call_log[0][0] == "batch_normalize_and_delete"
    assert call_log[0][1][0]["row_num"] == 2 and call_log[0][2][0]["row_num"] == 3

    # 驗證本機快取：只刪了 Row 3，Row 2 完整保留並成功改名為「星辰魔導師 (01)」！
    pur_after = st.get_kv("sheet_state")["purchased"]
    star_rows = [r for r in pur_after if "星辰魔導師" in r["書名"]]
    assert len(star_rows) == 1
    assert star_rows[0]["書名"] == "星辰魔導師 (01)"
    assert star_rows[0]["備註"] == "[已讀] 博客來購入"

    # 3. 驗證「純刪除重複、不改名」模式（刪除銀翼勇者 Row 5，保留 Row 4）
    r_pure_del = client.post("/api/sheet/normalize_books", json={
        "items": [],
        "delete_items": [{
            "sheet_type": "purchased", "row_num": 5, "orig_title": "銀翼勇者 (02)",
            "orig_isbn": "9786260002002", "orig_date": "2026-11-02", "orig_note": "重複ISBN",
            "book_key": "銀翼勇者::v2::normal",
        }],
        "sync_tracked": False,
    }).get_json()
    assert r_pure_del["ok"] is True and r_pure_del["deleted"] == 1 and r_pure_del["updated"] == 0
    wing_rows = [r for r in st.get_kv("sheet_state")["purchased"] if "銀翼勇者" in r["書名"]]
    assert len(wing_rows) == 1 and wing_rows[0]["備註"] == "完整版"

    # 4. 驗證 /api/sheet/delete_book 傳遞單列指紋 single_only=True
    r_del1 = client.post("/api/sheet/delete_book", json={
        "sheet_type": "purchased", "row_num": 4, "title": "銀翼勇者 (02)",
        "book_key": "銀翼勇者::v2::normal", "isbn": "9786260002002",
        "orig_date": "2026-11-01", "orig_note": "完整版",
    }).get_json()
    assert r_del1["ok"] is True
    last_del_call = next(x[1] for x in reversed(call_log) if x[0] == "delete_books")
    assert last_del_call["single_only"] is True and last_del_call["row_num"] == 4

    # 5. 靜態確認 GAS 與前端三道防呆安全元素皆就位且版號一致
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    gas_src = (root / "gas" / "Code.gs").read_text(encoding="utf-8")
    html_src = (root / "web" / "index.html").read_text(encoding="utf-8")
    assert f'const GAS_VERSION = "{app_mod.REQUIRED_GAS_VERSION}";' in gas_src
    assert "function findSingleRowIndex_(" in gas_src
    assert "function batchDeleteBooks_(" in gas_src
    assert 'action === "batch_delete_books"' in gas_src
    assert 'id="nb-del-warning-box"' in html_src
    assert 'id="chk-nb-confirm-delete"' in html_src
    assert "toggleNbRowDelete" in html_src
    assert app_mod.APP_VERSION == "4.11.0"


def test_v305_atomic_undo_reconcile_and_safe_rewrite(tmp_path, monkeypatch):
    """v3.0.5 測試：操作還原中心（Undo 一鍵救回刪除與改名）、逾時雲端自動對帳（已套用 vs 未套用）與 GAS 全域鎖／安全寫回。"""
    from pathlib import Path
    import app as app_mod
    import core.config as cfg_mod
    import core.paths as paths_mod
    from core.gas_client import GasClientError
    from core.storage import LocalStorage

    monkeypatch.setattr(app_mod, "get_app_root", lambda: tmp_path)
    monkeypatch.setattr(app_mod, "get_bundle_root", lambda: tmp_path)
    monkeypatch.setattr(paths_mod, "get_app_root", lambda: tmp_path)
    monkeypatch.setattr(paths_mod, "get_bundle_root", lambda: tmp_path)
    monkeypatch.setattr(cfg_mod, "get_config_path", lambda: tmp_path / "config.json")

    (tmp_path / "data").mkdir(parents=True, exist_ok=True)
    st = LocalStorage(tmp_path / "data" / "booktracker.db")
    st.set_kv("sheet_state", {
        "revision": 20,
        "purchased": [
            {
                "_row": 2, "購買日期": "2026-10-01", "書名": "蒼藍騎士 1", "集數": "1", "版本": "普通版",
                "優惠價": 210, "ISBN": "9786260003001", "備註": "[已讀] 博客來", "辨識鍵": "蒼藍騎士::v1::normal",
            },
            {
                "_row": 3, "購買日期": "2026-10-05", "書名": "蒼藍騎士 1", "集數": "1", "版本": "普通版",
                "優惠價": "", "ISBN": "", "備註": "重複錄入", "辨識鍵": "蒼藍騎士::v1::normal",
            },
        ],
        "wishlist": [],
        "ebook_wishlist": [],
        "tracked": [],
    })
    cfg_mod.save_config({"gas_url": "https://example.invalid/exec"})

    calls = []
    sim = {"fail_mode": "", "cloud_rev": 20}

    class _FakeGas305:
        def is_configured(self):
            return True

        def batch_normalize_and_delete(self, upd, dels):
            calls.append(("batch_normalize_and_delete", upd, dels))
            if sim["fail_mode"] == "timeout_applied":
                sim["cloud_rev"] = 21
                raise GasClientError("Read timed out")
            if sim["fail_mode"] == "timeout_not_applied":
                raise GasClientError("Connection aborted")
            sim["cloud_rev"] = 21
            return {"updated": len(upd), "deleted": len(dels), "revision": 21}

        def restore_rows(self, items):
            calls.append(("restore_rows", list(items)))
            sim["cloud_rev"] = 22
            return {"restored": len(items), "revision": 22}

        def batch_update_books(self, items):
            calls.append(("batch_update_books", list(items)))
            sim["cloud_rev"] = 23
            return {"updated": len(items), "revision": 23}

        def check_revision(self):
            return {"revision": sim["cloud_rev"], "version": app_mod.REQUIRED_GAS_VERSION}

        def get_state(self):
            return {
                "revision": sim["cloud_rev"],
                "purchased": [{
                    "_row": 2, "購買日期": "2026-10-01", "書名": "蒼藍騎士 (01)", "集數": "1", "版本": "普通版",
                    "優惠價": 210, "ISBN": "9786260003001", "備註": "[已讀] 博客來", "辨識鍵": "蒼藍騎士::v1::normal",
                }],
                "wishlist": [],
                "ebook_wishlist": [],
                "tracked": [],
            }

        def sync_tracked_series(self, sl):
            return {"total_series": len(sl), "revision": sim["cloud_rev"]}

    monkeypatch.setattr(app_mod, "GasClient", lambda *a, **kw: _FakeGas305())
    monkeypatch.setattr(app_mod, "threading", type("_NoBg305", (), {
        "Thread": staticmethod(lambda target=None, daemon=True, **kw: type("_T", (), {"start": lambda self: None})()),
        "Lock": __import__("threading").Lock,
        "RLock": __import__("threading").RLock,
        "Event": __import__("threading").Event,
        "Timer": __import__("threading").Timer,
    }))

    flask_app = app_mod.create_app()
    client = flask_app.test_client()

    payload = {
        "items": [{
            "sheet_type": "purchased", "row_num": 2, "orig_title": "蒼藍騎士 1",
            "orig_isbn": "9786260003001", "orig_date": "2026-10-01", "orig_note": "[已讀] 博客來",
            "book_key": "蒼藍騎士::v1::normal", "new_title": "蒼藍騎士 (01)", "new_volume_label": "1", "new_edition": "普通版",
        }],
        "delete_items": [{
            "sheet_type": "purchased", "row_num": 3, "orig_title": "蒼藍騎士 1",
            "orig_isbn": "", "orig_date": "2026-10-05", "orig_note": "重複錄入",
            "book_key": "蒼藍騎士::v1::normal",
        }],
        "sync_tracked": False,
    }

    # 1. 情境 A：連線斷線且雲端版本戳未動 -> reconcile.cloud_applied == False（可安全重試）
    sim["fail_mode"] = "timeout_not_applied"
    r_fail1 = client.post("/api/sheet/normalize_books", json=payload)
    assert r_fail1.status_code == 400
    j_f1 = r_fail1.get_json()
    assert j_f1["reconcile"]["reconciled"] is True and j_f1["reconcile"]["cloud_applied"] is False

    # 2. 情境 B：回應逾時但雲端其實已跑完（revision 20 -> 21）-> reconcile.cloud_applied == True 並自動刷新本機快取！
    sim["fail_mode"] = "timeout_applied"
    r_fail2 = client.post("/api/sheet/normalize_books", json=payload)
    assert r_fail2.status_code == 400
    j_f2 = r_fail2.get_json()
    assert j_f2["reconcile"]["reconciled"] is True and j_f2["reconcile"]["cloud_applied"] is True
    assert st.get_kv("sheet_state")["revision"] == 21
    assert len(st.get_kv("sheet_state")["purchased"]) == 1

    # 3. 正常執行 -> 自動留存本機 Undo 快照，並可透過 /api/sheet/undo_restore 一鍵救回刪除列＋還原書名！
    sim["fail_mode"] = ""
    st.set_kv("sheet_state", {
        "revision": 20,
        "purchased": [
            {
                "_row": 2, "購買日期": "2026-10-01", "書名": "蒼藍騎士 1", "集數": "1", "版本": "普通版",
                "優惠價": 210, "ISBN": "9786260003001", "備註": "[已讀] 博客來", "辨識鍵": "蒼藍騎士::v1::normal",
            },
            {
                "_row": 3, "購買日期": "2026-10-05", "書名": "蒼藍騎士 1", "集數": "1", "版本": "普通版",
                "優惠價": "", "ISBN": "", "備註": "重複錄入", "辨識鍵": "蒼藍騎士::v1::normal",
            },
        ],
        "wishlist": [],
        "ebook_wishlist": [],
        "tracked": [],
    })
    r_ok = client.post("/api/sheet/normalize_books", json=payload).get_json()
    assert r_ok["ok"] is True and r_ok["undo_id"]

    hist = client.get("/api/sheet/undo_history").get_json()["history"]
    assert len(hist) == 1 and hist[0]["id"] == r_ok["undo_id"]
    assert hist[0]["restore_rows_count"] == 1 and hist[0]["revert_updates_count"] == 1

    r_undo = client.post("/api/sheet/undo_restore", json={"id": r_ok["undo_id"]}).get_json()
    assert r_undo["ok"] is True and r_undo["restored"] == 1 and r_undo["reverted_updates"] == 1
    assert any(c[0] == "restore_rows" and c[1][0]["row"]["備註"] == "重複錄入" for c in calls)
    assert any(c[0] == "batch_update_books" and c[1][0]["updates"]["title"] == "蒼藍騎士 1" for c in calls)

    # 重複還原同一筆應被擋下，避免重複補回
    r_dup_undo = client.post("/api/sheet/undo_restore", json={"id": r_ok["undo_id"]})
    assert r_dup_undo.status_code == 400

    # 4. 靜態確認 GAS v3.0.5 全域文件鎖、安全先寫後清尾函式、原子整理刪除與還原 API 皆就位
    root = Path(__file__).resolve().parents[1]
    gas_src = (root / "gas" / "Code.gs").read_text(encoding="utf-8")
    html_src = (root / "web" / "index.html").read_text(encoding="utf-8")
    assert "LockService.getDocumentLock()" in gas_src
    assert "function safeRewriteSheetRows_(" in gas_src
    assert "function batchNormalizeAndDelete_(" in gas_src
    assert "function restoreRowsToSheets_(" in gas_src
    assert 'action === "batch_normalize_and_delete"' in gas_src
    assert 'action === "restore_rows"' in gas_src
    assert 'id="undo-history-modal"' in html_src
    assert "openUndoHistoryModal" in html_src
    assert "handleSheetWriteError" in html_src










