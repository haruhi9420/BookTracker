"""
BookTracker v5.0.9 綜合整合測試（100% 去識別化）：
驗證「書名一致化（find_similar_book_groups） ↔ 🧭 系列關係中心（series_groups / decisions / core/rules/series.py）」雙向聯動：
1. core/rules/series.py：自動辨識 sequel（續作／年級篇／部別／新約）、prequel、spinoff，
   extract_arc_signature 區隔本篇 vs 2年級篇 vs 3年級篇，且統一「二年級篇 == 2年級篇」。
2. 書名一致化聚類自動拆開本篇／續作／外傳，不再混排在同一列，即使名稱前綴高度相同。
3. 透過 /api/series/group 建立同作品群組或寫入 series_distinct 決策後，
   /api/sheet/normalize_candidates 強制拆為獨立整理列並附帶 work_group 與 relation_label 徽章資訊。
4. 前端 web/index.html 具備視覺群組徽章跳轉與步驟 2 一鍵「🧭 拆出群組」直走統一 /api/series/group。
"""

from __future__ import annotations

from pathlib import Path

import app as app_mod
import core.config as cfg_mod
import core.logger as log_mod
import core.paths as paths_mod
from core.analytics import find_similar_book_groups
from core.db.repositories.decisions_repo import DecisionsRepository
from core.db.repositories.series_repo import SeriesRepository
from core.rules.series import detect_relation_type, extract_arc_signature
from core.storage import LocalStorage

ROOT = Path(__file__).resolve().parents[1]


