"""
同人社團 ↔ 作者／繪師對應管理與比對引擎（core/doujin.py，v4.1.0）
===================================================================
提供：
  1. 社團 ↔ 作者（筆名）雙向對應表維護與合併（支援 Melonbooks 哈密瓜 & Toranoana 虎之穴 ID、Pixiv／X 連結）
  2. 同人藏書統計（各社團已購冊數、待購冊數、已知作品數與入手率）
  3. 簽名本收集提醒：「只要曾買過該社團或該作者的任一本作品」即於商店頁面提示已入手紀錄
  4. 購買紀錄（通常注文履歴）匯入去重與背景慢爬佇列管理
"""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime
import re
import unicodedata
import uuid
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple


_CIRCLE_COUNT_SUFFIX_RE = re.compile(
    r"(?:\s*[(（\[]\s*(?:作品[数數]|登録[数數]|商品[数數]|該当)\s*[:：]?\s*\d+\s*(?:件|冊|点|作品)?\s*[)）\]]"
    r"|\s*[(（\[]\s*\d+\s*(?:作品|件|冊|点)\s*[)）\]]"
    r"|\s*作品[数數]\s*[:：]\s*\d+)\s*$",
    re.IGNORECASE,
)


def clean_circle_name(raw: Any) -> str:
    """清理社團名稱尾端動態計數雜訊（如「(作品数:42)」「（12作品）」），並保留真正社團別名括號。"""
    s = str(raw or "").replace("\xa0", " ").replace("\u3000", " ")
    s = re.sub(r"\s+", " ", s).strip()
    if not s:
        return ""
    for _ in range(3):
        nxt = _CIRCLE_COUNT_SUFFIX_RE.sub("", s).strip()
        if nxt == s:
            break
        s = nxt
    return s


# 明確的商業書系／文庫／漫畫標籤／大型出版社（即使商品頁 404 也能 100% 精準辨識，不誤傷含「書店／堂」的真實同人社團）
_COMMERCIAL_IMPRINT_REGEXES = (
    re.compile(r"文庫(?:[A-Za-z0-9Ｊ・\-\s]*)$", re.IGNORECASE),
    re.compile(r"(?:コミックス|\bCOMICS?\b)", re.IGNORECASE),
    re.compile(r"(?:ノベルズ|ノベルス|ノベル)$", re.IGNORECASE),
    re.compile(r"^MFC(?:\s|$|・)", re.IGNORECASE),
    re.compile(r"(?:キューン|フォワード|ピクシブ)シリーズ$", re.IGNORECASE),
    re.compile(r"(?:カドカワBOOKS|MFブックス|PASH!ブックス|ツギクルブックス|電撃の新文芸|サーガフォレスト|モンスター文庫)", re.IGNORECASE),
    re.compile(r"^(?:GA|MF|HJ|GC|ダッシュエックス|ファンタジア|スニーカー|ガガガ|ファミ通|オーバーラップ|講談社ラノベ|集英社|美少女|二次元ドリーム)(?:文庫|ノベルズ|ノベルス|ブックス)", re.IGNORECASE),
)

_COMMERCIAL_BRAND_EXACT_OR_SUB = {
    "メロンブックス", "melonbooks", "とらのあな", "toranoana",
    "kadokawa", "角川書店", "角川", "富士見書房", "アスキーメディアワークス", "メディアファクトリー", "エンターブレイン",
    "sbクリエイティブ", "講談社", "集英社", "小学館", "芳文社", "一迅社", "秋田書店", "白泉社", "双葉社", "竹書房",
    "新潮社", "徳間書店", "幻冬舎", "ワニマガジン", "ワニマガジン社", "wanimagazine", "コアマガジン",
    "ジーオーティー", "got", "キルタイムコミュニケーション", "文苑堂", "茜新社", "三和出版", "笠倉出版社",
    "ヒット出版社", "ジーウォーク", "エンジェル出版", "フランス書院", "プランタン出版", "オークラ出版",
    "リブレ", "スクウェアエニックス", "オーバーラップ", "ホビージャパン", "マイクロマガジン社",
    "マッグガーデン", "フロンティアワークス", "アーススターエンターテイメント", "アルファポリス",
    "東立", "台灣角川", "青文", "尖端", "長鴻", "台灣東販", "平心", "三日月", "蓋亞", "四季",
}


def is_commercial_imprint_name(name: Any, extra_overrides: Optional[Iterable[str]] = None) -> bool:
    """判斷名稱是否為商業出版社／商業文庫／商業漫畫書系（含使用者自訂白名單）。"""
    cleaned = clean_circle_name(name)
    if not cleaned:
        return False
    norm_k = normalize_doujin_key(cleaned)
    if extra_overrides:
        for ov in extra_overrides:
            ov_k = normalize_doujin_key(clean_circle_name(ov))
            if ov_k and ov_k == norm_k:
                return True
    if norm_k in {normalize_doujin_key(b) for b in _COMMERCIAL_BRAND_EXACT_OR_SUB}:
        return True
    for rx in _COMMERCIAL_IMPRINT_REGEXES:
        if rx.search(cleaned):
            return True
    return False


def normalize_doujin_key(text: Any) -> str:
    """正規化同人社團名、作者筆名或作品標題，供跨商店精準比對。"""
    s = unicodedata.normalize("NFKC", clean_circle_name(text)).strip().lower()
    s = re.sub(r"[\s\u3000・·\-－_＿:：~～!！?？,，.。()（）\[\]【】「」『』/／\\]+", "", s)
    return s


_AUTHOR_ROLE_LABELS = {
    "原作", "作画", "作畫", "漫画", "漫畫", "イラスト", "イラストレーター",
    "キャラクター原案", "キャラ原案", "キャラクターデザイン", "キャラデザイン",
    "ネーム構成", "ネーム", "構成", "監修", "原案", "著", "絵", "繪", "文",
    "插畫", "插画", "繪者", "绘者", "譯者", "译者", "翻譯", "翻译",
    "編劇", "编剧", "腳本", "脚本", "劇本", "剧本", "責任編集", "編集", "編集部",
    "アンソロジー", "他", "ほか", "など", "その他", "author", "illustrator", "manga", "story", "art",
}

_AUTHOR_ROLE_PREFIX_RE = re.compile(
    r"^(?:キャラクター原案|キャラ原案|キャラクターデザイン|キャラデザイン|ネーム構成|責任編集|イラストレーター|"
    r"原作|作画|作畫|漫画|漫畫|イラスト|ネーム|構成|監修|原案|插畫|插画|繪者|绘者|譯者|译者|翻譯|翻译|"
    r"編劇|编剧|腳本|脚本|劇本|剧本|編集|著|絵|繪|文)\s*[:：／/・\s]+\s*",
    re.IGNORECASE,
)


def is_author_role_noise(name: str) -> bool:
    s = unicodedata.normalize("NFKC", str(name or "")).strip().lower()
    if not s:
        return True
    s_clean = re.sub(r"[\s\u3000:：()（）\[\]【】]+", "", s)
    return s_clean in _AUTHOR_ROLE_LABELS or s in _AUTHOR_ROLE_LABELS


