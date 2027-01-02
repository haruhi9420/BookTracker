"""
v5.1.18 綜合測試：
- 誠品新版 Holmes API 解析與非 200／429 誠實告警
- 墊腳石 search_book limit=36 修正
- 5 大抽離書目查詢庫（國圖 ISBN／三民／讀冊／openBD／Google Books）模組化載入與解析
- 統一通知通道（dispatch_scraper_health_alert 含真實失敗原因＋Telegram 推播）
- 純 Pillow 離線 EAN-13 / ISBN-13 條碼圖片生成與 0°／90° 雙向還原解碼
- Telegram Bot 三合一查書引擎（fail-closed 白名單、拍照解碼查書、指令、互動按鈕透過注入閘道一鍵入庫）
- 設定頁 4 子分頁重整與模組管理中心改名
"""

from __future__ import annotations

import io
from pathlib import Path
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[1]


def _make_ean13_png_bytes(code13: str, rotate_deg: int = 0) -> bytes:
    """用標準 EAN-13 規範以 Pillow 繪製真實條碼圖片，驗證離線解碼器精準度。"""
    from PIL import Image, ImageDraw
    from core.barcode_decoder import _FIRST_DIGIT_BY_PARITY, _G_PATTERNS, _L_PATTERNS, _R_PATTERNS, is_valid_ean13

    assert is_valid_ean13(code13), f"Invalid EAN-13: {code13}"
    l_inv = {d: pat for pat, d in _L_PATTERNS.items()}
    g_inv = {d: pat for pat, d in _G_PATTERNS.items()}
    r_inv = {d: pat for pat, d in _R_PATTERNS.items()}
    parity_by_first = {v: k for k, v in _FIRST_DIGIT_BY_PARITY.items()}

    bits = [1, 0, 1]  # Start guard
    par_str = parity_by_first[int(code13[0])]
    for idx in range(6):
        d = int(code13[1 + idx])
        pat = l_inv[d] if par_str[idx] == "L" else g_inv[d]
        # L/G: W, B, W, B
        for color, width in zip((0, 1, 0, 1), pat):
            bits.extend([color] * width)
    bits.extend([0, 1, 0, 1, 0])  # Middle guard
    for idx in range(6):
        d = int(code13[7 + idx])
        pat = r_inv[d]
        # R: B, W, B, W
        for color, width in zip((1, 0, 1, 0), pat):
            bits.extend([color] * width)
    bits.extend([1, 0, 1])  # End guard
    assert len(bits) == 95

    mod_px = 4
    margin_x = 40
    margin_y = 30
    w = len(bits) * mod_px + margin_x * 2
    h = 180 + margin_y * 2
    im = Image.new("RGB", (w, h), (250, 250, 250))
    draw = ImageDraw.Draw(im)
    for i, b in enumerate(bits):
        if b == 1:
            x0 = margin_x + i * mod_px
            draw.rectangle([x0, margin_y, x0 + mod_px - 1, h - margin_y], fill=(15, 15, 15))
    if rotate_deg:
        im = im.rotate(rotate_deg, expand=True, fillcolor=(250, 250, 250))
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    return buf.getvalue()


def test_barcode_decoder_pillow_roundtrip_horizontal_and_rotated():
    from core.barcode_decoder import decode_ean13_from_image_bytes, extract_best_isbn_from_image_bytes, is_valid_ean13

    sample_isbn = "9789572681237"  # Compute valid check digit dynamically below
    body12 = "978957268123"
    s = sum(int(ch) * (1 if i % 2 == 0 else 3) for i, ch in enumerate(body12))
    valid_isbn = body12 + str((10 - (s % 10)) % 10)
    assert is_valid_ean13(valid_isbn)
    assert not is_valid_ean13(body12 + str(((10 - (s % 10)) % 10 + 1) % 10))

    png_h = _make_ean13_png_bytes(valid_isbn, rotate_deg=0)
    assert extract_best_isbn_from_image_bytes(png_h) == valid_isbn

    png_v = _make_ean13_png_bytes(valid_isbn, rotate_deg=90)
    assert valid_isbn in decode_ean13_from_image_bytes(png_v)


