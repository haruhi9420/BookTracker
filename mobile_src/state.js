// BookTracker Mobile App v5.0.24 — 核心狀態、11 套主題與贊助徽章雙端同步、唯一真相源書名／簽名規則、日期自癒正規化、離線快取、IndexedDB 縮圖 LRU、私密 PIN 記憶體層與共用元件

const OFFLINE_KEY = "bt_mobile_snap_v5";
const SHELF_MODE_KEY = "bt_mobile_shelf_mode_v1";
const DRAWER_SORT_KEY = "bt_mobile_drawer_sort_v1";
const SIG_PHOTO_OPTIN_KEY = "bt_mob_sig_photo_optin_v1";
const COV_SHOW_KEY = "bt_mobile_show_covers_v1";
const CACHE_TTL_MS=30*60*1000;

let _offlineSnap = null;
let _purData = [];
let _wlData = { physical: [], ebook: [] };
let _trackedData = [];
let _personsData = [];
let _circlesData = [];
let _pubSigsData = [];
let _privSigMem = []; // 嚴格僅存記憶體，絕不寫入 localStorage，關頁或鎖定立即清空
let _privUnlocked = false;
let _hasPrivatePin = false;

let _seriesStatuses = {};
let _bookCatOv = {};
let _seriesCatOv = {};
let _customShelfCats = [];
let _seriesCovOv = {};
let _djAffixRules = { enabled: true, prefixes: ["【サイン本】", "【当選者用】"], suffixes: [] };
let _commAffixRules = { enabled: true, prefixes: [], suffixes: [] };
let _nbSnap = null;
let _rulesManifest = null;
let _creatorRoleSetMob = null;
let _creatorPrefixReMob = null;
let _ignoredCreatorKeyMapMob = {};
let _sensitiveContentReMob = null;

let _mTab = "scan";
let _isSyncing = false;
let _showCovers = (localStorage.getItem(COV_SHOW_KEY) !== "0");
let _mSafeMode = (localStorage.getItem("bt_mobile_safe_blur_v1") === "1");
let _shelfMode = localStorage.getItem(SHELF_MODE_KEY) || "series";
let _drawerSort = localStorage.getItem(DRAWER_SORT_KEY) || "asc";
let _purKind = "all";
let _mShelfCat = "all";
let _purLimit = 90;
let _wlKind = "physical";
let _wlRelMode = "released";
let _basketMap = {};
let _colSub = "creators";
let _colFilter = "all";
let _colFavGroup = "all";
let _mSponsorBadgeStyle = localStorage.getItem("bt_mobile_sup_style_v1") || "royal";
let _moreSub = "cal";
let _mCalMode = "release"; // v5.1.0: "release"（未來發售）| "bought"（入手書封）| "finished"（完讀書封）
let _mCalYm = "";
let _mCalDayCache = {};
let _mShelfStyle = localStorage.getItem("bt_mob_shelf_style_v1") || "grid";
let _mShelfDensity = localStorage.getItem("bt_mob_shelf_density_v1") || "full";
let _mShelfCoverFit = localStorage.getItem("bt_mob_shelf_fit_v1") || "cover";
let _sigPhotoOptIn = {};
try { _sigPhotoOptIn = JSON.parse(localStorage.getItem(SIG_PHOTO_OPTIN_KEY) || "{}") || {}; } catch (_) {}

// ==================== 共用工具 ====================
function esc(s) {
  return String(s == null ? "" : s)
    .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
}

function escAttr(s) {
  return esc(s);
}

function setStatus(msg, kind) {
  const el = document.getElementById("scan-msg");
  if (!el) return;
  el.textContent = String(msg || "");
  el.style.color = kind === "err" ? "#ef4444" : (kind === "ok" ? "#16a34a" : "var(--m-link)");
}

function fmtDualCurrencyMob(sumNtd,sumJpy) {
  const parts = [];
  if (sumNtd > 0) parts.push("NT$" + Math.round(sumNtd).toLocaleString("zh-TW"));
  if (sumJpy > 0) parts.push("¥" + Math.round(sumJpy).toLocaleString("zh-TW"));
  return parts.length ? parts.join(" + ") : "NT$0";
}

function loadOfflineCache() {
  try {
    const raw = localStorage.getItem(OFFLINE_KEY);
    if (raw) {
      const parsed = JSON.parse(raw);
      if (parsed && typeof parsed === "object") {
        delete parsed.signatures_private;
        applySnapToMem(parsed);
        updateOfflineBar();
      }
    }
  } catch (_) {}
}

function _mTodayStr() {
  const d = new Date();
  return d.getFullYear() + "-" + ("0" + (d.getMonth() + 1)).slice(-2) + "-" + ("0" + d.getDate()).slice(-2);
}

// v5.0.24：統一解析手機端 ISO 日期（自癒舊版快取殘留的 JS Date 字串，如 "Tue Dec 15 2026..."，並安全忽略「舊表匯入」等非日期文字）
function normalizeMobileIsoDate(raw) {
  const s = String(raw == null ? "" : raw).trim();
  if (!s) return "";
  const mIso = s.match(/^(\d{4})[-\/](\d{1,2})[-\/](\d{1,2})/);
  if (mIso) {
    return mIso[1] + "-" + ("0" + mIso[2]).slice(-2) + "-" + ("0" + mIso[3]).slice(-2);
  }
  if (/^[A-Za-z]{3}\s+[A-Za-z]{3}\s+\d{1,2}\s+\d{4}/.test(s) || /^\d{4}-\d{2}-\d{2}T/.test(s)) {
    const dt = new Date(s);
    if (!isNaN(dt.getTime())) {
      return dt.getFullYear() + "-" + ("0" + (dt.getMonth() + 1)).slice(-2) + "-" + ("0" + dt.getDate()).slice(-2);
    }
  }
  return "";
}

// v5.0.24：排序專用日期鍵（真實 YYYY-MM-DD 恆排在「舊表匯入」等無日期文字之前）
function mobileDateSortKey(raw) {
  const iso = normalizeMobileIsoDate(raw);
  return iso ? ("1_" + iso) : ("0_" + String(raw || "").trim());
}

function _normFuzzy(s) {
  return String(s || "").normalize("NFKC").toLowerCase()
    .replace(/[\s\u3000\-_:：～~・．.、，,！!？?（）()\[\]【】〈〉《》「」『』\/\\]+/g, "");
}

function showToast(msg, isErr) {
  const el = document.getElementById("m-toast");
  if (!el) return;
  el.textContent = String(msg || "");
  el.className = "m-toast show" + (isErr ? " err" : "");
  clearTimeout(showToast._t);
  showToast._t = setTimeout(function () { el.className = "m-toast"; }, isErr ? 3600 : 2400);
}

function openSheet(title, bodyHtml) {
  const t = document.getElementById("m-sheet-title");
  const b = document.getElementById("m-sheet-body");
  const m = document.getElementById("m-sheet-mask");
  if (t) t.textContent = String(title || "詳情");
  if (b) b.innerHTML = bodyHtml || "";
  if (m) m.classList.add("open");
}

function closeSheet() {
  const m = document.getElementById("m-sheet-mask");
  if (m) m.classList.remove("open");
}

