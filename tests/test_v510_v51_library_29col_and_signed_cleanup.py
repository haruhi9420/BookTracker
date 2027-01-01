"""BookTracker v5.1.0 / GAS v5.0.9：標準 29 欄（AC 閱讀心得）、半星評分、完讀標籤、複合簽名活動備註與 UI 整合測試（100% 去識別化）。"""

from __future__ import annotations

from pathlib import Path
import sys
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import app as app_mod
import core.config as cfg_mod
import core.paths as paths_mod
from core.analytics import find_similar_book_groups
from core.storage import LocalStorage


class _SpyGasV510:
    def __init__(self) -> None:
        self.calls: List[tuple[str, Any]] = []
        self.rev = 20

    def is_configured(self) -> bool:
        return True

    def check_revision(self) -> Dict[str, Any]:
        return {"ok": True, "revision": self.rev, "version": app_mod.REQUIRED_GAS_VERSION}

    def apply_sync_batch(self, ops: List[Dict[str, Any]], expected_rev: int = 0, **_kw) -> Dict[str, Any]:
        self.calls.append(("apply_sync_batch", list(ops)))
        self.rev += 1
        return {"ok": True, "revision": self.rev, "results": [{"op_id": op.get("op_id"), "ok": True} for op in ops]}

    def sync_hidden_table(self, table_name: str, rows: List[Dict[str, Any]]) -> Dict[str, Any]:
        self.calls.append(("sync_hidden_table", (table_name, list(rows))))
        return {"ok": True, "table": table_name, "count": len(rows)}

    def sync_tracked_series(self, tracked_list: List[Dict[str, Any]]) -> Dict[str, Any]:
        self.calls.append(("sync_tracked_series", list(tracked_list)))
        return {"ok": True, "revision": self.rev, "count": len(tracked_list)}

    def save_settings_backup(self, snapshot: Dict[str, Any]) -> Dict[str, Any]:
        self.calls.append(("save_settings_backup", snapshot))
        return {"ok": True}


def _setup_v510_env(tmp_path: Path, monkeypatch, state_override: Dict[str, Any]):
    monkeypatch.setattr(paths_mod, "get_app_root", lambda: tmp_path)
    monkeypatch.setattr(paths_mod, "get_bundle_root", lambda: ROOT)
    monkeypatch.setattr(app_mod, "get_app_root", lambda: tmp_path)
    monkeypatch.setattr(app_mod, "get_bundle_root", lambda: ROOT)
    monkeypatch.setattr(cfg_mod, "get_config_path", lambda: tmp_path / "config.json")
    (tmp_path / "data").mkdir(parents=True, exist_ok=True)
    cfg_mod.save_config({
        "gas_url": "https://script.google.com/macros/s/DEMO/exec",
        "gas_token": "demo_token",
        "local_first": {"enabled": True, "debounce_sec": 300},
    })
    spy_gas = _SpyGasV510()
    monkeypatch.setattr(app_mod, "GasClient", lambda *a, **kw: spy_gas)
    storage = LocalStorage()
    storage.set_kv("sheet_state", state_override)
    flask_app = app_mod.create_app()
    flask_app.config["TESTING"] = True
    return flask_app.test_client(), storage, spy_gas


def test_v510_29col_reading_note_half_star_and_auto_finished_date(tmp_path, monkeypatch):
    """單筆編輯寫入 AC 閱讀心得、0.5～5.0 半星評分、切換「已讀」自動寫入 [完讀:YYYY-MM-DD]，且還原點 100% 可退回。"""
    client, storage, _spy = _setup_v510_env(
        tmp_path,
        monkeypatch,
        {
            "version": app_mod.REQUIRED_GAS_VERSION,
            "revision": 20,
            "purchased": [
                {
                    "書名": "星海紀行 (01)",
                    "集數": "1",
                    "版本": "普通版",
                    "系列名": "星海紀行",
                    "辨識鍵": "星海紀行::v1::normal",
                    "系統ID": "rec_v510_1",
                    "ISBN": "9780000005101",
                    "閱讀進度": "未看",
                    "個人評分": "",
                    "備註": "初版書腰",
                    "閱讀心得": "",
                }
            ],
            "wishlist": [],
            "ebook_wishlist": [],
            "tracked": [],
        },
    )

    resp = client.post(
        "/api/sheet/update_book",
        json={
            "sheet_type": "purchased",
            "local_first": True,
            "record_id": "rec_v510_1",
            "book_key": "星海紀行::v1::normal",
            "orig_title": "星海紀行 (01)",
            "updates": {
                "read_status": "已讀",
                "rating": 4.5,
                "reading_note": "世界觀鋪陳極佳，結局留白令人回味。",
            },
        },
    )
    assert resp.status_code == 200
    assert resp.get_json()["ok"] is True

    st = storage.get_kv("sheet_state")
    row = st["purchased"][0]
    assert row["個人評分"] == "4.5"
    assert row["閱讀心得"] == "世界觀鋪陳極佳，結局留白令人回味。"
    assert "[完讀:" in row["備註"] and "初版書腰" in row["備註"]

    # 還原快照應記錄原 reading_note、rating 與 note（v5.1.12 統一存於 SQLite undo_snapshots）
    hist = client.get("/api/sheet/undo_history").get_json()["history"]
    assert hist
    undo_id = hist[0]["id"]
    resp_u = client.post("/api/sheet/undo_restore", json={"id": undo_id, "local_first": True})
    assert resp_u.status_code == 200 and resp_u.get_json()["ok"] is True
    row_after = storage.get_kv("sheet_state")["purchased"][0]
    assert row_after["閱讀心得"] == ""
    assert row_after["個人評分"] == ""
    assert row_after["備註"] == "初版書腰"


