"""
BookTracker v5.0.4 綜合整合測試（方案 B，100% 去識別化）：
1. routes/lookup.py（電腦端 ↔ 瀏覽器伴侶擴充套件「博客來即時搜尋代搜中繼」）：
   - 擴充套件離線時零延遲自動跳過（extension_offline）
   - 擴充套件在線輪詢 /api/books/ext_search_books_queue 並回傳 /api/books/ext_search_books_result 時，
     即時喚醒等待中的請求並標準化為「博客來(套件代搜)」候選書
2. 電腦端讀冊生活 TAAZE 新版 <div class="media" data-TITLE_MAIN=...> 與東立書號（NE...）直查解析驗證
3. gas/Code.gs v5.0.4：手機端台灣 IP 直連誠品/openBD、國圖 &ensp; 修復、金石堂多 class displayunit 修復、
   讀冊新版 data-TITLE_MAIN 修復、誠品 MM/DD/YYYY 日期修復、東立書號直查、博客來捷徑與診斷列
4. browser_extension v5.0.4：manifest.json 涵蓋 search.books.com.tw 與 background.js 代搜解析
"""

from __future__ import annotations

import json
from pathlib import Path
import threading
import time
from types import SimpleNamespace

import app as app_mod
import core.config as cfg_mod
import core.logger as log_mod
import core.paths as paths_mod
from routes.lookup import BooksExtSearchRelay, get_books_ext_search_relay

ROOT = Path(__file__).resolve().parents[1]