const _FALLBACK_ROLE_LABELS_MOB = {
  "原作": 1, "原案": 1, "原著": 1, "作者": 1, "著者": 1, "文": 1, "著": 1,
  "作畫": 1, "作画": 1, "漫畫": 1, "漫画": 1, "漫畫家": 1, "漫画家": 1,
  "繪者": 1, "绘者": 1, "繪師": 1, "绘师": 1, "插畫": 1, "插画": 1, "插圖": 1, "插图": 1,
  "圖": 1, "图": 1, "繪": 1, "絵": 1, "畫家": 1, "画家": 1, "原作插畫": 1, "原作插画": 1,
  "角色原案": 1, "角色設計": 1, "角色设计": 1, "人物原案": 1, "人物設定": 1, "人物设定": 1, "人設": 1, "人设": 1,
  "キャラクター原案": 1, "キャラ原案": 1, "キャラクターデザイン": 1, "キャラデザイン": 1, "イラスト": 1, "イラストレーター": 1,
  "監修": 1, "監製": 1, "總監修": 1, "構成": 1, "漫畫構成": 1, "協力": 1, "編劇": 1, "腳本": 1, "劇本": 1,
  "譯者": 1, "翻譯": 1, "編輯部": 1, "編集部": 1, "不詳": 1, "未知": 1, "無": 1, "合著": 1, "多人": 1
};
const _FALLBACK_ROLE_PREFIX_RE_MOB = /^(?:キャラクター原案|キャラ原案|キャラクターデザイン|キャラデザイン|角色原案協力|角色原案|角色設計|人物原案|人物設定|漫畫構成|原作插畫|原作|原著|原案|作者|著者|人設|作畫|作画|漫畫|漫画|繪者|繪師|插畫|插圖|畫家|監修|監製|構成|譯者|翻譯|文|著|圖|繪|絵)\s*[:：／/・\s]+\s*/i;

function _normCreatorNoiseKeyMob(s) {
  return String(s || "").normalize("NFKC").trim().toLowerCase().replace(/[\s\u3000・･\-－_＿:：()（）\[\]【】/／\\]+/g, "");
}

function _applyMobileRulesManifest(manifest, ignoredList) {
  _rulesManifest = (manifest && typeof manifest === "object") ? manifest : null;
  const cr = (_rulesManifest && _rulesManifest.creators) || {};
  if (Array.isArray(cr.role_labels) && cr.role_labels.length) {
    const rset = {};
    cr.role_labels.forEach(function (lbl) {
      const k = _normCreatorNoiseKeyMob(lbl);
      if (k) rset[k] = 1;
    });
    _creatorRoleSetMob = rset;
  } else {
    _creatorRoleSetMob = null;
  }
  _creatorPrefixReMob = null;
  if (cr.role_prefix_regex) {
    try { _creatorPrefixReMob = new RegExp(String(cr.role_prefix_regex), "i"); } catch (_) { _creatorPrefixReMob = null; }
  }
  const igMap = {};
  const addIg = function (arr) {
    if (!Array.isArray(arr)) return;
    arr.forEach(function (x) {
      const k = _normCreatorNoiseKeyMob(x);
      if (k) igMap[k] = 1;
    });
  };
  addIg(cr.ignored_persons);
  addIg(cr.ignored_person_keys);
  addIg(ignoredList);
  _ignoredCreatorKeyMapMob = igMap;

  _sensitiveContentReMob = null;
  const sPat = _rulesManifest && _rulesManifest.category && _rulesManifest.category.sensitive_regex;
  if (sPat) {
    try { _sensitiveContentReMob = new RegExp(String(sPat), "i"); } catch (_) { _sensitiveContentReMob = null; }
  }
}

function isCreatorRoleNoiseMob(name) {
  const k = _normCreatorNoiseKeyMob(name);
  if (!k) return true;
  if (_creatorRoleSetMob) return !!_creatorRoleSetMob[k];
  return !!_FALLBACK_ROLE_LABELS_MOB[k] || !!_FALLBACK_ROLE_LABELS_MOB[String(name || "").trim()];
}

function isIgnoredCreatorMob(name) {
  const k = _normCreatorNoiseKeyMob(name);
  if (!k) return true;
  return !!_ignoredCreatorKeyMapMob[k];
}

function splitCreatorNamesMob(raw) {
  const s = String(raw || "").trim();
  if (!s) return [];
  const pfxRe = _creatorPrefixReMob || _FALLBACK_ROLE_PREFIX_RE_MOB;
  const out = [];
  const seen = {};
  s.split(/[,，、\/／\n;；|｜]+/).forEach(function (part) {
    let cleaned = String(part || "").replace(/\s*[（(][ァ-ヶー・･\u3040-\u309f\s　]+[）)]\s*$/, "").trim();
    for (let i = 0; i < 3; i++) {
      const nxt = cleaned.replace(pfxRe, "").trim();
      if (nxt === cleaned) break;
      cleaned = nxt;
    }
    cleaned = cleaned.replace(/^[\s：:()（）\[\]【】]+|[\s：:()（）\[\]【】]+$/g, "").trim();
    if (!cleaned || isCreatorRoleNoiseMob(cleaned) || isIgnoredCreatorMob(cleaned)) return;
    const k = _normCreatorNoiseKeyMob(cleaned);
    if (k && !seen[k]) {
      seen[k] = 1;
      out.push(cleaned);
    }
  });
  return out;
}

function renderCreatorPillsMob(raw, icon) {
  const parts = splitCreatorNamesMob(raw);
  if (!parts.length) return "";
  return parts.map(function (p) {
    const safe = esc(p).replace(/'/g, "\\'");
    return "<button type='button' class='creator-pill' onclick=\"event.stopPropagation();openCreatorSheet('" + safe + "')\">" + (icon || "👤") + " " + esc(p) + "</button>";
  }).join("");
}

function isJpyBookMob(b) {
  if (!b) return false;
  if (String(b.circle || "").trim()) return true;
  const hay = [b.store, b.url, b.publisher].join(" ").toLowerCase();
  return /(?:melonbooks|toranoana|メロンブックス|とらのあな|哈密瓜|虎之穴|dlsite|booth\.pm|\.co\.jp\/)/.test(hay);
}

function fmtMobilePrice(b, val) {
  const n = Number(String(val || "").replace(/[^\d]/g, ""));
  if (!n || isNaN(n)) return "";
  return (isJpyBookMob(b) ? "¥" : "NT$") + n.toLocaleString("zh-TW");
}

function seriesNameOf(b) {
  if (!b) return "";
  if (b.series_name) return String(b.series_name).trim();
  let s = String(b.title || "").trim();
  s = s.replace(/[\(\[（【][^)\]）】]*(?:限定|特裝|首刷|附錄|完結|END|完|全|\d+)[^)\]）】]*[\)\]）】]/gi, "");
  s = s.replace(/\s*(?:第?\s*\d+(?:\.\d+)?\s*[集冊卷話]?)\s*$/g, "");
  return s.trim() || String(b.title || "").trim();
}