def test_eslite_holmes_parser_and_honest_warning():
    from scrapers import eslite

    sample_hit = {
        "id": "2683000001001",
        "name": "星辰冒險記 (01)",
        "authors": ["測試作者"],
        "painter": ["測試繪師"],
        "manufacturers": ["測試文化股份有限公司"],
        "publish_time": "2027-01-15T00:00:00Z",
        "final_price": 220,
        "mprice": 250,
        "product_photo_url": "/media/test_cov.jpg",
        "categories": ["中文書 > 輕小說 > 奇幻冒險"],
        "is_ebook": "no",
        "restricted": "no",
        "isbn13": "9780000000002",
    }
    parsed = eslite._parse_hit(sample_hit, category_label="輕小說")
    assert parsed["title"] == "星辰冒險記 (01)"
    assert parsed["publisher"] == "測試文化"
    assert parsed["publish_date"] == "2027-01-15"
    assert parsed["list_price"] == 250
    assert parsed["sale_price"] == 220
    assert parsed["url"] == "https://www.eslite.com/product/2683000001001"
    assert parsed["image_url"] == "https://s.eslite.com/media/test_cov.jpg"
    assert eslite._classify_eslite_category(["中文書 > 動漫畫／圖文"], {"輕小說", "漫畫"}) == "漫畫"

    # 非 200 回應必誠實回報 warning，絕不靜默吞錯
    fake_resp = MagicMock(status_code=503, text="<html>unavailable</html>", headers={"content-type": "text/html"})
    with patch.object(eslite, "_holmes_get", return_value=fake_resp), patch.object(eslite.time, "sleep"):
        res = eslite.fetch_new_books(["輕小說"], limit_per_category=10, config={"eslite_publishers": ["輕小說"]})
    assert res["books"] == []
    assert "HTTP 503" in res["warning"]


def test_tcsb_search_uses_valid_page_size_36():
    from scrapers import tcsb

    captured = {}

    def _fake_get(url, params=None, headers=None, timeout=12):
        captured["params"] = dict(params or {})
        m = MagicMock(status_code=200)
        m.json.return_value = {
            "data": [{
                "name": "測試漫畫 01",
                "url_key": "test-01",
                "sku": "9780000000002",
                "isbn": "9780000000002",
                "prices": {"regular": {"price": 140}, "final": {"price": 119}},
            }]
        }
        return m

    with patch.object(tcsb.requests, "get", side_effect=_fake_get), patch.object(tcsb, "_enrich_with_details"):
        hits = tcsb.search_book("測試漫畫", limit=6)
    assert captured["params"].get("limit") == 36
    assert len(hits) == 1 and hits[0]["title"] == "測試漫畫 01"


def test_dispatch_scraper_health_alert_includes_failure_reasons_and_telegram():
    from core import notifier

    cfg = {
        "notifications": {
            "windows_toast_enabled": False,
            "discord_webhook_url": "https://discord.com/api/webhooks/test/fake",
            "telegram_enabled": True,
            "telegram_bot_token": "12345:TEST_TOKEN",
            "telegram_chat_id": "999888777",
        }
    }
    sent_payloads = []

    def _fake_dc(url, title, desc, color=0, username=""):
        sent_payloads.append(("discord", title, desc))
        return True

    def _fake_tg(tok, cid, title, msg, **kw):
        sent_payloads.append(("telegram", title, msg))
        return True

    with patch.object(notifier, "send_discord_webhook", side_effect=_fake_dc), patch.object(
        notifier, "send_telegram_message", side_effect=_fake_tg
    ):
        res = notifier.dispatch_scraper_health_alert(
            cfg,
            [{"store_id": "eslite", "store_name": "誠品線上", "consecutive_failures": 3, "last_run": {"warning": "HTTP 404 端點除役"}}],
        )
    assert res["webhook"] is True and res["telegram"] is True
    assert len(sent_payloads) == 2
    assert "HTTP 404 端點除役" in sent_payloads[0][2]
    assert "誠品線上" in sent_payloads[1][2]


