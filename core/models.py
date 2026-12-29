"""標準書籍資料模型與去重合併邏輯。"""

from __future__ import annotations

from dataclasses import dataclass, asdict, field
from datetime import date
import re
from typing import Any, Dict, List, Optional

from core.normalizer import (
    classify_purchase_target,
    is_final_volume_title,
    normalize_isbn,
    normalize_publisher,
    parse_book_title,
    sort_key_for_book,
)


def _to_int_price(val: Any) -> Optional[int]:
    if val is None or val == "":
        return None
    if isinstance(val, (int, float)):
        v = int(round(val))
        return v if v > 0 else None
    digits = "".join(ch for ch in str(val) if ch.isdigit())
    if not digits:
        return None
    v = int(digits)
    return v if v > 0 else None


def is_placeholder_cover(url: str) -> bool:
    """判斷封面圖片是否為空白、限制級遮罩圖、出版社網站 LOGO 或無效佔位圖。"""
    u = (url or "").strip().lower()
    if not u:
        return True
    # 1. 常見無效／佔位／限制級遮罩關鍵字
    if any(
        tok in u
        for tok in (
            "restricted.jpg",
            "restricted.png",
            "noimg",
            "noimage",
            "no_image",
            "default_cover",
            "adult-mask",
            "now_printing",
            "coming_soon",
            "comingsoon",
            "not_available",
            "placeholder",
            "blank.gif",
            # v5.0.7：過濾出版社／網站 LOGO 與通用分享圖，避免蓋掉日文版封面補位
            "logo_tongli",
            "tongli_logo",
            "site_logo",
            "brand_logo",
            "fb_logo",
            "og_logo",
            "og-logo",
            "share_logo",
            "default_og",
            "default-og",
            "favicon",
        )
    ):
        return True
    # 2. 路徑末段或檔名為純 logo.* / *_logo.* / *-logo.* / logo_*.*（例：/images/logo.png、/logo_kadokawa.jpg）
    if re.search(r"(?:^|/)(?:logo(?:[_-][^/?#]*)?|[^/?#]*[_-]logo)\.(?:jpg|jpeg|png|webp|gif|svg)(?:[?#]|$)", u):
        return True
    return False


@dataclass
class BookItem:
    title: str
    series_name: str = ""
    series_key: str = ""
    volume_num: Optional[float] = None
    volume_label: str = ""
    edition: str = "普通版"
    is_special: bool = False
    is_ebook: bool = False
    book_key: str = ""
    base_volume_key: str = ""
    author: str = ""
    illustrator: str = ""
    publisher: str = ""
    publish_date: str = ""
    list_price: Optional[int] = None
    sale_price: Optional[int] = None
    store: str = ""
    url: str = ""
    image_url: str = ""
    category: str = ""
    isbn: str = ""
    added_date: str = ""
    note: str = ""
    # 合併、日文原名、封面與追蹤輔助欄位
    original_name: str = ""
    cover_is_jp: bool = False
    is_restricted: bool = False
    from_discord: bool = False
    raw_genre: str = ""
    genre_tags: List[str] = field(default_factory=list)
    target_sheet: str = "ebook"   # "physical" (待購買清單) 或 "ebook" (電子書待購買清單)
    alt_stores: List[Dict[str, Any]] = field(default_factory=list)
    price_savings: int = 0
    is_final_volume: bool = False
    is_tracked: bool = False
    tracked_source: str = ""
    already_in_sheet: bool = False
    existing_status: str = ""  # "待購買清單" / "電子書待購買清單" / "已購買" / ""
    existing_detail: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_raw(
        cls,
        raw: Dict[str, Any],
        default_store: str = "",
        physical_publishers: Optional[List[str]] = None,
        ebook_publishers: Optional[List[str]] = None,
        default_target_sheet: str = "ebook",
    ) -> "BookItem":
        title = str(raw.get("title") or "").strip()
        parsed = parse_book_title(title)
        list_price = _to_int_price(raw.get("list_price"))
        sale_price = _to_int_price(raw.get("sale_price"))
        if sale_price is None and list_price is not None:
            sale_price = list_price
        if list_price is None and sale_price is not None:
            list_price = sale_price

        norm_pub = normalize_publisher(str(raw.get("publisher") or ""))
        explicit_target = str(raw.get("target_sheet") or "").strip()
        target_sheet = (
            explicit_target
            if explicit_target in ("physical", "ebook")
            else classify_purchase_target(
                norm_pub,
                physical_publishers=physical_publishers,
                ebook_publishers=ebook_publishers,
                default_target_sheet=default_target_sheet,
            )
        )

        img_url = str(raw.get("image_url") or "").strip()
        is_restricted = bool(raw.get("is_restricted")) or ("restricted" in img_url.lower())
        is_ebook = bool(raw.get("is_ebook")) or parsed.is_ebook
        raw_genre = str(raw.get("raw_genre") or "").strip()
        raw_tags = raw.get("genre_tags")
        genre_tags = [str(x).strip() for x in raw_tags if str(x).strip()] if isinstance(raw_tags, list) else []
        if is_restricted and "18禁／限制級" not in genre_tags:
            genre_tags.append("18禁／限制級")
        return cls(
            title=parsed.clean_title,
            series_name=str(raw.get("series_name") or parsed.series_name),
            series_key=parsed.series_key,
            volume_num=parsed.volume_num,
            volume_label=parsed.volume_label,
            edition=str(raw.get("edition") or parsed.edition),
            is_special=parsed.is_special,
            is_ebook=is_ebook,
            book_key=parsed.book_key,
            base_volume_key=parsed.base_volume_key,
            author=str(raw.get("author") or "").strip(),
            illustrator=str(raw.get("illustrator") or raw.get("繪師") or "").strip(),
            publisher=norm_pub,
            publish_date=str(raw.get("publish_date") or "").strip(),
            list_price=list_price,
            sale_price=sale_price,
            store=str(raw.get("store") or default_store).strip(),
            url=str(raw.get("url") or "").strip(),
            image_url=img_url,
            category=str(raw.get("category") or "").strip(),
            isbn=normalize_isbn(str(raw.get("isbn") or "")),
            added_date=str(raw.get("added_date") or date.today().isoformat()),
            note=str(raw.get("note") or "").strip(),
            original_name=str(raw.get("original_name") or "").strip(),
            cover_is_jp=bool(raw.get("cover_is_jp", False)),
            is_restricted=is_restricted,
            from_discord=bool(raw.get("from_discord", False)),
            raw_genre=raw_genre,
            genre_tags=genre_tags,
            target_sheet=target_sheet,
        )


