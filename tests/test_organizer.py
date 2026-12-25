"""測試舊表單遷移去重（排除已購買）、追蹤系列來源彙整與 Flask API。"""

from core.models import BookItem
from core.organizer import (
    annotate_new_books,
    build_sheet_index,
    check_submit_conflicts,
    prepare_legacy_migration,
    prepare_legacy_purchased_migration,
)
from app import create_app


def test_legacy_migration_excludes_already_bought_and_sorts():
    legacy_data = {
        "legacy_unbought": [
            {"title": "我們的重製人生(03)", "publisher": "尖端", "note": ""},
            {"title": "我們的重製人生(01)", "publisher": "尖端", "note": ""},
            {"title": "我們的重製人生（２）", "publisher": "尖端", "note": ""},
            {"title": "我們的重製人生(02)", "publisher": "尖端", "note": "全半形重複"},
            {"title": "銃皇無盡的法夫納(11)", "publisher": "東立", "note": ""},
            {"title": "銃皇無盡的法夫納(12)", "publisher": "東立", "note": ""},
            {"title": "平凡職業造就世界最強(02) 限定版", "publisher": "東立", "note": ""},
        ],
        "legacy_bought": [
            {"title": "銃皇無盡的法夫納（１１）", "publisher": "東立"},
            {"title": "平凡職業造就世界最強(02)", "publisher": "東立"},
        ],
        "extra_titles": [
            {"title": "落第騎士英雄譚(05)", "source_sheet": "沒買待補，缺太多"},
        ],
    }
    current_state = {"wishlist": [], "purchased": [], "tracked": [], "legacy_bought_titles": []}

    plan = prepare_legacy_migration(legacy_data, current_state)
    stats = plan["stats"]
    # 銃皇11（全形已買）和平凡職業02（已買）應被排除
    assert stats["excluded_bought_count"] == 2
    # 我們的重製人生(02) 與 （２）應合併去重
    assert stats["internal_duplicate_count"] == 1
    assert stats["final_wishlist_count"] == 4

    # 檢查排序：我們的重製人生應嚴格為 1 -> 2 -> 3
    remake_vols = [b.volume_label for b in plan["books"] if b.series_name == "我們的重製人生"]
    assert remake_vols == ["1", "2", "3"]
    # 檢查分流：銃皇12（東立）為實體待購，其餘 3 本（尖端）為電子書待購
    assert stats["physical_count"] == 1
    assert stats["ebook_count"] == 3


def test_ebook_wishlist_recognized_in_index_and_gas_v2():
    state = {
        "wishlist": [{"書名": "葬送的芙莉蓮(13)", "出版社": "東立"}],
        "ebook_wishlist": [{"書名": "七魔劍支配天下(01)", "出版社": "台灣角川"}],
        "purchased": [],
        "tracked": [],
        "legacy_bought_titles": [],
    }
    index = build_sheet_index(state)
    books = [
        BookItem.from_raw({"title": "七魔劍支配天下(01)", "publisher": "台灣角川股份有限公司", "store": "誠品線上"}),
        BookItem.from_raw({"title": "七魔劍支配天下(02)", "publisher": "角川", "store": "金石堂"}),
    ]
    annotated = annotate_new_books(books, index)
    b1 = next(b for b in annotated if b.volume_label == "1")
    b2 = next(b for b in annotated if b.volume_label == "2")
    assert b1.already_in_sheet is True
    assert b1.existing_status == "電子書待購買清單"
    assert b2.is_tracked is True
    assert "電子書待購買清單" in b2.tracked_source
    assert b2.publisher == "台灣角川"
    assert b2.target_sheet == "ebook"

    # 驗證 Code.gs v2.2.0 確實移除「系列名」、加入 15 欄「ISBN」並支援 force_allow_duplicates 防呆
    app = create_app()
    code = app.test_client().get("/api/gas_code").get_json()["code"]
    assert "電子書待購買清單" in code
    assert "refresh_and_fix_sheets" in code
    assert "merge_purchased" in code
    assert '"ISBN"' in code
    assert "force_allow_duplicates" in code
    assert "3.0.3" in code
    # v4.4.0+ 採用獨立第 24 欄「系列名」、v4.9.0 第 25 欄「簽名書」、v4.10.0 第 26 欄「完結」
    assert '"系列名", "簽名書", "完結"' in code.split("const TRACKED_HEADERS")[0]