function parseVolNumStrict(b) {
  const raw = String((b && (b.volume || b.title)) || "");
  const m = raw.match(/(?:^|[（(\[\s第])0*(\d{1,3}(?:\.\d+)?)(?:\s*[集冊卷話）)\]]|$)/);
  return m ? parseFloat(m[1]) : 0;
}

// === BOOK_RULES_START ===
// AUTO-GENERATED FROM core/rules/title.py — 請勿手改，修改規則請改 core/rules/title.py 後執行 python scripts/build_gas.py
const BT_BOOK_RULES_CFG = {
  "display_policy": "explicit_column_only",
  "signed_detect_regex": "(?:直筆\\s*サイン(?:入り?)?|サイン本|サイン入り|親筆簽名|簽名本|簽名書|簽名版)",
  "signed_exclude_regex": "(?:複製|印刷)\\s*(?:サイン入り?|サイン本|サイン|簽名本|簽名書|簽名版|簽名)|サイン本(?:抽選|応募)(?:付|付き|券|対象)?|サイン会応募用(?:商品)?|応募用(?:商品)?|当選者用|抽選",
  "signed_strip_regex": "\\s*(?:【\\s*(?:直筆\\s*サイン(?:入り?)?|サイン本|サイン入り|親筆簽名|簽名本|簽名書|簽名版)\\s*】|[\\(（\\[『「]\\s*(?:直筆\\s*サイン(?:入り?)?|サイン本|サイン入り|親筆簽名|簽名本|簽名書|簽名版)\\s*[\\)）\\]』」])\\s*",
  "signed_compound_strip_regex": "\\s*【([^】]{1,48}?)(?:[\\+\\＋・･/／\\s\\-－]*)(?:直筆\\s*サイン(?:入り?)?|サイン本|サイン入り|親筆簽名|簽名本|簽名書|簽名版)(?:[\\+\\＋・･/／\\s\\-－]*([^】]{0,24}?))】\\s*",
  "signed_bare_start_regex": "^(?:直筆\\s*サイン(?:入り?)?|サイン本|サイン入り|親筆簽名|簽名本|簽名書|簽名版)[\\s\\u3000・･/／\\-－:：]*",
  "signed_bare_end_regex": "[\\s\\u3000・･/／\\-－:：]*(?:直筆\\s*サイン(?:入り?)?|サイン本|サイン入り|親筆簽名|簽名本|簽名書|簽名版)$",
  "signed_bare_before_vol_regex": "\\s*(?:直筆\\s*サイン(?:入り?)?|サイン本)\\s*(?=\\d+[巻卷])",
  "final_volume_regex": "(?:\\(\\s*\\d+\\s*\\)\\s*完|\\(\\s*\\d+\\s*完\\s*\\)|\\d+\\s*完(?:\\s|$|【|\\[|\\()|\\(\\s*完\\s*\\)|【\\s*完\\s*】|\\[\\s*完\\s*\\]|\\(\\s*全\\s*\\)|【\\s*全\\s*】|\\[\\s*全\\s*\\]|全[一1][冊册卷]|\\bEND\\b|完結|最終卷|最終回)"
};

const _BT_SIGNED_EX_RE = new RegExp(BT_BOOK_RULES_CFG.signed_exclude_regex, "gi");
const _BT_SIGNED_DET_RE = new RegExp(BT_BOOK_RULES_CFG.signed_detect_regex, "i");
const _BT_SIGNED_STRIP_RE = new RegExp(BT_BOOK_RULES_CFG.signed_strip_regex, "gi");
const _BT_SIGNED_COMP_RE = new RegExp(BT_BOOK_RULES_CFG.signed_compound_strip_regex, "gi");
const _BT_SIGNED_START_RE = new RegExp(BT_BOOK_RULES_CFG.signed_bare_start_regex, "i");
const _BT_SIGNED_END_RE = new RegExp(BT_BOOK_RULES_CFG.signed_bare_end_regex, "i");
const _BT_SIGNED_BVOL_RE = new RegExp(BT_BOOK_RULES_CFG.signed_bare_before_vol_regex, "gi");
const _BT_FINAL_VOL_RE = new RegExp(BT_BOOK_RULES_CFG.final_volume_regex, "i");

function _btNormalizeSignedVal(v) {
  if (v === true) return "是";
  const s = String(v == null ? "" : v).normalize("NFKC").trim().toLowerCase();
  if (s === "是" || s === "true" || s === "1" || s === "yes" || s === "y" || s === "signed" || s === "簽名" || s === "簽名書" || s === "簽名本" || s === "已簽名" || s === "直筆簽名") {
    return "是";
  }
  return "";
}

function _btNormalizeCompletedVal(v) {
  if (v === true) return "是";
  const s = String(v == null ? "" : v).normalize("NFKC").trim().toLowerCase();
  if (s === "是" || s === "true" || s === "1" || s === "yes" || s === "y" || s === "完結" || s === "完" || s === "全" || s === "completed") {
    return "是";
  }
  return "";
}

function btIsConfirmedSigned(row) {
  if (!row || typeof row !== "object") return false;
  const colV = row["簽名書"] !== undefined ? row["簽名書"] : row.signed_book;
  if (_btNormalizeSignedVal(colV) === "是") return true;
  if (row._tags && row._tags.is_signed === true) return true;
  return false;
}

function btIsConfirmedCompleted(rowOrTitle) {
  let raw = "";
  if (rowOrTitle && typeof rowOrTitle === "object") {
    const colV = rowOrTitle["完結"] !== undefined ? rowOrTitle["完結"] : rowOrTitle.completed_book;
    if (_btNormalizeCompletedVal(colV) === "是") return true;
    if (rowOrTitle._tags && rowOrTitle._tags.is_completed === true) return true;
    raw = String(rowOrTitle["書名"] || rowOrTitle.title || "").trim();
  } else {
    raw = String(rowOrTitle || "").trim();
  }
  if (!raw) return false;
  return _BT_FINAL_VOL_RE.test(raw.normalize("NFKC"));
}

function btDetectSignedTitle(rawTitle) {
  const raw = String(rawTitle || "").normalize("NFKC").trim();
  if (!raw) return false;
  return _BT_SIGNED_DET_RE.test(raw.replace(_BT_SIGNED_EX_RE, " "));
}

function btExtractSignedCleanup(rawTitle) {
  const raw = String(rawTitle || "").trim();
  if (!raw || !btDetectSignedTitle(raw)) {
    return { is_signed: false, clean_title: raw, event_note: "" };
  }
  let cleaned = raw.replace(_BT_SIGNED_STRIP_RE, " ");
  const eventParts = [];
  cleaned = cleaned.replace(_BT_SIGNED_COMP_RE, function (whole, pre, post) {
    if (new RegExp(BT_BOOK_RULES_CFG.signed_exclude_regex, "i").test(whole)) return whole;
    const trimRe = /^[\s+＋・･/／\-－\u3000]+|[\s+＋・･/／\-－\u3000]+$/g;
    const p1 = String(pre || "").replace(trimRe, "");
    const p2 = String(post || "").replace(trimRe, "");
    const joined = [p1, p2].filter(Boolean).join(" ").trim();
    if (joined && eventParts.indexOf(joined) < 0) eventParts.push(joined);
    return " ";
  });
  if (btDetectSignedTitle(cleaned)) {
    cleaned = cleaned.replace(_BT_SIGNED_START_RE, "");
    cleaned = cleaned.replace(_BT_SIGNED_END_RE, "");
    cleaned = cleaned.replace(_BT_SIGNED_BVOL_RE, " ");
  }
  cleaned = cleaned.replace(/([】』」])\s+/g, "$1").replace(/\s{2,}/g, " ").trim();
  return {
    is_signed: true,
    clean_title: cleaned || raw,
    event_note: eventParts.join(" / "),
  };
}

