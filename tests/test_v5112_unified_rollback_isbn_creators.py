"""v5.1.12 完整回歸與功能測試（100% 去識別化）：
- ISBN-10/13 校驗（放行 471/JAN）與誤植分流（不再誤標紅重複）
- 統一儲存路徑（data/backups/{db,sheets}、data/cache/scrapers、data/media/creators）
- RollbackManager 統一收斂（舊 kv 搬遷、系列群組編修／解散還原、一致化忽略還原）
- 創作者海報圖卡 Schema v4（最愛分群、獨立多平台贊助、12 平台、VIP 同步、3 款贊助徽章風格）
"""

from __future__ import annotations

import io
from pathlib import Path

from PIL import Image

from core.analytics import find_similar_book_groups
from core.db.migrations import CURRENT_SCHEMA_VERSION, ensure_db_migrated, reset_migration_cache
from core.db.repositories.collection_repo import CollectionRepository
from core.db.repositories.series_repo import SeriesRepository
from core.media_vault import save_media_image
from core.rollback_manager import RollbackManager
from core.rules.creators import normalize_support_platforms
from core.rules.title import validate_isbn_check_digit


def test_isbn_checksum_and_misentry_conflict_separation():
    # 合法 ISBN-13 / ISBN-10 與放行 471 / JAN 條碼
    assert validate_isbn_check_digit("978-986-470-123-0")["ok"] is True
    assert validate_isbn_check_digit("4710945551234")["ok"] is True
    assert validate_isbn_check_digit("4901234567890")["ok"] is True
    assert validate_isbn_check_digit("")["ok"] is True
    # 校驗碼錯誤應標記為格式異常
    bad = validate_isbn_check_digit("9789864701239")
    assert bad["ok"] is False and bad["kind"] == "isbn13_checksum"

    # 同系列不同集數（Vol.1 vs Vol.2）誤植相同 ISBN：必須標記 is_isbn_conflict，不可誤判為 is_dup！
    # 同系列同集數（Vol.3 x2）相同 ISBN：必須標記 is_dup！
    sheet_state = {
        "purchased": [
            {"書名": "測試物語 (01)", "集數": "1", "版本": "普通版", "ISBN": "9789864701230", "辨識鍵": "s::v1::n", "系統ID": "r1"},
            {"書名": "測試物語 (02)", "集數": "2", "版本": "普通版", "ISBN": "9789864701230", "辨識鍵": "s::v2::n", "系統ID": "r2"},
            {"書名": "測試物語 (03)", "集數": "3", "版本": "普通版", "ISBN": "9789864701247", "辨識鍵": "s::v3::n", "系統ID": "r3a"},
            {"書名": "測試物語 (03)", "集數": "3", "版本": "普通版", "ISBN": "9789864701247", "辨識鍵": "s::v3::n", "系統ID": "r3b"},
            {"書名": "另冊孤本 (01)", "集數": "1", "版本": "普通版", "ISBN": "9789864701239", "辨識鍵": "o::v1::n", "系統ID": "r4"},
        ],
        "wishlist": [],
        "ebook_wishlist": [],
    }
    res = find_similar_book_groups(sheet_state)
    by_rid = {b["record_id"]: b for b in res["all_books"]}
    assert by_rid["r1"]["is_isbn_conflict"] is True and by_rid["r1"]["is_dup"] is False
    assert by_rid["r2"]["is_isbn_conflict"] is True and by_rid["r2"]["is_dup"] is False
    assert by_rid["r3a"]["is_dup"] is True and by_rid["r3b"]["is_dup"] is True
    assert by_rid["r4"]["is_isbn_invalid"] is True
    assert res["isbn_anomaly_count"] == 3