_JP_FURIGANA_PAREN_RE = re.compile(
    r"^(.+?)\s*[(（]\s*[ァ-ヶー・\u3040-\u309f\s]+\s*[)）]\s*$"
)


def strip_jp_furigana_paren(name: Any) -> str:
    """移除日本社團頁筆名尾端的純假名讀音括號（例：「餃子ぬこ (ギョウザヌコ)」→「餃子ぬこ」），保留非純假名別名。"""
    s = str(name or "").replace("\xa0", " ").replace("\u3000", " ")
    s = re.sub(r"\s+", " ", s).strip()
    if not s:
        return ""
    m = _JP_FURIGANA_PAREN_RE.match(s)
    if m and m.group(1).strip():
        return m.group(1).strip()
    return s


def parse_melon_circle_profile_html(html: str, circle_id: str = "") -> Dict[str, Any]:
    """
    v4.4.3：解析哈密瓜社團主頁 HTML（/circle/index.php?circle_id=...）：
    - 優先擷取個人資訊表的 ペンネーム（自動去假名讀音括號）、Pixiv / X / 官網連結；
    - 若 ペンネーム 為空，改從社團主頁作品卡片的 text_type=author 連結依出現頻率選出主力繪師（最多 3 位，防合誌客座灌水）。
    """
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html or "", "html.parser")
    profile_authors: List[str] = []
    pixiv_url = ""
    twitter_url = ""
    site_url = ""

    for tr in soup.select("table tr"):
        th = tr.find("th")
        td = tr.find("td")
        if not th or not td:
            continue
        th_t = th.get_text(" ", strip=True)
        td_t = td.get_text(" ", strip=True)
        if any(k in th_t for k in ("ペンネーム", "作家")):
            if td_t and td_t != "-":
                for seg in re.split(r"[,，、/\n;；|｜]+", td_t):
                    cleaned = strip_jp_furigana_paren(seg)
                    profile_authors.extend(split_author_names(cleaned))
        for a in td.find_all("a", href=True):
            href = str(a.get("href") or "").strip()
            if not href.startswith("http"):
                continue
            hl = href.lower()
            if ("pixiv.net" in hl or "pixiv.me" in hl) and not pixiv_url:
                pixiv_url = href
            elif ("twitter.com" in hl or "x.com" in hl) and not twitter_url:
                twitter_url = href
            elif "ホームページ" in th_t and not site_url:
                site_url = href
        # 部分社團頁將 Pixiv / X / 官網以純文字印在 <td> 內（無 <a>）
        if not pixiv_url and ("pixiv.net" in td_t.lower() or "pixiv.me" in td_t.lower()):
            mp = re.search(r"https?://[^\s<>\"']+", td_t)
            if mp:
                pixiv_url = mp.group(0)
        if not twitter_url and ("twitter.com" in td_t.lower() or "x.com" in td_t.lower()):
            mt = re.search(r"https?://[^\s<>\"']+", td_t)
            if mt:
                twitter_url = mt.group(0)
        if not site_url and "ホームページ" in th_t and td_t.startswith("http"):
            ms = re.search(r"https?://[^\s<>\"']+", td_t)
            if ms:
                site_url = ms.group(0)

    final_authors = split_author_names(profile_authors)
    if not final_authors:
        # 表格無 ペンネーム：統計作品卡片上的作家連結頻率，挑出主力繪師（去重合併全半形空白異寫）
        freq: Counter = Counter()
        display_by_key: Dict[str, str] = {}
        for a in soup.select('a[href*="text_type=author"]'):
            for nm in split_author_names(strip_jp_furigana_paren(a.get_text(" ", strip=True))):
                ak = normalize_doujin_key(nm)
                if not ak:
                    continue
                freq[ak] += 1
                if ak not in display_by_key:
                    display_by_key[ak] = nm
        if freq:
            ranked = freq.most_common(6)
            multi = [display_by_key[k] for k, cnt in ranked if cnt >= 2][:3]
            final_authors = multi if multi else [display_by_key[k] for k, _ in ranked[:2]]

    return {
        "melon_circle_id": re.sub(r"[^\d]", "", str(circle_id or "")),
        "authors": final_authors,
        "pixiv_url": pixiv_url,
        "twitter_url": twitter_url,
        "site_url": site_url,
    }


_DOUJIN_PREFIX_BRACKET_RE = re.compile(
    r"^\s*(【[^】]{1,50}】|\[[^\]]{1,50}\]|《[^》]{1,50}》|〈[^〉]{1,50}〉|★[^★]{1,35}★)"
)
_DOUJIN_SUFFIX_BRACKET_RE = re.compile(
    r"(【[^】]{1,50}】|\[[^\]]{1,50}\]|（[^）]{1,40}）|\([^)]{1,40}\))\s*$"
)
_SIGNED_TAG_RE = re.compile(r"(?:サイン|直筆|簽名|親簽|当選者用)", re.IGNORECASE)

DEFAULT_DOUJIN_PREFIX_PRESETS: List[str] = [
    "【サイン本】",
    "【*サイン*】",
    "【当選者用】",
    "【サイン会応募用商品】",
    "【直筆サイン入り】",
    "【2次】",
    "【C*】",
]

DEFAULT_DOUJIN_SUFFIX_PRESETS: List[str] = [
    "【C*】",
    "【コミティア*】",
    "【20*GW】",
    "【特典付】",
    "【受注予約】",
    "【第二版】",
]


def _compile_affix_pattern(rule: str, is_prefix: bool) -> Optional[re.Pattern]:
    """將單條前綴／後綴規則（支援萬用字元 *）編譯為不區分大小寫的正則。"""
    s = unicodedata.normalize("NFKC", str(rule or "")).strip()
    if not s:
        return None
    parts = [re.escape(p) for p in s.split("*")]
    body = r"[^】\]\n]{0,45}".join(parts)
    if is_prefix:
        return re.compile(r"^\s*" + body + r"\s*", re.IGNORECASE)
    return re.compile(r"\s*" + body + r"\s*$", re.IGNORECASE)