function btStripSignedMarkers(rawTitle) {
  return btExtractSignedCleanup(rawTitle).clean_title;
}

function btPadVolumeLabel(volRaw, padZero) {
  const s = String(volRaw || "").trim();
  if (!s || s === "全" || !padZero) return s;
  const m = s.match(/^(\d+)(\.\d+)?(.*)$/);
  if (m) {
    const num = parseInt(m[1], 10);
    const pfx = (num >= 1 && num <= 9) ? ("0" + num) : String(num);
    return pfx + (m[2] || "") + (m[3] || "");
  }
  return s;
}

function btBuildNormalizedTitle(seriesName, volRaw, edition, origTitle, fmt, keepSuffix) {
  const series = String(seriesName || "").trim();
  if (!series) return String(origTitle || "").trim();
  const vClean = String(volRaw || "").trim();
  let core = series;
  if (vClean) {
    if (fmt === "space_paren_pad") {
      core = series + " (" + btPadVolumeLabel(vClean, true) + ")";
    } else if (fmt === "tight_paren_pad") {
      core = series + "(" + btPadVolumeLabel(vClean, true) + ")";
    } else if (fmt === "space_pad") {
      core = series + " " + btPadVolumeLabel(vClean, true);
    } else {
      core = series + " " + btPadVolumeLabel(vClean, false);
    }
  }
  if (keepSuffix) {
    const parts = [];
    const ed = String(edition || "").trim();
    if (ed && ed !== "普通版") parts.push(ed);
    if (/[（(\[]\s*完\s*[）)\]]|\s完\s*$/.test(String(origTitle || ""))) {
      if (parts.indexOf("完") < 0) parts.push("完");
    }
    if (parts.length) core = core + " " + parts.join(" ");
  }
  return core.trim();
}
// === BOOK_RULES_END ===

function isMobileSignedBook(b) {
  return btIsConfirmedSigned(b);
}

function isMobileCompletedBook(b) {
  return btIsConfirmedCompleted(b);
}

function _matchAffixPattern(txt, pat, isPrefix) {
  if (!pat) return null;
  const escRe = pat.replace(/[.+?^${}()|[\]\\]/g, "\\$&").replace(/\*/g, "[^\\s【】\\[\\]]*");
  try {
    const re = new RegExp(isPrefix ? ("^\\s*" + escRe + "\\s*") : ("\\s*" + escRe + "\\s*$"), "i");
    return re.test(txt) ? re : null;
  } catch (_) { return null; }
}

function formatMobileDisplayTitle(b) {
  let t = String((b && b.title) || "").trim();
  const isDj = !!(b && (b.circle || /同人/.test(String(b.edition || ""))));
  const rules = isDj ? _djAffixRules : _commAffixRules;
  // v5.0.17 嚴格統一：簽名徽章只認 Y 欄（signed_book === "是"），絕不因前後綴或書名關鍵字偷上徽章
  const isSigned = isMobileSignedBook(b);
  if (rules && rules.enabled) {
    (rules.prefixes || []).forEach(function (p) {
      const re = _matchAffixPattern(t, p, true);
      if (re) { t = t.replace(re, "").trim(); }
    });
    (rules.suffixes || []).forEach(function (p) {
      const re = _matchAffixPattern(t, p, false);
      if (re) { t = t.replace(re, "").trim(); }
    });
  }
  return { text: t || String((b && b.title) || ""), isSigned: isSigned };
}

function getBookAttrs(x) {
  const mt = String((x && x.media_type) || "").trim();
  const isDual = (mt === "實體+電子" || mt === "雙版本");
  const isEbook = isDual || mt === "電子書" || /bookwalker/i.test(String((x && x.store) || ""));
  const isPhys = isDual || !isEbook;
  return {
    isDual: isDual,
    isEbook: isEbook,
    isPhys: isPhys,
    loc: String((x && x.location) || "").trim(),
    read: String((x && x.read_status) || "").trim(),
    loan: String((x && x.loan_status) || "").trim(),
    circle: String((x && x.circle) || "").trim()
  };
}

function parseMobileNoteCat(note) {
  const m = String(note || "").match(/\[分類:([^\[\]\r\n]+)\]/);
  if (!m) return "";
  const v = m[1].trim();
  if (v === "輕小說" || v === "小說") return "novel";
  if (v === "漫畫") return "manga";
  if (v === "同人本" || v === "同人") return "doujin";
  return v;
}

function _getMobileFinishedDateRe(globalFlag) {
  const raw = _rulesManifest && _rulesManifest.note_tags && _rulesManifest.note_tags.finished_date_regex;
  const pat = raw ? String(raw) : "\\[完讀[:：]\\s*(\\d{4}-\\d{2}-\\d{2})\\s*\\]";
  try { return new RegExp(pat, globalFlag ? "g" : ""); } catch (_) {}
  return globalFlag ? /\[完讀[:：]\s*\d{4}-\d{2}-\d{2}\s*\]/g : /\[完讀[:：]\s*(\d{4}-\d{2}-\d{2})\s*\]/;
}

function parseMobileFinishedDate(note) {
  const m = String(note || "").match(_getMobileFinishedDateRe(false));
  return m ? m[1] : "";
}

function applyMobileFinishedDate(note, dateStr) {
  const cleaned = String(note || "").replace(_getMobileFinishedDateRe(true), " ").replace(/\s+/g, " ").trim();
  const fd = String(dateStr || "").trim().slice(0, 10);
  if (!/^\d{4}-\d{2}-\d{2}$/.test(fd)) return cleaned;
  return (cleaned ? cleaned + " " : "") + "[完讀:" + fd + "]";
}

function fmtHalfStarMob(val) {
  const n = parseFloat(val);
  if (isNaN(n) || n <= 0) return "";
  const r = Math.round(n * 2) / 2;
  return "★" + (Number.isInteger(r) ? String(r) : r.toFixed(1));
}

function applyMobileNoteCat(note, cat) {
  const cleaned = String(note || "").replace(/\s*\[分類:[^\[\]\r\n]+\]\s*/g, " ").trim();
  if (!cat) return cleaned;
  const label = cat === "novel" ? "輕小說" : (cat === "manga" ? "漫畫" : (cat === "doujin" ? "同人本" : cat));
  return (cleaned ? cleaned + " " : "") + "[分類:" + label + "]";
}

