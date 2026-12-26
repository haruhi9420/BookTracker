"""v4.12.0 單元測試：自訂書架分類（前後端＋手機端）、插件精簡與淺色模式無硬編碼深底檢查。"""

from __future__ import annotations

import json
import re
from pathlib import Path

from core.config import DEFAULT_CONFIG, PORTABLE_RULE_KEYS, load_config, save_config
from core.normalizer import (
    normalize_book_category_value,
    parse_book_note_tags,
    update_book_note_tags,
)

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_normalize_and_note_tags_custom_categories():
    assert normalize_book_category_value("輕小說") == "novel"
    assert normalize_book_category_value("小說") == "novel"
    assert normalize_book_category_value("漫畫") == "manga"
    assert normalize_book_category_value("同人本") == "doujin"
    assert normalize_book_category_value("auto") == ""
    assert normalize_book_category_value("畫冊／設定集") == "畫冊／設定集"
    assert normalize_book_category_value(" [攻略本] ") == "攻略本"

    note = update_book_note_tags("初版附書腰", book_category="畫冊／設定集")
    assert "[分類:畫冊／設定集]" in note
    parsed = parse_book_note_tags(note)
    assert parsed["book_category"] == "畫冊／設定集"
    assert parsed["clean_note"] == "初版附書腰"

    note2 = update_book_note_tags(note, book_category="novel")
    assert "[分類:輕小說]" in note2
    assert "[分類:畫冊／設定集]" not in note2
    assert parse_book_note_tags(note2)["book_category"] == "novel"

    note3 = update_book_note_tags(note2, book_category="")
    assert "[分類:" not in note3
    assert parse_book_note_tags(note3)["book_category"] == ""