def test_telegram_bot_whitelist_commands_photo_and_callback():
    from core.telegram_bot import handle_telegram_update

    cfg = {
        "gas_url": "https://script.google.com/macros/s/TEST_DEPLOY/exec",
        "notifications": {
            "telegram_enabled": True,
            "telegram_bot_token": "12345:FAKE",
            "telegram_chat_id": "10001",
            "telegram_allowed_chat_ids": ["10002"],
        },
    }

    class _FakeStorage:
        def get_kv(self, key, default=None):
            if key == "sheet_state":
                return {
                    "purchased": [
                        {"書名": "星辰冒險記 (01)", "作者": "測試作者A", "出版社": "測試社", "社團": "星塵社", "ISBN": "9789572681239", "簽名書": "是", "優惠價": 200},
                    ],
                    "wishlist": [],
                    "ebook_wishlist": [],
                }
            return default if default is not None else {}

    # 1. 未授權 Chat ID 必拒絕（fail-closed）
    r_unauth = handle_telegram_update(
        {"message": {"chat": {"id": 99999}, "text": "/stats"}},
        cfg=cfg,
        storage=_FakeStorage(),
        send_reply=False,
    )
    assert r_unauth["rejected"] is True

    # 2. /stats 與 /circle
    r_st = handle_telegram_update({"message": {"chat": {"id": 10001}, "text": "/stats"}}, cfg=cfg, storage=_FakeStorage(), send_reply=False)
    assert "已購買藏書" in r_st["text_html"] and "簽名書收藏" in r_st["text_html"]

    r_cir = handle_telegram_update({"message": {"chat": {"id": 10002}, "text": "/circle 星塵"}}, cfg=cfg, storage=_FakeStorage(), send_reply=False)
    assert "星辰冒險記" in r_cir["text_html"]

    # 3. 拍照條碼解碼 → 查書 → 互動按鈕透過注入閘道入庫
    body12 = "978957268124"
    s = sum(int(ch) * (1 if i % 2 == 0 else 3) for i, ch in enumerate(body12))
    valid_isbn = body12 + str((10 - (s % 10)) % 10)
    png_bytes = _make_ean13_png_bytes(valid_isbn)

    added_log = []

    def _fake_lookup(q, isbn, c):
        return {
            "best": {
                "title": "新書測試物語 (02)",
                "author": "測試作者B",
                "publisher": "測試社",
                "isbn": valid_isbn,
                "store": "國圖ISBN庫",
            }
        }

    def _fake_quick_add(book, dest):
        added_log.append((book["title"], dest))
        return {"ok": True, "destination": "待購買清單（實體）"}

    r_photo = handle_telegram_update(
        {"message": {"chat": {"id": 10001}, "photo": [{"file_id": "fake_f1"}]}, "_test_photo_bytes": png_bytes},
        cfg=cfg,
        storage=_FakeStorage(),
        lookup_fn=_fake_lookup,
        quick_add_fn=_fake_quick_add,
        send_reply=False,
    )
    assert valid_isbn in r_photo["text_html"]
    assert "新書測試物語 (02)" in r_photo["text_html"]
    cb_data = r_photo["reply_markup"]["inline_keyboard"][0][0]["callback_data"]
    assert cb_data.startswith("add:physical:")

    r_cb = handle_telegram_update(
        {"callback_query": {"id": "cb1", "data": cb_data, "message": {"chat": {"id": 10001}}}},
        cfg=cfg,
        storage=_FakeStorage(),
        quick_add_fn=_fake_quick_add,
        send_reply=False,
    )
    assert added_log == [("新書測試物語 (02)", "wishlist_physical")]
    assert "入庫完成" in r_cb["text_html"]


def test_settings_reorganization_and_gas_webhook_contract():
    html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    assert "書源與書目查詢模組" in html
    assert "統一通知中心" in html
    assert 'id="cfg-sec-routing"' in html
    assert 'id="cfg-sec-barcode"' in html
    assert 'id="cfg-sec-share"' in html
    assert 'id="cfg-tg-token"' in html

    gas_src = (ROOT / "gas" / "Code.gs").read_text(encoding="utf-8")
    assert 'action === "save_telegram_settings"' in gas_src
    assert "function handleTelegramWebhook_(" in gas_src
    assert "https://holmes.eslite.com/v1/search" in gas_src
    assert 'normalizeSignedJs_(r["簽名書"]) === "是"' in gas_src