function classifyMobileCat(x, t) {
  const noteCat = parseMobileNoteCat(x && x.note);
  if (noteCat) return noteCat;
  const ovk = String(x.record_id || x.book_key || x.title || "");
  if (ovk && _bookCatOv[ovk]) return _bookCatOv[ovk];
  const sn = seriesNameOf(x);
  if (sn && _seriesCatOv[sn]) return _seriesCatOv[sn];
  if ((t && t.circle) || /同人/i.test(String(x.edition || ""))) return "doujin";
  if (/輕小說|小說|文庫|novel/i.test([x.title, x.edition, x.note].join(" "))) return "novel";
  return "manga";
}

function isMobileSensitive(x, cat) {
  if (cat === "doujin") return true;
  const hay = [x.title, x.edition, x.note, x.store, x.url].join(" ");
  if (_sensitiveContentReMob) return _sensitiveContentReMob.test(hay);
  return /(?:\(限\)|（限）|限制級|R18|R-18|18禁|成人|melonbooks|toranoana|哈密瓜|虎之穴)/i.test(hay);
}

function localFuzzyHit(qRaw, haystack, isbnVal) {
  const ql = String(qRaw || "").trim();
  if (!ql) return true;
  const qd = ql.toLowerCase().replace(/[^0-9x]/g, "");
  if ((qd.length === 13 || qd.length === 10) && isbnVal) {
    if (String(isbnVal).toLowerCase().replace(/[^0-9x]/g, "") === qd) return true;
  }
  const qn = _normFuzzy(ql);
  const hn = _normFuzzy(haystack);
  if (!qn) return true;
  if (hn.indexOf(qn) >= 0) return true;
  const toks = ql.toLowerCase().split(/\s+/).filter(Boolean);
  if (toks.length >= 2) {
    return toks.every(function (tk) { return hn.indexOf(_normFuzzy(tk)) >= 0; });
  }
  return false;
}

// ==================== IndexedDB 封面與簽名縮圖 LRU 快取 ====================
const IDB_NAME = "bt_mobile_covers_v2";
const IDB_STORE = "covers";
let _idbPromise = null;
const _memCovCache = {};
const _inflightCov = {};

function openCovDb() {
  if (_idbPromise) return _idbPromise;
  _idbPromise = new Promise(function (resolve) {
    try {
      const req = indexedDB.open(IDB_NAME, 1);
      req.onupgradeneeded = function (ev) {
        const db = ev.target.result;
        if (!db.objectStoreNames.contains(IDB_STORE)) {
          db.createObjectStore(IDB_STORE, { keyPath: "k" });
        }
      };
      req.onsuccess = function () { resolve(req.result); };
      req.onerror = function () { resolve(null); };
    } catch (_) { resolve(null); }
  });
  return _idbPromise;
}

async function idbGetCover(k) {
  if (_memCovCache[k]) return _memCovCache[k];
  const db = await openCovDb();
  if (!db) return "";
  return new Promise(function (resolve) {
    try {
      const tx = db.transaction(IDB_STORE, "readonly");
      const r = tx.objectStore(IDB_STORE).get(k);
      r.onsuccess = function () {
        const v = r.result && r.result.v;
        if (v) _memCovCache[k] = v;
        resolve(v || "");
      };
      r.onerror = function () { resolve(""); };
    } catch (_) { resolve(""); }
  });
}

async function idbPutCover(k, dataUrl) {
  _memCovCache[k] = dataUrl;
  const db = await openCovDb();
  if (!db) return;
  try {
    const tx = db.transaction(IDB_STORE, "readwrite");
    tx.objectStore(IDB_STORE).put({ k: k, v: dataUrl, ts: Date.now() });
  } catch (_) {}
}

function compressDataUrlCanvas(dataUrl, maxW) {
  return new Promise(function (resolve) {
    const img = new Image();
    img.onload = function () {
      try {
        let w = img.width, h = img.height;
        if (w > maxW) { h = Math.round(h * (maxW / w)); w = maxW; }
        const cv = document.createElement("canvas");
        cv.width = w; cv.height = h;
        cv.getContext("2d").drawImage(img, 0, 0, w, h);
        const out = cv.toDataURL("image/webp", 0.78);
        resolve(out && out.indexOf("data:image/") === 0 ? out : dataUrl);
      } catch (_) { resolve(dataUrl); }
    };
    img.onerror = function () { resolve(dataUrl); };
    img.src = dataUrl;
  });
}

function _proxyFetchAndCache(imgEl, url, ck) {
  if (_inflightCov[ck]) return;
  _inflightCov[ck] = true;
  google.script.run.withSuccessHandler(function (r) {
    delete _inflightCov[ck];
    if (r && r.ok && r.data_url) {
      compressDataUrlCanvas(r.data_url, 260).then(function (slim) {
        idbPutCover(ck, slim);
        imgEl.onerror = null;
        imgEl.src = slim;
        imgEl.classList.add("loaded");
      });
    } else {
      imgEl.classList.remove("loaded");
      imgEl.style.display = "none";
    }
  }).withFailureHandler(function () {
    delete _inflightCov[ck];
    imgEl.classList.remove("loaded");
    imgEl.style.display = "none";
  }).mobileProxyCover(url);
}

function loadCoverIntoImg(imgEl, url, cacheKey) {
  if (!imgEl || !url) return;
  const ck = cacheKey || url;
  idbGetCover(ck).then(function (cached) {
    if (cached) {
      imgEl.src = cached;
      imgEl.classList.add("loaded");
      return;
    }
    imgEl.referrerPolicy = "no-referrer";
    imgEl.onload = function () { imgEl.classList.add("loaded"); };
    imgEl.onerror = function () { _proxyFetchAndCache(imgEl, url, ck); };
    imgEl.src = url;
  });
}