def test_custom_categories_api_add_update_delete(tmp_path, monkeypatch):
    cfg_file = tmp_path / "config.json"
    (tmp_path / "data").mkdir(parents=True, exist_ok=True)
    (tmp_path / "logs").mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr("core.config.get_config_path", lambda: cfg_file)
    monkeypatch.setattr("core.paths.get_config_path", lambda: cfg_file)
    monkeypatch.setattr("core.paths.get_app_root", lambda: tmp_path)
    monkeypatch.setattr("core.paths.get_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr("core.paths.get_logs_dir", lambda: tmp_path / "logs")
    monkeypatch.setattr("core.storage.get_data_dir", lambda: tmp_path / "data")

    assert "custom_shelf_categories" in DEFAULT_CONFIG
    assert "custom_shelf_categories" in PORTABLE_RULE_KEYS

    import app as app_mod

    flask_app = app_mod.create_app()
    client = flask_app.test_client()

    # 1. 新增自訂分類
    r_add = client.post(
        "/api/books/custom_categories",
        json={"action": "add", "name": "畫冊", "icon": "🖼️", "color": "indigo"},
    )
    assert r_add.status_code == 200
    d_add = r_add.get_json()
    assert d_add["ok"] is True
    assert d_add["custom_shelf_categories"] == [{"name": "畫冊", "icon": "🖼️", "color": "indigo"}]

    # 不可重複或使用內建保留字
    r_dup = client.post("/api/books/custom_categories", json={"action": "add", "name": "畫冊"})
    assert r_dup.status_code == 400
    r_res = client.post("/api/books/custom_categories", json={"action": "add", "name": "輕小說"})
    assert r_res.status_code == 400

    # 2. 單本與系列覆寫支援自訂分類
    r_ov = client.post(
        "/api/books/category_override",
        json={"key": "bt_test_001", "series_name": "測試畫集系列", "category": "畫冊"},
    )
    assert r_ov.status_code == 200
    assert r_ov.get_json()["book_category_overrides"]["bt_test_001"] == "畫冊"
    assert r_ov.get_json()["series_category_overrides"]["測試畫集系列"] == "畫冊"

    # 3. 改名同步映射覆寫紀錄
    r_upd = client.post(
        "/api/books/custom_categories",
        json={"action": "update", "old_name": "畫冊", "name": "畫冊／設定集", "icon": "✨", "color": "violet"},
    )
    assert r_upd.status_code == 200
    d_upd = r_upd.get_json()
    assert d_upd["custom_shelf_categories"] == [{"name": "畫冊／設定集", "icon": "✨", "color": "violet"}]
    assert d_upd["book_category_overrides"]["bt_test_001"] == "畫冊／設定集"
    assert d_upd["series_category_overrides"]["測試畫集系列"] == "畫冊／設定集"

    # 4. 刪除並轉移至漫畫
    r_del = client.post(
        "/api/books/custom_categories",
        json={"action": "delete", "name": "畫冊／設定集", "fallback_category": "manga"},
    )
    assert r_del.status_code == 200
    d_del = r_del.get_json()
    assert d_del["custom_shelf_categories"] == []
    assert d_del["book_category_overrides"]["bt_test_001"] == "manga"
    assert d_del["series_category_overrides"]["測試畫集系列"] == "manga"

    # 5. 確認 config 持久化清洗邏輯
    save_config({"custom_shelf_categories": [{"name": "攻略本", "icon": "🎮", "color": "emerald"}]})
    loaded = load_config()
    assert loaded["custom_shelf_categories"] == [{"name": "攻略本", "icon": "🎮", "color": "emerald"}]


def test_extension_popup_simplified_and_versions_synced():
    manifest = json.loads((REPO_ROOT / "browser_extension" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["version"] == "4.12.3"

    popup_html = (REPO_ROOT / "browser_extension" / "popup.html").read_text(encoding="utf-8")
    for removed_id in ("btn-open-books-ln", "btn-open-books-mg", "btn-open-ui"):
        assert removed_id not in popup_html

    gas_src = (REPO_ROOT / "gas" / "Code.gs").read_text(encoding="utf-8")
    assert 'const GAS_VERSION = "4.12.4";' in gas_src
    assert "custom_shelf_categories" in gas_src
    assert 'kind === "append_wishlist"' in gas_src
    assert "toggleMobileDrawerSort" in gas_src
    assert "toggleMobileWlSortDir" in gas_src


def test_v4121_sync_compat_and_backoff_guards(tmp_path):
    from core.storage import LocalStorage
    from core.sync_engine import LocalFirstSyncEngine

    st = LocalStorage(tmp_path / "bt.db")
    # 1. 驗證舊佇列 append_wishlist / append_purchased 自動轉換為標準 upsert
    ops = [
        {"op_id": "op_w1", "op": "append_wishlist", "books": [{"title": "測試電子書 (01)", "target_sheet": "ebook"}]},
        {"op_id": "op_p1", "op": "append_purchased", "books": [{"title": "測試已購書 (02)"}]},
    ]
    send_ops, covered = LocalFirstSyncEngine._coalesce_ops_slice(ops)
    assert send_ops[0]["op"] == "upsert" and send_ops[0]["target_sheet"] == "ebook" and send_ops[0]["sheet_type"] == "ebook"
    assert send_ops[1]["op"] == "upsert" and send_ops[1]["target_sheet"] == "purchased" and send_ops[1]["sheet_type"] == "purchased"
    assert covered == [["op_w1"], ["op_p1"]]

    # 2. 驗證雲端拒絕整批 op 時，不再 1.5s 無限空轉，而是記錄錯誤並退避
    class _RejectGas:
        def is_configured(self): return True
        def check_revision(self): return {"ok": True, "version": "4.12.4", "revision": 10}
        def apply_sync_batch(self, send_ops, source="desktop"):
            return {"ok": True, "applied": 0, "results": [{"op_id": o["op_id"], "ok": False, "error": "模擬雲端拒絕"} for o in send_ops]}

    eng = LocalFirstSyncEngine(
        storage=st,
        gas_factory=lambda: _RejectGas(),
        cfg_loader=lambda: {"local_first": {"enabled": True, "debounce_sec": 3}},
        expected_gas_version="4.12.4",
    )
    eng.enqueue({"op_id": "op_bad", "op": "upsert", "sheet_type": "ebook", "books": [{"title": "測試書"}]})
    res = eng.flush_now()
    if eng._timer is not None:
        eng._timer.cancel()
    assert res["ok"] is False
    assert "模擬雲端拒絕" in res["error"]
    assert eng._consecutive_failures == 1
    assert "模擬雲端拒絕" in eng.get_status()["last_error"]


def test_v4121_desktop_drawer_sort_and_styles():
    html = (REPO_ROOT / "web" / "index.html").read_text(encoding="utf-8")
    for token in (
        "v4.12.4",
        "toggleShelfSeriesDrawerSort",
        "_parseShelfVolSortKey",
        "ssm-custom-cat-btns",
        "ssm-gap-banner",
        'html[data-theme="light"] .log-lvl.SUCCESS',
        'html[data-theme="light"] .pub-watermark',
        "wmLight",
    ):
        assert token in html, f"Missing v4.12.1 UI token: {token}"


def test_index_html_no_hardcoded_dark_backgrounds_in_markup():
    html = (REPO_ROOT / "web" / "index.html").read_text(encoding="utf-8")
    body_part = html.split("</style>", 1)[1]
    dark_bg_re = re.compile(
        r"background(?:-color)?\s*:\s*(?:rgba\(\s*(?:15\s*,\s*23\s*,\s*42|2\s*,\s*6\s*,\s*23|30\s*,\s*41\s*,\s*59|11\s*,\s*18\s*,\s*32)[^)]*\)|#(?:0f172a|1e293b|0b1220|111827|020617))",
        re.I,
    )
    matches = dark_bg_re.findall(body_part)
    assert matches == [], f"Found hardcoded dark backgrounds in HTML/JS body: {matches}"
