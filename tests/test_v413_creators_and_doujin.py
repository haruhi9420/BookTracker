"""v4.13.0 測試：作者／繪師分離、同人社團獨立分頁、白名單與期間新刊偵測、創作者關聯與遷移 API。"""

from __future__ import annotations

from datetime import date

from core.analytics import match_blacklist, match_vip_watch
from core.doujin import (
    build_creator_circle_index,
    build_creators_overview,
    classify_book_creators,
    detect_circle_new_releases,
    find_linked_circles_for_book,
    is_doujin_novel_book,
    parse_doujin_release_date,
    sanitize_circle_entry,
    split_commercial_author_illustrator,
    suggest_creator_circle_links,
)


def test_split_commercial_author_illustrator():
    au, il, split = split_commercial_author_illustrator("原作：星野 / 作畫：月宮")
    assert split is True
    assert au == "星野"
    assert il == "月宮"

    au2, il2, split2 = split_commercial_author_illustrator("霧島 著 / 澄川 繪")
    assert split2 is True
    assert au2 == "霧島"
    assert il2 == "澄川"

    # 單人漫畫家不誤拆
    au3, il3, split3 = split_commercial_author_illustrator("青山剛昌")
    assert split3 is False
    assert au3 == "青山剛昌"
    assert il3 == ""


def test_classify_book_creators_doujin_rules():
    # 一般同人誌預設歸繪師
    au, il, reason = classify_book_creators("白雪老師", "", is_doujin=True, title="C107 新刊插畫集")
    assert au == ""
    assert il == "白雪老師"
    assert "繪師" in reason

    # 同人文字／小說本歸作者
    assert is_doujin_novel_book("異世界短編小説本") is True
    au2, il2, reason2 = classify_book_creators("文字君", "", is_doujin=True, title="異世界短編小説本")
    assert au2 == "文字君"
    assert il2 == ""
    assert "作者" in reason2


def test_new_release_whitelist_source_and_date_window():
    today = date(2026, 12, 26)
    circles = [
        sanitize_circle_entry({"circle_name": "白名單社團A", "melon_circle_id": "1001", "notify_new_releases": True}),
        sanitize_circle_entry({"circle_name": "未開啟社團B", "melon_circle_id": "2002", "notify_new_releases": False}),
    ]
    incoming = [
        {
            "store": "melonbooks",
            "product_id": "9001",
            "title": "近期新刊",
            "circle_name": "白名單社團A",
            "melon_circle_id": "1001",
            "release_date": "2026-12-10",
        },
        {
            "store": "melonbooks",
            "product_id": "9002",
            "title": "三年前舊刊",
            "circle_name": "白名單社團A",
            "melon_circle_id": "1001",
            "release_date": "2023-08-12",
        },
        {
            "store": "melonbooks",
            "product_id": "9003",
            "title": "未開啟社團的新刊",
            "circle_name": "未開啟社團B",
            "melon_circle_id": "2002",
            "release_date": "2026-12-20",
        },
        {
            "store": "melonbooks",
            "product_id": "9004",
            "title": "預約新刊",
            "circle_name": "白名單社團A",
            "melon_circle_id": "1001",
            "release_date": "2027-01-15",
        },
    ]

    # 1. 手動逛網頁（manual_browse）絕不觸發任何新刊通知
    alerts_manual, _ = detect_circle_new_releases(
        {}, incoming, {}, circles_cfg=circles, source="manual_browse", window_days=60, today_override=today
    )
    assert alerts_manual == []

    # 2. 背景排程巡檢（scheduled_crawl）：只通知白名單社團＋60 天內＋未來預約，舊刊與未開啟社團皆過濾
    alerts_sched, _ = detect_circle_new_releases(
        {}, incoming, {}, circles_cfg=circles, source="scheduled_crawl", window_days=60, include_upcoming=True, today_override=today
    )
    titles = [a["title"] for a in alerts_sched]
    assert "近期新刊" in titles
    assert "預約新刊" in titles
    assert "三年前舊刊" not in titles
    assert "未開啟社團的新刊" not in titles

    # 3. 關閉預約時排除未來日期
    alerts_no_up, _ = detect_circle_new_releases(
        {}, incoming, {}, circles_cfg=circles, source="scheduled_crawl", window_days=60, include_upcoming=False, today_override=today
    )
    assert [a["title"] for a in alerts_no_up] == ["近期新刊"]

    assert parse_doujin_release_date("2026年12月25日") == date(2026, 12, 25)


