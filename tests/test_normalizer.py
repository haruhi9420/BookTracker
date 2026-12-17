"""測試書名正規化、集數解析、版本分辨、去重與排序引擎。"""

from core.normalizer import (
    classify_purchase_target,
    expand_history_title_keys,
    normalize_publisher,
    parse_book_title,
    sort_key_for_book,
)
from core.models import BookItem, deduplicate_books


def test_fullwidth_halfwidth_and_volume_normalization():
    cases = [
        "葬送的芙莉蓮 13",
        "葬送的芙莉蓮（１３）",
        "葬送的芙莉蓮(13)",
        "葬送的芙莉蓮 第13集",
        "葬送的芙莉蓮 Vol.13",
    ]
    parsed = [parse_book_title(c) for c in cases]
    assert len({p.book_key for p in parsed}) == 1
    assert all(p.volume_num == 13.0 for p in parsed)
    assert all(p.volume_label == "13" for p in parsed)
    assert all(not p.is_special for p in parsed)


def test_special_edition_separated_from_normal():
    normal = BookItem.from_raw({"title": "葬送的芙莉蓮(13)", "store": "誠品線上", "sale_price": 120})
    normal_ks = BookItem.from_raw({"title": "葬送的芙莉蓮（１３）", "store": "金石堂", "sale_price": 115})
    special = BookItem.from_raw({"title": "葬送的芙莉蓮(13) 首刷限定版", "store": "誠品線上", "sale_price": 450})

    deduped = deduplicate_books([normal, normal_ks, special])
    assert len(deduped) == 2

    normals = [b for b in deduped if not b.is_special]
    specials = [b for b in deduped if b.is_special]
    assert len(normals) == 1
    assert normals[0].store == "金石堂"  # 保留最低價
    assert normals[0].sale_price == 115
    assert len(normals[0].alt_stores) == 1
    assert len(specials) == 1
    assert specials[0].edition == "首刷限定版"
    # 但 base_volume_key 相同，方便比對是否已買過該集
    assert normals[0].base_volume_key == specials[0].base_volume_key


def test_real_user_sheet_edge_cases():
    # 來自使用者檢驗用試算表的真實棘手案例
    p1 = parse_book_title("實境網遊VRMMO的課金無雙(03")  # 缺右括號
    assert p1.volume_num == 3.0
    assert p1.series_key == parse_book_title("實境網遊VRMMO的課金無雙(04)").series_key

    p2 = parse_book_title("魔王學院的不適任者~史上最強的魔王始祖，轉生就讀子孫們的學校~(4)〈上〉")
    assert p2.volume_num == 4.1
    assert p2.volume_label == "4上"

    p3 = parse_book_title("【限定版-買斷】普通攻擊是全體二連擊，這樣的媽媽你喜歡嗎?(2)")
    assert p3.is_special
    assert p3.volume_num == 2.0

    p4 = parse_book_title("  \t29歲單身漢在異世界想自由生活卻事與願違!?(06) \t")
    p5 = parse_book_title("29歲單身漢在異世界想自由生活卻事與願違！？（６）")
    assert p4.book_key == p5.book_key

    p6 = parse_book_title("妹妹人生(上)")
    p7 = parse_book_title("妹妹人生(下)")
    assert p6.volume_num < p7.volume_num

    p8 = parse_book_title("靠著魔法藥水在異世界活下去！(首刷附錄版) 01")
    assert p8.is_special
    assert p8.volume_num == 1.0
    assert p8.edition == "首刷附錄版"

    # 無括號緊跟集數後的上/下卷不應誤判為同一本
    p9a = parse_book_title("魔王學院的不適任者(10)上")
    p9b = parse_book_title("魔王學院的不適任者(10)下")
    assert p9a.book_key != p9b.book_key
    assert p9a.volume_num < p9b.volume_num
    assert p9a.volume_label == "10上"
    assert p9b.volume_label == "10下"

    # 複合括號 (完/首刷限定版)
    p10 = parse_book_title("鏈鋸人 24 (完/首刷限定版)")
    assert p10.series_name == "鏈鋸人"
    assert p10.volume_num == 24.0
    assert p10.is_special
    assert p10.edition == "首刷限定版"

    # 主書名 數字: 副標題 / 主書名 數字.副標題
    p11 = parse_book_title("和沒有信徒的女神大人一起攻略異世界 3: 冷血的冰山公主")
    assert p11.series_name == "和沒有信徒的女神大人一起攻略異世界"
    assert p11.volume_num == 3.0

    p12 = parse_book_title("噬血狂襲APPEND 1: 人偶師的遺產")
    assert p12.series_key == parse_book_title("噬血狂襲 APPEND(01)").series_key
    assert p12.volume_num == 1.0

    p13 = parse_book_title("史上最強大魔王轉生為村民A 6: 前村民A")
    assert p13.series_key == parse_book_title("史上最強大魔王轉生為村民A(06)").series_key
    assert p13.volume_num == 6.0

    # 數字 + 空白 + 上/下 + 冒號副標題
    p14 = parse_book_title("重組世界Rebuild World 2 下: 死後報復委託程式")
    assert p14.series_key == parse_book_title("重組世界Rebuild World(02)下").series_key
    assert p14.volume_num == 2.3
    assert p14.volume_label == "2下"