def test_v510_normalize_compound_signed_event_note_and_signed_cleanup_list(tmp_path, monkeypatch):
    """一致化精靈撈出全庫待清理簽名書（含複合括號與無括號），清理後活動名寫入 M 備註並僅於空來源時補入 J 書店來源，且還原完整復原。"""
    sheet_state = {
        "version": app_mod.REQUIRED_GAS_VERSION,
        "revision": 21,
        "purchased": [
            {
                "書名": "【第6回測試同人祭+サイン本】範例原創本",
                "集數": "",
                "版本": "同人誌",
                "系列名": "【第6回測試同人祭+サイン本】範例原創本",
                "辨識鍵": "rec_comp_1",
                "系統ID": "rec_comp_1",
                "書店來源": "",
                "備註": "會場入手",
                "簽名書": "",
                "完結": "",
            },
            {
                "書名": "【第6回測試同人祭+サイン本】範例原創本B",
                "集數": "",
                "版本": "同人誌",
                "系列名": "範例原創本B",
                "辨識鍵": "rec_comp_2",
                "系統ID": "rec_comp_2",
                "書店來源": "哈密瓜書店",
                "備註": "",
                "簽名書": "",
                "完結": "",
            },
            {
                "書名": "範例輕小說 (03) サイン本",
                "集數": "3",
                "版本": "普通版",
                "系列名": "範例輕小說",
                "辨識鍵": "rec_bare_3",
                "系統ID": "rec_bare_3",
                "書店來源": "誠品線上",
                "備註": "",
                "簽名書": "",
                "完結": "",
            },
            {
                "書名": "【サイン本抽選付】範例抽獎新刊 (01)",
                "集數": "1",
                "版本": "普通版",
                "系列名": "範例抽獎新刊",
                "辨識鍵": "rec_raffle_4",
                "系統ID": "rec_raffle_4",
                "書店來源": "哈密瓜書店",
                "備註": "",
                "簽名書": "",
                "完結": "",
            },
        ],
        "wishlist": [],
        "ebook_wishlist": [],
        "tracked": [],
    }
    res_scan = find_similar_book_groups(sheet_state)
    cleanup_ids = {b["record_id"] for b in res_scan["signed_cleanup_books"]}
    assert cleanup_ids == {"rec_comp_1", "rec_comp_2", "rec_bare_3"}
    assert "rec_raffle_4" not in cleanup_ids

    client, storage, _spy = _setup_v510_env(tmp_path, monkeypatch, sheet_state)
    resp = client.post(
        "/api/sheet/normalize_books",
        json={
            "local_first": True,
            "sync_tracked": False,
            "items": [
                {
                    "sheet_type": "purchased",
                    "orig_title": "【第6回測試同人祭+サイン本】範例原創本",
                    "book_key": "rec_comp_1",
                    "new_title": "範例原創本",
                    "new_volume_label": "",
                    "new_edition": "同人誌",
                    "signed_book": "是",
                    "event_note": "第6回測試同人祭",
                },
                {
                    "sheet_type": "purchased",
                    "orig_title": "【第6回測試同人祭+サイン本】範例原創本B",
                    "book_key": "rec_comp_2",
                    "new_title": "範例原創本B",
                    "new_volume_label": "",
                    "new_edition": "同人誌",
                    "signed_book": "是",
                    "event_note": "第6回測試同人祭",
                },
                {
                    "sheet_type": "purchased",
                    "orig_title": "範例輕小說 (03) サイン本",
                    "book_key": "rec_bare_3",
                    "new_title": "範例輕小說 (03)",
                    "new_volume_label": "3",
                    "new_edition": "普通版",
                    "signed_book": "是",
                },
            ],
            "delete_items": [],
        },
    )
    assert resp.status_code == 200
    body = resp.get_json()
    assert body["ok"] is True
    undo_id = body["undo_id"]

    by_id = {r["系統ID"]: r for r in storage.get_kv("sheet_state")["purchased"]}
    # rec_comp_1 原書店來源為空 → 備註附加 [活動:...] 且書店來源順帶補入
    assert by_id["rec_comp_1"]["書名"] == "範例原創本"
    assert by_id["rec_comp_1"]["簽名書"] == "是"
    assert "[活動:第6回測試同人祭]" in by_id["rec_comp_1"]["備註"] and "會場入手" in by_id["rec_comp_1"]["備註"]
    assert by_id["rec_comp_1"]["書店來源"] == "第6回測試同人祭"
    # rec_comp_2 原書店來源為「哈密瓜書店」→ 絕不覆蓋，僅備註附加 [活動:...]
    assert by_id["rec_comp_2"]["書店來源"] == "哈密瓜書店"
    assert "[活動:第6回測試同人祭]" in by_id["rec_comp_2"]["備註"]
    # rec_bare_3 無括號尾綴清理並標記簽名
    assert by_id["rec_bare_3"]["書名"] == "範例輕小說 (03)"
    assert by_id["rec_bare_3"]["簽名書"] == "是"

    # 一鍵還原必完整退回原書名、簽名書、備註與書店來源
    ru = client.post("/api/sheet/undo_restore", json={"id": undo_id, "local_first": True})
    assert ru.status_code == 200 and ru.get_json()["ok"] is True
    by_id_rev = {r["系統ID"]: r for r in storage.get_kv("sheet_state")["purchased"]}
    assert by_id_rev["rec_comp_1"]["書名"] == "【第6回測試同人祭+サイン本】範例原創本"
    assert by_id_rev["rec_comp_1"]["簽名書"] == ""
    assert by_id_rev["rec_comp_1"]["備註"] == "會場入手"
    assert by_id_rev["rec_comp_1"]["書店來源"] == ""