def test_creator_circle_link_overview_and_suggestions():
    circles = [
        sanitize_circle_entry({"circle_name": "月光工坊", "authors": ["Tsukimi", "月見老師"]}),
        sanitize_circle_entry({"circle_name": "晴空堂", "authors": ["青空"]}),
    ]
    sheet_state = {
        "purchased": [
            {"書名": "異世界物語 (01)", "作者": "小說作者甲", "繪師": "月見老師", "出版社": "台灣角川"},
            {"書名": "晴空回憶集", "作者": "", "繪師": "青空羽", "出版社": "東立"},
            {"書名": "夏コミ畫集", "作者": "", "繪師": "Tsukimi", "社團": "月光工坊", "書店來源": "哈密瓜書店"},
        ],
        "wishlist": [],
        "ebook_wishlist": [],
    }

    idx = build_creator_circle_index(circles)
    linked = find_linked_circles_for_book({"author": "小說作者甲", "illustrator": "月見老師"}, idx)
    assert len(linked) == 1
    assert linked[0]["circle_name"] == "月光工坊"

    overview = build_creators_overview(sheet_state, circles)
    assert overview["crossover_count"] >= 1
    cross = [c for c in overview["creators"] if c["is_crossover"]]
    assert any(c["name"] == "Tsukimi" and c["illustrator_count"] == 1 and c["doujin_count"] == 1 for c in cross)

    # 測試自動潛在關聯建議（商業繪師與社團成員高度相似）
    sugs = suggest_creator_circle_links(
        {
            "purchased": [
                {"書名": "輕小說A (01)", "作者": "甲", "繪師": "晴空堂老師", "出版社": "東立"},
            ],
            "wishlist": [],
            "ebook_wishlist": [],
        },
        circles,
    )
    assert any(s["circle_name"] == "晴空堂" and s["creator_name"] == "晴空堂老師" for s in sugs)


def test_vip_and_blacklist_support_illustrators():
    book = {"title": "星塵冒險記 (01)", "author": "原作者A", "illustrator": "神繪師B", "publisher": "台灣角川"}
    ok_vip, reasons_vip = match_vip_watch(book, {"series": [], "authors": [], "illustrators": ["神繪師B"], "keywords": []})
    assert ok_vip is True
    assert any("繪師：神繪師B" in r for r in reasons_vip)

    ok_bl, reasons_bl = match_blacklist(book, {"series": [], "authors": [], "illustrators": ["神繪師B"], "keywords": [], "publishers": [], "genres": []})
    assert ok_bl is True
    assert any("封鎖繪師：神繪師B" in r for r in reasons_bl)