def test_numeric_volume_sorting():
    titles = [
        "我們的重製人生(10)",
        "我們的重製人生(02)",
        "我們的重製人生(01)",
        "我們的重製人生(09)",
        "我們的重製人生(03)",
    ]
    sorted_titles = sorted(titles, key=lambda t: sort_key_for_book(parse_book_title(t)))
    assert sorted_titles == [
        "我們的重製人生(01)",
        "我們的重製人生(02)",
        "我們的重製人生(03)",
        "我們的重製人生(09)",
        "我們的重製人生(10)",
    ]


def test_history_range_expansion():
    expanded = expand_history_title_keys("八男？別鬧了！ (1~4)")
    assert [p.volume_num for p in expanded] == [1.0, 2.0, 3.0, 4.0]


def test_publisher_normalization_and_physical_ebook_routing():
    assert normalize_publisher("角川") == "台灣角川"
    assert normalize_publisher("台灣角川股份有限公司") == "台灣角川"
    assert normalize_publisher("東立出版社有限公司") == "東立"
    assert normalize_publisher("東立") == "東立"
    assert normalize_publisher("青文出版") == "青文"
    assert normalize_publisher("青文出版社股份有限公司") == "青文"
    assert normalize_publisher("東販") == "台灣東販"
    assert normalize_publisher("台灣東販股份有限公司") == "台灣東販"
    assert normalize_publisher("尖端出版集團") == "尖端"
    assert normalize_publisher("長鴻出版社") == "長鴻"
    # 雜訊字元應被過濾為空白
    assert normalize_publisher("V") == ""
    assert normalize_publisher("?") == ""
    assert normalize_publisher("？") == ""
    assert normalize_publisher("✓") == ""

    # 僅東立劃入實體待購，其餘（角川/青文/東販/尖端/空值）皆歸電子書待購
    assert classify_purchase_target("東立出版社有限公司") == "physical"
    assert classify_purchase_target("台灣角川") == "ebook"
    assert classify_purchase_target("青文出版社") == "ebook"
    assert classify_purchase_target("東販") == "ebook"
    assert classify_purchase_target("尖端") == "ebook"
    assert classify_purchase_target("") == "ebook"