def strip_doujin_title_affixes(
    title: Any,
    prefixes: Optional[Iterable[str]] = None,
    suffixes: Optional[Iterable[str]] = None,
    *,
    strip_all_brackets: bool = False,
) -> Tuple[str, Dict[str, Any]]:
    """
    v4.4.4：非破壞性隱藏／剝除同人書名前綴與後綴（支援精準字串與 * 萬用字元）。
    回傳 (display_title, {"is_signed": bool, "stripped_prefixes": [...], "stripped_suffixes": [...]}).
    """
    raw = str(title or "").strip()
    if not raw:
        return "", {"is_signed": False, "stripped_prefixes": [], "stripped_suffixes": []}

    is_signed = bool(_SIGNED_TAG_RE.search(raw))
    cur = raw
    stripped_p: List[str] = []
    stripped_s: List[str] = []

    p_regs = [r for r in (_compile_affix_pattern(x, True) for x in (prefixes or [])) if r is not None]
    s_regs = [r for r in (_compile_affix_pattern(x, False) for x in (suffixes or [])) if r is not None]

    for _ in range(8):
        changed = False
        cur_nfkc = unicodedata.normalize("NFKC", cur)
        for rx in p_regs:
            m = rx.match(cur_nfkc)
            if m and m.end() > 0 and m.end() < len(cur_nfkc):
                stripped_p.append(cur[:m.end()].strip())
                cur = cur[m.end():].strip()
                cur_nfkc = unicodedata.normalize("NFKC", cur)
                changed = True
                break
        if changed:
            continue
        for rx in s_regs:
            m = rx.search(cur_nfkc)
            if m and m.start() > 0:
                stripped_s.append(cur[m.start():].strip())
                cur = cur[:m.start()].strip()
                cur_nfkc = unicodedata.normalize("NFKC", cur)
                changed = True
                break
        if not changed:
            break

    if strip_all_brackets:
        for _ in range(6):
            m = _DOUJIN_PREFIX_BRACKET_RE.match(cur)
            if m and m.end() < len(cur):
                stripped_p.append(m.group(1))
                cur = cur[m.end():].strip()
            else:
                break
        for _ in range(6):
            m2 = _DOUJIN_SUFFIX_BRACKET_RE.search(cur)
            if m2 and m2.start() > 0:
                stripped_s.append(m2.group(1))
                cur = cur[:m2.start()].strip()
            else:
                break

    final_title = cur.strip() or raw
    return final_title, {
        "is_signed": is_signed,
        "stripped_prefixes": stripped_p,
        "stripped_suffixes": stripped_s,
    }