def test_legacy_purchased_migration_preserves_new_and_dedups():
    legacy_data = {
        "legacy_bought": [
            {"title": "七魔劍支配天下(02)", "publisher": "角川", "publish_date": "2020/07/27"},
            {"title": "七魔劍支配天下（１）", "publisher": "台灣角川股份有限公司", "publish_date": "2019/11/11"},
            {"title": "七魔劍支配天下(01)", "publisher": "角川", "publish_date": ""},
        ],
    }
    current_state = {
        "purchased": [
            {
                "購買日期": "2026-12-15",
                "書名": "七魔劍支配天下(01)",
                "作者": "宇野 朴人",
                "出版社": "台灣角川",
                "優惠價": 261,
            }
        ],
    }
    res = prepare_legacy_purchased_migration(legacy_data, current_state)
    books = res["books"]
    assert len(books) == 2
    assert [b["volume_label"] for b in books] == ["1", "2"]
    # 第 1 集應保留既有新紀錄的購買日期與作者，且從舊表補上出版日
    assert books[0]["purchased_date"] == "2026-12-15"
    assert books[0]["author"] == "宇野 朴人"
    assert books[0]["publish_date"] == "2019/11/11"
    # 第 2 集為舊表匯入，出版社統一為台灣角川
    assert books[1]["purchased_date"] == "舊表匯入"
    assert books[1]["publisher"] == "台灣角川"


def test_series_publisher_inference_routes_empty_dongli_back_to_physical():
    legacy_data = {
        "legacy_unbought": [
            {"title": "〈Infinite Dendrogram〉-無盡連鎖-(12) 首刷限定版", "publisher": "", "note": ""},
            {"title": "〈Infinite Dendrogram〉-無盡連鎖-(15) 首刷限定版", "publisher": "東立", "note": ""},
            {"title": "七魔劍支配天下(03)", "publisher": "", "note": ""},
        ],
        "legacy_bought": [
            {"title": "七魔劍支配天下(01)", "publisher": "角川"},
        ],
        "extra_titles": [],
    }
    state = {"wishlist": [], "ebook_wishlist": [], "purchased": [], "tracked": [], "legacy_bought_titles": []}
    plan = prepare_legacy_migration(legacy_data, state)
    by_title = {b.title: b for b in plan["books"]}
    # 無盡連鎖(12) 透過同系列(15)推斷出東立 -> 自動劃回實體待購
    b_id12 = by_title["〈Infinite Dendrogram〉-無盡連鎖-(12) 首刷限定版"]
    assert b_id12.publisher == "東立"
    assert b_id12.target_sheet == "physical"
    # 七魔劍(03) 透過舊已購買(01)推斷出台灣角川 -> 電子書待購
    b_s3 = by_title["七魔劍支配天下(03)"]
    assert b_s3.publisher == "台灣角川"
    assert b_s3.target_sheet == "ebook"


def test_tracked_series_highlighting_and_sources():
    state = {
        "wishlist": [{"書名": "七魔劍支配天下(01)"}],
        "purchased": [{"書名": "葬送的芙莉蓮(12)"}],
        "tracked": [],
        "legacy_bought_titles": ["七魔劍支配天下(02)"],
    }
    index = build_sheet_index(state)
    books = [
        BookItem.from_raw({"title": "全新的未知作品(01)", "store": "誠品線上"}),
        BookItem.from_raw({"title": "七魔劍支配天下(03)", "store": "誠品線上"}),
        BookItem.from_raw({"title": "葬送的芙莉蓮(12)", "store": "金石堂"}),
    ]
    annotated = annotate_new_books(books, index)
    # 追蹤系列續集「七魔劍支配天下(03)」應排在最前面並標記 is_tracked
    assert annotated[0].title == "七魔劍支配天下(03)"
    assert annotated[0].is_tracked is True
    assert "待購買清單" in annotated[0].tracked_source
    assert "舊已購買" in annotated[0].tracked_source

    # 葬送的芙莉蓮(12) 已買，應標記 already_in_sheet
    frieren = next(b for b in annotated if "芙莉蓮" in b.title)
    assert frieren.already_in_sheet is True
    assert frieren.existing_status == "已購買"