// ==================== 快照同步與主題設定 ====================
function applySnapToMem(snap) {
  if (!snap || typeof snap !== "object") return;
  _offlineSnap = snap;
  _purData = Array.isArray(snap.purchased) ? snap.purchased : [];
  _wlData = {
    physical: Array.isArray(snap.physical) ? snap.physical : [],
    ebook: Array.isArray(snap.ebook) ? snap.ebook : []
  };
  _trackedData = Array.isArray(snap.tracked) ? snap.tracked : [];
  _personsData = Array.isArray(snap.persons) ? snap.persons : [];
  _circlesData = Array.isArray(snap.doujin_circles) ? snap.doujin_circles : [];
  _pubSigsData = Array.isArray(snap.signatures_public) ? snap.signatures_public : [];
  _hasPrivatePin = !!snap.has_private_pin;
  _seriesStatuses = snap.series_statuses || {};
  _bookCatOv = snap.book_category_overrides || {};
  _seriesCatOv = snap.series_category_overrides || {};
  _customShelfCats = Array.isArray(snap.custom_shelf_categories) ? snap.custom_shelf_categories : [];
  _seriesCovOv = snap.series_cover_overrides || {};
  if (snap.doujin_affix_rules) _djAffixRules = snap.doujin_affix_rules;
  if (snap.commercial_affix_rules) _commAffixRules = snap.commercial_affix_rules;
  if (snap.shelf_prefs && typeof snap.shelf_prefs === "object") {
    const followDk = (localStorage.getItem("bt_mob_follow_desktop_v1") !== "0");
    if ((followDk || !localStorage.getItem("bt_mob_shelf_style_v1")) && snap.shelf_prefs.shelf_style) _mShelfStyle = snap.shelf_prefs.shelf_style;
    if ((followDk || !localStorage.getItem("bt_mob_shelf_density_v1")) && snap.shelf_prefs.card_density) _mShelfDensity = snap.shelf_prefs.card_density;
    if ((followDk || !localStorage.getItem("bt_mob_shelf_fit_v1")) && snap.shelf_prefs.cover_fit) _mShelfCoverFit = snap.shelf_prefs.cover_fit;
  }
  if (snap.ui_prefs && typeof snap.ui_prefs === "object") {
    if (snap.ui_prefs.sponsor_badge_style) {
      _mSponsorBadgeStyle = String(snap.ui_prefs.sponsor_badge_style || "royal").trim().toLowerCase();
      try { localStorage.setItem("bt_mobile_sup_style_v1", _mSponsorBadgeStyle); } catch (_) {}
    }
    const followDk = (localStorage.getItem("bt_mob_follow_desktop_v1") !== "0");
    if (followDk) {
      if (snap.ui_prefs.theme_style && _MOBILE_VALID_STYLES.indexOf(snap.ui_prefs.theme_style) >= 0) {
        document.documentElement.setAttribute("data-style", snap.ui_prefs.theme_style);
        try { localStorage.setItem("bt_mobile_style", snap.ui_prefs.theme_style); } catch (_) {}
      }
      if (snap.ui_prefs.theme_mode === "light") {
        document.documentElement.setAttribute("data-theme", "light");
        try { localStorage.setItem("bt_mobile_theme", "light"); } catch (_) {}
      } else if (snap.ui_prefs.theme_mode === "dark") {
        document.documentElement.removeAttribute("data-theme");
        try { localStorage.setItem("bt_mobile_theme", "dark"); } catch (_) {}
      }
    }
  }
  _applyMobileRulesManifest(snap.rules_manifest, snap.ignored_persons);
  _nbSnap = snap.newbooks_snap || null;
}

function saveOfflineSnap(snap) {
  if (!snap) return;
  snap.synced_ts = Date.now();
  // 雙重保險：確保任何私密簽名絕不會被存進 localStorage
  delete snap.signatures_private;
  applySnapToMem(snap);
  try { localStorage.setItem(OFFLINE_KEY, JSON.stringify(snap)); } catch (_) {}
  updateOfflineBar();
}

function updateOfflineBar(customMsg) {
  const dot = document.getElementById("m-sync-dot");
  const bar = document.getElementById("m-offline-bar");
  if (dot) {
    dot.className = "m-sync-dot" + (_isSyncing ? " busy" : (!navigator.onLine ? " off" : ""));
  }
  if (bar) {
    if (customMsg) { bar.textContent = customMsg; return; }
    if (!_offlineSnap) { bar.textContent = "尚未同步書單"; return; }
    bar.textContent = "已購 " + _purData.length + "・待購 " + (_wlData.physical.length + _wlData.ebook.length) + "・v#" + (_offlineSnap.revision || 1);
  }
}

function syncOfflineCache(forceFull, onDone, showNotify) {
  if (_isSyncing) return;
  _isSyncing = true;
  updateOfflineBar("⏳ 同步雲端中...");
  const localRev = (_offlineSnap && _offlineSnap.revision) ? _offlineSnap.revision : 0;
  google.script.run.withSuccessHandler(function (r) {
    _isSyncing = false;
    if (r && r.ok && r.unchanged) {
      if (_offlineSnap) {
        _offlineSnap.synced_ts = Date.now();
        try { localStorage.setItem(OFFLINE_KEY, JSON.stringify(_offlineSnap)); } catch (_) {}
      }
      updateOfflineBar();
      if (typeof onDone === "function") onDone(true);
      if (showNotify) showToast("✅ 雲端無新變動（v#" + (r.revision || localRev) + "），沿用離線快取！");
      return;
    }
    if (r && r.ok) {
      const savedScrollY = window.scrollY || 0;
      saveOfflineSnap(r);
      if (_mTab === "pur") renderMobilePurchased();
      if (_mTab === "wl") renderMobileWishlists();
      if (_mTab === "col") renderMobileCollection();
      if (_mTab === "more") renderMobileMore();
      if (savedScrollY > 0) {
        requestAnimationFrame(function () { window.scrollTo(0, savedScrollY); });
      }
      if (typeof onDone === "function") onDone(true);
      if (showNotify) showToast("✅ 已同步書單（已購 " + _purData.length + "・公開簽名 " + _pubSigsData.length + "）");
    } else {
      updateOfflineBar("⚠️ 同步失敗");
      if (typeof onDone === "function") onDone(false);
    }
  }).withFailureHandler(function () {
    _isSyncing = false;
    updateOfflineBar(_offlineSnap ? "✈️ 離線快查模式" : "❌ 連線失敗");
    if (typeof onDone === "function") onDone(false);
  }).mobileCheckAndSync(localRev, !!forceFull);
}

// ==================== 1B 隱私開關（PIN 即時解鎖私密簽名，絕不落盤） ====================
function updatePrivacyUiBadges() {
  const txt = _privUnlocked ? ("🔒 私密(" + _privSigMem.length + ")") : "🛡️ 公開";
  const topBtn = document.getElementById("m-priv-pill");
  if (topBtn) {
    topBtn.textContent = txt;
    topBtn.className = "m-icon-btn" + (_privUnlocked ? " priv-on" : "");
  }
  const colBtn = document.getElementById("mcol-priv-btn");
  if (colBtn) {
    colBtn.textContent = txt;
    colBtn.className = "btn btn-sm " + (_privUnlocked ? "btn-amber" : "btn-gray");
  }
}

function lockMobilePrivacy(silent) {
  _privUnlocked = false;
  _privSigMem = [];
  updatePrivacyUiBadges();
  if (_mTab === "col") renderMobileCollection();
  if (!silent) showToast("🛡️ 已切回公開展示模式並清空私密記憶體");
}

function toggleMobilePrivacy() {
  if (_privUnlocked) {
    lockMobilePrivacy(false);
    return;
  }
  openPrivacyPinSheet();
}

