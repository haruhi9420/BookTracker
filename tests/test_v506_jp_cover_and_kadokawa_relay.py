"""
BookTracker v5.0.6 綜合整合測試（100% 去識別化）：
1. core/cover_resolver.py 日文版封面補圖三項強化（A + B + C）：
   - A：搶先預告無 ISBN 新書，誠品尚未上架最新集數時，能從同系列舊集數借得日文原名 (original_name)，且絕不誤借舊集數台版封面
   - B：有日文原名時優先以「日文原名＋集數」查 NDL / openBD 精準取得該集日版單行本封面，再退回 AniList（含漢字友善比對）
   - C：空快取改採 24 小時 TTL（舊版無 empty_checked_at 者自動過期重查，不會永久鎖死文字封面）
2. scrapers/kadokawa_official.py ＋ routes/lookup.py ＋ browser_extension 三層穩定機制：
   - 直連遇 403 時優先退回線上瀏覽器伴侶套件（/api/books/ext_fetch_kadokawa_queue + result）代抓
   - 套件離線或受阻時自動優雅降級由誠品 API 篩選「台灣角川」最新預購新書補位
"""

from __future__ import annotations

import json
from pathlib import Path
import threading
import time
from types import SimpleNamespace

import app as app_mod
import core.config as cfg_mod
import core.cover_resolver as cr_mod
import core.logger as log_mod
import core.paths as paths_mod
from core.models import BookItem
from core.scraper_loader import LoadedScraper
import routes.lookup as lookup_mod
import scrapers.kadokawa_official as kado_mod

ROOT = Path(__file__).resolve().parents[1]


