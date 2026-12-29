"""
v5.0.1 四大升級整合測試（100% 去識別化）：
1. 創作人共通樞紐方案 B（自動＋手動增量匯入全書庫、無 100 筆上限、排除名單永不復活、還原名單）
2. 全站點擊創作者姓名跳轉 API（/api/persons/by_name：支援已建檔與未建檔虛擬展示牆＋公開模式隔離）
3. 瀏覽器插件簽名本提醒明確區分「🎨 繪師已買（含簽名館）」vs「🏢 僅社團已買（合作本）」vs「⚠️ 繪師＋社團皆已買」
4. 墊腳石爬蟲（scrapers/tcsb.py）978/979/471 條碼擷取、舊快取自動補碼與台灣角川跨店同書去重（只顯示一次）
"""

from __future__ import annotations

import json
from pathlib import Path

import app as app_mod
import core.config as cfg_mod
import core.logger as log_mod
import core.paths as paths_mod
from core.doujin import match_doujin_item
from core.models import BookItem, deduplicate_books
from core.storage import LocalStorage
import scrapers.tcsb as tcsb_mod

ROOT = Path(__file__).resolve().parents[1]


def _setup_v501_env(tmp_path, monkeypatch):
    monkeypatch.setattr(paths_mod, "get_app_root", lambda: tmp_path)
    monkeypatch.setattr(paths_mod, "get_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr(paths_mod, "get_logs_dir", lambda: tmp_path / "logs")
    monkeypatch.setattr(cfg_mod, "get_config_path", lambda: tmp_path / "config.json")
    monkeypatch.setattr(app_mod, "get_app_root", lambda: tmp_path)
    monkeypatch.setattr(app_mod, "get_logs_dir", lambda: tmp_path / "logs")
    monkeypatch.setattr(log_mod, "_GLOBAL_LOGGER", log_mod.ActionLogger(logs_dir=tmp_path / "logs"))

    cfg_mod.save_config({
        "gas_url": "https://script.google.com/macros/s/demo/exec",
        "doujin_circles": [
            {
                "circle_name": "晨曦合作社",
                "authors": ["星野繪師A"],
                "pixiv_url": "https://www.pixiv.net/users/10001",
                "watch_signature": True,
            }
        ],
    })
    st = LocalStorage()
    st.set_kv("sheet_state", {
        "version": app_mod.REQUIRED_GAS_VERSION,
        "revision": 30,
        "wishlist": [],
        "ebook_wishlist": [],
        "purchased": [
            {
                "系統ID": "rec_a1",
                "書名": "銀河冒險譚 (01)",
                "作者": "原作：青空老師",
                "繪師": "插畫：星野繪師A",
                "出版社": "台灣角川",
                "載體類型": "實體書",
                "簽名書": "",
            },
            {
                "系統ID": "rec_dj1",
                "書名": "【サイン本】晨曦畫集 01",
                "作者": "",
                "繪師": "星野繪師A",
                "社團": "晨曦合作社",
                "出版社": "同人誌",
                "載體類型": "實體書",
                "簽名書": "是",
            },
            {
                "系統ID": "rec_junk",
                "書名": "合集測試本 (01)",
                "作者": "不詳 / 非創作者團體X",
                "繪師": "",
                "出版社": "東立",
                "載體類型": "實體書",
            },
        ],
        "tracked": [],
    })
    return app_mod.create_app().test_client(), st


def test_v501_creator_hub_sync_ignore_list_and_by_name_jump(tmp_path, monkeypatch):
    client, _ = _setup_v501_env(tmp_path, monkeypatch)

    # 1. 一鍵全書庫匯入整合（自動剝除 原作：/插畫： 前綴、過濾「不詳」、帶入 Pixiv 連結）
    sync_r = client.post("/api/persons/sync_from_library").get_json()
    assert sync_r["ok"] is True
    assert sync_r["created"] == 3  # 青空老師、星野繪師A、非創作者團體X（「不詳」已過濾）

    lst = client.get("/api/persons").get_json()
    names = {p["display_name"]: p for p in lst["persons"]}
    assert "青空老師" in names and "星野繪師A" in names and "非創作者團體X" in names
    assert "不詳" not in names
    assert names["星野繪師A"]["links"].get("pixiv") == "https://www.pixiv.net/users/10001"
    assert names["星野繪師A"]["commercial_count"] == 1
    assert names["星野繪師A"]["doujin_count"] == 1

    # 2. 移除「非創作者團體X」並加入排除名單（?ignore=1）→ 再次全庫同步絕不復活！
    junk_pid = names["非創作者團體X"]["person_id"]
    del_r = client.delete(f"/api/persons/{junk_pid}?ignore=1").get_json()
    assert del_r["ok"] is True and del_r["ignored"] is True

    sync_again = client.post("/api/persons/sync_from_library").get_json()
    assert sync_again["created"] == 0 and sync_again["skipped_ignored"] == 1
    assert "非創作者團體X" not in {p["display_name"] for p in client.get("/api/persons").get_json()["persons"]}

    # 3. 查詢排除名單並還原後，即可再次匯入
    ign_list = client.get("/api/persons/ignored").get_json()
    assert ign_list["count"] == 1
    nk = ign_list["ignored"][0]["name_key"]
    assert client.delete(f"/api/persons/ignored/{nk}").get_json()["removed"] is True
    assert client.post("/api/persons/sync_from_library").get_json()["created"] == 1

    # 4. 全站點擊創作者跳轉 API（/api/persons/by_name）：支援已建檔與未建檔虛擬展示牆
    wall_hit = client.get("/api/persons/by_name?name=星野繪師A").get_json()
    assert wall_hit["ok"] is True and wall_hit["is_virtual"] is False
    assert wall_hit["commercial_count"] == 1 and wall_hit["doujin_count"] == 1

    wall_virtual = client.get("/api/persons/by_name?name=新登場未建檔老師").get_json()
    assert wall_virtual["ok"] is True and wall_virtual["is_virtual"] is True
    assert wall_virtual["person"]["display_name"] == "新登場未建檔老師"


def test_v501_doujin_match_distinguishes_artist_vs_circle_and_signature_vault(tmp_path, monkeypatch):
    client, st = _setup_v501_env(tmp_path, monkeypatch)
    state = st.get_kv("sheet_state")
    circles = cfg_mod.load_config().get("doujin_circles") or []

    # 另於簽名收藏館新增一筆「白川繪師B」的色紙簽名（尚未買過同人本）
    client.post("/api/signatures", json={
        "visibility": "public",
        "item_title": "白川繪師B 展場色紙",
        "item_type": "色紙",
        "signers": [{"signer_name": "白川繪師B", "role_at_event": "繪師"}],
    })

    # 情況 1：同社團「晨曦合作社」，但合作對象是未買過的「新銳繪師C」→ circle_only！
    r_circle_only = match_doujin_item(
        {"title": "新刊合作本", "circle_name": "晨曦合作社", "authors": ["新銳繪師C"]},
        state,
        circles,
    )
    assert r_circle_only["match_scope"] == "circle_only"
    assert r_circle_only["circle_owned_count"] == 1
    assert r_circle_only["circle_signed_count"] == 1
    assert r_circle_only["artist_owned_count"] == 0
    assert "僅社團" in r_circle_only["any_owned_reason"]
    assert "尚未收過" in r_circle_only["any_owned_reason"]

    # 情況 2：全新社團「他社聯盟」，但本頁繪師是已收過簽名本的「星野繪師A」→ artist_only！
    r_artist_only = match_doujin_item(
        {"title": "跨社團聯名簽名本", "circle_name": "他社聯盟", "authors": ["星野繪師A"]},
        state,
        circles,
    )
    assert r_artist_only["match_scope"] == "artist_only"
    assert r_artist_only["artist_owned_count"] == 2  # 商業 1 + 同人 1
    assert r_artist_only["artist_signed_count"] == 1
    assert r_artist_only["circle_owned_count"] == 0
    assert "本人已收" in r_artist_only["any_owned_reason"]

    # 情況 3：全新社團，但簽名館收過「白川繪師B」的簽名 → 也會觸發 artist_only 簽名提醒！
    r_sig_vault = match_doujin_item(
        {"title": "白川簽名本", "circle_name": "未知新社團", "authors": ["白川繪師B"]},
        state,
        circles,
    )
    assert r_sig_vault["match_scope"] == "artist_only"
    assert r_sig_vault["artist_signed_count"] == 1
    assert r_sig_vault["any_owned_alert"] is True

    # 情況 4：社團與繪師雙重命中 → both！
    r_both = match_doujin_item(
        {"title": "晨曦畫集 02", "circle_name": "晨曦合作社", "authors": ["星野繪師A"]},
        state,
        circles,
    )
    assert r_both["match_scope"] == "both"
    assert "繪師" in r_both["any_owned_reason"] and "社團" in r_both["any_owned_reason"]


def test_v501_tcsb_isbn_471_and_kadokawa_deduplication(tmp_path, monkeypatch):
    # 1. 墊腳石 API item 支援 471 特裝條碼與 978 ISBN（來自 sku / url_key）
    it_471 = tcsb_mod.parse_api_item({
        "name": "【預購】測試異世界特裝 (05) （特裝版）",
        "sku": "4711289635543",
        "url_key": "4711289635543",
        "prices": {"regular": {"price": 750}, "final": {"price": 690}},
    }, category_label="輕小說")
    assert it_471["isbn"] == "4711289635543"

    # 2. 墊腳石 SSR 詳情頁：支援 ISBN13 / 國際條碼 / 471 條碼與 <br> 換行切分
    sample_vhtml = json.dumps(
        "作者：青空老師<br>出版社：台灣角川書店C<br>出版日期：2026/12/25<br>ISBN/ISSN：978-626-400-999-8<br>系列：輕小說"
    )
    fake_html = f"""
    <html><body>
      <div>銷售重點</div><div v-html='{sample_vhtml}'></div>
    </body></html>
    """
    det = tcsb_mod.parse_detail_html(fake_html)
    assert det["isbn"] == "9786264009998"
    assert det["publisher"] == "台灣角川書店"
    assert det["publish_date"] == "2026-12-25"
    assert det["isbn_checked_v"] == 2

    # 3. 舊快取缺少 isbn 時，_enrich_with_details 必須自動重抓補碼！
    cache_file = tmp_path / "tcsb_detail_cache.json"
    cache_file.write_text(json.dumps({
        "https://www.tcsb.com.tw/product/test-item": {
            "isbn": "", "publisher": "台灣角川書店", "publish_date": "2026-12-25", "author": "青空老師"
        }
    }), encoding="utf-8")
    monkeypatch.setattr(tcsb_mod, "_get_cache_path", lambda: cache_file)
    fetched_urls = []
    monkeypatch.setattr(tcsb_mod, "_fetch_product_detail", lambda u: (fetched_urls.append(u), det)[1])
    items = [{"title": "測試輕小說 (01)", "url": "https://www.tcsb.com.tw/product/test-item", "isbn": ""}]
    tcsb_mod._enrich_with_details(items, max_workers=1)
    assert len(fetched_urls) == 1
    assert items[0]["isbn"] == "9786264009998"

    # 4. 墊腳石與台灣角川官網同一本（含 471 特裝條碼）經 deduplicate_books 必合併為單筆！
    b_kado = BookItem.from_raw({
        "title": "測試異世界特裝 (05) （特裝版）",
        "publisher": "台灣角川",
        "publish_date": "2027-01-20",
        "list_price": 750,
        "sale_price": 750,
        "store": "台灣角川官網",
        "url": "https://www.kadokawa.com.tw/products/4711289635543",
        "isbn": "4711289635543",
    })
    b_tcsb = BookItem.from_raw({
        "title": "測試異世界特裝 5 特裝版",
        "publisher": "台灣角川書店",
        "publish_date": "2027-01-20",
        "list_price": 750,
        "sale_price": 690,
        "store": "墊腳石",
        "url": "https://www.tcsb.com.tw/product/4711289635543",
        "isbn": "4711289635543",
    })
    deduped = deduplicate_books([b_kado, b_tcsb])
    assert len(deduped) == 1
    assert deduped[0].isbn == "4711289635543"
    assert len(deduped[0].alt_stores) == 1