function openPrivacyPinSheet() {
  if (!_hasPrivatePin) {
    openSheet("🔐 首次設定私密查詢 PIN 碼",
      "<p class='meta' style='margin-top:0;'>為了確保在外使用時他人無法誤看「🔒 不可公開」簽名，請設定一組 <strong>4～8 位 PIN 碼</strong>（雲端僅存 SHA-256 雜湊，且私密簽名絕不寫入手機快取，關頁即清）。</p>" +
      "<label class='flbl'>設定新 PIN 碼（4～8 位數字或英數）</label>" +
      "<input id='m-pin-new' type='password' inputmode='numeric' maxlength='8' placeholder='例如 4～6 位數字' />" +
      "<label class='flbl'>再次輸入確認</label>" +
      "<input id='m-pin-confirm' type='password' inputmode='numeric' maxlength='8' placeholder='再輸入一次' />" +
      "<button type='button' class='btn btn-pri' style='width:100%;' onclick='submitSetPrivatePin(false)'>🔐 建立 PIN 碼並解鎖本次查詢</button>"
    );
    return;
  }
  openSheet("🔒 輸入 PIN 碼檢視私密簽名",
    "<p class='meta' style='margin-top:0;'>解鎖後僅暫存於本次頁面記憶體（不寫入快取），隨時可點頂部開關一鍵切回「🛡️ 公開」模式。</p>" +
    "<label class='flbl'>私密查詢 PIN 碼</label>" +
    "<input id='m-pin-input' type='password' inputmode='numeric' maxlength='8' placeholder='輸入 4～8 位 PIN 碼' onkeydown=\"if(event.key==='Enter')submitUnlockPrivatePin()\" />" +
    "<button type='button' id='btn-pin-unlock' class='btn btn-amber' style='width:100%;' onclick='submitUnlockPrivatePin()'>🔓 驗證並載入私密簽名</button>"
  );
  setTimeout(function () { const el = document.getElementById("m-pin-input"); if (el) el.focus(); }, 60);
}

function submitSetPrivatePin(isChange) {
  const cur = isChange ? String((document.getElementById("m-pin-cur") && document.getElementById("m-pin-cur").value) || "").trim() : "";
  const p1 = String((document.getElementById("m-pin-new") && document.getElementById("m-pin-new").value) || "").trim();
  const p2 = String((document.getElementById("m-pin-confirm") && document.getElementById("m-pin-confirm").value) || "").trim();
  if (p1.length < 4 || p1.length > 8) return showToast("PIN 碼須為 4～8 位", true);
  if (p1 !== p2) return showToast("兩次輸入的 PIN 碼不一致", true);
  google.script.run.withSuccessHandler(function (r) {
    if (r && r.ok) {
      _hasPrivatePin = true;
      if (_offlineSnap) { _offlineSnap.has_private_pin = true; try { localStorage.setItem(OFFLINE_KEY, JSON.stringify(_offlineSnap)); } catch (_) {} }
      showToast("✅ PIN 碼設定完成，正在解鎖私密簽名...");
      _fetchPrivateWithPin(p1);
    } else {
      showToast((r && r.error) || "設定失敗", true);
    }
  }).withFailureHandler(function (e) { showToast("設定失敗：" + e, true); }).mobileSetPrivatePin(p1, cur);
}

function submitUnlockPrivatePin() {
  const pin = String((document.getElementById("m-pin-input") && document.getElementById("m-pin-input").value) || "").trim();
  if (!pin) return showToast("請輸入 PIN 碼", true);
  const btn = document.getElementById("btn-pin-unlock");
  if (btn) { btn.disabled = true; btn.textContent = "⏳ 驗證中..."; }
  _fetchPrivateWithPin(pin, function () {
    if (btn) { btn.disabled = false; btn.textContent = "🔓 驗證並載入私密簽名"; }
  });
}

function _fetchPrivateWithPin(pin, onFinally) {
  google.script.run.withSuccessHandler(function (r) {
    if (typeof onFinally === "function") onFinally();
    if (r && r.ok) {
      _privSigMem = Array.isArray(r.items) ? r.items : [];
      _privUnlocked = true;
      updatePrivacyUiBadges();
      closeSheet();
      if (_mTab === "col") renderMobileCollection();
      showToast("🔓 已載入 " + _privSigMem.length + " 筆私密簽名（僅暫存本次記憶體）");
    } else if (r && r.needs_setup) {
      _hasPrivatePin = false;
      openPrivacyPinSheet();
    } else {
      showToast((r && r.error) || "PIN 碼驗證失敗", true);
    }
  }).withFailureHandler(function (e) {
    if (typeof onFinally === "function") onFinally();
    showToast("驗證失敗：" + e, true);
  }).mobileFetchPrivateSignatures(pin);
}

// ==================== 分頁切換與設定抽屜 ====================
function switchMobileTab(t) {
  _mTab = t;
  ["pur", "scan", "wl", "col", "more"].forEach(function (k) {
    const b = document.getElementById("mtab-" + k);
    const p = document.getElementById("mpanel-" + k);
    if (b) b.className = "bnav-btn" + (t === k ? " on" : "");
    if (p) p.style.display = (t === k ? "block" : "none");
  });
  updateBasketBar();
  if (t === "pur") renderMobilePurchased();
  if (t === "wl") renderMobileWishlists();
  if (t === "col") renderMobileCollection();
  if (t === "more") renderMobileMore();
}

const _MOBILE_VALID_STYLES = ["eslite", "linear", "bookwalker", "gallery", "soft_mist", "warm_paper", "kyoto_moss", "midnight_study", "vintage_library", "sakura_washi", "cyber_neon"];
const _MOBILE_THEME_CARDS = [
  { id: "soft_mist", name: "🌊 霧灰藍", sw: ["#f2f4f7", "#3b5b8c", "#0f1520"] },
  { id: "eslite", name: "🏛️ 誠品書店", sw: ["#f6f3ec", "#935f1a", "#11100f"] },
  { id: "warm_paper", name: "📜 溫潤紙感", sw: ["#f7f4ee", "#a85030", "#171412"] },
  { id: "kyoto_moss", name: "🍵 京都松綠", sw: ["#fafafa", "#2f5d50", "#0e1512"] },
  { id: "midnight_study", name: "🕯️ 深夜書房", sw: ["#14161a", "#d9a05b", "#f3f1ec"] },
  { id: "vintage_library", name: "🏰 復古圖書館", sw: ["#16110e", "#c99a45", "#7a2e2e"] },
  { id: "sakura_washi", name: "🌸 櫻花和紙", sw: ["#fdf7f9", "#b8336a", "#171118"] },
  { id: "cyber_neon", name: "⚡ 賽博霓虹", sw: ["#080a14", "#00d4ee", "#f43f9e"] },
  { id: "linear", name: "⬛ Linear", sw: ["#0a0b0e", "#5e6ad2", "#f7f8fa"] },
  { id: "bookwalker", name: "🛍️ 書城電商", sw: ["#f3f8fc", "#0068d9", "#0b111c"] },
  { id: "gallery", name: "🌸 和風畫廊", sw: ["#120f17", "#f472b6", "#fdf7fa"] }
];
function setMobileThemeStyle(st, fromManual) {
  const v = _MOBILE_VALID_STYLES.indexOf(st) >= 0 ? st : "eslite";
  document.documentElement.setAttribute("data-style", v);
  try {
    localStorage.setItem("bt_mobile_style", v);
    if (fromManual) localStorage.setItem("bt_mob_follow_desktop_v1", "0");
  } catch (_) {}
  if (fromManual) openSettingsSheet();
}

function toggleMobileFollowDesktop() {
  const cur = (localStorage.getItem("bt_mob_follow_desktop_v1") !== "0");
  const next = !cur;
  try { localStorage.setItem("bt_mob_follow_desktop_v1", next ? "1" : "0"); } catch (_) {}
  if (next && _offlineSnap && _offlineSnap.ui_prefs) {
    applySnapToMem(_offlineSnap);
    showToast("☁️ 已開啟跟隨電腦端風格與書架設定");
  } else {
    showToast(next ? "☁️ 已開啟自動跟隨電腦端風格" : "📱 已切換為手機獨立自訂風格");
  }
  if (_mTab === "pur") renderMobilePurchased();
  openSettingsSheet();
}