def _setup_env(tmp_path, monkeypatch):
    (tmp_path / "data").mkdir(parents=True, exist_ok=True)
    (tmp_path / "logs").mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(paths_mod, "get_app_root", lambda: tmp_path)
    monkeypatch.setattr(paths_mod, "get_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr(paths_mod, "get_logs_dir", lambda: tmp_path / "logs")
    monkeypatch.setattr(cr_mod, "get_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr(cfg_mod, "get_config_path", lambda: tmp_path / "config.json")
    monkeypatch.setattr(app_mod, "get_app_root", lambda: tmp_path)
    monkeypatch.setattr(app_mod, "get_logs_dir", lambda: tmp_path / "logs")
    monkeypatch.setattr(log_mod, "_GLOBAL_LOGGER", log_mod.ActionLogger(logs_dir=tmp_path / "logs"))


def test_v506_jp_cover_borrow_orig_from_older_volume_and_empty_cache_ttl(tmp_path, monkeypatch):
    _setup_env(tmp_path, monkeypatch)

    # 預先寫入一筆舊版無時間戳的空快取，驗證 v5.0.6 會自動視為過期並重新查詢（不再永久鎖死！）
    book = BookItem.from_raw({
        "title": "星塵見習生物語 13",
        "publisher": "東立",
        "store": "東立官網",
        "publish_date": "2027-01-28",
        "image_url": "",
        "isbn": "",
    })
    ck = book.isbn or book.book_key
    (tmp_path / "data" / "cover_cache.json").write_text(
        json.dumps({"_v": cr_mod.CACHE_VERSION, ck: {"image_url": "", "cover_is_jp": False, "original_name": ""}}),
        encoding="utf-8",
    )

    # 模擬誠品僅有第 12 集（尚無第 13 集），但有日文原書名
    class _FakeEsliteMod:
        @staticmethod
        def search_book(q, config=None, limit=5):
            if "13" in q:
                return []
            return [{
                "title": "星塵見習生物語 12",
                "isbn": "9786260000012",
                "original_name": "星屑の見習い物語 12",
                "image_url": "https://s.eslite.com/old_vol12_cover.jpg",
            }]

    eslite_sc = LoadedScraper(
        store_id="eslite",
        store_name="誠品線上",
        version="1.0",
        description="",
        file_path=tmp_path / "eslite.py",
        module=_FakeEsliteMod,
        supports_search=True,
    )

    openbd_calls = []

    def _fake_openbd(orig, author="", volume_num=None):
        openbd_calls.append((orig, volume_num))
        if "星屑の見習い物語" in orig and volume_num == 13.0:
            return "https://cover.openbd.jp/9784000000013.jpg"
        return ""

    monkeypatch.setattr(cr_mod, "_lookup_openbd_cover_by_jp_title", _fake_openbd)
    monkeypatch.setattr(cr_mod, "_batch_lookup_anilist", lambda qs, batch_size=8: ({}, False))

    cnt = cr_mod.resolve_missing_covers([book], [eslite_sc], config={})
    assert cnt == 1
    # 必須借到舊卷原名並優先用第 13 集向 openBD 查到精準日版封面，絕不誤用第 12 集台版圖！
    assert book.image_url == "https://cover.openbd.jp/9784000000013.jpg"
    assert book.cover_is_jp is True
    assert "星屑の見習い物語" in book.original_name
    assert openbd_calls == [("星屑の見習い物語", 13.0)]


def test_v506_kadokawa_403_falls_back_to_extension_then_eslite(tmp_path, monkeypatch):
    _setup_env(tmp_path, monkeypatch)

    fresh_relay = lookup_mod.KadokawaExtFetchRelay()
    monkeypatch.setattr(lookup_mod, "_KADOKAWA_RELAY", fresh_relay)
    monkeypatch.setattr(lookup_mod, "get_kadokawa_ext_fetch_relay", lambda: fresh_relay)

    # 模擬台灣角川直連永遠 403 Forbidden
    def _raise_403(*args, **kwargs):
        resp = SimpleNamespace(status_code=403)
        raise kado_mod.requests.HTTPError("403 Forbidden", response=resp)

    monkeypatch.setattr(kado_mod, "_scrape_category", _raise_403)

    client = app_mod.create_app().test_client()

    # 情境 1：擴充套件在線 → 優先由擴充套件代抓台灣角川成功回傳！
    q0 = client.get("/api/books/ext_fetch_kadokawa_queue").get_json()
    assert q0["ok"] is True and q0["tasks"] == []
    assert fresh_relay.is_online() is True

    def _fake_ext_worker():
        for _ in range(40):
            qr = client.get("/api/books/ext_fetch_kadokawa_queue").get_json()
            tasks = qr.get("tasks") or []
            if tasks:
                t = tasks[0]
                client.post("/api/books/ext_fetch_kadokawa_result", json={
                    "req_id": t["req_id"],
                    "status": "ok",
                    "items": [{
                        "title": "月光騎士團 (05) 【特裝版】",
                        "category": "輕小說",
                        "publish_date": "2027-04-25",
                        "list_price": 850,
                        "sale_price": 850,
                        "url": "https://www.kadokawa.com.tw/products/4711289699999",
                        "image_url": "https://img.example/kado5.jpg",
                        "isbn": "4711289699999",
                    }],
                })
                return
            time.sleep(0.03)

    th = threading.Thread(target=_fake_ext_worker, daemon=True)
    th.start()
    res_ext = kado_mod.fetch_new_books(categories=["輕小說"], limit_per_category=12)
    th.join(timeout=3.0)
    assert len(res_ext["books"]) == 1
    assert res_ext["books"][0]["store"] == "台灣角川官網(套件同步)"
    assert "瀏覽器擴充套件同步" in res_ext["warning"]

    # 情境 2：擴充套件離線 → 零延遲跳過並優雅降級為誠品 API 台灣角川預購補位！
    offline_relay = lookup_mod.KadokawaExtFetchRelay()
    monkeypatch.setattr(lookup_mod, "_KADOKAWA_RELAY", offline_relay)
    monkeypatch.setattr(lookup_mod, "get_kadokawa_ext_fetch_relay", lambda: offline_relay)

    def _fake_eslite_get(url, *args, **kwargs):
        return SimpleNamespace(
            status_code=200,
            json=lambda: {
                "products": [{
                    "name": "黎明魔法學院 (03)",
                    "author": "測試作者B",
                    "manufacturer": "台灣角川股份有限公司",
                    "manufacturer_date": "04/15/2027",
                    "price": 260,
                    "final_price": 234,
                    "isbn13": "9786260000333",
                    "eslite_sn": "2682999999001",
                    "product_photo_url": "https://s.eslite.com/kado_eslite.jpg",
                    "original_name": "夜明けの魔法学院 3",
                }]
            },
        )

    monkeypatch.setattr(kado_mod.requests, "get", _fake_eslite_get)
    res_es = kado_mod.fetch_new_books(categories=["輕小說"], limit_per_category=12)
    assert len(res_es["books"]) == 1
    assert res_es["books"][0]["store"] == "台灣角川(誠品備援)"
    assert res_es["books"][0]["publish_date"] == "2027-04-15"
    assert res_es["books"][0]["original_name"] == "夜明けの魔法学院 3"
    assert "誠品 API 補位" in res_es["warning"]


def test_v506_extension_kadokawa_relay_static_contracts():
    manifest = json.loads((ROOT / "browser_extension" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["version"] == "5.0.5"
    assert "https://www.kadokawa.com.tw/*" in manifest["host_permissions"]

    bg_js = (ROOT / "browser_extension" / "background.js").read_text(encoding="utf-8")
    for tok in (
        "parseKadokawaCategoryHtmlBg",
        "pollKadokawaRelayOnce",
        "/api/books/ext_fetch_kadokawa_queue",
        "/api/books/ext_fetch_kadokawa_result",
    ):
        assert tok in bg_js, f"background.js 缺少 v5.0.6 必要片段：{tok}"
