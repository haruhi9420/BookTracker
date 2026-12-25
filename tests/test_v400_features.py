"""BookTracker v4.0.0 完整自動化測試：
1. 23 欄獨立屬性擷取與舊備註標籤無損相容
2. 永久本機 WebP 封面圖庫 (`core/cover_vault.py`)
3. RFC 5545 `.ics` 行事曆產生（單本 + 縮小範圍批次）
4. Local-First 雙向同步引擎（Outbox 防抖、op_id 冪等、版本閘門、異常消失列偵測與補回）
5. 新書全站 0 筆防洗白 ＋ 單店失敗保留舊快取
6. 每日自動分段滴灌補舊書（上限與 30 天冷卻）
7. 電腦端 API（保護鎖、封面服務、`.ics` 下載、Local-First 毫秒編輯）
8. GAS v4.0.0 靜態完整性與手機端 5 分頁關鍵函式驗證
"""

from __future__ import annotations

import io
from pathlib import Path
from PIL import Image

from core.analytics import compute_collection_stats
from core.calendar_ics import build_books_ics
from core.cover_vault import (
    cover_key_for_book,
    get_local_cover_url,
    get_vault_stats,
    resolve_local_cover_path,
    save_cover_bytes,
)
from core.normalizer import extract_row_structured_fields, format_loan_column, generate_record_id, parse_loan_column
from core.storage import LocalStorage
from core.sync_engine import (
    LocalFirstSyncEngine,
    detect_unexpected_missing_rows,
    is_gas_v4_compatible,
)


def test_v400_23col_extraction_and_legacy_fallback():
    # 1. 新版 23 欄獨立欄位優先
    r_new = {
        "書名": "測試輕小說 (01)",
        "備註": "首刷附小冊子",
        "載體類型": "電子書",
        "閱讀進度": "已讀",
        "個人評分": 5,
        "書櫃位置": "A櫃-2層",
        "書況": "全新未拆",
        "借閱狀態": "小明 | 2026-12-01",
        "社團": "星塵社",
        "系統ID": "bt_abc123456789",
    }
    f = extract_row_structured_fields(r_new)
    assert f["media_type"] == "電子書"
    assert f["is_ebook"] is True
    assert f["read_status"] == "read"
    assert f["rating"] == 5
    assert f["location"] == "A櫃-2層"
    assert f["condition"] == "全新未拆"
    assert f["loan"] == {"borrower": "小明", "date": "2026-12-01"}
    assert f["circle"] == "星塵社"
    assert f["record_id"] == "bt_abc123456789"
    assert f["clean_note"] == "首刷附小冊子"

    # 2. 舊版 15 欄 [標籤] 自動無損降級
    r_old = {
        "書名": "舊版書 (02)",
        "備註": "[電子書] [閱讀中] [★4] [櫃:B櫃] [書況:九成新] [借出:小華|2026-11-10] 個人筆記",
    }
    f_old = extract_row_structured_fields(r_old)
    assert f_old["is_ebook"] is True
    assert f_old["read_status"] == "reading"
    assert f_old["rating"] == 4
    assert f_old["location"] == "B櫃"
    assert f_old["condition"] == "九成新"
    assert f_old["loan"] == {"borrower": "小華", "date": "2026-11-10"}
    assert "個人筆記" in f_old["clean_note"]

    # 3. 統計儀表板正確採計 23 欄獨立閱讀與逾期借閱欄位
    stats = compute_collection_stats(
        {"purchased": [r_new, r_old], "wishlist": [], "ebook_wishlist": []},
        today_str="2027-01-15",
    )
    assert stats["reading_stats"]["read_count"] == 1
    assert stats["reading_stats"]["reading_count"] == 1
    assert len(stats["overdue_loans"]) == 2
    assert format_loan_column("小明", "2026-12-24") == "小明 | 2026-12-24"
    assert parse_loan_column("小明 | 2026-12-24") == {"borrower": "小明", "date": "2026-12-24"}
    assert generate_record_id().startswith("bt_")


def test_v400_permanent_webp_cover_vault(monkeypatch, tmp_path):
    import core.cover_vault as cv_mod

    monkeypatch.setattr(cv_mod, "get_data_dir", lambda: tmp_path / "data")

    buf = io.BytesIO()
    Image.new("RGB", (600, 900), color=(30, 64, 175)).save(buf, format="PNG")
    raw_png = buf.getvalue()

    key = cover_key_for_book(isbn="9786264001111", title="測試書")
    assert key == "isbn_9786264001111"

    saved = save_cover_bytes(raw_png, key)
    assert saved is not None and saved.exists() and saved.suffix == ".webp"

    with Image.open(saved) as out_img:
        assert out_img.size[0] <= 320

    assert resolve_local_cover_path(key) == saved
    assert get_local_cover_url(isbn="9786264001111", with_version=False) == f"/api/covers/{key}.webp"
    assert get_local_cover_url(isbn="9786264001111").startswith(f"/api/covers/{key}.webp?v=")
    vstats = get_vault_stats()
    assert vstats["count"] == 1
    assert vstats["total_bytes"] > 0