def _setup_env(tmp_path, monkeypatch):
    (tmp_path / "data").mkdir(parents=True, exist_ok=True)
    (tmp_path / "logs").mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(paths_mod, "get_app_root", lambda: tmp_path)
    monkeypatch.setattr(paths_mod, "get_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr(paths_mod, "get_logs_dir", lambda: tmp_path / "logs")
    monkeypatch.setattr(cfg_mod, "get_config_path", lambda: tmp_path / "config.json")
    monkeypatch.setattr(app_mod, "get_app_root", lambda: tmp_path)
    monkeypatch.setattr(app_mod, "get_logs_dir", lambda: tmp_path / "logs")
    monkeypatch.setattr(log_mod, "_GLOBAL_LOGGER", log_mod.ActionLogger(logs_dir=tmp_path / "logs"))


def test_v509_series_rules_sequel_prequel_and_arc_signature():
    assert detect_relation_type("星光學園物語")[0] == "main"
    assert detect_relation_type("星光學園物語 2年級篇")[0] == "sequel"
    assert detect_relation_type("星光學園物語 3年級篇")[0] == "sequel"
    assert detect_relation_type("新約 星光學園物語")[0] == "sequel"
    assert detect_relation_type("星光學園物語 外傳")[0] == "spinoff"
    assert detect_relation_type("星光學園物語 前傳")[0] == "prequel"

    # 同篇中阿數字統一，不同篇別簽章必須不同
    assert extract_arc_signature("星光學園物語 二年級篇") == extract_arc_signature("星光學園物語 2年級篇")
    assert extract_arc_signature("星光學園物語") != extract_arc_signature("星光學園物語 2年級篇")
    assert extract_arc_signature("星光學園物語 2年級篇") != extract_arc_signature("星光學園物語 3年級篇")


def test_v509_normalize_candidates_splits_sequels_and_respects_work_groups(tmp_path, monkeypatch):
    _setup_env(tmp_path, monkeypatch)

    st = LocalStorage(tmp_path / "data" / "booktracker.db")
    st.set_kv("sheet_state", {
        "version": app_mod.REQUIRED_GAS_VERSION,
        "revision": 10,
        "purchased": [
            # 本篇（2 本格式不一 → 自成 1 排）
            {"書名": "星光學園物語 1", "系列名": "星光學園物語", "集數": "1", "系統ID": "bt_a1", "辨識鍵": "a1"},
            {"書名": "星光學園物語 (02)", "系列名": "星光學園物語", "集數": "2", "系統ID": "bt_a2", "辨識鍵": "a2"},
            # 2年級篇（2 本格式不一 → 應自動獨立成排，絕不跟本篇混排！）
            {"書名": "星光學園物語 2年級篇 1", "系列名": "星光學園物語 2年級篇", "集數": "1", "系統ID": "bt_b1", "辨識鍵": "b1"},
            {"書名": "星光學園物語 2年級篇 (02)", "系列名": "星光學園物語 2年級篇", "集數": "2", "系統ID": "bt_b2", "辨識鍵": "b2"},
            # 特殊名稱續篇（規則猜不到，但透過系列關係中心設為同作品群組 → 亦須拆開獨立成排！）
            {"書名": "銀月騎士團 1", "系列名": "銀月騎士團", "集數": "1", "系統ID": "bt_c1", "辨識鍵": "c1"},
            {"書名": "銀月騎士團 (02)", "系列名": "銀月騎士團", "集數": "2", "系統ID": "bt_c2", "辨識鍵": "c2"},
            {"書名": "銀月騎士團 黎明之章 1", "系列名": "銀月騎士團 黎明之章", "集數": "1", "系統ID": "bt_d1", "辨識鍵": "d1"},
            {"書名": "銀月騎士團 黎明之章 (02)", "系列名": "銀月騎士團 黎明之章", "集數": "2", "系統ID": "bt_d2", "辨識鍵": "d2"},
        ],
        "wishlist": [],
        "ebook_wishlist": [],
    })

    # 1. 在系列關係中心建立「銀月騎士團」作品群組（含本篇＋黎明之章）
    ser_repo = SeriesRepository()
    grp = ser_repo.upsert_group("銀月騎士團")
    ser_repo.set_series_relation("銀月騎士團", group_id=grp["group_id"], relation_type="main")
    ser_repo.set_series_relation("銀月騎士團 黎明之章", group_id=grp["group_id"], relation_type="sequel")

    # 2. 透過實際 Flask API /api/sheet/normalize_candidates 檢驗雙向聯動
    flask_app = app_mod.create_app()
    client = flask_app.test_client()
    res = client.get("/api/sheet/normalize_candidates").get_json()
    assert res["ok"] is True

    groups = res["groups"]
    by_suggested = {g["suggested_series"]: g for g in groups}

    # 四套書必須各自獨立成 4 排，完全不混排！
    assert "星光學園物語" in by_suggested
    assert "星光學園物語 2年級篇" in by_suggested
    assert "銀月騎士團" in by_suggested
    assert "銀月騎士團 黎明之章" in by_suggested

    # 本篇與 2年級篇互相不包含對方的書
    assert by_suggested["星光學園物語"]["book_count"] == 2
    assert by_suggested["星光學園物語 2年級篇"]["book_count"] == 2
    assert by_suggested["星光學園物語 2年級篇"]["relation_type"] == "sequel"

    # 銀月騎士團兩子系列必須掛上作品群組徽章資訊
    assert by_suggested["銀月騎士團"]["work_group"] == "銀月騎士團"
    assert by_suggested["銀月騎士團"]["relation_type"] == "main"
    assert by_suggested["銀月騎士團 黎明之章"]["work_group"] == "銀月騎士團"
    assert by_suggested["銀月騎士團 黎明之章"]["relation_type"] == "sequel"


def test_v509_frontend_normalize_series_hub_linkage_markers():
    html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    for tok in (
        "v5.0.12",
        "jumpToSeriesHubFromNormalize",
        "splitNbRowToWorkGroup",
        "🧭 拆出群組",
        "🧭 群組：",
        '"/api/series/group"',
    ):
        assert tok in html, f"web/index.html 缺少 v5.0.9 雙向聯動標記：{tok}"