def test_telegram_quick_add_applies_unified_book_flags(tmp_path, monkeypatch):
    """v5.1.19：驗證 Telegram 互動按鈕一鍵入庫套用 core.rules.title.resolve_book_flag_updates（完結書自動填 Z 完結）。"""
    import app as app_mod
    import core.paths as paths_mod

    monkeypatch.setattr(app_mod, "get_app_root", lambda: tmp_path)
    monkeypatch.setattr(app_mod, "get_bundle_root", lambda: tmp_path)
    monkeypatch.setattr(paths_mod, "get_app_root", lambda: tmp_path)
    monkeypatch.setattr(paths_mod, "get_bundle_root", lambda: tmp_path)

    flask_app = app_mod.create_app()
    svc = flask_app.telegram_service  # type: ignore[attr-defined]
    res = svc._quick_add_fn(
        {
            "title": "星塵物語 (05)(完)",
            "author": "測試作者",
            "publisher": "東立",
            "isbn": "9786260009999",
            "store": "國圖ISBN庫",
        },
        "wishlist_physical",
    )
    assert res["ok"] is True and res["duplicate_skipped"] is False
    st = flask_app.config["BT_CTX"]["storage"].get_kv("sheet_state") or {}
    wl = st.get("wishlist") or []
    assert len(wl) == 1
    assert wl[0]["完結"] == "是"
    assert wl[0]["簽名書"] == ""


def test_telegram_scanner_url_and_detect_chat_id():
    """v5.1.20：驗證掃碼選單網址強制帶 ?page=mobile（含自動補齊自訂 GAS URL）與最近對話自動偵測。"""
    from core.telegram_bot import detect_recent_chat_ids, handle_telegram_update, resolve_scanner_webapp_url

    u1 = resolve_scanner_webapp_url({"gas_url": "https://script.google.com/macros/s/FAKE/exec"})
    assert u1 == "https://script.google.com/macros/s/FAKE/exec?page=mobile"
    u2 = resolve_scanner_webapp_url({
        "gas_url": "https://script.google.com/macros/s/FAKE/exec",
        "gas_token": "tok9",
        "notifications": {"telegram_menu_webapp_url": "https://script.google.com/macros/s/FAKE/exec"},
    })
    assert "page=mobile" in u2 and "token=tok9" in u2

    # 收到未在白名單的訊息仍記錄至記憶體最近對話，方便一鍵抓取 Chat ID
    res_rej = handle_telegram_update(
        {"message": {"chat": {"id": 88776655, "type": "private", "first_name": "測試讀者"}, "text": "/start"}},
        cfg={"notifications": {"telegram_chat_id": "10001"}},
        storage=None,
        send_reply=False,
    )
    assert res_rej["rejected"] is True
    det = detect_recent_chat_ids("12345:FAKE", polling_running=True)
    assert det["ok"] is True
    assert any(c["chat_id"] == "88776655" for c in det["chats"])