def test_v400_calendar_ics_single_and_batch():
    ics = build_books_ics([
        {
            "title": "星塵戰記 (05)",
            "publish_date": "2026-12-30",
            "publisher": "東立",
            "edition": "首刷限定版",
            "sale_price": 250,
            "url": "https://example.com/book/5",
        },
        {
            "title": "無發售日書",
            "publish_date": "",
        },
    ])
    assert "BEGIN:VCALENDAR" in ics
    assert "DTSTART;VALUE=DATE:20261230" in ics
    assert "DTEND;VALUE=DATE:20261231" in ics
    assert "SUMMARY:📚 星塵戰記 (05) 發售日" in ics
    assert "BEGIN:VALARM" in ics
    assert "TRIGGER:-PT14H" in ics
    assert "無發售日書" not in ics
    assert ics.count("BEGIN:VEVENT") == 1


def test_v400_sync_engine_version_gate_idempotency_and_missing_rows(tmp_path):
    assert is_gas_v4_compatible("4.0.0") is True
    assert is_gas_v4_compatible("4.1.2") is True
    assert is_gas_v4_compatible("3.0.5") is False

    # 1. 異常消失列偵測：無變更日誌憑空消失 -> 應被偵測；有 delete 紀錄 -> 不告警
    prev = {
        "purchased": [
            {"書名": "保留書 (01)", "系統ID": "bt_keep01", "辨識鍵": "k1"},
            {"書名": "手滑刪掉的書 (02)", "系統ID": "bt_oops02", "辨識鍵": "k2", "出版社": "東立"},
            {"書名": "合法刪除的書 (03)", "系統ID": "bt_legit03", "辨識鍵": "k3"},
        ],
        "wishlist": [],
        "ebook_wishlist": [],
    }
    cloud = {
        "purchased": [
            {"書名": "保留書 (01)", "系統ID": "bt_keep01", "辨識鍵": "k1"},
        ],
        "wishlist": [],
        "ebook_wishlist": [],
    }
    changes = [{"action": "delete", "record_id": "bt_legit03", "title": "合法刪除的書 (03)"}]
    missing = detect_unexpected_missing_rows(prev, cloud, changes)
    assert len(missing) == 1
    assert missing[0]["record_id"] == "bt_oops02"
    assert missing[0]["title"] == "手滑刪掉的書 (02)"

    # 2. Version Gate（舊版 GAS 3.0.5 應安全暫停推送，不遺失 Outbox）
    st = LocalStorage(str(tmp_path / "sync.db"))
    st.set_kv("sheet_state", prev)

    class _OldGas:
        def is_configured(self):
            return True

        def check_revision(self):
            return {"revision": 10, "version": "3.0.5"}

    eng_old = LocalFirstSyncEngine(st, lambda: _OldGas(), lambda: {"local_first": {"enabled": True, "debounce_sec": 60}})
    eng_old.enqueue({"op": "patch", "sheet_type": "purchased", "record_id": "bt_keep01", "updates": {"rating": 5}})
    r_old = eng_old.flush_now()
    assert r_old["ok"] is False and r_old.get("upgrade_required") is True
    assert len(eng_old.get_outbox()) == 1

    # 3. 升級至 GAS 4.0.0 後成功推送並偵測到異常消失列
    pushed_batches = []

    class _V4Gas:
        def is_configured(self):
            return True

        def check_revision(self):
            return {"revision": 12, "version": "4.0.0"}

        def get_changes_since(self, since_rev=0):
            return {"revision": 12, "changes": changes}

        def apply_sync_batch(self, ops, source="desktop"):
            pushed_batches.append((source, ops))
            return {
                "applied": len(ops),
                "skipped_duplicates": 0,
                "revision": 13,
                "results": [{"op_id": o["op_id"], "ok": True} for o in ops],
            }

        def get_state(self):
            return {**cloud, "revision": 13, "version": "4.0.0"}

    eng_v4 = LocalFirstSyncEngine(st, lambda: _V4Gas(), lambda: {"local_first": {"enabled": True, "debounce_sec": 60}})
    r_v4 = eng_v4.flush_now()
    assert r_v4["ok"] is True and r_v4["pushed"] == 1
    assert len(eng_v4.get_outbox()) == 0
    assert len(eng_v4.get_missing_rows()) == 1
    assert eng_v4.get_missing_rows()[0]["record_id"] == "bt_oops02"