def test_isbn_and_subtitle_position_deduplication():
    # 案例 1：使用者截圖真實案例（金石堂把 3 放副標題前且無出版社 vs 誠品把 3 放最後且有東立）
    ks_book = BookItem.from_raw({
        "title": "初始攻擊力為零的劍聖譚3~被青梅竹馬的皇女拋棄後進入魔法學園,結果與魔王訂下契約~",
        "author": "大崎アイル",
        "publisher": "",
        "sale_price": 212,
        "store": "金石堂",
    })
    es_book = BookItem.from_raw({
        "title": "初始攻擊力為零的劍聖譚: 被青梅竹馬的皇女拋棄後進入魔法學園,結果與魔王訂下契約~ 3",
        "author": "大崎アイル",
        "publisher": "東立出版社有限公司",
        "publish_date": "2026-12-31",
        "sale_price": 212,
        "isbn": "9786260200001",
        "store": "誠品線上",
    })
    deduped = deduplicate_books([ks_book, es_book])
    assert len(deduped) == 1
    assert deduped[0].publisher == "東立"
    assert deduped[0].target_sheet == "physical"
    assert deduped[0].volume_num == 3.0
    assert len(deduped[0].alt_stores) == 1

    # 案例 2：ISBN 相同但書名寫法差異很大 -> 靠 ISBN 精準合併
    b_a = BookItem.from_raw({"title": "某異世界冒險譚 1", "isbn": "978-957-743-342-8", "store": "誠品線上", "sale_price": 220, "publisher": "東立"})
    b_b = BookItem.from_raw({"title": "某異世界冒險譚(首卷)", "isbn": "9789577433428", "store": "金石堂", "sale_price": 210})
    d2 = deduplicate_books([b_a, b_b])
    assert len(d2) == 1
    assert d2[0].sale_price == 210
    assert d2[0].publisher == "東立"
    assert d2[0].target_sheet == "physical"

    # 案例 3：兩本具有不同有效 ISBN -> 絕不誤合併（避免不同版本被誤併）
    v1 = BookItem.from_raw({"title": "異世界物語 1", "isbn": "9789577430001", "store": "誠品線上"})
    v2 = BookItem.from_raw({"title": "異世界物語 1: 特別收錄版", "isbn": "9789577430002", "store": "誠品線上"})
    d3 = deduplicate_books([v1, v2])
    assert len(d3) == 2


def test_roman_numerals_duplicate_volumes_and_custom_dedup_priority():
    # 1. 羅馬數字集數（半形 IV / V 與全形 Ⅱ）
    p_iv = parse_book_title("上古守則的魔法騎士IV")
    p_04 = parse_book_title("上古守則的魔法騎士(04)")
    assert p_iv.volume_num == 4.0
    assert p_iv.series_key == p_04.series_key

    p_ii = parse_book_title("上古守則的魔法騎士 Ⅱ (首刷附錄版)")
    assert p_ii.volume_num == 2.0
    assert p_ii.is_special is True

    p_iii = parse_book_title("Unnamed Memory 無名記憶 -after the end-III")
    assert p_iii.volume_num == 3.0

    # 2. 書名中重複出現同集數數字（東立長副標題）
    p_dup = parse_book_title("我的怪談師又傻又可愛1 蒐集怪談也能算約會嗎? (首刷限定版) 1")
    p_es = parse_book_title("我的怪談師又傻又可愛: 蒐集怪談也能算約會嗎? 1 (首刷限定版)")
    assert p_dup.volume_num == 1.0
    assert p_dup.series_key == p_es.series_key

    # 3. 自訂主筆優先順序（completeness 優先於 price）＋ 自動替換 restricted.jpg 封面
    ks = BookItem.from_raw({
        "title": "測試新書 1",
        "sale_price": 200,
        "store": "金石堂",
        "image_url": "https://assets.kingstone.com.tw/images/restricted.jpg",
    })
    es = BookItem.from_raw({
        "title": "測試新書 1",
        "sale_price": 212,
        "store": "誠品線上",
        "author": "作者A",
        "publisher": "東立",
        "publish_date": "2026-12-20",
        "isbn": "9786260209999",
        "image_url": "https://s.eslite.com/real_cover.jpg",
        "url": "https://www.eslite.com/product/123",
    })
    # 預設（price 優先）：金石堂較便宜當主筆，但封面應自動替換成誠品真實封面！
    d_price = deduplicate_books([ks, es], dedup_priority=["price", "store", "completeness"])
    assert d_price[0].store == "金石堂"
    assert d_price[0].image_url == "https://s.eslite.com/real_cover.jpg"

    # 自訂（completeness 優先）：誠品資料最齊全勝出當主筆！
    d_comp = deduplicate_books([ks, es], dedup_priority=["completeness", "store", "price"])
    assert d_comp[0].store == "誠品線上"
    assert d_comp[0].sale_price == 212

