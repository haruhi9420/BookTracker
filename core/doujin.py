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
from datetime import date, datetime, timedelta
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
    "角色原案", "角色設計", "角色设计", "人物原案", "人物設定", "人物设定", "人設", "人设",
    "角色原案協力", "漫畫構成", "原作插畫", "原作插画",
    "作者", "著者", "原著", "漫畫家", "漫画家", "繪師", "绘师", "插圖", "插图", "畫家", "画家",
    "ネーム構成", "ネーム", "構成", "監修", "監製", "總監修", "原案", "著", "絵", "繪", "文", "圖", "图", "編", "編著", "協力", "协力",
    "插畫", "插画", "繪者", "绘者", "譯者", "译者", "翻譯", "翻译", "譯", "訳",
    "編劇", "编剧", "腳本", "脚本", "劇本", "剧本", "責任編集", "編集", "編集部", "編輯部",
    "アンソロジー", "他", "ほか", "など", "その他",
    "不詳", "未知", "無", "未標示", "待補", "合著", "多人",
    "author", "illustrator", "manga", "story", "art", "unknown", "na", "none", "null", "various",
}

_AUTHOR_ROLE_PREFIX_RE = re.compile(
    r"^(?:キャラクター原案|キャラ原案|キャラクターデザイン|キャラデザイン|角色原案協力|角色原案|角色設計|角色设计|"
    r"人物原案|人物設定|人物设定|漫畫構成|原作插畫|原作插画|ネーム構成|責任編集|イラストレーター|"
    r"原作|原著|作者|著者|人設|人设|作画|作畫|漫画|漫畫|イラスト|ネーム|構成|監修|監製|總監修|原案|"
    r"插畫|插画|插圖|插图|繪者|绘者|繪師|绘师|畫家|画家|譯者|译者|翻譯|翻译|"
    r"編劇|编剧|腳本|脚本|劇本|剧本|編集|協力|协力|編著|著|絵|繪|文|圖|图)\s*[:：／/・\s]+\s*",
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
        "notify_new_releases": bool(raw.get("notify_new_releases", False)),
        "authors_locked": bool(raw.get("authors_locked", False)),
        "note": str(raw.get("note") or "").strip(),
        "last_crawled_at": str(raw.get("last_crawled_at") or "").strip(),
    }


