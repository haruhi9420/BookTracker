"""v5.1.17 測試：書名／集數／旗標單一真相源（BTBookRules）、非 01 集數辨識、嚴格只認 Y 欄簽名策略與一致化逐列系列模式。"""

from __future__ import annotations

from core.analytics import find_similar_book_groups
from core.normalizer import parse_book_title
from core.rules.title import (
    BOOK_FLAG_DISPLAY_POLICY,
    build_normalized_title,
    export_book_flag_rules,
    is_confirmed_signed_book,
    pad_volume_label,
    render_book_rules_js,
)


def test_parse_book_title_non_numeric_and_doujin_volumes():
    """強化非 01 類型集數辨識（上/中/下、前編/後編、前篇/後篇、圈號數字、其のN、Part N、N巻），同時保護普通詞彙與多卷合售不誤拆。"""
    cases = [
        ("星空物語 上", "星空物語", "上"),
        ("星空物語 下", "星空物語", "下"),
        ("白銀之翼 前編", "白銀之翼", "前編"),
        ("白銀之翼 後編", "白銀之翼", "後編"),
        ("夢幻庭園（前篇）", "夢幻庭園", "前篇"),
        ("夢幻庭園（後篇）", "夢幻庭園", "後篇"),
        ("雪國日誌 上巻", "雪國日誌", "上巻"),
        ("夏夜幻想②【C107】", "夏夜幻想", "2"),
        ("星光紀錄 其の3", "星光紀錄", "3"),
        ("星光紀錄 その4", "星光紀錄", "4"),
        ("魔法日記 Part 2", "魔法日記", "2"),
        ("魔法日記 Pt.5", "魔法日記", "5"),
        ("異世界筆記 3巻", "異世界筆記", "3"),
    ]
    for raw, exp_series, exp_vol in cases:
        p = parse_book_title(raw)
        assert p.volume_label == exp_vol, f"{raw!r}: expected vol={exp_vol!r}, got {p.volume_label!r}"
        assert exp_series in p.series_name, f"{raw!r}: expected series~={exp_series!r}, got {p.series_name!r}"

    # 保護：普通中文詞「地上」「天下」不得誤拆為集數
    for safe_title in ("地上最強劍士", "天下一武道會"):
        p = parse_book_title(safe_title)
        assert p.volume_label == "", f"不應將 {safe_title!r} 誤拆為集數 {p.volume_label!r}"

    # 保護：多卷合售（如 1巻&2巻同時購入セット）不得只抽成單卷 1
    p_set = parse_book_title("範例作品 1巻&2巻同時購入セット")
    assert p_set.volume_label == "", f"多卷合售不應誤抽單卷集數：{p_set.volume_label!r}"


def test_strict_confirmed_signed_book_policy():
    """顯示／計數／收容嚴格只認 Y 欄（簽名書 == '是'），未標記即使書名有【サイン本】亦不視為已確認簽名書。"""
    assert BOOK_FLAG_DISPLAY_POLICY == "explicit_column_only"
    assert export_book_flag_rules()["display_policy"] == "explicit_column_only"

    assert is_confirmed_signed_book({"書名": "【サイン本】範例作品", "簽名書": ""}) is False
    assert is_confirmed_signed_book({"書名": "【サイン本】範例作品"}) is False
    assert is_confirmed_signed_book({"書名": "範例作品", "簽名書": "是"}) is True
    assert is_confirmed_signed_book({"title": "範例作品", "signed_book": "是"}) is True
    assert is_confirmed_signed_book({"title": "【直筆サイン入り】範例作品", "signed_book": ""}) is False


def test_find_similar_book_groups_strips_signed_before_volume_parse():
    """一致化精靈應先去除簽名標記再解析集數與 row_series，並將未寫入 Y 欄之親簽書全部列入 signed_cleanup_books。"""
    state = {
        "purchased": [
            {
                "_row": 2,
                "系統ID": "bt_a1",
                "書名": "【サイン本】星塵畫集 2",
                "集數": "",
                "版本": "同人誌",
                "簽名書": "",
            },
            {
                "_row": 3,
                "系統ID": "bt_a2",
                "書名": "微光物語 上【サイン本】",
                "集數": "",
                "版本": "同人誌",
                "簽名書": "",
            },
            {
                "_row": 4,
                "系統ID": "bt_a3",
                "書名": "【サイン本抽選付商品】抽獎資格範例",
                "集數": "",
                "版本": "普通版",
                "簽名書": "",
            },
        ],
        "wishlist": [],
        "ebook_wishlist": [],
    }
    res = find_similar_book_groups(state, include_wishlist=False)
    by_rid = {b["record_id"]: b for b in res["all_books"]}

    assert by_rid["bt_a1"]["vol_guess"] == "2"
    assert by_rid["bt_a1"]["row_series"] == "星塵畫集"
    assert by_rid["bt_a1"]["needs_signed_cleanup"] is True

    assert by_rid["bt_a2"]["vol_guess"] == "上"
    assert by_rid["bt_a2"]["row_series"] == "微光物語"
    assert by_rid["bt_a2"]["needs_signed_cleanup"] is True

    # 抽選資格排除
    assert by_rid["bt_a3"]["needs_signed_cleanup"] is False
    assert res["signed_cleanup_count"] == 2


def test_build_normalized_title_and_js_generator_parity():
    """驗證 Python 與自動產出之桌面／手機 JS 規則支援數字補零與非數字集數原樣保留。"""
    assert pad_volume_label("3", True) == "03"
    assert pad_volume_label("2.5", True) == "02.5"
    assert pad_volume_label("上", True) == "上"
    assert pad_volume_label("前編", True) == "前編"
    assert pad_volume_label("全", True) == "全"

    assert build_normalized_title("星塵畫集", "2", "普通版", "星塵畫集 2", "space_paren_pad", True) == "星塵畫集 (02)"
    assert build_normalized_title("微光物語", "上", "普通版", "微光物語 上", "space_paren_pad", True) == "微光物語 (上)"
    assert build_normalized_title("白銀之翼", "前編", "普通版", "白銀之翼 前編", "tight_paren_pad", True) == "白銀之翼(前編)"

    desk_js = render_book_rules_js(target="desktop")
    mob_js = render_book_rules_js(target="mobile")
    assert "global.BTBookRules" in desk_js
    assert "btIsConfirmedSigned" in desk_js and "btIsConfirmedSigned" in mob_js
    assert "btBuildNormalizedTitle" in desk_js
