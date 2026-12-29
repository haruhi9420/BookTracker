"""
BookTracker v5.0.11 UI/UX 修復綜合驗證（100% 去識別化）：
1. 修復書名一致化手動搜尋（fuzzySearchMatchJs 取代已移除的 _msFuzzyMatch，支援 OR 語法同時查兩系列）。
2. 修正兩處「🧭 系列關係中心」跳轉正確指向 #tab-tracked 下方的 #bt-v415-series-hub-card。
3. 四大分段列表（已購、追蹤、書架、一致化）全面改採 IntersectionObserver 滾輪自動展開 ＋ 編輯／操作後精準還原捲軸與列位置。
4. 追蹤系列移除每列「🧹 查一致化」，升級「🧭 所屬作品群組」欄位與「🧭 已歸群組」篩選膠囊。
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_v511_tracked_list_includes_work_group_and_is_grouped():
    from core.organizer import build_sheet_index

    state = {
        "purchased": [
            {"書名": "蒼藍星紀行 (01)", "系列名": "蒼藍星紀行", "作品群組": "蒼藍星紀行", "ISBN": "9789570001001"},
            {"書名": "蒼藍星紀行 外傳 (01)", "系列名": "蒼藍星紀行 外傳", "作品群組": "", "ISBN": "9789570001002"},
            {"書名": "獨立原創物語 (01)", "系列名": "獨立原創物語", "作品群組": "", "ISBN": "9789570001003"},
        ],
        "wishlist": [],
        "ebook_wishlist": [],
        "tracked": [],
    }
    idx = build_sheet_index(
        state,
        series_work_groups={"蒼藍星紀行 外傳": "蒼藍星紀行"},
    )
    by_name = {x["series_name"]: x for x in idx["tracked_list"]}
    assert by_name["蒼藍星紀行"]["work_group"] == "蒼藍星紀行"
    assert by_name["蒼藍星紀行"]["is_grouped"] is True
    assert by_name["蒼藍星紀行 外傳"]["work_group"] == "蒼藍星紀行"
    assert by_name["蒼藍星紀行 外傳"]["is_grouped"] is True
    assert by_name["獨立原創物語"]["work_group"] == ""
    assert by_name["獨立原創物語"]["is_grouped"] is False


def test_v511_frontend_auto_expand_scroll_restore_and_tracked_upgrade():
    html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    hub_js = (ROOT / "web" / "js" / "series_hub.js").read_text(encoding="utf-8")

    # 1. 模糊跳字搜尋修復＋雙系列 OR 查詢
    assert "function fuzzySearchMatchJs(" in html
    assert "_msFuzzyMatch(" not in html
    assert "fuzzySearchMatchJs(kw," in html
    assert "${sa} | ${sb}" in hub_js

    # 2. 四大分段清單自動展開 ＋ 精準捲軸還原
    assert "function setupAutoLoadObserver(" in html
    for obs_key in ('"purchased"', '"tracked"', '"bookshelf"', '"nb_groups"'):
        assert f"setupAutoLoadObserver({obs_key}" in html or f"setupAutoLoadObserver(\n        {obs_key}" in html
    assert "function captureScrollAnchor(" in html
    assert "function restoreScrollAnchor(" in html
    assert 'id="tracked-table-wrap"' in html

    # 3. 追蹤系列瘦身升級（移除每列查一致化、升級作品群組欄位與篩選膠囊）
    assert "quickNormalizeSeries" not in html
    assert "🧹 查一致化" not in html
    assert 'data-patrol="grouped"' in html
    assert "🧭 所屬作品群組" in html
