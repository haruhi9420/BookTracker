"""
Stage 2 (`v5.0.0`) 整合測試：👤 創作人共通樞紐 ＋ ✍️ 簽名收藏館（100% 去識別化）
==========================================================================
涵蓋：
1. 創作人主檔 CRUD、多重 10 大內建身分＋自訂身分、別名、掃描書庫建議初稿（只建議不自動合併）
2. 創作人合併（同人不同筆名）與拆分（同名不同人）
3. 一站式三區展示牆（商業書籍 ＋ 同人社團與作品 ＋ 簽名收藏）與 ?public_mode=1 隱私隔離
4. 簽名收藏 CRUD、多人聯簽、🌐 可公開 ↔ 🔒 不可公開切換自動實體搬移實拍圖
5. 一鍵轉換既有簽名書（冪等防重複）與刪除寫入本機 undo_snapshots
6. 雲端分流同步（public → 簽名收藏、private → _簽名收藏_私密、persons → _人物主檔）
7. GAS v5.0.0 契約驗證（簽名收藏已正式公開顯示、_簽名收藏_私密維持隱藏鎖定）
"""

from __future__ import annotations

import io
from pathlib import Path

from PIL import Image

import app as app_mod
import core.config as cfg_mod
import core.logger as log_mod
import core.paths as paths_mod
from core.db.repositories.sync_queue_repo import UndoSnapshotsRepository
from core.storage import LocalStorage

ROOT = Path(__file__).resolve().parents[1]


def _setup_env(tmp_path, monkeypatch, fake_gas=None):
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
                "circle_name": "星屑測試社",
                "authors": ["星野測試老師"],
                "notify_new_releases": True,
            }
        ],
    })
    st = LocalStorage()
    st.set_kv("sheet_state", {
        "version": app_mod.REQUIRED_GAS_VERSION,
        "revision": 20,
        "wishlist": [],
        "ebook_wishlist": [],
        "purchased": [
            {
                "系統ID": "rec_com_01",
                "書名": "銀河冒險譚 (01)",
                "作者": "青空測試作家",
                "繪師": "星野測試老師",
                "出版社": "台灣角川",
                "載體類型": "實體書",
                "簽名書": "是",
                "備註": "2026 漫博簽名場",
            },
            {
                "系統ID": "rec_dj_01",
                "書名": "星屑畫集 01",
                "作者": "",
                "繪師": "星野測試老師",
                "社團": "星屑測試社",
                "出版社": "同人誌",
                "載體類型": "實體書",
                "簽名書": "",
            },
        ],
        "tracked": [],
    })
    if fake_gas is not None:
        monkeypatch.setattr(app_mod, "GasClient", lambda url, tok="": fake_gas)
    return app_mod.create_app().test_client()


def _make_png_bytes(color=(120, 180, 240)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (40, 40), color=color).save(buf, format="PNG")
    return buf.getvalue()


def test_persons_drafts_merge_split_and_one_stop_wall(tmp_path, monkeypatch):
    client = _setup_env(tmp_path, monkeypatch)

    # 1. 掃描書庫產生建議初稿（只建議，絕不自動寫入 persons 表）
    r_dr = client.get("/api/persons/suggest_drafts").get_json()
    assert r_dr["ok"] is True
    draft_names = {d["display_name"] for d in r_dr["drafts"]}
    assert "星野測試老師" in draft_names
    assert "青空測試作家" in draft_names

    # 確認此時 persons 仍為空
    assert client.get("/api/persons").get_json()["count"] == 0

    # 2. 建立兩位人物（同一人不同筆名），再合併為一人
    p1 = client.post("/api/persons", json={
        "display_name": "星野測試老師",
        "roles": ["繪師", "漫畫家"],
        "affiliation": "星屑測試社",
    }).get_json()["person"]
    p2 = client.post("/api/persons", json={
        "display_name": "HoshinoTest",
        "roles": ["聲優"],
        "aliases": ["同名別名B"],
    }).get_json()["person"]

    mg = client.post("/api/persons/merge", json={
        "keep_person_id": p1["person_id"],
        "absorb_person_id": p2["person_id"],
    }).get_json()
    assert mg["ok"] is True
    assert set(mg["merged_person"]["roles"]) >= {"繪師", "漫畫家", "聲優"}
    assert "HoshinoTest" in mg["merged_person"]["alias_names"]

    # 3. 拆分「同名別名B」成為獨立人物（解決同名不同人）
    sp = client.post("/api/persons/split", json={
        "person_id": p1["person_id"],
        "alias_name": "同名別名B",
        "new_display_name": "別位同名老師",
        "roles": ["Vtuber"],
    }).get_json()
    assert sp["ok"] is True
    assert sp["new_person"]["display_name"] == "別位同名老師"
    assert "同名別名B" not in sp["source_person"]["alias_names"]

    # 4. 建立公開與私密各一筆簽名給星野測試老師
    client.post("/api/signatures", json={
        "visibility": "public",
        "item_title": "銀河冒險譚 複製簽繪板",
        "item_type": "色紙",
        "sign_style": "親筆簽繪",
        "signers": [{"person_id": p1["person_id"], "signer_name": "星野測試老師", "role_at_event": "繪師"}],
    })
    client.post("/api/signatures", json={
        "visibility": "private",
        "item_title": "含上款抽選簽名色紙",
        "item_type": "色紙",
        "has_dedication": True,
        "dedication_text": "To 測試藏家",
        "signers": [{"person_id": p1["person_id"], "signer_name": "星野測試老師", "role_at_event": "繪師"}],
    })

    # 5. 一站式三區展示牆（一般模式 vs 🛡️ 公開展示模式）
    wall_full = client.get(f"/api/persons/{p1['person_id']}").get_json()
    assert wall_full["ok"] is True
    assert wall_full["commercial_count"] == 1
    assert wall_full["doujin_count"] == 1
    assert len(wall_full["doujin_circles"]) == 1
    assert wall_full["signature_count"] == 2

    wall_pub = client.get(f"/api/persons/{p1['person_id']}?public_mode=1").get_json()
    assert wall_pub["ok"] is True
    assert wall_pub["signature_count"] == 1
    assert all(s["visibility"] == "public" for s in wall_pub["signatures"])


