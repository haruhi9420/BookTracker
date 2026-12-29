"""
BookTracker v5.0.3 整合測試（完全去識別化）：
1. 統一補齊中心（/api/sheet/enrich_all）100% 經由統一 JobManager + GET /api/jobs/<id>（解除準備中卡死 404），
   預設略過同人誌、透過 CloudWriteGateway（batch_patch）僅更新補齊欄位（100% 保留 28 欄既有資料）、留存還原點、並輸出逐筆詳細失敗 LOG。
2. save_cover_from_url_detailed 精確失敗原因回傳（HTTP 403、佔位圖、非圖片格式、空網址）。
3. 封面下載失敗帳本（cover_failure_ledger）：低頻退避（24h→3天→14天）、換新網址自動解凍、永久跳過與取消跳過。
4. /api/media/cover_failures、/api/media/cover_failures/skip、/api/media/cover_failures/retry API 與逐筆詳細 LOG 驗證。
"""

from __future__ import annotations

import io
import time
from types import SimpleNamespace

from PIL import Image

import app as app_mod
import core.config as cfg_mod
import core.cover_vault as cv_mod
import core.logger as log_mod
import core.paths as paths_mod
from core.storage import LocalStorage


def _make_png_bytes(color=(120, 180, 240)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (120, 160), color=color).save(buf, format="PNG")
    return buf.getvalue()