def test_v413_flask_api_whitelist_swap_links_and_migration(tmp_path, monkeypatch):
    """v4.13.0 整合測試：白名單 crawl_queue、一鍵作者⇄繪師互換、創作者關聯 API、遷移審計精靈與靜態標記。"""
    import json
    import pathlib
    import time
    import app as app_mod
    from core.storage import LocalStorage

    monkeypatch.setattr("core.paths.get_app_root", lambda: tmp_path)
    monkeypatch.setattr("core.paths.get_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr("core.paths.get_config_path", lambda: tmp_path / "config.json")
    monkeypatch.setattr("core.config.get_config_path", lambda: tmp_path / "config.json")
    monkeypatch.setattr("core.cover_vault.get_data_dir", lambda: tmp_path / "data")

    flask_app = app_mod.create_app()
    client = flask_app.test_client()

    # 預先寫入本機 sheet_state（含同人本與商業書）
    st = LocalStorage(str(tmp_path / "data" / "booktracker.db"))
    st.set_kv("sheet_state", {
        "version": "5.0.24",
        "revision": 10,
        "purchased": [
            {"書名": "星輝物語 (01)", "作者": "原作A / 繪者：月見老師", "繪師": "", "出版社": "台灣角川", "系統ID": "bt_c1", "辨識鍵": "star::1", "ISBN": "9786261110001"},
            {"書名": "C107 夏日畫集", "作者": "Tsukimi", "繪師": "", "社團": "月光工坊", "書店來源": "哈密瓜書店", "系統ID": "bt_d1", "辨識鍵": "dj::1"},
            {"書名": "C107 短編小説本", "作者": "文字老師", "繪師": "", "社團": "文字工坊", "書店來源": "虎之穴", "系統ID": "bt_d2", "辨識鍵": "dj::2"},
        ],
        "wishlist": [],
        "ebook_wishlist": [],
    })

    # 1. 白名單 crawl_queue 測試：未開啟 notify_new_releases 的社團絕不排入佇列
    client.post("/api/doujin/circles", json={"circle_name": "月光工坊", "authors": ["Tsukimi"], "melon_circle_id": "11111", "notify_new_releases": False})
    client.post("/api/doujin/circles", json={"circle_name": "追新社團", "authors": ["星野"], "melon_circle_id": "22222", "notify_new_releases": True})
    q = client.get("/api/doujin/crawl_queue").get_json()
    assert q["ok"] is True
    assert q["whitelisted_circles_count"] == 1
    assert len(q["tasks"]) == 1
    assert q["tasks"][0]["circle_id"] == "22222"

    # 2. 一鍵切換作者⇄繪師 API
    sw = client.post("/api/books/swap_creator_role", json={
        "sheet_type": "purchased",
        "mode": "to_illustrator",
        "record_id": "bt_d1",
    }).get_json()
    assert sw["ok"] is True and sw["updated"] == 1
    assert sw["items"][0]["author"] == "" and sw["items"][0]["illustrator"] == "Tsukimi"

    # 再按 swap 驗證互換回作者
    sw2 = client.post("/api/books/swap_creator_role", json={
        "sheet_type": "purchased",
        "mode": "swap",
        "record_id": "bt_d1",
    }).get_json()
    assert sw2["ok"] is True and sw2["items"][0]["author"] == "Tsukimi" and sw2["items"][0]["illustrator"] == ""

    # 3. 一鍵建立創作者↔社團關聯並驗證台灣書店 ext_match 回傳 linked_circles
    lk = client.post("/api/doujin/apply_link", json={"circle_name": "月光工坊", "creator_name": "月見老師"}).get_json()
    assert lk["ok"] is True and "月見老師" in lk["circle"]["authors"]

    em = client.post("/api/books/ext_match", json={
        "title": "新輕小說 (01)",
        "author": "原作A",
        "illustrator": "月見老師",
    }).get_json()
    assert em["ok"] is True
    assert any(c["circle_name"] == "月光工坊" for c in em["linked_circles"])

    # 4. 作者／繪師批次校對精靈（統一經由 JobManager 與 /api/jobs/<id>）與安全寫回（CloudWriteGateway + undo_snapshots）
    st_res = client.post("/api/migration/creator_audit/start", json={
        "sheets": ["purchased"],
        "mode": "rules_and_doujin_only",
    }).get_json()
    assert st_res["ok"] is True
    jid = st_res["job_id"]
    job_data = {}
    for _ in range(30):
        resp_j = client.get(f"/api/jobs/{jid}").get_json()
        assert resp_j["ok"] is True
        job_data = resp_j["job"]
        if job_data.get("status") in ("completed", "failed", "stopped"):
            break
        time.sleep(0.05)
    assert job_data["status"] == "completed"
    by_rid = {r["record_id"]: r for r in (job_data.get("result") or {}).get("results") or []}
    assert by_rid["bt_c1"]["new_author"] == "原作A" and by_rid["bt_c1"]["new_illustrator"] == "月見老師"
    assert by_rid["bt_d1"]["new_author"] == "" and by_rid["bt_d1"]["new_illustrator"] == "Tsukimi"
    assert by_rid["bt_d2"]["new_author"] == "文字老師" and by_rid["bt_d2"]["new_illustrator"] == ""

    cm = client.post("/api/migration/creator_audit/commit", json={"items": [by_rid["bt_c1"], by_rid["bt_d1"]]}).get_json()
    assert cm["ok"] is True and cm["updated"] == 2
    after_pur = (st.get_kv("sheet_state") or {})["purchased"]
    r_c1 = next(x for x in after_pur if x["系統ID"] == "bt_c1")
    r_d1 = next(x for x in after_pur if x["系統ID"] == "bt_d1")
    assert r_c1["作者"] == "原作A" and r_c1["繪師"] == "月見老師"
    assert r_d1["作者"] == "" and r_d1["繪師"] == "Tsukimi"
    undo_res = client.get("/api/sheet/undo_history").get_json()
    undo_list = undo_res.get("items") or undo_res.get("history") or []
    assert any("作者／繪師" in str(u.get("label") or "") for u in undo_list)

    # 5. 靜態版本與核心結構檢查（GAS / Web / Extension 全對齊 4.13.0）
    repo = pathlib.Path(__file__).resolve().parent.parent
    gas_src = (repo / "gas" / "Code.gs").read_text(encoding="utf-8")
    for tok in ('const GAS_VERSION = "5.0.24";', 'const SHEET_DOUJIN_CIRCLES = "同人社團";', "const COL_ILLUSTRATOR = 26;", "syncDoujinCircles_", "swapMobFields", "SHEET_TRACKED, SHEET_DOUJIN_CIRCLES"):
        assert tok in gas_src, f"gas/Code.gs missing: {tok}"
    html_src = (repo / "web" / "index.html").read_text(encoding="utf-8")
    for tok in ("v4.13.0", "creator-migration-details", "swapCreatorRoleRow", "dj-subpanel-creators", "toggleDoujinNotify", "cfg-dj-window-preset"):
        assert tok in html_src, f"web/index.html missing: {tok}"
    manifest = json.loads((repo / "browser_extension" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["version"] == "5.0.7"


def test_save_config_windows_lock_retry_and_api_json_errors(tmp_path, monkeypatch):
    """驗證 Windows 檔案暫時鎖定時 save_config 自動重試不崩潰，且所有 /api/* 錯誤必回傳 JSON（絕不回傳 HTML）。"""
    import pathlib
    import app as app_mod
    from core.config import load_config, save_config

    cfg_path = tmp_path / "config.json"
    monkeypatch.setattr("core.paths.get_app_root", lambda: tmp_path)
    monkeypatch.setattr("core.paths.get_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr("core.paths.get_config_path", lambda: cfg_path)
    monkeypatch.setattr("core.config.get_config_path", lambda: cfg_path)
    monkeypatch.setattr("core.cover_vault.get_data_dir", lambda: tmp_path / "data")

    save_config({"monthly_budget_limit": 1000})
    orig_replace = pathlib.Path.replace
    calls = {"n": 0}

    def flaky_replace(self, target):
        calls["n"] += 1
        if calls["n"] <= 2:
            raise PermissionError("simulated Windows AV lock")
        return orig_replace(self, target)

    monkeypatch.setattr(pathlib.Path, "replace", flaky_replace)
    saved = save_config({"monthly_budget_limit": 2500})
    assert saved["monthly_budget_limit"] == 2500
    assert load_config()["monthly_budget_limit"] == 2500
    assert calls["n"] >= 3

    fa = app_mod.create_app()
    fa.config["TESTING"] = False
    c = fa.test_client()
    r404 = c.get("/api/nonexistent_endpoint_xyz")
    assert r404.status_code == 404
    assert r404.is_json and r404.get_json()["ok"] is False


def test_manual_circle_edit_deletes_author_and_prevents_resurrection():
    """驗證手動編輯社團刪除錯誤作者後，不會被合併邏輯、作品快取或試算表回補再次復活。"""
    from core.doujin import build_doujin_catalog, merge_doujin_circle_records

    existing = [
        {
            "id": "dc_demo1",
            "circle_name": "星塵屋",
            "authors": ["主繪師A", "誤抓客座B"],
            "melon_circle_id": "99999",
            "note": "舊備註",
        }
    ]
    # 1. 手動編輯刪除「誤抓客座B」並清空備註
    merged, added, updated = merge_doujin_circle_records(
        existing,
        [{"id": "dc_demo1", "circle_name": "星塵屋", "authors": ["主繪師A"], "melon_circle_id": "99999", "note": ""}],
        replace_fields=True,
    )
    assert added == 0 and updated == 1
    assert merged[0]["authors"] == ["主繪師A"]
    assert merged[0]["note"] == ""
    assert merged[0]["authors_locked"] is True

    # 2. 後續擴充套件自動同步（replace_fields=False）不可把「誤抓客座B」再塞回來
    merged2, _, _ = merge_doujin_circle_records(
        merged,
        [{"circle_name": "星塵屋", "authors": ["主繪師A", "誤抓客座B"], "melon_circle_id": "99999"}],
        replace_fields=False,
    )
    assert merged2[0]["authors"] == ["主繪師A"]

    # 3. build_doujin_catalog 即使作品快取與試算表內仍有「誤抓客座B」，也不得復活
    cat = build_doujin_catalog(
        sheet_state={"purchased": [{"書名": "合本", "社團": "星塵屋", "繪師": "主繪師A / 誤抓客座B"}], "wishlist": [], "ebook_wishlist": []},
        circles_cfg=merged2,
        works_cache={"melonbooks::1": {"title": "合本", "circle_name": "星塵屋", "melon_circle_id": "99999", "authors": ["主繪師A", "誤抓客座B"]}},
    )
    hit = next(c for c in cat["circles"] if c["circle_name"] == "星塵屋")
    assert hit["authors"] == ["主繪師A"]