def test_signatures_privacy_media_move_convert_and_cloud_split(tmp_path, monkeypatch):
    synced_calls = []

    class _FakeSyncGas:
        def is_configured(self):
            return True

        def sync_hidden_table(self, table_key, rows):
            synced_calls.append((table_key, list(rows)))
            return {"ok": True, "count": len(rows)}

    client = _setup_env(tmp_path, monkeypatch, fake_gas=_FakeSyncGas())

    # 1. 上傳實拍圖到 collection_public，建立公開簽名（含多人聯簽）
    up = client.post(
        "/api/media/upload",
        data={"zone": "collection_public", "file": (io.BytesIO(_make_png_bytes()), "sig.png")},
        content_type="multipart/form-data",
    ).get_json()
    assert up["ok"] is True
    mk = up["media_key"]
    assert (tmp_path / "data" / "media" / "collection_public" / mk).exists()

    created = client.post("/api/signatures", json={
        "visibility": "public",
        "item_title": "動畫原聲帶 聯簽 CD",
        "item_type": "CD・唱片",
        "sign_style": "親筆簽名",
        "media_keys": [mk],
        "signers": [
            {"signer_name": "蒼井測試聲優", "role_at_event": "聲優"},
            {"signer_name": "白川測試作曲", "role_at_event": "作曲者"},
        ],
    }).get_json()
    assert created["ok"] is True
    sig = created["signature"]
    assert len(sig["signers"]) == 2

    # 2. 切換為 🔒 不可公開 → 自動實體搬移照片至 collection_private/
    toggled = client.post("/api/signatures", json={**sig, "visibility": "private"}).get_json()
    assert toggled["ok"] is True
    assert toggled["moved_media"] == 1
    assert not (tmp_path / "data" / "media" / "collection_public" / mk).exists()
    assert (tmp_path / "data" / "media" / "collection_private" / mk).exists()

    # 3. 公開展示模式下：私密簽名與私密實拍圖均完全隔離
    r_pub = client.get("/api/signatures?public_mode=1").get_json()
    assert r_pub["count"] == 0
    assert r_pub["private_count"] == 0
    assert client.get(f"/api/media/collection_private/{mk}?public_mode=1").status_code == 404
    assert client.get(f"/api/media/collection_private/{mk}").status_code == 200

    # 4. 一鍵轉換既有簽名書（冪等：連續呼叫兩次只建一次）
    c1 = client.post("/api/signatures/convert_from_books").get_json()
    assert c1["ok"] is True and c1["created"] == 1 and c1["skipped"] == 0
    c2 = client.post("/api/signatures/convert_from_books").get_json()
    assert c2["ok"] is True and c2["created"] == 0 and c2["skipped"] == 1

    # 4.5 建立創作人主檔供人物表同步驗證
    client.post("/api/persons", json={"display_name": "蒼井測試聲優", "roles": ["聲優"]})
    client.post("/api/persons", json={"display_name": "白川測試作曲", "roles": ["作曲者"]})

    # 5. 雲端分流同步：public → signatures_public、private → signatures_private、persons → persons、person_external_ids → person_external_ids
    sync_r = client.post("/api/signatures/sync_cloud").get_json()
    assert sync_r["ok"] is True
    assert sync_r["public_synced"] == 1
    assert sync_r["private_synced"] == 1
    assert sync_r["persons_synced"] == 2
    keys_called = [k for k, _ in synced_calls]
    assert keys_called == ["signatures_public", "signatures_private", "persons", "person_external_ids"]

    # 6. 刪除簽名會寫入本機 undo_snapshots
    del_r = client.delete(f"/api/signatures/{sig['signature_id']}").get_json()
    assert del_r["ok"] is True and del_r["undo_id"].startswith("undo_sig_")
    snaps = UndoSnapshotsRepository().list_recent(limit=5)
    assert any(s["undo_id"] == del_r["undo_id"] for s in snaps)


def test_gas_v500_unhides_public_signatures_and_keeps_private_hidden():
    gas_src = (ROOT / "gas" / "Code.gs").read_text(encoding="utf-8")
    assert 'const GAS_VERSION = "5.0.20";' in gas_src
    # 簽名收藏與創作人主檔皆已正式公開顯示，不得在 HIDDEN_SYSTEM_SHEETS_ 裡；_簽名收藏_私密 與 _人物外部ID 維持隱藏鎖定
    m_hidden = gas_src.split("const HIDDEN_SYSTEM_SHEETS_ = {", 1)[1].split("};", 1)[0]
    assert '"_簽名收藏_私密"' in m_hidden
    assert '"_人物外部ID"' in m_hidden
    assert '"簽名收藏"' not in m_hidden
    assert '"創作人主檔"' not in m_hidden