def test_telegram_native_menu_navigation_and_group_compatibility():
    """v5.1.21：驗證原生互動選單所有子頁與分頁切換，以及負數群組 Chat ID 零 web_app 相容性。"""
    from core.telegram_bot import handle_telegram_update

    cfg = {
        "gas_url": "https://script.google.com/macros/s/FAKE/exec",
        "notifications": {
            "telegram_enabled": True,
            "telegram_bot_token": "12345:FAKE",
            "telegram_chat_id": "-1001234567890",
            "telegram_allowed_chat_ids": ["10001"],
        },
    }

    class _FakeStorage:
        def get_kv(self, key, default=None):
            if key == "sheet_state":
                return {
                    "purchased": [
                        {"書名": "測試系列 (01)", "作者": "作者甲", "出版社": "東立", "社團": "星塵社", "簽名書": "是", "優惠價": 200},
                        {"書名": "測試系列 (03)", "作者": "作者甲", "出版社": "東立", "簽名書": "", "優惠價": 200},
                    ],
                    "wishlist": [
                        {"書名": "待購實體書 (01)", "作者": "作者乙", "出版社": "東立", "出版日": "2026-01-01", "優惠價": 220},
                    ],
                    "ebook_wishlist": [
                        {"書名": "待購電子書 (02)", "作者": "作者丙", "出版社": "台灣角川", "出版日": "2027-01-05", "優惠價": 180},
                    ],
                }
            if key == "latest_fetch":
                return {
                    "fetched_at": "2027-01-02 12:00:00",
                    "books": [{"title": "關注新書 (04)", "publisher": "東立", "publish_date": "2027-01-04", "is_vip": True}],
                }
            return default if default is not None else {}

    # 群組內呼叫 /menu 應回傳原生主選單且無任何 web_app 鍵
    r_menu = handle_telegram_update(
        {"message": {"chat": {"id": -1001234567890, "type": "supergroup", "title": "追書群"}, "text": "/menu"}},
        cfg=cfg,
        storage=_FakeStorage(),
        send_reply=False,
    )
    assert "追書小幫手選單" in r_menu["text_html"]
    for row in r_menu["reply_markup"]["inline_keyboard"]:
        for btn in row:
            assert "web_app" not in btn

    # 測試各個選單回呼頁面（原地切換）
    for route, expected_kw in (
        ("m:wl:phys:0", "待購實體書"),
        ("m:wl:eb:0", "待購電子書"),
        ("m:wl:rel:0", "已發售待買"),
        ("m:new:0", "關注新書"),
        ("m:gap:0", "測試系列"),
        ("m:stats", "已購買藏書"),
        ("m:sig:0", "測試系列 (01)"),
        ("m:search", "直接查書"),
        ("m:creators", "熱門創作者"),
        ("m:cr_a:0", "作者甲"),
        ("m:cr_c:0", "星塵社"),
        ("m:week:14", "14 天"),
    ):
        r_cb = handle_telegram_update(
            {"callback_query": {"id": "cb_m", "data": route, "message": {"message_id": 42, "chat": {"id": -1001234567890}}}},
            cfg=cfg,
            storage=_FakeStorage(),
            send_reply=False,
        )
        assert r_cb["handled"] is True and r_cb["edited"] is True, f"route={route} failed: {r_cb}"
        assert expected_kw in r_cb["text_html"], f"route={route} missing {expected_kw}: {r_cb['text_html']}"


def test_telegram_interaction_mode_cycle_and_graceful_shutdown_handoff():
    """v5.1.24：驗證預設自動接力、三段循環切換（auto → cloud_24h → off → auto）與關機自動交棒 24H 雲端。"""
    from core import telegram_bot as tb

    assert tb.normalize_interaction_mode({}) == "auto"
    assert tb.next_interaction_mode("auto") == "cloud_24h"
    assert tb.next_interaction_mode("cloud_24h") == "off"
    assert tb.next_interaction_mode("off") == "auto"

    calls = []

    class _FakePoll:
        def start(self):
            calls.append("poll_start")
            return {"ok": True, "running": True}

        def stop(self):
            calls.append("poll_stop")
            return {"ok": True, "running": False}

    class _FakeGas:
        def save_telegram_settings(self, **kw):
            calls.append(("gas_save", kw.get("allowed_chat_ids")))
            return {"ok": True}

    saved = {}

    def _fake_save(patch):
        saved.update(patch.get("notifications") or {})

    cfg_auto = {
        "gas_url": "https://script.google.com/macros/s/FAKE/exec",
        "notifications": {
            "telegram_enabled": True,
            "telegram_bot_token": "12345:FAKE",
            "telegram_chat_id": "10001",
            "telegram_interaction_mode": "auto",
        },
    }

    with patch.object(tb, "configure_gas_webhook", return_value={"ok": True}) as mock_wh, \
         patch.object(tb, "configure_bot_commands_and_menu", return_value={"ok": True}), \
         patch.object(tb, "clear_webhook", return_value={"ok": True}) as mock_clr:
        # 1. 優雅關機時，auto 模式應停止輪詢並自動交棒至 24H GAS Webhook
        r_ho = tb.handoff_to_cloud_webhook_on_shutdown(
            cfg_auto,
            polling_service=_FakePoll(),
            get_gas_fn=lambda: _FakeGas(),
            save_cfg_fn=_fake_save,
            timeout_sec=3.0,
        )
        assert r_ho["ok"] is True
        assert "poll_stop" in calls
        assert any(isinstance(c, tuple) and c[0] == "gas_save" for c in calls)
        assert mock_wh.called

        # 2. 切換至 off 模式應停輪詢並清除 Webhook
        r_off = tb.apply_interaction_mode("off", cfg=cfg_auto, polling_service=_FakePoll(), save_cfg_fn=_fake_save)
        assert r_off["ok"] is True and r_off["interaction_mode"] == "off"
        assert mock_clr.called
        assert saved.get("telegram_interaction_mode") == "off"

        # 3. off 模式下關機不應交棒給雲端
        cfg_off = dict(cfg_auto, notifications=dict(cfg_auto["notifications"], telegram_interaction_mode="off"))
        r_skip = tb.handoff_to_cloud_webhook_on_shutdown(cfg_off, polling_service=_FakePoll())
        assert r_skip["skipped"] is True and r_skip["reason"] == "not_auto_mode"