def test_schema_v4_creator_cards_and_unified_media_creators_zone(tmp_path):
    reset_migration_cache()
    db_file = tmp_path / "data" / "booktracker.db"
    ver = ensure_db_migrated(str(db_file))
    assert ver == CURRENT_SCHEMA_VERSION == 4

    assert normalize_support_platforms(["FANBOX", "fantia", "twitter", "fanbox", "invalid_xyz"]) == ["fanbox", "fantia", "x"]

    repo = CollectionRepository(db_path=str(db_file))
    saved = repo.upsert_person({
        "display_name": "範例繪師A",
        "roles": ["繪師"],
        "links": {"pixiv": "https://pixiv.net/users/1", "fanbox": "https://a.fanbox.cc", "discord": "https://discord.gg/abc"},
        "is_favorite": True,
        "favorite_group": "🌟 本命必收",
        "is_supporting": True,
        "support_platforms": ["fanbox", "patreon", "fantia"],
        "avatar_media": "per_avatar_1.webp",
        "banner_media": "per_banner_1.webp",
    })
    assert saved["is_favorite"] is True
    assert saved["favorite_group"] == "🌟 本命必收"
    assert saved["is_supporting"] is True
    assert saved["support_platforms"] == ["fanbox", "patreon", "fantia"]
    assert saved["avatar_media"] == "per_avatar_1.webp"
    assert saved["banner_media"] == "per_banner_1.webp"
    assert "🌟 本命必收" in repo.list_favorite_groups()

    # 部分更新（未帶擴充欄位）絕不可覆寫清空既有最愛／贊助／圖卡欄位
    partial = repo.upsert_person({"person_id": saved["person_id"], "display_name": "範例繪師A", "roles": ["繪師", "漫畫家"]})
    assert partial["is_favorite"] is True and partial["support_platforms"] == ["fanbox", "patreon", "fantia"]

    # 測試統一素材分區 data/media/creators/
    buf = io.BytesIO()
    Image.new("RGB", (64, 64), (120, 80, 220)).save(buf, format="PNG")
    res_m = save_media_image("creators", buf.getvalue(), preferred_key="test_av", data_dir=tmp_path / "data")
    assert res_m["zone"] == "creators"
    assert (tmp_path / "data" / "media" / "creators" / res_m["media_key"]).exists()


def test_unified_rollback_manager_and_series_group_replace(tmp_path):
    reset_migration_cache()
    db_file = tmp_path / "data" / "booktracker.db"
    ensure_db_migrated(str(db_file))

    mgr = RollbackManager(db_path=str(db_file))
    rec = mgr.record(
        op_type="series_group_save",
        module="SERIES",
        label="🧭 編修作品群組：星光系列",
        summary="成員 2 個",
        payload={"group_id": "grp_1", "count": 2},
        trace_id="tr_test01",
    )
    entries = mgr.list_entries(module="SERIES")
    assert len(entries) == 1 and entries[0]["id"] == rec["id"] and entries[0]["trace_id"] == "tr_test01"
    mgr.mark_restored(rec["id"])
    assert mgr.get_entry(rec["id"])["restored"] is True

    # 測試作品群組原位更名與精準替換／移出成員
    srepo = SeriesRepository(db_path=str(db_file))
    g1 = srepo.upsert_group("星光物語")
    srepo.replace_group_members(g1["group_id"], [
        {"series_name": "星光物語", "relation_type": "main"},
        {"series_name": "星光物語 2年級篇", "relation_type": "sequel"},
        {"series_name": "星光物語 外傳", "relation_type": "spinoff"},
    ])
    g2 = srepo.upsert_group("星光物語系列", note="含續篇", group_id=g1["group_id"])
    assert g2["group_id"] == g1["group_id"] and g2["group_name"] == "星光物語系列"
    rep = srepo.replace_group_members(g1["group_id"], [
        {"series_name": "星光物語", "relation_type": "main"},
        {"series_name": "星光物語 2年級篇", "relation_type": "sequel"},
    ])
    assert rep["removed_series"] == ["星光物語 外傳"]
    full_g = srepo.get_group_with_members(g1["group_id"])
    assert len(full_g["members"]) == 2