def _setup_env(tmp_path, monkeypatch):
    monkeypatch.setattr(paths_mod, "get_app_root", lambda: tmp_path)
    monkeypatch.setattr(paths_mod, "get_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr(paths_mod, "get_logs_dir", lambda: tmp_path / "logs")
    monkeypatch.setattr(cfg_mod, "get_config_path", lambda: tmp_path / "config.json")
    monkeypatch.setattr(app_mod, "get_app_root", lambda: tmp_path)
    monkeypatch.setattr(app_mod, "get_logs_dir", lambda: tmp_path / "logs")
    monkeypatch.setattr(log_mod, "_GLOBAL_LOGGER", log_mod.ActionLogger(logs_dir=tmp_path / "logs"))


def test_books_ext_search_relay_offline_skip_and_online_roundtrip(tmp_path, monkeypatch):
    _setup_env(tmp_path, monkeypatch)
    import routes.lookup as lookup_mod
    fresh_relay = BooksExtSearchRelay()
    monkeypatch.setattr(lookup_mod, "_GLOBAL_RELAY", fresh_relay)
    monkeypatch.setattr(app_mod, "get_books_ext_search_relay", lambda: fresh_relay)

    client = app_mod.create_app().test_client()

    # 1. 擴充套件尚未報到 → 零延遲跳過，不阻塞電腦端
    t0 = time.monotonic()
    r_off = client.post("/api/books/ext_search_books_request", json={"query": "9786260000001", "isbn": "9786260000001"})
    elapsed = time.monotonic() - t0
    assert r_off.status_code == 200
    body_off = r_off.get_json()
    assert body_off["ok"] is True and body_off["status"] == "extension_offline"
    assert elapsed < 0.5

    # 2. 擴充套件先輪詢一次建立心跳 → 進入在線狀態
    q0 = client.get("/api/books/ext_search_books_queue").get_json()
    assert q0["ok"] is True and q0["tasks"] == []
    assert fresh_relay.is_online() is True

    # 3. 模擬背景擴充套件領取任務並回報博客來解析結果，即時喚醒等待請求
    def _fake_extension_worker():
        for _ in range(30):
            qr = client.get("/api/books/ext_search_books_queue").get_json()
            tasks = qr.get("tasks") or []
            if tasks:
                t = tasks[0]
                client.post("/api/books/ext_search_books_result", json={
                    "req_id": t["req_id"],
                    "status": "ok",
                    "items": [
                        {
                            "title": "星塵冒險譚 (01) 首刷附錄版",
                            "author": "測試作家",
                            "illustrator": "測試繪師",
                            "publisher": "東立出版社",
                            "publish_date": "2026-11-30",
                            "list_price": "250",
                            "sale_price": "225",
                            "isbn": "9786260000001",
                            "url": "https://www.books.com.tw/products/0010999999",
                            "image_url": "https://im1.book.com.tw/image/getImage?i=0010999999",
                        }
                    ],
                })
                return
            time.sleep(0.03)

    th = threading.Thread(target=_fake_extension_worker, daemon=True)
    th.start()

    r_on = client.post(
        "/api/books/ext_search_books_request",
        json={"query": "9786260000001", "isbn": "9786260000001", "timeout_sec": 3.0},
    )
    th.join(timeout=2.0)
    assert r_on.status_code == 200
    body_on = r_on.get_json()
    assert body_on["ok"] is True and body_on["status"] == "ok" and body_on["count"] == 1
    it0 = body_on["items"][0]
    assert it0["store"] == "博客來(套件代搜)"
    assert it0["publisher"] == "東立"
    assert it0["isbn"] == "9786260000001"
    assert it0["illustrator"] == "測試繪師"


def test_desktop_taaze_new_dom_and_tongli_code_lookup(tmp_path, monkeypatch):
    _setup_env(tmp_path, monkeypatch)

    fake_taaze_html = """
    <div class="media" onMouseDown="mining(this);return false;"
      data-listprice_28="250" data-saleprice_28="237"
      data-TITLE_MAIN="測試冒險物語（1）（首刷附錄版）"
      data-PUBNM_MAIN="東立">
      <div data-bg_url="//media.taaze.tw/showLargeImage.html?sc=11101100001" class="cover_frame"></div>
      <div class="info_frame">
        <h4><a href="https://www.taaze.tw/products/11101100001.html">測試冒險物語（1）</a></h4>
        <div class="author">作者：<a href="#">測試作者A</a></div>
        <div>出版日期：2026-11-30</div>
      </div>
    </div>
    """
    fake_tongli_html = """
    <html><head>
      <meta property="og:title" content="測試冒險物語（首刷附錄版） - 測試作者A" />
      <meta property="og:image" content="https://www.tongli.com.tw/ComicImages/Images/NE0001/NE0001001A/NE0001001A.jpg" />
    </head><body>
      <span id="ContentPlaceHolder1_UplineDate">2026/11/30</span>
      <span id="ContentPlaceHolder1_ISBN">978-626-000-001-5</span>
      <span id="ContentPlaceHolder1_Price">250 元</span>
    </body></html>
    """

    def _fake_get(url, *args, **kwargs):
        if "taaze.tw" in url:
            return SimpleNamespace(status_code=200, text=fake_taaze_html)
        if "tongli.com.tw/BooksDetail.aspx" in url:
            return SimpleNamespace(status_code=200, text=fake_tongli_html)
        return SimpleNamespace(status_code=404, text="", json=lambda: {})

    from scrapers import taaze as taaze_mod

    class _TaazeLoaded:
        store_id = "taaze"
        store_name = "讀冊生活"
        enabled = True
        supports_search = True
        supports_new_books = False
        module_kind = "catalog"
        load_error = ""
        module = taaze_mod

    monkeypatch.setattr(app_mod, "load_external_scrapers", lambda *a, **kw: [_TaazeLoaded()])
    monkeypatch.setattr(app_mod.requests, "get", _fake_get)
    monkeypatch.setattr(taaze_mod.requests, "get", _fake_get)
    monkeypatch.setattr(app_mod.requests, "Session", lambda: SimpleNamespace(get=_fake_get, post=_fake_get))

    client = app_mod.create_app().test_client()
    # 1. 測試讀冊新版 DOM（以 ISBN 查詢）
    r_isbn = client.post("/api/barcode/lookup_keyword", json={"keyword": "9786260000015", "isbn": "9786260000015"})
    assert r_isbn.status_code == 200
    d_isbn = r_isbn.get_json()
    tz_hits = [c for c in (d_isbn.get("candidates") or []) if c.get("store") == "讀冊生活"]
    assert len(tz_hits) == 1
    assert tz_hits[0]["publisher"] == "東立"
    assert tz_hits[0]["list_price"] == 250 and tz_hits[0]["sale_price"] == 237
    assert tz_hits[0]["image_url"].startswith("https://media.taaze.tw/")

    # 2. 測試東立書號直查（NE0001001A）
    r_bd = client.post("/api/barcode/lookup_keyword", json={"keyword": "NE0001001A"})
    assert r_bd.status_code == 200
    d_bd = r_bd.get_json()
    tl_hits = [c for c in (d_bd.get("candidates") or []) if c.get("store") == "東立官網"]
    assert len(tl_hits) == 1
    assert tl_hits[0]["isbn"] == "9786260000015"
    assert tl_hits[0]["publisher"] == "東立"
    assert tl_hits[0]["publish_date"] == "2026-11-30"


def test_v504_gas_and_extension_static_contracts():
    gas_src = (ROOT / "gas" / "Code.gs").read_text(encoding="utf-8")
    for tok in (
        'const GAS_VERSION = "5.0.24";',
        "fetchMobileDirectSources",
        "holmes.eslite.com/v1/search",
        "api.openbd.jp/v1/get",
        "_fmtMobileDiag",
        "search.books.com.tw/search/query/key/",
        "BooksDetail.aspx?Bd=",
        "data-TITLE_MAIN",
        "nbsp|ensp|emsp",
        r"\bdisplayunit\b",
        "diagnostics: diag",
    ):
        assert tok in gas_src, f"gas/Code.gs 缺少 v5.0.4 必要片段：{tok}"

    manifest = json.loads((ROOT / "browser_extension" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["version"] == "5.0.7"
    assert "https://search.books.com.tw/*" in manifest["host_permissions"]

    bg_js = (ROOT / "browser_extension" / "background.js").read_text(encoding="utf-8")
    for tok in ("parseBooksComSearchHtmlBg", "pollBooksSearchRelayOnce", "/api/books/ext_search_books_queue", "/api/books/ext_search_books_result"):
        assert tok in bg_js, f"background.js 缺少 v5.0.4 必要片段：{tok}"
