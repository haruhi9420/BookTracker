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


def test_golden_signed_book_title_detection_and_strip():
    """v5.0.15：嚴格親筆簽名偵測（零誤判排除）與書名括號簽名標記去除。"""
    from core.rules.title import (
        is_signed_book_title,
        normalize_signed_flag,
        resolve_book_flag_updates,
        strip_signed_title_markers,
    )

    # 1. 明確親筆簽名 → 必命中 True，且成對括號標記可乾淨去除
    positives = [
        ("【サイン本】測試作品名稱 (01)", "測試作品名稱 (01)"),
        ("【直筆サイン入り】測試作品名稱 (02)", "測試作品名稱 (02)"),
        ("【直筆サイン入】測試作品名稱", "測試作品名稱"),
        ("測試作品名稱 (簽名版)", "測試作品名稱"),
        ("測試作品名稱（簽名書）", "測試作品名稱"),
        ("測試作品名稱【親筆簽名】", "測試作品名稱"),
        ("【サイン入り】測試畫集", "測試畫集"),
    ]
    for raw, expected_clean in positives:
        assert is_signed_book_title(raw) is True, f"應命中親筆簽名：{raw}"
        assert strip_signed_title_markers(raw) == expected_clean

    # 2. 明確排除（当選者用／抽選／應募用／複製簽／印刷簽）→ 必回傳 False 且原文不動
    negatives = [
        "【当選者用】測試抽獎商品 (01)",
        "【サイン会応募用商品】測試作品名稱 (03)",
        "【応募用】測試作品名稱 (04)",
        "【抽選】測試限量特典本",
        "【複製サイン入り】測試作品名稱 (05)",
        "測試作品名稱（印刷サイン本）",
        "測試作品名稱 (複製簽名版)",
        "測試作品名稱（印刷簽名書）",
        "測試一般作品名稱 (01)",
    ]
    for raw in negatives:
        assert is_signed_book_title(raw) is False, f"不應誤判為親筆簽名：{raw}"
        assert strip_signed_title_markers(raw) == raw

    # 3. 複合情況：【当選者用】與【直筆サイン入り】並存 → 命中 True，且只移除【直筆サイン入り】保留【当選者用】
    combo = "【当選者用】【直筆サイン入り】測試複合商品"
    assert is_signed_book_title(combo) is True
    assert strip_signed_title_markers(combo) == "【当選者用】測試複合商品"

    # 4. normalize_signed_flag 與 resolve_book_flag_updates 行為驗證
    assert normalize_signed_flag("是") == "是"
    assert normalize_signed_flag(True) == "是"
    assert normalize_signed_flag("") == ""
    assert normalize_signed_flag(False) == ""

    upd, rev = resolve_book_flag_updates(
        existing_row={"書名": "【サイン本】測試作品 (01)", "簽名書": "", "完結": ""},
        orig_title="【サイン本】測試作品 (01)",
        new_title="測試作品 (01)",
        incoming={},
        auto_lock=True,
    )
    assert upd == {"signed_book": "是"}
    assert rev == {"signed_book": ""}

    # 使用者明確取消勾選時嚴格尊重
    upd_off, rev_off = resolve_book_flag_updates(
        existing_row={"書名": "【サイン本】測試作品 (01)", "簽名書": "是", "完結": ""},
        orig_title="【サイン本】測試作品 (01)",
        new_title="測試作品 (01)",
        incoming={"signed_book": ""},
        auto_lock=True,
    )
    assert upd_off == {"signed_book": ""}
    assert rev_off == {"signed_book": "是"}


def test_golden_v510_compound_and_bare_signed_cleanup_and_half_star_rating():
    """v5.1.0：複合括號（抽出活動名）、無括號前尾綴、サイン本抽選排除與 0.5～5.0 半星評分正規化。"""
    from core.normalizer import append_event_note_tag, parse_book_note_tags, update_book_note_tags
    from core.rules.title import extract_signed_title_cleanup, is_signed_book_title, normalize_rating

    # 1. サイン本抽選付 必嚴格排除（非親筆簽名書）
    raffle = "【サイン本抽選付】測試新刊作品 (01)"
    assert is_signed_book_title(raffle) is False
    r_info = extract_signed_title_cleanup(raffle)
    assert r_info["is_signed"] is False and r_info["clean_title"] == raffle

    # 2. 複合括號：整組括號刪除並抽出活動名
    comp = "【第6回測試同人祭+サイン本】範例原創畫集"
    c_info = extract_signed_title_cleanup(comp)
    assert c_info["is_signed"] is True
    assert c_info["clean_title"] == "範例原創畫集"
    assert c_info["event_note"] == "第6回測試同人祭"

    # 3. 無括號開頭／結尾／集數前簽名標記
    b_end = extract_signed_title_cleanup("範例作品名稱 (02) サイン本")
    assert b_end["is_signed"] is True and b_end["clean_title"] == "範例作品名稱 (02)"
    b_start = extract_signed_title_cleanup("直筆サイン入り 範例輕小說")
    assert b_start["is_signed"] is True and b_start["clean_title"] == "範例輕小說"
    b_mid = extract_signed_title_cleanup("「範例作品」サイン本1巻")
    assert b_mid["is_signed"] is True and b_mid["clean_title"] == "「範例作品」1巻"

    # 4. 0.5～5.0 半星評分正規化
    assert normalize_rating(4.5) == "4.5"
    assert normalize_rating("4.5") == "4.5"
    assert normalize_rating("★3.5") == "3.5"
    assert normalize_rating(5) == "5"
    assert normalize_rating(0) == ""

    # 5. 完讀日期與活動標籤（無破壞寫入與冪等去重）
    n1 = update_book_note_tags("原備註", finished_date="2026-12-31", event_name="第6回測試同人祭")
    assert "[完讀:2026-12-31]" in n1 and "[活動:第6回測試同人祭]" in n1 and "原備註" in n1
    assert append_event_note_tag(n1, "第6回測試同人祭") == n1
    parsed = parse_book_note_tags(n1)
    assert parsed["finished_date"] == "2026-12-31"
    assert parsed["event_name"] == "第6回測試同人祭"
    assert parsed["clean_note"] == "原備註"