function setMobileThemeModeDirect(mode) {
  const isLight = (mode === "light");
  if (isLight) {
    document.documentElement.setAttribute("data-theme", "light");
    try { localStorage.setItem("bt_mobile_theme", "light"); } catch (_) {}
  } else {
    document.documentElement.removeAttribute("data-theme");
    try { localStorage.setItem("bt_mobile_theme", "dark"); } catch (_) {}
  }
  try { localStorage.setItem("bt_mob_follow_desktop_v1", "0"); } catch (_) {}
  openSettingsSheet();
}

function toggleMobileDarkLight() {
  const isL = document.documentElement.getAttribute("data-theme") === "light";
  setMobileThemeModeDirect(isL ? "dark" : "light");
}

function openSettingsSheet() {
  const curStyle = document.documentElement.getAttribute("data-style") || "eslite";
  const isL = document.documentElement.getAttribute("data-theme") === "light";
  const followDk = (localStorage.getItem("bt_mob_follow_desktop_v1") !== "0");
  const themeGridHtml = "<div class='m-theme-grid'>" + _MOBILE_THEME_CARDS.map(function (th) {
    const sw = th.sw.map(function (c) { return "<span class='m-swatch' style='background:" + c + ";'></span>"; }).join("");
    return "<button type='button' class='m-theme-card" + (curStyle === th.id ? " on" : "") + "' onclick=\"setMobileThemeStyle('" + th.id + "',true)\">" +
      "<strong style='font-size:.78rem;'>" + esc(th.name) + "</strong>" +
      "<span class='m-swatches'>" + sw + "</span></button>";
  }).join("") + "</div>";
  openSheet("⚙️ 外觀風格與系統設定",
    "<div class='item' style='margin-top:0;margin-bottom:10px;display:flex;align-items:center;justify-content:space-between;gap:8px;'>" +
      "<div><strong style='font-size:.82rem;'>☁️ 自動跟隨電腦端風格</strong><div class='meta' style='margin-top:1px;'>電腦切換主題或深淺時，同步後手機自動跟上</div></div>" +
      "<button type='button' class='btn btn-sm " + (followDk ? "btn-pri" : "btn-gray") + "' style='min-height:36px;flex-shrink:0;' onclick='toggleMobileFollowDesktop()'>" + (followDk ? "已開啟" : "手機自訂") + "</button>" +
    "</div>" +
    "<div class='m-sheet-grid'>" +
      "<button type='button' class='m-sheet-btn" + (!isL ? " on" : "") + "' onclick=\"setMobileThemeModeDirect('dark')\">🌙 深色模式</button>" +
      "<button type='button' class='m-sheet-btn" + (isL ? " on" : "") + "' onclick=\"setMobileThemeModeDirect('light')\">☀️ 淺色模式</button>" +
    "</div>" +
    "<label class='flbl'>🎨 11 套旗艦風格主題（點擊色票即時預覽）</label>" +
    themeGridHtml +
    "<select id='m-style-sel' style='display:none;' onchange='setMobileThemeStyle(this.value,true)'>" +
      _MOBILE_THEME_CARDS.map(function (th) {
        return "<option value='" + th.id + "'" + (curStyle === th.id ? " selected" : "") + ">" + esc(th.name) + "</option>";
      }).join("") +
    "</select>" +
    "<label class='flbl'>💾 本機封面快取上限（MB）</label>" +
    "<input id='m-cov-maxmb' type='number' min='10' max='500' value='" + esc(localStorage.getItem("bt_mob_cov_maxmb") || "80") + "' onchange=\"try{localStorage.setItem('bt_mob_cov_maxmb',this.value||'80');}catch(_){}\" />" +
    "<div class='stack'>" +
      "<button type='button' class='btn btn-gray' style='min-height:42px;' onclick=\"_showCovers=!_showCovers;try{localStorage.setItem(COV_SHOW_KEY,_showCovers?'1':'0');}catch(_){} showToast(_showCovers?'🖼️ 已開啟書架封面':'🚫 已隱藏書架封面'); if(_mTab==='pur')renderMobilePurchased(); openSettingsSheet();\">" + (_showCovers ? "🖼️ 書架封面：開啟中（點此關閉）" : "🖼️ 書架封面：關閉中（點此開啟）") + "</button>" +
      "<button type='button' class='btn btn-amber' onclick='openPrivacyPinSheet()'>" + (_hasPrivatePin ? "🔐 檢視／解鎖私密簽名（PIN）" : "🔐 設定私密簽名查詢 PIN 碼") + "</button>" +
      (_hasPrivatePin ? "<button type='button' class='btn btn-gray' onclick='openChangePinSheet()'>🔑 變更私密 PIN 碼</button>" : "") +
      "<button type='button' class='btn btn-blue' onclick='closeSheet();syncOfflineCache(true,null,true)'>☁️ 強制從 Google 試算表全量重新同步</button>" +
    "</div>" +
    "<div class='meta' style='margin-top:10px;text-align:center;'>上次同步：" + esc((_offlineSnap && _offlineSnap.synced_at) || "尚未同步") + "｜已購 " + _purData.length + "・待購 " + (_wlData.physical.length + _wlData.ebook.length) + "・創作人 " + _personsData.length + "・公開簽名 " + _pubSigsData.length + "</div>"
  );
}

function openChangePinSheet() {
  openSheet("🔑 變更私密 PIN 碼",
    "<label class='flbl'>目前 PIN 碼</label><input id='m-pin-cur' type='password' inputmode='numeric' maxlength='8' />" +
    "<label class='flbl'>新 PIN 碼（4～8 位）</label><input id='m-pin-new' type='password' inputmode='numeric' maxlength='8' />" +
    "<label class='flbl'>確認新 PIN 碼</label><input id='m-pin-confirm' type='password' inputmode='numeric' maxlength='8' />" +
    "<button type='button' class='btn btn-pri' style='width:100%;' onclick='submitSetPrivatePin(true)'>💾 儲存新 PIN 碼</button>"
  );
}

// ==================== 統一手機端滾輪自動展開引擎（與電腦端對齊） ====================
const _mobAutoObservers = {};
function setupMobileAutoLoad(key, sentinelEl, onLoadMore) {
  if (_mobAutoObservers[key]) {
    try { _mobAutoObservers[key].disconnect(); } catch (_) {}
    delete _mobAutoObservers[key];
  }
  if (!sentinelEl || typeof IntersectionObserver === "undefined") return;
  let fired = false;
  const obs = new IntersectionObserver(function (entries) {
    if (fired) return;
    for (let i = 0; i < entries.length; i++) {
      if (entries[i].isIntersecting) {
        fired = true;
        obs.disconnect();
        delete _mobAutoObservers[key];
        requestAnimationFrame(function () { onLoadMore(); });
        break;
      }
    }
  }, { root: null, rootMargin: "280px 0px", threshold: 0.01 });
  obs.observe(sentinelEl);
  _mobAutoObservers[key] = obs;
}
