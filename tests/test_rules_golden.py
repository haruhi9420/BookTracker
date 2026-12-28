"""Milestone 0-B 統一規則引擎 Golden Tests（100% 去識別化測試案例）。"""

from __future__ import annotations

import app as app_mod
import core.config as cfg_mod
import core.logger as log_mod
import core.paths as paths_mod
from core.rules import RuleEngine


def test_rules_golden_title_and_spinoff():
    t1 = RuleEngine.title.evaluate_title("星光冒險者物語 (03) 首刷限定版", "台灣角川")
    assert t1["series_name"] == "星光冒險者物語"
    assert t1["volume_num"] == 3.0
    assert "限定" in t1["edition"]
    assert t1["is_final_volume"] is False

    t2 = RuleEngine.title.evaluate_title("銀河圖書館短篇集 (全)", "東立")
    assert t2["is_final_volume"] is True
    assert RuleEngine.series.detect_relation_type("銀河圖書館短篇集 (全)")[0] == "short"

    assert RuleEngine.series.detect_relation_type("蒼穹騎士團 外傳 零 (01)")[0] == "spinoff"
    assert RuleEngine.series.detect_relation_type("蒼穹騎士團 官方畫集")[0] == "artbook"
    assert RuleEngine.series.detect_relation_type("蒼穹騎士團 (05)")[0] == "main"


def test_rules_golden_doujin_and_affix():
    assert RuleEngine.doujin.clean_circle_name("星屑工坊 (作品数:24)") == "星屑工坊"
    assert RuleEngine.doujin.clean_circle_name("星屑工坊（12作品）") == "星屑工坊"
    assert RuleEngine.doujin.strip_jp_furigana_paren("測試繪師 (テストエシ)") == "測試繪師"
    assert RuleEngine.doujin.split_author_names("原作：山田太郎 / 作画：鈴木花子") == ["山田太郎", "鈴木花子"]

    # 商業書系辨識 vs 真實同人社團
    assert RuleEngine.doujin.is_commercial_imprint_name("GA文庫") is True
    assert RuleEngine.doujin.is_commercial_imprint_name("○○コミックス") is True
    assert RuleEngine.doujin.is_commercial_imprint_name("白名單出版社", ["白名單出版社"]) is True
    assert RuleEngine.doujin.is_commercial_imprint_name("青空書店社團") is False

    # 同人前後綴非破壞剝除與簽名標記
    clean_t, meta = RuleEngine.affix.strip_doujin_title_affixes(
        "【サイン本】月夜畫集【C105】",
        prefixes=["【*サイン*】"],
        suffixes=["【C*】"],
    )
    assert clean_t == "月夜畫集"
    assert meta["is_signed"] is True
    assert meta["stripped_prefixes"] == ["【サイン本】"]
    assert meta["stripped_suffixes"] == ["【C105】"]


def test_rules_golden_creators_routing_and_identity():
    # 同人預設歸繪師；商業預設歸作者
    au_d, ill_d, _ = RuleEngine.creators.classify_book_creators("測試繪師A", "", is_doujin=True)
    assert au_d == "" and ill_d == "測試繪師A"
    au_c, ill_c, _ = RuleEngine.creators.classify_book_creators("測試作者B", "", is_doujin=False)
    assert au_c == "測試作者B" and ill_c == ""

    # 實體／電子分流規則
    cfg = {
        "physical_publishers": ["東立"],
        "ebook_publishers": ["青文"],
        "default_target_sheet": "physical",
        "series_target_overrides": {"星光物語": "ebook"},
    }
    t_ov, src_ov = RuleEngine.routing.resolve_book_target(cfg, "東立", title="星光物語 (02)", series_name="星光物語")
    assert t_ov == "ebook" and src_ov == "series_override"
    t_pub, src_pub = RuleEngine.routing.resolve_book_target(cfg, "青文", title="未知新作 (01)", series_name="未知新作")
    assert t_pub == "ebook" and src_pub == "publisher_rule"
    t_phys, _ = RuleEngine.routing.resolve_book_target(cfg, "東立", title="熱血新作 (01)", series_name="熱血新作")
    assert t_phys == "physical"

    # 多來源防重指紋
    fps = RuleEngine.identity.extract_source_fingerprints({
        "isbn": "978-957-00-0001-2",
        "url": "https://www.bookwalker.com.tw/product/123456",
    })
    assert ("isbn", "9789570000012") in fps
    assert ("bookwalker", "123456") in fps


def test_rules_manifest_and_evaluate_api(tmp_path, monkeypatch):
    monkeypatch.setattr(paths_mod, "get_app_root", lambda: tmp_path)
    monkeypatch.setattr(paths_mod, "get_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr(paths_mod, "get_logs_dir", lambda: tmp_path / "logs")
    monkeypatch.setattr(cfg_mod, "get_config_path", lambda: tmp_path / "config.json")
    monkeypatch.setattr(app_mod, "get_app_root", lambda: tmp_path)
    monkeypatch.setattr(app_mod, "get_logs_dir", lambda: tmp_path / "logs")
    monkeypatch.setattr(log_mod, "_GLOBAL_LOGGER", log_mod.ActionLogger(logs_dir=tmp_path / "logs"))

    cfg_mod.save_config({
        "physical_publishers": ["東立"],
        "ebook_publishers": ["青文"],
        "commercial_imprint_overrides": ["自訂商業書系"],
    })
    client = app_mod.create_app().test_client()

    r_man = client.get("/api/rules/manifest").get_json()
    assert r_man["ok"] is True
    assert r_man["manifest"]["schema"] == "booktracker_rules_manifest_v1"
    assert len(r_man["manifest_hash"]) == 12
    assert "自訂商業書系" in r_man["manifest"]["doujin"]["commercial_imprint_overrides"]

    r_ev = client.post(
        "/api/rules/evaluate",
        json={
            "title": "星塵幻想曲 外傳 (01)",
            "publisher": "青文",
            "circle": "星屑工坊 (作品数:8)",
            "author": "測試畫師",
        },
    ).get_json()
    assert r_ev["ok"] is True
    ev = r_ev["result"]
    assert ev["is_spinoff"] is True
    assert ev["relation_type"] == "spinoff"
    assert ev["circle_clean"] == "星屑工坊"
    assert ev["is_doujin"] is True
    assert ev["illustrator"] == "測試畫師"
    assert ev["target_sheet"] == "ebook"