def test_flask_api_endpoints():
    app = create_app()
    client = app.test_client()

    r_home = client.get("/")
    assert r_home.status_code == 200
    assert "BookTracker".encode("utf-8") in r_home.data
    assert "conflict-modal".encode("utf-8") in r_home.data
    assert "btn-unified-enrich-start".encode("utf-8") in r_home.data
    assert "pub-watermark".encode("utf-8") in r_home.data
    assert "status-filter-bar".encode("utf-8") in r_home.data
    assert "dedup-priority-list".encode("utf-8") in r_home.data
    assert "cfg-discord-token".encode("utf-8") in r_home.data
    assert "pub-dropdown-panel".encode("utf-8") in r_home.data

    r_pre = client.post("/api/books/preflight", json={"books": []})
    assert r_pre.status_code == 400

    r_enr = client.post("/api/sheet/enrich_all", json={"sheets": [], "mode": "all"})
    assert r_enr.status_code == 400

    r_disc = client.post("/api/discord/test", json={"discord_bot_token": "", "discord_channel_ids": []})
    assert r_disc.status_code == 400

    r_sc = client.get("/api/scrapers")
    assert r_sc.status_code == 200
    sc_data = r_sc.get_json()
    assert sc_data["ok"] is True
    ids = {s["store_id"] for s in sc_data["scrapers"]}
    assert {"books", "discord_books", "eslite", "kingstone"}.issubset(ids)

    r_gas = client.get("/api/gas_code")
    assert r_gas.status_code == 200
    assert "doPost" in r_gas.get_json()["code"]


def test_books_csv_and_html_import():
    from scrapers.books import parse_local_csv, parse_local_html

    csv_sample = (
        "書名,作者,出版社,出版日期,價格,連結,封面圖,簡介\n"
        "🔥[關注] 葬送的芙莉蓮(14),山田鐘人,東立,2026/12/15,優惠價79折118元,https://www.books.com.tw/products/0010999999?loc=test,https://img.example/1.jpg,簡介\n"
    )
    rows = parse_local_csv(csv_sample, category_label="漫畫")
    assert len(rows) == 1
    assert rows[0]["title"] == "葬送的芙莉蓮(14)"
    assert rows[0]["sale_price"] == 118
    assert rows[0]["publish_date"] == "2026-12-15"

    html_sample = """
    <div class="item">
      <h4><a href="//www.books.com.tw/products/0010888888?loc=p">七魔劍支配天下(10)</a></h4>
      <ul class="msg"><li class="info">作者：宇野朴人，出版社：台灣角川，出版日期：2026/11/20</li></ul>
      <div class="price"><span class="set2">優惠價79折221元</span></div>
    </div>
    """
    hrows = parse_local_html(html_sample, category_label="輕小說")
    assert len(hrows) == 1
    assert hrows[0]["author"] == "宇野朴人"
    assert hrows[0]["publisher"] == "台灣角川"
    assert hrows[0]["sale_price"] == 221


def test_check_submit_conflicts_by_isbn_and_title():
    state = {
        "purchased": [
            {
                "購買日期": "2026-10-01",
                "書名": "葬送的芙莉蓮(13)",
                "版本": "普通版",
                "出版社": "東立",
                "ISBN": "9786260220001",
            }
        ],
        "wishlist": [
            {
                "書名": "鏈鋸人 18",
                "版本": "普通版",
                "出版社": "東立",
                "加入日期": "2026-12-01",
                "ISBN": "",
            }
        ],
        "ebook_wishlist": [
            {
                "書名": "七魔劍支配天下(09)",
                "版本": "普通版",
                "出版社": "台灣角川",
                "加入日期": "2026-12-02",
                "ISBN": "9786264009999",
            }
        ],
        "tracked": [],
        "legacy_bought_titles": ["平凡職業造就世界最強（１２）"],
    }
    index = build_sheet_index(state)

    selected = [
        # 1. ISBN 吻合（即使副標題不同也能靠 ISBN 精準抓出已購買）
        {"title": "葬送的芙莉蓮: 黃金鄉篇 13", "isbn": "978-626-022-0001", "store": "誠品線上"},
        # 2. 書名＋全半形集數吻合舊已購買
        {"title": "平凡職業造就世界最強(12)", "isbn": "", "store": "金石堂"},
        # 3. 實體待購買清單已存在
        {"title": "鏈鋸人（１８）", "isbn": "", "store": "誠品線上"},
        # 4. 電子書待購買清單 ISBN 吻合
        {"title": "七魔劍支配天下 9", "isbn": "9786264009999", "store": "金石堂"},
        # 5. 全新未重複書籍
        {"title": "葬送的芙莉蓮(14)", "isbn": "9786260220018", "store": "誠品線上"},
    ]
    res = check_submit_conflicts(selected, index)
    assert len(res["safe_books"]) == 1
    assert res["safe_books"][0]["title"] == "葬送的芙莉蓮(14)"
    assert len(res["conflicts"]) == 4

    by_title = {c["title"]: c for c in res["conflicts"]}
    assert by_title["葬送的芙莉蓮: 黃金鄉篇 13"]["conflict_type"] == "purchased"
    assert by_title["葬送的芙莉蓮: 黃金鄉篇 13"]["matched_by"] == "ISBN"
    assert by_title["平凡職業造就世界最強(12)"]["conflict_type"] == "purchased"
    assert by_title["平凡職業造就世界最強(12)"]["matched_by"] == "書名與集數"
    assert by_title["鏈鋸人（１８）"]["conflict_type"] == "wishlist"
    assert by_title["鏈鋸人（１８）"]["existing_sheet"] == "待購買清單"
    assert by_title["七魔劍支配天下 9"]["conflict_type"] == "wishlist"
    assert by_title["七魔劍支配天下 9"]["matched_by"] == "ISBN"
    assert by_title["七魔劍支配天下 9"]["existing_sheet"] == "電子書待購買清單"