def detect_doujin_title_affix_candidates(sheet_state: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """
    v4.4.4：自動掃描書庫內同人／哈密瓜／虎之穴書籍，偵測高頻出現的前綴與後綴標籤供一鍵勾選組合。
    """
    st = sheet_state or {}
    pref_cnt: Counter = Counter()
    suff_cnt: Counter = Counter()

    for sec in ("purchased", "wishlist", "ebook_wishlist"):
        for r in (st.get(sec) or []):
            if not isinstance(r, dict):
                continue
            cir = str(r.get("社團") or "").strip()
            u = str(r.get("連結") or "").lower()
            if not cir and "melonbooks" not in u and "toranoana" not in u and not is_row_doujin_book(r):
                continue
            t = str(r.get("書名") or "").strip()
            if not t:
                continue
            rem = t
            for _ in range(5):
                m = _DOUJIN_PREFIX_BRACKET_RE.match(rem)
                if not m or m.end() >= len(rem):
                    break
                pref_cnt[m.group(1).strip()] += 1
                rem = rem[m.end():].strip()
            rem2 = t
            for _ in range(5):
                m2 = _DOUJIN_SUFFIX_BRACKET_RE.search(rem2)
                if not m2 or m2.start() <= 0:
                    break
                suff_cnt[m2.group(1).strip()] += 1
                rem2 = rem2[:m2.start()].strip()

    # 若偵測到多筆同類型活動標籤，自動組合萬用建議（例如 【*サイン*】、【C*】、【コミティア*】）
    smart_pref: List[Dict[str, Any]] = []
    sign_p_total = sum(cnt for tag, cnt in pref_cnt.items() if _SIGNED_TAG_RE.search(tag))
    if sign_p_total >= 2:
        smart_pref.append({"tag": "【*サイン*】", "count": sign_p_total, "is_wildcard": True, "label": "所有含「サイン」前綴"})
    c_p_total = sum(cnt for tag, cnt in pref_cnt.items() if re.match(r"^【C\d+", tag, re.I))
    if c_p_total >= 2:
        smart_pref.append({"tag": "【C*】", "count": c_p_total, "is_wildcard": True, "label": "所有 Comiket (C10x) 前綴"})

    smart_suff: List[Dict[str, Any]] = []
    c_s_total = sum(cnt for tag, cnt in suff_cnt.items() if re.match(r"^【C\d+", tag, re.I))
    if c_s_total >= 2:
        smart_suff.append({"tag": "【C*】", "count": c_s_total, "is_wildcard": True, "label": "所有 Comiket (C10x) 後綴"})
    ct_s_total = sum(cnt for tag, cnt in suff_cnt.items() if "コミティア" in tag)
    if ct_s_total >= 2:
        smart_suff.append({"tag": "【コミティア*】", "count": ct_s_total, "is_wildcard": True, "label": "所有 COMITIA 後綴"})
    gw_s_total = sum(cnt for tag, cnt in suff_cnt.items() if re.match(r"^【20\d{2}GW", tag, re.I))
    if gw_s_total >= 2:
        smart_suff.append({"tag": "【20*GW】", "count": gw_s_total, "is_wildcard": True, "label": "所有黃金週 (20xxGW) 後綴"})

    return {
        "prefixes": smart_pref + [{"tag": tag, "count": cnt, "is_wildcard": False} for tag, cnt in pref_cnt.most_common(50)],
        "suffixes": smart_suff + [{"tag": tag, "count": cnt, "is_wildcard": False} for tag, cnt in suff_cnt.most_common(50)],
        "preset_prefixes": list(DEFAULT_DOUJIN_PREFIX_PRESETS),
        "preset_suffixes": list(DEFAULT_DOUJIN_SUFFIX_PRESETS),
    }


_COMM_PURE_VOL_RE = re.compile(
    r"^[\(\[（【]\s*(?:第?\s*0*\d{1,3}(?:\.\d+)?\s*(?:集|冊|卷|話|完|全)?|vol\.?\s*\d+|完|全|上|中|下)\s*[\)\]）】]$",
    re.I,
)
_COMM_TRAILING_PLAIN_RE = re.compile(
    r"(?:首刷附錄版|首刷限定版|首刷特典版|首刷特裝版|首刷版|特裝版|限定版|豪華限定版|豪華版|附書卡|附特典|電子書|小說版|漫畫版|輕小說)\s*$",
    re.I,
)
DEFAULT_COMM_PREFIX_PRESETS = ["【輕小說】", "【漫畫】", "【電子書】", "（電子書）", "【限】"]
DEFAULT_COMM_SUFFIX_PRESETS = [
    "（電子書）",
    "(電子書)",
    "（限）",
    "(限)",
    "首刷限定版",
    "首刷附錄版",
    "特裝版",
    "限定版",
    "（特裝版）",
    "（首刷限定版）",
]


def detect_commercial_title_affix_candidates(sheet_state: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """
    v4.9.0：掃描書庫內輕小說與漫畫（排除同人本），自動偵測高頻出現的書名前綴與後綴標籤（自動排除純集數括號如 (01)），供非破壞性隱藏或批次刪除預覽選用。
    """
    st = sheet_state or {}
    pref_cnt: Counter = Counter()
    suff_cnt: Counter = Counter()

    for sec in ("purchased", "wishlist", "ebook_wishlist"):
        for r in (st.get(sec) or []):
            if not isinstance(r, dict):
                continue
            if is_row_doujin_book(r):
                continue
            t = str(r.get("書名") or "").strip()
            if not t:
                continue
            # 前綴括號標籤
            rem = t
            for _ in range(4):
                m = _DOUJIN_PREFIX_BRACKET_RE.match(rem)
                if not m or m.end() >= len(rem):
                    break
                tag = m.group(1).strip()
                if tag and not _COMM_PURE_VOL_RE.match(tag):
                    pref_cnt[tag] += 1
                rem = rem[m.end():].strip()
            # 後綴括號標籤或尾端版本字樣
            rem2 = t
            for _ in range(4):
                m2 = _DOUJIN_SUFFIX_BRACKET_RE.search(rem2)
                if m2 and m2.start() > 0:
                    tag2 = m2.group(1).strip()
                    if tag2 and not _COMM_PURE_VOL_RE.match(tag2):
                        suff_cnt[tag2] += 1
                        rem2 = rem2[:m2.start()].strip()
                        continue
                m3 = _COMM_TRAILING_PLAIN_RE.search(rem2)
                if m3 and m3.start() > 0:
                    tag3 = m3.group(0).strip()
                    if tag3:
                        suff_cnt[tag3] += 1
                    rem2 = rem2[:m3.start()].strip()
                    continue
                break

    return {
        "prefixes": [{"tag": tag, "count": cnt, "is_wildcard": False} for tag, cnt in pref_cnt.most_common(50)],
        "suffixes": [{"tag": tag, "count": cnt, "is_wildcard": False} for tag, cnt in suff_cnt.most_common(50)],
        "preset_prefixes": list(DEFAULT_COMM_PREFIX_PRESETS),
        "preset_suffixes": list(DEFAULT_COMM_SUFFIX_PRESETS),
    }


def parse_melon_circle_works_html(html: str) -> List[Dict[str, Any]]:
    """
    v4.4.4：從哈密瓜社團主頁或搜尋結果頁 HTML 解析全部作品標題、商品網址與無遮罩封面原圖網址。
    """
    from bs4 import BeautifulSoup
    from core.cover_vault import sanitize_melonbooks_cover_url

    soup = BeautifulSoup(html or "", "html.parser")
    works: List[Dict[str, Any]] = []
    seen_pid: Set[str] = set()
    for li in soup.select("li"):
        a = li.select_one('a[href*="product_id="]')
        if not a:
            continue
        href = str(a.get("href") or "")
        pm = re.search(r"product_id=(\d+)", href, re.I)
        if not pm:
            continue
        pid = pm.group(1)
        if pid in seen_pid:
            continue
        title_el = li.select_one(".item-name, .product_title, p.title")
        title = (title_el or a).get_text(" ", strip=True)
        if not title:
            continue
        img = li.select_one("img")
        raw_src = str((img.get("data-src") or img.get("src") or "") if img else "").strip()
        cover_url = sanitize_melonbooks_cover_url(raw_src)
        seen_pid.add(pid)
        works.append({
            "store": "melonbooks",
            "product_id": pid,
            "title": title,
            "url": f"https://www.melonbooks.co.jp/detail/detail.php?product_id={pid}",
            "cover_url": cover_url,
        })
    return works


def _bigram_dice(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    if len(a) < 2 or len(b) < 2:
        return 0.0
    ga = {a[i:i + 2] for i in range(len(a) - 1)}
    gb = {b[i:i + 2] for i in range(len(b) - 1)}
    return (2.0 * len(ga & gb)) / (len(ga) + len(gb))


def match_clean_title_to_circle_works(
    book_title: str,
    works: Iterable[Dict[str, Any]],
    *,
    prefixes: Optional[Iterable[str]] = None,
    suffixes: Optional[Iterable[str]] = None,
) -> Optional[Dict[str, Any]]:
    """
    v4.4.4：將簽名本／期間限定本剝除前後綴後的純書名，與社團作品清單比對出同一本書的一般版（含有效封面網址）。
    """
    core_title, _ = strip_doujin_title_affixes(book_title, prefixes=prefixes, suffixes=suffixes, strip_all_brackets=True)
    want_k = normalize_doujin_key(core_title)
    if not want_k or len(want_k) < 2:
        return None

    best_work: Optional[Dict[str, Any]] = None
    best_score = 0.0
    for w in (works or []):
        if not isinstance(w, dict):
            continue
        cov = str(w.get("cover_url") or "").strip()
        if not cov:
            continue
        w_title = str(w.get("title") or "").strip()
        if not w_title:
            continue
        w_core, _ = strip_doujin_title_affixes(w_title, prefixes=prefixes, suffixes=suffixes, strip_all_brackets=True)
        wk = normalize_doujin_key(w_core)
        if not wk:
            continue
        score = 0.0
        if want_k == wk:
            score = 100.0
        elif len(want_k) >= 4 and (want_k in wk or wk in want_k):
            ratio = min(len(want_k), len(wk)) / max(len(want_k), len(wk))
            if ratio >= 0.45:
                score = 80.0 + ratio * 15.0
        else:
            sim = _bigram_dice(want_k, wk)
            if sim >= 0.72:
                score = sim * 85.0
        # 優先選擇非簽名的一般販售版封面（商品標題不含 サイン）
        if score > 0 and not _SIGNED_TAG_RE.search(w_title):
            score += 2.0
        if score > best_score:
            best_score = score
            best_work = w
    return best_work if best_score >= 60.0 else None


def split_author_names(raw: Any) -> List[str]:
    """將作者／筆名欄位拆分為乾淨名單（支援逗號、頓號、斜線與換行，自動剝除與過濾原作／作画／イラスト等職稱詞與假名讀音括號）。"""
    if isinstance(raw, list):
        raw_pieces = [str(x or "").strip() for x in raw]
    else:
        raw_pieces = [str(raw or "")]
    pieces: List[str] = []
    for rp in raw_pieces:
        for seg in re.split(r"[,，、/\n;；|｜]+", rp):
            pieces.append(seg)
    out: List[str] = []
    seen: Set[str] = set()
    for p in pieces:
        cleaned = strip_jp_furigana_paren(p)
        # 反覆剝除前綴職稱（例：「原作：XXX」「作画：YYY」）
        for _ in range(3):
            nxt = _AUTHOR_ROLE_PREFIX_RE.sub("", cleaned).strip()
            if nxt == cleaned:
                break
            cleaned = nxt
        cleaned = cleaned.strip(" ：:()（）[]【】")
        if not cleaned or is_author_role_noise(cleaned):
            continue
        k = normalize_doujin_key(cleaned)
        if k and k not in seen:
            seen.add(k)
            out.append(cleaned)
    return out


def is_row_doujin_book(row: Dict[str, Any]) -> bool:
    """判斷單筆書單列是否屬於同人／社團書籍（商業出版社單行本無社團且非同人誌版時回傳 False，徹底不混入同人統計）。"""
    if not isinstance(row, dict):
        return False
    if str(row.get("社團") or "").strip():
        return True
    ed = str(row.get("版本") or "").strip()
    if "同人" in ed:
        return True
    store = str(row.get("書店來源") or "").strip()
    if re.search(r"(?:會場|comiket|\b(?:ff|cwt)\d*)", store, re.IGNORECASE):
        return True
    return False


def extract_product_id_from_url(url: str) -> Tuple[str, str]:
    """從哈密瓜或虎之穴商品網址抽出 (store_id, product_id)。"""
    u = str(url or "").strip()
    if not u:
        return "", ""
    m_melon = re.search(r"melonbooks\.co\.jp/detail/detail\.php\?[^#]*product_id=(\d+)", u, re.IGNORECASE)
    if m_melon:
        return "melonbooks", m_melon.group(1)
    m_tora = re.search(r"toranoana\.jp/[^?#]*/item/(\d+)", u, re.IGNORECASE)
    if m_tora:
        return "toranoana", m_tora.group(1)
    return "", ""


def sanitize_circle_entry(raw: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """清理並正規化單筆同人社團設定物件（自動剝除尾端作品數雜訊）。"""
    if not isinstance(raw, dict):
        return None
    cname = clean_circle_name(raw.get("circle_name") or raw.get("name") or "")
    if not cname:
        return None
    authors = split_author_names(raw.get("authors") or raw.get("author") or [])
    cid = str(raw.get("id") or "").strip() or f"dc_{uuid.uuid4().hex[:8]}"
    return {
        "id": cid,
        "circle_name": cname,
        "authors": authors,
        "melon_circle_id": re.sub(r"[^\d]", "", str(raw.get("melon_circle_id") or "")),
        "tora_circle_id": re.sub(r"[^\d]", "", str(raw.get("tora_circle_id") or "")),
        "pixiv_url": str(raw.get("pixiv_url") or "").strip(),
        "twitter_url": str(raw.get("twitter_url") or "").strip(),
        "site_url": str(raw.get("site_url") or "").strip(),
        "watch_signature": bool(raw.get("watch_signature", True)),
        "note": str(raw.get("note") or "").strip(),
        "last_crawled_at": str(raw.get("last_crawled_at") or "").strip(),
    }


def merge_doujin_circle_records(
    existing: Optional[List[Dict[str, Any]]],
    incoming: Optional[List[Dict[str, Any]]],
) -> Tuple[List[Dict[str, Any]], int, int]:
    """
    合併既有社團清單與新匯入（手動／擴充套件）社團資料：
    依 melon_circle_id、tora_circle_id 或正規化社團名稱自動去重並補齊作者名單與外部連結。
    回傳 (merged_list, added_count, updated_count)。
    """
    merged: List[Dict[str, Any]] = []
    by_key: Dict[str, Dict[str, Any]] = {}
    by_melon: Dict[str, Dict[str, Any]] = {}
    by_tora: Dict[str, Dict[str, Any]] = {}

    def _index(entry: Dict[str, Any]) -> None:
        k = normalize_doujin_key(entry["circle_name"])
        if k:
            by_key[k] = entry
        if entry.get("melon_circle_id"):
            by_melon[entry["melon_circle_id"]] = entry
        if entry.get("tora_circle_id"):
            by_tora[entry["tora_circle_id"]] = entry

    def _merge_into(hit: Dict[str, Any], c: Dict[str, Any]) -> bool:
        changed = False
        merged_authors = split_author_names(list(hit.get("authors") or []) + list(c.get("authors") or []))
        if merged_authors != list(hit.get("authors") or []):
            hit["authors"] = merged_authors
            changed = True
        for f in ("melon_circle_id", "tora_circle_id", "pixiv_url", "twitter_url", "site_url", "last_crawled_at"):
            if c.get(f) and not hit.get(f):
                hit[f] = c[f]
                changed = True
            elif f == "last_crawled_at" and c.get(f) and str(c.get(f)) > str(hit.get(f) or ""):
                hit[f] = c[f]
                changed = True
        if c.get("note") and not hit.get("note"):
            hit["note"] = c["note"]
            changed = True
        _index(hit)
        return changed

    for raw in (existing or []):
        c = sanitize_circle_entry(raw)
        if not c:
            continue
        k = normalize_doujin_key(c["circle_name"])
        hit = (
            (c["melon_circle_id"] and by_melon.get(c["melon_circle_id"]))
            or (c["tora_circle_id"] and by_tora.get(c["tora_circle_id"]))
            or by_key.get(k)
        )
        if hit:
            _merge_into(hit, c)
            continue
        merged.append(c)
        _index(c)

    added = 0
    updated = 0
    for raw in (incoming or []):
        c = sanitize_circle_entry(raw)
        if not c:
            continue
        k = normalize_doujin_key(c["circle_name"])
        hit = (
            (c["melon_circle_id"] and by_melon.get(c["melon_circle_id"]))
            or (c["tora_circle_id"] and by_tora.get(c["tora_circle_id"]))
            or by_key.get(k)
        )
        if hit:
            if _merge_into(hit, c):
                updated += 1
        else:
            merged.append(c)
            _index(c)
            added += 1

    merged.sort(key=lambda x: (x["circle_name"].lower(), x["id"]))
    return merged, added, updated


def merge_doujin_works_cache(
    existing_cache: Optional[Dict[str, Dict[str, Any]]],
    incoming_works: Optional[List[Dict[str, Any]]],
    max_entries: int = 5000,
) -> Tuple[Dict[str, Dict[str, Any]], int]:
    """將擴充套件在哈密瓜／虎之穴頁面收集到的同人作品快取至本機（去重並保留最新欄位）。"""
    cache: Dict[str, Dict[str, Any]] = dict(existing_cache or {})
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
    added = 0
    for w in (incoming_works or []):
        if not isinstance(w, dict):
            continue
        title = str(w.get("title") or "").strip()
        if not title:
            continue
        store = str(w.get("store") or "").strip().lower()
        pid = str(w.get("product_id") or "").strip()
        url = str(w.get("url") or "").strip()
        if not pid and url:
            st_u, pid_u = extract_product_id_from_url(url)
            if not store and st_u:
                store = st_u
            if pid_u:
                pid = pid_u
        if not store:
            store = "doujin"
        wkey = f"{store}::{pid}" if pid else f"{store}::{normalize_doujin_key(title)}"
        if wkey not in cache:
            added += 1
        prev = cache.get(wkey) or {}
        cache[wkey] = {
            "key": wkey,
            "store": store,
            "product_id": pid or prev.get("product_id", ""),
            "title": title,
            "circle_name": clean_circle_name(w.get("circle_name") or prev.get("circle_name") or ""),
            "melon_circle_id": re.sub(r"[^\d]", "", str(w.get("melon_circle_id") or prev.get("melon_circle_id") or "")),
            "tora_circle_id": re.sub(r"[^\d]", "", str(w.get("tora_circle_id") or prev.get("tora_circle_id") or "")),
            "authors": split_author_names(w.get("authors") or w.get("author") or prev.get("authors") or []),
            "price": w.get("price") if w.get("price") not in (None, "") else prev.get("price", ""),
            "release_date": str(w.get("release_date") or prev.get("release_date") or "").strip(),
            "event_name": str(w.get("event_name") or prev.get("event_name") or "").strip(),
            "genre": str(w.get("genre") or prev.get("genre") or "").strip(),
            "is_r18": bool(w.get("is_r18", prev.get("is_r18", False))),
            "url": url or prev.get("url", ""),
            "cover_url": str(w.get("cover_url") or prev.get("cover_url") or "").strip(),
            "updated_at": now_str,
        }

    if len(cache) > max_entries:
        sorted_keys = sorted(cache.keys(), key=lambda k: str(cache[k].get("updated_at") or ""), reverse=True)[:max_entries]
        cache = {k: cache[k] for k in sorted_keys}
    return cache, added


def _collect_sheet_doujin_index(sheet_state: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """從試算表快取建立同人比對索引（依商品 ID、書名鍵、社團鍵、作者鍵）。"""
    st = sheet_state or {}
    pur_rows = list(st.get("purchased") or [])
    wl_rows = list(st.get("wishlist") or []) + list(st.get("ebook_wishlist") or [])

    owned_by_pid: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    wl_by_pid: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    owned_by_title: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    wl_by_title: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    owned_by_circle: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    wl_by_circle: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    owned_by_author: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    wl_by_author: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    doujin_owned_by_author: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    doujin_wl_by_author: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    discovered_circles: Dict[str, Dict[str, Any]] = {}

    def _add(rows: List[Dict[str, Any]], is_pur: bool) -> None:
        for r in rows:
            title = str(r.get("書名") or "").strip()
            if not title:
                continue
            circle = clean_circle_name(r.get("社團") or "")
            author_raw = str(r.get("作者") or "").strip()
            authors = split_author_names(author_raw)
            url = str(r.get("連結") or "").strip()
            store = str(r.get("書店來源") or "").strip()
            is_dj = is_row_doujin_book(r)
            entry = {
                "title": title,
                "circle": circle,
                "author": author_raw,
                "authors": authors,
                "url": url,
                "store": store,
                "date": str(r.get("購買日期") or r.get("出版日") or "").strip(),
                "price": r.get("優惠價") or r.get("定價") or "",
                "status": "purchased" if is_pur else "wishlist",
                "is_doujin": is_dj,
            }
            tk = normalize_doujin_key(title)
            if tk:
                (owned_by_title if is_pur else wl_by_title)[tk].append(entry)
            st_u, pid_u = extract_product_id_from_url(url)
            if st_u and pid_u:
                (owned_by_pid if is_pur else wl_by_pid)[f"{st_u}::{pid_u}"].append(entry)
            ck = normalize_doujin_key(circle)
            if ck:
                (owned_by_circle if is_pur else wl_by_circle)[ck].append(entry)
                dc = discovered_circles.setdefault(ck, {"circle_name": circle, "authors": set()})
                for a in authors:
                    dc["authors"].add(a)
            for a in authors:
                ak = normalize_doujin_key(a)
                if ak:
                    (owned_by_author if is_pur else wl_by_author)[ak].append(entry)
                    if is_dj:
                        (doujin_owned_by_author if is_pur else doujin_wl_by_author)[ak].append(entry)

    _add(pur_rows, True)
    _add(wl_rows, False)
    return {
        "owned_by_pid": owned_by_pid,
        "wl_by_pid": wl_by_pid,
        "owned_by_title": owned_by_title,
        "wl_by_title": wl_by_title,
        "owned_by_circle": owned_by_circle,
        "wl_by_circle": wl_by_circle,
        "owned_by_author": owned_by_author,
        "wl_by_author": wl_by_author,
        "doujin_owned_by_author": doujin_owned_by_author,
        "doujin_wl_by_author": doujin_wl_by_author,
        "discovered_circles": discovered_circles,
    }


def build_doujin_catalog(
    sheet_state: Optional[Dict[str, Any]],
    circles_cfg: Optional[List[Dict[str, Any]]] = None,
    works_cache: Optional[Dict[str, Dict[str, Any]]] = None,
    doujin_settings: Optional[Dict[str, Any]] = None,
    commercial_overrides: Optional[Iterable[str]] = None,
) -> Dict[str, Any]:
    """彙整同人社團 ↔ 作者對應表、各社團已購／待購／已知作品統計與入手率。"""
    idx = _collect_sheet_doujin_index(sheet_state)
    settings = doujin_settings or {}
    works = works_cache or {}
    ov_list = list(commercial_overrides or [])

    # 將「使用者設定的社團」與「試算表 T 欄社團」合併呈現（自動濾除已明確判定為商業出版社／書系者）
    base_circles, _, _ = merge_doujin_circle_records(circles_cfg or [], [])
    base_circles = [c for c in base_circles if not is_commercial_imprint_name(c["circle_name"], ov_list)]
    known_ckeys = {normalize_doujin_key(c["circle_name"]) for c in base_circles}
    for ck, info in idx["discovered_circles"].items():
        if ck not in known_ckeys and not is_commercial_imprint_name(info["circle_name"], ov_list):
            base_circles.append({
                "id": f"sheet_{ck[:10]}",
                "circle_name": info["circle_name"],
                "authors": sorted(info["authors"]),
                "melon_circle_id": "",
                "tora_circle_id": "",
                "pixiv_url": "",
                "twitter_url": "",
                "site_url": "",
                "watch_signature": True,
                "note": "由試算表「社團」欄自動偵測",
                "last_crawled_at": "",
                "from_sheet_only": True,
            })

    # 按社團鍵彙整已知商店作品
    works_by_ck: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    works_by_melon: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    works_by_tora: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for w in works.values():
        wck = normalize_doujin_key(w.get("circle_name") or "")
        if wck:
            works_by_ck[wck].append(w)
        if w.get("melon_circle_id"):
            works_by_melon[w["melon_circle_id"]].append(w)
        if w.get("tora_circle_id"):
            works_by_tora[w["tora_circle_id"]].append(w)

    enriched_circles: List[Dict[str, Any]] = []
    author_map: Dict[str, Dict[str, Any]] = {}
    total_owned_doujin = 0
    total_wl_doujin = 0

    for c in base_circles:
        ck = normalize_doujin_key(c["circle_name"])
        owned_items: List[Dict[str, Any]] = list(idx["owned_by_circle"].get(ck) or [])
        wl_items: List[Dict[str, Any]] = list(idx["wl_by_circle"].get(ck) or [])

        # v4.4.0：自動從試算表該社團已購／待購書籍的「作者」欄與商店作品快取回補社團繪師名單（徹底解決有社團名但繪師空白問題！）
        known_works_dict: Dict[str, Dict[str, Any]] = {}
        for src_list in (
            works_by_ck.get(ck) or [],
            works_by_melon.get(c.get("melon_circle_id") or "") or [],
            works_by_tora.get(c.get("tora_circle_id") or "") or [],
        ):
            for w in src_list:
                wk_id = str(w.get("key") or w.get("url") or w.get("title") or "").strip()
                if wk_id:
                    known_works_dict[wk_id] = w

        extra_authors: List[str] = list(c.get("authors") or [])
        disc_info = idx["discovered_circles"].get(ck)
        if disc_info:
            extra_authors.extend(sorted(disc_info.get("authors") or []))
        for w_item in known_works_dict.values():
            extra_authors.extend(split_author_names(w_item.get("authors") or w_item.get("author") or []))
        merged_authors = split_author_names(extra_authors)
        if merged_authors:
            c = {**c, "authors": merged_authors}

        # v4.4.1：僅連帶統計「同人／社團書籍」之同繪師作品，嚴格排除一般台灣商業輕小說／漫畫（不膨脹同人已購與同人待購數）
        seen_owned_t = {normalize_doujin_key(x["title"]) for x in owned_items}
        seen_wl_t = {normalize_doujin_key(x["title"]) for x in wl_items}
        author_linked_owned = 0
        for a in (c.get("authors") or []):
            ak = normalize_doujin_key(a)
            if not ak:
                continue
            for item in (idx["doujin_owned_by_author"].get(ak) or []):
                tk = normalize_doujin_key(item["title"])
                if tk not in seen_owned_t:
                    seen_owned_t.add(tk)
                    owned_items.append(item)
                    author_linked_owned += 1
            for item in (idx["doujin_wl_by_author"].get(ak) or []):
                tk = normalize_doujin_key(item["title"])
                if tk not in seen_wl_t:
                    seen_wl_t.add(tk)
                    wl_items.append(item)

        known_cnt = len(known_works_dict)
        owned_cnt = len(owned_items)
        wl_cnt = len(wl_items)
        total_owned_doujin += owned_cnt
        total_wl_doujin += wl_cnt
        denom = max(known_cnt, owned_cnt + wl_cnt)
        completion_pct = round(owned_cnt * 100.0 / denom, 1) if denom > 0 else 0.0

        rec = {
            **c,
            "owned_count": owned_cnt,
            "wishlist_count": wl_cnt,
            "known_works_count": known_cnt,
            "completion_pct": completion_pct,
            "has_any_owned": owned_cnt > 0,
            "owned_titles": [x["title"] for x in owned_items[:20]],
            "wishlist_titles": [x["title"] for x in wl_items[:12]],
            "author_linked_owned": author_linked_owned,
        }
        enriched_circles.append(rec)

        for a in (c.get("authors") or []):
            ak = normalize_doujin_key(a)
            if not ak:
                continue
            am = author_map.setdefault(ak, {"author": a, "circles": [], "owned_count": 0})
            if c["circle_name"] not in am["circles"]:
                am["circles"].append(c["circle_name"])
            am["owned_count"] = max(am["owned_count"], len(idx["owned_by_author"].get(ak) or []), owned_cnt)

    enriched_circles.sort(key=lambda x: (-x["owned_count"], -x["wishlist_count"], x["circle_name"].lower()))
    authors_list = sorted(author_map.values(), key=lambda x: (-x["owned_count"], x["author"].lower()))

    return {
        "circles": enriched_circles,
        "authors": authors_list,
        "summary": {
            "total_circles": len(enriched_circles),
            "total_authors": len(authors_list),
            "total_owned_doujin": total_owned_doujin,
            "total_wishlist_doujin": total_wl_doujin,
            "total_known_works": len(works),
            "notify_any_owned_circle_author": bool(settings.get("notify_any_owned_circle_author", True)),
            "bg_crawl_enabled": bool(settings.get("bg_crawl_enabled", False)),
            "bg_crawl_interval_sec": int(settings.get("bg_crawl_interval_sec") or 90),
            "bg_crawl_idle_sec": int(settings.get("bg_crawl_idle_sec") or 300),
        },
    }


def match_doujin_item(
    query: Dict[str, Any],
    sheet_state: Optional[Dict[str, Any]],
    circles_cfg: Optional[List[Dict[str, Any]]] = None,
    doujin_settings: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    供 Chrome/Edge 本機擴充套件在 Melonbooks／Toranoana 商品頁或社團頁即時比對本機書庫：
    1. 本書是否已購買／在待購清單
    2. 該社團或作者是否已收集過「任一本作品」（簽名本收集提示功能！）
    """
    idx = _collect_sheet_doujin_index(sheet_state)
    settings = doujin_settings or {}
    notify_any = bool(settings.get("notify_any_owned_circle_author", True))

    title = str(query.get("title") or "").strip()
    store = str(query.get("store") or "").strip().lower()
    pid = str(query.get("product_id") or "").strip()
    url = str(query.get("url") or "").strip()
    if not pid and url:
        st_u, pid_u = extract_product_id_from_url(url)
        if not store and st_u:
            store = st_u
        if pid_u:
            pid = pid_u

    circle_name = str(query.get("circle_name") or "").strip()
    melon_cid = re.sub(r"[^\d]", "", str(query.get("melon_circle_id") or ""))
    tora_cid = re.sub(r"[^\d]", "", str(query.get("tora_circle_id") or ""))
    authors = split_author_names(query.get("authors") or query.get("author") or [])

    # 透過社團↔作者對應表擴展關聯社團名與筆名（例如虎之穴寫筆名、哈密瓜寫社團名也能互認！）
    linked_circle_keys: Set[str] = set()
    linked_author_keys: Set[str] = set()
    ck_in = normalize_doujin_key(circle_name)
    if ck_in:
        linked_circle_keys.add(ck_in)
    for a in authors:
        ak = normalize_doujin_key(a)
        if ak:
            linked_author_keys.add(ak)

    matched_circle_cfg = None
    for raw_c in (circles_cfg or []):
        c = sanitize_circle_entry(raw_c)
        if not c:
            continue
        c_ck = normalize_doujin_key(c["circle_name"])
        c_aks = {normalize_doujin_key(a) for a in c["authors"] if normalize_doujin_key(a)}
        hit = (
            (melon_cid and c["melon_circle_id"] == melon_cid)
            or (tora_cid and c["tora_circle_id"] == tora_cid)
            or (ck_in and c_ck == ck_in)
            or bool(linked_author_keys & c_aks)
        )
        if hit:
            matched_circle_cfg = c
            if c_ck:
                linked_circle_keys.add(c_ck)
            linked_author_keys |= c_aks

    # 1. 本書精準比對（先商品 ID，再正規化書名）
    exact_owned: List[Dict[str, Any]] = []
    exact_wl: List[Dict[str, Any]] = []
    if store and pid:
        pk = f"{store}::{pid}"
        exact_owned.extend(idx["owned_by_pid"].get(pk) or [])
        exact_wl.extend(idx["wl_by_pid"].get(pk) or [])
    tk = normalize_doujin_key(title)
    if tk and not exact_owned:
        exact_owned.extend(idx["owned_by_title"].get(tk) or [])
    if tk and not exact_wl:
        exact_wl.extend(idx["wl_by_title"].get(tk) or [])

    book_status = "purchased" if exact_owned else ("wishlist" if exact_wl else "none")

    # 2. 該社團／作者是否買過「任一本」作品（簽名本收集提示）
    owned_by_creator_map: Dict[str, Dict[str, Any]] = {}
    for ck in linked_circle_keys:
        for it in (idx["owned_by_circle"].get(ck) or []):
            owned_by_creator_map[normalize_doujin_key(it["title"])] = it
    for ak in linked_author_keys:
        for it in (idx["owned_by_author"].get(ak) or []):
            owned_by_creator_map[normalize_doujin_key(it["title"])] = it

    creator_owned_list = list(owned_by_creator_map.values())
    creator_owned_count = len(creator_owned_list)
    any_owned_alert = bool(notify_any and creator_owned_count > 0)
    if matched_circle_cfg and not matched_circle_cfg.get("watch_signature", True):
        any_owned_alert = False

    reason = ""
    if any_owned_alert:
        label = circle_name or (authors[0] if authors else (matched_circle_cfg["circle_name"] if matched_circle_cfg else "此社團／作者"))
        reason = f"✍️ 已收藏「{label}」作品共 {creator_owned_count} 本（例：《{creator_owned_list[0]['title'][:26]}》）"

    return {
        "ok": True,
        "status": book_status,
        "exact_owned": exact_owned[:5],
        "exact_wishlist": exact_wl[:5],
        "creator_owned_count": creator_owned_count,
        "any_owned_alert": any_owned_alert,
        "any_owned_reason": reason,
        "sample_owned_titles": [x["title"] for x in creator_owned_list[:8]],
        "matched_circle": matched_circle_cfg,
    }


def detect_circle_new_releases(
    existing_cache: Optional[Dict[str, Dict[str, Any]]],
    incoming_works: Optional[List[Dict[str, Any]]],
    sheet_state: Optional[Dict[str, Any]],
    circles_cfg: Optional[List[Dict[str, Any]]] = None,
    baseline_circles: Optional[List[str]] = None,
) -> Tuple[List[Dict[str, Any]], List[str]]:
    """
    v4.2.0：偵測已收／已登錄社團在哈密瓜或虎之穴的「全新上架同人新刊」：
    - 防初次轟炸基準線（baseline_circles）：某社團第 1 次被掃描到的舊作品僅建檔為基準線，不觸發新刊提醒；
      第 2 次以後若該社團冒出先前未見過、且不在已購／待購清單的全新 product_id，即標記為新刊通知！
    回傳 (new_alerts, updated_baseline_circles)。
    """
    cache = existing_cache or {}
    idx = _collect_sheet_doujin_index(sheet_state)
    baseline_set: Set[str] = {str(x).strip() for x in (baseline_circles or []) if str(x).strip()}

    # 既存快取中已見過任何作品的社團自動視為已建基準線
    for w in cache.values():
        if not isinstance(w, dict):
            continue
        for ck in _circle_identity_keys(w):
            baseline_set.add(ck)

    # 收集使用者「已收或已登錄」的社團鍵集合
    watched_keys: Set[str] = set()
    for c in (circles_cfg or []):
        for ck in _circle_identity_keys(c):
            watched_keys.add(ck)
    for ck in idx["owned_by_circle"].keys():
        watched_keys.add(f"name::{ck}")

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
    new_alerts: List[Dict[str, Any]] = []
    touched_circle_keys: Set[str] = set()
    seen_new_keys: Set[str] = set()

    for w in (incoming_works or []):
        if not isinstance(w, dict):
            continue
        title = str(w.get("title") or "").strip()
        if not title:
            continue
        store = str(w.get("store") or "").strip().lower()
        pid = str(w.get("product_id") or "").strip()
        url = str(w.get("url") or "").strip()
        if not pid and url:
            st_u, pid_u = extract_product_id_from_url(url)
            if not store and st_u:
                store = st_u
            if pid_u:
                pid = pid_u
        if not store:
            store = "doujin"
        wkey = f"{store}::{pid}" if pid else f"{store}::{normalize_doujin_key(title)}"
        c_keys = _circle_identity_keys(w)
        touched_circle_keys |= c_keys
        if wkey in cache or wkey in seen_new_keys:
            continue

        # 僅針對「已建立基準線」且「屬於已收藏或已登錄社團」發送新刊提醒
        has_baseline = any(ck in baseline_set for ck in c_keys)
        is_watched = any(ck in watched_keys for ck in c_keys)
        if not (has_baseline and is_watched):
            continue

        # 已購買或已在待購清單則不重複提醒
        tk = normalize_doujin_key(title)
        if (pid and (f"{store}::{pid}" in idx["owned_by_pid"] or f"{store}::{pid}" in idx["wl_by_pid"])):
            continue
        if tk and (tk in idx["owned_by_title"] or tk in idx["wl_by_title"]):
            continue

        seen_new_keys.add(wkey)
        new_alerts.append({
            "key": wkey,
            "store": store,
            "product_id": pid,
            "title": title,
            "circle_name": str(w.get("circle_name") or "").strip(),
            "authors": split_author_names(w.get("authors") or w.get("author") or []),
            "price": w.get("price") if w.get("price") not in (None, "") else "",
            "release_date": str(w.get("release_date") or "").strip(),
            "is_r18": bool(w.get("is_r18", False)),
            "url": url,
            "cover_url": str(w.get("cover_url") or "").strip(),
            "detected_at": now_str,
        })

    baseline_set |= touched_circle_keys
    return new_alerts, sorted(baseline_set)


def _circle_identity_keys(obj: Dict[str, Any]) -> Set[str]:
    out: Set[str] = set()
    mc = re.sub(r"[^\d]", "", str(obj.get("melon_circle_id") or ""))
    tc = re.sub(r"[^\d]", "", str(obj.get("tora_circle_id") or ""))
    cn = normalize_doujin_key(obj.get("circle_name") or obj.get("name") or "")
    if mc:
        out.add(f"melon::{mc}")
    if tc:
        out.add(f"tora::{tc}")
    if cn:
        out.add(f"name::{cn}")
    return out


def filter_active_doujin_new_releases(
    stored_alerts: Optional[List[Dict[str, Any]]],
    sheet_state: Optional[Dict[str, Any]],
    dismissed_keys: Optional[List[str]] = None,
) -> List[Dict[str, Any]]:
    """過濾掉已標記已看、或已經入手／加入待購的社團新刊提醒。"""
    idx = _collect_sheet_doujin_index(sheet_state)
    dismissed = {str(x).strip() for x in (dismissed_keys or []) if str(x).strip()}
    out: List[Dict[str, Any]] = []
    seen: Set[str] = set()
    for a in (stored_alerts or []):
        if not isinstance(a, dict):
            continue
        k = str(a.get("key") or "").strip()
        if not k or k in dismissed or k in seen:
            continue
        store = str(a.get("store") or "").lower()
        pid = str(a.get("product_id") or "").strip()
        tk = normalize_doujin_key(a.get("title") or "")
        if pid and (f"{store}::{pid}" in idx["owned_by_pid"] or f"{store}::{pid}" in idx["wl_by_pid"]):
            continue
        if tk and (tk in idx["owned_by_title"] or tk in idx["wl_by_title"]):
            continue
        seen.add(k)
        out.append(a)
    out.sort(key=lambda x: str(x.get("detected_at") or ""), reverse=True)
    return out[:60]