def test_v510_slimming_removes_win_task_routes_and_keeps_shelf_prefs_portable(tmp_path, monkeypatch):
    """方案 C Windows 排程路由已移除，shelf_prefs 風格偏好正確收錄於可攜規則快照。"""
    client, _storage, _spy = _setup_v510_env(
        tmp_path,
        monkeypatch,
        {"version": app_mod.REQUIRED_GAS_VERSION, "revision": 22, "purchased": [], "wishlist": [], "ebook_wishlist": [], "tracked": []},
    )
    assert client.post("/api/scheduler/win_task/register", json={}).status_code == 404
    assert client.post("/api/scheduler/win_task/remove", json={}).status_code == 404

    from core.config import export_portable_rules, load_config
    cfg_mod.save_config({"shelf_prefs": {"shelf_style": "wood", "card_density": "minimal", "cover_fit": "fit"}})
    portable = export_portable_rules(load_config())
    assert portable["shelf_prefs"]["shelf_style"] == "wood"
    assert portable["shelf_prefs"]["card_density"] == "minimal"
    assert portable["shelf_prefs"]["cover_fit"] == "fit"

    # v5.1.0 電腦 ⇄ 手機 11 套風格與深淺模式雲端同步（經由 CloudWriteGateway，不可直呼 GAS）
    r_ui = client.post("/api/ui_prefs", json={"theme_style": "vintage_library", "theme_mode": "light"})
    assert r_ui.status_code == 200
    j_ui = r_ui.get_json()
    assert j_ui["ok"] is True
    assert j_ui["ui_prefs"]["theme_style"] == "vintage_library"
    assert j_ui["ui_prefs"]["theme_mode"] == "light"
    portable2 = export_portable_rules(load_config())
    assert portable2["ui_prefs"]["theme_style"] == "vintage_library"
    assert portable2["ui_prefs"]["theme_mode"] == "light"

    # 驗證手機端 HCI（選項 A：移除書架／待購重複拍照鈕、雙底部抽屜、11 套色票、同人社團 3 段與跟隨電腦風格）
    gs = (ROOT / "gas" / "Code.gs").read_text(encoding="utf-8")
    for tok in (
        "ui_prefs: uiPrefsMob",
        "openMobileFilterSheet",
        "openMobileShelfStyleSheet",
        "toggleMobileFollowDesktop",
        "mcol-sub-circles",
        "mwl-rel-released",
        "m-theme-grid",
    ):
        assert tok in gs, f"gas/Code.gs 缺少手機 HCI / 風格同步元件：{tok}"
    assert "onPhotoPicked(event,'pur')" not in gs
    assert "onPhotoPicked(event,'wl')" not in gs

    # v5.1.6 本機安全優雅關機對口：僅允許 127.0.0.1，拒絕外部 IP
    r_sd_ok = client.post(
        "/api/system/shutdown",
        json={"reason": "unit_test"},
        environ_base={"REMOTE_ADDR": "127.0.0.1"},
    )
    assert r_sd_ok.status_code == 200 and r_sd_ok.get_json()["ok"] is True
    r_sd_deny = client.post(
        "/api/system/shutdown",
        json={"reason": "remote_attack"},
        environ_base={"REMOTE_ADDR": "192.168.1.99"},
    )
    assert r_sd_deny.status_code == 403 and r_sd_deny.get_json()["ok"] is False