def test_telegram_v5123_custom_display_rules_and_future_newbooks():
    """v5.1.24：驗證待購 5 篩選×5 排序、新書 4 範圍×4 時間（含未來預購）×4 排序、自訂每頁筆數與 GAS 契約。"""
    from datetime import datetime, timedelta
    from core import telegram_bot as tb

    today = datetime.now()
    past_d = (today - timedelta(days=45)).strftime("%Y-%m-%d")
    same_month_d = today.strftime("%Y-%m-%d")
    future_near = (today + timedelta(days=10)).strftime("%Y-%m-%d")
    future_far = (today + timedelta(days=40)).strftime("%Y-%m-%d")

    cfg = {
        "gas_url": "https://script.google.com/macros/s/FAKE/exec",
        "notifications": {
            "telegram_enabled": True,
            "telegram_bot_token": "12345:FAKE",
            "telegram_chat_id": "10001",
            "telegram_wishlist_default_filter": "unrel",
            "telegram_wishlist_default_sort": "pub_asc",
            "telegram_newbooks_default_filter": "all",
            "telegram_newbooks_default_time": "future",
            "telegram_newbooks_default_sort": "pub_asc",
            "telegram_page_size": 5,
        },
    }
    prefs = tb.get_telegram_display_prefs(cfg)
    assert prefs == {
        "wl_filter": "unrel",
        "wl_sort": "pub_asc",
        "nb_filter": "all",
        "nb_time": "future",
        "nb_sort": "pub_asc",
        "upcoming_days": 30,
        "page_size": 5,
    }
    assert tb.TG_WL_SORT_LABELS["pub_asc"] == "📅 出版 舊→新"
    assert tb.TG_WL_SORT_LABELS["pub_desc"] == "📅 出版 新→舊"
    assert tb.TG_NB_SORT_LABELS["pub_asc"] == "📅 出版 舊→新"
    assert tb.TG_NB_SORT_LABELS["pub_desc"] == "📅 出版 新→舊"

    state = {
        "wishlist": [
            {"書名": "B未來實體遠", "出版社": "角川", "出版日": future_far, "新增日期": "2026-01-01"},
            {"書名": "A已發售實體", "出版社": "東立", "出版日": past_d, "新增日期": "2026-01-05"},
        ],
        "ebook_wishlist": [
            {"書名": "C未來電子近", "出版社": "青文", "出版日": future_near, "新增日期": "2026-01-10"},
        ],
        "purchased": [],
    }
    latest = {
        "fetched_at": "2027-01-02 18:00:00",
        "books": [
            {"title": "未來VIP新書", "publisher": "東立", "publish_date": future_far, "is_vip": True, "status": "new"},
            {"title": "未來追蹤新書", "publisher": "角川", "publish_date": future_near, "is_tracked": True, "status": "tracked"},
            {"title": "未來一般新書", "publisher": "青文", "publish_date": future_near, "status": "new"},
            {"title": "已買過未來書", "publisher": "東立", "publish_date": future_near, "status": "purchased"},
            {"title": "本月今日新書", "publisher": "長鴻", "publish_date": same_month_d, "is_vip": True, "status": "new"},
            {"title": "過去舊新書", "publisher": "尖端", "publish_date": past_d, "is_tracked": True, "status": "tracked"},
        ],
    }

    # 1. m:wl 套用預設規則（unrel + pub_asc）→ 僅含未來兩本且較近的 C 在 B 前面
    t_wl, kb_wl = tb.render_menu_view("m:wl", state=state, latest=latest, cfg=cfg)
    assert "未來未發售" in t_wl and "C未來電子近" in t_wl and "B未來實體遠" in t_wl
    assert "A已發售實體" not in t_wl
    assert t_wl.index("C未來電子近") < t_wl.index("B未來實體遠")

    # 2. m:wl 全部待購 + 依書名排序（A < B < C）
    t_wl_all, kb_wl_all = tb.render_menu_view("m:wl:all:title:0", state=state, latest=latest, cfg=cfg)
    assert "全部待購" in t_wl_all
    assert t_wl_all.index("A已發售實體") < t_wl_all.index("B未來實體遠") < t_wl_all.index("C未來電子近")

    # 3. m:new 套用預設規則（all + future + pub_asc）→ 自動排除已買過書、僅顯示未來 3 本
    t_nb, kb_nb = tb.render_menu_view("m:new", state=state, latest=latest, cfg=cfg)
    assert "全部新書" in t_nb and "未來未發售" in t_nb
    assert "未來VIP新書" in t_nb and "未來追蹤新書" in t_nb and "未來一般新書" in t_nb
    assert "已買過未來書" not in t_nb and "過去舊新書" not in t_nb

    # 4. m:new 指定 vip + month + vip_first
    t_nb_m, _ = tb.render_menu_view("m:new:vip:month:vip_first:0", state=state, latest=latest, cfg=cfg)
    assert "本月今日新書" in t_nb_m and "過去舊新書" not in t_nb_m

    # 5. m:new 指定 tracked + released + pub_desc
    t_nb_r, _ = tb.render_menu_view("m:new:tracked:released:pub_desc:0", state=state, latest=latest, cfg=cfg)
    assert "過去舊新書" in t_nb_r and "未來追蹤新書" not in t_nb_r

    # 6. 所有 inline 按鈕皆無 web_app 且 callback_data 長度嚴格 <= 64 bytes
    for kb in (kb_wl, kb_wl_all, kb_nb):
        for row in kb["inline_keyboard"]:
            for btn in row:
                assert "web_app" not in btn
                if "callback_data" in btn:
                    assert len(btn["callback_data"].encode("utf-8")) <= 64

    # 7. m:week 支援 5 段天數（7/14/30/60/365 全部未來）與翻頁
    t_wk_30, kb_wk_30 = tb.render_menu_view("m:week:30:0", state=state, latest=latest, cfg=cfg)
    assert "30 天內" in t_wk_30 and "C未來電子近" in t_wk_30 and "B未來實體遠" not in t_wk_30
    t_wk_all, kb_wk_all = tb.render_menu_view("m:week:365:0", state=state, latest=latest, cfg=cfg)
    assert "全部未來" in t_wk_all and "C未來電子近" in t_wk_all and "B未來實體遠" in t_wk_all
    for kb in (kb_wk_30, kb_wk_all):
        for row in kb["inline_keyboard"]:
            for btn in row:
                assert "web_app" not in btn
                if "callback_data" in btn:
                    assert len(btn["callback_data"].encode("utf-8")) <= 64

    # 8. GAS Code.gs 同步契約（PROP_TG_DISPLAY_PREFS + TG_UPCOMING_DAYS_ + snap.newbooks + 出版舊→新／新→舊）
    gas_src = (ROOT / "gas" / "Code.gs").read_text(encoding="utf-8")
    for tok in ("PROP_TG_DISPLAY_PREFS", "tgGetDisplayPrefs_", "TG_UPCOMING_DAYS_", "snap.newbooks", '"unrel"', '"future"', "📅 出版 舊→新", "📅 出版 新→舊"):
        assert tok in gas_src, f"gas/Code.gs 缺少契約關鍵字：{tok}"