def _setup_isolated_env(tmp_path, monkeypatch):
    monkeypatch.setattr(paths_mod, "get_app_root", lambda: tmp_path)
    monkeypatch.setattr(paths_mod, "get_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr(paths_mod, "get_logs_dir", lambda: tmp_path / "logs")
    monkeypatch.setattr(cfg_mod, "get_config_path", lambda: tmp_path / "config.json")
    monkeypatch.setattr(app_mod, "get_app_root", lambda: tmp_path)
    monkeypatch.setattr(app_mod, "get_logs_dir", lambda: tmp_path / "logs")
    monkeypatch.setattr(cv_mod, "get_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr(log_mod, "_GLOBAL_LOGGER", log_mod.ActionLogger(logs_dir=tmp_path / "logs"))
    # 重置全域 JobManager 避免跨測試殘留鎖
    import core.job_manager as jm_mod
    monkeypatch.setattr(jm_mod, "_GLOBAL_JOB_MANAGER", jm_mod.JobManager())
    return LocalStorage()


def test_cover_detailed_reasons_and_failure_ledger_lifecycle(tmp_path, monkeypatch):
    _setup_isolated_env(tmp_path, monkeypatch)

    # 1. 佔位圖／空網址／HTTP 403／非圖片格式皆回傳精確原因
    u0, r0 = cv_mod.save_cover_from_url_detailed("", "bk_empty")
    assert u0 is None and "為空" in r0

    u1, r1 = cv_mod.save_cover_from_url_detailed("https://example.com/noimage.jpg", "bk_ph")
    assert u1 is None and ("佔位" in r1 or "警示" in r1)

    monkeypatch.setattr(
        cv_mod.requests,
        "get",
        lambda *a, **kw: SimpleNamespace(status_code=403, content=b"", headers={}),
    )
    u2, r2 = cv_mod.save_cover_from_url_detailed("https://example.com/book_a.jpg", "bk_403")
    assert u2 is None and r2 == "HTTP 403"

    monkeypatch.setattr(
        cv_mod.requests,
        "get",
        lambda *a, **kw: SimpleNamespace(status_code=200, content=b"<html>blocked</html>" * 40, headers={"Content-Type": "text/html; charset=utf-8"}),
    )
    u3, r3 = cv_mod.save_cover_from_url_detailed("https://example.com/book_b.jpg", "bk_html")
    assert u3 is None and "非圖片格式" in r3

    # 2. 失敗帳本低頻退避（24h -> 3天 -> 14天）與網址變更自動解凍
    ledger = {}
    t0 = 1_700_000_000.0
    e1 = cv_mod.record_cover_failure(ledger, cover_key="bk_t1", title="星光測試物語 (01)", store="誠品", url="https://img.example/v1.jpg", reason="HTTP 404", now_ts=t0)
    assert e1["fail_count"] == 1
    assert e1["next_retry_ts"] == t0 + 86400
    assert cv_mod.should_skip_cover_attempt(ledger, "bk_t1", cover_url="https://img.example/v1.jpg", now_ts=t0 + 100) == (True, "cooldown")
    # 網址換成新版 → 自動解凍重試！
    assert cv_mod.should_skip_cover_attempt(ledger, "bk_t1", cover_url="https://img.example/v2.jpg", now_ts=t0 + 100) == (False, "url_changed")

    # 累計 3 次後降為 14 天退避
    cv_mod.record_cover_failure(ledger, cover_key="bk_t1", title="星光測試物語 (01)", url="https://img.example/v1.jpg", reason="HTTP 404", now_ts=t0 + 90000)
    e3 = cv_mod.record_cover_failure(ledger, cover_key="bk_t1", title="星光測試物語 (01)", url="https://img.example/v1.jpg", reason="HTTP 404", now_ts=t0 + 400000)
    assert e3["fail_count"] == 3
    assert e3["next_retry_ts"] == (t0 + 400000) + 14 * 86400

    # 永久跳過
    cv_mod.set_cover_permanent_skip(ledger, "bk_t1", True)
    assert cv_mod.should_skip_cover_attempt(ledger, "bk_t1", cover_url="https://img.example/v9.jpg", now_ts=t0 + 9999999) == (True, "permanent_skip")
    cv_mod.set_cover_permanent_skip(ledger, "bk_t1", False)
    assert cv_mod.should_skip_cover_attempt(ledger, "bk_t1", cover_url="https://img.example/v1.jpg", now_ts=t0 + 500000) == (False, "")


def test_cover_failures_api_skip_and_retry(tmp_path, monkeypatch):
    st = _setup_isolated_env(tmp_path, monkeypatch)
    ledger = {}
    cv_mod.record_cover_failure(
        ledger,
        cover_key="isbn_9789570000123",
        title="月影測試冒險譚 (01)",
        store="金石堂",
        isbn="9789570000123",
        url="https://img.example/moon01.jpg",
        reason="HTTP 503",
    )
    st.set_kv(cv_mod.COVER_FAILURE_LEDGER_KEY, ledger)

    client = app_mod.create_app().test_client()

    # 1. GET 列出失敗紀錄
    r_list = client.get("/api/media/cover_failures").get_json()
    assert r_list["ok"] is True and r_list["active_failed"] == 1 and r_list["permanent_skip_count"] == 0
    assert r_list["items"][0]["last_reason"] == "HTTP 503"

    # 2. 設為永久跳過再取消
    r_sk = client.post("/api/media/cover_failures/skip", json={"cover_key": "isbn_9789570000123", "permanent_skip": True}).get_json()
    assert r_sk["ok"] is True and r_sk["permanent_skip_count"] == 1 and r_sk["active_failed"] == 0
    r_un = client.post("/api/media/cover_failures/skip", json={"cover_key": "isbn_9789570000123", "permanent_skip": False}).get_json()
    assert r_un["ok"] is True and r_un["permanent_skip_count"] == 0 and r_un["active_failed"] == 1

    # 3. 手動重試下載成功 → 自動從失敗帳本除名！
    png = _make_png_bytes()
    monkeypatch.setattr(
        cv_mod.requests,
        "get",
        lambda *a, **kw: SimpleNamespace(status_code=200, content=png, headers={"Content-Type": "image/png"}),
    )
    r_rt = client.post("/api/media/cover_failures/retry", json={"cover_key": "isbn_9789570000123"}).get_json()
    assert r_rt["ok"] is True and r_rt["succeeded"] == 1 and r_rt["failed"] == 0 and r_rt["total"] == 0


def test_unified_enrich_all_uses_job_manager_and_preserves_28_cols(tmp_path, monkeypatch):
    """驗證統一補齊中心不再 404 卡死準備中，略過同人誌，透過 batch_patch 保留 28 欄 AB 作品群組，並留存還原點與逐筆失敗 LOG。"""
    st = _setup_isolated_env(tmp_path, monkeypatch)
    st.set_kv("sheet_state", {
        "version": app_mod.REQUIRED_GAS_VERSION,
        "revision": 5,
        "wishlist": [
            {
                "系統ID": "rec_enr_1",
                "辨識鍵": "白銀勇者傳說::1",
                "書名": "白銀勇者傳說 (01)",
                "作者": "",
                "繪師": "",
                "出版社": "",
                "出版日": "",
                "定價": "",
                "優惠價": "",
                "書店來源": "",
                "連結": "",
                "ISBN": "",
                "書櫃位置": "A1-上層",
                "作品群組": "白銀勇者宇宙",
            },
            {
                "系統ID": "rec_enr_2",
                "辨識鍵": "神祕無結果書::1",
                "書名": "神祕無結果書 (01)",
                "作者": "",
                "出版社": "",
                "ISBN": "",
                "作品群組": "獨立系列",
            },
            {
                "系統ID": "rec_enr_dj",
                "辨識鍵": "測試同人畫冊::1",
                "書名": "測試同人畫冊",
                "社團": "星塵測試社",
                "作者": "",
                "出版社": "",
                "ISBN": "",
            },
        ],
        "ebook_wishlist": [],
        "purchased": [],
        "tracked": [],
    })

    def _fake_enrich_single(book, scrapers, storage, **kwargs):
        if "白銀勇者傳說" in book.title:
            book.author = "白銀作者"
            book.illustrator = "白銀繪師"
            book.publisher = "東立"
            book.isbn = "9789570000888"
            return book, True
        return book, False

    monkeypatch.setattr(app_mod, "enrich_single_book", _fake_enrich_single)
    monkeypatch.setattr(app_mod, "load_external_scrapers", lambda enabled=None: [])

    client = app_mod.create_app().test_client()
    r_start = client.post("/api/sheet/enrich_all", json={"sheets": ["physical"], "mode": "all", "skip_doujin": True})
    assert r_start.status_code == 200
    body = r_start.get_json()
    assert body["ok"] is True
    jid = body["job_id"]
    assert jid.startswith("job_")

    # 輪詢統一 /api/jobs/<jid>（絕不回 404！）
    job = {}
    for _ in range(40):
        rj = client.get(f"/api/jobs/{jid}")
        assert rj.status_code == 200
        job = rj.get_json()["job"]
        if job["status"] in ("completed", "failed", "stopped"):
            break
        time.sleep(0.05)

    assert job["status"] == "completed"
    res_obj = job.get("result") or {}
    assert res_obj["updated_rows"] == 1
    assert res_obj["failed_count"] == 1
    assert res_obj["skipped_doujin"] == 1

    # 檢查 28 欄原有欄位（書櫃位置、作品群組）100% 保留未遺失！
    after_wl = (st.get_kv("sheet_state") or {})["wishlist"]
    b1 = next(x for x in after_wl if x["系統ID"] == "rec_enr_1")
    assert b1["作者"] == "白銀作者"
    assert b1["繪師"] == "白銀繪師"
    assert b1["出版社"] == "東立"
    assert b1["ISBN"] == "9789570000888"
    assert b1["書櫃位置"] == "A1-上層"
    assert b1["作品群組"] == "白銀勇者宇宙"

    # 確認留存還原點與逐筆失敗明細 LOG
    undo_res = client.get("/api/sheet/undo_history").get_json()
    undo_list = undo_res.get("items") or undo_res.get("history") or []
    assert any("統一補齊中心" in str(u.get("label") or "") for u in undo_list)
    logs_res = client.get("/api/logs?module=BOOKS").get_json()
    assert any("神祕無結果書" in str(e.get("details") or "") for e in (logs_res.get("entries") or []))