def test_v23_matching_vol1_isbn_weights_and_discord_embed():
    from core.organizer import _match_candidate
    from scrapers.discord_books import parse_discord_message

    # 1. 第 1 集匹配書店未標「1」的單行本
    t1 = BookItem.from_raw({"title": "快跟超可愛的我交往吧!(01)", "publisher": "尖端"})
    c1 = BookItem.from_raw({
        "title": "快跟超可愛的我交往吧!",
        "publisher": "尖端",
        "isbn": "9786263380141",
        "publish_date": "2022-07-14",
        "sale_price": 198,
    })
    ok1, sc1 = _match_candidate(t1, c1)
    assert ok1 is True and sc1 >= 90

    # 2. 誠品有 ISBN＋出版日應打敗金石堂無 ISBN＋無出版日（修正輪迴反派 1 覆蓋 bug）
    target = BookItem.from_raw({"title": "輪迴反派 1", "publisher": "東立"})
    es_cand = BookItem.from_raw({
        "title": "輪迴反派: 反派貴族因為不想死 1 (首刷限定版)",
        "publisher": "東立",
        "isbn": "9786260279639",
        "publish_date": "2026-08-17",
        "sale_price": 212,
        "list_price": 250,
    })
    ks_cand = BookItem.from_raw({
        "title": "輪迴反派1 ~反派貴族因為不想死~ (首刷限定版)",
        "publisher": "東立",
        "isbn": "",
        "publish_date": "",
        "sale_price": 237,
    })
    ok_e, sc_e = _match_candidate(target, es_cand)
    ok_k, sc_k = _match_candidate(target, ks_cand)
    assert ok_e and ok_k
    assert sc_e > sc_k

    # 3. Discord Webhook Embed 解析（還原使用者截圖《魔女之旅(25)限定版》）
    sample_msg = {
        "content": "📚 博客來【實體書】輕小說速報",
        "author": {"username": "實體輕小說報報"},
        "embeds": [
            {
                "title": "魔女之旅(25)限定版",
                "url": "https://www.books.com.tw/products/0011000001?loc=P_0001",
                "description": "📝 書籍簡介：...",
                "fields": [
                    {"name": "📅 出版日期", "value": "2026/12/14"},
                    {"name": "✍️ 作者", "value": "白石 定規 / 插畫：あずーる"},
                    {"name": "🏢 出版社", "value": "青文"},
                    {"name": "💰 價格", "value": "優惠價：79折213元"},
                ],
                "image": {"url": "https://im1.book.com.tw/image/getImage?i=cover.jpg"},
            }
        ],
    }
    parsed = parse_discord_message(sample_msg)
    assert len(parsed) == 1
    b = parsed[0]
    assert b["title"] == "魔女之旅(25)限定版"
    assert b["store"] == "博客來"
    assert b["from_discord"] is True
    assert b["category"] == "輕小說"
    assert b["publish_date"] == "2026-12-14"
    assert b["publisher"] == "青文"
    assert b["sale_price"] == 213
    assert b["list_price"] == 270
    assert b["url"] == "https://www.books.com.tw/products/0011000001"
    assert b["image_url"] == "https://im1.book.com.tw/image/getImage?i=cover.jpg"