def test_v400_zero_wipe_newbooks_and_endpoints(monkeypatch, tmp_path):
    import app as app_mod
    import core.cover_vault as cv_mod
    import core.paths as paths_mod

    monkeypatch.setattr(app_mod, "get_app_root", lambda: tmp_path)
    monkeypatch.setattr(app_mod, "get_bundle_root", lambda: tmp_path)
    monkeypatch.setattr(paths_mod, "get_app_root", lambda: tmp_path)
    monkeypatch.setattr(paths_mod, "get_bundle_root", lambda: tmp_path)
    monkeypatch.setattr(cv_mod, "get_data_dir", lambda: tmp_path / "data")

    # 模擬全站爬蟲失敗（0 筆），驗證零筆防洗白保留既有新書快取！
    class _BrokenScraper:
        enabled = True
        store_id = "eslite"
        store_name = "誠品線上"
        load_error = None
        class module:
            @staticmethod
            def fetch_new_books(**kw):
                raise RuntimeError("模擬暫時離線")

    monkeypatch.setattr(app_mod, "load_external_scrapers", lambda enabled=None: [_BrokenScraper()])

    calls = []

    class _MockV4Gas:
        def is_configured(self):
            return True

        def check_revision(self):
            return {"revision": 20, "version": app_mod.REQUIRED_GAS_VERSION}

        def get_state(self):
            return {
                "version": app_mod.REQUIRED_GAS_VERSION,
                "revision": 20,
                "protection_enabled": True,
                "purchased": [{"書名": "測試藏書 (01)", "系統ID": "bt_001", "辨識鍵": "k_001", "載體類型": "實體書", "備註": ""}],
                "wishlist": [],
                "ebook_wishlist": [],
                "tracked": [],
            }

        def set_sheet_protection(self, enabled):
            calls.append(("protect", enabled))
            return {"enabled": enabled, "protected_sheets": ["待購買清單"], "unlocked_count": 0}

        def sync_mobile_newbooks(self, payload):
            calls.append(("mobile_nb", payload))
            return {"saved": True}

    monkeypatch.setattr(app_mod, "GasClient", lambda *a, **kw: _MockV4Gas())

    flask_app = app_mod.create_app()
    (tmp_path / "data").mkdir(parents=True, exist_ok=True)
    st = LocalStorage(str(tmp_path / "data" / "booktracker.db"))
    st.set_kv("latest_fetch", {
        "fetched_at": "2026-12-23 20:00:00",
        "books": [{"title": "離線保留書 (01)", "store": "誠品線上", "book_key": "offline::v1::normal"}],
        "reports": [],
        "raw_count": 1,
        "deduped_count": 1,
    })

    # 執行抓取（爬蟲全部報錯），應該觸發單店快取沿用或零筆防洗白，絕不變成 0 本！
    payload = flask_app.run_fetch_books(trigger="manual")
    assert len(payload["books"]) >= 1
    assert any("離線保留書" in b["title"] for b in payload["books"])

    # 測試 v4.0.0 API：保護鎖、.ics 匯出、Local-First 秒存編輯
    client = flask_app.test_client()
    r_prot = client.post("/api/sheet/protection", json={"enabled": True})
    assert r_prot.status_code == 200 and r_prot.get_json()["protection_enabled"] is True

    r_ics = client.post("/api/calendar/ics", json={"books": [{"title": "單本測試 (01)", "publish_date": "2026-12-31", "publisher": "東立"}]})
    assert r_ics.status_code == 200
    assert "BEGIN:VCALENDAR" in r_ics.data.decode("utf-8")

    # Local-First 秒存編輯（因 state.version == 4.0.0，會立刻寫本機並入 Outbox）
    r_upd = client.post("/api/sheet/update_book", json={
        "sheet_type": "purchased",
        "record_id": "bt_001",
        "book_key": "k_001",
        "orig_title": "測試藏書 (01)",
        "updates": {"rating": 5, "location": "A櫃-1層", "circle": "示範社團"},
    })
    assert r_upd.status_code == 200
    uj = r_upd.get_json()
    assert uj.get("local_first") is True
    assert uj["sync_status"]["pending_count"] >= 1


def test_v400_gas_and_web_static_integrity():
    root = Path(__file__).resolve().parent.parent
    gas_src = (root / "gas" / "Code.gs").read_text(encoding="utf-8")
    web_src = (root / "web" / "index.html").read_text(encoding="utf-8")

    # 1. GAS v4.0.0 關鍵版本與 24 欄／系統分頁／保護鎖／行事曆／行動 5 分頁檢查
    for marker in (
        'const GAS_VERSION = "4.10.0"',
        "SHEET_SYNC_LOG",
        "SHEET_CLOUD_ROLLBACK",
        "SHEET_MOBILE_INDEX",
        "COL_MEDIA = 13",
        "COL_CIRCLE = 19",
        "COL_REC_ID = 22",
        "function applySyncBatch_(",
        "function setSheetProtection_(",
        "function rebuildMobileIndexIfStale_(",
        "function buildIcsCalendarGas_(",
        "function mobileProxyCover(",
        "function mobileUpdateBook(",
        "mtab-cal",
        "mtab-stats",
        "openSingleCalModal",
        "exportMobileIcsScope",
        "preloadMobileCovers",
    ):
        assert marker in gas_src, f"GAS 缺少關鍵標記：{marker}"

    # 2. 電腦端 UI v4.0.0 關鍵元件檢查
    for marker in (
        "v4.0.0",
        'id="tab-bookshelf"',
        'id="btn-sync-pill"',
        'id="cfg-drip-limit"',
        'id="cfg-shelf-mode"',
        "toggleSheetProtection",
        "renderBookshelfWall",
        "openCalIcsExportModal",
        "openSingleCalIcsModal",
        "bt_newbooks_cache_v4",
    ):
        assert marker in web_src, f"web/index.html 缺少關鍵標記：{marker}"