def merge_doujin_circle_records(
    existing: Optional[List[Dict[str, Any]]],
    incoming: Optional[List[Dict[str, Any]]],
    *,
    prefer_incoming_flags: bool = False,
    replace_fields: bool = False,
) -> Tuple[List[Dict[str, Any]], int, int]:
    """
    合併既有社團清單與新匯入（手動／擴充套件）社團資料：
    - 一般自動匯入（replace_fields=False）：依 ID／社團名去重並補齊空白欄位；若該社團已手動鎖定作者（authors_locked=True），絕不把被刪掉的作者加回！
    - 使用者手動編輯（replace_fields=True）：以編輯後的作者名單、ID、網址與備註完整覆寫，並標記 authors_locked=True 防止快取或爬蟲回填復活已刪除作者。
    回傳 (merged_list, added_count, updated_count)。
    """
    merged: List[Dict[str, Any]] = []
    by_id: Dict[str, Dict[str, Any]] = {}
    by_key: Dict[str, Dict[str, Any]] = {}
    by_melon: Dict[str, Dict[str, Any]] = {}
    by_tora: Dict[str, Dict[str, Any]] = {}

    def _index(entry: Dict[str, Any]) -> None:
        if entry.get("id"):
            by_id[entry["id"]] = entry
        k = normalize_doujin_key(entry["circle_name"])
        if k:
            by_key[k] = entry
        if entry.get("melon_circle_id"):
            by_melon[entry["melon_circle_id"]] = entry
        if entry.get("tora_circle_id"):
            by_tora[entry["tora_circle_id"]] = entry

    def _merge_into(hit: Dict[str, Any], c: Dict[str, Any], *, is_replace: bool = False) -> bool:
        changed = False
        if is_replace:
            if c["circle_name"] != hit.get("circle_name"):
                hit["circle_name"] = c["circle_name"]
                changed = True
            new_authors = split_author_names(list(c.get("authors") or []))
            if new_authors != list(hit.get("authors") or []):
                hit["authors"] = new_authors
                changed = True
            if not hit.get("authors_locked"):
                hit["authors_locked"] = True
                changed = True
            for f in ("melon_circle_id", "tora_circle_id", "pixiv_url", "twitter_url", "site_url", "note"):
                if str(c.get(f) or "") != str(hit.get(f) or ""):
                    hit[f] = c.get(f) or ""
                    changed = True
            if c.get("last_crawled_at") and str(c.get("last_crawled_at")) > str(hit.get("last_crawled_at") or ""):
                hit["last_crawled_at"] = c["last_crawled_at"]
                changed = True
        else:
            if not hit.get("authors_locked"):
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
        if prefer_incoming_flags:
            if bool(hit.get("notify_new_releases", False)) != bool(c.get("notify_new_releases", False)):
                hit["notify_new_releases"] = bool(c.get("notify_new_releases", False))
                changed = True
            if bool(hit.get("watch_signature", True)) != bool(c.get("watch_signature", True)):
                hit["watch_signature"] = bool(c.get("watch_signature", True))
                changed = True
        _index(hit)
        return changed

    for raw in (existing or []):
        c = sanitize_circle_entry(raw)
        if not c:
            continue
        k = normalize_doujin_key(c["circle_name"])
        hit = (
            by_id.get(c["id"])
            or (c["melon_circle_id"] and by_melon.get(c["melon_circle_id"]))
            or (c["tora_circle_id"] and by_tora.get(c["tora_circle_id"]))
            or by_key.get(k)
        )
        if hit:
            _merge_into(hit, c, is_replace=False)
            continue
        merged.append(c)
        _index(c)

    added = 0
    updated = 0
    for raw in (incoming or []):
        c = sanitize_circle_entry(raw)
        if not c:
            continue
        if replace_fields:
            c["authors_locked"] = True
        k = normalize_doujin_key(c["circle_name"])
        raw_id = str(raw.get("id") or "").strip() if isinstance(raw, dict) else ""
        hit = (
            (raw_id and by_id.get(raw_id))
            or (c["melon_circle_id"] and by_melon.get(c["melon_circle_id"]))
            or (c["tora_circle_id"] and by_tora.get(c["tora_circle_id"]))
            or by_key.get(k)
        )
        if hit:
            if _merge_into(hit, c, is_replace=replace_fields):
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
    commercial_owned_by_creator: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    discovered_circles: Dict[str, Dict[str, Any]] = {}

    def _add(rows: List[Dict[str, Any]], is_pur: bool) -> None:
        for r in rows:
            title = str(r.get("書名") or "").strip()
            if not title:
                continue
            circle = clean_circle_name(r.get("社團") or "")
            author_raw = str(r.get("作者") or "").strip()
            illustrator_raw = str(r.get("繪師") or r.get("illustrator") or "").strip()
            creators = split_author_names(
                ([illustrator_raw] if illustrator_raw else []) + ([author_raw] if author_raw else [])
            )
            url = str(r.get("連結") or "").strip()
            store = str(r.get("書店來源") or "").strip()
            is_dj = is_row_doujin_book(r)
            is_signed = (str(r.get("簽名書") or "").strip() == "是") or any(
                k in title for k in ("サイン", "簽名", "直筆")
            )
            entry = {
                "record_id": str(r.get("系統ID") or "").strip(),
                "title": title,
                "circle": circle,
                "author": author_raw,
                "illustrator": illustrator_raw,
                "authors": creators,
                "url": url,
                "store": store,
                "date": str(r.get("購買日期") or r.get("出版日") or "").strip(),
                "price": r.get("優惠價") or r.get("定價") or "",
                "status": "purchased" if is_pur else "wishlist",
                "is_doujin": is_dj,
                "signed_book": is_signed,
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
                for a in creators:
                    dc["authors"].add(a)
            for a in creators:
                ak = normalize_doujin_key(a)
                if ak:
                    (owned_by_author if is_pur else wl_by_author)[ak].append(entry)
                    if is_dj:
                        (doujin_owned_by_author if is_pur else doujin_wl_by_author)[ak].append(entry)
                    elif is_pur:
                        commercial_owned_by_creator[ak].append(entry)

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
        "commercial_owned_by_creator": commercial_owned_by_creator,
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
                "notify_new_releases": False,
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

        # 若使用者已手動編輯並鎖定此社團作者名單（authors_locked=True），嚴格尊重手動名單絕不從快取或試算表復活已刪除作者！
        if not c.get("authors_locked"):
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

        comm_owned_set: Set[str] = set()
        for a in (c.get("authors") or []):
            ak = normalize_doujin_key(a)
            if not ak:
                continue
            for item in (idx.get("commercial_owned_by_creator", {}).get(ak) or []):
                tk = normalize_doujin_key(item.get("title") or "")
                if tk:
                    comm_owned_set.add(tk)

        rec = {
            **c,
            "notify_new_releases": bool(c.get("notify_new_releases", False)),
            "owned_count": owned_cnt,
            "wishlist_count": wl_cnt,
            "known_works_count": known_cnt,
            "commercial_owned_count": len(comm_owned_set),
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

    enriched_circles.sort(key=lambda x: (-int(bool(x.get("notify_new_releases"))), -x["owned_count"], -x["wishlist_count"], x["circle_name"].lower()))
    authors_list = sorted(author_map.values(), key=lambda x: (-x["owned_count"], x["author"].lower()))

    return {
        "circles": enriched_circles,
        "authors": authors_list,
        "summary": {
            "total_circles": len(enriched_circles),
            "notify_enabled_circles": sum(1 for x in enriched_circles if x.get("notify_new_releases")),
            "total_authors": len(authors_list),
            "total_owned_doujin": total_owned_doujin,
            "total_wishlist_doujin": total_wl_doujin,
            "total_known_works": len(works),
            "notify_any_owned_circle_author": bool(settings.get("notify_any_owned_circle_author", True)),
            "new_release_window_days": int(settings.get("new_release_window_days") or 60),
            "new_release_include_upcoming": bool(settings.get("new_release_include_upcoming", True)),
            "bg_crawl_interval_days": int(settings.get("bg_crawl_interval_days") or 1),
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
    *,
    precomputed_index: Optional[Dict[str, Any]] = None,
    precomputed_collection_index: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    供 Chrome/Edge 本機擴充套件在 Melonbooks／Toranoana 商品頁或社團頁即時比對本機書庫：
    1. 本書是否已購買／在待購清單
    2. 該社團或作者是否已收集過「任一本作品」（簽名本收集提示功能！）
    """
    idx = precomputed_index if precomputed_index is not None else _collect_sheet_doujin_index(sheet_state)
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

    # 2. 明確區分「🎨 本頁繪師已買（含簽名書／簽名館）」vs「🏢 社團已買」（v5.0.2 支援 MemoryIndex O(1) ＋ 繪師外部 ID 比對！）
    page_author_keys: Set[str] = {normalize_doujin_key(a) for a in authors if normalize_doujin_key(a)}
    artist_alias_keys: Set[str] = set(page_author_keys)
    raw_ext_ids = query.get("author_external_ids") if isinstance(query.get("author_external_ids"), list) else []
    artist_sig_vault_count = 0
    artist_sig_vault_titles: List[str] = []
    artist_sig_linked_rids: Set[str] = set()
    try:
        from core.db.repositories.collection_repo import CollectionRepository, normalize_person_key
        col_idx = precomputed_collection_index if isinstance(precomputed_collection_index, dict) else CollectionRepository().build_fast_match_index()
        by_name_k = col_idx.get("by_name_k") or {}
        by_ext_id = col_idx.get("by_ext_id") or {}
        person_keys_map = col_idx.get("person_keys") or {}
        sig_by_pid = col_idx.get("sig_by_pid") or {}
        sig_by_name_k = col_idx.get("sig_by_name_k") or {}

        matched_pids: Set[str] = set()
        # 優先透過獨立表 person_external_ids 精準命中（不受列表頁繪師名截斷影響！）
        for ex in raw_ext_ids:
            if not isinstance(ex, dict):
                continue
            plat = str(ex.get("platform") or "").strip().lower()
            eid = str(ex.get("external_id") or "").strip()
            if plat and eid:
                pid_hit = by_ext_id.get(f"{plat}::{eid}")
                if pid_hit:
                    matched_pids.add(pid_hit)
        # 再以本頁繪師名稱匹配創作人主檔與別名
        pk_set: Set[str] = set()
        for a in authors:
            pk = normalize_person_key(a)
            if pk:
                pk_set.add(pk)
                matched_pids |= set(by_name_k.get(pk) or set())

        # 展開命中的創作人全部別名鍵
        for pid_h in matched_pids:
            for pk_x in (person_keys_map.get(pid_h) or set()):
                pk_set.add(pk_x)
                artist_alias_keys.add(pk_x)

        seen_sig_ids: Set[str] = set()
        for pid_h in matched_pids:
            for se in (sig_by_pid.get(pid_h) or []):
                sid = se.get("signature_id") or ""
                if sid and sid in seen_sig_ids:
                    continue
                if sid:
                    seen_sig_ids.add(sid)
                lrid = str(se.get("linked_record_id") or "").strip()
                if lrid:
                    artist_sig_linked_rids.add(lrid)
                artist_sig_vault_count += 1
                if se.get("item_title"):
                    artist_sig_vault_titles.append(str(se["item_title"]))
        for pk_x in pk_set:
            for se in (sig_by_name_k.get(pk_x) or []):
                sid = se.get("signature_id") or ""
                if sid and sid in seen_sig_ids:
                    continue
                if sid:
                    seen_sig_ids.add(sid)
                lrid = str(se.get("linked_record_id") or "").strip()
                if lrid:
                    artist_sig_linked_rids.add(lrid)
                artist_sig_vault_count += 1
                if se.get("item_title"):
                    artist_sig_vault_titles.append(str(se["item_title"]))
    except Exception:
        pass

    # 社團比對鍵：只涵蓋本頁社團（以及透過社團 ID/社團名對應到的社團設定），不混入不相關社團
    exact_circle_keys: Set[str] = set()
    if ck_in:
        exact_circle_keys.add(ck_in)
    if matched_circle_cfg:
        mc_ck = normalize_doujin_key(matched_circle_cfg.get("circle_name") or "")
        if mc_ck and (
            (ck_in and mc_ck == ck_in)
            or (melon_cid and matched_circle_cfg.get("melon_circle_id") == melon_cid)
            or (tora_cid and matched_circle_cfg.get("tora_circle_id") == tora_cid)
        ):
            exact_circle_keys.add(mc_ck)

    circle_owned_map: Dict[str, Dict[str, Any]] = {}
    for ck in exact_circle_keys:
        for it in (idx["owned_by_circle"].get(ck) or []):
            circle_owned_map[normalize_doujin_key(it["title"])] = it

    artist_owned_map: Dict[str, Dict[str, Any]] = {}
    for ak in artist_alias_keys:
        for it in (idx["owned_by_author"].get(ak) or []):
            artist_owned_map[normalize_doujin_key(it["title"])] = it

    # 向下相容總計（併集）
    owned_by_creator_map: Dict[str, Dict[str, Any]] = {}
    for k, v in circle_owned_map.items():
        owned_by_creator_map[k] = v
    for k, v in artist_owned_map.items():
        owned_by_creator_map[k] = v

    circle_owned_list = list(circle_owned_map.values())
    artist_owned_list = list(artist_owned_map.values())
    creator_owned_list = list(owned_by_creator_map.values())

    circle_owned_count = len(circle_owned_list)
    circle_signed_count = sum(1 for x in circle_owned_list if x.get("signed_book"))

    artist_owned_count = len(artist_owned_list)
    # 簽名數計算：書單中未重複計入簽名館的簽名書 ＋ 簽名館紀錄
    artist_signed_books_extra = sum(
        1
        for x in artist_owned_list
        if x.get("signed_book") and (not x.get("record_id") or x.get("record_id") not in artist_sig_linked_rids)
    )
    artist_signed_count = artist_signed_books_extra + artist_sig_vault_count

    creator_owned_count = len(creator_owned_list)
    has_artist_hit = (artist_owned_count > 0) or (artist_sig_vault_count > 0)
    has_circle_hit = circle_owned_count > 0
    if has_artist_hit and has_circle_hit:
        match_scope = "both"
    elif has_artist_hit:
        match_scope = "artist_only"
    elif has_circle_hit:
        match_scope = "circle_only"
    else:
        match_scope = "none"

    any_owned_alert = bool(notify_any and match_scope != "none")
    if matched_circle_cfg and not matched_circle_cfg.get("watch_signature", True):
        any_owned_alert = False

    a_lbl = " / ".join(authors[:2]) if authors else "本頁繪師"
    c_lbl = circle_name or (matched_circle_cfg["circle_name"] if matched_circle_cfg else "此社團")
    reason = ""
    if any_owned_alert:
        if match_scope == "both":
            sig_a = f"（含簽名 {artist_signed_count} 件）" if artist_signed_count > 0 else ""
            sig_c = f"（簽名 {circle_signed_count} 本）" if circle_signed_count > 0 else ""
            reason = f"⚠️ 繪師「{a_lbl}」已收 {artist_owned_count} 本{sig_a} ＋ 🏢 社團「{c_lbl}」已收 {circle_owned_count} 本{sig_c}"
        elif match_scope == "artist_only":
            sig_a = f"（含簽名 {artist_signed_count} 件）" if artist_signed_count > 0 else ""
            reason = f"🎨 繪師「{a_lbl}」本人已收 {artist_owned_count} 本{sig_a}｜本社團尚未買過（小心重複買同繪師簽名）"
        else:
            sig_c = f"（含簽名 {circle_signed_count} 本）" if circle_signed_count > 0 else ""
            if authors:
                reason = f"🏢 僅社團「{c_lbl}」已收 {circle_owned_count} 本{sig_c}｜本頁繪師「{a_lbl}」尚未收過"
            else:
                reason = f"🏢 社團「{c_lbl}」已收 {circle_owned_count} 本{sig_c}"

    return {
        "ok": True,
        "status": book_status,
        "exact_owned": exact_owned[:5],
        "exact_wishlist": exact_wl[:5],
        "creator_owned_count": creator_owned_count,
        "any_owned_alert": any_owned_alert,
        "any_owned_reason": reason,
        "match_scope": match_scope,
        "artist_owned_count": artist_owned_count,
        "artist_signed_count": artist_signed_count,
        "artist_matched_names": list(authors[:4]),
        "artist_sample_titles": ([x["title"] for x in artist_owned_list[:6]] + [t for t in artist_sig_vault_titles if t][:4])[:8],
        "circle_owned_count": circle_owned_count,
        "circle_signed_count": circle_signed_count,
        "circle_sample_titles": [x["title"] for x in circle_owned_list[:6]],
        "sample_owned_titles": [x["title"] for x in creator_owned_list[:8]],
        "matched_circle": matched_circle_cfg,
        "commercial_owned_count": len(
            {
                normalize_doujin_key(x["title"])
                for a in authors
                for x in idx.get("commercial_owned_by_creator", {}).get(normalize_doujin_key(a), [])
                if x.get("title")
            }
            | {
                normalize_doujin_key(x["title"])
                for a in (matched_circle_cfg.get("authors") or [] if matched_circle_cfg else [])
                for x in idx.get("commercial_owned_by_creator", {}).get(normalize_doujin_key(a), [])
                if x.get("title")
            }
        ),
        "sample_commercial_titles": list(
            dict.fromkeys(
                [
                    x["title"]
                    for a in (
                        list(authors)
                        + list((matched_circle_cfg.get("authors") or []) if matched_circle_cfg else [])
                    )
                    for x in idx.get("commercial_owned_by_creator", {}).get(normalize_doujin_key(a), [])
                    if x.get("title")
                ]
            )
        )[:6],
    }


def parse_doujin_release_date(raw: Any) -> Optional[date]:
    """解析哈密瓜／虎之穴作品發售日（支援 YYYY-MM-DD、YYYY/MM/DD、YYYY年MM月DD日）。"""
    s = unicodedata.normalize("NFKC", str(raw or "")).strip()
    if not s:
        return None
    m = re.search(r"(20\d{2})\s*[-/年.]\s*(\d{1,2})\s*[-/月.]\s*(\d{1,2})", s)
    if not m:
        return None
    try:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except Exception:
        return None


def detect_circle_new_releases(
    existing_cache: Optional[Dict[str, Dict[str, Any]]],
    incoming_works: Optional[List[Dict[str, Any]]],
    sheet_state: Optional[Dict[str, Any]],
    circles_cfg: Optional[List[Dict[str, Any]]] = None,
    baseline_circles: Optional[List[str]] = None,
    *,
    source: str = "scheduled_crawl",
    window_days: int = 60,
    include_upcoming: bool = True,
    today_override: Optional[date] = None,
) -> Tuple[List[Dict[str, Any]], List[str]]:
    """
    v4.13.0：白名單＋發售日期間＋來源隔離的同人社團新刊精準偵測：
    1. 來源隔離：僅 `source` 為 `"scheduled_crawl"` 或 `"new_release_check"` 時觸發通知；
       手動瀏覽商店頁（`manual_browse`）、補封面（`cover_backfill`）或訂單匯入僅更新作品目錄快取，絕不誤報新刊。
    2. 白名單制：僅針對明確開啟 `notify_new_releases=True` 的社團偵測新刊（未開啟者絕不通知）。
    3. 發售日期間把關：若作品具發售日且早於 `today - window_days` 天（舊刊），絕不通知；
       若 `include_upcoming=False` 則略過尚未發售之未來預約品。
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

    # v4.13.0 嚴格白名單：僅蒐集「明確開啟 notify_new_releases=True」的社團鍵
    watched_keys: Set[str] = set()
    for c in (circles_cfg or []):
        if not isinstance(c, dict) or not bool(c.get("notify_new_releases", False)):
            continue
        for ck in _circle_identity_keys(c):
            watched_keys.add(ck)

    src_norm = str(source or "scheduled_crawl").strip().lower()
    allow_alert = src_norm in ("scheduled_crawl", "new_release_check")
    try:
        win_days = max(1, min(int(window_days), 3650))
    except Exception:
        win_days = 60
    today_d = today_override or date.today()
    cutoff_d = today_d - timedelta(days=win_days)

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
        if not allow_alert or wkey in cache or wkey in seen_new_keys:
            continue

        # 僅針對「已開啟新刊通知白名單」之社團發送提醒
        is_watched = any(ck in watched_keys for ck in c_keys)
        if not is_watched:
            continue

        # 依發售日期間把關：若具發售日則須落於 [cutoff_d, today] 或（啟用預約時）未來日期
        rel_raw = str(w.get("release_date") or "").strip()
        rel_date = parse_doujin_release_date(rel_raw)
        has_baseline = any(ck in baseline_set for ck in c_keys)
        if rel_date is not None:
            if rel_date < cutoff_d:
                continue
            if not include_upcoming and rel_date > today_d:
                continue
        else:
            # 無發售日時，必須該社團已建立基準線才認定為新上架，避免初次掃描把無日期舊書全報成新刊
            if not has_baseline:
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
            "release_date": rel_date.isoformat() if rel_date else rel_raw,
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


# ==================== v4.13.0 作者／繪師分離・同人小說辨識・創作者↔社團雙向關聯引擎 ====================

_DOUJIN_NOVEL_RE = re.compile(
    r"(?:同人小說|同人小説|小説本|小說本|ノベル|短編集|SS本|SS集|文字本|長編小説|短編小説|二次創作小説|\bnovel\b)",
    re.IGNORECASE,
)

_ILLUST_ROLE_LABELED_RE = re.compile(
    r"(?:繪者|绘者|繪師|绘师|插畫|插画|作畫|作画|漫畫|漫画|繪|絵|イラストレーター|イラスト|キャラクター原案|キャラ原案)\s*[:：]\s*([^/／、,，\n;；]+)",
    re.IGNORECASE,
)
_AUTHOR_ROLE_LABELED_RE = re.compile(
    r"(?:作者|原作|作家|原著|著|文|腳本|脚本|構成|故事|ストーリー)\s*[:：]\s*([^/／、,，\n;；]+)",
    re.IGNORECASE,
)
_TRAILING_ILLUST_MARKER_RE = re.compile(
    r"^(.+?)\s*(?:[(（\[]\s*(?:繪者|绘者|繪師|插畫|插画|作畫|作画|漫畫|漫画|繪|絵|イラスト)\s*[)）\]]|(?:繪者|绘者|插畫|插画|作畫|作画|繪|絵))\s*$",
    re.IGNORECASE,
)
_TRAILING_AUTHOR_MARKER_RE = re.compile(
    r"^(.+?)\s*(?:[(（\[]\s*(?:作者|原作|原著|著|文|腳本|故事)\s*[)）\]]|(?:原作|原著|著|文))\s*$",
    re.IGNORECASE,
)
_TRAILING_TRANS_MARKER_RE = re.compile(
    r"(?:譯者|译者|翻譯|翻译|譯|訳)\s*$",
    re.IGNORECASE,
)


def is_doujin_novel_book(title: Any = "", note: Any = "", edition: Any = "") -> bool:
    """判斷同人本是否明確屬於同人文字／小說本（同人小說歸作者，其餘同人誌預設歸繪師）。"""
    hay = f"{title or ''} {note or ''} {edition or ''}"
    return bool(_DOUJIN_NOVEL_RE.search(hay))


def _clean_person_token(s: str) -> str:
    t = unicodedata.normalize("NFKC", str(s or "")).strip()
    t = re.sub(r"^(?:作者|原作|作家|原著|繪者|绘者|繪師|绘师|插畫|插画|作畫|作画|漫畫|漫画|著|文|繪|絵|イラストレーター|イラスト)\s*[:：]\s*", "", t, flags=re.I)
    t = re.sub(r"\s*[(（]\s*(?:作者|原作|繪者|插畫|作畫|著|繪|文)\s*[)）]\s*$", "", t, flags=re.I)
    return t.strip(" /／、,，;；・")


def split_commercial_author_illustrator(
    raw_author: Any,
    raw_illustrator: Any = "",
) -> Tuple[str, str, bool]:
    """
    從單一或雙欄位字串中精準拆出 (author, illustrator, did_split)。
    支援：
      - 「作者：A / 繪者：B」「原作：A、作畫：B」「文：A／圖：B」
      - 「A（著）／B（繪）」「A 著 / B 繪」
      - 單人創作無繪者標記者保留於 author，不誤拆。
    """
    in_auth = str(raw_author or "").strip()
    in_ill = str(raw_illustrator or "").strip()
    if in_ill:
        return _clean_person_token(in_auth) or in_auth, _clean_person_token(in_ill) or in_ill, False
    if not in_auth:
        return "", "", False

    norm = unicodedata.normalize("NFKC", in_auth).replace("\u3000", " ").strip()
    # 1. 明確帶冒號職稱：「原作：A / 作畫：B」「作者：A 繪者：B」
    m_ill_all = _ILLUST_ROLE_LABELED_RE.findall(norm)
    m_au_all = _AUTHOR_ROLE_LABELED_RE.findall(norm)
    if m_ill_all:
        ills = [_clean_person_token(x) for x in m_ill_all if _clean_person_token(x)]
        aus = [_clean_person_token(x) for x in m_au_all if _clean_person_token(x)]
        if not aus:
            # 把繪者段落移除後剩下的視為主作者
            rem = _ILLUST_ROLE_LABELED_RE.sub("", norm)
            rem = re.sub(r"(?:譯者|翻譯)\s*[:：]\s*[^/／、,，\n;；]+", "", rem)
            for p in re.split(r"[/／、,，;；\n]+", rem):
                cp = _clean_person_token(p)
                if cp and not _TRAILING_TRANS_MARKER_RE.search(p) and cp not in ills:
                    aus.append(cp)
        au_str = " / ".join(dict.fromkeys(aus))
        ill_str = " / ".join(dict.fromkeys(ills))
        if ill_str and (au_str != in_auth or ill_str):
            return au_str, ill_str, True

    # 2. 以分隔符切段檢查尾端角色標籤（例如「A 著 / B 繪」、「A（原作）、B（作畫）」）
    segs = [s.strip() for s in re.split(r"[/／、,，;；\n]+", norm) if s.strip()]
    if len(segs) >= 2:
        aus2: List[str] = []
        ills2: List[str] = []
        has_explicit_ill = False
        for seg in segs:
            if _TRAILING_TRANS_MARKER_RE.search(seg):
                continue
            mi = _TRAILING_ILLUST_MARKER_RE.match(seg)
            if mi:
                nm = _clean_person_token(mi.group(1))
                if nm:
                    ills2.append(nm)
                    has_explicit_ill = True
                continue
            ma = _TRAILING_AUTHOR_MARKER_RE.match(seg)
            if ma:
                nm = _clean_person_token(ma.group(1))
                if nm:
                    aus2.append(nm)
                continue
            nm = _clean_person_token(seg)
            if nm:
                aus2.append(nm)
        if has_explicit_ill and ills2:
            return " / ".join(dict.fromkeys(aus2)), " / ".join(dict.fromkeys(ills2)), True

    return in_auth, "", False


def classify_book_creators(
    raw_author: Any,
    raw_illustrator: Any = "",
    *,
    is_doujin: bool = False,
    title: Any = "",
    note: Any = "",
    edition: Any = "",
) -> Tuple[str, str, str]:
    """
    v4.13.0 統一創作者歸屬規則：
    - 同人本：預設歸入「繪師」（除非明確偵測為同人小說／文字本才歸「作者」）。
    - 商業書：若同時具繪者／作畫標記則自動拆分為「作者」＋「繪師」；單人漫畫家維持於「作者」。
    回傳 (final_author, final_illustrator, reason)。
    """
    a = str(raw_author or "").strip()
    il = str(raw_illustrator or "").strip()
    if is_doujin:
        if il:
            return a, il, "已填寫繪師"
        if not a:
            return "", "", "無創作者"
        if is_doujin_novel_book(title, note, edition):
            return a, "", "同人小說歸作者"
        return "", a, "同人本預設歸繪師"
    new_a, new_il, did = split_commercial_author_illustrator(a, il)
    if did:
        return new_a, new_il, "依作者／繪者標記拆分"
    return new_a, new_il, "維持不變"


def build_creator_circle_index(
    circles_cfg: Optional[List[Dict[str, Any]]],
) -> Dict[str, List[Dict[str, Any]]]:
    """建立 正規化創作者名（含別名） -> 關聯同人社團清單 的快速查詢表。"""
    index: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for raw in (circles_cfg or []):
        c = sanitize_circle_entry(raw)
        if not c:
            continue
        seen_c_keys: Set[str] = set()
        for nm in list(c.get("authors") or []) + [c.get("circle_name") or ""]:
            k = normalize_doujin_key(nm)
            if k and len(k) >= 2 and k not in seen_c_keys:
                seen_c_keys.add(k)
                index[k].append({
                    "id": c["id"],
                    "circle_name": c["circle_name"],
                    "authors": c["authors"],
                    "notify_new_releases": bool(c.get("notify_new_releases", False)),
                    "melon_circle_id": c.get("melon_circle_id", ""),
                    "tora_circle_id": c.get("tora_circle_id", ""),
                })
    return index


def find_linked_circles_for_book(
    book: Dict[str, Any],
    creator_index: Dict[str, List[Dict[str, Any]]],
) -> List[Dict[str, Any]]:
    """依一本書的「繪師」與「作者」同時比對，回傳其關聯的同人社團（去重）。"""
    if not creator_index or not isinstance(book, dict):
        return []
    raw_names: List[str] = []
    for field in ("illustrator", "繪師", "author", "作者"):
        v = str(book.get(field) or "").strip()
        if v:
            raw_names.extend(split_author_names(v))
    hits: List[Dict[str, Any]] = []
    seen_cid: Set[str] = set()
    for nm in raw_names:
        k = normalize_doujin_key(nm)
        if not k:
            continue
        for c in creator_index.get(k, []):
            ck = normalize_doujin_key(c.get("circle_name") or "")
            if ck and ck not in seen_cid:
                seen_cid.add(ck)
                hits.append(c)
    return hits


def suggest_creator_circle_links(
    sheet_state: Optional[Dict[str, Any]],
    circles_cfg: Optional[List[Dict[str, Any]]],
) -> List[Dict[str, Any]]:
    """
    v4.13.0 自動探索「潛在關聯建議」：
    比對書庫中商業書的繪師／作者與已登錄同人社團（或未登錄社團名），
    找出尚未綁定但名稱完全相同、包含或高度相似的候選配對，供一鍵確認關聯。
    """
    st = sheet_state or {}
    circles, _, _ = merge_doujin_circle_records(circles_cfg or [], [])
    if not circles:
        return []

    # 蒐集商業書的繪師與作者及其代表作品
    comm_creators: Dict[str, Dict[str, Any]] = {}
    for sec in ("purchased", "wishlist", "ebook_wishlist"):
        for r in (st.get(sec) or []):
            if not isinstance(r, dict) or is_row_doujin_book(r):
                continue
            title = str(r.get("書名") or "").strip()
            for role, col in (("illustrator", "繪師"), ("author", "作者")):
                for nm in split_author_names(r.get(col) or ""):
                    nk = normalize_doujin_key(nm)
                    if not nk or len(nk) < 2:
                        continue
                    rec = comm_creators.setdefault(
                        nk, {"name": nm, "key": nk, "roles": set(), "count": 0, "sample_titles": []}
                    )
                    rec["roles"].add(role)
                    rec["count"] += 1
                    if title and title not in rec["sample_titles"] and len(rec["sample_titles"]) < 4:
                        rec["sample_titles"].append(title)

    suggestions: List[Dict[str, Any]] = []
    seen_pair: Set[Tuple[str, str]] = set()
    for c in circles:
        ck = normalize_doujin_key(c["circle_name"])
        existing_akeys = {normalize_doujin_key(a) for a in (c.get("authors") or []) if normalize_doujin_key(a)}
        # 候選比對目標：社團本身名稱與既有成員筆名
        targets = [(c["circle_name"], ck)] + [(a, normalize_doujin_key(a)) for a in (c.get("authors") or [])]

        for nk, cre in comm_creators.items():
            if nk in existing_akeys:
                continue  # 已經關聯
            best_score = 0.0
            match_reason = ""
            for t_name, tk in targets:
                if not tk or len(tk) < 2:
                    continue
                if nk == tk:
                    best_score = 1.0
                    match_reason = f"與「{t_name}」完全相同"
                    break
                if len(nk) >= 3 and len(tk) >= 3 and (nk in tk or tk in nk):
                    sc = 0.86
                    if sc > best_score:
                        best_score = sc
                        match_reason = f"與「{t_name}」名稱高度重疊"
                else:
                    dice = _bigram_dice(nk, tk)
                    if dice >= 0.72 and dice > best_score:
                        best_score = round(dice, 2)
                        match_reason = f"與「{t_name}」字形相似（{int(dice * 100)}%）"
            if best_score >= 0.72:
                pair = (c["id"], nk)
                if pair in seen_pair:
                    continue
                seen_pair.add(pair)
                suggestions.append({
                    "circle_id": c["id"],
                    "circle_name": c["circle_name"],
                    "creator_name": cre["name"],
                    "roles": sorted(cre["roles"]),
                    "commercial_count": cre["count"],
                    "sample_titles": cre["sample_titles"],
                    "score": best_score,
                    "reason": match_reason,
                })

    suggestions.sort(key=lambda x: (-x["score"], -x["commercial_count"], x["creator_name"].lower()))
    return suggestions[:50]


def build_creators_overview(
    sheet_state: Optional[Dict[str, Any]],
    circles_cfg: Optional[List[Dict[str, Any]]],
) -> Dict[str, Any]:
    """
    v4.13.0 彙整「✍️ 創作者關聯總覽（繪師／作者）」：
    將同一位繪師／作者在商業書（作者本／繪師本）與關聯同人社團的作品統一串連統計。
    """
    st = sheet_state or {}
    circles, _, _ = merge_doujin_circle_records(circles_cfg or [], [])
    creator_idx = build_creator_circle_index(circles)

    # 先將每個社團底下的多筆名歸到代表組鍵（確保同人的日文原名＋商業中文譯名併在同一位老師下）
    alias_to_canon: Dict[str, str] = {}
    canon_display: Dict[str, str] = {}
    for c in circles:
        auths = list(c.get("authors") or [])
        if not auths:
            continue
        primary_k = normalize_doujin_key(auths[0])
        if not primary_k:
            continue
        canon_display.setdefault(primary_k, auths[0])
        for a in auths:
            ak = normalize_doujin_key(a)
            if ak:
                alias_to_canon.setdefault(ak, primary_k)

    creators_map: Dict[str, Dict[str, Any]] = {}

    def _ensure_creator(raw_name: str) -> Optional[Dict[str, Any]]:
        nk = normalize_doujin_key(raw_name)
        if not nk:
            return None
        ck = alias_to_canon.get(nk, nk)
        rec = creators_map.get(ck)
        if rec is None:
            rec = {
                "key": ck,
                "name": canon_display.get(ck) or raw_name,
                "aliases": [],
                "circles": [],
                "illustrator_books": [],
                "author_books": [],
                "doujin_books": [],
                "owned_count": 0,
                "wishlist_count": 0,
            }
            creators_map[ck] = rec
        if raw_name and raw_name != rec["name"] and raw_name not in rec["aliases"]:
            rec["aliases"].append(raw_name)
        for lc in creator_idx.get(nk, []):
            if lc["circle_name"] not in [x["circle_name"] for x in rec["circles"]]:
                rec["circles"].append(lc)
        return rec

    # 先把所有社團的已綁定創作者建好（即使尚未買到商業書也會出現）
    for c in circles:
        for a in (c.get("authors") or []):
            _ensure_creator(a)

    for sec, is_pur in (("purchased", True), ("wishlist", False), ("ebook_wishlist", False)):
        for r in (st.get(sec) or []):
            if not isinstance(r, dict):
                continue
            title = str(r.get("書名") or "").strip()
            if not title:
                continue
            is_dj = is_row_doujin_book(r)
            item_brief = {
                "title": title,
                "publisher": str(r.get("出版社") or "").strip(),
                "circle": clean_circle_name(r.get("社團") or ""),
                "status": "purchased" if is_pur else "wishlist",
                "is_doujin": is_dj,
            }
            seen_for_row: Set[str] = set()
            for role, col in (("illustrator", "繪師"), ("author", "作者")):
                for nm in split_author_names(r.get(col) or ""):
                    rec = _ensure_creator(nm)
                    if not rec:
                        continue
                    bucket = "doujin_books" if is_dj else ("illustrator_books" if role == "illustrator" else "author_books")
                    if len(rec[bucket]) < 25:
                        rec[bucket].append(item_brief)
                    if rec["key"] not in seen_for_row:
                        seen_for_row.add(rec["key"])
                        if is_pur:
                            rec["owned_count"] += 1
                        else:
                            rec["wishlist_count"] += 1

    items = []
    for rec in creators_map.values():
        has_il = len(rec["illustrator_books"]) > 0
        has_au = len(rec["author_books"]) > 0
        has_dj = len(rec["doujin_books"]) > 0 or len(rec["circles"]) > 0
        items.append({
            **rec,
            "illustrator_count": len(rec["illustrator_books"]),
            "author_count": len(rec["author_books"]),
            "doujin_count": len(rec["doujin_books"]),
            "is_crossover": bool((has_il or has_au) and has_dj),
        })

    items.sort(key=lambda x: (-int(x["is_crossover"]), -len(x["circles"]), -(x["owned_count"] + x["wishlist_count"]), x["name"].lower()))
    suggestions = suggest_creator_circle_links(st, circles)
    return {
        "creators": items[:400],
        "total_creators": len(items),
        "crossover_count": sum(1 for x in items if x["is_crossover"]),
        "suggestions": suggestions,
    }
