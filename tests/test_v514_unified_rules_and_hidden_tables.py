"""
BookTracker v5.0.14 四端統一規則閉環與全 8 張雲端隱藏表自動同步整合測試（100% 去識別化）。
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import app as app_mod
import core.config as cfg_mod
import core.paths as paths_mod
from core.db.repositories.collection_repo import extract_clean_creator_names
from core.db.repositories.sync_queue_repo import SyncQueueRepository
from core.rules import RuleEngine
from core.storage import LocalStorage
from core.sync_engine import ALL_HIDDEN_CLOUD_TABLES, build_hidden_table_rows


class _SpyGasV514:
    def __init__(self) -> None:
        self.calls: List[tuple[str, Any]] = []

    def is_configured(self) -> bool:
        return True

    def check_revision(self) -> Dict[str, Any]:
        return {"ok": True, "revision": 20, "version": app_mod.REQUIRED_GAS_VERSION}

    def sync_hidden_table(self, table_name: str, rows: List[Dict[str, Any]]) -> Dict[str, Any]:
        self.calls.append(("sync_hidden_table", table_name, list(rows)))
        return {"ok": True, "table": table_name, "count": len(rows)}

    def save_settings_backup(self, snap: Dict[str, Any]) -> Dict[str, Any]:
        self.calls.append(("save_settings_backup", snap))
        return {"ok": True}


def test_role_noise_and_ignored_persons_flow_end_to_end(tmp_path, monkeypatch):
    monkeypatch.setattr(paths_mod, "get_app_root", lambda: tmp_path)
    monkeypatch.setattr(paths_mod, "get_bundle_root", lambda: ROOT)
    monkeypatch.setattr(app_mod, "get_app_root", lambda: tmp_path)
    monkeypatch.setattr(app_mod, "get_bundle_root", lambda: ROOT)
    monkeypatch.setattr(cfg_mod, "get_config_path", lambda: tmp_path / "config.json")
    (tmp_path / "data").mkdir(parents=True, exist_ok=True)
    cfg_mod.save_config({
        "gas_url": "https://script.google.com/macros/s/DEMO/exec",
        "gas_token": "demo",
        "local_first": {"enabled": True, "debounce_sec": 300},
    })
    spy = _SpyGasV514()
    monkeypatch.setattr(app_mod, "GasClient", lambda *a, **kw: spy)
    storage = LocalStorage()
    storage.set_kv("sheet_state", {"version": app_mod.REQUIRED_GAS_VERSION, "revision": 20, "purchased": [], "wishlist": [], "ebook_wishlist": [], "tracked": []})

    # 1. 職稱雜訊切分驗證：單獨出現的「原作」「角色原案」「人設」必須 100% 被過濾
    cleaned = extract_clean_creator_names("原作、架空作家甲 / 角色原案 / 角色原案：架空繪師乙、人設")
    assert cleaned == ["架空作家甲", "架空繪師乙"]

    flask_app = app_mod.create_app()
    client = flask_app.test_client()

    # 2. 加入非創作者排除名單 → 自動排入 CloudWriteGateway (decisions + settings_backup) 且 /api/rules/manifest 立即反映
    r_ig = client.post("/api/persons/ignored", json={"name": "測試雜訊詞", "reason": "非創作者"})
    assert r_ig.status_code == 200
    assert r_ig.get_json()["ok"] is True

    r_mf = client.get("/api/rules/manifest")
    assert r_mf.status_code == 200
    mf = r_mf.get_json()["manifest"]
    assert "測試雜訊詞" in mf["creators"]["ignored_persons"]
    assert "角色原案" in mf["creators"]["role_labels"]

    # 3. 檢查佇列與實際 flush：應同步送出 decisions 分頁與含 rules_manifest 之 settings_backup
    pending = SyncQueueRepository().list_pending()
    channels = {x["channel"] for x in pending}
    assert "hidden_table" in channels
    assert "settings_backup" in channels

    se = flask_app.config["BT_CTX"]["sync_engine"]
    fl = se.flush_now()
    assert fl["ok"] is True
    ht_calls = [(c[1], c[2]) for c in spy.calls if c[0] == "sync_hidden_table"]
    assert any(tname == "decisions" and any(r.get("decision_type") == "person_ignored" for r in rows) for tname, rows in ht_calls)
    sb_calls = [c[1] for c in spy.calls if c[0] == "save_settings_backup"]
    assert len(sb_calls) >= 1 and "rules_manifest" in sb_calls[-1]
    assert "測試雜訊詞" in sb_calls[-1]["rules_manifest"]["creators"]["ignored_persons"]

    # 4. 驗證全 8 張隱藏表列建構器皆可無錯誤建構
    for tname in ALL_HIDDEN_CLOUD_TABLES:
        rows = build_hidden_table_rows(tname)
        assert isinstance(rows, list)

    if getattr(se, "_timer", None):
        se._timer.cancel()