def _store_rank(store_name: str, priority: List[str]) -> int:
    try:
        return priority.index(store_name)
    except ValueError:
        return len(priority) + 1


def _are_same_book_prefix(a: BookItem, b: BookItem) -> bool:
    """
    第 3 層跨店同書判定：處理「一家書店把集數放在副標題前、另一家放副標題後」的情況
    （例如「初始攻擊力為零的劍聖譚3~被青梅竹馬...~」vs「初始攻擊力為零的劍聖譚: 被青梅竹馬...~ 3」）。
    條件：
      1. 皆有明確集數且集數相同
      2. 普通版 vs 特裝版屬性相同（若皆為特裝版則版本名也須相同）
      3. 其中一方的 series_key（長度 >= 4）是另一方的開頭前綴
    """
    if a.volume_num is None or b.volume_num is None:
        return False
    if abs(a.volume_num - b.volume_num) > 0.01:
        return False
    if a.is_special != b.is_special:
        return False
    if a.is_special and a.edition != b.edition:
        return False
    ka, kb = a.series_key, b.series_key
    if not ka or not kb:
        return False
    short_k, long_k = (ka, kb) if len(ka) <= len(kb) else (kb, ka)
    return len(short_k) >= 4 and long_k.startswith(short_k)


def deduplicate_books(
    books: List[BookItem],
    store_priority: Optional[List[str]] = None,
    exclude_ebooks: bool = True,
    physical_publishers: Optional[List[str]] = None,
    dedup_priority: Optional[List[str]] = None,
    ebook_publishers: Optional[List[str]] = None,
    default_target_sheet: str = "ebook",
) -> List[BookItem]:
    """
    三層跨書店智慧去重：
    - 預設排除電子書
    - Layer 1（最精準）：相同有效 ISBN-10/13 直接合併（不同版本/特裝版 ISBN 不同不會誤合併）
    - Layer 2：相同 book_key（正規化系列名 + 集數 + 普通/特裝）合併
    - Layer 3：相同集數＋相同普通/特裝＋主書名前綴相同（處理集數在副標題前 vs 後的跨店差異）合併
    - 合併後依使用者自訂的 dedup_priority（price / store / completeness）選出主筆，
      並互相補齊出版社、作者、出版日、ISBN、日文原名與真實封面（自動替換 restricted.jpg）。
    """
    priority = store_priority or ["博客來", "誠品線上", "金石堂"]
    order_dims = [d for d in (dedup_priority or ["price", "store", "completeness"]) if d in ("price", "store", "completeness")]
    for fallback_dim in ("price", "store", "completeness"):
        if fallback_dim not in order_dims:
            order_dims.append(fallback_dim)

    filtered = [b for b in books if b.title and not (exclude_ebooks and b.is_ebook)]
    groups: List[List[BookItem]] = []
    isbn_to_gid: Dict[str, int] = {}
    key_to_gid: Dict[str, int] = {}

    for b in filtered:
        key = b.book_key if not b.is_special else f"{b.book_key}::{b.edition}"
        gid: Optional[int] = None

        # Layer 1: ISBN 精準比對
        if b.isbn and b.isbn in isbn_to_gid:
            gid = isbn_to_gid[b.isbn]
        # Layer 2: 標準 book_key 比對（若兩者皆有不同有效 ISBN，代表不同版本，不誤併）
        elif key in key_to_gid:
            cand_gid = key_to_gid[key]
            if not (b.isbn and any(x.isbn and x.isbn != b.isbn for x in groups[cand_gid])):
                gid = cand_gid
        # Layer 3: 同集數＋主副標題前綴比對（避免不同書店集數擺放位置不同造成重複與錯分類）
        if gid is None and b.volume_num is not None:
            for idx, grp in enumerate(groups):
                # 若兩者皆有不同 ISBN，則絕不強行合併（確保不同版本不被誤併！）
                if b.isbn and any(x.isbn and x.isbn != b.isbn for x in grp):
                    continue
                if any(_are_same_book_prefix(b, x) for x in grp):
                    gid = idx
                    break

        if gid is None:
            gid = len(groups)
            groups.append([b])
        else:
            groups[gid].append(b)

        if b.isbn:
            isbn_to_gid[b.isbn] = gid
        key_to_gid[key] = gid

    result: List[BookItem] = []
    for group in groups:
        def pick_score(item: BookItem):
            price_val = item.sale_price if item.sale_price is not None else 999999
            real_img = "" if is_placeholder_cover(item.image_url) else item.image_url
            completeness = sum(
                1 for x in [item.author, item.illustrator, item.publisher, item.publish_date, item.isbn, real_img, item.url] if x
            )
            dim_values = {
                "price": price_val,
                "store": _store_rank(item.store, priority),
                "completeness": -completeness,
            }
            return tuple(dim_values[d] for d in order_dims)

        group_sorted = sorted(group, key=pick_score)
        best = group_sorted[0]

        alts = []
        seen_stores = {best.store}
        for other in group_sorted[1:]:
            if not best.author and other.author:
                best.author = other.author
            if not best.illustrator and other.illustrator:
                best.illustrator = other.illustrator
            if not best.publisher and other.publisher:
                best.publisher = normalize_publisher(other.publisher)
            if not best.publish_date and other.publish_date:
                best.publish_date = other.publish_date
            if not best.isbn and other.isbn:
                best.isbn = other.isbn
            if not best.original_name and other.original_name:
                best.original_name = other.original_name
            if other.is_restricted:
                best.is_restricted = True
                if "18禁／限制級" not in best.genre_tags:
                    best.genre_tags.append("18禁／限制級")
            if other.raw_genre and not best.raw_genre:
                best.raw_genre = other.raw_genre
            for gt in (other.genre_tags or []):
                if gt and gt not in best.genre_tags:
                    best.genre_tags.append(gt)
            if other.from_discord and best.store == "博客來":
                best.from_discord = True
            # 若主筆封面為空白／佔位圖，或主筆為日文版臨時封面而其他書店已有真實台版封面，優先升級為台版封面！
            if (is_placeholder_cover(best.image_url) or (best.cover_is_jp and not other.cover_is_jp)) and not is_placeholder_cover(other.image_url):
                best.image_url = other.image_url
                best.cover_is_jp = other.cover_is_jp
            # 若主筆定價等於優惠價（例如單靠折扣價推估）而其他書店有更精準的原定價
            if other.list_price and (not best.list_price or (best.list_price == best.sale_price and other.list_price > best.list_price)):
                best.list_price = other.list_price
            if other.store not in seen_stores:
                seen_stores.add(other.store)
                alts.append({
                    "store": other.store,
                    "sale_price": other.sale_price,
                    "list_price": other.list_price,
                    "url": other.url,
                })
        # 補齊出版社後重新計算實體／電子書分流目標與跨店價差
        best.target_sheet = classify_purchase_target(
            best.publisher,
            physical_publishers=physical_publishers,
            ebook_publishers=ebook_publishers,
            default_target_sheet=default_target_sheet,
        )
        best.alt_stores = alts
        best.is_final_volume = is_final_volume_title(best.title)
        if best.sale_price and alts:
            alt_prices = [a["sale_price"] for a in alts if a.get("sale_price") and a["sale_price"] > best.sale_price]
            best.price_savings = (max(alt_prices) - best.sale_price) if alt_prices else 0
        else:
            best.price_savings = 0
        result.append(best)

    result.sort(key=lambda b: sort_key_for_book(parse_book_title(b.title)))
    return result
