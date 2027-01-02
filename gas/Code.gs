/**
 * BookTracker 追書小幫手 - Google Apps Script 橋接腳本（v5.0.24）
 * ============================================================
 * v5.0.24 升級重點（徹底修復手機版「🛍️ 入手書封月曆」看不到歷史已購書之日期正規化 Bug）：
 * 1. 修復 mobileGetWishlists() 讀取 _BookTracker手機精簡索引 購買日期（v[10]）未經 normalizeDateJs_() 導致 Google Sheets Date 物件變成英文長字串、手機入手月曆與日期排序全數比對失敗的問題；並於 rebuildMobileIndexIfStale_() 對第 10、11 日期欄強制鎖定純文字格式 @。
 * 2. 手機端同步新增 normalizeMobileIsoDate() 離線快取自癒解析與智慧日期排序（真實 YYYY-MM-DD 日期優先於「舊表匯入」文字），並於入手月曆透明顯示未記具體日期之舊表冊數。
 * 3. 完整保留 v5.0.23 Telegram 原生互動主選單（近期發售 5 段天數含翻頁、待購 5×5、新書 4×4×4 含未來預購）、群組相容、Holmes 誠品 API、11 套主題與 8 張隱藏備份表。
 *
 * 更新部署方式：
 * 1. 全選貼上覆蓋 Code.gs 並按 Ctrl+S 儲存。
 * 2. 右上角「部署」->「管理部署作業」-> 鉛筆編輯 -> 版本選「新版本」->「部署」（原 /exec 網址不變！）。
 */

const GAS_VERSION = "5.0.24";
const API_TOKEN = "";
// （選填）若需啟用 Google Custom Search API 作為最後一層搜尋備援，請填入 API Key 與搜尋引擎 ID（留空即不啟用）
const GOOGLE_CSE_API_KEY = "";
const GOOGLE_CSE_CX = "";

const PROP_SHEET_REVISION = "bt_sheet_revision";
const PROP_MOBILE_INDEX_REV = "bt_mobile_index_rev";
const PROP_SHEET_PROTECTION_ON = "bt_sheet_protection_on";
const PROP_MOBILE_PRIV_PIN_HASH = "bt_mobile_private_pin_hash";
const PROP_TG_TOKEN = "bt_tg_bot_token";
const PROP_TG_ALLOWED_CHATS = "bt_tg_allowed_chat_ids";
const PROP_TG_SECRET = "bt_tg_webhook_secret";
const PROP_TG_SCANNER_URL = "bt_tg_scanner_url";
const PROP_TG_DISPLAY_PREFS = "bt_tg_display_prefs";

function getSheetRevision_() {
  try {
    const raw = PropertiesService.getDocumentProperties().getProperty(PROP_SHEET_REVISION);
    const n = parseInt(raw || "1", 10);
    return (!isNaN(n) && n > 0) ? n : 1;
  } catch (_) {
    return 1;
  }
}

function bumpSheetRevision_() {
  try {
    const props = PropertiesService.getDocumentProperties();
    const cur = parseInt(props.getProperty(PROP_SHEET_REVISION) || "1", 10);
    const next = (!isNaN(cur) && cur > 0) ? (cur + 1) : 2;
    props.setProperty(PROP_SHEET_REVISION, String(next));
    return next;
  } catch (_) {
    return 1;
  }
}

const SHEET_WISHLIST = "待購買清單";
const SHEET_EBOOK_WISHLIST = "電子書待購買清單";
const SHEET_PURCHASED = "已購買清單(新)";
const SHEET_TRACKED = "追蹤系列";
const SHEET_DOUJIN_CIRCLES = "同人社團";
const SHEET_SIGNATURES_PUBLIC = "簽名收藏";
const SHEET_SIGNATURES_PRIVATE = "_簽名收藏_私密";
const SHEET_CATEGORY_OVERRIDES = "_分類覆寫";
const SHEET_SERIES_RELATIONS = "_系列關係";
const SHEET_DECISIONS = "_決策紀錄";
const SHEET_SOURCE_LINKS = "_來源指紋";
const SHEET_PERSONS = "創作人主檔";
const SHEET_PERSON_EXTERNAL_IDS = "_人物外部ID";
const SHEET_SETTINGS_BACKUP = "_BookTracker設定備份";
const SHEET_SYNC_LOG = "_BookTracker同步日誌";
const SHEET_CLOUD_ROLLBACK = "_BookTracker雲端回滾庫";
const SHEET_MOBILE_INDEX = "_BookTracker手機精簡索引";

const HIDDEN_SYSTEM_SHEETS_ = {
  "_BookTracker設定備份": true,
  "_BookTracker同步日誌": true,
  "_BookTracker雲端回滾庫": true,
  "_BookTracker手機精簡索引": true,
  "_簽名收藏_私密": true,
  "_分類覆寫": true,
  "_系列關係": true,
  "_決策紀錄": true,
  "_來源指紋": true,
  "_人物外部ID": true
};

function isHiddenSystemSheet_(name) {
  return !!HIDDEN_SYSTEM_SHEETS_[String(name || "").trim()];
}

const LEGACY_UNBOUGHT_SHEET = "未購買";
const LEGACY_BOUGHT_SHEET = "已購買";
const LEGACY_MISSING_SHEET = "沒買待補，缺太多";
const LEGACY_EXTRA_SHEET = "工作表9";

// 標準 29 欄結構（A–AC：M 欄備註純個人文字＋完讀／活動結構化標籤，N–T 獨立屬性欄，U=ISBN，V=辨識鍵，W=系統ID，X=獨立系列名，Y=簽名書，Z=完結，AA=繪師，AB=作品群組，AC=閱讀心得）
const WISHLIST_HEADERS = [
  "已購買", "書名", "集數", "版本",
  "作者", "出版社", "出版日", "定價", "優惠價",
  "書店來源", "連結", "加入日期", "備註",
  "載體類型", "閱讀進度", "個人評分", "書櫃位置", "書況", "借閱狀態", "社團",
  "ISBN", "辨識鍵", "系統ID", "系列名", "簽名書", "完結", "繪師", "作品群組", "閱讀心得"
];

const PURCHASED_HEADERS = [
  "購買日期", "書名", "集數", "版本",
  "作者", "出版社", "出版日", "定價", "優惠價",
  "書店來源", "連結", "加入日期", "備註",
  "載體類型", "閱讀進度", "個人評分", "書櫃位置", "書況", "借閱狀態", "社團",
  "ISBN", "辨識鍵", "系統ID", "系列名", "簽名書", "完結", "繪師", "作品群組", "閱讀心得"
];

const TRACKED_HEADERS = [
  "啟用追蹤", "系列名", "目前最高集數", "追蹤來源",
  "待買冊數", "已買冊數", "最新更新日", "備註", "已合併舊名稱", "作品群組"
];

const DOUJIN_CIRCLES_HEADERS = [
  "啟用新刊通知", "社團名稱", "關聯繪師／作者",
  "Melonbooks ID", "虎之穴 ID", "簽名本關注",
  "Pixiv", "X(Twitter)", "官網", "備註", "最後巡檢時間", "社團ID"
];

const SIGNATURES_HEADERS = [
  "簽名ID", "簽名物品", "物品類型", "簽名者", "身分", "簽名形式",
  "上款", "取得管道", "活動名稱", "取得日期", "保存位置", "品況",
  "關聯書籍ID", "購入價", "估值", "備註"
];

const CATEGORY_OVERRIDES_HEADERS = ["scope", "target_key", "value", "updated_at"];
const SERIES_RELATIONS_HEADERS = ["series_key", "series_name", "group_name", "relation_type", "sort_order", "canonical_series_key", "tracking_status", "reviewed", "updated_at"];
const DECISIONS_HEADERS = ["decision_key", "decision_type", "title_hash", "payload_json", "decided_at"];
const SOURCE_LINKS_HEADERS = ["record_id", "source_type", "source_key", "source_url", "media_type", "is_tombstone", "merged_from_record_id", "created_at"];
const PERSONS_HEADERS = [
  "person_id", "display_name", "roles_json", "aliases_json", "affiliation", "links_json", "note",
  "is_favorite", "favorite_group", "is_supporting", "support_platforms_json", "avatar_media", "banner_media", "updated_at"
];
const PERSON_EXTERNAL_IDS_HEADERS = ["person_id", "platform", "external_id", "profile_url", "display_label", "updated_at"];

const SYNC_LOG_HEADERS = [
  "版本號", "時間", "來源", "op_id", "動作", "分頁", "系統ID", "書名", "變更JSON"
];

const CLOUD_ROLLBACK_HEADERS = [
  "時間", "來源", "動作", "分頁", "系統ID", "書名", "原列JSON"
];

const MOBILE_INDEX_HEADERS = [
  "分類", "分頁", "系統ID", "辨識鍵", "書名", "集數", "版本",
  "作者", "出版社", "出版日", "購買日期", "定價", "優惠價",
  "載體類型", "閱讀進度", "個人評分", "書櫃位置", "書況", "借閱狀態", "社團",
  "ISBN", "備註", "封面網址", "系列名", "書店來源", "簽名書", "完結", "繪師", "作品群組", "閱讀心得"
];

const COL_NOTE = 12;    // M 欄（純個人備註）
const COL_MEDIA = 13;   // N 欄（載體類型：實體書 / 電子書 / 實體+電子）
const COL_READ = 14;    // O 欄（閱讀進度：未看 / 閱讀中 / 已讀）
const COL_RATING = 15;  // P 欄（個人評分：v5.0.9 支援 0.5~5.0 半星評分）
const COL_LOC = 16;     // Q 欄（書櫃位置）
const COL_COND = 17;    // R 欄（書況）
const COL_LOAN = 18;    // S 欄（借閱狀態：對象 | YYYY-MM-DD）
const COL_CIRCLE = 19;  // T 欄（社團）
const COL_ISBN = 20;    // U 欄（ISBN）
const COL_KEY = 21;     // V 欄（辨識鍵）
const COL_REC_ID = 22;  // W 欄（不可變系統ID）
const COL_SERIES = 23;  // X 欄（v4.4.0 獨立系列名，與書名完全分離）
const COL_SIGNED = 24;  // Y 欄（v4.9.0 獨立簽名書專用欄："是" 或 ""）
const COL_COMPLETED = 25; // Z 欄（v4.10.0 獨立完結標記專用欄："是" 或 ""）
const COL_ILLUSTRATOR = 26; // AA 欄（v4.13.0 獨立繪師／插畫專用欄）
const COL_WORK_GROUP = 27;  // AB 欄（v4.14.0 作品群組專用欄）
const COL_READING_NOTE = 28; // AC 欄（v5.0.9 獨立閱讀心得／書摘專用欄）

function normalizeSignedJs_(raw) {
  if (raw === true || raw === 1) return "是";
  const s = String(raw || "").trim().toLowerCase();
  if (!s) return "";
  if (s === "是" || s === "true" || s === "1" || s === "yes" || s === "y" || s === "簽名" || s === "簽名書") return "是";
  return "";
}

function normalizeCompletedJs_(raw) {
  if (raw === true || raw === 1) return "是";
  const s = String(raw || "").trim().toLowerCase();
  if (!s) return "";
  if (s === "是" || s === "true" || s === "1" || s === "yes" || s === "y" || s === "完" || s === "完結" || s === "全") return "是";
  return "";
}

function isFinalVolumeTitleJs_(title) {
  const s = String(title || "").normalize("NFKC").trim();
  if (!s) return false;
  return /(?:\(\s*\d+\s*\)\s*完|\(\s*\d+\s*完\s*\)|\d+\s*完(?:\s|$|【|\[|\()|\(\s*完\s*\)|【\s*完\s*】|\[\s*完\s*\]|\(\s*全\s*\)|【\s*全\s*】|\[\s*全\s*\]|全[一1][冊册卷]|\bEND\b|完結|最終卷|最終回)/i.test(s);
}

function stripTrackedNoteTagsJs_(rawNote) {
  return String(rawNote || "")
    .replace(/\s*\[已合併:[^\]]*\]/g, "")
    .replace(/\s*\[已巡視\]/g, "")
    .trim();
}

function extractSeriesNameGas_(title) {
  let s = String(title || "").normalize("NFKC").trim();
  if (!s) return "";
  // 先移除括號內的集數／版本／完／全標籤
  s = s.replace(/[\(\[（【][^)\]）】]*(?:限定|特裝|首刷|附錄|附書卡|典藏|愛藏|完結|END|完|全|\d+)[^)\]）】]*[\)\]）】]/gi, " ");
  // 再移除括號外尾端的版本／附錄／書卡字樣（例如：Unnamed Memory 無名記憶 (01) 首刷附錄版）
  s = s.replace(/\s*(?:首刷附錄版|首刷限定版|首刷特典版|特裝版|限定版|豪華限定版|完全版|愛藏版|典藏版|附書卡|附特典|附小冊子|附書籤|電子書|小說版|漫畫版|輕小說|小說)\s*$/gi, " ");
  // 移除尾端集數（第X集／Vol.X／純數字／羅馬數字）
  s = s.replace(/\s*(?:第?\s*\d+(?:\.\d+)?\s*[集冊卷話]?|Vol\.?\s*\d+(?:\.\d+)?|[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ]+)\s*(?:完|全|END)?\s*$/gi, "");
  s = s.replace(/[\s\-–—~～:：/]+$/, "").replace(/\s+/g, " ").trim();
  return s || String(title || "").trim();
}

function generateRecordIdJs_() {
  try {
    return "bt_" + Utilities.getUuid().replace(/-/g, "").slice(0, 12);
  } catch (_) {
    return "bt_" + String(Date.now().toString(16)) + Math.floor(Math.random() * 65536).toString(16);
  }
}

function normalizeMediaTypeJs_(raw, fallback) {
  const s = String(raw || "").trim();
  const low = s.toLowerCase();
  if (s === "實體+電子" || s === "雙版本" || s === "雙版" || low === "dual" || low === "both" || low === "physical+ebook") return "實體+電子";
  if (s === "電子書" || s === "電子" || low === "ebook") return "電子書";
  if (s === "實體書" || s === "實體" || low === "physical") return "實體書";
  return fallback || "";
}

function mergeMediaTypeJs_(existingMedia, incomingMedia) {
  const a = normalizeMediaTypeJs_(existingMedia, "");
  const b = normalizeMediaTypeJs_(incomingMedia, "");
  if (a === "實體+電子" || b === "實體+電子") return "實體+電子";
  if ((a === "實體書" && b === "電子書") || (a === "電子書" && b === "實體書")) return "實體+電子";
  return a || b || "實體書";
}

function baseVolKeyFromKeyJs_(key) {
  const s = String(key || "").trim();
  if (!s) return "";
  const idx = s.lastIndexOf("::");
  if (idx > 0) {
    const tail = s.slice(idx + 2).toLowerCase();
    if (tail === "normal" || tail === "special") return s.slice(0, idx);
  }
  return s;
}

function normTitleDenseGas_(title) {
  return String(title || "")
    .normalize("NFKC")
    .toLowerCase()
    .replace(/[\s\u3000\-－_~～!！?？:：()（）\[\]【】「」『』\/／・.。、,，]+/g, "");
}

function normalizeRatingJs_(raw) {
  // v5.0.9：支援 0.5～5.0 半星評分（整數回傳整數，半星回傳一位小數，向下相容 1～5）
  if (raw === null || raw === undefined || raw === "") return "";
  const cleaned = String(raw).replace(/[★☆\s]/g, "");
  const n = parseFloat(cleaned);
  if (isNaN(n) || n <= 0) return "";
  const clamped = Math.max(0.5, Math.min(5.0, Math.round(n * 2) / 2));
  return clamped;
}

/**
 * 將舊版 15 欄「備註」中的結構化標籤拆出至獨立欄位，並回傳 100% 純個人備註
 */
function parseLegacyNoteTagsJs_(rawNote) {
  let s = String(rawNote || "");
  let mediaType = "";
  let readStatus = "";
  let rating = "";
  let location = "";
  let condition = "";
  let loanStatus = "";

  if (/\[電子書\]/.test(s)) {
    mediaType = "電子書";
    s = s.replace(/\[電子書\]\s*/g, "");
  } else if (/\[實體書\]/.test(s)) {
    mediaType = "實體書";
    s = s.replace(/\[實體書\]\s*/g, "");
  }
  const mRead = s.match(/\[(未看|閱讀中|已讀)\]/);
  if (mRead) {
    readStatus = mRead[1];
    s = s.replace(/\[(未看|閱讀中|已讀)\]\s*/g, "");
  }
  const mStar = s.match(/\[★([1-5])\]/);
  if (mStar) {
    rating = parseInt(mStar[1], 10);
    s = s.replace(/\[★[1-5]\]\s*/g, "");
  }
  const mLoc = s.match(/\[櫃:([^\]]+)\]/);
  if (mLoc) {
    location = mLoc[1].trim();
    s = s.replace(/\[櫃:[^\]]+\]\s*/g, "");
  }
  const mCond = s.match(/\[書況:([^\]]+)\]/);
  if (mCond) {
    condition = mCond[1].trim();
    s = s.replace(/\[書況:[^\]]+\]\s*/g, "");
  }
  const mLoan = s.match(/\[借出:([^|\]]+)(?:\|([^\]]*))?\]/);
  if (mLoan) {
    const who = mLoan[1].trim();
    const dt = String(mLoan[2] || "").trim();
    loanStatus = dt ? (who + " | " + dt) : who;
    s = s.replace(/\[借出:[^\]]+\]\s*/g, "");
  }
  const cleanNote = s.replace(/\s+/g, " ").trim();
  return {
    cleanNote: cleanNote,
    mediaType: mediaType,
    readStatus: readStatus,
    rating: rating,
    location: location,
    condition: condition,
    loanStatus: loanStatus
  };
}

const DEFAULT_PHYSICAL_PUBLISHERS = ["東立"];

const PUBLISHER_ALIAS_RULES = [
  ["東立", ["東立"]],
  ["台灣角川", ["台灣角川", "臺灣角川", "角川"]],
  ["青文", ["青文"]],
  ["台灣東販", ["台灣東販", "臺灣東販", "東販"]],
  ["尖端", ["尖端"]],
  ["長鴻", ["長鴻"]],
  ["平心", ["平心"]],
  ["三日月", ["三日月"]],
  ["四季", ["四季"]],
  ["蓋亞", ["蓋亞"]],
  ["威向", ["威向"]],
  ["獨步", ["獨步"]],
  ["皇冠", ["皇冠"]],
  ["春天", ["春天"]],
  ["奇幻基地", ["奇幻基地"]],
  ["大塊文化", ["大塊"]],
  ["臉譜", ["臉譜"]],
  ["時報", ["時報"]],
  ["原動力", ["原動力"]],
  ["知翎", ["知翎"]],
  ["留守番", ["留守番"]],
  ["銘顯", ["銘顯"]],
  ["鮮歡", ["鮮歡"]]
];

const PUBLISHER_SUFFIXES = [
  "出版社股份有限公司", "出版股份有限公司", "文化事業股份有限公司",
  "股份有限公司", "出版社有限公司", "出版有限公司", "有限公司",
  "出版集團", "出版事業", "出版社", "出版", "書版", "書店"
];


function normalizePublisherJs_(raw) {
  if (!raw) return "";
  let s = String(raw).replace(/[\u3000\t\r\n]+/g, " ").trim();
  const up = s.toUpperCase();
  if (!s || up === "未知" || up === "無" || up === "-" || up === "—" ||
      up === "V" || up === "X" || up === "O" || up === "?" || up === "？" ||
      up === "✓" || up === "✔" || up === "TRUE" || up === "FALSE") {
    return "";
  }
  if (s.length === 1 && !/[\u4e00-\u9fff]/.test(s)) return "";
  s = s.replace(/臺灣/g, "台灣");
  for (let i = 0; i < PUBLISHER_ALIAS_RULES.length; i++) {
    const canonical = PUBLISHER_ALIAS_RULES[i][0];
    const aliases = PUBLISHER_ALIAS_RULES[i][1];
    for (let j = 0; j < aliases.length; j++) {
      if (s.indexOf(aliases[j]) >= 0) return canonical;
    }
  }
  for (let i = 0; i < PUBLISHER_SUFFIXES.length; i++) {
    const suf = PUBLISHER_SUFFIXES[i];
    if (s.length > suf.length && s.slice(-suf.length) === suf) {
      s = s.slice(0, -suf.length).trim();
    }
  }
  return s;
}


function normalizeIsbnJs_(raw) {
  if (raw === null || raw === undefined || raw === "") return "";
  const cleaned = String(raw).replace(/[^0-9Xx]/g, "").toUpperCase();
  return (cleaned.length === 10 || cleaned.length === 13) ? cleaned : "";
}


function normalizeDateJs_(raw) {
  if (raw === null || raw === undefined || raw === "") return "";
  if (raw instanceof Date && !isNaN(raw.getTime())) {
    return Utilities.formatDate(raw, Session.getScriptTimeZone(), "yyyy-MM-dd");
  }
  const s = String(raw).trim();
  if (!s) return "";
  const m = s.match(/(20\d{2}|19\d{2})[-/年](\d{1,2})[-/月](\d{1,2})/);
  if (m) {
    const mm = ("0" + parseInt(m[2], 10)).slice(-2);
    const dd = ("0" + parseInt(m[3], 10)).slice(-2);
    return m[1] + "-" + mm + "-" + dd;
  }
  const mUs = s.match(/^(\d{1,2})\/(\d{1,2})\/(20\d{2}|19\d{2})(?:\s|$)/);
  if (mUs) {
    const mmUs = ("0" + parseInt(mUs[1], 10)).slice(-2);
    const ddUs = ("0" + parseInt(mUs[2], 10)).slice(-2);
    return mUs[3] + "-" + mmUs + "-" + ddUs;
  }
  if (/^[A-Za-z]{3}\s+[A-Za-z]{3}\s+\d{1,2}\s+\d{4}/.test(s)) {
    const d = new Date(s);
    if (!isNaN(d.getTime())) {
      return Utilities.formatDate(d, Session.getScriptTimeZone(), "yyyy-MM-dd");
    }
  }
  return s;
}


function dateToSheetSerial_(yr, mon1, day) {
  const targetUtc = Date.UTC(yr, mon1 - 1, day);
  const epochUtc = Date.UTC(1899, 11, 30);
  return Math.round((targetUtc - epochUtc) / 86400000);
}


function normalizePriceJs_(raw) {
  if (raw === null || raw === undefined || raw === "") return "";
  if (typeof raw === "number") {
    return raw > 0 ? Math.round(raw) : "";
  }
  if (raw instanceof Date && !isNaN(raw.getTime())) {
    const tz = Session.getScriptTimeZone();
    const ymd = Utilities.formatDate(raw, tz, "yyyy-MM-dd").split("-");
    const yr = parseInt(ymd[0], 10);
    if (yr >= 1899 && yr <= 1930) {
      const days = dateToSheetSerial_(yr, parseInt(ymd[1], 10), parseInt(ymd[2], 10));
      return days > 0 ? days : "";
    }
    return "";
  }
  const s = String(raw).trim();
  const mDate = s.match(/^(19[0-2]\d)[-/](\d{1,2})[-/](\d{1,2})$/);
  if (mDate) {
    const days = dateToSheetSerial_(parseInt(mDate[1], 10), parseInt(mDate[2], 10), parseInt(mDate[3], 10));
    return days > 0 ? days : "";
  }
  if (/^[A-Za-z]{3}\s+[A-Za-z]{3}\s+\d{1,2}\s+19[0-2]\d/.test(s)) {
    const d = new Date(s);
    if (!isNaN(d.getTime())) {
      const ymd = Utilities.formatDate(d, Session.getScriptTimeZone(), "yyyy-MM-dd").split("-");
      const days = dateToSheetSerial_(parseInt(ymd[0], 10), parseInt(ymd[1], 10), parseInt(ymd[2], 10));
      return days > 0 ? days : "";
    }
  }
  const num = parseInt(s.replace(/[^\d]/g, ""), 10);
  return (!isNaN(num) && num > 0) ? num : "";
}


/**
 * 強制設定 23 欄正確儲存格格式（定價／優惠價／個人評分為整數 "0"、ISBN／辨識鍵／系統ID 與日期為純文字 "@"）
 */
function apply23ColFormats_(sheet, numRows, isPurchased) {
  if (!sheet || numRows <= 0) return;
  if (isPurchased) {
    sheet.getRange(2, 1, numRows, 1).setNumberFormat("@"); // A: 購買日期
  }
  sheet.getRange(2, 3, numRows, 1).setNumberFormat("@");   // C: 集數
  sheet.getRange(2, 7, numRows, 1).setNumberFormat("@");   // G: 出版日
  sheet.getRange(2, 8, numRows, 2).setNumberFormat("0");   // H–I: 定價 & 優惠價
  sheet.getRange(2, 12, numRows, 1).setNumberFormat("@");  // L: 加入日期
  sheet.getRange(2, 16, numRows, 1).setNumberFormat("0");  // P: 個人評分
  sheet.getRange(2, 21, numRows, 7).setNumberFormat("@");  // U–AA: ISBN / 辨識鍵 / 系統ID / 系列名 / 簽名書 / 完結 / 繪師
}

function apply15ColFormats_(sheet, numRows, isPurchased) {
  return apply23ColFormats_(sheet, numRows, isPurchased);
}


/**
 * v3.0.5 / v4.0.0：安全覆寫分頁資料列（「先寫入新資料、最後只清除尾巴多餘列」— 永遠不先把整張表清空！）
 */
function safeRewriteSheetRows_(sheet, colCount, rows, isWishlist, apply23Col) {
  const oldNum = Math.max(0, sheet.getLastRow() - 1);
  const newNum = Array.isArray(rows) ? rows.length : 0;
  if (newNum > 0) {
    if (apply23Col !== false) {
      apply23ColFormats_(sheet, newNum, !isWishlist);
    }
    sheet.getRange(2, 1, newNum, colCount).setValues(rows);
    if (isWishlist) {
      sheet.getRange(2, 1, newNum, 1).insertCheckboxes();
    }
  }
  if (oldNum > newNum) {
    const tailStart = 2 + newNum;
    const tailCount = oldNum - newNum;
    sheet.getRange(tailStart, 1, tailCount, colCount).clearContent();
    if (isWishlist) {
      sheet.getRange(tailStart, 1, tailCount, 1).removeCheckboxes();
    }
  }
}


function isPhysicalPublisherJs_(pub, physicalPublishers, ebookPublishers, defaultTarget) {
  const list = Array.isArray(physicalPublishers) ? physicalPublishers : DEFAULT_PHYSICAL_PUBLISHERS;
  const ebList = Array.isArray(ebookPublishers) ? ebookPublishers : [];
  const norm = normalizePublisherJs_(pub);
  if (norm) {
    for (let i = 0; i < list.length; i++) {
      if (normalizePublisherJs_(list[i]) === norm) return true;
    }
    for (let j = 0; j < ebList.length; j++) {
      if (normalizePublisherJs_(ebList[j]) === norm) return false;
    }
  }
  return String(defaultTarget || "ebook").toLowerCase() === "physical";
}


function onOpen() {
  SpreadsheetApp.getUi()
    .createMenu("📚 追書小幫手")
    .addItem("初始化／升級標準分頁（v4.0 23欄，不動舊資料）", "menuInitSheets")
    .addItem("刷新並修正表單（23欄對齊・統出版社・自動分流）", "menuRefreshAndFix")
    .addItem("將已勾選書籍轉移至「已購買清單(新)」", "menuTransferPurchased")
    .addItem("重新依集數排序（由小至大）", "menuSortSheets")
    .addSeparator()
    .addItem("🔒 啟用分頁保護鎖（待購僅放行 A 欄勾選）", "menuEnableProtection")
    .addItem("🔓 暫時解除分頁保護鎖（允許自由手動編輯）", "menuDisableProtection")
    .addToUi();
}

function menuInitSheets() {
  initStandardSheets_();
  bumpSheetRevision_();
  SpreadsheetApp.getActiveSpreadsheet().toast("已建立／升級標準 23 欄分頁與隱藏保護系統分頁，舊資料完整保留！", "📚 追書小幫手", 5);
}

function menuRefreshAndFix() {
  const rules = getSavedPublisherRules_();
  const res = refreshAndFixSheets_(rules.physical_publishers, rules.ebook_publishers, rules.default_target_sheet, rules.series_target_overrides);
  bumpSheetRevision_();
  SpreadsheetApp.getActiveSpreadsheet().toast(
    "刷新完成！實體待購 " + res.physical_count + " 本、電子書待購 " + res.ebook_count + " 本（已對齊 23 欄）",
    "📚 追書小幫手",
    6
  );
}

function menuTransferPurchased() {
  const count = transferCheckedPurchased_(null, "both");
  if (count > 0) bumpSheetRevision_();
  SpreadsheetApp.getActiveSpreadsheet().toast("已轉移 " + count + " 本書至「" + SHEET_PURCHASED + "」！", "📚 追書小幫手", 5);
}

function menuSortSheets() {
  sortWishlistSheetByName_(SHEET_WISHLIST);
  sortWishlistSheetByName_(SHEET_EBOOK_WISHLIST);
  sortPurchasedSheet_();
  bumpSheetRevision_();
  SpreadsheetApp.getActiveSpreadsheet().toast("已完成所有分頁依集數由小至大排序！", "📚 追書小幫手", 5);
}

function menuEnableProtection() {
  const res = setSheetProtection_(true);
  SpreadsheetApp.getActiveSpreadsheet().toast(
    "🔒 已啟用分頁保護鎖（共保護 " + res.protected_sheets.length + " 張分頁，待購清單 A 欄勾選仍可自由打勾）！",
    "📚 追書小幫手",
    6
  );
}

function menuDisableProtection() {
  const res = setSheetProtection_(false);
  SpreadsheetApp.getActiveSpreadsheet().toast(
    "🔓 已解除 BookTracker 分頁保護鎖（共解除 " + res.unlocked_count + " 個保護規則），現在可自由編輯！",
    "📚 追書小幫手",
    6
  );
}


/**
 * ★ 任何試算表手動編輯皆自動遞增雲端版本戳；若在待購分頁第 1 欄勾選「已購買」則自動轉移至「已購買清單(新)」
 *   並於轉移前自動寫入 `_BookTracker雲端回滾庫` 與 `_BookTracker同步日誌`！
 */
function onEdit(e) {
  try {
    if (!e || !e.range) return;
    const sheet = e.range.getSheet();
    const sheetName = sheet.getName();
    if (isHiddenSystemSheet_(sheetName)) return;
    bumpSheetRevision_();
    if (sheetName !== SHEET_WISHLIST && sheetName !== SHEET_EBOOK_WISHLIST) return;
    if (e.range.getColumn() !== 1) return;
    const row = e.range.getRow();
    if (row <= 1) return;
    if (e.value !== "TRUE" && e.range.getValue() !== true) return;

    const ss = SpreadsheetApp.getActiveSpreadsheet();
    migrateSheetSchemaIfNeeded_(sheet, WISHLIST_HEADERS, true);
    const purchasedSheet = ensureSheet_(ss, SHEET_PURCHASED, PURCHASED_HEADERS, "#14532d");
    migrateSheetSchemaIfNeeded_(purchasedSheet, PURCHASED_HEADERS, false);

    const rowValues = sheet.getRange(row, 1, 1, WISHLIST_HEADERS.length).getValues()[0];
    const title = String(rowValues[1] || "").trim();
    if (!title) return;

    rowValues[5] = normalizePublisherJs_(rowValues[5]);
    rowValues[6] = normalizeDateJs_(rowValues[6]);
    rowValues[7] = normalizePriceJs_(rowValues[7]);
    rowValues[8] = normalizePriceJs_(rowValues[8]);
    rowValues[COL_MEDIA] = (sheetName === SHEET_EBOOK_WISHLIST) ? "電子書" : "實體書";
    rowValues[COL_ISBN] = normalizeIsbnJs_(rowValues[COL_ISBN]);
    if (!String(rowValues[COL_KEY] || "").trim()) rowValues[COL_KEY] = title;
    if (!String(rowValues[COL_REC_ID] || "").trim()) rowValues[COL_REC_ID] = generateRecordIdJs_();

    // 轉移前先寫入雲端回滾快照（誤勾可 1 鍵還原）
    const origObj = rowArrayToObject_(WISHLIST_HEADERS, rowValues);
    appendCloudRollback_("sheet_onEdit", "transfer", sheetName, rowValues[COL_REC_ID], title, origObj);

    const today = Utilities.formatDate(new Date(), Session.getScriptTimeZone(), "yyyy-MM-dd");
    const incMedia = rowValues[COL_MEDIA];
    const incKey = String(rowValues[COL_KEY] || title).trim();
    const incBase = baseVolKeyFromKeyJs_(incKey);
    const incNormT = normTitleDenseGas_(title);
    let upgradedDual = false;
    if (purchasedSheet.getLastRow() > 1) {
      const pCount = purchasedSheet.getLastRow() - 1;
      const pRows = purchasedSheet.getRange(2, 1, pCount, PURCHASED_HEADERS.length).getValues();
      for (let pi = 0; pi < pRows.length; pi++) {
        const pk = String(pRows[pi][COL_KEY] || pRows[pi][1] || "").trim();
        const hit = (pk && pk === incKey) || (incBase && baseVolKeyFromKeyJs_(pk) === incBase) || (incNormT && normTitleDenseGas_(pRows[pi][1]) === incNormT);
        if (hit) {
          const curM = normalizeMediaTypeJs_(pRows[pi][COL_MEDIA], "實體書");
          const mergedM = mergeMediaTypeJs_(curM, incMedia);
          purchasedSheet.getRange(pi + 2, COL_MEDIA + 1).setValue(mergedM);
          rowValues[COL_MEDIA] = mergedM;
          upgradedDual = (mergedM === "實體+電子" && curM !== "實體+電子");
          break;
        }
      }
    }
    if (!upgradedDual && !purchasedSheet.getLastRow()) {
      purchasedSheet.appendRow([today].concat(rowValues.slice(1)));
    } else if (!upgradedDual) {
      // 若原已購表無此書則新增一列；若已存在同載體則僅移除待購避免重複
      const pRows2 = (purchasedSheet.getLastRow() > 1) ? purchasedSheet.getRange(2, 1, purchasedSheet.getLastRow() - 1, PURCHASED_HEADERS.length).getValues() : [];
      const alreadyEx = pRows2.some(function (pr) {
        const pk = String(pr[COL_KEY] || pr[1] || "").trim();
        return (pk && pk === incKey) || (incBase && baseVolKeyFromKeyJs_(pk) === incBase) || (incNormT && normTitleDenseGas_(pr[1]) === incNormT);
      });
      if (!alreadyEx) {
        purchasedSheet.appendRow([today].concat(rowValues.slice(1)));
      }
    }
    sheet.deleteRow(row);
    sortPurchasedSheet_();

    const newRev = bumpSheetRevision_();
    appendSyncLog_("sheet_onEdit", "", "transfer", SHEET_PURCHASED, rowValues[COL_REC_ID], title, {
      from_sheet: sheetName,
      media_type: rowValues[COL_MEDIA],
      purchased_date: today
    }, newRev);

    ss.toast("已自動將《" + title + "》（" + rowValues[COL_MEDIA] + "）轉移至「" + SHEET_PURCHASED + "」！", "📚 追書小幫手", 4);
  } catch (err) {
    Logger.log("onEdit error: " + err);
  }
}


function escapeIcsTextGas_(s) {
  return String(s || "").replace(/\\/g, "\\\\").replace(/;/g, "\\;").replace(/,/g, "\\,").replace(/\r?\n/g, "\\n");
}

function buildIcsCalendarGas_(events) {
  const tz = Session.getScriptTimeZone() || "Asia/Taipei";
  const nowStamp = Utilities.formatDate(new Date(), "UTC", "yyyyMMdd'T'HHmmss'Z'");
  const lines = [
    "BEGIN:VCALENDAR",
    "VERSION:2.0",
    "PRODID:-//BookTracker//v" + GAS_VERSION + "//ZH",
    "CALSCALE:GREGORIAN",
    "METHOD:PUBLISH",
    "X-WR-CALNAME:BookTracker 新書發售行事曆"
  ];
  for (let i = 0; i < events.length; i++) {
    const ev = events[i] || {};
    const dt = normalizeDateJs_(ev.publish_date || ev.date || "");
    if (!/^\d{4}-\d{2}-\d{2}$/.test(dt)) continue;
    const title = String(ev.title || "").trim();
    if (!title) continue;
    const ymd = dt.replace(/-/g, "");
    const dObj = new Date(dt + "T00:00:00Z");
    const nextDay = new Date(dObj.getTime() + 86400000);
    const ymdEnd = Utilities.formatDate(nextDay, "UTC", "yyyyMMdd");
    const pub = String(ev.publisher || "").trim();
    const ed = String(ev.edition || "").trim();
    const url = String(ev.url || "").trim();
    const descParts = [];
    if (pub) descParts.push("出版社：" + pub);
    if (ed) descParts.push("版本：" + ed);
    if (ev.sale_price || ev.list_price) descParts.push("價格：NT$" + (ev.sale_price || ev.list_price));
    if (ev.note) descParts.push("備註：" + ev.note);
    if (url) descParts.push("連結：" + url);
    const uidSeed = (ev.record_id || ev.book_key || title) + "_" + ymd;
    const uid = Utilities.base64EncodeWebSafe(Utilities.computeDigest(Utilities.DigestAlgorithm.MD5, uidSeed)).replace(/=+$/, "") + "@booktracker";
    lines.push("BEGIN:VEVENT");
    lines.push("UID:" + uid);
    lines.push("DTSTAMP:" + nowStamp);
    lines.push("DTSTART;VALUE=DATE:" + ymd);
    lines.push("DTEND;VALUE=DATE:" + ymdEnd);
    lines.push("SUMMARY:📚 " + escapeIcsTextGas_(title + (pub ? (" [" + pub + "]") : "")));
    if (descParts.length) lines.push("DESCRIPTION:" + escapeIcsTextGas_(descParts.join("\n")));
    if (url) lines.push("URL:" + url);
    lines.push("BEGIN:VALARM");
    lines.push("ACTION:DISPLAY");
    lines.push("DESCRIPTION:" + escapeIcsTextGas_("明天發售：《" + title + "》"));
    lines.push("TRIGGER:-PT14H");
    lines.push("END:VALARM");
    lines.push("END:VEVENT");
  }
  lines.push("END:VCALENDAR");
  return lines.join("\r\n") + "\r\n";
}


function doGet(e) {
  const params = (e && e.parameter) ? e.parameter : {};
  const token = params.token || "";
  const page = params.page ? String(params.page).toLowerCase() : "";
  const reqAction = params.action ? String(params.action).toLowerCase() : "";
  if (API_TOKEN && token !== API_TOKEN) {
    if (page === "mobile") {
      return HtmlService.createHtmlOutput("<h2 style='font-family:sans-serif;padding:24px;'>🔒 Token 驗證失敗，請在網址加上 ?page=mobile&token=你的密鑰</h2>");
    }
    return jsonResponse_({ ok: false, error: "Token 驗證失敗" });
  }
  // v4.0.0：原生 .ics 行事曆匯出端點（供 iOS Apple 行事曆一鍵加入單本或自訂批次新書）
  if (reqAction === "ics") {
    const ics = buildIcsCalendarGas_([{
      title: params.title || "",
      date: params.date || "",
      publisher: params.publisher || "",
      edition: params.edition || "",
      sale_price: params.price || "",
      url: params.url || "",
      note: params.note || ""
    }]);
    return ContentService.createTextOutput(ics).setMimeType(ContentService.MimeType.ICAL);
  }
  if (reqAction === "ics_batch") {
    let items = [];
    try {
      if (params.b64) {
        const rawBytes = Utilities.base64DecodeWebSafe(params.b64);
        items = JSON.parse(Utilities.newBlob(rawBytes).getDataAsString("utf-8"));
      } else if (params.items) {
        items = JSON.parse(params.items);
      }
    } catch (_) {
      items = [];
    }
    const ics = buildIcsCalendarGas_(Array.isArray(items) ? items : []);
    return ContentService.createTextOutput(ics).setMimeType(ContentService.MimeType.ICAL);
  }
  if (page === "mobile" || String(params.tab || "").toLowerCase() === "scan") {
    return HtmlService.createHtmlOutput(buildMobileScannerHtml_())
      .setTitle("📚 BookTracker 行動書庫 v" + GAS_VERSION)
      .addMetaTag("viewport", "width=device-width, initial-scale=1, maximum-scale=1, user-scalable=no")
      .setXFrameOptionsMode(HtmlService.XFrameOptionsMode.ALLOWALL);
  }
  if (reqAction === "check_revision") {
    return jsonResponse_({ ok: true, revision: getSheetRevision_(), version: GAS_VERSION });
  }
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  const sheets = ss.getSheets().filter(function (s) {
    return !isHiddenSystemSheet_(s.getName());
  }).map(function (s) {
    return { name: s.getName(), gid: s.getSheetId(), rows: Math.max(0, s.getLastRow() - 1), cols: s.getLastColumn() };
  });
  return jsonResponse_({
    ok: true,
    spreadsheet_name: ss.getName(),
    spreadsheet_url: ss.getUrl(),
    sheets: sheets,
    revision: getSheetRevision_(),
    protection_enabled: isSheetProtectionEnabled_(),
    version: GAS_VERSION
  });
}


const WRITE_ACTIONS_MAP_ = {
  init_sheets: true,
  add_books: true,
  replace_wishlist: true,
  transfer_purchased: true,
  sync_tracked_series: true,
  sync_doujin_circles: true,
  sort_sheets: true,
  refresh_and_fix_sheets: true,
  merge_purchased: true,
  revert_purchased: true,
  delete_books: true,
  batch_delete_books: true,
  batch_normalize_and_delete: true,
  restore_rows: true,
  update_book: true,
  move_wishlist_target: true,
  batch_update_books: true,
  batch_move_wishlist: true,
  save_settings_backup: true,
  apply_sync_batch: true,
  restore_cloud_rollback: true,
  set_sheet_protection: true,
  update_cover_urls: true,
  sync_mobile_newbooks: true,
  reset_purchased_media: true
};


function doPost(e) {
  let docLock = null;
  try {
    const body = JSON.parse((e && e.postData && e.postData.contents) ? e.postData.contents : "{}");
    // v5.0.18：Telegram 24H 雲端 Webhook 專用入口（強制比對 Script Properties 內預存之隨機 tg_secret，fail-closed）
    if (e && e.parameter && String(e.parameter.tg_webhook || "") === "1" && body && body.update_id !== undefined) {
      const sp = PropertiesService.getScriptProperties();
      const expectedSec = String(sp.getProperty(PROP_TG_SECRET) || "").trim();
      const gotSec = String(e.parameter.tg_secret || "").trim();
      if (!expectedSec || gotSec !== expectedSec) {
        return jsonResponse_({ ok: false, error: "invalid_tg_secret" });
      }
      const tgRes = handleTelegramWebhook_(body);
      return jsonResponse_({ ok: true, result: tgRes });
    }
    if (API_TOKEN && body.token !== API_TOKEN) {
      return jsonResponse_({ ok: false, error: "Token 驗證失敗，請確認 config 設定與 GAS 的 API_TOKEN 一致" });
    }

    const action = body.action || "";
    if (WRITE_ACTIONS_MAP_[action]) {
      try {
        docLock = LockService.getDocumentLock();
        if (!docLock.tryLock(25000)) {
          return jsonResponse_({ ok: false, error: "試算表正忙於處理另一筆寫入（可能是手機端或另一視窗），請稍候 3 秒再試" });
        }
      } catch (lockErr) {
        docLock = null;
      }
    }
    if (action === "ping") {
      return doGet({ parameter: { token: body.token || "" } });
    }
    if (action === "check_revision") {
      return jsonResponse_({
        ok: true,
        result: {
          revision: getSheetRevision_(),
          version: GAS_VERSION,
          protection_enabled: isSheetProtectionEnabled_()
        }
      });
    }
    if (action === "init_sheets") {
      const res = initStandardSheets_();
      res.revision = bumpSheetRevision_();
      return jsonResponse_({ ok: true, result: res });
    }
    if (action === "get_legacy_data") {
      return jsonResponse_({ ok: true, result: readLegacySheets_() });
    }
    if (action === "get_state") {
      return jsonResponse_({ ok: true, result: readCurrentState_() });
    }
    if (action === "get_changes_since") {
      return jsonResponse_({ ok: true, result: getChangesSince_(body.since_rev || 0) });
    }
    if (action === "apply_sync_batch") {
      const res = applySyncBatch_(Array.isArray(body.ops) ? body.ops : [], body.source || "desktop");
      return jsonResponse_({ ok: true, result: res });
    }
    if (action === "get_cloud_rollback") {
      return jsonResponse_({ ok: true, result: getCloudRollbackList_(body.limit || 40) });
    }
    if (action === "restore_cloud_rollback") {
      const res = restoreCloudRollback_(body.row_num || 0);
      return jsonResponse_({ ok: true, result: res });
    }
    if (action === "set_sheet_protection") {
      const res = setSheetProtection_(!!body.enabled);
      return jsonResponse_({ ok: true, result: res });
    }
    if (action === "update_cover_urls") {
      const res = updateMobileIndexCoverUrls_(Array.isArray(body.items) ? body.items : []);
      return jsonResponse_({ ok: true, result: res });
    }
    if (action === "sync_mobile_newbooks") {
      const res = saveMobileNewbooksSnapshot_(body.payload || {});
      return jsonResponse_({ ok: true, result: res });
    }
    if (action === "add_books") {
      const res = addBooksSplit_(
        body.books || [],
        body.target_sheet || "auto",
        !!body.force_allow_duplicates
      );
      res.revision = (res.added > 0) ? bumpSheetRevision_() : getSheetRevision_();
      return jsonResponse_({ ok: true, result: res });
    }
    if (action === "replace_wishlist") {
      const phys = body.physical_books || body.books || [];
      const ebooks = body.ebook_books || [];
      const res = replaceWishlists_(phys, ebooks);
      res.revision = bumpSheetRevision_();
      return jsonResponse_({ ok: true, result: res });
    }
    if (action === "transfer_purchased") {
      const count = transferCheckedPurchased_(body.book_keys || null, body.source_sheet || "both");
      const rev = (count > 0) ? bumpSheetRevision_() : getSheetRevision_();
      return jsonResponse_({ ok: true, result: { transferred: count, revision: rev } });
    }
    if (action === "sync_tracked_series") {
      const res = syncTrackedSeries_(body.series_list || []);
      res.revision = bumpSheetRevision_();
      return jsonResponse_({ ok: true, result: res });
    }
    if (action === "sync_doujin_circles") {
      const res = syncDoujinCircles_(Array.isArray(body.circles) ? body.circles : []);
      res.revision = bumpSheetRevision_();
      return jsonResponse_({ ok: true, result: res });
    }
    if (action === "get_doujin_circles") {
      return jsonResponse_({ ok: true, result: { circles: readDoujinCirclesSheet_(SpreadsheetApp.getActiveSpreadsheet()) } });
    }
    if (action === "get_sheet_quota") {
      return jsonResponse_({ ok: true, result: getSheetQuota_() });
    }
    if (action === "drive_backup_list") {
      return jsonResponse_({ ok: true, result: driveBackupList_(body.folder_name || "BookTracker_Backups") });
    }
    if (action === "drive_backup_upload") {
      return jsonResponse_({ ok: true, result: driveBackupUpload_(body) });
    }
    if (action === "drive_backup_init") {
      return jsonResponse_({ ok: true, result: driveBackupInit_(body) });
    }
    if (action === "drive_backup_chunk") {
      return jsonResponse_({ ok: true, result: driveBackupChunk_(body) });
    }
    if (action === "drive_backup_finalize") {
      return jsonResponse_({ ok: true, result: driveBackupFinalize_(body) });
    }
    if (action === "sync_hidden_table") {
      const res = syncHiddenTable_(body.table_name || "", Array.isArray(body.rows) ? body.rows : []);
      return jsonResponse_({ ok: true, result: res });
    }
    if (action === "save_telegram_settings") {
      const sp = PropertiesService.getScriptProperties();
      const tok = String(body.bot_token || "").trim();
      const allowedArr = Array.isArray(body.allowed_chat_ids) ? body.allowed_chat_ids : [];
      const sec = String(body.webhook_secret || "").trim();
      const scanUrl = String(body.scanner_url || "").trim();
      if (!tok || !sec || !allowedArr.length) {
        return jsonResponse_({ ok: false, error: "缺少 bot_token、allowed_chat_ids 或 webhook_secret" });
      }
      sp.setProperty(PROP_TG_TOKEN, tok);
      sp.setProperty(PROP_TG_ALLOWED_CHATS, JSON.stringify(allowedArr.map(function (x) { return String(x).trim(); }).filter(Boolean)));
      sp.setProperty(PROP_TG_SECRET, sec);
      if (scanUrl) sp.setProperty(PROP_TG_SCANNER_URL, scanUrl);
      if (body.display_prefs && typeof body.display_prefs === "object") {
        sp.setProperty(PROP_TG_DISPLAY_PREFS, JSON.stringify(body.display_prefs));
      }
      return jsonResponse_({ ok: true, result: { ok: true, saved: true, allowed_count: allowedArr.length } });
    }
    if (action === "sort_sheets") {
      sortWishlistSheetByName_(SHEET_WISHLIST);
      sortWishlistSheetByName_(SHEET_EBOOK_WISHLIST);
      sortPurchasedSheet_();
      return jsonResponse_({ ok: true, result: { sorted: true, revision: bumpSheetRevision_() } });
    }
    if (action === "refresh_and_fix_sheets") {
      const res = refreshAndFixSheets_(
        Array.isArray(body.physical_publishers) ? body.physical_publishers : DEFAULT_PHYSICAL_PUBLISHERS,
        Array.isArray(body.ebook_publishers) ? body.ebook_publishers : [],
        body.default_target_sheet || "ebook",
        (body.series_target_overrides && typeof body.series_target_overrides === "object") ? body.series_target_overrides : {}
      );
      res.revision = bumpSheetRevision_();
      return jsonResponse_({ ok: true, result: res });
    }
    if (action === "merge_purchased") {
      const res = mergePurchasedBooks_(body.books || []);
      res.revision = (res.added > 0 || res.upgraded_dual > 0) ? bumpSheetRevision_() : getSheetRevision_();
      return jsonResponse_({ ok: true, result: res });
    }
    if (action === "reset_purchased_media") {
      const res = resetPurchasedMediaType_(body.preserve_bookwalker !== false);
      res.revision = (res.updated > 0) ? bumpSheetRevision_() : getSheetRevision_();
      if (res.updated > 0) {
        appendSyncLog_("desktop", "", "reset_media", SHEET_PURCHASED, "", "批次重設既有已購為實體書 " + res.updated + " 本", { updated: res.updated, preserved: res.preserved }, res.revision);
      }
      return jsonResponse_({ ok: true, result: res });
    }
    if (action === "revert_purchased") {
      const res = revertPurchasedBooks_(
        body.book_keys || [],
        body.title || "",
        body.isbn || "",
        body.target_sheet || "auto",
        Array.isArray(body.physical_publishers) ? body.physical_publishers : DEFAULT_PHYSICAL_PUBLISHERS,
        Array.isArray(body.ebook_publishers) ? body.ebook_publishers : [],
        body.default_target_sheet || "ebook"
      );
      res.revision = (res.reverted > 0) ? bumpSheetRevision_() : getSheetRevision_();
      return jsonResponse_({ ok: true, result: res });
    }
    if (action === "delete_books") {
      const res = deleteBooksFromSheet_(
        body.sheet_type || "purchased",
        body.book_keys || [],
        body.titles || [],
        body.isbns || [],
        {
          row_num: body.row_num || 0,
          record_id: body.record_id || "",
          orig_date: body.orig_date || "",
          orig_price: body.orig_price !== undefined ? body.orig_price : "",
          orig_note: body.orig_note !== undefined ? body.orig_note : "",
          single_only: body.single_only !== false
        }
      );
      res.revision = (res.deleted > 0) ? bumpSheetRevision_() : getSheetRevision_();
      return jsonResponse_({ ok: true, result: res });
    }
    if (action === "batch_delete_books") {
      const res = batchDeleteBooks_(Array.isArray(body.items) ? body.items : []);
      res.revision = (res.deleted > 0) ? bumpSheetRevision_() : getSheetRevision_();
      return jsonResponse_({ ok: true, result: res });
    }
    if (action === "batch_normalize_and_delete") {
      const res = batchNormalizeAndDelete_(
        Array.isArray(body.update_items) ? body.update_items : [],
        Array.isArray(body.delete_items) ? body.delete_items : []
      );
      res.revision = (res.updated > 0 || res.deleted > 0) ? bumpSheetRevision_() : getSheetRevision_();
      return jsonResponse_({ ok: true, result: res });
    }
    if (action === "restore_rows") {
      const res = restoreRowsToSheets_(Array.isArray(body.items) ? body.items : []);
      res.revision = (res.restored > 0) ? bumpSheetRevision_() : getSheetRevision_();
      return jsonResponse_({ ok: true, result: res });
    }
    if (action === "update_book") {
      const res = updateBookRow_(
        body.sheet_type || "purchased",
        body.book_key || "",
        body.orig_title || "",
        body.orig_isbn || "",
        body.updates || {},
        body.record_id || ""
      );
      res.revision = (res.updated > 0) ? bumpSheetRevision_() : getSheetRevision_();
      return jsonResponse_({ ok: true, result: res });
    }
    if (action === "move_wishlist_target") {
      const res = moveWishlistTarget_(
        body.from_sheet || "physical",
        body.to_sheet || "ebook",
        body.book_key || "",
        body.title || "",
        body.isbn || "",
        body.record_id || ""
      );
      res.revision = (res.moved > 0) ? bumpSheetRevision_() : getSheetRevision_();
      return jsonResponse_({ ok: true, result: res });
    }
    if (action === "read_extra_sheets") {
      const res = readExtraSheetsDynamic_(Array.isArray(body.sheet_names) ? body.sheet_names : []);
      return jsonResponse_({ ok: true, result: res });
    }
    if (action === "batch_update_books") {
      const res = batchUpdateBooks_(Array.isArray(body.items) ? body.items : []);
      res.revision = (res.updated > 0) ? bumpSheetRevision_() : getSheetRevision_();
      return jsonResponse_({ ok: true, result: res });
    }
    if (action === "batch_move_wishlist") {
      const res = batchMoveWishlist_(
        body.from_sheet || "physical",
        body.to_sheet || "ebook",
        Array.isArray(body.items) ? body.items : []
      );
      res.revision = (res.moved > 0) ? bumpSheetRevision_() : getSheetRevision_();
      return jsonResponse_({ ok: true, result: res });
    }
    if (action === "save_settings_backup") {
      const res = saveSettingsBackup_(body.snapshot || {});
      return jsonResponse_({ ok: true, result: res });
    }
    if (action === "load_settings_backup") {
      const res = loadSettingsBackup_();
      return jsonResponse_({ ok: true, result: res });
    }

    return jsonResponse_({ ok: false, error: "未知的 action: " + action });
  } catch (err) {
    return jsonResponse_({ ok: false, error: String(err), stack: err.stack || "" });
  } finally {
    if (docLock) {
      try { docLock.releaseLock(); } catch (_) {}
    }
  }
}


function jsonResponse_(obj) {
  return ContentService
    .createTextOutput(JSON.stringify(obj))
    .setMimeType(ContentService.MimeType.JSON);
}


function ensureSheet_(ss, name, headers, headerBgHex) {
  let sheet = ss.getSheetByName(name);
  if (!sheet) {
    sheet = ss.insertSheet(name);
    sheet.getRange(1, 1, 1, headers.length).setValues([headers]);
    const headerRange = sheet.getRange(1, 1, 1, headers.length);
    headerRange.setBackground(headerBgHex || "#1e3a8a");
    headerRange.setFontColor("#ffffff");
    headerRange.setFontWeight("bold");
    sheet.setFrozenRows(1);
    if (!sheet.getFilter()) {
      sheet.getRange(1, 1, 1, headers.length).createFilter();
    }
  } else if (sheet.getLastRow() === 0) {
    sheet.getRange(1, 1, 1, headers.length).setValues([headers]);
    sheet.setFrozenRows(1);
  }
  return sheet;
}


function rowArrayToObject_(headers, rowArr) {
  const obj = {};
  for (let i = 0; i < headers.length; i++) {
    obj[headers[i]] = (rowArr && i < rowArr.length) ? rowArr[i] : "";
  }
  return obj;
}

function getSavedPublisherRules_() {
  const def = {
    physical_publishers: DEFAULT_PHYSICAL_PUBLISHERS,
    ebook_publishers: [],
    default_target_sheet: "ebook",
    series_target_overrides: {}
  };
  try {
    const bk = loadSettingsBackup_();
    if (bk && bk.found && bk.snapshot && typeof bk.snapshot === "object") {
      const s = bk.snapshot;
      if (Array.isArray(s.physical_publishers)) def.physical_publishers = s.physical_publishers;
      if (Array.isArray(s.ebook_publishers)) def.ebook_publishers = s.ebook_publishers;
      if (s.default_target_sheet) def.default_target_sheet = String(s.default_target_sheet);
      if (s.series_target_overrides && typeof s.series_target_overrides === "object") {
        def.series_target_overrides = s.series_target_overrides;
      }
    }
  } catch (_) {}
  return def;
}

/**
 * 自動無痛升級舊版 14/15 欄試算表至最新 v4.0.0 23 欄獨立架構（A–W）！
 * - 舊「備註」中的 `[電子書]`／`[已讀]`／`[★5]`／`[櫃:...]`／`[書況:...]`／`[借出:...]` 自動無損搬移至獨立欄位
 * - `備註` 欄 100% 歸還純個人文字
 * - 舊已購書籍若無載體標記，自動依使用者設定的實體／電子出版社規則補齊 `載體類型`
 * - 每列自動補發不可變 `系統ID`（`bt_...`）
 */
function migrateSheetSchemaIfNeeded_(sheet, targetHeaders, hasCheckboxCol1, optPhysPubs, optEbookPubs, optDefaultTarget) {
  if (!sheet || sheet.getLastRow() === 0) return false;
  const lastCol = Math.max(sheet.getLastColumn(), targetHeaders.length);
  const currentHeaders = sheet.getRange(1, 1, 1, lastCol).getValues()[0].map(function (h) { return String(h || "").trim(); });

  let same = (currentHeaders.length >= targetHeaders.length);
  if (same) {
    for (let i = 0; i < targetHeaders.length; i++) {
      if (currentHeaders[i] !== targetHeaders[i]) { same = false; break; }
    }
    if (same && lastCol > targetHeaders.length && currentHeaders[targetHeaders.length]) {
      same = false;
    }
  }
  const sheetName = sheet.getName();
  const numRows = Math.max(0, sheet.getLastRow() - 1);

  if (same) {
    // 已是 24 欄：輕量檢查是否有空白「系統ID」或空白「系列名」，有則自動補齊
    if (numRows > 0) {
      const idRange = sheet.getRange(2, COL_REC_ID + 1, numRows, 2);
      const idVals = idRange.getValues();
      let needTitle = false;
      for (let r = 0; r < idVals.length; r++) {
        if (!String(idVals[r][1] || "").trim()) { needTitle = true; break; }
      }
      const titlesCol = needTitle ? sheet.getRange(2, 2, numRows, 1).getValues() : null;
      let patched = false;
      for (let r = 0; r < idVals.length; r++) {
        if (!String(idVals[r][0] || "").trim()) {
          idVals[r][0] = generateRecordIdJs_();
          patched = true;
        }
        if (titlesCol && !String(idVals[r][1] || "").trim()) {
          const t0 = String(titlesCol[r][0] || "").trim();
          if (t0) {
            idVals[r][1] = extractSeriesNameGas_(t0);
            patched = true;
          }
        }
      }
      if (patched) {
        idRange.setNumberFormat("@");
        idRange.setValues(idVals);
      }
    }
    return false;
  }

  const rules = getSavedPublisherRules_();
  const physPubs = Array.isArray(optPhysPubs) ? optPhysPubs : rules.physical_publishers;
  const ebPubs = Array.isArray(optEbookPubs) ? optEbookPubs : rules.ebook_publishers;
  const defTarget = optDefaultTarget || rules.default_target_sheet || "ebook";

  let oldVals = [];
  if (numRows > 0) {
    oldVals = sheet.getRange(2, 1, numRows, lastCol).getValues();
  }

  const colIndexMap = {};
  for (let c = 0; c < currentHeaders.length; c++) {
    if (currentHeaders[c]) colIndexMap[currentHeaders[c]] = c;
  }

  const newRows = [];
  for (let r = 0; r < oldVals.length; r++) {
    const rawNote = (colIndexMap["備註"] !== undefined) ? oldVals[r][colIndexMap["備註"]] : "";
    const parsedLegacy = parseLegacyNoteTagsJs_(rawNote);
    const rawPub = (colIndexMap["出版社"] !== undefined) ? normalizePublisherJs_(oldVals[r][colIndexMap["出版社"]]) : "";

    const newRow = [];
    for (let t = 0; t < targetHeaders.length; t++) {
      const hName = targetHeaders[t];
      const srcIdx = colIndexMap[hName];
      let val = (srcIdx !== undefined) ? oldVals[r][srcIdx] : (t === 0 && hasCheckboxCol1 ? false : "");

      if (hName === "出版社") val = normalizePublisherJs_(val);
      else if (hName === "出版日" || hName === "加入日期" || hName === "購買日期") val = normalizeDateJs_(val);
      else if (hName === "定價" || hName === "優惠價") val = normalizePriceJs_(val);
      else if (hName === "備註") val = parsedLegacy.cleanNote;
      else if (hName === "載體類型") {
        let mt = normalizeMediaTypeJs_(val, "");
        if (!mt && parsedLegacy.mediaType) mt = parsedLegacy.mediaType;
        if (!mt) {
          if (sheetName === SHEET_WISHLIST) mt = "實體書";
          else if (sheetName === SHEET_EBOOK_WISHLIST) mt = "電子書";
          else {
            const rawSt = (colIndexMap["書店來源"] !== undefined) ? String(oldVals[r][colIndexMap["書店來源"]] || "").toLowerCase() : "";
            const rawUrl = (colIndexMap["連結"] !== undefined) ? String(oldVals[r][colIndexMap["連結"]] || "").toLowerCase() : "";
            mt = (rawSt.indexOf("bookwalker") >= 0 || rawUrl.indexOf("bookwalker") >= 0) ? "電子書" : "實體書";
          }
        }
        val = mt;
      } else if (hName === "閱讀進度") {
        val = String(val || "").trim() || parsedLegacy.readStatus || "";
      } else if (hName === "個人評分") {
        val = normalizeRatingJs_(val !== "" ? val : parsedLegacy.rating);
      } else if (hName === "書櫃位置") {
        val = String(val || "").trim() || parsedLegacy.location || "";
      } else if (hName === "書況") {
        val = String(val || "").trim() || parsedLegacy.condition || "";
      } else if (hName === "借閱狀態") {
        val = String(val || "").trim() || parsedLegacy.loanStatus || "";
      } else if (hName === "社團") {
        val = String(val || "").trim();
      } else if (hName === "ISBN") {
        val = normalizeIsbnJs_(val);
      } else if (hName === "辨識鍵") {
        const titleFallback = (colIndexMap["書名"] !== undefined) ? String(oldVals[r][colIndexMap["書名"]] || "").trim() : "";
        val = String(val || "").trim() || titleFallback;
      } else if (hName === "系統ID") {
        val = String(val || "").trim() || generateRecordIdJs_();
      } else if (hName === "系列名") {
        const titleFallback2 = (colIndexMap["書名"] !== undefined) ? String(oldVals[r][colIndexMap["書名"]] || "").trim() : "";
        val = String(val || "").trim() || extractSeriesNameGas_(titleFallback2);
      } else if (hName === "簽名書") {
        val = normalizeSignedJs_(val);
      } else if (hName === "完結") {
        const titleForComp = (colIndexMap["書名"] !== undefined) ? String(oldVals[r][colIndexMap["書名"]] || "").trim() : "";
        val = normalizeCompletedJs_(val) || (isFinalVolumeTitleJs_(titleForComp) ? "是" : "");
      } else if (hName === "繪師") {
        val = String(val || "").trim();
      }
      newRow.push(val);
    }
    newRows.push(newRow);
  }

  if (sheet.getFilter()) sheet.getFilter().remove();
  sheet.clearContents();
  if (hasCheckboxCol1 && sheet.getMaxRows() > 1) {
    sheet.getRange(2, 1, Math.max(1, numRows), 1).removeCheckboxes();
  }

  // 確保表頭背景延伸至新欄位
  const firstCellBg = sheet.getRange(1, 1).getBackground();
  const headerRange = sheet.getRange(1, 1, 1, targetHeaders.length);
  headerRange.setValues([targetHeaders]);
  if (firstCellBg && firstCellBg !== "#ffffff") {
    headerRange.setBackground(firstCellBg).setFontColor("#ffffff").setFontWeight("bold");
  }

  if (newRows.length > 0) {
    apply23ColFormats_(sheet, newRows.length, !hasCheckboxCol1);
    sheet.getRange(2, 1, newRows.length, targetHeaders.length).setValues(newRows);
    if (hasCheckboxCol1) {
      sheet.getRange(2, 1, newRows.length, 1).insertCheckboxes();
    }
  }
  if (lastCol > targetHeaders.length) {
    sheet.getRange(1, targetHeaders.length + 1, Math.max(1, numRows + 1), lastCol - targetHeaders.length).clearFormat();
  }
  sheet.getRange(1, 1, 1, targetHeaders.length).createFilter();
  return true;
}


function ensureHiddenSheet_(ss, name, headers) {
  let sh = ss.getSheetByName(name);
  if (!sh) {
    sh = ss.insertSheet(name);
    if (headers && headers.length) {
      sh.getRange(1, 1, 1, headers.length).setValues([headers]);
      sh.getRange(1, 1, 1, headers.length).setBackground("#334155").setFontColor("#ffffff").setFontWeight("bold");
      sh.setFrozenRows(1);
    }
    try { sh.hideSheet(); } catch (_) {}
  } else if (sh.getLastRow() === 0 && headers && headers.length) {
    sh.getRange(1, 1, 1, headers.length).setValues([headers]);
    sh.setFrozenRows(1);
  }
  return sh;
}


function initStandardSheets_() {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  const s1 = ensureSheet_(ss, SHEET_WISHLIST, WISHLIST_HEADERS, "#1e3a8a");
  const sE = ensureSheet_(ss, SHEET_EBOOK_WISHLIST, WISHLIST_HEADERS, "#0f766e");
  const s2 = ensureSheet_(ss, SHEET_PURCHASED, PURCHASED_HEADERS, "#14532d");
  const s3 = ensureSheet_(ss, SHEET_TRACKED, TRACKED_HEADERS, "#4c1d95");
  const s4 = ensureSheet_(ss, SHEET_DOUJIN_CIRCLES, DOUJIN_CIRCLES_HEADERS, "#831843");
  // v5.0.0 / v5.0.2：正式顯示公開保護分頁「簽名收藏」與「創作人主檔」（自動遷移舊隱藏 _人物主檔）
  const sSigPub = ensureSheet_(ss, SHEET_SIGNATURES_PUBLIC, SIGNATURES_HEADERS, "#92400e");
  try { sSigPub.showSheet(); } catch (_) {}
  const legacyHiddenPersons = ss.getSheetByName("_人物主檔");
  if (legacyHiddenPersons && !ss.getSheetByName(SHEET_PERSONS)) {
    try {
      legacyHiddenPersons.setName(SHEET_PERSONS);
      legacyHiddenPersons.showSheet();
    } catch (_) {}
  }
  const sPersonsPub = ensureSheet_(ss, SHEET_PERSONS, PERSONS_HEADERS, "#1d4ed8");
  try { sPersonsPub.showSheet(); } catch (_) {}
  migrateSheetSchemaIfNeeded_(s1, WISHLIST_HEADERS, true);
  migrateSheetSchemaIfNeeded_(sE, WISHLIST_HEADERS, true);
  migrateSheetSchemaIfNeeded_(s2, PURCHASED_HEADERS, false);
  // v4.0.0 / v4.14.0 / v5.0.2：同步建立所有隱藏保護系統與擴充備份分頁（含 _簽名收藏_私密 與 _人物外部ID）
  ensureHiddenSheet_(ss, SHEET_SYNC_LOG, SYNC_LOG_HEADERS);
  ensureHiddenSheet_(ss, SHEET_CLOUD_ROLLBACK, CLOUD_ROLLBACK_HEADERS);
  ensureHiddenSheet_(ss, SHEET_MOBILE_INDEX, MOBILE_INDEX_HEADERS);
  ensureHiddenSheet_(ss, SHEET_SIGNATURES_PRIVATE, SIGNATURES_HEADERS);
  ensureHiddenSheet_(ss, SHEET_CATEGORY_OVERRIDES, CATEGORY_OVERRIDES_HEADERS);
  ensureHiddenSheet_(ss, SHEET_SERIES_RELATIONS, SERIES_RELATIONS_HEADERS);
  ensureHiddenSheet_(ss, SHEET_DECISIONS, DECISIONS_HEADERS);
  ensureHiddenSheet_(ss, SHEET_SOURCE_LINKS, SOURCE_LINKS_HEADERS);
  ensureHiddenSheet_(ss, SHEET_PERSON_EXTERNAL_IDS, PERSON_EXTERNAL_IDS_HEADERS);
  // v4.13.0 / v4.14.0：若使用者原本已啟用分頁保護鎖，所有新建公開與隱藏分頁一併自動上鎖
  if (isSheetProtectionEnabled_()) {
    try { setSheetProtection_(true); } catch (_) {}
  }
  return {
    wishlist_rows: Math.max(0, s1.getLastRow() - 1),
    ebook_wishlist_rows: Math.max(0, sE.getLastRow() - 1),
    purchased_rows: Math.max(0, s2.getLastRow() - 1),
    tracked_rows: Math.max(0, s3.getLastRow() - 1),
    doujin_circles_rows: Math.max(0, s4.getLastRow() - 1),
    schema_cols: WISHLIST_HEADERS.length
  };
}


function readLegacySheets_() {
  const ss = SpreadsheetApp.getActiveSpreadsheet();

  const legacyUnbought = [];
  const sUn = ss.getSheetByName(LEGACY_UNBOUGHT_SHEET);
  if (sUn && sUn.getLastRow() > 1) {
    const vals = sUn.getRange(2, 1, sUn.getLastRow() - 1, Math.min(12, Math.max(12, sUn.getLastColumn()))).getValues();
    const colGroups = [
      { col: 0, fallbackPub: "東立" },
      { col: 3, fallbackPub: "台灣角川" },
      { col: 6, fallbackPub: "尖端" },
      { col: 9, fallbackPub: "青文" }
    ];
    for (let r = 0; r < vals.length; r++) {
      for (let g = 0; g < colGroups.length; g++) {
        const c = colGroups[g].col;
        const title = String(vals[r][c] || "").trim();
        if (!title || title === "書名") continue;
        const explicitPub = normalizePublisherJs_(vals[r][c + 1] || "");
        legacyUnbought.push({
          title: title,
          publisher: explicitPub || colGroups[g].fallbackPub,
          note: String(vals[r][c + 2] || "").trim(),
          source_sheet: LEGACY_UNBOUGHT_SHEET,
          source_row: r + 2
        });
      }
    }
  }

  const legacyBought = [];
  const sBo = ss.getSheetByName(LEGACY_BOUGHT_SHEET);
  if (sBo && sBo.getLastRow() > 1) {
    const cCount = Math.min(3, Math.max(1, sBo.getLastColumn()));
    const vals = sBo.getRange(2, 1, sBo.getLastRow() - 1, cCount).getValues();
    for (let r = 0; r < vals.length; r++) {
      const title = String(vals[r][0] || "").trim();
      if (!title || title === "書名") continue;
      legacyBought.push({
        title: title,
        publisher: cCount >= 2 ? normalizePublisherJs_(vals[r][1] || "") : "",
        publish_date: cCount >= 3 ? normalizeDateJs_(vals[r][2] || "") : "",
        source_sheet: LEGACY_BOUGHT_SHEET
      });
    }
  }

  const extraTitles = [];
  [LEGACY_MISSING_SHEET, LEGACY_EXTRA_SHEET].forEach(function (name) {
    const sh = ss.getSheetByName(name);
    if (sh && sh.getLastRow() >= 1) {
      const vals = sh.getRange(1, 1, sh.getLastRow(), 1).getValues();
      for (let r = 0; r < vals.length; r++) {
        const t = String(vals[r][0] || "").trim();
        if (t && t !== "書名") {
          extraTitles.push({ title: t, source_sheet: name });
        }
      }
    }
  });

  return {
    legacy_unbought: legacyUnbought,
    legacy_bought: legacyBought,
    extra_titles: extraTitles
  };
}


function rowsToObjectsDynamic_(sheet) {
  if (!sheet || sheet.getLastRow() <= 1 || sheet.getLastColumn() === 0) return [];
  const lastCol = sheet.getLastColumn();
  const headers = sheet.getRange(1, 1, 1, lastCol).getValues()[0].map(function (h) { return String(h || "").trim(); });
  const vals = sheet.getRange(2, 1, sheet.getLastRow() - 1, lastCol).getValues();
  const out = [];
  for (let r = 0; r < vals.length; r++) {
    const obj = { _row: r + 2 };
    let hasAny = false;
    for (let c = 0; c < headers.length; c++) {
      const h = headers[c];
      if (!h) continue;
      let v = vals[r][c];
      if (h === "定價" || h === "優惠價") {
        v = normalizePriceJs_(v);
      } else if (h === "ISBN") {
        v = normalizeIsbnJs_(v);
      } else if (v instanceof Date) {
        v = Utilities.formatDate(v, Session.getScriptTimeZone(), "yyyy-MM-dd");
      } else if (h === "出版日" || h === "加入日期" || h === "購買日期") {
        v = normalizeDateJs_(v);
      }
      if (v !== "" && v !== null && v !== false) hasAny = true;
      obj[h] = v;
    }
    if (hasAny) out.push(obj);
  }
  return out;
}


function readCurrentState_() {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  const sWl = ss.getSheetByName(SHEET_WISHLIST);
  const sEb = ss.getSheetByName(SHEET_EBOOK_WISHLIST);
  const sPu = ss.getSheetByName(SHEET_PURCHASED);
  if (sWl) migrateSheetSchemaIfNeeded_(sWl, WISHLIST_HEADERS, true);
  if (sEb) migrateSheetSchemaIfNeeded_(sEb, WISHLIST_HEADERS, true);
  if (sPu) migrateSheetSchemaIfNeeded_(sPu, PURCHASED_HEADERS, false);

  const wishlist = rowsToObjectsDynamic_(sWl);
  const ebookWishlist = rowsToObjectsDynamic_(sEb);
  const purchased = rowsToObjectsDynamic_(sPu);
  const tracked = rowsToObjectsDynamic_(ss.getSheetByName(SHEET_TRACKED));
  const doujinCircles = readDoujinCirclesSheet_(ss);

  // 附帶 _BookTracker手機精簡索引 的既有封面網址供電腦端參考
  const coverMap = readExistingCoverUrlMap_(ss);

  const legacyBoughtTitles = [];
  const sBo = ss.getSheetByName(LEGACY_BOUGHT_SHEET);
  if (sBo && sBo.getLastRow() > 1) {
    const vals = sBo.getRange(2, 1, sBo.getLastRow() - 1, 1).getValues();
    for (let i = 0; i < vals.length; i++) {
      const t = String(vals[i][0] || "").trim();
      if (t) legacyBoughtTitles.push(t);
    }
  }

  return {
    version: GAS_VERSION,
    revision: getSheetRevision_(),
    protection_enabled: isSheetProtectionEnabled_(),
    spreadsheet_name: ss.getName(),
    spreadsheet_url: ss.getUrl(),
    sheets: ss.getSheets().filter(function (s) {
      return !isHiddenSystemSheet_(s.getName());
    }).map(function (s) {
      return { name: s.getName(), gid: s.getSheetId(), rows: Math.max(0, s.getLastRow() - 1) };
    }),
    wishlist: wishlist,
    ebook_wishlist: ebookWishlist,
    purchased: purchased,
    tracked: tracked,
    doujin_circles: doujinCircles,
    cover_urls: coverMap,
    legacy_bought_titles: legacyBoughtTitles
  };
}


function bookObjToWishlistRow_(b, defaultMedia) {
  const media = normalizeMediaTypeJs_(
    b.media_type || b["載體類型"] || "",
    defaultMedia || (b.target_sheet === "ebook" ? "電子書" : "實體書")
  );
  return [
    false,
    b.title || "",
    b.volume_label !== undefined ? String(b.volume_label) : "",
    b.edition || "普通版",
    b.author || "",
    normalizePublisherJs_(b.publisher || ""),
    normalizeDateJs_(b.publish_date || ""),
    normalizePriceJs_(b.list_price),
    normalizePriceJs_(b.sale_price),
    b.store || "",
    b.url || "",
    normalizeDateJs_(b.added_date || Utilities.formatDate(new Date(), Session.getScriptTimeZone(), "yyyy-MM-dd")),
    b.note || "",
    media,
    String(b.read_status || b["閱讀進度"] || "").trim(),
    normalizeRatingJs_(b.rating !== undefined ? b.rating : b["個人評分"]),
    String(b.location || b["書櫃位置"] || "").trim(),
    String(b.condition || b["書況"] || "").trim(),
    String(b.loan_status || b["借閱狀態"] || "").trim(),
    String(b.circle || b["社團"] || "").trim(),
    normalizeIsbnJs_(b.isbn || ""),
    b.book_key || b.title || "",
    String(b.record_id || b["系統ID"] || "").trim() || generateRecordIdJs_(),
    String(b.series_name || b["系列名"] || "").trim() || extractSeriesNameGas_(b.title || ""),
    normalizeSignedJs_(b.signed_book !== undefined ? b.signed_book : (b["簽名書"] !== undefined ? b["簽名書"] : b.is_signed)),
    normalizeCompletedJs_(b.completed_book !== undefined ? b.completed_book : (b["完結"] !== undefined ? b["完結"] : b.is_completed)) || (isFinalVolumeTitleJs_(b.title || "") ? "是" : ""),
    String(b.illustrator !== undefined ? b.illustrator : (b["繪師"] || "")).trim(),
    String(b.work_group !== undefined ? b.work_group : (b["作品群組"] || "")).trim(),
    String(b.reading_note !== undefined ? b.reading_note : (b["閱讀心得"] || "")).trim()
  ];
}


function applyUpdatesToRow_(row, u, isWishlist) {
  const r = row.slice();
  while (r.length < WISHLIST_HEADERS.length) r.push("");
  if (!isWishlist && u.purchased_date !== undefined) r[0] = normalizeDateJs_(u.purchased_date) || String(u.purchased_date || "");
  if (u.title !== undefined && String(u.title).trim()) r[1] = String(u.title).trim();
  if (u.volume_label !== undefined) r[2] = String(u.volume_label || "").trim();
  if (u.edition !== undefined) r[3] = String(u.edition || "普通版").trim() || "普通版";
  if (u.author !== undefined) r[4] = String(u.author || "").trim();
  if (u.publisher !== undefined) r[5] = normalizePublisherJs_(u.publisher);
  if (u.publish_date !== undefined) r[6] = normalizeDateJs_(u.publish_date);
  if (u.list_price !== undefined) r[7] = normalizePriceJs_(u.list_price);
  if (u.sale_price !== undefined) r[8] = normalizePriceJs_(u.sale_price);
  if (u.store !== undefined) r[9] = String(u.store || "").trim();
  if (u.url !== undefined) r[10] = String(u.url || "").trim();
  if (u.note !== undefined) r[COL_NOTE] = String(u.note || "").trim();
  if (u.media_type !== undefined) r[COL_MEDIA] = normalizeMediaTypeJs_(u.media_type, r[COL_MEDIA]);
  if (u.read_status !== undefined) r[COL_READ] = String(u.read_status || "").trim();
  if (u.rating !== undefined) r[COL_RATING] = normalizeRatingJs_(u.rating);
  if (u.location !== undefined) r[COL_LOC] = String(u.location || "").trim();
  if (u.condition !== undefined) r[COL_COND] = String(u.condition || "").trim();
  if (u.loan_status !== undefined) r[COL_LOAN] = String(u.loan_status || "").trim();
  if (u.circle !== undefined) r[COL_CIRCLE] = String(u.circle || "").trim();
  if (u.isbn !== undefined) r[COL_ISBN] = normalizeIsbnJs_(u.isbn);
  if (u.book_key !== undefined && String(u.book_key).trim()) r[COL_KEY] = String(u.book_key).trim();
  if (!String(r[COL_REC_ID] || "").trim()) r[COL_REC_ID] = String(u.record_id || "").trim() || generateRecordIdJs_();
  if (u.series_name !== undefined) {
    r[COL_SERIES] = String(u.series_name || "").trim() || extractSeriesNameGas_(r[1]);
  } else if (!String(r[COL_SERIES] || "").trim()) {
    r[COL_SERIES] = extractSeriesNameGas_(r[1]);
  }
  if (u.signed_book !== undefined) {
    r[COL_SIGNED] = normalizeSignedJs_(u.signed_book);
  }
  if (u.completed_book !== undefined) {
    r[COL_COMPLETED] = normalizeCompletedJs_(u.completed_book);
  } else if (!String(r[COL_COMPLETED] || "").trim() && isFinalVolumeTitleJs_(r[1])) {
    r[COL_COMPLETED] = "是";
  }
  if (u.illustrator !== undefined) {
    r[COL_ILLUSTRATOR] = String(u.illustrator || "").trim();
  }
  if (u.work_group !== undefined) {
    r[COL_WORK_GROUP] = String(u.work_group || "").trim();
  }
  if (u.reading_note !== undefined) {
    r[COL_READING_NOTE] = String(u.reading_note || "").trim();
  }
  // v5.0.9：若傳入 finished_date 或切換閱讀進度為「已讀」，無破壞維護 M 備註內的 [完讀:YYYY-MM-DD]
  if (u.finished_date !== undefined) {
    const fd = String(u.finished_date || "").trim().slice(0, 10);
    let curN = String(r[COL_NOTE] || "").replace(/\s*\[完讀[:：]\s*\d{4}-\d{2}-\d{2}\s*\]\s*/g, " ").trim();
    if (/^\d{4}-\d{2}-\d{2}$/.test(fd)) curN = (curN ? curN + " " : "") + "[完讀:" + fd + "]";
    r[COL_NOTE] = curN;
  } else if (u.read_status !== undefined) {
    const rsStr = String(u.read_status || "").trim();
    if ((rsStr === "已讀" || rsStr === "已看") && !/\[完讀[:：]\s*\d{4}-\d{2}-\d{2}\s*\]/.test(String(r[COL_NOTE] || ""))) {
      const td = Utilities.formatDate(new Date(), Session.getScriptTimeZone() || "Asia/Taipei", "yyyy-MM-dd");
      const curN2 = String(r[COL_NOTE] || "").trim();
      r[COL_NOTE] = (curN2 ? curN2 + " " : "") + "[完讀:" + td + "]";
    }
  }
  return r;
}


function extractSeriesPrefixForSort_(row) {
  const ser = String(row[COL_SERIES] || "").trim();
  if (ser) return ser.toLowerCase();
  const key = String(row[COL_KEY] || "").trim();
  if (key && key.indexOf("::") > 0) {
    return key.split("::")[0].toLowerCase();
  }
  const title = String(row[1] || "").trim().toLowerCase();
  return title.replace(/[\(\[（【].*$/, "").replace(/\s+\d+.*$/, "").trim();
}


function parseVolForSort_(v) {
  if (v === null || v === undefined || v === "") return 0;
  const s = String(v).trim();
  const m = s.match(/(\d+(?:\.\d+)?)/);
  let base = m ? parseFloat(m[1]) : 0;
  if (s.indexOf("上") >= 0 || s.indexOf("前") >= 0) base += 0.1;
  else if (s.indexOf("中") >= 0) base += 0.2;
  else if (s.indexOf("下") >= 0 || s.indexOf("後") >= 0) base += 0.3;
  return base;
}


function sort15ColRows_(rows) {
  rows.sort(function (a, b) {
    const sa = extractSeriesPrefixForSort_(a);
    const sb = extractSeriesPrefixForSort_(b);
    if (sa < sb) return -1;
    if (sa > sb) return 1;
    const va = parseVolForSort_(a[2]);
    const vb = parseVolForSort_(b[2]);
    if (va !== vb) return va - vb;
    const ea = String(a[3] || "普通版") === "普通版" ? 0 : 1;
    const eb = String(b[3] || "普通版") === "普通版" ? 0 : 1;
    if (ea !== eb) return ea - eb;
    return String(a[1] || "").localeCompare(String(b[1] || ""));
  });
  return rows;
}


function sortWishlistSheetByName_(sheetName) {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  const sheet = ss.getSheetByName(sheetName);
  if (!sheet || sheet.getLastRow() <= 1) return;
  migrateSheetSchemaIfNeeded_(sheet, WISHLIST_HEADERS, true);
  const numRows = sheet.getLastRow() - 1;
  const range = sheet.getRange(2, 1, numRows, WISHLIST_HEADERS.length);
  const rows = range.getValues();
  for (let i = 0; i < rows.length; i++) {
    rows[i][5] = normalizePublisherJs_(rows[i][5]);
    rows[i][6] = normalizeDateJs_(rows[i][6]);
    rows[i][7] = normalizePriceJs_(rows[i][7]);
    rows[i][8] = normalizePriceJs_(rows[i][8]);
    rows[i][11] = normalizeDateJs_(rows[i][11]);
    rows[i][COL_ISBN] = normalizeIsbnJs_(rows[i][COL_ISBN]);
  }
  sort15ColRows_(rows);
  apply15ColFormats_(sheet, numRows, false);
  range.setValues(rows);
  sheet.getRange(2, 1, numRows, 1).insertCheckboxes();
}


function sortPurchasedSheet_() {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  const sheet = ss.getSheetByName(SHEET_PURCHASED);
  if (!sheet || sheet.getLastRow() <= 1) return;
  migrateSheetSchemaIfNeeded_(sheet, PURCHASED_HEADERS, false);
  const numRows = sheet.getLastRow() - 1;
  const range = sheet.getRange(2, 1, numRows, PURCHASED_HEADERS.length);
  const rows = range.getValues();
  for (let i = 0; i < rows.length; i++) {
    rows[i][0] = normalizeDateJs_(rows[i][0]) || rows[i][0];
    rows[i][5] = normalizePublisherJs_(rows[i][5]);
    rows[i][6] = normalizeDateJs_(rows[i][6]);
    rows[i][7] = normalizePriceJs_(rows[i][7]);
    rows[i][8] = normalizePriceJs_(rows[i][8]);
    rows[i][11] = normalizeDateJs_(rows[i][11]);
    rows[i][COL_ISBN] = normalizeIsbnJs_(rows[i][COL_ISBN]);
  }
  sort15ColRows_(rows);
  apply15ColFormats_(sheet, numRows, true);
  range.setValues(rows);
}


function collectAllExistingKeysAndIsbns_(ss) {
  const keys = {};
  const isbns = {};
  [SHEET_WISHLIST, SHEET_EBOOK_WISHLIST, SHEET_PURCHASED].forEach(function (name) {
    const sh = ss.getSheetByName(name);
    if (!sh || sh.getLastRow() <= 1) return;
    const isPur = (name === SHEET_PURCHASED);
    migrateSheetSchemaIfNeeded_(sh, isPur ? PURCHASED_HEADERS : WISHLIST_HEADERS, !isPur);
    const vals = sh.getRange(2, 1, sh.getLastRow() - 1, WISHLIST_HEADERS.length).getValues();
    for (let i = 0; i < vals.length; i++) {
      const k = String(vals[i][COL_KEY] || vals[i][1] || "").trim();
      const isbn = normalizeIsbnJs_(vals[i][COL_ISBN]);
      if (k) keys[k] = true;
      if (isbn) isbns[isbn] = true;
    }
  });
  return { keys: keys, isbns: isbns };
}


function appendBooksToTargetSheet_(ss, sheetName, headerBg, books, existingAll, forceAllowDuplicates) {
  const sheet = ensureSheet_(ss, sheetName, WISHLIST_HEADERS, headerBg);
  migrateSheetSchemaIfNeeded_(sheet, WISHLIST_HEADERS, true);

  const toAppend = [];
  let skipped = 0;
  for (let i = 0; i < books.length; i++) {
    const b = books[i];
    const key = String(b.book_key || b.title || "").trim();
    const isbn = normalizeIsbnJs_(b.isbn || "");
    if (!key) continue;

    if (!forceAllowDuplicates) {
      if ((isbn && existingAll.isbns[isbn]) || existingAll.keys[key]) {
        skipped++;
        continue;
      }
    }
    existingAll.keys[key] = true;
    if (isbn) existingAll.isbns[isbn] = true;
    const defMedia = (sheetName === SHEET_EBOOK_WISHLIST) ? "電子書" : "實體書";
    toAppend.push(bookObjToWishlistRow_(b, defMedia));
  }

  if (toAppend.length > 0) {
    const startRow = sheet.getLastRow() + 1;
    sheet.getRange(startRow, 1, toAppend.length, WISHLIST_HEADERS.length).setValues(toAppend);
    sortWishlistSheetByName_(sheetName);
  }
  return { added: toAppend.length, skipped: skipped };
}


function addBooksSplit_(books, forceTarget, forceAllowDuplicates) {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  const existingAll = collectAllExistingKeysAndIsbns_(ss);
  const physList = [];
  const ebookList = [];

  for (let i = 0; i < books.length; i++) {
    const b = books[i];
    let target = forceTarget;
    if (!target || target === "auto") {
      target = (b.target_sheet === "physical" || b.target_sheet === "ebook")
        ? b.target_sheet
        : (isPhysicalPublisherJs_(b.publisher, DEFAULT_PHYSICAL_PUBLISHERS) ? "physical" : "ebook");
    }
    if (target === "physical") physList.push(b);
    else ebookList.push(b);
  }

  const resPhys = physList.length > 0
    ? appendBooksToTargetSheet_(ss, SHEET_WISHLIST, "#1e3a8a", physList, existingAll, forceAllowDuplicates)
    : { added: 0, skipped: 0 };
  const resEbook = ebookList.length > 0
    ? appendBooksToTargetSheet_(ss, SHEET_EBOOK_WISHLIST, "#0f766e", ebookList, existingAll, forceAllowDuplicates)
    : { added: 0, skipped: 0 };

  return {
    added: resPhys.added + resEbook.added,
    skipped: resPhys.skipped + resEbook.skipped,
    physical_added: resPhys.added,
    ebook_added: resEbook.added
  };
}


function writeWishlistRows_(ss, sheetName, headerBg, books) {
  const sheet = ensureSheet_(ss, sheetName, WISHLIST_HEADERS, headerBg);
  migrateSheetSchemaIfNeeded_(sheet, WISHLIST_HEADERS, true);

  const defMedia = (sheetName === SHEET_EBOOK_WISHLIST) ? "電子書" : "實體書";
  const rows = books.map(function (b) { return bookObjToWishlistRow_(b, defMedia); });
  sort15ColRows_(rows);
  safeRewriteSheetRows_(sheet, WISHLIST_HEADERS.length, rows, true, true);
  return rows.length;
}


function replaceWishlists_(physicalBooks, ebookBooks) {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  const pCount = writeWishlistRows_(ss, SHEET_WISHLIST, "#1e3a8a", physicalBooks || []);
  const eCount = writeWishlistRows_(ss, SHEET_EBOOK_WISHLIST, "#0f766e", ebookBooks || []);
  return {
    total_written: pCount + eCount,
    physical_written: pCount,
    ebook_written: eCount
  };
}


function makeSeriesPrefixFromTitleJs_(title) {
  let s = String(title || "").toLowerCase();
  s = s.replace(/[\(\[（【].*$/, "").replace(/\s+\d+.*$/, "");
  s = s.replace(/[^\w\u4e00-\u9fff\u3040-\u30ff]+/g, "");
  return s;
}


function resolveSeriesOverrideJs_(seriesKey, title, seriesTargetOverrides) {
  if (!seriesTargetOverrides || typeof seriesTargetOverrides !== "object") return "";
  const cand = [];
  if (seriesKey) cand.push(String(seriesKey).trim().toLowerCase());
  const fromTitle = makeSeriesPrefixFromTitleJs_(title);
  if (fromTitle) cand.push(String(fromTitle).trim().toLowerCase());
  const keys = Object.keys(seriesTargetOverrides);
  for (let i = 0; i < keys.length; i++) {
    const k = keys[i];
    const v = String(seriesTargetOverrides[k] || "").trim().toLowerCase();
    if (v !== "physical" && v !== "ebook") continue;
    const kn = String(k || "").trim().toLowerCase();
    const kp = String(makeSeriesPrefixFromTitleJs_(k) || "").trim().toLowerCase();
    if (cand.indexOf(kn) >= 0 || (kp && cand.indexOf(kp) >= 0)) return v;
  }
  return "";
}

function refreshAndFixSheets_(physicalPublishers, ebookPublishers, defaultTarget, seriesTargetOverrides) {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  const sPhys = ensureSheet_(ss, SHEET_WISHLIST, WISHLIST_HEADERS, "#1e3a8a");
  const sEbook = ensureSheet_(ss, SHEET_EBOOK_WISHLIST, WISHLIST_HEADERS, "#0f766e");
  const sPur = ensureSheet_(ss, SHEET_PURCHASED, PURCHASED_HEADERS, "#14532d");

  const migratedPhys = migrateSheetSchemaIfNeeded_(sPhys, WISHLIST_HEADERS, true, physicalPublishers, ebookPublishers, defaultTarget);
  const migratedEbook = migrateSheetSchemaIfNeeded_(sEbook, WISHLIST_HEADERS, true, physicalPublishers, ebookPublishers, defaultTarget);
  const migratedPur = migrateSheetSchemaIfNeeded_(sPur, PURCHASED_HEADERS, false, physicalPublishers, ebookPublishers, defaultTarget);

  const allRows = [];
  if (sPhys.getLastRow() > 1) {
    allRows.push.apply(allRows, sPhys.getRange(2, 1, sPhys.getLastRow() - 1, WISHLIST_HEADERS.length).getValues());
  }
  if (sEbook.getLastRow() > 1) {
    allRows.push.apply(allRows, sEbook.getRange(2, 1, sEbook.getLastRow() - 1, WISHLIST_HEADERS.length).getValues());
  }
  const purRows = (sPur.getLastRow() > 1)
    ? sPur.getRange(2, 1, sPur.getLastRow() - 1, PURCHASED_HEADERS.length).getValues()
    : [];

  const seriesVotes = {};
  const legacyTitlePub = {};
  function addVote_(prefix, pub, w) {
    if (!prefix || prefix.length < 2 || !pub) return;
    if (!seriesVotes[prefix]) seriesVotes[prefix] = {};
    seriesVotes[prefix][pub] = (seriesVotes[prefix][pub] || 0) + w;
  }

  const legacyInfo = readLegacySheets_();
  for (let i = 0; i < legacyInfo.legacy_unbought.length; i++) {
    const it = legacyInfo.legacy_unbought[i];
    if (it.title && it.publisher) {
      legacyTitlePub[it.title] = it.publisher;
      addVote_(makeSeriesPrefixFromTitleJs_(it.title), it.publisher, 2);
    }
  }
  for (let i = 0; i < legacyInfo.legacy_bought.length; i++) {
    const it = legacyInfo.legacy_bought[i];
    if (it.title && it.publisher) {
      addVote_(makeSeriesPrefixFromTitleJs_(it.title), it.publisher, 2);
    }
  }
  for (let i = 0; i < allRows.length; i++) {
    allRows[i][5] = normalizePublisherJs_(allRows[i][5]);
    if (allRows[i][5]) addVote_(extractSeriesPrefixForSort_(allRows[i]), allRows[i][5], 3);
  }
  for (let i = 0; i < purRows.length; i++) {
    purRows[i][5] = normalizePublisherJs_(purRows[i][5]);
    if (purRows[i][5]) addVote_(extractSeriesPrefixForSort_(purRows[i]), purRows[i][5], 3);
  }

  const seriesPubMap = {};
  for (const sk in seriesVotes) {
    let bestP = "";
    let bestC = -1;
    for (const p in seriesVotes[sk]) {
      if (seriesVotes[sk][p] > bestC) { bestC = seriesVotes[sk][p]; bestP = p; }
    }
    if (bestP) seriesPubMap[sk] = bestP;
  }

  let inferredWishlist = 0;
  const seen = {};
  const newPhys = [];
  const newEbook = [];
  for (let i = 0; i < allRows.length; i++) {
    const row = allRows[i];
    const title = String(row[1] || "").trim();
    if (!title) continue;
    const key = String(row[COL_KEY] || title).trim();
    if (seen[key]) continue;
    seen[key] = true;

    let pub = normalizePublisherJs_(row[5]);
    if (!pub) {
      const sk = extractSeriesPrefixForSort_(row);
      pub = legacyTitlePub[title] || seriesPubMap[sk] || seriesPubMap[makeSeriesPrefixFromTitleJs_(title)] || "";
      if (pub) inferredWishlist++;
    }
    row[5] = pub;
    row[6] = normalizeDateJs_(row[6]);
    row[7] = normalizePriceJs_(row[7]);
    row[8] = normalizePriceJs_(row[8]);
    row[11] = normalizeDateJs_(row[11]);
    row[COL_ISBN] = normalizeIsbnJs_(row[COL_ISBN]);

    const skForRoute = extractSeriesPrefixForSort_(row);
    const ovRoute = resolveSeriesOverrideJs_(skForRoute, title, seriesTargetOverrides);
    const goPhysical = ovRoute
      ? (ovRoute === "physical")
      : isPhysicalPublisherJs_(pub, physicalPublishers, ebookPublishers, defaultTarget);
    row[COL_MEDIA] = goPhysical ? "實體書" : "電子書";
    if (!String(row[COL_REC_ID] || "").trim()) row[COL_REC_ID] = generateRecordIdJs_();
    if (goPhysical) {
      newPhys.push(row);
    } else {
      newEbook.push(row);
    }
  }

  sort15ColRows_(newPhys);
  sort15ColRows_(newEbook);

  safeRewriteSheetRows_(sPhys, WISHLIST_HEADERS.length, newPhys, true, true);
  safeRewriteSheetRows_(sEbook, WISHLIST_HEADERS.length, newEbook, true, true);

  let inferredPurchased = 0;
  for (let i = 0; i < purRows.length; i++) {
    let pub = normalizePublisherJs_(purRows[i][5]);
    if (!pub) {
      const sk = extractSeriesPrefixForSort_(purRows[i]);
      const title = String(purRows[i][1] || "").trim();
      pub = seriesPubMap[sk] || seriesPubMap[makeSeriesPrefixFromTitleJs_(title)] || "";
      if (pub) inferredPurchased++;
    }
    purRows[i][0] = normalizeDateJs_(purRows[i][0]) || purRows[i][0];
    purRows[i][5] = pub;
    purRows[i][6] = normalizeDateJs_(purRows[i][6]);
    purRows[i][7] = normalizePriceJs_(purRows[i][7]);
    purRows[i][8] = normalizePriceJs_(purRows[i][8]);
    purRows[i][11] = normalizeDateJs_(purRows[i][11]);
    if (!normalizeMediaTypeJs_(purRows[i][COL_MEDIA], "")) {
      const stLow = String(purRows[i][9] || "").toLowerCase();
      const urlLow = String(purRows[i][10] || "").toLowerCase();
      purRows[i][COL_MEDIA] = (stLow.indexOf("bookwalker") >= 0 || urlLow.indexOf("bookwalker") >= 0) ? "電子書" : "實體書";
    }
    purRows[i][COL_ISBN] = normalizeIsbnJs_(purRows[i][COL_ISBN]);
    if (!String(purRows[i][COL_REC_ID] || "").trim()) purRows[i][COL_REC_ID] = generateRecordIdJs_();
  }
  if (purRows.length > 0) {
    sort15ColRows_(purRows);
    apply15ColFormats_(sPur, purRows.length, true);
    sPur.getRange(2, 1, purRows.length, PURCHASED_HEADERS.length).setValues(purRows);
  }

  return {
    physical_count: newPhys.length,
    ebook_count: newEbook.length,
    inferred_wishlist_pubs: inferredWishlist,
    inferred_purchased_pubs: inferredPurchased,
    schema_migrated: migratedPhys || migratedEbook || migratedPur
  };
}


function transferFromSingleSheet_(ss, sheetName, purchasedSheet, bookKeys) {
  const sheet = ss.getSheetByName(sheetName);
  if (!sheet || sheet.getLastRow() <= 1) return 0;
  migrateSheetSchemaIfNeeded_(sheet, WISHLIST_HEADERS, true);

  const numRows = sheet.getLastRow() - 1;
  const rows = sheet.getRange(2, 1, numRows, WISHLIST_HEADERS.length).getValues();

  const keySet = {};
  const hasExplicitKeys = bookKeys && bookKeys.length > 0;
  if (hasExplicitKeys) {
    for (let i = 0; i < bookKeys.length; i++) keySet[bookKeys[i]] = true;
  }

  const today = Utilities.formatDate(new Date(), Session.getScriptTimeZone(), "yyyy-MM-dd");
  const remain = [];
  const moved = [];

  for (let i = 0; i < rows.length; i++) {
    const row = rows[i];
    const isChecked = row[0] === true || row[0] === "TRUE";
    const key = String(row[COL_KEY] || row[1] || "");
    const match = hasExplicitKeys ? !!keySet[key] : isChecked;

    if (match) {
      row[5] = normalizePublisherJs_(row[5]);
      row[6] = normalizeDateJs_(row[6]);
      row[7] = normalizePriceJs_(row[7]);
      row[8] = normalizePriceJs_(row[8]);
      row[COL_MEDIA] = (sheetName === SHEET_EBOOK_WISHLIST) ? "電子書" : "實體書";
      row[COL_ISBN] = normalizeIsbnJs_(row[COL_ISBN]);
      if (!String(row[COL_REC_ID] || "").trim()) row[COL_REC_ID] = generateRecordIdJs_();
      appendCloudRollback_("transfer", "transfer", sheetName, row[COL_REC_ID], String(row[1] || ""), rowArrayToObject_(WISHLIST_HEADERS, row));
      moved.push([today].concat(row.slice(1)));
    } else {
      remain.push(row);
    }
  }

  if (moved.length > 0) {
    const existingPur = (purchasedSheet.getLastRow() > 1)
      ? purchasedSheet.getRange(2, 1, purchasedSheet.getLastRow() - 1, PURCHASED_HEADERS.length).getValues()
      : [];
    const byKeyIdx = {};
    const byBaseIdx = {};
    const byTitleIdx = {};
    for (let pi = 0; pi < existingPur.length; pi++) {
      const pk = String(existingPur[pi][COL_KEY] || existingPur[pi][1] || "").trim();
      const pb = baseVolKeyFromKeyJs_(pk);
      const pt = normTitleDenseGas_(existingPur[pi][1]);
      if (pk && byKeyIdx[pk] === undefined) byKeyIdx[pk] = pi;
      if (pb && byBaseIdx[pb] === undefined) byBaseIdx[pb] = pi;
      if (pt && byTitleIdx[pt] === undefined) byTitleIdx[pt] = pi;
    }
    const toAppend = [];
    let modifiedExisting = false;
    for (let mi = 0; mi < moved.length; mi++) {
      const mr = moved[mi];
      const mk = String(mr[COL_KEY] || mr[1] || "").trim();
      const mb = baseVolKeyFromKeyJs_(mk);
      const mt = normTitleDenseGas_(mr[1]);
      const hitIdx = (byKeyIdx[mk] !== undefined) ? byKeyIdx[mk]
        : ((mb && byBaseIdx[mb] !== undefined) ? byBaseIdx[mb]
          : ((mt && byTitleIdx[mt] !== undefined) ? byTitleIdx[mt] : -1));
      if (hitIdx >= 0) {
        const cur = existingPur[hitIdx];
        const nextM = mergeMediaTypeJs_(cur[COL_MEDIA] || "實體書", mr[COL_MEDIA]);
        if (cur[COL_MEDIA] !== nextM) {
          cur[COL_MEDIA] = nextM;
          modifiedExisting = true;
        }
      } else {
        toAppend.push(mr);
      }
    }
    if (modifiedExisting && existingPur.length > 0) {
      purchasedSheet.getRange(2, 1, existingPur.length, PURCHASED_HEADERS.length).setValues(existingPur);
    }
    if (toAppend.length > 0) {
      const pStart = purchasedSheet.getLastRow() + 1;
      purchasedSheet.getRange(pStart, 1, toAppend.length, PURCHASED_HEADERS.length).setValues(toAppend);
    }
    safeRewriteSheetRows_(sheet, WISHLIST_HEADERS.length, remain, true, true);
  }
  return moved.length;
}


function transferCheckedPurchased_(bookKeys, sourceSheet) {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  const purchasedSheet = ensureSheet_(ss, SHEET_PURCHASED, PURCHASED_HEADERS, "#14532d");
  migrateSheetSchemaIfNeeded_(purchasedSheet, PURCHASED_HEADERS, false);

  let total = 0;
  if (sourceSheet === "physical" || sourceSheet === "both" || !sourceSheet) {
    total += transferFromSingleSheet_(ss, SHEET_WISHLIST, purchasedSheet, bookKeys);
  }
  if (sourceSheet === "ebook" || sourceSheet === "both" || !sourceSheet) {
    total += transferFromSingleSheet_(ss, SHEET_EBOOK_WISHLIST, purchasedSheet, bookKeys);
  }
  if (total > 0) {
    sortPurchasedSheet_();
  }
  return total;
}


/**
 * 將誤移入「已購買清單(新)」的書籍退回「待購買清單」或「電子書待購買清單」（三段精準比對防誤刪）
 */
function revertPurchasedBooks_(bookKeys, title, isbn, targetSheet, physicalPublishers, ebookPublishers, defaultTarget) {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  const purchasedSheet = ss.getSheetByName(SHEET_PURCHASED);
  if (!purchasedSheet || purchasedSheet.getLastRow() <= 1) {
    return { reverted: 0, destination: "" };
  }
  migrateSheetSchemaIfNeeded_(purchasedSheet, PURCHASED_HEADERS, false);

  const numRows = purchasedSheet.getLastRow() - 1;
  const rows = purchasedSheet.getRange(2, 1, numRows, PURCHASED_HEADERS.length).getValues();

  const keySet = {};
  if (Array.isArray(bookKeys)) {
    for (let i = 0; i < bookKeys.length; i++) {
      const k = String(bookKeys[i] || "").trim();
      if (k) keySet[k] = true;
    }
  }
  const hasKeys = Object.keys(keySet).length > 0;
  const normIsbn = normalizeIsbnJs_(isbn || "");
  const normTitle = String(title || "").trim();

  // Pass 1：先精準比對辨識鍵
  const matchedIdx = {};
  let matchCount = 0;
  if (hasKeys) {
    for (let i = 0; i < rows.length; i++) {
      const rk = String(rows[i][COL_KEY] || rows[i][1] || "").trim();
      if (rk && keySet[rk]) {
        matchedIdx[i] = true;
        matchCount++;
      }
    }
  }
  // Pass 2：若辨識鍵未命中，改以 ISBN 比對第一筆
  if (matchCount === 0 && normIsbn) {
    for (let i = 0; i < rows.length; i++) {
      if (normalizeIsbnJs_(rows[i][COL_ISBN]) === normIsbn) {
        matchedIdx[i] = true;
        matchCount++;
        break;
      }
    }
  }
  // Pass 3：最後以完整書名比對第一筆
  if (matchCount === 0 && normTitle) {
    for (let i = 0; i < rows.length; i++) {
      if (String(rows[i][1] || "").trim() === normTitle) {
        matchedIdx[i] = true;
        matchCount++;
        break;
      }
    }
  }

  if (matchCount === 0) {
    return { reverted: 0, destination: "" };
  }

  const remain = [];
  const toPhys = [];
  const toEbook = [];
  for (let i = 0; i < rows.length; i++) {
    if (!matchedIdx[i]) {
      remain.push(rows[i]);
      continue;
    }
    const r = rows[i].slice();
    r[5] = normalizePublisherJs_(r[5]);
    r[6] = normalizeDateJs_(r[6]);
    r[7] = normalizePriceJs_(r[7]);
    r[8] = normalizePriceJs_(r[8]);
    r[11] = normalizeDateJs_(r[11]);
    r[COL_ISBN] = normalizeIsbnJs_(r[COL_ISBN]);

    let dest = targetSheet;
    if (dest !== "physical" && dest !== "ebook") {
      const mediaCol = normalizeMediaTypeJs_(r[COL_MEDIA], "");
      const noteStr = String(r[COL_NOTE] || "");
      if (mediaCol === "電子書" || noteStr.indexOf("電子書") >= 0) dest = "ebook";
      else if (mediaCol === "實體書") dest = "physical";
      else if (isPhysicalPublisherJs_(r[5], physicalPublishers, ebookPublishers, defaultTarget)) dest = "physical";
      else dest = "ebook";
    }
    if (!String(r[COL_REC_ID] || "").trim()) r[COL_REC_ID] = generateRecordIdJs_();
    if (dest === "physical") {
      r[COL_MEDIA] = "實體書";
      r[COL_NOTE] = String(r[COL_NOTE] || "").replace(/^\[電子書\]\s*/, "").trim();
      toPhys.push([false].concat(r.slice(1)));
    } else {
      r[COL_MEDIA] = "電子書";
      toEbook.push([false].concat(r.slice(1)));
    }
  }

  sort15ColRows_(remain);
  safeRewriteSheetRows_(purchasedSheet, PURCHASED_HEADERS.length, remain, false, true);

  const destNames = [];
  if (toPhys.length > 0) {
    const sPhys = ensureSheet_(ss, SHEET_WISHLIST, WISHLIST_HEADERS, "#1e3a8a");
    migrateSheetSchemaIfNeeded_(sPhys, WISHLIST_HEADERS, true);
    const startRow = sPhys.getLastRow() + 1;
    sPhys.getRange(startRow, 1, toPhys.length, WISHLIST_HEADERS.length).setValues(toPhys);
    sortWishlistSheetByName_(SHEET_WISHLIST);
    destNames.push(SHEET_WISHLIST);
  }
  if (toEbook.length > 0) {
    const sEbook = ensureSheet_(ss, SHEET_EBOOK_WISHLIST, WISHLIST_HEADERS, "#0f766e");
    migrateSheetSchemaIfNeeded_(sEbook, WISHLIST_HEADERS, true);
    const startRow = sEbook.getLastRow() + 1;
    sEbook.getRange(startRow, 1, toEbook.length, WISHLIST_HEADERS.length).setValues(toEbook);
    sortWishlistSheetByName_(SHEET_EBOOK_WISHLIST);
    destNames.push(SHEET_EBOOK_WISHLIST);
  }

  return {
    reverted: toPhys.length + toEbook.length,
    physical_reverted: toPhys.length,
    ebook_reverted: toEbook.length,
    destination: destNames.join("、")
  };
}


/**
 * v3.0.4：以單列指紋精準定位「單一列」索引（0-based，對應試算表第 idx+2 列），
 * 避免重複錄入的兩筆同鍵書籍被一次誤刪或誤覆寫。
 */
function findSingleRowIndex_(rows, isWishlist, spec, excludedMap) {
  if (!rows || !rows.length || !spec) return -1;
  const ex = excludedMap || {};
  const targetRecId = String(spec.record_id || spec["系統ID"] || "").trim();
  const rowNum = parseInt(spec.row_num || 0, 10) || 0;
  const targetTitle = String(spec.orig_title || spec.title || "").trim();
  const targetKey = String(spec.book_key || "").trim();
  const targetIsbn = normalizeIsbnJs_(spec.orig_isbn || spec.isbn || "");
  const targetDate = normalizeDateJs_(spec.orig_date || "");
  const hasPrice = spec.orig_price !== undefined && spec.orig_price !== null && String(spec.orig_price).trim() !== "";
  const targetPrice = hasPrice ? normalizePriceJs_(spec.orig_price) : "";
  const hasNote = spec.orig_note !== undefined && spec.orig_note !== null && String(spec.orig_note).trim() !== "";
  const targetNote = hasNote ? String(spec.orig_note).trim() : "";

  function rowDate_(row) {
    return normalizeDateJs_(isWishlist ? row[6] : row[0]);
  }
  function rowPrice_(row) {
    const sp = normalizePriceJs_(row[8]);
    return sp !== "" ? sp : normalizePriceJs_(row[7]);
  }
  function rowKey_(row) {
    return String(row[COL_KEY] || row[1] || "").trim();
  }

  // 0. v4.0.0 最高優先：不可變系統ID（絕對唯一、不受改名／排序／換行影響）
  if (targetRecId) {
    for (let i = 0; i < rows.length; i++) {
      if (ex[i]) continue;
      if (String(rows[i][COL_REC_ID] || "").trim() === targetRecId) {
        return i;
      }
    }
  }

  // 1. 最優先：精準列號 _row + 書名驗證（相同重複列也能 100% 鎖定使用者點選的那一列）
  if (rowNum >= 2) {
    const idx = rowNum - 2;
    if (idx >= 0 && idx < rows.length && !ex[idx]) {
      const rt = String(rows[idx][1] || "").trim();
      if (!targetTitle || rt === targetTitle) {
        return idx;
      }
    }
  }

  // 2. 完整指紋比對（書名 + 日期/ISBN/價格/備註）
  if (targetTitle && (targetDate || targetIsbn || hasPrice || hasNote)) {
    for (let i = 0; i < rows.length; i++) {
      if (ex[i]) continue;
      if (String(rows[i][1] || "").trim() !== targetTitle) continue;
      if (targetDate && rowDate_(rows[i]) !== targetDate) continue;
      if (targetIsbn && normalizeIsbnJs_(rows[i][COL_ISBN]) !== targetIsbn) continue;
      if (hasPrice && rowPrice_(rows[i]) !== targetPrice) continue;
      if (hasNote && String(rows[i][12] || "").trim() !== targetNote) continue;
      return i;
    }
  }

  // 3. 書名 + 日期 + 辨識鍵
  if (targetTitle && targetDate) {
    for (let i = 0; i < rows.length; i++) {
      if (ex[i]) continue;
      if (String(rows[i][1] || "").trim() === targetTitle && rowDate_(rows[i]) === targetDate) {
        if (!targetKey || rowKey_(rows[i]) === targetKey) return i;
      }
    }
  }

  // 4. 書名 + 辨識鍵
  if (targetTitle && targetKey) {
    for (let i = 0; i < rows.length; i++) {
      if (ex[i]) continue;
      if (String(rows[i][1] || "").trim() === targetTitle && rowKey_(rows[i]) === targetKey) return i;
    }
  }

  // 5. ISBN
  if (targetIsbn) {
    for (let i = 0; i < rows.length; i++) {
      if (ex[i]) continue;
      if (normalizeIsbnJs_(rows[i][COL_ISBN]) === targetIsbn) return i;
    }
  }

  // 6. 書名
  if (targetTitle) {
    for (let i = 0; i < rows.length; i++) {
      if (ex[i]) continue;
      if (String(rows[i][1] || "").trim() === targetTitle) return i;
    }
  }

  // 7. 辨識鍵
  if (targetKey) {
    for (let i = 0; i < rows.length; i++) {
      if (ex[i]) continue;
      if (rowKey_(rows[i]) === targetKey) return i;
    }
  }
  return -1;
}


/**
 * 從指定分頁（待購買清單／電子書待購買清單／已購買清單(新)）移除指定書籍並維持 15 欄格式與排序
 * v3.0.4：全面改為「嚴格單列命中」防護，避免重複錄入的同鍵書籍被一次刪光。
 */
function deleteBooksFromSheet_(sheetType, bookKeys, titles, isbns, rowSpec) {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  let sheetName = SHEET_PURCHASED;
  let isWishlist = false;
  if (sheetType === "physical") {
    sheetName = SHEET_WISHLIST;
    isWishlist = true;
  } else if (sheetType === "ebook") {
    sheetName = SHEET_EBOOK_WISHLIST;
    isWishlist = true;
  }
  const sheet = ss.getSheetByName(sheetName);
  if (!sheet || sheet.getLastRow() <= 1) {
    return { deleted: 0, sheet: sheetName };
  }
  const headers = isWishlist ? WISHLIST_HEADERS : PURCHASED_HEADERS;
  migrateSheetSchemaIfNeeded_(sheet, headers, isWishlist);

  const numRows = sheet.getLastRow() - 1;
  const rows = sheet.getRange(2, 1, numRows, headers.length).getValues();
  const matchedIdx = {};
  let deleted = 0;

  const bks = Array.isArray(bookKeys) ? bookKeys : [];
  const tls = Array.isArray(titles) ? titles : [];
  const isb = Array.isArray(isbns) ? isbns : [];
  const spec = (rowSpec && typeof rowSpec === "object") ? rowSpec : {};
  const singleOnly = spec.single_only !== false;

  if (singleOnly && (bks.length <= 1 && tls.length <= 1 && isb.length <= 1)) {
    const hit = findSingleRowIndex_(rows, isWishlist, {
      row_num: spec.row_num || 0,
      book_key: bks[0] || "",
      orig_title: tls[0] || "",
      orig_isbn: isb[0] || "",
      orig_date: spec.orig_date || "",
      orig_price: spec.orig_price,
      orig_note: spec.orig_note
    }, matchedIdx);
    if (hit >= 0) {
      matchedIdx[hit] = true;
      deleted = 1;
    }
  } else {
    const count = Math.max(bks.length, tls.length, isb.length);
    for (let k = 0; k < count; k++) {
      const hit = findSingleRowIndex_(rows, isWishlist, {
        book_key: bks[k] || "",
        orig_title: tls[k] || "",
        orig_isbn: isb[k] || ""
      }, matchedIdx);
      if (hit >= 0) {
        matchedIdx[hit] = true;
        deleted++;
      }
    }
  }

  if (deleted === 0) {
    return { deleted: 0, sheet: sheetName };
  }

  const remain = [];
  for (let i = 0; i < rows.length; i++) {
    if (!matchedIdx[i]) remain.push(rows[i]);
  }

  sort15ColRows_(remain);
  safeRewriteSheetRows_(sheet, headers.length, remain, isWishlist, true);

  return { deleted: deleted, sheet: sheetName, remaining: remain.length };
}


/**
 * v3.0.4 / v3.0.5：單次請求跨分頁批次精準刪除指定單列（採先寫後清尾，絕不清空整張表）
 */
function batchDeleteBooks_(items) {
  if (!Array.isArray(items) || items.length === 0) return { deleted: 0, by_sheet: {} };
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  const grouped = { purchased: [], physical: [], ebook: [] };
  for (let i = 0; i < items.length; i++) {
    const it = items[i];
    if (!it) continue;
    const st = String(it.sheet_type || "purchased").toLowerCase();
    if (grouped[st]) grouped[st].push(it);
  }

  let totalDeleted = 0;
  const bySheet = {};
  const types = ["purchased", "physical", "ebook"];
  for (let t = 0; t < types.length; t++) {
    const st = types[t];
    const group = grouped[st];
    if (!group.length) continue;

    const isWishlist = (st === "physical" || st === "ebook");
    const sheetName = st === "physical" ? SHEET_WISHLIST : (st === "ebook" ? SHEET_EBOOK_WISHLIST : SHEET_PURCHASED);
    const sheet = ss.getSheetByName(sheetName);
    if (!sheet || sheet.getLastRow() <= 1) continue;
    const headers = isWishlist ? WISHLIST_HEADERS : PURCHASED_HEADERS;
    migrateSheetSchemaIfNeeded_(sheet, headers, isWishlist);

    const numRows = sheet.getLastRow() - 1;
    const rows = sheet.getRange(2, 1, numRows, headers.length).getValues();
    const matchedIdx = {};
    let groupDeleted = 0;

    for (let gi = 0; gi < group.length; gi++) {
      const hit = findSingleRowIndex_(rows, isWishlist, group[gi], matchedIdx);
      if (hit >= 0) {
        matchedIdx[hit] = true;
        groupDeleted++;
        totalDeleted++;
      }
    }

    if (groupDeleted > 0) {
      const remain = [];
      for (let r = 0; r < rows.length; r++) {
        if (!matchedIdx[r]) remain.push(rows[r]);
      }
      sort15ColRows_(remain);
      safeRewriteSheetRows_(sheet, headers.length, remain, isWishlist, true);
      bySheet[st] = groupDeleted;
    }
  }

  return { deleted: totalDeleted, by_sheet: bySheet };
}


/**
 * v3.0.5：單次原子請求同時完成「精準單列刪除 ＋ 書名集數規格化改名」，
 * 同一張分頁只讀一次、記憶體內完成全部刪除與更新後以 safeRewriteSheetRows_ 一次安全寫回（杜絕半套狀態）！
 */
function batchNormalizeAndDelete_(updateItems, deleteItems) {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  const updByType = { purchased: [], physical: [], ebook: [] };
  const delByType = { purchased: [], physical: [], ebook: [] };
  (updateItems || []).forEach(function (it) {
    if (!it) return;
    const st = (it.sheet_type === "physical" || it.sheet_type === "ebook") ? it.sheet_type : "purchased";
    updByType[st].push(it);
  });
  (deleteItems || []).forEach(function (it) {
    if (!it) return;
    const st = (it.sheet_type === "physical" || it.sheet_type === "ebook") ? it.sheet_type : "purchased";
    delByType[st].push(it);
  });

  let totalUpdated = 0;
  let totalDeleted = 0;
  const bySheet = {};
  const types = ["purchased", "physical", "ebook"];

  for (let ti = 0; ti < types.length; ti++) {
    const st = types[ti];
    const uGroup = updByType[st];
    const dGroup = delByType[st];
    if (!uGroup.length && !dGroup.length) continue;

    const isWishlist = (st !== "purchased");
    const sheetName = st === "physical" ? SHEET_WISHLIST : (st === "ebook" ? SHEET_EBOOK_WISHLIST : SHEET_PURCHASED);
    const sheet = ss.getSheetByName(sheetName);
    if (!sheet || sheet.getLastRow() <= 1) continue;
    const headers = isWishlist ? WISHLIST_HEADERS : PURCHASED_HEADERS;
    migrateSheetSchemaIfNeeded_(sheet, headers, isWishlist);

    const numRows = sheet.getLastRow() - 1;
    const rows = sheet.getRange(2, 1, numRows, headers.length).getValues();
    const deletedIdx = {};
    const touchedIdx = {};
    let gDel = 0;
    let gUpd = 0;

    // 1. 先精準標記刪除列（此時 _row 100% 尚未位移）
    for (let di = 0; di < dGroup.length; di++) {
      const hitD = findSingleRowIndex_(rows, isWishlist, dGroup[di], deletedIdx);
      if (hitD >= 0) {
        deletedIdx[hitD] = true;
        touchedIdx[hitD] = true;
        gDel++;
        totalDeleted++;
      }
    }

    // 2. 再對未刪除列套用欄位更新（已排除 deletedIdx 絕不誤改到即將刪除的列）
    for (let ui = 0; ui < uGroup.length; ui++) {
      const it = uGroup[ui];
      const hitU = findSingleRowIndex_(rows, isWishlist, it, touchedIdx);
      if (hitU < 0) continue;
      touchedIdx[hitU] = true;
      rows[hitU] = applyUpdatesToRow_(rows[hitU], it.updates || {}, isWishlist);
      gUpd++;
      totalUpdated++;
    }

    if (gDel > 0 || gUpd > 0) {
      const remain = [];
      for (let r = 0; r < rows.length; r++) {
        if (deletedIdx[r]) continue;
        const row = rows[r];
        if (!isWishlist) row[0] = normalizeDateJs_(row[0]) || row[0];
        row[5] = normalizePublisherJs_(row[5]);
        row[6] = normalizeDateJs_(row[6]);
        row[7] = normalizePriceJs_(row[7]);
        row[8] = normalizePriceJs_(row[8]);
        row[11] = normalizeDateJs_(row[11]);
        row[COL_ISBN] = normalizeIsbnJs_(row[COL_ISBN]);
        remain.push(row);
      }
      sort15ColRows_(remain);
      safeRewriteSheetRows_(sheet, headers.length, remain, isWishlist, true);
      bySheet[st] = { updated: gUpd, deleted: gDel };
    }
  }

  return { updated: totalUpdated, deleted: totalDeleted, by_sheet: bySheet };
}


/**
 * v3.0.5：一鍵補回先前刪除的完整 15 欄原始資料列（供電腦端「♻️ 操作還原中心」救回誤刪書籍）
 */
function restoreRowsToSheets_(items) {
  if (!Array.isArray(items) || !items.length) return { restored: 0, by_sheet: {} };
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  const grouped = { purchased: [], physical: [], ebook: [] };
  for (let i = 0; i < items.length; i++) {
    const it = items[i];
    if (!it || !it.row) continue;
    const st = (it.sheet_type === "physical" || it.sheet_type === "ebook") ? it.sheet_type : "purchased";
    grouped[st].push(it.row);
  }

  let restored = 0;
  const bySheet = {};
  const types = ["purchased", "physical", "ebook"];
  for (let ti = 0; ti < types.length; ti++) {
    const st = types[ti];
    const list = grouped[st];
    if (!list.length) continue;

    const isWishlist = (st !== "purchased");
    const sheetName = st === "physical" ? SHEET_WISHLIST : (st === "ebook" ? SHEET_EBOOK_WISHLIST : SHEET_PURCHASED);
    const bg = st === "physical" ? "#1e3a8a" : (st === "ebook" ? "#0f766e" : "#14532d");
    const headers = isWishlist ? WISHLIST_HEADERS : PURCHASED_HEADERS;
    const sheet = ensureSheet_(ss, sheetName, headers, bg);
    migrateSheetSchemaIfNeeded_(sheet, headers, isWishlist);

    const existing = (sheet.getLastRow() > 1)
      ? sheet.getRange(2, 1, sheet.getLastRow() - 1, headers.length).getValues()
      : [];

    for (let j = 0; j < list.length; j++) {
      const r = list[j] || {};
      const title = String(r["書名"] || r.title || "").trim();
      if (!title) continue;
      const firstCol = isWishlist
        ? false
        : (normalizeDateJs_(r["購買日期"] || r.purchased_date || "") || String(r["購買日期"] || ""));
      const defMedia = st === "ebook" ? "電子書" : "實體書";
      existing.push([
        firstCol,
        title,
        String(r["集數"] !== undefined ? r["集數"] : (r.volume_label || "")),
        String(r["版本"] || r.edition || "普通版"),
        String(r["作者"] || r.author || ""),
        normalizePublisherJs_(r["出版社"] || r.publisher || ""),
        normalizeDateJs_(r["出版日"] || r.publish_date || ""),
        normalizePriceJs_(r["定價"] !== undefined ? r["定價"] : r.list_price),
        normalizePriceJs_(r["優惠價"] !== undefined ? r["優惠價"] : r.sale_price),
        String(r["書店來源"] || r.store || ""),
        String(r["連結"] || r.url || ""),
        normalizeDateJs_(r["加入日期"] || r.added_date || ""),
        String(r["備註"] || r.note || ""),
        normalizeMediaTypeJs_(r["載體類型"] || r.media_type || "", defMedia),
        String(r["閱讀進度"] || r.read_status || ""),
        normalizeRatingJs_(r["個人評分"] !== undefined ? r["個人評分"] : r.rating),
        String(r["書櫃位置"] || r.location || ""),
        String(r["書況"] || r.condition || ""),
        String(r["借閱狀態"] || r.loan_status || ""),
        String(r["社團"] || r.circle || ""),
        normalizeIsbnJs_(r["ISBN"] || r.isbn || ""),
        String(r["辨識鍵"] || r.book_key || title),
        String(r["系統ID"] || r.record_id || "").trim() || generateRecordIdJs_(),
        String(r["系列名"] || r.series_name || "").trim() || extractSeriesNameGas_(title),
        normalizeSignedJs_(r["簽名書"] !== undefined ? r["簽名書"] : (r.signed_book !== undefined ? r.signed_book : r.is_signed)),
        normalizeCompletedJs_(r["完結"] !== undefined ? r["完結"] : (r.completed_book !== undefined ? r.completed_book : r.is_completed)) || (isFinalVolumeTitleJs_(title) ? "是" : ""),
        String(r["繪師"] !== undefined ? r["繪師"] : (r.illustrator || "")).trim(),
        String(r["作品群組"] !== undefined ? r["作品群組"] : (r.work_group || "")).trim(),
        String(r["閱讀心得"] !== undefined ? r["閱讀心得"] : (r.reading_note || "")).trim()
      ]);
      restored++;
    }

    sort15ColRows_(existing);
    safeRewriteSheetRows_(sheet, headers.length, existing, isWishlist, true);
    bySheet[st] = list.length;
  }

  return { restored: restored, by_sheet: bySheet };
}


/**
 * 單筆即時編輯（支援待購買清單／電子書待購買清單／已購買清單(新) 與結構化備註標籤）
 */
function updateBookRow_(sheetType, bookKey, origTitle, origIsbn, updates, recordId) {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  let sheetName = SHEET_PURCHASED;
  let isWishlist = false;
  if (sheetType === "physical") { sheetName = SHEET_WISHLIST; isWishlist = true; }
  else if (sheetType === "ebook") { sheetName = SHEET_EBOOK_WISHLIST; isWishlist = true; }
  const sheet = ss.getSheetByName(sheetName);
  if (!sheet || sheet.getLastRow() <= 1) {
    return { updated: 0, sheet: sheetName };
  }
  const headers = isWishlist ? WISHLIST_HEADERS : PURCHASED_HEADERS;
  migrateSheetSchemaIfNeeded_(sheet, headers, isWishlist);

  const numRows = sheet.getLastRow() - 1;
  const rows = sheet.getRange(2, 1, numRows, headers.length).getValues();
  const hitIdx = findSingleRowIndex_(rows, isWishlist, {
    record_id: recordId || "",
    book_key: bookKey || "",
    orig_title: origTitle || "",
    orig_isbn: origIsbn || ""
  }, {});
  if (hitIdx < 0) {
    return { updated: 0, sheet: sheetName };
  }

  const r = applyUpdatesToRow_(rows[hitIdx], updates || {}, isWishlist);
  rows[hitIdx] = r;
  apply23ColFormats_(sheet, numRows, !isWishlist);
  sheet.getRange(2, 1, numRows, headers.length).setValues(rows);
  if (isWishlist) {
    sheet.getRange(2, 1, numRows, 1).insertCheckboxes();
    sortWishlistSheetByName_(sheetName);
  } else {
    sortPurchasedSheet_();
  }
  return { updated: 1, sheet: sheetName, title: r[1], record_id: r[COL_REC_ID] };
}


/**
 * 將待購書籍在「待購買清單（實體）」⇄「電子書待購買清單」間安全搬移（同步更新載體類型欄位）
 */
function moveWishlistTarget_(fromSheet, toSheet, bookKey, title, isbn, recordId) {
  if (fromSheet === toSheet) return { moved: 0, destination: "" };
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  const srcName = (fromSheet === "ebook") ? SHEET_EBOOK_WISHLIST : SHEET_WISHLIST;
  const dstName = (toSheet === "ebook") ? SHEET_EBOOK_WISHLIST : SHEET_WISHLIST;
  const dstBg = (toSheet === "ebook") ? "#0f766e" : "#1e3a8a";

  const srcSheet = ss.getSheetByName(srcName);
  if (!srcSheet || srcSheet.getLastRow() <= 1) return { moved: 0, destination: dstName };
  migrateSheetSchemaIfNeeded_(srcSheet, WISHLIST_HEADERS, true);

  const numRows = srcSheet.getLastRow() - 1;
  const rows = srcSheet.getRange(2, 1, numRows, WISHLIST_HEADERS.length).getValues();
  const hitIdx = findSingleRowIndex_(rows, true, {
    record_id: recordId || "",
    book_key: bookKey || "",
    orig_title: title || "",
    orig_isbn: isbn || ""
  }, {});
  if (hitIdx < 0) return { moved: 0, destination: dstName };

  const movedRow = rows[hitIdx].slice();
  movedRow[0] = false;
  movedRow[COL_MEDIA] = (toSheet === "ebook") ? "電子書" : "實體書";
  if (!String(movedRow[COL_REC_ID] || "").trim()) movedRow[COL_REC_ID] = generateRecordIdJs_();
  const remain = [];
  for (let i = 0; i < rows.length; i++) {
    if (i !== hitIdx) remain.push(rows[i]);
  }

  safeRewriteSheetRows_(srcSheet, WISHLIST_HEADERS.length, remain, true, true);

  const dstSheet = ensureSheet_(ss, dstName, WISHLIST_HEADERS, dstBg);
  migrateSheetSchemaIfNeeded_(dstSheet, WISHLIST_HEADERS, true);
  dstSheet.getRange(dstSheet.getLastRow() + 1, 1, 1, WISHLIST_HEADERS.length).setValues([movedRow]);
  sortWishlistSheetByName_(dstName);

  return { moved: 1, from: srcName, destination: dstName, title: String(movedRow[1] || ""), record_id: movedRow[COL_REC_ID] };
}


/**
 * v3.0.0 / v4.0.0：動態讀取使用者在設定頁勾選的任意額外自訂分頁（自動跳過全部隱藏系統分頁）
 */
function readExtraSheetsDynamic_(sheetNames) {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  const extraSheets = {};
  const stdSet = {};
  stdSet[SHEET_WISHLIST] = true;
  stdSet[SHEET_EBOOK_WISHLIST] = true;
  stdSet[SHEET_PURCHASED] = true;
  stdSet[SHEET_TRACKED] = true;

  for (let i = 0; i < sheetNames.length; i++) {
    const name = String(sheetNames[i] || "").trim();
    if (!name || stdSet[name] || isHiddenSystemSheet_(name)) continue;
    const sh = ss.getSheetByName(name);
    if (!sh || sh.getLastRow() < 1) {
      extraSheets[name] = [];
      continue;
    }
    const lastRow = sh.getLastRow();
    const lastCol = Math.min(Math.max(1, sh.getLastColumn()), 20);
    const values = sh.getRange(1, 1, lastRow, lastCol).getValues();
    const header = values[0].map(function (x) { return String(x || "").trim(); });
    let titleCol = header.indexOf("書名");
    let startRow = 1;
    if (titleCol < 0) {
      titleCol = header.indexOf("作品名");
    }
    if (titleCol < 0) {
      // 若無「書名」表頭，自動偵測首列是否像標題列，並掃描第 1 欄（多欄舊表如未購買則掃描非空儲存格）
      const looksHeader = header.some(function (h) { return h === "集數" || h === "作者" || h === "出版社" || h === "已購買"; });
      startRow = looksHeader ? 1 : 0;
      titleCol = 0;
    }
    const items = [];
    for (let r = startRow; r < values.length; r++) {
      const row = values[r];
      if (header.indexOf("書名") >= 0 || header.indexOf("作品名") >= 0) {
        const t = String(row[titleCol] || "").trim();
        if (t) items.push({ title: t, source_sheet: name });
      } else {
        // 多欄簡易書單：收集該列中看似書名的儲存格（排除純數字與日期）
        let foundInRow = false;
        for (let c = 0; c < row.length; c++) {
          const v = String(row[c] || "").trim();
          if (!v || v.length < 2 || /^\d+(\.\d+)?$/.test(v) || /^20\d{2}[/-]\d{1,2}[/-]\d{1,2}/.test(v)) continue;
          if (c === 0 || lastCol <= 6) {
            items.push({ title: v, source_sheet: name });
            foundInRow = true;
            if (lastCol > 6) break;
          }
        }
        if (!foundInRow) {
          const v0 = String(row[0] || "").trim();
          if (v0 && v0.length >= 2) items.push({ title: v0, source_sheet: name });
        }
      }
    }
    extraSheets[name] = items;
  }
  return { extra_sheets: extraSheets };
}


/**
 * v3.0.3：單次請求高效批次更新多筆書籍欄位（依分頁分組，記憶體一次改完、最後寫回與排序 1 次！）
 */
function batchUpdateBooks_(items) {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  const byType = { physical: [], ebook: [], purchased: [] };
  for (let i = 0; i < items.length; i++) {
    const it = items[i] || {};
    const st = (it.sheet_type === "physical" || it.sheet_type === "ebook") ? it.sheet_type : "purchased";
    byType[st].push(it);
  }

  let updated = 0;
  const types = ["purchased", "physical", "ebook"];
  for (let ti = 0; ti < types.length; ti++) {
    const st = types[ti];
    const group = byType[st];
    if (!group.length) continue;

    const isWishlist = (st !== "purchased");
    const sheetName = (st === "physical") ? SHEET_WISHLIST : (st === "ebook" ? SHEET_EBOOK_WISHLIST : SHEET_PURCHASED);
    const sheet = ss.getSheetByName(sheetName);
    if (!sheet || sheet.getLastRow() <= 1) continue;
    const headers = isWishlist ? WISHLIST_HEADERS : PURCHASED_HEADERS;
    migrateSheetSchemaIfNeeded_(sheet, headers, isWishlist);

    const numRows = sheet.getLastRow() - 1;
    const rows = sheet.getRange(2, 1, numRows, headers.length).getValues();
    const touchedIdx = {};
    let groupUpdated = 0;

    for (let gi = 0; gi < group.length; gi++) {
      const it = group[gi];
      const hasRecId = Boolean(String(it.record_id || "").trim());
      const hitIdx = findSingleRowIndex_(rows, isWishlist, it, hasRecId ? {} : touchedIdx);
      if (hitIdx < 0) continue;

      if (!hasRecId) touchedIdx[hitIdx] = true;
      rows[hitIdx] = applyUpdatesToRow_(rows[hitIdx], it.updates || {}, isWishlist);
      groupUpdated++;
      updated++;
    }

    if (groupUpdated > 0) {
      for (let r = 0; r < rows.length; r++) {
        if (!isWishlist) rows[r][0] = normalizeDateJs_(rows[r][0]) || rows[r][0];
        rows[r][5] = normalizePublisherJs_(rows[r][5]);
        rows[r][6] = normalizeDateJs_(rows[r][6]);
        rows[r][7] = normalizePriceJs_(rows[r][7]);
        rows[r][8] = normalizePriceJs_(rows[r][8]);
        rows[r][11] = normalizeDateJs_(rows[r][11]);
        rows[r][COL_ISBN] = normalizeIsbnJs_(rows[r][COL_ISBN]);
      }
      sort15ColRows_(rows);
      apply15ColFormats_(sheet, numRows, !isWishlist);
      sheet.getRange(2, 1, numRows, headers.length).setValues(rows);
      if (isWishlist) {
        sheet.getRange(2, 1, numRows, 1).insertCheckboxes();
      }
    }
  }
  return { updated: updated, total: items.length };
}


/**
 * v3.0.0：單次請求批次將多筆待購書籍在「實體待購買清單」⇄「電子書待購買清單」間互轉
 */
function batchMoveWishlist_(fromSheet, toSheet, items) {
  let moved = 0;
  let destination = (toSheet === "ebook") ? SHEET_EBOOK_WISHLIST : SHEET_WISHLIST;
  for (let i = 0; i < items.length; i++) {
    const it = items[i] || {};
    const res = moveWishlistTarget_(
      fromSheet,
      toSheet,
      it.book_key || "",
      it.title || "",
      it.isbn || ""
    );
    if (res && res.moved) {
      moved += Number(res.moved || 0);
      if (res.destination) destination = res.destination;
    }
  }
  return { moved: moved, total: items.length, destination: destination };
}


/**
 * v3.0.0：將不含密鑰的個人規則快照安全備份至隱藏分頁 _BookTracker設定備份
 */
function saveSettingsBackup_(snapshot) {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  let sh = ss.getSheetByName(SHEET_SETTINGS_BACKUP);
  if (!sh) {
    sh = ss.insertSheet(SHEET_SETTINGS_BACKUP);
    sh.hideSheet();
  }
  const nowStr = Utilities.formatDate(new Date(), Session.getScriptTimeZone() || "Asia/Taipei", "yyyy-MM-dd HH:mm:ss");
  const jsonStr = JSON.stringify(snapshot || {});
  sh.getRange(1, 1, 2, 3).setValues([
    ["備份時間", "版本", "JSON內容"],
    [nowStr, GAS_VERSION, jsonStr]
  ]);
  try { sh.hideSheet(); } catch (_) {}
  bumpSheetRevision_();
  return { saved: true, updated_at: nowStr, bytes: jsonStr.length };
}


function loadSettingsBackup_() {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  const sh = ss.getSheetByName(SHEET_SETTINGS_BACKUP);
  if (!sh || sh.getLastRow() < 2) {
    return { found: false, snapshot: null };
  }
  const row = sh.getRange(2, 1, 1, 3).getValues()[0];
  const raw = String(row[2] || "").trim();
  if (!raw) return { found: false, snapshot: null };
  try {
    return {
      found: true,
      updated_at: String(row[0] || ""),
      version: String(row[1] || ""),
      snapshot: JSON.parse(raw)
    };
  } catch (err) {
    return { found: false, error: "備份 JSON 解析失敗：" + err };
  }
}


/**
 * v4.0.0：將電腦端已抓取的特別關注／追蹤／當月新書與預算摘要寫入 _BookTracker設定備份 第 3 列（供手機 App 同步檢視）
 */
function saveMobileNewbooksSnapshot_(payload) {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  let sh = ss.getSheetByName(SHEET_SETTINGS_BACKUP);
  if (!sh) {
    sh = ss.insertSheet(SHEET_SETTINGS_BACKUP);
    sh.getRange(1, 1, 1, 3).setValues([["備份時間", "版本", "JSON內容"]]);
    sh.hideSheet();
  }
  const nowStr = Utilities.formatDate(new Date(), Session.getScriptTimeZone() || "Asia/Taipei", "yyyy-MM-dd HH:mm:ss");
  const safePayload = (payload && typeof payload === "object") ? payload : {};
  const jsonStr = JSON.stringify(safePayload);
  // Google Sheets 單儲存格上限 50,000 字元；保守截斷防爆格
  const trimmedStr = jsonStr.length > 46000 ? JSON.stringify({
    updated_at: nowStr,
    newbooks: (safePayload.newbooks || []).slice(0, 60),
    budget: safePayload.budget || {},
    tracked_summary: (safePayload.tracked_summary || []).slice(0, 60)
  }) : jsonStr;
  sh.getRange(3, 1, 1, 3).setValues([[nowStr, "mobile_newbooks", trimmedStr]]);
  try { sh.hideSheet(); } catch (_) {}
  return { saved: true, updated_at: nowStr, bytes: trimmedStr.length };
}


function loadMobileNewbooksSnapshot_() {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  const sh = ss.getSheetByName(SHEET_SETTINGS_BACKUP);
  if (!sh || sh.getLastRow() < 3) return { updated_at: "", newbooks: [], budget: {}, tracked_summary: [] };
  const row = sh.getRange(3, 1, 1, 3).getValues()[0];
  const raw = String(row[2] || "").trim();
  if (!raw) return { updated_at: "", newbooks: [], budget: {}, tracked_summary: [] };
  try {
    const parsed = JSON.parse(raw);
    parsed.updated_at = parsed.updated_at || String(row[0] || "");
    return parsed;
  } catch (_) {
    return { updated_at: "", newbooks: [], budget: {}, tracked_summary: [] };
  }
}


/* ==================== v4.0.0 隱藏系統分頁（同步日誌・雲端回滾庫・手機精簡索引・分頁保護鎖・批次同步） ==================== */

function appendSyncLog_(source, opId, actionName, sheetName, recordId, title, changeObj, rev) {
  try {
    const ss = SpreadsheetApp.getActiveSpreadsheet();
    const sh = ensureHiddenSheet_(ss, SHEET_SYNC_LOG, SYNC_LOG_HEADERS);
    const nowStr = Utilities.formatDate(new Date(), Session.getScriptTimeZone() || "Asia/Taipei", "yyyy-MM-dd HH:mm:ss");
    sh.appendRow([
      Number(rev || getSheetRevision_()),
      nowStr,
      String(source || "unknown"),
      String(opId || ""),
      String(actionName || ""),
      String(sheetName || ""),
      String(recordId || ""),
      String(title || ""),
      JSON.stringify(changeObj || {})
    ]);
    // 維持最多 300 筆（自動裁剪最舊列）
    const total = sh.getLastRow() - 1;
    if (total > 320) {
      sh.deleteRows(2, total - 300);
    }
  } catch (err) {
    Logger.log("appendSyncLog_ error: " + err);
  }
}


function getProcessedOpIdSet_() {
  const seen = {};
  try {
    const ss = SpreadsheetApp.getActiveSpreadsheet();
    const sh = ss.getSheetByName(SHEET_SYNC_LOG);
    if (!sh || sh.getLastRow() <= 1) return seen;
    const vals = sh.getRange(2, 4, sh.getLastRow() - 1, 1).getValues();
    for (let i = 0; i < vals.length; i++) {
      const id = String(vals[i][0] || "").trim();
      if (id) seen[id] = true;
    }
  } catch (_) {}
  return seen;
}


function getChangesSince_(sinceRev) {
  const revCutoff = parseInt(sinceRev || "0", 10) || 0;
  const curRev = getSheetRevision_();
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  const sh = ss.getSheetByName(SHEET_SYNC_LOG);
  const changes = [];
  if (sh && sh.getLastRow() > 1) {
    const vals = sh.getRange(2, 1, sh.getLastRow() - 1, SYNC_LOG_HEADERS.length).getValues();
    for (let i = 0; i < vals.length; i++) {
      const rRev = parseInt(vals[i][0] || "0", 10) || 0;
      if (rRev > revCutoff) {
        let ch = {};
        try { ch = JSON.parse(String(vals[i][8] || "{}")); } catch (_) {}
        changes.push({
          revision: rRev,
          time: String(vals[i][1] || ""),
          source: String(vals[i][2] || ""),
          op_id: String(vals[i][3] || ""),
          action: String(vals[i][4] || ""),
          sheet: String(vals[i][5] || ""),
          record_id: String(vals[i][6] || ""),
          title: String(vals[i][7] || ""),
          changes: ch
        });
      }
    }
  }
  return {
    version: GAS_VERSION,
    revision: curRev,
    since_rev: revCutoff,
    changes: changes
  };
}


function appendCloudRollback_(source, actionName, sheetName, recordId, title, rowObj) {
  try {
    const ss = SpreadsheetApp.getActiveSpreadsheet();
    const sh = ensureHiddenSheet_(ss, SHEET_CLOUD_ROLLBACK, CLOUD_ROLLBACK_HEADERS);
    const nowStr = Utilities.formatDate(new Date(), Session.getScriptTimeZone() || "Asia/Taipei", "yyyy-MM-dd HH:mm:ss");
    sh.appendRow([
      nowStr,
      String(source || "unknown"),
      String(actionName || ""),
      String(sheetName || ""),
      String(recordId || ""),
      String(title || ""),
      JSON.stringify(rowObj || {})
    ]);
    const total = sh.getLastRow() - 1;
    if (total > 95) {
      sh.deleteRows(2, total - 80);
    }
  } catch (err) {
    Logger.log("appendCloudRollback_ error: " + err);
  }
}


function getCloudRollbackList_(limit) {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  const sh = ss.getSheetByName(SHEET_CLOUD_ROLLBACK);
  if (!sh || sh.getLastRow() <= 1) return { items: [] };
  const vals = sh.getRange(2, 1, sh.getLastRow() - 1, CLOUD_ROLLBACK_HEADERS.length).getValues();
  const out = [];
  const lim = Math.min(80, Math.max(1, parseInt(limit || "40", 10) || 40));
  for (let i = vals.length - 1; i >= 0 && out.length < lim; i--) {
    let rowObj = {};
    try { rowObj = JSON.parse(String(vals[i][6] || "{}")); } catch (_) {}
    out.push({
      row_num: i + 2,
      time: String(vals[i][0] || ""),
      source: String(vals[i][1] || ""),
      action: String(vals[i][2] || ""),
      sheet: String(vals[i][3] || ""),
      record_id: String(vals[i][4] || ""),
      title: String(vals[i][5] || ""),
      row: rowObj
    });
  }
  return { items: out };
}


function restoreCloudRollback_(rowNum) {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  const sh = ss.getSheetByName(SHEET_CLOUD_ROLLBACK);
  const rIdx = parseInt(rowNum || "0", 10);
  if (!sh || rIdx < 2 || rIdx > sh.getLastRow()) {
    return { restored: 0, error: "找不到指定的雲端回滾紀錄" };
  }
  const vals = sh.getRange(rIdx, 1, 1, CLOUD_ROLLBACK_HEADERS.length).getValues()[0];
  const sheetName = String(vals[3] || "");
  let sheetType = "purchased";
  if (sheetName === SHEET_WISHLIST) sheetType = "physical";
  else if (sheetName === SHEET_EBOOK_WISHLIST) sheetType = "ebook";
  let rowObj = {};
  try { rowObj = JSON.parse(String(vals[6] || "{}")); } catch (_) {}
  const res = restoreRowsToSheets_([{ sheet_type: sheetType, row: rowObj }]);
  const rev = (res.restored > 0) ? bumpSheetRevision_() : getSheetRevision_();
  if (res.restored > 0) {
    appendSyncLog_("cloud_rollback", "", "restore", sheetName, String(vals[4] || ""), String(vals[5] || ""), { restored_from_row: rIdx }, rev);
  }
  return { restored: res.restored, sheet: sheetName, title: String(vals[5] || ""), revision: rev };
}


function isSheetProtectionEnabled_() {
  try {
    return PropertiesService.getDocumentProperties().getProperty(PROP_SHEET_PROTECTION_ON) === "true";
  } catch (_) {
    return false;
  }
}


/**
 * v4.0.0：雙邊一鍵啟用／解除分頁保護鎖
 * - 啟用時：保護全部標準與系統分頁（setWarningOnly(true) 讓試算表擁有者手滑誤刪／誤改時立即跳警告，
 *   且在「待購買清單」「電子書待購買清單」自動放行 A2:A 勾選欄，打勾完全無阻！）
 */
function ensureSingleSheetProtected_(sh) {
  if (!sh) return false;
  const descPrefix = "[BookTracker保護鎖]";
  const existing = sh.getProtections(SpreadsheetApp.ProtectionType.SHEET) || [];
  for (let j = 0; j < existing.length; j++) {
    if (String(existing[j].getDescription() || "").indexOf(descPrefix) === 0) {
      return false; // 該分頁已受保護，直接跳過（免重掃整本試算表 17 頁）
    }
  }
  const p = sh.protect().setDescription(descPrefix + " 防止誤改或誤刪資料（可隨時透過選單或網頁暫時解除）");
  p.setWarningOnly(true);
  const name = sh.getName();
  if (name === SHEET_WISHLIST || name === SHEET_EBOOK_WISHLIST) {
    try {
      const maxR = Math.max(2, sh.getMaxRows());
      p.setUnprotectedRanges([sh.getRange(2, 1, maxR - 1, 1)]);
    } catch (_) {}
  }
  return true;
}

function setSheetProtection_(enabled) {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  const targetNames = [
    SHEET_WISHLIST, SHEET_EBOOK_WISHLIST, SHEET_PURCHASED, SHEET_TRACKED, SHEET_DOUJIN_CIRCLES,
    SHEET_SIGNATURES_PUBLIC, SHEET_SIGNATURES_PRIVATE,
    SHEET_CATEGORY_OVERRIDES, SHEET_SERIES_RELATIONS, SHEET_DECISIONS, SHEET_SOURCE_LINKS,
    SHEET_PERSONS, SHEET_PERSON_EXTERNAL_IDS,
    SHEET_SETTINGS_BACKUP, SHEET_SYNC_LOG, SHEET_CLOUD_ROLLBACK, SHEET_MOBILE_INDEX
  ];
  const descPrefix = "[BookTracker保護鎖]";
  const protectedSheets = [];
  let unlockedCount = 0;

  for (let i = 0; i < targetNames.length; i++) {
    const sh = ss.getSheetByName(targetNames[i]);
    if (!sh) continue;
    const existing = sh.getProtections(SpreadsheetApp.ProtectionType.SHEET) || [];
    for (let j = 0; j < existing.length; j++) {
      if (String(existing[j].getDescription() || "").indexOf(descPrefix) === 0) {
        try { existing[j].remove(); unlockedCount++; } catch (_) {}
      }
    }
    if (enabled) {
      const p = sh.protect().setDescription(descPrefix + " 防止誤改或誤刪資料（可隨時透過選單或網頁暫時解除）");
      p.setWarningOnly(true);
      if (targetNames[i] === SHEET_WISHLIST || targetNames[i] === SHEET_EBOOK_WISHLIST) {
        try {
          const maxR = Math.max(2, sh.getMaxRows());
          p.setUnprotectedRanges([sh.getRange(2, 1, maxR - 1, 1)]);
        } catch (_) {}
      }
      protectedSheets.push(targetNames[i]);
    }
  }
  try {
    PropertiesService.getDocumentProperties().setProperty(PROP_SHEET_PROTECTION_ON, enabled ? "true" : "false");
  } catch (_) {}
  return {
    enabled: !!enabled,
    protected_sheets: protectedSheets,
    unlocked_count: unlockedCount
  };
}


function readExistingCoverUrlMap_(ss) {
  const map = {};
  const sh = ss.getSheetByName(SHEET_MOBILE_INDEX);
  if (!sh || sh.getLastRow() <= 1) return map;
  const cols = Math.min(sh.getLastColumn(), MOBILE_INDEX_HEADERS.length);
  // v5.0.11：只要存在第 23 欄（索引 22 的 cover_url）即完整保留既有封面網址，絕不因未來擴充欄位而清空！
  if (cols < 23) return map;
  const vals = sh.getRange(2, 1, sh.getLastRow() - 1, cols).getValues();
  for (let i = 0; i < vals.length; i++) {
    const cover = String(vals[i][22] || "").trim();
    if (!cover) continue;
    const recId = String(vals[i][2] || "").trim();
    const bKey = String(vals[i][3] || "").trim();
    const isbn = normalizeIsbnJs_(vals[i][20] || "");
    if (recId) map[recId] = cover;
    if (bKey) map[bKey] = cover;
    if (isbn) map[isbn] = cover;
  }
  return map;
}


/**
 * v4.0.0：防線 #2 — 主表為唯一真理；當雲端版本戳變動時自動重建 `_BookTracker手機精簡索引`（並完整保留既有封面網址！）
 */
function rebuildMobileIndexIfStale_(forceRebuild) {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  const cloudRev = getSheetRevision_();
  let idxRev = 0;
  try {
    idxRev = parseInt(PropertiesService.getDocumentProperties().getProperty(PROP_MOBILE_INDEX_REV) || "0", 10) || 0;
  } catch (_) {}
  const idxSheet = ensureHiddenSheet_(ss, SHEET_MOBILE_INDEX, MOBILE_INDEX_HEADERS);
  if (!forceRebuild && idxRev === cloudRev && idxSheet.getLastRow() > 1) {
    return { rebuilt: false, revision: cloudRev, rows: idxSheet.getLastRow() - 1 };
  }

  const coverMap = readExistingCoverUrlMap_(ss);
  const outRows = [];

  function pushFromSheet_(cat, sheetName, isPur) {
    const sh = ss.getSheetByName(sheetName);
    if (!sh || sh.getLastRow() <= 1) return;
    migrateSheetSchemaIfNeeded_(sh, isPur ? PURCHASED_HEADERS : WISHLIST_HEADERS, !isPur);
    const rows = sh.getRange(2, 1, sh.getLastRow() - 1, WISHLIST_HEADERS.length).getValues();
    for (let i = 0; i < rows.length; i++) {
      const r = rows[i];
      const title = String(r[1] || "").trim();
      if (!title) continue;
      const recId = String(r[COL_REC_ID] || "").trim();
      const bKey = String(r[COL_KEY] || title).trim();
      const isbn = normalizeIsbnJs_(r[COL_ISBN] || "");
      const cover = coverMap[recId] || coverMap[isbn] || coverMap[bKey] || "";
      outRows.push([
        cat,
        sheetName,
        recId,
        bKey,
        title,
        String(r[2] || "").trim(),
        String(r[3] || "普通版").trim(),
        String(r[4] || "").trim(),
        normalizePublisherJs_(r[5] || ""),
        normalizeDateJs_(r[6] || ""),
        isPur ? (normalizeDateJs_(r[0] || "") || String(r[0] || "").trim()) : "",
        normalizePriceJs_(r[7]) || 0,
        normalizePriceJs_(r[8]) || normalizePriceJs_(r[7]) || 0,
        normalizeMediaTypeJs_(r[COL_MEDIA], cat === "ebook" ? "電子書" : "實體書"),
        String(r[COL_READ] || "").trim(),
        normalizeRatingJs_(r[COL_RATING]),
        String(r[COL_LOC] || "").trim(),
        String(r[COL_COND] || "").trim(),
        String(r[COL_LOAN] || "").trim(),
        String(r[COL_CIRCLE] || "").trim(),
        isbn,
        String(r[COL_NOTE] || "").trim(),
        cover,
        String(r[COL_SERIES] || "").trim() || extractSeriesNameGas_(title),
        String(r[9] || "").trim(),
        normalizeSignedJs_(r[COL_SIGNED]),
        normalizeCompletedJs_(r[COL_COMPLETED]) || (isFinalVolumeTitleJs_(title) ? "是" : ""),
        String(r[COL_ILLUSTRATOR] || "").trim(),
        String(r[COL_WORK_GROUP] || "").trim(),
        String(r[COL_READING_NOTE] || "").trim()
      ]);
    }
  }

  pushFromSheet_("physical", SHEET_WISHLIST, false);
  pushFromSheet_("ebook", SHEET_EBOOK_WISHLIST, false);
  pushFromSheet_("purchased", SHEET_PURCHASED, true);

  // 補入舊已購買表（不重複）
  const seenPurTitles = {};
  for (let i = 0; i < outRows.length; i++) {
    if (outRows[i][0] === "purchased") seenPurTitles[String(outRows[i][4] || "").toLowerCase()] = true;
  }
  const sLeg = ss.getSheetByName(LEGACY_BOUGHT_SHEET);
  if (sLeg && sLeg.getLastRow() > 1) {
    const vals = sLeg.getRange(2, 1, sLeg.getLastRow() - 1, Math.min(3, sLeg.getLastColumn())).getValues();
    for (let i = 0; i < vals.length; i++) {
      const t = String(vals[i][0] || "").trim();
      if (!t || seenPurTitles[t.toLowerCase()]) continue;
      seenPurTitles[t.toLowerCase()] = true;
      outRows.push([
        "purchased", LEGACY_BOUGHT_SHEET, "", t, t, "", "", "",
        vals[i][1] ? normalizePublisherJs_(vals[i][1]) : "",
        "", vals[i][2] ? normalizeDateJs_(vals[i][2]) : "舊表紀錄",
        0, 0, "實體書", "", "", "", "", "", "", "", "舊表紀錄", coverMap[t] || "",
        extractSeriesNameGas_(t), "", "", isFinalVolumeTitleJs_(t) ? "是" : "", "", "", ""
      ]);
    }
  }

  safeRewriteSheetRows_(idxSheet, MOBILE_INDEX_HEADERS.length, outRows, false, false);
  try {
    if (outRows.length > 0) {
      // v5.0.24：強制將出版日（第 10 欄）與購買日期（第 11 欄）鎖為純文字 @，避免 Google Sheets 自動轉成 JS Date 物件破壞手機入手月曆
      idxSheet.getRange(2, 10, outRows.length, 2).setNumberFormat("@");
    }
    idxSheet.hideSheet();
    PropertiesService.getDocumentProperties().setProperty(PROP_MOBILE_INDEX_REV, String(cloudRev));
  } catch (_) {}
  return { rebuilt: true, revision: cloudRev, rows: outRows.length };
}


function updateMobileIndexCoverUrls_(items) {
  if (!Array.isArray(items) || !items.length) return { updated: 0 };
  rebuildMobileIndexIfStale_(false);
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  const sh = ss.getSheetByName(SHEET_MOBILE_INDEX);
  if (!sh || sh.getLastRow() <= 1) return { updated: 0 };

  const incoming = {};
  for (let i = 0; i < items.length; i++) {
    const it = items[i] || {};
    const url = String(it.cover_url || "").trim();
    if (!url) continue;
    if (it.record_id) incoming[String(it.record_id).trim()] = url;
    if (it.isbn) incoming[normalizeIsbnJs_(it.isbn)] = url;
    if (it.book_key) incoming[String(it.book_key).trim()] = url;
    if (it.title) incoming[String(it.title).trim().toLowerCase()] = url;
  }

  const numRows = sh.getLastRow() - 1;
  const vals = sh.getRange(2, 1, numRows, MOBILE_INDEX_HEADERS.length).getValues();
  let updated = 0;
  for (let r = 0; r < vals.length; r++) {
    const recId = String(vals[r][2] || "").trim();
    const bKey = String(vals[r][3] || "").trim();
    const titleL = String(vals[r][4] || "").trim().toLowerCase();
    const isbn = normalizeIsbnJs_(vals[r][20] || "");
    const hit = incoming[recId] || incoming[isbn] || incoming[bKey] || incoming[titleL];
    if (hit && String(vals[r][22] || "").trim() !== hit) {
      vals[r][22] = hit;
      updated++;
    }
  }
  if (updated > 0) {
    sh.getRange(2, 23, numRows, 1).setValues(vals.map(function (x) { return [x[22]]; }));
    const newRev = bumpSheetRevision_();
    try {
      PropertiesService.getDocumentProperties().setProperty(PROP_MOBILE_INDEX_REV, String(newRev));
    } catch (_) {}
  }
  return { updated: updated };
}


/**
 * v4.4.2：Local-First 高速批次同步入口（連續 patch / batch_patch 自動合併為單次整表讀寫，100 倍提速防鎖死！）
 */
function applySyncBatch_(ops, clientSource) {
  const src = String(clientSource || "desktop");
  const results = [];
  let appliedCount = 0;
  let skippedDupCount = 0;
  const processedSet = getProcessedOpIdSet_();

  const isPatchKind_ = function (k) {
    return k === "batch_patch" || k === "batch_update" || k === "patch" || k === "update";
  };

  for (let i = 0; i < ops.length; i++) {
    const op = ops[i] || {};
    const opId = String(op.op_id || "").trim();
    const kind = String(op.op || op.type || "").toLowerCase();
    const sheetType = String(op.sheet_type || "purchased").toLowerCase();

    if (opId && processedSet[opId]) {
      skippedDupCount++;
      results.push({ op_id: opId, ok: true, skipped_duplicate: true });
      continue;
    }

    // v4.4.2 高速路徑：單筆 batch_patch 或連續多筆 patch/batch_patch 全部合併成一次 batchUpdateBooks_()（只讀寫整表 1 次！）
    if (isPatchKind_(kind)) {
      const runOps = [];
      const flatItems = [];
      let j = i;
      while (j < ops.length) {
        const curOp = ops[j] || {};
        const curId = String(curOp.op_id || "").trim();
        const curKind = String(curOp.op || curOp.type || "").toLowerCase();
        if (!isPatchKind_(curKind)) break;
        if (curId && processedSet[curId]) {
          skippedDupCount++;
          results.push({ op_id: curId, ok: true, skipped_duplicate: true });
          j++;
          continue;
        }
        const curSheetType = String(curOp.sheet_type || "purchased").toLowerCase();
        if (curKind === "batch_patch" || curKind === "batch_update") {
          const pArr = Array.isArray(curOp.items) ? curOp.items : [];
          for (let pi = 0; pi < pArr.length; pi++) {
            const pit = pArr[pi] || {};
            flatItems.push({
              sheet_type: String(pit.sheet_type || curSheetType || "purchased").toLowerCase(),
              record_id: pit.record_id || "",
              book_key: pit.book_key || "",
              orig_title: pit.orig_title || "",
              orig_isbn: pit.orig_isbn || "",
              updates: pit.updates || {}
            });
          }
        } else {
          flatItems.push({
            sheet_type: curSheetType,
            record_id: curOp.record_id || "",
            book_key: curOp.book_key || "",
            orig_title: curOp.orig_title || curOp.title || "",
            orig_isbn: curOp.orig_isbn || "",
            updates: curOp.updates || {}
          });
        }
        runOps.push({ op: curOp, opId: curId, kind: curKind, sheetType: curSheetType });
        j++;
      }
      i = j - 1;
      if (!runOps.length) continue;

      try {
        const bRes = flatItems.length ? batchUpdateBooks_(flatItems) : { updated: 0, total: 0 };
        const rev = bumpSheetRevision_();
        for (let ri = 0; ri < runOps.length; ri++) {
          const ro = runOps[ri];
          if (ro.opId) processedSet[ro.opId] = true;
          const lSheet = ro.sheetType === "physical" ? SHEET_WISHLIST : (ro.sheetType === "ebook" ? SHEET_EBOOK_WISHLIST : SHEET_PURCHASED);
          const lTitle = String(ro.op.orig_title || ro.op.title || (ro.op.updates && ro.op.updates.title) || ("批次更新 " + flatItems.length + " 本")).trim();
          appendSyncLog_(src, ro.opId, ro.kind, lSheet, String(ro.op.record_id || "").trim(), lTitle, ro.op.updates || { count: flatItems.length }, rev);
          appliedCount++;
          results.push({ op_id: ro.opId, ok: true, result: bRes, revision: rev });
        }
      } catch (err) {
        for (let ri = 0; ri < runOps.length; ri++) {
          results.push({ op_id: runOps[ri].opId, ok: false, error: String(err) });
        }
      }
      continue;
    }

    try {
      let r = null;
      let logSheet = sheetType === "physical" ? SHEET_WISHLIST : (sheetType === "ebook" ? SHEET_EBOOK_WISHLIST : SHEET_PURCHASED);
      let logRecId = String(op.record_id || "").trim();
      let logTitle = String(op.orig_title || op.title || (op.updates && op.updates.title) || (op.book && op.book.title) || "").trim();

      if (kind === "upsert" || kind === "add" || kind === "append_purchased" || kind === "append_wishlist") {
        const booksArr = Array.isArray(op.books) ? op.books : [op.book || op.updates || {}];
        const validBooks = booksArr.filter(function (x) { return x && typeof x === "object" && String(x.title || "").trim(); });
        const isPurOp = (kind === "append_purchased") || (kind !== "append_wishlist" && sheetType === "purchased");
        if (isPurOp) {
          r = mergePurchasedBooks_(validBooks);
          logSheet = SHEET_PURCHASED;
        } else {
          const firstBookTgt = (validBooks[0] && validBooks[0].target_sheet) ? String(validBooks[0].target_sheet).toLowerCase() : "";
          const tgt = String(op.target_sheet || (kind === "append_wishlist" ? firstBookTgt : sheetType) || firstBookTgt || "auto").toLowerCase();
          r = addBooksSplit_(validBooks, (tgt === "physical" || tgt === "ebook") ? tgt : "auto", !!op.force_allow_duplicates);
        }
      } else if (kind === "delete") {
        // 刪除前寫入雲端回滾快照
        if (op.rollback_row && typeof op.rollback_row === "object") {
          appendCloudRollback_(src, "delete", logSheet, logRecId, logTitle, op.rollback_row);
        }
        r = deleteBooksFromSheet_(sheetType, op.book_key ? [op.book_key] : [], logTitle ? [logTitle] : [], op.orig_isbn ? [op.orig_isbn] : [], {
          record_id: logRecId,
          row_num: op.row_num || 0,
          orig_date: op.orig_date || "",
          orig_price: op.orig_price !== undefined ? op.orig_price : "",
          orig_note: op.orig_note !== undefined ? op.orig_note : "",
          single_only: true
        });
      } else if (kind === "move") {
        const fromSh = String(op.from_sheet || sheetType || "physical").toLowerCase();
        const toSh = String(op.to_sheet || (fromSh === "physical" ? "ebook" : "physical")).toLowerCase();
        if (Array.isArray(op.items) && op.items.length > 0) {
          let mvCnt = 0;
          for (let mi = 0; mi < op.items.length; mi++) {
            const mit = op.items[mi] || {};
            const mr = moveWishlistTarget_(fromSh, toSh, mit.book_key || "", mit.title || "", mit.isbn || "", mit.record_id || "");
            if (mr && mr.moved) mvCnt += mr.moved;
          }
          r = { moved: mvCnt, destination: (toSh === "ebook") ? SHEET_EBOOK_WISHLIST : SHEET_WISHLIST };
        } else {
          r = moveWishlistTarget_(fromSh, toSh, op.book_key || "", logTitle, op.orig_isbn || "", logRecId);
          if (r && r.record_id) logRecId = r.record_id;
        }
      } else if (kind === "transfer") {
        const cnt = transferCheckedPurchased_(op.book_keys || (op.book_key ? [op.book_key] : null), op.source_sheet || sheetType || "both");
        r = { transferred: cnt };
        logSheet = SHEET_PURCHASED;
      } else if (kind === "revert") {
        r = revertPurchasedBooks_(op.book_key ? [op.book_key] : [], logTitle, op.orig_isbn || "", op.target_sheet || "auto", op.physical_publishers, op.ebook_publishers, op.default_target_sheet);
      } else {
        results.push({ op_id: opId, ok: false, error: "不支援的同步 op: " + kind });
        continue;
      }

      const rev = bumpSheetRevision_();
      if (opId) processedSet[opId] = true;
      appendSyncLog_(src, opId, kind, logSheet, logRecId, logTitle, op.updates || op.book || { from: op.from_sheet, to: op.to_sheet }, rev);
      appliedCount++;
      results.push({ op_id: opId, ok: true, result: r, revision: rev });
    } catch (err) {
      results.push({ op_id: opId, ok: false, error: String(err) });
    }
  }

  return {
    applied: appliedCount,
    skipped_duplicates: skippedDupCount,
    revision: getSheetRevision_(),
    version: GAS_VERSION,
    results: results
  };
}


function mergePurchasedBooks_(books) {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  const sheet = ensureSheet_(ss, SHEET_PURCHASED, PURCHASED_HEADERS, "#14532d");
  migrateSheetSchemaIfNeeded_(sheet, PURCHASED_HEADERS, false);

  const allRows = [];
  const byKeyIdx = {};
  const byBaseIdx = {};
  const byTitleIdx = {};
  function indexRow_(row, idx) {
    const k = String(row[COL_KEY] || row[1] || "").trim();
    const b = baseVolKeyFromKeyJs_(k);
    const t = normTitleDenseGas_(row[1]);
    if (k && byKeyIdx[k] === undefined) byKeyIdx[k] = idx;
    if (b && byBaseIdx[b] === undefined) byBaseIdx[b] = idx;
    if (t && byTitleIdx[t] === undefined) byTitleIdx[t] = idx;
  }

  if (sheet.getLastRow() > 1) {
    const existing = sheet.getRange(2, 1, sheet.getLastRow() - 1, PURCHASED_HEADERS.length).getValues();
    for (let i = 0; i < existing.length; i++) {
      const row = existing[i];
      const title = String(row[1] || "").trim();
      if (!title) continue;
      row[5] = normalizePublisherJs_(row[5]);
      row[COL_ISBN] = normalizeIsbnJs_(row[COL_ISBN]);
      if (!normalizeMediaTypeJs_(row[COL_MEDIA], "")) {
        const stL = String(row[9] || "").toLowerCase();
        const urlL = String(row[10] || "").toLowerCase();
        row[COL_MEDIA] = (stL.indexOf("bookwalker") >= 0 || urlL.indexOf("bookwalker") >= 0) ? "電子書" : "實體書";
      }
      indexRow_(row, allRows.length);
      allRows.push(row);
    }
  }

  let added = 0;
  let upgradedDual = 0;
  let skipped = 0;
  for (let i = 0; i < books.length; i++) {
    const b = books[i];
    const title = String(b.title || "").trim();
    if (!title) continue;
    const key = String(b.book_key || title).trim();
    const baseK = baseVolKeyFromKeyJs_(key);
    const normT = normTitleDenseGas_(title);
    const storeLow = String(b.store || "").toLowerCase();
    const urlLow = String(b.url || "").toLowerCase();
    const fallbackMedia = (storeLow.indexOf("bookwalker") >= 0 || urlLow.indexOf("bookwalker") >= 0) ? "電子書" : "實體書";
    const mediaVal = normalizeMediaTypeJs_(b.media_type || b["載體類型"] || "", fallbackMedia);
    const newRow = [
      normalizeDateJs_(b.purchased_date || "") || "舊表匯入",
      title,
      b.volume_label !== undefined ? String(b.volume_label) : "",
      b.edition || "普通版",
      b.author || "",
      normalizePublisherJs_(b.publisher || ""),
      normalizeDateJs_(b.publish_date || ""),
      normalizePriceJs_(b.list_price),
      normalizePriceJs_(b.sale_price),
      b.store || "舊表匯入",
      b.url || "",
      normalizeDateJs_(b.added_date || ""),
      b.note || "",
      mediaVal,
      String(b.read_status || b["閱讀進度"] || "").trim(),
      normalizeRatingJs_(b.rating !== undefined ? b.rating : b["個人評分"]),
      String(b.location || b["書櫃位置"] || "").trim(),
      String(b.condition || b["書況"] || "").trim(),
      String(b.loan_status || b["借閱狀態"] || "").trim(),
      String(b.circle || b["社團"] || "").trim(),
      normalizeIsbnJs_(b.isbn || ""),
      key,
      String(b.record_id || b["系統ID"] || "").trim() || generateRecordIdJs_(),
      String(b.series_name || b["系列名"] || "").trim() || extractSeriesNameGas_(title),
      normalizeSignedJs_(b.signed_book !== undefined ? b.signed_book : (b["簽名書"] !== undefined ? b["簽名書"] : b.is_signed)),
      normalizeCompletedJs_(b.completed_book !== undefined ? b.completed_book : (b["完結"] !== undefined ? b["完結"] : b.is_completed)) || (isFinalVolumeTitleJs_(title) ? "是" : ""),
      String(b.illustrator !== undefined ? b.illustrator : (b["繪師"] || "")).trim(),
      String(b.work_group !== undefined ? b.work_group : (b["作品群組"] || "")).trim(),
      String(b.reading_note !== undefined ? b.reading_note : (b["閱讀心得"] || "")).trim()
    ];
    const hitIdx = (byKeyIdx[key] !== undefined) ? byKeyIdx[key]
      : ((baseK && byBaseIdx[baseK] !== undefined) ? byBaseIdx[baseK]
        : ((normT && byTitleIdx[normT] !== undefined) ? byTitleIdx[normT] : -1));
    if (hitIdx >= 0) {
      const cur = allRows[hitIdx];
      if (!cur[0] || cur[0] === "舊表匯入") {
        if (newRow[0] && newRow[0] !== "舊表匯入") cur[0] = newRow[0];
      }
      for (let colIdx = 4; colIdx <= 10; colIdx++) {
        const curV = cur[colIdx];
        const isBlankCur = (!curV || curV === 0 || curV === "0" || curV === "舊表匯入" || (colIdx === 5 && String(curV).toLowerCase().replace(/☆/g, "").indexOf("bookwalker") >= 0));
        const incV = newRow[colIdx];
        const isValidInc = !!(incV && incV !== 0 && incV !== "0" && incV !== "舊表匯入" && !(colIdx === 5 && String(incV).toLowerCase().replace(/☆/g, "").indexOf("bookwalker") >= 0));
        if (isBlankCur && isValidInc) {
          cur[colIdx] = incV;
        }
      }
      const prevM = normalizeMediaTypeJs_(cur[COL_MEDIA], "實體書");
      const mergedM = mergeMediaTypeJs_(prevM, newRow[COL_MEDIA]);
      cur[COL_MEDIA] = mergedM;
      if (!cur[COL_CIRCLE] && newRow[COL_CIRCLE]) cur[COL_CIRCLE] = newRow[COL_CIRCLE];
      if (!cur[COL_ISBN] && newRow[COL_ISBN]) cur[COL_ISBN] = newRow[COL_ISBN];
      if (!cur[COL_REC_ID]) cur[COL_REC_ID] = newRow[COL_REC_ID];
      if (!cur[COL_SERIES]) cur[COL_SERIES] = newRow[COL_SERIES];
      if (!cur[COL_SIGNED] && newRow[COL_SIGNED]) cur[COL_SIGNED] = newRow[COL_SIGNED];
      if (!cur[COL_COMPLETED] && newRow[COL_COMPLETED]) cur[COL_COMPLETED] = newRow[COL_COMPLETED];
      if (!cur[COL_ILLUSTRATOR] && newRow[COL_ILLUSTRATOR]) cur[COL_ILLUSTRATOR] = newRow[COL_ILLUSTRATOR];
      if (!cur[COL_WORK_GROUP] && newRow[COL_WORK_GROUP]) cur[COL_WORK_GROUP] = newRow[COL_WORK_GROUP];
      if (!cur[COL_READING_NOTE] && newRow[COL_READING_NOTE]) cur[COL_READING_NOTE] = newRow[COL_READING_NOTE];
      cur[5] = normalizePublisherJs_(cur[5]);
      if (mergedM === "實體+電子" && prevM !== "實體+電子") {
        upgradedDual++;
      } else {
        skipped++;
      }
    } else {
      indexRow_(newRow, allRows.length);
      allRows.push(newRow);
      added++;
    }
  }

  sort15ColRows_(allRows);
  safeRewriteSheetRows_(sheet, PURCHASED_HEADERS.length, allRows, false, true);
  return { added: added, upgraded_dual: upgradedDual, skipped: skipped, total_purchased: allRows.length };
}


/**
 * v4.3.1（方案 2.A）：一鍵將「已購買清單(新)」中既有非 BOOK☆WALKER（且非手動 [電子書]）藏書重設為「實體書」
 */
function resetPurchasedMediaType_(preserveBookwalker) {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  const sheet = ss.getSheetByName(SHEET_PURCHASED);
  if (!sheet || sheet.getLastRow() <= 1) {
    return { updated: 0, preserved: 0, total: 0 };
  }
  migrateSheetSchemaIfNeeded_(sheet, PURCHASED_HEADERS, false);
  const numRows = sheet.getLastRow() - 1;
  const rows = sheet.getRange(2, 1, numRows, PURCHASED_HEADERS.length).getValues();
  let updated = 0;
  let preserved = 0;
  for (let i = 0; i < rows.length; i++) {
    const r = rows[i];
    const stLow = String(r[9] || "").toLowerCase();
    const urlLow = String(r[10] || "").toLowerCase();
    const noteStr = String(r[COL_NOTE] || "");
    const isBwOrManualEbook = (preserveBookwalker !== false) && (stLow.indexOf("bookwalker") >= 0 || urlLow.indexOf("bookwalker") >= 0 || noteStr.indexOf("[電子書]") >= 0);
    if (isBwOrManualEbook) {
      preserved++;
      continue;
    }
    if (String(r[COL_MEDIA] || "").trim() !== "實體書") {
      r[COL_MEDIA] = "實體書";
      updated++;
    }
  }
  if (updated > 0) {
    sheet.getRange(2, 1, numRows, PURCHASED_HEADERS.length).setValues(rows);
  }
  return { updated: updated, preserved: preserved, total: rows.length };
}


function syncTrackedSeries_(seriesList) {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  const sheet = ensureSheet_(ss, SHEET_TRACKED, TRACKED_HEADERS, "#4c1d95");

  // v4.10.0：自動無痛補齊「追蹤系列」第 9 欄「I 已合併舊名稱」表頭（H 備註 100% 歸還純個人筆記）
  const curLastCol = Math.max(sheet.getLastColumn(), 1);
  if (curLastCol < TRACKED_HEADERS.length || String(sheet.getRange(1, TRACKED_HEADERS.length).getValue() || "").trim() !== TRACKED_HEADERS[TRACKED_HEADERS.length - 1]) {
    if (sheet.getFilter()) sheet.getFilter().remove();
    const hdrRng = sheet.getRange(1, 1, 1, TRACKED_HEADERS.length);
    hdrRng.setValues([TRACKED_HEADERS]).setBackground("#4c1d95").setFontColor("#ffffff").setFontWeight("bold");
    hdrRng.createFilter();
  }

  const existingPrefs = {};
  if (sheet.getLastRow() > 1) {
    const readCols = Math.min(Math.max(sheet.getLastColumn(), 8), TRACKED_HEADERS.length);
    const oldVals = sheet.getRange(2, 1, sheet.getLastRow() - 1, readCols).getValues();
    for (let i = 0; i < oldVals.length; i++) {
      const sName = String(oldVals[i][1] || "").trim();
      if (sName) {
        existingPrefs[sName] = {
          enabled: oldVals[i][0] !== false && oldVals[i][0] !== "FALSE",
          note: stripTrackedNoteTagsJs_(oldVals[i][7] || ""),
          merged: readCols >= 9 ? String(oldVals[i][8] || "").trim() : "",
          work_group: readCols >= 10 ? String(oldVals[i][9] || "").trim() : ""
        };
      }
    }
  }

  const today = Utilities.formatDate(new Date(), Session.getScriptTimeZone(), "yyyy-MM-dd");
  const rows = [];
  for (let i = 0; i < seriesList.length; i++) {
    const s = seriesList[i];
    const pref = existingPrefs[s.series_name];
    const enabled = (s.enabled !== undefined) ? !!s.enabled : (pref ? pref.enabled : true);
    const rawNote = (s.note !== undefined) ? s.note : (pref ? pref.note : "");
    const cleanNote = stripTrackedNoteTagsJs_(rawNote);
    const mergedStr = (s.merged_aliases_str !== undefined)
      ? String(s.merged_aliases_str || "").trim()
      : (Array.isArray(s.merged_aliases) ? s.merged_aliases.join("、") : (pref ? pref.merged : ""));
    const workGroupStr = (s.work_group !== undefined)
      ? String(s.work_group || "").trim()
      : (pref ? pref.work_group : "");
    rows.push([
      enabled,
      s.series_name || "",
      s.max_volume_label || "",
      s.sources || "",
      s.wishlist_count || 0,
      s.bought_count || 0,
      today,
      cleanNote,
      mergedStr,
      workGroupStr
    ]);
  }

  rows.sort(function (a, b) { return String(a[1]).localeCompare(String(b[1])); });
  safeRewriteSheetRows_(sheet, TRACKED_HEADERS.length, rows, true, false);
  return { total_series: rows.length };
}


/**
 * v4.13.0：讀取獨立公開分頁「同人社團」
 */
function readDoujinCirclesSheet_(ss) {
  const sh = ss.getSheetByName(SHEET_DOUJIN_CIRCLES);
  if (!sh || sh.getLastRow() <= 1) return [];
  const rawRows = rowsToObjectsDynamic_(sh);
  const out = [];
  for (let i = 0; i < rawRows.length; i++) {
    const r = rawRows[i];
    const cname = String(r["社團名稱"] || "").trim();
    if (!cname) continue;
    const rawAuth = String(r["關聯繪師／作者"] || "").trim();
    const authors = rawAuth ? rawAuth.split(/[\/／、,，\n]+/).map(function (s) { return s.trim(); }).filter(Boolean) : [];
    const notifyVal = r["啟用新刊通知"];
    const notifyOn = (notifyVal === true || String(notifyVal || "").trim().toUpperCase() === "TRUE" || String(notifyVal || "").trim() === "是");
    const sigVal = r["簽名本關注"];
    const sigOn = (sigVal === "" || sigVal === undefined) ? true : (sigVal === true || String(sigVal || "").trim().toUpperCase() === "TRUE" || String(sigVal || "").trim() === "是");
    out.push({
      id: String(r["社團ID"] || "").trim(),
      circle_name: cname,
      authors: authors,
      melon_circle_id: String(r["Melonbooks ID"] || "").replace(/[^\d]/g, ""),
      tora_circle_id: String(r["虎之穴 ID"] || "").replace(/[^\d]/g, ""),
      notify_new_releases: notifyOn,
      watch_signature: sigOn,
      pixiv_url: String(r["Pixiv"] || "").trim(),
      twitter_url: String(r["X(Twitter)"] || "").trim(),
      site_url: String(r["官網"] || "").trim(),
      note: String(r["備註"] || "").trim(),
      last_crawled_at: String(r["最後巡檢時間"] || "").trim()
    });
  }
  return out;
}


/**
 * v4.13.0：同步寫入獨立公開分頁「同人社團」（與電腦端 config.json 雙向同步，支援勾選啟用新刊通知與簽名本關注）
 */
function syncDoujinCircles_(circlesList) {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  const sheet = ensureSheet_(ss, SHEET_DOUJIN_CIRCLES, DOUJIN_CIRCLES_HEADERS, "#831843");
  const curLastCol = Math.max(sheet.getLastColumn(), 1);
  if (curLastCol < DOUJIN_CIRCLES_HEADERS.length || String(sheet.getRange(1, 1).getValue() || "").trim() !== DOUJIN_CIRCLES_HEADERS[0]) {
    if (sheet.getFilter()) sheet.getFilter().remove();
    const hdrRng = sheet.getRange(1, 1, 1, DOUJIN_CIRCLES_HEADERS.length);
    hdrRng.setValues([DOUJIN_CIRCLES_HEADERS]).setBackground("#831843").setFontColor("#ffffff").setFontWeight("bold");
    hdrRng.createFilter();
  }
  const rows = [];
  const list = Array.isArray(circlesList) ? circlesList : [];
  for (let i = 0; i < list.length; i++) {
    const c = list[i] || {};
    const cname = String(c.circle_name || c.name || "").trim();
    if (!cname) continue;
    const authList = Array.isArray(c.authors) ? c.authors : (c.authors ? [String(c.authors)] : []);
    const aliasList = Array.isArray(c.aliases) ? c.aliases : [];
    const mergedAuth = [];
    const seenA = {};
    authList.concat(aliasList).forEach(function (a) {
      const s = String(a || "").trim();
      const k = s.toLowerCase();
      if (s && !seenA[k]) { seenA[k] = true; mergedAuth.push(s); }
    });
    rows.push([
      !!c.notify_new_releases,
      cname,
      mergedAuth.join(" / "),
      String(c.melon_circle_id || "").replace(/[^\d]/g, ""),
      String(c.tora_circle_id || "").replace(/[^\d]/g, ""),
      c.watch_signature !== false,
      String(c.pixiv_url || "").trim(),
      String(c.twitter_url || "").trim(),
      String(c.site_url || "").trim(),
      String(c.note || "").trim(),
      String(c.last_crawled_at || "").trim(),
      String(c.id || "").trim() || ("dc_" + Utilities.getUuid().replace(/-/g, "").slice(0, 8))
    ]);
  }
  rows.sort(function (a, b) {
    if (a[0] !== b[0]) return a[0] ? -1 : 1;
    return String(a[1]).localeCompare(String(b[1]), "zh-Hant");
  });
  safeRewriteSheetRows_(sheet, DOUJIN_CIRCLES_HEADERS.length, rows, true, false);
  if (rows.length > 0) {
    sheet.getRange(2, 4, rows.length, 2).setNumberFormat("@");
    sheet.getRange(2, 6, rows.length, 1).insertCheckboxes();
    sheet.getRange(2, 11, rows.length, 2).setNumberFormat("@");
  }
  return { total_circles: rows.length, sheet_name: SHEET_DOUJIN_CIRCLES };
}


/* ==================== v3.0.0 手機現場掃碼查書・會場手動錄入・待購購物籃・展場離線快查 ==================== */

function parseVolAndEditionGas_(title) {
  const t = String(title || "").trim();
  let edition = "普通版";
  if (t.indexOf("會場限定") >= 0) edition = "會場限定版";
  else if (t.indexOf("首刷限定") >= 0) edition = "首刷限定版";
  else if (t.indexOf("首刷附錄") >= 0) edition = "首刷附錄版";
  else if (t.indexOf("首刷特裝") >= 0) edition = "首刷特裝版";
  else if (t.indexOf("特裝") >= 0) edition = "特裝版";
  else if (t.indexOf("愛藏") >= 0) edition = "愛藏版";
  else if (t.indexOf("限定") >= 0) edition = "限定版";

  let vol = "";
  const m = t.match(/[（(\[]\s*0*(\d{1,3}(?:\.\d+)?)\s*[）)\]]/) ||
            t.match(/第\s*0*(\d{1,3}(?:\.\d+)?)\s*[集卷冊話]/) ||
            t.match(/\s+0*(\d{1,3}(?:\.\d+)?)(?:\s|$|[（(\[])/);
  if (m) vol = m[1];
  else if (/[（(\[]\s*全\s*[）)\]]/.test(t)) vol = "全";
  return { volume: vol, edition: edition };
}


function scoreCandidateGas_(c) {
  const checks = [
    ["封面", !!c.image_url],
    ["作者", !!(c.author && String(c.author).trim())],
    ["出版社", !!(c.publisher && String(c.publisher).trim())],
    ["出版日", !!(c.publish_date && String(c.publish_date).trim())],
    ["定價", !!c.list_price],
    ["優惠價", !!c.sale_price],
    ["ISBN", !!normalizeIsbnJs_(c.isbn || "")]
  ];
  const filled = [];
  const missing = [];
  for (let i = 0; i < checks.length; i++) {
    if (checks[i][1]) filled.push(checks[i][0]);
    else missing.push(checks[i][0]);
  }
  c.completeness_score = filled.length;
  c.completeness_max = checks.length;
  c.filled_fields = filled;
  c.missing_fields = missing;
  return c;
}


function normFuzzyGas_(s) {
  return String(s || "")
    .normalize("NFKC")
    .toLowerCase()
    .replace(/[\s\-_:：～~・．.、，,！!？?（）()\[\]【】〈〉《》「」『』\/\\]+/g, " ")
    .trim();
}


function fuzzyMatchScoreGas_(query, targetText) {
  const qn = normFuzzyGas_(query);
  const tn = normFuzzyGas_(targetText);
  if (!qn || !tn) return 0;
  const qd = qn.replace(/\s+/g, "");
  const td = tn.replace(/\s+/g, "");
  if (!qd || !td) return 0;
  if (td.indexOf(qd) >= 0) return qd === td ? 100 : 95;

  const toks = qn.split(" ").filter(function (x) { return x.length > 0; });
  if (toks.length >= 2) {
    let hit = 0;
    for (let i = 0; i < toks.length; i++) {
      if (td.indexOf(toks[i]) >= 0) hit++;
    }
    if (hit === toks.length) return 88;
    if (toks.length >= 3 && hit >= toks.length - 1) return 68;
  }

  if (qd.length >= 2) {
    let ti = 0, m = 0;
    for (let i = 0; i < qd.length; i++) {
      const p = td.indexOf(qd.charAt(i), ti);
      if (p >= 0) { m++; ti = p + 1; }
    }
    if (m === qd.length) return 78;
    if (qd.length >= 4 && (m / qd.length) >= 0.78) return 62;
  }

  if (qd.length >= 3) {
    let biHit = 0, biTot = qd.length - 1;
    for (let i = 0; i < biTot; i++) {
      if (td.indexOf(qd.substr(i, 2)) >= 0) biHit++;
    }
    const r = biTot > 0 ? (biHit / biTot) : 0;
    if (r >= 0.5) return 52 + r * 24;
  }
  return 0;
}


function buildFallbackQueriesGas_(q) {
  const base = String(q || "").normalize("NFKC").trim();
  const out = [];
  function add_(s) {
    const c = String(s || "").replace(/\s+/g, " ").trim();
    if (c.length >= 2 && c !== base && out.indexOf(c) < 0) out.push(c);
  }
  const noEd = base
    .replace(/(會場限定版|首刷限定版|首刷特裝版|首刷附錄版|特裝版|限定版|普通版|愛藏版|同人誌|電子書|漫博|動漫節|國際書展)/g, " ")
    .replace(/[\(\)（）\[\]【】〈〉《》「」『』:：～~・]+/g, " ");
  add_(noEd);
  const noVol = noEd.replace(/(?:第\s*\d+(?:\.\d+)?\s*[集卷冊話]?|\b0*\d{1,3}(?:\.\d+)?\b|全)/g, " ");
  add_(noVol);
  const parts = noVol.trim().split(/\s+/).filter(function (p) { return p.length >= 2; });
  if (parts.length >= 2) {
    parts.sort(function (a, b) { return b.length - a.length; });
    add_(parts[0]);
  } else if (noVol.trim().length >= 8) {
    add_(noVol.trim().substr(0, 6));
  }
  return out.slice(0, 3);
}


function searchMySheetSeriesGas_(rawQuery) {
  const q = String(rawQuery || "").trim();
  if (!q) return [];
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  const bySeries = {};
  const sheets = [SHEET_PURCHASED, SHEET_WISHLIST, SHEET_EBOOK_WISHLIST];
  for (let s = 0; s < sheets.length; s++) {
    const sh = ss.getSheetByName(sheets[s]);
    if (!sh || sh.getLastRow() <= 1) continue;
    const rows = rowsToObjectsDynamic_(sh);
    for (let i = 0; i < rows.length; i++) {
      const r = rows[i];
      const title = String(r["書名"] || "").trim();
      const author = String(r["作者"] || "").trim();
      const pub = normalizePublisherJs_(r["出版社"] || "");
      if (!title) continue;
      const sc = fuzzyMatchScoreGas_(q, title + " " + author + " " + pub);
      if (sc < 50) continue;
      const sk = makeSeriesPrefixFromTitleJs_(title) || title.toLowerCase();
      const ve = parseVolAndEditionGas_(title);
      let vNum = parseFloat(String(r["集數"] || ve.volume || "0"));
      if (isNaN(vNum)) vNum = 0;
      const ex = bySeries[sk];
      if (!ex || vNum >= ex.maxVol) {
        bySeries[sk] = {
          seriesName: title.replace(/[（(\[]\s*0*\d{1,3}(?:\.\d+)?\s*[）)\]].*$/, "").trim() || title,
          maxVol: vNum,
          author: author || (ex ? ex.author : ""),
          publisher: pub || (ex ? ex.publisher : ""),
          list_price: normalizePriceJs_(r["定價"]) || (ex ? ex.list_price : ""),
          sale_price: normalizePriceJs_(r["優惠價"]) || (ex ? ex.sale_price : ""),
          score: Math.max(sc, ex ? ex.score : 0)
        };
      } else {
        ex.score = Math.max(sc, ex.score);
      }
    }
  }
  const vals = Object.keys(bySeries).map(function (k) { return bySeries[k]; });
  vals.sort(function (a, b) { return b.score - a.score; });
  const out = [];
  for (let i = 0; i < Math.min(4, vals.length); i++) {
    const info = vals[i];
    const nextV = info.maxVol > 0 ? Math.floor(info.maxVol + 1) : 1;
    const padV = nextV < 10 ? ("0" + nextV) : String(nextV);
    out.push(scoreCandidateGas_({
      title: info.seriesName + "(" + padV + ")",
      volume: String(nextV),
      edition: "普通版",
      author: info.author,
      publisher: info.publisher,
      publish_date: "",
      list_price: info.list_price,
      sale_price: info.sale_price,
      isbn: "",
      store: "我的書單(同系列+1)",
      url: "",
      image_url: "",
      template_hint: "現有最高第 " + (info.maxVol || 0) + " 集 → 建議第 " + nextV + " 集"
    }));
  }
  return out;
}


function lookupOnlineBooksGas_(rawQuery, originalIsbn, compareAll, diagOut) {
  const q = String(rawQuery || "").trim();
  const normOrig = normalizeIsbnJs_(originalIsbn || "");
  const qIsbn = normalizeIsbnJs_(q);
  const isIsbnQuery = !!qIsbn && (qIsbn === q.replace(/[^0-9Xx]/g, "").toUpperCase());
  const fallbackQs = isIsbnQuery ? [] : buildFallbackQueriesGas_(q);
  const candidates = [];
  const seenInStore = {};
  const diagList = Array.isArray(diagOut) ? diagOut : [];
  function recDiag_(store, status, count) {
    diagList.push({ store: store, status: String(status || ""), count: Number(count || 0) });
  }

  function pushCand_(c) {
    if (!c || !c.title) return;
    const sKey = (c.store || "") + "::" + (c.isbn || c.title.toLowerCase());
    if (seenInStore[sKey]) return;
    seenInStore[sKey] = true;
    candidates.push(scoreCandidateGas_(c));
  }

  // 0. 東立官網書號直查（例：NE0204001A / IC0123001）
  const tongliCodeMatch = q.match(/^([A-Z]{2}\d{5,8}[A-Z]?)$/i);
  if (tongliCodeMatch) {
    let tlStatus = "0";
    let tlCnt = 0;
    try {
      const bdCode = tongliCodeMatch[1].toUpperCase();
      const tlUrl = "https://www.tongli.com.tw/BooksDetail.aspx?Bd=" + encodeURIComponent(bdCode);
      const tlResp = UrlFetchApp.fetch(tlUrl, {
        muteHttpExceptions: true,
        followRedirects: true,
        headers: { "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126.0.0.0 Safari/537.36" }
      });
      tlStatus = String(tlResp.getResponseCode());
      if (tlResp.getResponseCode() === 200) {
        const tHtml = tlResp.getContentText() || "";
        const mOgT = tHtml.match(/<meta[^>]+property=["']og:title["'][^>]+content=["']([^"']+)["']/i);
        const rawOgT = mOgT ? mOgT[1].trim() : "";
        if (rawOgT && rawOgT.indexOf("東立") !== 0) {
          let tlTitle = rawOgT;
          let tlAu = "";
          const dashIdx = rawOgT.lastIndexOf(" - ");
          if (dashIdx > 2) {
            tlTitle = rawOgT.substring(0, dashIdx).trim();
            tlAu = rawOgT.substring(dashIdx + 3).trim();
          }
          const mImg = tHtml.match(/<meta[^>]+property=["']og:image["'][^>]+content=["']([^"']+)["']/i);
          const mDate = tHtml.match(/id=["']ContentPlaceHolder1_UplineDate["'][^>]*>([^<]+)</i);
          const mIsbn = tHtml.match(/id=["']ContentPlaceHolder1_ISBN["'][^>]*>([^<]+)</i);
          const mPrice = tHtml.match(/id=["']ContentPlaceHolder1_Price["'][^>]*>([^<]+)</i);
          const lp = mPrice ? normalizePriceJs_(mPrice[1]) : "";
          const ve = parseVolAndEditionGas_(tlTitle);
          pushCand_({
            title: tlTitle,
            volume: ve.volume,
            edition: ve.edition,
            author: tlAu,
            publisher: "東立",
            publish_date: mDate ? normalizeDateJs_(mDate[1]) : "",
            list_price: lp,
            sale_price: lp,
            isbn: normalizeIsbnJs_(mIsbn ? mIsbn[1] : ""),
            store: "東立官網",
            url: tlUrl,
            image_url: mImg ? mImg[1].trim() : ""
          });
          tlCnt = 1;
        }
      }
    } catch (err) {
      tlStatus = "ERR";
      Logger.log("Tongli code lookup error: " + err);
    }
    recDiag_("東立官網", tlStatus, tlCnt);
  }

  // 1. 誠品線上公開搜尋 API（v5.0.18：升級至新版 Holmes API holmes.eslite.com/v1/search）
  {
    let esStatus = "0";
    let esCnt = 0;
    try {
      const esQs = [q].concat(fallbackQs);
      for (let qi = 0; qi < esQs.length; qi++) {
        const esUrl = "https://holmes.eslite.com/v1/search?q=" + encodeURIComponent(esQs[qi]) + "&page_size=6&page_no=1";
        const resp = UrlFetchApp.fetch(esUrl, {
          muteHttpExceptions: true,
          followRedirects: true,
          headers: {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
            "Origin": "https://www.eslite.com",
            "Referer": "https://www.eslite.com/"
          }
        });
        esStatus = String(resp.getResponseCode());
        if (resp.getResponseCode() === 200) {
          const data = JSON.parse(resp.getContentText() || "{}");
          const hits = Array.isArray(data.results) ? data.results : ((data.hits && data.hits.hit) ? data.hits.hit : []);
          if (hits.length > 0) {
            for (let i = 0; i < hits.length; i++) {
              const f = hits[i].fields || hits[i] || {};
              const title = String(Array.isArray(f.name) ? (f.name[0] || "") : (f.name || "")).trim();
              if (!title) continue;
              const ve = parseVolAndEditionGas_(title);
              const rawAu = f.authors || f.author || "";
              const author = Array.isArray(rawAu) ? rawAu.join(" / ") : String(rawAu || "");
              const rawPubField = f.manufacturers || f.manufacturer || "";
              const rawPub = Array.isArray(rawPubField) ? (rawPubField[0] || "") : rawPubField;
              const rawIsbnField = f.isbn13 || f.isbn || f.ean || f.isbn10 || "";
              const rawIsbn = Array.isArray(rawIsbnField) ? (rawIsbnField[0] || "") : rawIsbnField;
              let img = String(Array.isArray(f.product_photo_url) ? (f.product_photo_url[0] || "") : (f.product_photo_url || "")).trim();
              if (img && img.indexOf("http") !== 0) img = "https://s.eslite.com" + (img.charAt(0) === "/" ? "" : "/") + img;
              let purl = String(Array.isArray(f.url) ? (f.url[0] || "") : (f.url || "")).trim();
              if (!purl && (f.id || f.eslite_sn)) purl = "https://www.eslite.com/product/" + String(f.id || f.eslite_sn);
              if (purl && purl.indexOf("http") !== 0) purl = "https://www.eslite.com" + (purl.charAt(0) === "/" ? "" : "/") + purl;
              const lp = normalizePriceJs_(f.mprice || f.retail_price || f.final_price);
              const sp = normalizePriceJs_(f.final_price || f.mprice);
              pushCand_({
                title: title,
                volume: ve.volume,
                edition: ve.edition,
                author: author,
                publisher: normalizePublisherJs_(rawPub),
                publish_date: normalizeDateJs_(f.publish_time || f.manufacturer_date || ""),
                list_price: lp,
                sale_price: sp || lp,
                isbn: normalizeIsbnJs_(rawIsbn || (isIsbnQuery ? (qIsbn || normOrig) : "")),
                store: "誠品線上",
                url: purl,
                image_url: img
              });
              esCnt++;
            }
            break;
          }
        }
      }
    } catch (err) {
      esStatus = "ERR";
      Logger.log("Eslite lookup error: " + err);
    }
    recDiag_("誠品(GAS)", esStatus, esCnt);
  }

  // 2. 金石堂搜尋（v5.0.4：修正 displayunit 多 class 與新版封面擷取）
  {
    let ksStatus = "0";
    let ksCnt = 0;
    try {
      const ksQs = [q].concat(fallbackQs.slice(0, 2));
      for (let qi = 0; qi < ksQs.length; qi++) {
        const ksUrl = "https://www.kingstone.com.tw/search/key/" + encodeURIComponent(ksQs[qi]);
        const resp = UrlFetchApp.fetch(ksUrl, {
          muteHttpExceptions: true,
          followRedirects: true,
          headers: { "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126.0.0.0 Safari/537.36" }
        });
        ksStatus = String(resp.getResponseCode());
        if (resp.getResponseCode() === 200) {
          const html = resp.getContentText() || "";
          const cards = html.split(/class=["'][^"']*\bdisplayunit\b[^"']*["']/i).slice(1, 5);
          if (cards.length > 0) {
            for (let i = 0; i < cards.length; i++) {
              const blk = cards[i];
              const mTitle = blk.match(/class=["'][^"']*pdnamebox[^"']*["'][^>]*>[\s\S]*?<a[^>]+href=["']([^"']+)["'][^>]*>([\s\S]*?)<\/a>/i)
                || blk.match(/<a[^>]+href=["'](\/basic\/[^"']+)["'][^>]*>[\s\S]*?alt=["']([^"']+)["']/i);
              if (!mTitle) continue;
              const rawHref = mTitle[1].replace(/&amp;/g, "&");
              const title = mTitle[2].replace(/<[^>]+>/g, "").replace(/\s+/g, " ").trim();
              if (!title) continue;
              const mAu = blk.match(/class=["'][^"']*author[^"']*["'][^>]*>([\s\S]*?)<\/(?:div|span)>/i);
              const author = mAu ? mAu[1].replace(/<[^>]+>/g, "").replace(/作者[:：]?/g, "").replace(/\s+/g, " ").trim() : "";
              const mPub = blk.match(/class=["'][^"']*pub[^"']*["'][^>]*>([\s\S]*?)<\/(?:div|span)>/i);
              const pub = mPub ? normalizePublisherJs_(mPub[1].replace(/<[^>]+>/g, "").replace(/出版社[:：]?/g, "").trim()) : "";
              const mDate = blk.match(/(\d{4}[\/\-]\d{1,2}[\/\-]\d{1,2})/);
              const mPrice = blk.match(/class=["'][^"']*sale_price[^"']*["'][^>]*>[\s\S]*?(\d{2,5})/i) || blk.match(/(\d{2,5})\s*元/);
              const mImg = blk.match(/(https?:\/\/assets\.kingstone\.com\.tw\/prodassets\/[^"'\s)]+\.(?:jpg|jpeg|png|webp))/i)
                || blk.match(/data-src=["'](https?:\/\/[^"']+\.(?:jpg|jpeg|png|webp)[^"']*)["']/i);
              const ve = parseVolAndEditionGas_(title);
              const sp = mPrice ? normalizePriceJs_(mPrice[1]) : "";
              pushCand_({
                title: title,
                volume: ve.volume,
                edition: ve.edition,
                author: author,
                publisher: pub,
                publish_date: mDate ? normalizeDateJs_(mDate[1]) : "",
                list_price: sp,
                sale_price: sp,
                isbn: isIsbnQuery ? (qIsbn || normOrig) : "",
                store: "金石堂",
                url: rawHref.indexOf("http") === 0 ? rawHref : ("https://www.kingstone.com.tw" + rawHref),
                image_url: mImg ? mImg[1] : ""
              });
              ksCnt++;
            }
            if (ksCnt > 0) break;
          } else {
            // 金石堂單本 ISBN 命中時可能直跳詳情頁（/basic/...），解析 JSON-LD 或 og:title
            let ksDetailHit = false;
            const ldMatches = html.match(/<script[^>]+type=["']application\/ld\+json["'][^>]*>([\s\S]*?)<\/script>/gi) || [];
            for (let li = 0; li < ldMatches.length; li++) {
              const inner = ldMatches[li].replace(/^<script[^>]*>|<\/script>$/gi, "").trim();
              try {
                const obj = JSON.parse(inner);
                const arr = Array.isArray(obj) ? obj : [obj];
                for (let ai = 0; ai < arr.length; ai++) {
                  const it = arr[ai] || {};
                  const tp = String(it["@type"] || "");
                  if (tp !== "Book" && tp !== "Product") continue;
                  const dTitle = String(it.name || "").trim();
                  if (!dTitle) continue;
                  const ve = parseVolAndEditionGas_(dTitle);
                  const auObj = it.author;
                  const dAu = Array.isArray(auObj)
                    ? auObj.map(function (x) { return typeof x === "string" ? x : (x && x.name || ""); }).filter(Boolean).join(" / ")
                    : (typeof auObj === "string" ? auObj : (auObj && auObj.name || ""));
                  const pubObj = it.publisher;
                  const dPub = normalizePublisherJs_(typeof pubObj === "string" ? pubObj : (pubObj && pubObj.name || ""));
                  const off = Array.isArray(it.offers) ? (it.offers[0] || {}) : (it.offers || {});
                  const sp = normalizePriceJs_(off.price || off.lowPrice);
                  const dImg = Array.isArray(it.image) ? String(it.image[0] || "") : String(it.image || "");
                  pushCand_({
                    title: dTitle,
                    volume: ve.volume,
                    edition: ve.edition,
                    author: dAu,
                    publisher: dPub,
                    publish_date: normalizeDateJs_(it.datePublished || ""),
                    list_price: sp,
                    sale_price: sp,
                    isbn: normalizeIsbnJs_(it.isbn || (isIsbnQuery ? (qIsbn || normOrig) : "")),
                    store: "金石堂",
                    url: String(it.url || ksUrl),
                    image_url: dImg
                  });
                  ksCnt++;
                  ksDetailHit = true;
                }
              } catch (_) {}
            }
            if (!ksDetailHit && isIsbnQuery) {
              const mOg = html.match(/<meta[^>]+property=["']og:title["'][^>]+content=["']([^"']+)["']/i);
              const rawOg = mOg ? mOg[1].replace(/\s*[-－|｜]\s*金石堂.*$/, "").trim() : "";
              if (rawOg && rawOg.indexOf("搜尋") < 0 && rawOg.indexOf("找不到") < 0) {
                const ve = parseVolAndEditionGas_(rawOg);
                const mOgImg = html.match(/<meta[^>]+property=["']og:image["'][^>]+content=["']([^"']+)["']/i);
                pushCand_({
                  title: rawOg,
                  volume: ve.volume,
                  edition: ve.edition,
                  author: "",
                  publisher: "",
                  publish_date: "",
                  list_price: "",
                  sale_price: "",
                  isbn: normOrig || qIsbn,
                  store: "金石堂",
                  url: ksUrl,
                  image_url: mOgImg ? mOgImg[1] : ""
                });
                ksCnt++;
                ksDetailHit = true;
              }
            }
            if (ksDetailHit) break;
          }
        }
      }
    } catch (err) {
      ksStatus = "ERR";
      Logger.log("Kingstone lookup error: " + err);
    }
    recDiag_("金石堂", ksStatus, ksCnt);
  }

  // 2.5 國圖 ISBN 書目庫（v5.0.4：修復 &ensp; / &emsp; 導致序號被誤濾成 0 筆之 Bug）
  if (isIsbnQuery || compareAll || candidates.length < 2) {
    let nclStatus = "0";
    let nclCnt = 0;
    try {
      const nclInit = UrlFetchApp.fetch("https://isbn.ncl.edu.tw/NEW_ISBNNet/H30_SearchBooks.php?&Pfuncid=281&Pact=init4Simple", {
        muteHttpExceptions: true,
        followRedirects: true,
        headers: { "User-Agent": "Mozilla/5.0 BookTracker/" + GAS_VERSION }
      });
      nclStatus = String(nclInit.getResponseCode());
      if (nclInit.getResponseCode() === 200) {
        const initHtml = nclInit.getContentText() || "";
        const mTok = initHtml.match(/name=["']csrftoken["'][^>]*value=["']([^"']+)["']/i) ||
                     initHtml.match(/value=["']([^"']+)["'][^>]*name=["']csrftoken["']/i);
        const tok = mTok ? mTok[1] : "";
        const allHdrs = nclInit.getAllHeaders ? nclInit.getAllHeaders() : nclInit.getHeaders();
        let rawCookies = allHdrs["Set-Cookie"] || allHdrs["set-cookie"] || [];
        if (typeof rawCookies === "string") rawCookies = [rawCookies];
        const cookieHeader = rawCookies.map(function (c) { return String(c).split(";")[0].trim(); }).filter(Boolean).join("; ");
        const formPairs = [
          ["FO_SearchField0", isIsbnQuery ? "ISBN" : "Title"],
          ["FO_SearchValue0", isIsbnQuery ? (qIsbn || normOrig || q) : q],
          ["FB_clicked", "FB_開始查詢"],
          ["FB_pageSID", "Simple"],
          ["csrftoken", tok],
          ["FO_Match", "2"],
          ["FB_Search", " 開始查詢 "],
          ["FO_每頁筆數", "10"],
          ["FO_目前頁數", "1"],
          ["FB_ListOri", ""]
        ];
        const qsStr = formPairs.map(function (kv) {
          return encodeURIComponent(kv[0]) + "=" + encodeURIComponent(kv[1]);
        }).join("&");
        const b64Val = Utilities.base64Encode(Utilities.newBlob(qsStr, "text/plain", "utf-8").getBytes());
        const nclResp = UrlFetchApp.fetch("https://isbn.ncl.edu.tw/NEW_ISBNNet/H30_SearchBooks.php?&Pact=DisplayAll4Simple", {
          method: "post",
          muteHttpExceptions: true,
          followRedirects: true,
          headers: {
            "User-Agent": "Mozilla/5.0 BookTracker/" + GAS_VERSION,
            "Cookie": cookieHeader
          },
          payload: { "_b64": b64Val }
        });
        nclStatus = String(nclResp.getResponseCode());
        if (nclResp.getResponseCode() === 200) {
          const nHtml = nclResp.getContentText() || "";
          const rbIdx = nHtml.indexOf("ResultBox");
          const slice = rbIdx >= 0 ? nHtml.substring(rbIdx, rbIdx + 24000) : "";
          const trMatches = slice.match(/<tr[\s\S]*?<\/tr>/gi) || [];
          for (let ti = 0; ti < trMatches.length && nclCnt < 4; ti++) {
            const tds = trMatches[ti].match(/<td[^>]*>([\s\S]*?)<\/td>/gi) || [];
            if (tds.length < 6) continue;
            const cleanTd_ = function (s) {
              return String(s || "")
                .replace(/<[^>]+>/g, " ")
                .replace(/&(?:nbsp|ensp|emsp|thinsp|#160|#8194|#8195);/gi, " ")
                .replace(/&amp;/gi, "&")
                .replace(/\s+/g, " ")
                .trim();
            };
            const idxText = cleanTd_(tds[0]).replace(/[^\d]/g, "");
            if (!idxText || !/^\d+$/.test(idxText)) continue;
            const nTitle = cleanTd_(tds[2]);
            if (!nTitle || nTitle === "書名") continue;
            const nAuthor = cleanTd_(tds[3]);
            const nPub = normalizePublisherJs_(cleanTd_(tds[4]));
            let nDate = cleanTd_(tds[5]);
            const mRoc = nDate.match(/^(\d{2,3})\/(\d{1,2})/);
            if (mRoc) {
              const adYr = parseInt(mRoc[1], 10) + 1911;
              const mm = ("0" + parseInt(mRoc[2], 10)).slice(-2);
              nDate = adYr + "-" + mm + "-01";
            } else {
              nDate = normalizeDateJs_(nDate);
            }
            const ve = parseVolAndEditionGas_(nTitle);
            pushCand_({
              title: nTitle,
              volume: ve.volume,
              edition: ve.edition,
              author: nAuthor,
              publisher: nPub,
              publish_date: nDate,
              list_price: "",
              sale_price: "",
              isbn: isIsbnQuery ? (qIsbn || normOrig) : "",
              store: "國圖ISBN庫",
              url: "https://isbn.ncl.edu.tw/NEW_ISBNNet/",
              image_url: ""
            });
            nclCnt++;
          }
        }
      }
    } catch (err) {
      nclStatus = "ERR";
      Logger.log("NCL ISBN lookup error: " + err);
    }
    recDiag_("國圖", nclStatus, nclCnt);
  }

  // 2.6 三民網路書店（sanmin.com.tw）
  if (isIsbnQuery || compareAll || candidates.length < 2) {
    let smStatus = "0";
    let smCnt = 0;
    try {
      const smUrl = isIsbnQuery
        ? ("https://www.sanmin.com.tw/search/index/?ct=ISBN&qu=" + encodeURIComponent(qIsbn || normOrig || q))
        : ("https://www.sanmin.com.tw/search/index/?ct=K&qu=" + encodeURIComponent(q));
      const smResp = UrlFetchApp.fetch(smUrl, {
        muteHttpExceptions: true,
        followRedirects: true,
        headers: { "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126.0.0.0 Safari/537.36" }
      });
      smStatus = String(smResp.getResponseCode());
      if (smResp.getResponseCode() === 200) {
        const sHtml = smResp.getContentText() || "";
        const blocks = sHtml.split(/<div\s+class=["']Info["']>/i).slice(1, 5);
        for (let bi = 0; bi < blocks.length; bi++) {
          const blk = blocks[bi];
          const mT = blk.match(/<div\s+class=["']Title["'][^>]*>[\s\S]*?<a[^>]+href=["']([^"']+)["'][^>]*>[\s\S]*?<h3[^>]*>([\s\S]*?)<\/h3>/i) ||
                     blk.match(/<a[^>]+href=["'](\/product\/index\/[^"']+)["'][^>]*>([\s\S]*?)<\/a>/i);
          if (!mT) continue;
          const href = mT[1];
          const sTitle = mT[2].replace(/<[^>]+>/g, "").replace(/^\d+\.\s*/, "").replace(/\s+/g, " ").trim();
          if (!sTitle) continue;
          const mDate = blk.match(/class=["'][^"']*PublishDate[^"']*["'][^>]*>[\s\S]*?(\d{4}[\/\-]\d{1,2}[\/\-]\d{1,2})/i);
          const mAu = blk.match(/class=["'][^"']*Author[^"']*["'][^>]*>([\s\S]*?)<\/span>\s*<\/span>/i) ||
                      blk.match(/作者[：:]<\/b>([\s\S]*?)<\/span>/i);
          const sAu = mAu ? mAu[1].replace(/<[^>]+>/g, " ").replace(/作者[：:]/g, "").replace(/&nbsp;/gi, " ").replace(/\s+/g, " ").trim() : "";
          const mPub = blk.match(/class=["'][^"']*Publisher[^"']*["'][^>]*>([\s\S]*?)<\/span>\s*<\/span>/i) ||
                       blk.match(/出版社[：:]<\/b>([\s\S]*?)<\/span>/i);
          const sPub = mPub ? normalizePublisherJs_(mPub[1].replace(/<[^>]+>/g, " ").replace(/出版社[：:]/g, "").replace(/&nbsp;/gi, " ").trim()) : "";
          const mPrice = blk.match(/優惠價[\s\S]{0,60}?(\d{2,5})\s*元/) || blk.match(/定價[\s\S]{0,60}?(\d{2,5})\s*元/);
          const sp = mPrice ? normalizePriceJs_(mPrice[1]) : "";
          const ve = parseVolAndEditionGas_(sTitle);
          pushCand_({
            title: sTitle,
            volume: ve.volume,
            edition: ve.edition,
            author: sAu,
            publisher: sPub,
            publish_date: mDate ? normalizeDateJs_(mDate[1]) : "",
            list_price: sp,
            sale_price: sp,
            isbn: isIsbnQuery ? (qIsbn || normOrig) : "",
            store: "三民網路書店",
            url: href.indexOf("http") === 0 ? href : ("https://www.sanmin.com.tw" + href),
            image_url: ""
          });
          smCnt++;
        }
      }
    } catch (err) {
      smStatus = "ERR";
      Logger.log("Sanmin lookup error: " + err);
    }
    recDiag_("三民", smStatus, smCnt);
  }

  // 2.7 讀冊生活 TAAZE（v5.0.4：升級解析新版 <div class="media" data-TITLE_MAIN=...> 結構並相容舊版）
  if (isIsbnQuery || compareAll || candidates.length < 2) {
    let tzStatus = "0";
    let tzCnt = 0;
    try {
      const tzUrl = "https://www.taaze.tw/rwd_searchResult.html?keyType%5B%5D=0&keyword%5B%5D=" + encodeURIComponent(isIsbnQuery ? (qIsbn || normOrig || q) : q);
      const tzResp = UrlFetchApp.fetch(tzUrl, {
        muteHttpExceptions: true,
        followRedirects: true,
        validateHttpsCertificates: false,
        headers: { "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126.0.0.0 Safari/537.36" }
      });
      tzStatus = String(tzResp.getResponseCode());
      if (tzResp.getResponseCode() === 200) {
        const tHtml = tzResp.getContentText() || "";
        const mediaBlocks = tHtml.split(/<div\s+class=["']media["'][^>]*onMouseDown=/i).slice(1, 5);
        for (let bi = 0; bi < mediaBlocks.length; bi++) {
          const blk = mediaBlocks[bi];
          const mAttrT = blk.match(/data-TITLE_MAIN=['"]([^'"]+)['"]/i);
          const mHref = blk.match(/href=["'](https?:\/\/www\.taaze\.tw\/products\/\d+\.html|\/products\/\d+\.html)["']/i);
          const tTitle = mAttrT ? mAttrT[1].replace(/\s+/g, " ").trim() : "";
          if (!tTitle || tTitle.indexOf("資料搜尋中") >= 0) continue;
          const mAttrPub = blk.match(/data-PUBNM_MAIN=['"]([^'"]+)['"]/i);
          const mAttrLp = blk.match(/data-listprice_28=['"](\d+)['"]/i);
          const mAttrSp = blk.match(/data-saleprice_28=['"](\d+)['"]/i);
          const mBg = blk.match(/data-bg_url=['"]([^'"]+)['"]/i);
          let tImg = mBg ? mBg[1].trim() : "";
          if (tImg.indexOf("//") === 0) tImg = "https:" + tImg;
          const mAuBlk = blk.match(/class=['"]author['"][^>]*>([\s\S]*?)<\/div>/i);
          const tAu = mAuBlk ? mAuBlk[1].replace(/<[^>]+>/g, " ").replace(/作者[：:]/g, "").replace(/\s+/g, " ").trim() : "";
          const mDate = blk.match(/出版日期[：:]\s*(\d{4}[\/\-]\d{1,2}[\/\-]\d{1,2})/);
          const lp = mAttrLp ? normalizePriceJs_(mAttrLp[1]) : "";
          const sp = mAttrSp ? normalizePriceJs_(mAttrSp[1]) : lp;
          const href = mHref ? mHref[1] : "";
          const ve = parseVolAndEditionGas_(tTitle);
          pushCand_({
            title: tTitle,
            volume: ve.volume,
            edition: ve.edition,
            author: tAu,
            publisher: mAttrPub ? normalizePublisherJs_(mAttrPub[1].trim()) : "",
            publish_date: mDate ? normalizeDateJs_(mDate[1]) : "",
            list_price: lp,
            sale_price: sp,
            isbn: isIsbnQuery ? (qIsbn || normOrig) : "",
            store: "讀冊生活",
            url: href ? (href.indexOf("http") === 0 ? href : ("https://www.taaze.tw" + href)) : tzUrl,
            image_url: tImg
          });
          tzCnt++;
        }
        if (tzCnt === 0) {
          const blocks = tHtml.split(/class=["'][^"']*bookCaption[^"']*["']/i).slice(1, 5);
          for (let bi = 0; bi < blocks.length; bi++) {
            const blk = blocks[bi];
            const mT = blk.match(/<a[^>]+href=["'](https?:\/\/www\.taaze\.tw\/products\/[^"']+)["'][^>]*>([\s\S]*?)<\/a>/i) ||
                       blk.match(/<a[^>]+href=["'](\/products\/[^"']+)["'][^>]*>([\s\S]*?)<\/a>/i);
            if (!mT) continue;
            const href = mT[1];
            const tTitle = mT[2].replace(/<[^>]+>/g, "").replace(/\s+/g, " ").trim();
            if (!tTitle || tTitle.indexOf("資料搜尋中") >= 0) continue;
            const txt = blk.replace(/<[^>]+>/g, " ").replace(/&nbsp;/gi, " ").replace(/\s+/g, " ");
            const mAu = txt.match(/作者[：:]\s*([^\s出版]{1,40})/);
            const mDate = txt.match(/出版日期[：:]\s*(\d{4}[\/\-]\d{1,2}[\/\-]\d{1,2})/);
            const mPub = txt.match(/出版社[：:]\s*([^\s「」『』]{2,30})/);
            const mPrice = txt.match(/(?:特價|優惠價|定價)\s*[:：]?\s*(?:NT\$|\$)?\s*(\d{2,5})/);
            const sp = mPrice ? normalizePriceJs_(mPrice[1]) : "";
            const ve = parseVolAndEditionGas_(tTitle);
            pushCand_({
              title: tTitle,
              volume: ve.volume,
              edition: ve.edition,
              author: mAu ? mAu[1].trim() : "",
              publisher: mPub ? normalizePublisherJs_(mPub[1].trim()) : "",
              publish_date: mDate ? normalizeDateJs_(mDate[1]) : "",
              list_price: sp,
              sale_price: sp,
              isbn: isIsbnQuery ? (qIsbn || normOrig) : "",
              store: "讀冊生活",
              url: href.indexOf("http") === 0 ? href : ("https://www.taaze.tw" + href),
              image_url: ""
            });
            tzCnt++;
          }
        }
      }
    } catch (err) {
      tzStatus = "ERR";
      Logger.log("Taaze lookup error: " + err);
    }
    recDiag_("讀冊", tzStatus, tzCnt);
  }

  // 3. openBD 日本官方書目庫（支援 9784／9794／4 開頭日文原版書）
  const jpIsbn = qIsbn || normOrig;
  if (jpIsbn && (jpIsbn.indexOf("9784") === 0 || jpIsbn.indexOf("9794") === 0 || (jpIsbn.length === 10 && jpIsbn.charAt(0) === "4"))) {
    try {
      const obResp = UrlFetchApp.fetch("https://api.openbd.jp/v1/get?isbn=" + encodeURIComponent(jpIsbn), { muteHttpExceptions: true });
      if (obResp.getResponseCode() === 200) {
        const arr = JSON.parse(obResp.getContentText() || "[]");
        for (let i = 0; i < arr.length; i++) {
          const entry = arr[i];
          if (!entry || !entry.summary || !entry.summary.title) continue;
          const sm = entry.summary;
          let pd = String(sm.pubdate || "");
          if (/^\d{8}$/.test(pd)) pd = pd.substr(0, 4) + "-" + pd.substr(4, 2) + "-" + pd.substr(6, 2);
          let title = String(sm.title || "").trim();
          if (sm.volume && title.indexOf(sm.volume) < 0) title += " (" + sm.volume + ")";
          const ve = parseVolAndEditionGas_(title);
          let lp = "";
          try {
            const prices = entry.onix.ProductSupply.SupplyDetail.Price || [];
            if (prices.length && prices[0].PriceAmount) lp = normalizePriceJs_(prices[0].PriceAmount);
          } catch (_) {}
          pushCand_({
            title: title,
            volume: ve.volume || String(sm.volume || ""),
            edition: ve.edition,
            author: String(sm.author || ""),
            publisher: String(sm.publisher || ""),
            publish_date: pd,
            list_price: lp,
            sale_price: lp,
            isbn: normalizeIsbnJs_(sm.isbn || jpIsbn),
            store: "openBD(日本)",
            url: "https://www.hanmoto.com/bd/isbn/" + jpIsbn,
            image_url: String(sm.cover || "")
          });
        }
      }
    } catch (err) {
      Logger.log("openBD lookup error: " + err);
    }
  }

  // 4. Google Books API（比對模式全開；ISBN 搜尋 0 筆時自動降級以純條碼再搜一次）
  if (compareAll || candidates.length === 0 || (!isIsbnQuery && candidates.length < 3)) {
    try {
      const gbQueries = (isIsbnQuery && (qIsbn || normOrig))
        ? [("isbn:" + (qIsbn || normOrig)), (qIsbn || normOrig)]
        : [q];
      for (let gqi = 0; gqi < gbQueries.length; gqi++) {
        const gbUrl = "https://www.googleapis.com/books/v1/volumes?q=" + encodeURIComponent(gbQueries[gqi]) + "&maxResults=4&printType=books";
        const resp = UrlFetchApp.fetch(gbUrl, { muteHttpExceptions: true });
        if (resp.getResponseCode() === 200) {
          const data = JSON.parse(resp.getContentText() || "{}");
          const items = data.items || [];
          if (items.length > 0) {
            for (let i = 0; i < items.length; i++) {
              const vi = items[i].volumeInfo || {};
              const tMain = String(vi.title || "").trim();
              const tSub = String(vi.subtitle || "").trim();
              const title = (tMain && tSub && tMain.indexOf(tSub) < 0) ? (tMain + "：" + tSub) : tMain;
              if (!title) continue;
              const ve = parseVolAndEditionGas_(title);
              let gbIsbn = "";
              const ids = vi.industryIdentifiers || [];
              for (let j = 0; j < ids.length; j++) {
                if (ids[j].type === "ISBN_13") { gbIsbn = normalizeIsbnJs_(ids[j].identifier); break; }
              }
              let img = String((vi.imageLinks && (vi.imageLinks.thumbnail || vi.imageLinks.smallThumbnail)) || "");
              if (img.indexOf("http://") === 0) img = "https://" + img.substring(7);
              const si = items[i].saleInfo || {};
              const lp = normalizePriceJs_(si.listPrice && si.listPrice.amount);
              const sp = normalizePriceJs_(si.retailPrice && si.retailPrice.amount);
              pushCand_({
                title: title,
                volume: ve.volume,
                edition: ve.edition,
                author: (vi.authors || []).join(" / "),
                publisher: normalizePublisherJs_(vi.publisher || ""),
                publish_date: normalizeDateJs_(vi.publishedDate || ""),
                list_price: lp,
                sale_price: sp || lp,
                isbn: gbIsbn || (isIsbnQuery ? (qIsbn || normOrig) : ""),
                store: "Google Books",
                url: String(vi.infoLink || ""),
                image_url: img
              });
            }
            break;
          }
        }
      }
    } catch (err) {
      Logger.log("Google Books lookup error: " + err);
    }
  }

  // 4.5 預留接口：Google Custom Search API（僅於上方已填入 GOOGLE_CSE_API_KEY 與 GOOGLE_CSE_CX 時才啟用）
  if (GOOGLE_CSE_API_KEY && GOOGLE_CSE_CX && (candidates.length === 0 || (compareAll && candidates.length < 3))) {
    try {
      const cseUrl = "https://www.googleapis.com/customsearch/v1?key=" + encodeURIComponent(GOOGLE_CSE_API_KEY)
        + "&cx=" + encodeURIComponent(GOOGLE_CSE_CX) + "&q=" + encodeURIComponent(q) + "&num=4";
      const cseResp = UrlFetchApp.fetch(cseUrl, { muteHttpExceptions: true });
      if (cseResp.getResponseCode() === 200) {
        const cData = JSON.parse(cseResp.getContentText() || "{}");
        const cItems = cData.items || [];
        for (let ci = 0; ci < cItems.length; ci++) {
          const it = cItems[ci] || {};
          const rawTitle = String(it.title || "").replace(/\s*[-－|｜]\s*(?:博客來|金石堂|誠品線上|讀墨|Readmoo|三民網路書店|讀冊生活|BOOK☆WALKER|東立|台灣角川).*$/i, "").trim();
          if (!rawTitle) continue;
          const pm = it.pagemap || {};
          const meta = (pm.metatags && pm.metatags[0]) || {};
          const img = String(meta["og:image"] || (pm.cse_thumbnail && pm.cse_thumbnail[0] && pm.cse_thumbnail[0].src) || "");
          const ve = parseVolAndEditionGas_(rawTitle);
          pushCand_({
            title: rawTitle,
            volume: ve.volume,
            edition: ve.edition,
            author: String(meta["book:author"] || meta.author || ""),
            publisher: normalizePublisherJs_(meta["book:publisher"] || ""),
            publish_date: normalizeDateJs_(meta["book:release_date"] || ""),
            list_price: "",
            sale_price: "",
            isbn: normalizeIsbnJs_(meta["book:isbn"] || (isIsbnQuery ? (qIsbn || normOrig) : "")),
            store: "Google 搜尋 (CSE)",
            url: String(it.link || ""),
            image_url: img
          });
        }
      }
    } catch (err) {
      Logger.log("Google CSE lookup error: " + err);
    }
  }

  // 5. 比對模式同步搜尋「我的試算表現有書單（同系列+1）」
  if (compareAll) {
    const mySeries = searchMySheetSeriesGas_(q);
    for (let i = 0; i < mySeries.length; i++) pushCand_(mySeries[i]);
  }

  candidates.sort(function (a, b) {
    const sa = Number(a.completeness_score || 0);
    const sb = Number(b.completeness_score || 0);
    return sb - sa;
  });

  return candidates.slice(0, compareAll ? 14 : 8);
}


function mobileSearchOnline(keyword, originalIsbn) {
  const kw = String(keyword || "").trim();
  if (!kw) return { ok: false, error: "請輸入書名或 ISBN 關鍵字" };
  const diag = [];
  const cands = lookupOnlineBooksGas_(kw, originalIsbn || "", true, diag);
  return {
    ok: true,
    candidates: cands,
    online_book: cands.length ? cands[0] : null,
    diagnostics: diag
  };
}


function mobileQuickAddBook(bookObj, destMode) {
  let docLock = null;
  try {
    docLock = LockService.getDocumentLock();
    if (!docLock.tryLock(20000)) return { ok: false, error: "試算表正忙於寫入，請稍候 2 秒再試" };
  } catch (_) { docLock = null; }
  try {
    const b = bookObj || {};
    const t = String(b.title || "").trim();
    if (!t) return { ok: false, error: "請填寫書名" };
    const mode = String(destMode || "purchased_physical");
    const ss = SpreadsheetApp.getActiveSpreadsheet();
    const today = Utilities.formatDate(new Date(), Session.getScriptTimeZone(), "yyyy-MM-dd");
    const cleanIsbn = normalizeIsbnJs_(b.isbn || "");
    const cleanPub = normalizePublisherJs_(b.publisher || "");
    const cleanLp = normalizePriceJs_(b.list_price || b.sale_price);
    const cleanSp = normalizePriceJs_(b.sale_price || b.list_price);
    const cleanDate = normalizeDateJs_(b.publish_date || "");
    const vol = String(b.volume || "").trim();
    const ed = String(b.edition || "普通版").trim() || "普通版";
    const author = String(b.author || "").trim();
    const illustrator = String(b.illustrator || "").trim();
    const store = String(b.store || "手機現場核對").trim();
    const url = String(b.url || "").trim();
    const circle = String(b.circle || "").trim();
    const note = String(b.note || "").trim();
    const recId = String(b.record_id || "").trim() || generateRecordIdJs_();

    const seriesName = String(b.series_name || "").trim() || extractSeriesNameGas_(t);
    const signedBook = normalizeSignedJs_(b.signed_book !== undefined ? b.signed_book : b.is_signed);
    const completedBook = normalizeCompletedJs_(b.completed_book !== undefined ? b.completed_book : b.is_completed) || (isFinalVolumeTitleJs_(t) ? "是" : "");
    if (mode === "wishlist_auto" || mode === "wishlist_physical" || mode === "wishlist_ebook") {
      const rules = getSavedPublisherRules_();
      const isPhys = (mode === "wishlist_physical") ? true
        : (mode === "wishlist_ebook" ? false : isPhysicalPublisherJs_(cleanPub, rules.physical_publishers, rules.ebook_publishers, rules.default_target_sheet));
      const targetName = isPhys ? SHEET_WISHLIST : SHEET_EBOOK_WISHLIST;
      const mediaType = isPhys ? "實體書" : "電子書";
      const sheet = ensureSheet_(ss, targetName, WISHLIST_HEADERS, isPhys ? "#1e3a8a" : "#0f766e");
      migrateSheetSchemaIfNeeded_(sheet, WISHLIST_HEADERS, true);
      const row = [
        false, t, vol, ed, author, cleanPub, cleanDate,
        cleanLp, cleanSp, store, url, today, note,
        mediaType, "", "", "", "", "", circle, cleanIsbn, t, recId, seriesName, signedBook, completedBook, illustrator, String(b.work_group || "").trim(), String(b.reading_note || "").trim()
      ];
      sheet.appendRow(row);
      const lastR = sheet.getLastRow();
      apply23ColFormats_(sheet, lastR - 1, false);
      sheet.getRange(lastR, 1).insertCheckboxes();
      sortWishlistSheetByName_(targetName);
      const revW = bumpSheetRevision_();
      appendSyncLog_("mobile", "", "add", targetName, recId, t, { media_type: mediaType, series_name: seriesName, signed_book: signedBook, completed_book: completedBook }, revW);
      if (b.image_url) updateMobileIndexCoverUrls_([{ record_id: recId, title: t, isbn: cleanIsbn, cover_url: b.image_url }]);
      return { ok: true, title: t, series_name: seriesName, isbn: cleanIsbn, media_type: mediaType, record_id: recId, destination: targetName, revision: revW };
    }

    const purchasedSheet = ensureSheet_(ss, SHEET_PURCHASED, PURCHASED_HEADERS, "#14532d");
    migrateSheetSchemaIfNeeded_(purchasedSheet, PURCHASED_HEADERS, false);
    const mediaType = (mode === "purchased_ebook") ? "電子書" : "實體書";
    const pRow = [
      today, t, vol, ed, author, cleanPub, cleanDate,
      cleanLp, cleanSp, store, url, today, note,
      mediaType, "", "", "", "", "", circle, cleanIsbn, t, recId, seriesName, signedBook, completedBook, illustrator, String(b.work_group || "").trim(), String(b.reading_note || "").trim()
    ];
    purchasedSheet.appendRow(pRow);
    apply23ColFormats_(purchasedSheet, purchasedSheet.getLastRow() - 1, true);
    sortPurchasedSheet_();
    const revP = bumpSheetRevision_();
    appendSyncLog_("mobile", "", "add", SHEET_PURCHASED, recId, t, { media_type: mediaType, series_name: seriesName }, revP);
    if (b.image_url) updateMobileIndexCoverUrls_([{ record_id: recId, title: t, isbn: cleanIsbn, cover_url: b.image_url }]);
    const destLabel = (mediaType === "電子書") ? "已購買清單(新)（電子書）" : "已購買清單(新)（實體書）";
    return { ok: true, title: t, series_name: seriesName, isbn: cleanIsbn, media_type: mediaType, record_id: recId, purchased_date: today, destination: destLabel, revision: revP };
  } finally {
    if (docLock) try { docLock.releaseLock(); } catch (_) {}
  }
}


/**
 * v4.0.0：手機端單次高速讀取（自動檢查 `_BookTracker手機精簡索引` 版本，同時帶回 23 欄獨立屬性、封面網址、同步新書與追蹤系列）
 */
function mobileGetWishlists() {
  rebuildMobileIndexIfStale_(false);
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  const idxSheet = ss.getSheetByName(SHEET_MOBILE_INDEX);
  const physical = [];
  const ebook = [];
  const purchased = [];

  if (idxSheet && idxSheet.getLastRow() > 1) {
    const vals = idxSheet.getRange(2, 1, idxSheet.getLastRow() - 1, MOBILE_INDEX_HEADERS.length).getValues();
    for (let i = 0; i < vals.length; i++) {
      const v = vals[i];
      const cat = String(v[0] || "").trim();
      const title = String(v[4] || "").trim();
      if (!title) continue;
      const item = {
        sheet: String(v[1] || ""),
        record_id: String(v[2] || "").trim(),
        book_key: String(v[3] || title).trim(),
        title: title,
        volume: String(v[5] || "").trim(),
        edition: String(v[6] || "普通版").trim(),
        author: String(v[7] || "").trim(),
        publisher: normalizePublisherJs_(v[8] || ""),
        publish_date: normalizeDateJs_(v[9] || ""),
        date: normalizeDateJs_(v[10] || "") || String(v[10] || "").trim(),
        list_price: normalizePriceJs_(v[11]) || 0,
        sale_price: normalizePriceJs_(v[12]) || normalizePriceJs_(v[11]) || 0,
        media_type: normalizeMediaTypeJs_(v[13], cat === "ebook" ? "電子書" : "實體書"),
        read_status: String(v[14] || "").trim(),
        rating: normalizeRatingJs_(v[15]) || 0,
        location: String(v[16] || "").trim(),
        condition: String(v[17] || "").trim(),
        loan_status: String(v[18] || "").trim(),
        circle: String(v[19] || "").trim(),
        isbn: normalizeIsbnJs_(v[20] || ""),
        note: String(v[21] || "").trim(),
        cover_url: String(v[22] || "").trim(),
        series_name: String(v[23] || "").trim() || extractSeriesNameGas_(title),
        store: String(v[24] || "").trim(),
        signed_book: normalizeSignedJs_(v[25] || ""),
        completed_book: normalizeCompletedJs_(v[26] || ""),
        illustrator: String(v[27] || "").trim(),
        work_group: String(v[28] || "").trim(),
        reading_note: String(v[29] || "").trim()
      };
      if (cat === "physical") physical.push(item);
      else if (cat === "ebook") ebook.push(item);
      else purchased.push(item);
    }
  }

  const trackedList = [];
  const sTr = ss.getSheetByName(SHEET_TRACKED);
  if (sTr && sTr.getLastRow() > 1) {
    const tRows = rowsToObjectsDynamic_(sTr);
    for (let i = 0; i < tRows.length; i++) {
      const r = tRows[i];
      const sn = String(r["系列名"] || "").trim();
      if (!sn) continue;
      trackedList.push({
        enabled: r["啟用追蹤"] !== false && r["啟用追蹤"] !== "FALSE",
        series_name: sn,
        max_vol: String(r["目前最高集數"] || ""),
        sources: String(r["追蹤來源"] || ""),
        wishlist_count: Number(r["待買冊數"] || 0),
        bought_count: Number(r["已買冊數"] || 0),
        note: String(r["備註"] || "")
      });
    }
  }

  const nbSnap = loadMobileNewbooksSnapshot_();
  let djAffixRules = { enabled: true, prefixes: ["【サイン本】", "【当選者用】", "【サイン会応募用商品】", "【直筆サイン入り】"], suffixes: [] };
  let commAffixRules = { enabled: true, prefixes: [], suffixes: [] };
  let seriesStatuses = {};
  let bookCatOverrides = {};
  let seriesCatOverrides = {};
  let customShelfCats = [];
  let seriesCovOverrides = {};
  let shelfPrefsMob = {};
  let uiPrefsMob = {};
  let rulesManifestMob = null;
  let ignoredPersonsMob = [];
  let doujinCirclesMob = readDoujinCirclesSheet_(ss);
  try {
    const bk = loadSettingsBackup_();
    const snap = bk && bk.found && bk.snapshot;
    if (snap && snap.rules_manifest && typeof snap.rules_manifest === "object") {
      rulesManifestMob = snap.rules_manifest;
      if (rulesManifestMob.creators && Array.isArray(rulesManifestMob.creators.ignored_persons)) {
        ignoredPersonsMob = ignoredPersonsMob.concat(rulesManifestMob.creators.ignored_persons);
      }
    }
    if (!doujinCirclesMob.length && snap && Array.isArray(snap.doujin_circles)) {
      doujinCirclesMob = snap.doujin_circles.map(function (c) {
        return {
          id: String(c.id || ""),
          circle_name: String(c.circle_name || c.name || "").trim(),
          authors: Array.isArray(c.authors) ? c.authors : [],
          notify_new_releases: !!c.notify_new_releases
        };
      }).filter(function (c) { return !!c.circle_name; });
    }
    const ds = snap && snap.doujin_settings;
    if (ds && typeof ds === "object") {
      djAffixRules = {
        enabled: ds.hide_title_affixes_enabled !== false,
        prefixes: Array.isArray(ds.hidden_title_prefixes) ? ds.hidden_title_prefixes : djAffixRules.prefixes,
        suffixes: Array.isArray(ds.hidden_title_suffixes) ? ds.hidden_title_suffixes : []
      };
    }
    const cs = snap && snap.commercial_affix_settings;
    if (cs && typeof cs === "object") {
      commAffixRules = {
        enabled: cs.hide_title_affixes_enabled !== false,
        prefixes: Array.isArray(cs.hidden_title_prefixes) ? cs.hidden_title_prefixes : [],
        suffixes: Array.isArray(cs.hidden_title_suffixes) ? cs.hidden_title_suffixes : []
      };
    }
    if (snap && snap.series_statuses && typeof snap.series_statuses === "object") {
      seriesStatuses = snap.series_statuses;
    }
    if (snap && snap.book_category_overrides && typeof snap.book_category_overrides === "object") {
      bookCatOverrides = snap.book_category_overrides;
    }
    if (snap && snap.series_category_overrides && typeof snap.series_category_overrides === "object") {
      seriesCatOverrides = snap.series_category_overrides;
    }
    if (snap && Array.isArray(snap.custom_shelf_categories)) {
      customShelfCats = snap.custom_shelf_categories;
    }
    if (snap && snap.series_cover_overrides && typeof snap.series_cover_overrides === "object") {
      seriesCovOverrides = snap.series_cover_overrides;
    }
    if (snap && snap.shelf_prefs && typeof snap.shelf_prefs === "object") {
      shelfPrefsMob = snap.shelf_prefs;
    }
    if (snap && snap.ui_prefs && typeof snap.ui_prefs === "object") {
      uiPrefsMob = snap.ui_prefs;
    }
  } catch (_) {}
  let webAppUrl = "";
  try { webAppUrl = ScriptApp.getService().getUrl() || ""; } catch (_) {}
  const personsMob = _readPersonsSheet_(ss);
  const pubSigsMob = _readSignaturesSheet_(ss, SHEET_SIGNATURES_PUBLIC, "public");
  try {
    const decSh = ss.getSheetByName(SHEET_DECISIONS);
    if (decSh && decSh.getLastRow() > 1) {
      const decVals = decSh.getRange(2, 1, decSh.getLastRow() - 1, DECISIONS_HEADERS.length).getValues();
      for (let di = 0; di < decVals.length; di++) {
        if (String(decVals[di][1] || "").trim() === "person_ignored") {
          try {
            const pObj = JSON.parse(String(decVals[di][3] || "{}"));
            if (pObj && pObj.name) ignoredPersonsMob.push(String(pObj.name).trim());
            if (pObj && pObj.name_key) ignoredPersonsMob.push(String(pObj.name_key).trim());
          } catch (_) {
            const dkRaw = String(decVals[di][0] || "").replace(/^person_ignored:/, "").trim();
            if (dkRaw) ignoredPersonsMob.push(dkRaw);
          }
        }
      }
    }
  } catch (_) {}
  const _igSeenMob = {};
  ignoredPersonsMob = ignoredPersonsMob.filter(function (x) {
    const s = String(x || "").trim();
    if (!s || _igSeenMob[s]) return false;
    _igSeenMob[s] = true;
    return true;
  });
  let hasPrivPin = false;
  try { hasPrivPin = !!PropertiesService.getDocumentProperties().getProperty(PROP_MOBILE_PRIV_PIN_HASH); } catch (_) {}

  return {
    ok: true,
    unchanged: false,
    version: GAS_VERSION,
    revision: getSheetRevision_(),
    protection_enabled: isSheetProtectionEnabled_(),
    webapp_url: webAppUrl,
    synced_at: Utilities.formatDate(new Date(), Session.getScriptTimeZone() || "Asia/Taipei", "yyyy-MM-dd HH:mm"),
    physical: physical,
    ebook: ebook,
    purchased: purchased,
    tracked: trackedList,
    newbooks_snap: nbSnap,
    doujin_affix_rules: djAffixRules,
    commercial_affix_rules: commAffixRules,
    series_statuses: seriesStatuses,
    book_category_overrides: bookCatOverrides,
    series_category_overrides: seriesCatOverrides,
    custom_shelf_categories: customShelfCats,
    series_cover_overrides: seriesCovOverrides,
    shelf_prefs: shelfPrefsMob,
    ui_prefs: uiPrefsMob,
    doujin_circles: doujinCirclesMob,
    persons: personsMob,
    signatures_public: pubSigsMob,
    rules_manifest: rulesManifestMob,
    ignored_persons: ignoredPersonsMob,
    has_private_pin: hasPrivPin
  };
}


/**
 * v3.0.2 / v4.0.0：輕量雲端版本戳同步 — 若雲端版本與手機本機版本一致則不讀任何分頁，直接回傳 unchanged: true
 */
function mobileCheckAndSync(localRevision, forceFull) {
  const cloudRev = getSheetRevision_();
  const loc = parseInt(localRevision || "0", 10);
  if (!forceFull && !isNaN(loc) && loc > 0 && loc === cloudRev) {
    return {
      ok: true,
      unchanged: true,
      version: GAS_VERSION,
      revision: cloudRev,
      protection_enabled: isSheetProtectionEnabled_(),
      checked_at: Utilities.formatDate(new Date(), Session.getScriptTimeZone() || "Asia/Taipei", "yyyy-MM-dd HH:mm")
    };
  }
  return mobileGetWishlists();
}


/**
 * v4.12.2：手機端書架圖片快取代理（改用圖片檔頭魔術位元驗證相容金石堂 octet-stream、上限放寬至 1.5MB、補全各店標頭）
 */
function mobileProxyCover(imgUrl) {
  let url = String(imgUrl || "").trim();
  if (!url || !/^https?:\/\//i.test(url)) return { ok: false, error: "無效的圖片網址" };
  try {
    if (url.indexOf("melonbooks") >= 0 && url.indexOf("resize_image.php") >= 0) {
      const mImg = url.match(/[?&]image=([^&]+)/i);
      if (mImg) {
        url = "https://melonbooks.akamaized.net/user_data/packages/resize_image.php?image=" + mImg[1];
      }
    }
    const hdrs = {
      "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
      "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8"
    };
    const low = url.toLowerCase();
    if (low.indexOf("melonbooks") >= 0) {
      hdrs["Referer"] = "https://www.melonbooks.co.jp/";
      hdrs["Cookie"] = "AUTH_ADULT=1";
    } else if (low.indexOf("toranoana") >= 0) {
      hdrs["Referer"] = "https://ec.toranoana.jp/";
      hdrs["Cookie"] = "adflg=0";
    } else if (low.indexOf("books.com.tw") >= 0 || low.indexOf("book.com.tw") >= 0) {
      hdrs["Referer"] = "https://www.books.com.tw/";
    } else if (low.indexOf("eslite") >= 0) {
      hdrs["Referer"] = "https://www.eslite.com/";
    } else if (low.indexOf("kingstone") >= 0) {
      hdrs["Referer"] = "https://www.kingstone.com.tw/";
    } else if (low.indexOf("bookwalker") >= 0) {
      hdrs["Referer"] = "https://www.bookwalker.com.tw/";
    }
    const resp = UrlFetchApp.fetch(url, {
      muteHttpExceptions: true,
      followRedirects: true,
      headers: hdrs
    });
    const code = resp.getResponseCode();
    if (code !== 200) return { ok: false, error: "HTTP " + code };
    const blob = resp.getBlob();
    const bytes = blob.getBytes();
    if (!bytes || bytes.length < 100 || bytes.length > 1572864) {
      return { ok: false, error: "圖片大小超出快取上限 (" + (bytes ? Math.round(bytes.length / 1024) : 0) + "KB)" };
    }
    let ctype = String(blob.getContentType() || "").split(";")[0].trim().toLowerCase();
    // 透過檔頭魔術位元驗證圖片格式（救回金石堂等回傳 application/octet-stream 之正常圖片）
    const b0 = bytes[0] & 0xff, b1 = bytes[1] & 0xff, b2 = bytes[2] & 0xff, b3 = bytes[3] & 0xff;
    let sniffed = "";
    if (b0 === 0xff && b1 === 0xd8 && b2 === 0xff) sniffed = "image/jpeg";
    else if (b0 === 0x89 && b1 === 0x50 && b2 === 0x4e && b3 === 0x47) sniffed = "image/png";
    else if (b0 === 0x47 && b1 === 0x49 && b2 === 0x46 && b3 === 0x38) sniffed = "image/gif";
    else if (bytes.length >= 12 && b0 === 0x52 && b1 === 0x49 && b2 === 0x46 && b3 === 0x46 && (bytes[8] & 0xff) === 0x57 && (bytes[9] & 0xff) === 0x45 && (bytes[10] & 0xff) === 0x42 && (bytes[11] & 0xff) === 0x50) sniffed = "image/webp";
    if (sniffed) {
      ctype = sniffed;
    } else if (ctype.indexOf("image/") !== 0) {
      return { ok: false, error: "非圖片內容 (" + (ctype || "unknown") + ")" };
    }
    const b64 = Utilities.base64Encode(bytes);
    return { ok: true, data_url: "data:" + ctype + ";base64," + b64, bytes: bytes.length };
  } catch (err) {
    return { ok: false, error: String(err) };
  }
}


/**
 * v4.0.0：手機端單筆即時編輯完整 23 欄（載體類型／閱讀進度／個人評分／書櫃位置／書況／借閱狀態／社團／備註）
 */
function mobileUpdateBook(sheetType, spec, updates) {
  let docLock = null;
  try {
    docLock = LockService.getDocumentLock();
    if (!docLock.tryLock(20000)) return { ok: false, error: "試算表正忙於寫入，請稍候再試" };
  } catch (_) { docLock = null; }
  try {
    const sp = spec || {};
    const res = updateBookRow_(sheetType || "purchased", sp.book_key || "", sp.orig_title || sp.title || "", sp.orig_isbn || sp.isbn || "", updates || {}, sp.record_id || "");
    if (!res || !res.updated) return { ok: false, error: "找不到該書籍列，請先檢查雲端更新" };
    const rev = bumpSheetRevision_();
    appendSyncLog_("mobile", "", "patch", res.sheet, res.record_id || sp.record_id || "", res.title || sp.title || "", updates || {}, rev);
    return { ok: true, updated: res.updated, title: res.title, record_id: res.record_id, revision: rev };
  } finally {
    if (docLock) try { docLock.releaseLock(); } catch (_) {}
  }
}


/**
 * v4.0.0：手機端將待購書於實體⇄電子互轉
 */
function mobileMoveWishlist(fromSheet, toSheet, spec) {
  let docLock = null;
  try {
    docLock = LockService.getDocumentLock();
    if (!docLock.tryLock(20000)) return { ok: false, error: "試算表正忙於寫入，請稍候再試" };
  } catch (_) { docLock = null; }
  try {
    const sp = spec || {};
    const res = moveWishlistTarget_(fromSheet, toSheet, sp.book_key || "", sp.title || "", sp.isbn || "", sp.record_id || "");
    if (!res || !res.moved) return { ok: false, error: "找不到可搬移的待購書" };
    const rev = bumpSheetRevision_();
    appendSyncLog_("mobile", "", "move", res.destination, res.record_id || sp.record_id || "", res.title || sp.title || "", { from: fromSheet, to: toSheet }, rev);
    return { ok: true, moved: res.moved, destination: res.destination, revision: rev };
  } finally {
    if (docLock) try { docLock.releaseLock(); } catch (_) {}
  }
}


/**
 * v4.5.0：手機端安全刪除單筆書籍（自動先寫入雲端回滾庫，支援已購／實體待購／電子待購）
 */
function mobileDeleteBook(sheetType, spec) {
  let docLock = null;
  try {
    docLock = LockService.getDocumentLock();
    if (!docLock.tryLock(20000)) return { ok: false, error: "試算表正忙於寫入，請稍候再試" };
  } catch (_) { docLock = null; }
  try {
    const sp = spec || {};
    const st = (sheetType === "physical" || sheetType === "ebook") ? sheetType : "purchased";
    const sheetName = (st === "physical") ? SHEET_WISHLIST : ((st === "ebook") ? SHEET_EBOOK_WISHLIST : SHEET_PURCHASED);
    appendCloudRollback_("mobile", "delete", sheetName, sp.record_id || "", sp.title || "", sp);
    const res = deleteBooksFromSheet_(st, sp.book_key ? [sp.book_key] : [], sp.title ? [sp.title] : [], sp.isbn ? [sp.isbn] : [], {
      single_only: true,
      record_id: sp.record_id || "",
      orig_title: sp.title || "",
      orig_isbn: sp.isbn || ""
    });
    if (!res || !res.deleted) return { ok: false, error: "找不到該筆書籍列，請先檢查雲端同步" };
    const rev = bumpSheetRevision_();
    appendSyncLog_("mobile", "", "delete", res.sheet, sp.record_id || "", sp.title || "", { sheet_type: st }, rev);
    return { ok: true, deleted: res.deleted, sheet: res.sheet, revision: rev };
  } finally {
    if (docLock) try { docLock.releaseLock(); } catch (_) {}
  }
}


/**
 * 手機端購物籃批次將已勾選待購書籍轉入「已購買清單(新)」
 */
function mobileBatchTransferPurchased(items) {
  let docLock = null;
  try {
    docLock = LockService.getDocumentLock();
    if (!docLock.tryLock(20000)) return { ok: false, error: "試算表正忙於寫入，請稍候再試" };
  } catch (_) { docLock = null; }
  try {
    const arr = Array.isArray(items) ? items : [];
    if (!arr.length) return { ok: false, error: "尚未勾選任何書籍" };
    const physKeys = [];
    const ebookKeys = [];
    for (let i = 0; i < arr.length; i++) {
      const it = arr[i] || {};
      const k = String(it.book_key || it.title || "").trim();
      if (!k) continue;
      if (it.sheet === SHEET_EBOOK_WISHLIST || it.sheet === "ebook") ebookKeys.push(k);
      else physKeys.push(k);
    }
    const ss = SpreadsheetApp.getActiveSpreadsheet();
    const purchasedSheet = ensureSheet_(ss, SHEET_PURCHASED, PURCHASED_HEADERS, "#14532d");
    migrateSheetSchemaIfNeeded_(purchasedSheet, PURCHASED_HEADERS, false);
    let total = 0;
    if (physKeys.length) total += transferFromSingleSheet_(ss, SHEET_WISHLIST, purchasedSheet, physKeys);
    if (ebookKeys.length) total += transferFromSingleSheet_(ss, SHEET_EBOOK_WISHLIST, purchasedSheet, ebookKeys);
    let rev = getSheetRevision_();
    if (total > 0) {
      sortPurchasedSheet_();
      rev = bumpSheetRevision_();
      appendSyncLog_("mobile", "", "transfer", SHEET_PURCHASED, "", "購物籃批次 " + total + " 本", { count: total }, rev);
    }
    return { ok: true, transferred: total, revision: rev };
  } finally {
    if (docLock) try { docLock.releaseLock(); } catch (_) {}
  }
}


// ==================== v5.0.5：手機端創作人關聯與簽名收藏（1B PIN 即時驗證，私密絕不落盤） ====================

function _hashMobilePin_(pin) {
  const raw = "BookTracker_Mobile_PIN_v1::" + String(pin || "").trim();
  const digest = Utilities.computeDigest(Utilities.DigestAlgorithm.SHA_256, raw, Utilities.Charset.UTF_8);
  return digest.map(function (b) {
    const v = (b < 0) ? b + 256 : b;
    return (v < 16 ? "0" : "") + v.toString(16);
  }).join("");
}

function _readPersonsSheet_(ss) {
  const out = [];
  try {
    const sh = ss.getSheetByName(SHEET_PERSONS);
    if (!sh || sh.getLastRow() <= 1) return out;
    const rows = rowsToObjectsDynamic_(sh);
    for (let i = 0; i < rows.length; i++) {
      const r = rows[i];
      const name = String(r["display_name"] || r["名稱"] || "").trim();
      if (!name) continue;
      let roles = [];
      let aliases = [];
      let links = {};
      let supportPlats = [];
      try { roles = JSON.parse(String(r["roles_json"] || "[]")); } catch (_) { roles = []; }
      try { aliases = JSON.parse(String(r["aliases_json"] || "[]")); } catch (_) { aliases = []; }
      try { links = JSON.parse(String(r["links_json"] || "{}")); } catch (_) { links = {}; }
      try { supportPlats = JSON.parse(String(r["support_platforms_json"] || "[]")); } catch (_) { supportPlats = []; }
      const favRaw = String(r["is_favorite"] || "").trim().toLowerCase();
      const supRaw = String(r["is_supporting"] || "").trim().toLowerCase();
      out.push({
        person_id: String(r["person_id"] || "").trim(),
        display_name: name,
        roles: Array.isArray(roles) ? roles : [],
        aliases: Array.isArray(aliases) ? aliases : [],
        links: (links && typeof links === "object" && !Array.isArray(links)) ? links : {},
        affiliation: String(r["affiliation"] || "").trim(),
        note: String(r["note"] || "").trim(),
        is_favorite: favRaw === "1" || favRaw === "true" || favRaw === "是",
        favorite_group: String(r["favorite_group"] || "").trim(),
        is_supporting: supRaw === "1" || supRaw === "true" || supRaw === "是",
        support_platforms: Array.isArray(supportPlats) ? supportPlats : [],
        avatar_media: String(r["avatar_media"] || "").trim(),
        banner_media: String(r["banner_media"] || "").trim(),
        updated_at: String(r["updated_at"] || "").trim()
      });
    }
  } catch (_) {}
  return out;
}

function _readSignaturesSheet_(ss, sheetName, vis) {
  const out = [];
  try {
    const sh = ss.getSheetByName(sheetName);
    if (!sh || sh.getLastRow() <= 1) return out;
    const rows = rowsToObjectsDynamic_(sh);
    for (let i = 0; i < rows.length; i++) {
      const r = rows[i];
      const title = String(r["簽名物品"] || r["item_title"] || "").trim();
      const signer = String(r["簽名者"] || r["signer"] || "").trim();
      if (!title && !signer) continue;
      out.push({
        sig_id: String(r["簽名ID"] || r["sig_id"] || "").trim(),
        item_title: title,
        item_type: String(r["物品類型"] || r["item_type"] || "").trim(),
        signer: signer,
        signer_role: String(r["身分"] || r["signer_role"] || "").trim(),
        sig_type: String(r["簽名形式"] || r["sig_type"] || "").trim(),
        dedication: String(r["上款"] || r["dedication"] || "").trim(),
        channel: String(r["取得管道"] || r["channel"] || "").trim(),
        event_name: String(r["活動名稱"] || r["event_name"] || "").trim(),
        acquire_date: normalizeDateJs_(r["取得日期"] || r["acquire_date"] || ""),
        storage_loc: String(r["保存位置"] || r["storage_loc"] || "").trim(),
        condition: String(r["品況"] || r["condition"] || "").trim(),
        linked_book_id: String(r["關聯書籍ID"] || r["linked_book_id"] || "").trim(),
        note: String(r["備註"] || r["note"] || "").trim(),
        visibility: vis || "public"
      });
    }
  } catch (_) {}
  return out;
}

/**
 * v5.0.5：設定或變更手機端私密簽名查詢 PIN 碼（僅儲存 SHA-256 雜湊於 DocumentProperties）
 */
function mobileSetPrivatePin(newPin, currentPin) {
  const np = String(newPin || "").trim();
  if (np.length < 4 || np.length > 8) {
    return { ok: false, error: "PIN 碼長度須為 4～8 位" };
  }
  const props = PropertiesService.getDocumentProperties();
  const existing = String(props.getProperty(PROP_MOBILE_PRIV_PIN_HASH) || "").trim();
  if (existing) {
    const cp = String(currentPin || "").trim();
    if (!cp || _hashMobilePin_(cp) !== existing) {
      return { ok: false, error: "目前 PIN 碼驗證失敗，無法變更" };
    }
  }
  props.setProperty(PROP_MOBILE_PRIV_PIN_HASH, _hashMobilePin_(np));
  return { ok: true, has_private_pin: true };
}

/**
 * v5.0.5：驗證 PIN 碼後即時讀取 _簽名收藏_私密 分頁（手機端僅存於 RAM，絕不落盤 localStorage）
 */
function mobileFetchPrivateSignatures(pin) {
  const props = PropertiesService.getDocumentProperties();
  const existing = String(props.getProperty(PROP_MOBILE_PRIV_PIN_HASH) || "").trim();
  if (!existing) {
    return { ok: false, needs_setup: true, error: "尚未設定私密查詢 PIN 碼" };
  }
  const p = String(pin || "").trim();
  if (!p || _hashMobilePin_(p) !== existing) {
    return { ok: false, error: "PIN 碼不正確，請重新輸入" };
  }
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  const items = _readSignaturesSheet_(ss, SHEET_SIGNATURES_PRIVATE, "private");
  return { ok: true, items: items, count: items.length };
}


function buildMobileScannerHtml_() {
  // === MOBILE_HTML_START ===
  return [
    "<!DOCTYPE html>\n",
    "<html lang=\"zh-Hant\" data-style=\"eslite\">\n",
    "<head>\n",
    "  <meta charset=\"UTF-8\" />\n",
    "  <meta name=\"viewport\" content=\"width=device-width,initial-scale=1,maximum-scale=1,viewport-fit=cover\" />\n",
    "  <title>📚 BookTracker 追書小幫手</title>\n",
    "  <script>(function(){try{const s=localStorage.getItem('bt_mobile_style')||'eslite';document.documentElement.setAttribute('data-style',s);if(localStorage.getItem('bt_mobile_theme')==='light')document.documentElement.setAttribute('data-theme','light');}catch(_){}})();</script>\n",
    "  <script src=\"https://cdn.jsdelivr.net/npm/zxing-wasm@2.2.4/dist/iife/reader/index.js\"></script>\n",
    "  <style>/* BookTracker Mobile App v5.0.24 — 11 套旗艦視覺風格 × 深淺雙色高對比 × 主題適配海報圖卡牆 × HCI 單手元件系統 */\n",
    "/* === THEMES_START === */\n",
    "html[data-style='eslite']{--m-bg:#11100f;--m-card:#1a1816;--m-inset:#151311;--m-bd:rgba(217,164,65,.22);--m-bd2:rgba(217,164,65,.4);--m-txt:#f5f2eb;--m-txt2:#d6cfc3;--m-muted:#a39b8f;--m-link:#e8c06a;--m-pri:#d9a441;--m-pfg:#1a1408;--m-psoft:rgba(217,164,65,.18);--m-bnav:rgba(17,16,15,.92)}\n",
    "html[data-style='eslite'][data-theme='light']{--m-bg:#f6f3ec;--m-card:#ffffff;--m-inset:#efeae0;--m-bd:#e5ddd0;--m-bd2:#d5c9b6;--m-txt:#1c1917;--m-txt2:#44403c;--m-muted:#6e655a;--m-link:#9a5b13;--m-pri:#935f1a;--m-pfg:#ffffff;--m-psoft:rgba(147,95,26,.13);--m-bnav:rgba(255,255,255,.95)}\n",
    "html[data-style='linear']{--m-bg:#09090b;--m-card:#111114;--m-inset:#0e0e11;--m-bd:#222633;--m-bd2:#30374b;--m-txt:#fafafa;--m-txt2:#d4d4d8;--m-muted:#a1a1aa;--m-link:#818cf8;--m-pri:#5b5fe8;--m-pfg:#ffffff;--m-psoft:rgba(94,106,210,.2);--m-bnav:rgba(10,11,14,.92)}\n",
    "html[data-style='linear'][data-theme='light']{--m-bg:#f8f8fa;--m-card:#ffffff;--m-inset:#f4f4f7;--m-bd:#e2e6ef;--m-bd2:#cbd2e1;--m-txt:#09090b;--m-txt2:#3f3f46;--m-muted:#71717a;--m-link:#4f46e5;--m-pri:#4f46e5;--m-pfg:#ffffff;--m-psoft:rgba(79,70,229,.12);--m-bnav:rgba(255,255,255,.95)}\n",
    "html[data-style='bookwalker']{--m-bg:#0b1322;--m-card:#131f36;--m-inset:#0e182b;--m-bd:#1e2c44;--m-bd2:#2c3f60;--m-txt:#f8fafc;--m-txt2:#cbd5e1;--m-muted:#94a3b8;--m-link:#38bdf8;--m-pri:#0ea5e9;--m-pfg:#041a29;--m-psoft:rgba(14,165,233,.2);--m-bnav:rgba(11,17,28,.92)}\n",
    "html[data-style='bookwalker'][data-theme='light']{--m-bg:#f2f5fa;--m-card:#ffffff;--m-inset:#eff4fa;--m-bd:#d5e4f0;--m-bd2:#b8d1e6;--m-txt:#0f172a;--m-txt2:#334155;--m-muted:#5a6b82;--m-link:#0068d9;--m-pri:#0068d9;--m-pfg:#ffffff;--m-psoft:rgba(0,104,217,.12);--m-bnav:rgba(255,255,255,.95)}\n",
    "html[data-style='gallery']{--m-bg:#0e0f19;--m-card:#171828;--m-inset:#121322;--m-bd:rgba(244,114,182,.22);--m-bd2:rgba(244,114,182,.4);--m-txt:#f8f7fc;--m-txt2:#d8d6e8;--m-muted:#9e9cb6;--m-link:#f4a3c1;--m-pri:#e879a0;--m-pfg:#230a15;--m-psoft:rgba(244,114,182,.2);--m-bnav:rgba(18,15,23,.92)}\n",
    "html[data-style='gallery'][data-theme='light']{--m-bg:#f9f6fa;--m-card:#ffffff;--m-inset:#f4eff7;--m-bd:#f0dce7;--m-bd2:#e4bfd3;--m-txt:#1f1d2b;--m-txt2:#47435e;--m-muted:#6e6a85;--m-link:#3d4e81;--m-pri:#c0396b;--m-pfg:#ffffff;--m-psoft:rgba(219,39,119,.12);--m-bnav:rgba(255,255,255,.95)}\n",
    "html[data-style='soft_mist']{--m-bg:#0f1520;--m-card:#172030;--m-inset:#121a28;--m-bd:rgba(148,179,219,.22);--m-bd2:rgba(148,179,219,.4);--m-txt:#eef3fa;--m-txt2:#c7d6ea;--m-muted:#8ea3c0;--m-link:#93c5fd;--m-pri:#7aa2d8;--m-pfg:#0b1524;--m-psoft:rgba(122,162,216,.2);--m-bnav:rgba(15,21,32,.92)}\n",
    "html[data-style='soft_mist'][data-theme='light']{--m-bg:#f2f4f7;--m-card:#ffffff;--m-inset:#edf1f6;--m-bd:#d9e1ec;--m-bd2:#bcc9dc;--m-txt:#1e293b;--m-txt2:#3b4a62;--m-muted:#5f7089;--m-link:#2e4e7e;--m-pri:#3b5b8c;--m-pfg:#ffffff;--m-psoft:rgba(59,91,140,.12);--m-bnav:rgba(255,255,255,.95)}\n",
    "html[data-style='warm_paper']{--m-bg:#171412;--m-card:#221e1b;--m-inset:#1b1815;--m-bd:rgba(224,178,145,.22);--m-bd2:rgba(224,178,145,.4);--m-txt:#f2ece4;--m-txt2:#d8cec2;--m-muted:#a6998c;--m-link:#f0a382;--m-pri:#e08660;--m-pfg:#1f0f08;--m-psoft:rgba(224,134,96,.2);--m-bnav:rgba(23,20,18,.92)}\n",
    "html[data-style='warm_paper'][data-theme='light']{--m-bg:#f7f4ee;--m-card:#ffffff;--m-inset:#f1ece2;--m-bd:#e4ddd0;--m-bd2:#cfc4b2;--m-txt:#26231f;--m-txt2:#4b453e;--m-muted:#6e685f;--m-link:#a34e2e;--m-pri:#a85030;--m-pfg:#ffffff;--m-psoft:rgba(168,80,48,.12);--m-bnav:rgba(255,253,249,.95)}\n",
    "html[data-style='kyoto_moss']{--m-bg:#0e1512;--m-card:#16211c;--m-inset:#121b17;--m-bd:rgba(134,212,173,.22);--m-bd2:rgba(134,212,173,.4);--m-txt:#edf5f0;--m-txt2:#c7dcd1;--m-muted:#8fa99c;--m-link:#74c69d;--m-pri:#52b788;--m-pfg:#071a11;--m-psoft:rgba(82,183,136,.2);--m-bnav:rgba(14,21,18,.92)}\n",
    "html[data-style='kyoto_moss'][data-theme='light']{--m-bg:#fafafa;--m-card:#ffffff;--m-inset:#f3f6f4;--m-bd:#e2e8e5;--m-bd2:#c5d3cc;--m-txt:#171717;--m-txt2:#3a4440;--m-muted:#5f6b66;--m-link:#265145;--m-pri:#2f5d50;--m-pfg:#ffffff;--m-psoft:rgba(47,93,80,.12);--m-bnav:rgba(255,255,255,.95)}\n",
    "html[data-style='midnight_study']{--m-bg:#14161a;--m-card:#1e2128;--m-inset:#181b21;--m-bd:rgba(217,160,91,.22);--m-bd2:rgba(217,160,91,.4);--m-txt:#eceae5;--m-txt2:#c9cdd6;--m-muted:#969ba5;--m-link:#e5b87b;--m-pri:#d9a05b;--m-pfg:#1c1307;--m-psoft:rgba(217,160,91,.18);--m-bnav:rgba(20,22,26,.92)}\n",
    "html[data-style='midnight_study'][data-theme='light']{--m-bg:#f3f1ec;--m-card:#ffffff;--m-inset:#efece5;--m-bd:#dfd9cd;--m-bd2:#c8bfb0;--m-txt:#1f2229;--m-txt2:#444954;--m-muted:#666c78;--m-link:#8a5311;--m-pri:#9a631a;--m-pfg:#ffffff;--m-psoft:rgba(154,99,26,.12);--m-bnav:rgba(255,255,255,.95)}\n",
    "html[data-style='vintage_library']{--m-bg:#16110e;--m-card:#221a15;--m-inset:#1b1410;--m-bd:rgba(201,154,69,.26);--m-bd2:rgba(201,154,69,.44);--m-txt:#f4ebdc;--m-txt2:#d9cbb5;--m-muted:#a99880;--m-link:#e4bd70;--m-pri:#c99a45;--m-pfg:#1a1107;--m-psoft:rgba(201,154,69,.2);--m-bnav:rgba(22,17,14,.94)}\n",
    "html[data-style='vintage_library'][data-theme='light']{--m-bg:#f3ecdf;--m-card:#fffdf8;--m-inset:#efe6d6;--m-bd:#ddd0ba;--m-bd2:#c3b091;--m-txt:#271e17;--m-txt2:#4d3d30;--m-muted:#6f5c4c;--m-link:#7a2e2e;--m-pri:#7a2e2e;--m-pfg:#ffffff;--m-psoft:rgba(122,46,46,.12);--m-bnav:rgba(255,253,248,.95)}\n",
    "html[data-style='sakura_washi']{--m-bg:#171118;--m-card:#231924;--m-inset:#1c141e;--m-bd:rgba(244,143,177,.24);--m-bd2:rgba(244,143,177,.42);--m-txt:#fdf4f7;--m-txt2:#e4cfd9;--m-muted:#b096a4;--m-link:#f9a8d4;--m-pri:#f48fb1;--m-pfg:#260b17;--m-psoft:rgba(244,143,177,.2);--m-bnav:rgba(23,17,24,.94)}\n",
    "html[data-style='sakura_washi'][data-theme='light']{--m-bg:#fdf7f9;--m-card:#ffffff;--m-inset:#faf0f4;--m-bd:#eedce3;--m-bd2:#dfc0cd;--m-txt:#2b1b22;--m-txt2:#543b46;--m-muted:#775c68;--m-link:#a32a5c;--m-pri:#b8336a;--m-pfg:#ffffff;--m-psoft:rgba(184,51,106,.12);--m-bnav:rgba(255,255,255,.95)}\n",
    "html[data-style='cyber_neon']{--m-bg:#080a14;--m-card:#101426;--m-inset:#0b0e1d;--m-bd:rgba(0,229,255,.26);--m-bd2:rgba(0,229,255,.48);--m-txt:#eef8ff;--m-txt2:#c2d8ee;--m-muted:#82a1c2;--m-link:#38e4fa;--m-pri:#00d4ee;--m-pfg:#04131e;--m-psoft:rgba(0,212,238,.2);--m-bnav:rgba(8,10,20,.94)}\n",
    "html[data-style='cyber_neon'][data-theme='light']{--m-bg:#f0f5fa;--m-card:#ffffff;--m-inset:#eaf2fa;--m-bd:#cbe0f2;--m-bd2:#9ac2e4;--m-txt:#0b192c;--m-txt2:#253d5b;--m-muted:#4d6785;--m-link:#006ca8;--m-pri:#0077b6;--m-pfg:#ffffff;--m-psoft:rgba(0,119,182,.12);--m-bnav:rgba(255,255,255,.95)}\n",
    "/* === THEMES_END === */\n",
    "\n",
    "*{box-sizing:border-box;-webkit-tap-highlight-color:transparent}\n",
    "body{margin:0;padding:0 12px calc(86px + env(safe-area-inset-bottom,0px)) 12px;font-family:-apple-system,BlinkMacSystemFont,\"Segoe UI\",\"Microsoft JhengHei\",sans-serif;background:var(--m-bg);color:var(--m-txt);max-width:560px;margin-left:auto;margin-right:auto;transition:background .2s,color .2s}\n",
    "\n",
    "/* 極簡單行頂部列 */\n",
    ".m-topbar{position:sticky;top:0;z-index:25;display:flex;align-items:center;justify-content:space-between;gap:8px;padding:10px 0 8px 0;background:var(--m-bnav);backdrop-filter:blur(12px);-webkit-backdrop-filter:blur(12px);border-bottom:1px solid var(--m-bd);margin:0 -12px 10px -12px;padding-left:12px;padding-right:12px}\n",
    ".m-brand{display:flex;align-items:center;gap:6px;min-width:0}\n",
    ".m-brand-t{font-size:1rem;font-weight:800;letter-spacing:-.01em;white-space:nowrap}\n",
    ".m-sync-dot{width:8px;height:8px;border-radius:99px;background:#22c55e;flex-shrink:0;box-shadow:0 0 0 3px rgba(34,197,94,.2)}\n",
    ".m-sync-dot.busy{background:#f59e0b;animation:mpulse 1s infinite}\n",
    ".m-sync-dot.off{background:#94a3b8}\n",
    "@keyframes mpulse{0%,100%{opacity:1}50%{opacity:.35}}\n",
    ".m-top-acts{display:flex;align-items:center;gap:6px;flex-shrink:0}\n",
    ".m-icon-btn{border:1px solid var(--m-bd2);background:var(--m-card);color:var(--m-txt);border-radius:99px;padding:5px 10px;font-size:.74rem;font-weight:700;cursor:pointer;display:inline-flex;align-items:center;gap:4px}\n",
    ".m-icon-btn.priv-on{background:rgba(245,158,11,.18);border-color:#f59e0b;color:#f59e0b}\n",
    "\n",
    "/* 基礎卡片與表單 */\n",
    ".card{background:var(--m-card);border:1px solid var(--m-bd);border-radius:14px;padding:12px;margin-bottom:10px}\n",
    "input,select,textarea{width:100%;padding:10px 11px;border-radius:10px;border:1px solid var(--m-bd2);background:var(--m-inset);color:var(--m-txt);font-size:.94rem;margin-bottom:8px;font-family:inherit}\n",
    "input:focus,select:focus{outline:none;border-color:var(--m-pri)}\n",
    ".row{display:flex;gap:7px;align-items:center}.col{flex:1;min-width:0}\n",
    ".btn{padding:10px 12px;border-radius:10px;border:none;font-size:.88rem;font-weight:700;cursor:pointer;display:inline-flex;align-items:center;justify-content:center;gap:5px;transition:opacity .15s,transform .08s}\n",
    ".btn:active{transform:scale(.98)}.btn:disabled{opacity:.5;cursor:not-allowed}\n",
    ".btn-sm{padding:6px 10px;font-size:.76rem;border-radius:8px}\n",
    ".btn-pri{background:var(--m-pri);color:var(--m-pfg)}\n",
    ".btn-blue{background:#2563eb;color:#fff}.btn-green{background:#16a34a;color:#fff}\n",
    ".btn-amber{background:#d97706;color:#fff}.btn-purple{background:#7c3aed;color:#fff}\n",
    ".btn-teal{background:#0d9488;color:#fff}.btn-red{background:#dc2626;color:#fff}\n",
    ".btn-gray{background:var(--m-inset);color:var(--m-txt);border:1px solid var(--m-bd2)}\n",
    "\n",
    "/* 狀態結果卡 */\n",
    ".res-box{border-radius:14px;padding:12px;margin-bottom:10px;border:1px solid var(--m-bd)}\n",
    ".res-red{background:rgba(220,38,38,.12);border-color:rgba(248,113,113,.5)}\n",
    ".res-amber{background:rgba(217,119,6,.12);border-color:rgba(251,191,36,.5)}\n",
    ".res-green{background:rgba(22,163,74,.12);border-color:rgba(74,222,128,.5)}\n",
    ".res-blue{background:var(--m-psoft);border-color:var(--m-pri)}\n",
    ".item{padding:9px 10px;border-radius:10px;background:var(--m-inset);border:1px solid var(--m-bd);margin-top:8px}\n",
    ".meta{font-size:.78rem;color:var(--m-muted);margin-top:3px;line-height:1.45}\n",
    ".flbl{font-size:.74rem;color:var(--m-muted);margin-bottom:3px;display:block;font-weight:700}\n",
    ".stack{display:flex;flex-direction:column;gap:7px;margin-top:8px}\n",
    "\n",
    "/* 膠囊與徽章 */\n",
    ".seg-bar{display:flex;gap:5px;padding:4px;border-radius:12px;background:var(--m-inset);border:1px solid var(--m-bd);margin-bottom:9px}\n",
    ".seg-btn{flex:1;min-height:38px;padding:7px 8px;border:none;border-radius:9px;background:transparent;color:var(--m-muted);font-size:.79rem;font-weight:800;cursor:pointer}\n",
    ".seg-btn.on{background:var(--m-pri);color:var(--m-pfg);box-shadow:0 2px 8px rgba(0,0,0,.18)}\n",
    ".chips{display:flex;flex-wrap:wrap;gap:6px;margin:-1px 0 8px 0}\n",
    ".chips.chips-scroll{flex-wrap:nowrap;overflow-x:auto;-webkit-overflow-scrolling:touch;scrollbar-width:none;padding-bottom:2px}\n",
    ".chips.chips-scroll::-webkit-scrollbar{display:none}\n",
    ".chip{white-space:nowrap;flex-shrink:0;min-height:32px;padding:5px 11px;border-radius:99px;border:1px solid var(--m-bd2);background:var(--m-inset);color:var(--m-txt2);font-size:.74rem;font-weight:700;cursor:pointer}\n",
    ".chip.on{background:var(--m-pri);color:var(--m-pfg);border-color:var(--m-pri)}\n",
    ".m-cta-big{width:100%;min-height:48px;border-radius:14px;font-size:.94rem;font-weight:800;box-shadow:0 4px 14px rgba(0,0,0,.18)}\n",
    ".m-sheet-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px;margin-bottom:12px}\n",
    ".m-sheet-btn{min-height:44px;padding:9px 10px;border-radius:11px;border:1px solid var(--m-bd2);background:var(--m-inset);color:var(--m-txt);font-size:.8rem;font-weight:700;cursor:pointer;display:flex;align-items:center;justify-content:center;gap:5px}\n",
    ".m-sheet-btn.on{background:var(--m-pri);color:var(--m-pfg);border-color:var(--m-pri)}\n",
    ".m-theme-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px;margin-bottom:12px}\n",
    ".m-theme-card{min-height:54px;padding:8px 10px;border-radius:11px;border:1.5px solid var(--m-bd2);background:var(--m-inset);color:var(--m-txt);text-align:left;cursor:pointer;display:flex;flex-direction:column;justify-content:space-between;gap:5px}\n",
    ".m-theme-card.on{background:var(--m-pri);color:var(--m-pfg);border-color:var(--m-pri)}\n",
    ".m-swatches{display:flex;gap:5px;align-items:center}\n",
    ".m-swatch{width:15px;height:15px;border-radius:99px;border:1.5px solid rgba(255,255,255,.55);display:inline-block}\n",
    ".m-wl-thumb{width:42px;height:60px;border-radius:7px;background:var(--m-inset);border:1px solid var(--m-bd);flex-shrink:0;overflow:hidden;position:relative;display:flex;align-items:center;justify-content:center;font-size:.66rem;color:var(--m-muted)}\n",
    ".m-wl-thumb img{position:absolute;inset:0;width:100%;height:100%;object-fit:cover;opacity:0;transition:opacity .18s}\n",
    ".m-wl-thumb img.loaded{opacity:1}\n",
    ".m-wl-thumb.blur img{filter:blur(10px) brightness(.72);transform:scale(1.1)}\n",
    ".m-chk-hit{width:40px;min-height:44px;display:flex;align-items:center;justify-content:center;flex-shrink:0;cursor:pointer}\n",
    ".m-chk-hit input[type=checkbox]{width:22px;height:22px;margin:0;accent-color:var(--m-pri)}\n",
    ".bdg{display:inline-flex;align-items:center;gap:3px;padding:2px 7px;border-radius:99px;font-size:.69rem;font-weight:800;margin-right:4px}\n",
    ".bdg-g{background:rgba(22,163,74,.18);color:#22c55e;border:1px solid rgba(34,197,94,.35)}\n",
    ".bdg-b{background:rgba(37,99,235,.18);color:#60a5fa;border:1px solid rgba(96,165,250,.35)}\n",
    ".bdg-a{background:rgba(217,119,6,.2);color:#fbbf24;border:1px solid rgba(251,191,36,.4)}\n",
    ".bdg-p{background:rgba(168,85,247,.18);color:#c084fc;border:1px solid rgba(192,132,252,.4)}\n",
    ".bdg-r{background:rgba(220,38,38,.18);color:#f87171;border:1px solid rgba(248,113,113,.4)}\n",
    ".bdg-gray{background:var(--m-inset);color:var(--m-muted);border:1px solid var(--m-bd2)}\n",
    "html[data-theme='light'] .bdg-g{color:#15803d}\n",
    "html[data-theme='light'] .bdg-b{color:#1d4ed8}\n",
    "html[data-theme='light'] .bdg-a{color:#b45309}\n",
    "html[data-theme='light'] .bdg-p{color:#7e22ce}\n",
    "html[data-theme='light'] .bdg-r{color:#b91c1c}\n",
    ".creator-pill{display:inline-flex;align-items:center;gap:2px;padding:2px 7px;border-radius:99px;border:1px solid var(--m-bd2);background:var(--m-psoft);color:var(--m-link);font-size:.73rem;font-weight:700;cursor:pointer;margin:1px 3px 1px 0}\n",
    ".tag{display:inline-flex;align-items:center;gap:3px;padding:2px 7px;border-radius:99px;font-size:.69rem;font-weight:700;background:var(--m-inset);color:var(--m-txt2);border:1px solid var(--m-bd2);vertical-align:middle}\n",
    ".tag.badge-ok{background:rgba(22,163,74,.18);color:#22c55e;border-color:rgba(34,197,94,.35)}\n",
    ".tag.badge-info{background:rgba(37,99,235,.18);color:#60a5fa;border-color:rgba(96,165,250,.35)}\n",
    ".tag.badge-warn{background:rgba(217,119,6,.2);color:#fbbf24;border-color:rgba(251,191,36,.4)}\n",
    "html[data-theme='light'] .tag.badge-ok{color:#15803d}\n",
    "html[data-theme='light'] .tag.badge-info{color:#1d4ed8}\n",
    "html[data-theme='light'] .tag.badge-warn{color:#b45309}\n",
    "\n",
    "/* 書架格線（minmax(0,1fr) 嚴格鎖死三欄絕不溢出螢幕） */\n",
    ".shelf-grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px;width:100%}\n",
    ".shelf-card,.shelf-tile{background:var(--m-card);border:1px solid var(--m-bd);border-radius:11px;overflow:hidden;cursor:pointer;display:flex;flex-direction:column;min-width:0}\n",
    ".shelf-cov{position:relative;width:100%;aspect-ratio:2/3;background:var(--m-inset);display:flex;align-items:center;justify-content:center;overflow:hidden;flex-shrink:0}\n",
    ".shelf-cov img{position:absolute;inset:0;width:100%;height:100%;max-width:100%;object-fit:cover;display:block;opacity:0;transition:opacity .18s ease}\n",
    ".shelf-cov img.loaded{opacity:1}\n",
    ".shelf-cov.blur img{filter:blur(14px) brightness(.7);transform:scale(1.1)}\n",
    ".shelf-cov .no-cov,.shelf-cov-ph{padding:8px 6px;font-size:.68rem;color:var(--m-muted);text-align:center;line-height:1.35;word-break:break-word;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:4px;width:100%;height:100%}\n",
    ".shelf-cov .no-cov .ph-ico{font-size:1.35rem;opacity:.85}\n",
    ".shelf-cov .no-cov .ph-t{display:-webkit-box;-webkit-line-clamp:3;-webkit-box-orient:vertical;overflow:hidden}\n",
    ".shelf-cnt{position:absolute;top:5px;right:5px;z-index:2;background:rgba(15,23,42,.82);color:#fff;font-size:.64rem;font-weight:800;padding:2px 6px;border-radius:99px;pointer-events:none}\n",
    ".shelf-bdg-br{position:absolute;bottom:4px;right:4px;z-index:2;display:flex;gap:3px;pointer-events:none}\n",
    ".shelf-bdg-br span{background:rgba(15,23,42,.86);color:#fde68a;font-size:.62rem;font-weight:800;padding:1px 5px;border-radius:6px}\n",
    ".shelf-info,.shelf-meta{padding:6px 7px;flex:1;display:flex;flex-direction:column;justify-content:space-between;min-width:0}\n",
    ".shelf-t,.shelf-title{font-size:.74rem;font-weight:700;line-height:1.28;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;word-break:break-word}\n",
    ".shelf-sub{font-size:.65rem;color:var(--m-muted);margin-top:3px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}\n",
    "\n",
    "/* 簽名畫廊卡與統計方塊 */\n",
    ".stat-grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:7px;margin-bottom:10px}\n",
    ".stat-tile{background:var(--m-inset);border:1px solid var(--m-bd);border-radius:11px;padding:9px 8px;text-align:center;min-width:0}\n",
    ".stat-tile .n,.stat-tile .stat-val{font-size:1.15rem;font-weight:900;color:var(--m-pri)}\n",
    ".stat-tile .l,.stat-tile .stat-lbl{font-size:.68rem;color:var(--m-muted);margin-top:2px}\n",
    ".sig-card{display:flex;flex-direction:column;padding:10px 12px;border-radius:12px;background:var(--m-card);border:1px solid var(--m-bd);margin-bottom:8px}\n",
    ".sig-card.priv,.sig-card.is-priv{border-color:rgba(245,158,11,.55);background:linear-gradient(135deg,var(--m-card),rgba(245,158,11,.08))}\n",
    ".sig-thumb{width:54px;height:72px;border-radius:9px;background:var(--m-inset);border:1px solid var(--m-bd);display:flex;align-items:center;justify-content:center;font-size:1.5rem;flex-shrink:0;overflow:hidden}\n",
    ".sig-thumb img{width:100%;height:100%;object-fit:cover;display:block}\n",
    ".sig-body{flex:1;min-width:0}\n",
    "\n",
    "/* 待購與比對卡片 */\n",
    ".wl-card{display:flex;gap:9px;padding:10px;border-radius:12px;background:var(--m-card);border:1px solid var(--m-bd);margin-bottom:8px;align-items:flex-start}\n",
    ".wl-card input[type=checkbox]{width:20px;height:20px;margin:2px 0 0 0;flex-shrink:0;accent-color:var(--m-pri)}\n",
    ".cmp-card{padding:9px;border-radius:10px;background:var(--m-inset);border:1px solid var(--m-bd);margin-top:7px}\n",
    ".cmp-card.on{border-color:var(--m-pri);background:var(--m-psoft)}\n",
    ".cover-img{width:76px;height:106px;object-fit:cover;border-radius:8px;border:1px solid var(--m-bd);display:block}\n",
    "\n",
    "/* 購物籃浮動列 */\n",
    ".basket-bar{position:fixed;left:12px;right:12px;bottom:calc(68px + env(safe-area-inset-bottom,0px));max-width:536px;margin:0 auto;z-index:28;background:var(--m-pri);color:var(--m-pfg);border-radius:14px;padding:9px 12px;display:none;align-items:center;justify-content:space-between;gap:8px;box-shadow:0 8px 24px rgba(0,0,0,.35)}\n",
    ".basket-bar.show{display:flex}\n",
    "\n",
    "/* 毛玻璃底部 5 格導覽列 */\n",
    ".bnav{position:fixed;left:0;right:0;bottom:0;z-index:30;background:var(--m-bnav);backdrop-filter:blur(16px);-webkit-backdrop-filter:blur(16px);border-top:1px solid var(--m-bd);display:flex;justify-content:space-around;padding:6px 6px calc(6px + env(safe-area-inset-bottom,0px)) 6px;max-width:560px;margin:0 auto}\n",
    ".bnav-btn{flex:1;min-width:0;border:none;background:transparent;color:var(--m-muted);padding:4px 2px;border-radius:10px;cursor:pointer;display:flex;flex-direction:column;align-items:center;gap:2px;font-size:.66rem;font-weight:800}\n",
    ".bnav-btn .ico{font-size:1.15rem;line-height:1}\n",
    ".bnav-btn.on{color:var(--m-pri);background:var(--m-psoft)}\n",
    "\n",
    "/* 底部滑出抽屜 (Bottom Sheet) */\n",
    ".sheet-mask{position:fixed;inset:0;z-index:60;background:rgba(0,0,0,.58);display:none;align-items:flex-end;justify-content:center}\n",
    ".sheet-mask.open{display:flex}\n",
    ".sheet-box{width:100%;max-width:560px;max-height:86vh;background:var(--m-card);border-top-left-radius:20px;border-top-right-radius:20px;border:1px solid var(--m-bd2);border-bottom:none;display:flex;flex-direction:column;overflow:hidden;animation:sheetUp .18s ease-out}\n",
    "@keyframes sheetUp{from{transform:translateY(40px);opacity:.6}to{transform:translateY(0);opacity:1}}\n",
    ".sheet-handle{width:40px;height:4px;border-radius:99px;background:var(--m-bd2);margin:8px auto 2px auto}\n",
    ".sheet-hd{display:flex;align-items:center;justify-content:space-between;padding:6px 14px 10px 14px;border-bottom:1px solid var(--m-bd)}\n",
    ".sheet-hd h3{margin:0;font-size:.98rem;font-weight:800}\n",
    ".sheet-body{padding:12px 14px calc(18px + env(safe-area-inset-bottom,0px)) 14px;overflow-y:auto;-webkit-overflow-scrolling:touch}\n",
    "\n",
    "/* 輕量 Toast */\n",
    ".m-toast{position:fixed;left:50%;bottom:calc(82px + env(safe-area-inset-bottom,0px));transform:translateX(-50%) translateY(16px);z-index:90;background:rgba(15,23,42,.94);color:#f8fafc;padding:9px 15px;border-radius:99px;font-size:.8rem;font-weight:700;max-width:90vw;text-align:center;opacity:0;pointer-events:none;transition:opacity .2s,transform .2s;box-shadow:0 8px 20px rgba(0,0,0,.35)}\n",
    ".m-toast.show{opacity:1;transform:translateX(-50%) translateY(0)}\n",
    ".m-toast.err{background:#dc2626}\n",
    "\n",
    "/* 4 大商業風格單引號相容別名與書架徽章樣式 */\n",
    "html[data-style='eslite']{--m-accent:var(--m-pri);--m-border:var(--m-bd);}\n",
    "html[data-style='linear']{--m-accent:var(--m-pri);--m-border:var(--m-bd);}\n",
    "html[data-style='bookwalker']{--m-accent:var(--m-pri);--m-border:var(--m-bd);}\n",
    "html[data-style='gallery']{--m-accent:var(--m-pri);--m-border:var(--m-bd);}\n",
    ".bk-cov.has-cover .bk-cov-fb{display:none}\n",
    ".bk-cov::after{content:\"\";position:absolute;inset:0;pointer-events:none;border-radius:inherit;}\n",
    ".bdg-eb{background:rgba(14,165,233,.16);color:#0284c7;padding:2px 6px;border-radius:999px;font-size:.68rem;font-weight:700;}\n",
    ".bdg-ph{background:rgba(16,185,129,.16);color:#059669;padding:2px 6px;border-radius:999px;font-size:.68rem;font-weight:700;}\n",
    ".bk-signed-pill{background:rgba(217,119,6,.18);color:#d97706;padding:2px 6px;border-radius:999px;font-size:.68rem;font-weight:700;}\n",
    ".bk-gap-pill{background:rgba(239,68,68,.16);color:#dc2626;padding:2px 6px;border-radius:999px;font-size:.68rem;font-weight:700;}\n",
    ".bk-done-pill{background:rgba(34,197,94,.16);color:#16a34a;padding:2px 6px;border-radius:999px;font-size:.68rem;font-weight:700;}\n",
    ".mshelf-cabinet{border-left:3px solid var(--m-pri);padding-left:10px;}\n",
    "\n",
    "/* v5.1.0 書架視覺風格：實木層板書櫃、極簡純粹書封密度、Fit 完整封面、星等評價與書封日曆 */\n",
    ".shelf-grid.wood-mode{row-gap:18px;padding:10px 8px 16px 8px;border-radius:14px;background:linear-gradient(180deg,rgba(92,58,33,.24),rgba(54,33,18,.34));border:1px solid rgba(180,126,72,.35)}\n",
    "html[data-theme='light'] .shelf-grid.wood-mode{background:linear-gradient(180deg,#efe3d1,#e3cfa9);border-color:#c6a477}\n",
    ".shelf-grid.wood-mode .shelf-card{border:none;border-radius:8px;box-shadow:0 8px 14px -4px rgba(0,0,0,.45),0 6px 0 0 #8b5a2b,0 8px 0 0 #5c3a1a;overflow:visible}\n",
    ".shelf-grid.wood-mode .shelf-cov{border-radius:7px 7px 0 0}\n",
    ".shelf-grid.wood-mode .shelf-info{border-radius:0 0 7px 7px;background:var(--m-card)}\n",
    ".shelf-grid.fit-mode .shelf-cov img{object-fit:contain;background:var(--m-inset)}\n",
    ".shelf-grid.minimal-mode .shelf-sub{display:none}\n",
    ".shelf-grid.minimal-mode .shelf-info{padding:5px 6px}\n",
    ".shelf-rating-tl{position:absolute;top:5px;left:5px;z-index:2;background:rgba(15,23,42,.84);color:#fbbf24;font-size:.62rem;font-weight:800;padding:2px 5px;border-radius:99px;pointer-events:none}\n",
    ".mcal-grid{display:grid;grid-template-columns:repeat(7,minmax(0,1fr));gap:4px;margin-top:8px}\n",
    ".mcal-hd{text-align:center;font-size:.66rem;font-weight:800;color:var(--m-muted);padding:3px 0}\n",
    ".mcal-cell{min-height:58px;border-radius:8px;background:var(--m-inset);border:1px solid var(--m-bd);padding:3px;display:flex;flex-direction:column;align-items:center;gap:2px;overflow:hidden;transition:transform .08s}\n",
    ".mcal-cell.has-books{cursor:pointer;border-color:var(--m-bd2)}\n",
    ".mcal-cell.has-books:active{transform:scale(.95)}\n",
    ".mcal-cell.today{border-color:var(--m-pri);background:var(--m-psoft)}\n",
    ".mcal-day{font-size:.64rem;font-weight:800;color:var(--m-muted);align-self:flex-start}\n",
    ".mcal-thumb-wrap{position:relative;width:100%;aspect-ratio:2/3;border-radius:4px;overflow:hidden;background:var(--m-card);display:flex;align-items:center;justify-content:center;font-size:.62rem;color:var(--m-muted)}\n",
    ".mcal-thumb{position:absolute;inset:0;width:100%;height:100%;object-fit:cover;display:block;opacity:0;transition:opacity .18s}\n",
    ".mcal-thumb.loaded{opacity:1}\n",
    ".mcal-thumb-wrap.blur .mcal-thumb{filter:blur(8px) brightness(.72);transform:scale(1.1)}\n",
    ".mcal-cnt{font-size:.6rem;font-weight:800;color:var(--m-pri)}\n",
    "/* v5.0.16 創作者海報圖卡牆（全面跟隨 11 套主題×深淺雙色）＋12 平台彩標＋獨立贊助徽章 */\n",
    ".mposter{position:relative;overflow:hidden;border-radius:14px;border:1.5px solid var(--m-bd2);background:var(--m-card);min-height:94px;margin-bottom:9px;cursor:pointer;box-shadow:0 4px 12px rgba(0,0,0,.14)}\n",
    ".mposter.fav{border-color:color-mix(in srgb,#f59e0b 82%,var(--m-pri));box-shadow:0 0 0 1px rgba(245,158,11,.3),0 6px 16px rgba(245,158,11,.18)}\n",
    ".mposter-bg{position:absolute;inset:0;background-size:cover;background-position:center;transform:scale(1.05)}\n",
    ".mposter-bg.fallback{background:linear-gradient(135deg,color-mix(in srgb,var(--m-pri) 24%,var(--m-card)) 0%,var(--m-inset) 100%)}\n",
    ".mposter-scrim{position:absolute;inset:0;background:linear-gradient(95deg,color-mix(in srgb,var(--m-card) 94%,transparent) 0%,color-mix(in srgb,var(--m-card) 82%,transparent) 52%,color-mix(in srgb,var(--m-card) 42%,transparent) 100%)}\n",
    ".mposter.fav .mposter-scrim{background:linear-gradient(95deg,color-mix(in srgb,var(--m-card) 90%,#f59e0b 10%) 0%,color-mix(in srgb,var(--m-card) 78%,#f59e0b 10%) 52%,color-mix(in srgb,var(--m-card) 44%,#f59e0b 10%) 100%)}\n",
    "html[data-theme='light'] .mposter-scrim{background:linear-gradient(95deg,color-mix(in srgb,var(--m-card) 96%,transparent) 0%,color-mix(in srgb,var(--m-card) 88%,transparent) 54%,color-mix(in srgb,var(--m-card) 48%,transparent) 100%)}\n",
    "html[data-theme='light'] .mposter.fav .mposter-scrim{background:linear-gradient(95deg,color-mix(in srgb,var(--m-card) 92%,#f59e0b 8%) 0%,color-mix(in srgb,var(--m-card) 84%,#f59e0b 8%) 54%,color-mix(in srgb,var(--m-card) 50%,#f59e0b 8%) 100%)}\n",
    ".mposter-blur{filter:blur(14px) brightness(.76)!important}\n",
    "html[data-theme='light'] .mposter-blur{filter:blur(14px) opacity(.55)!important}\n",
    ".mposter-in{position:relative;z-index:2;display:flex;align-items:center;gap:11px;padding:11px}\n",
    ".mposter-av{width:56px;height:56px;border-radius:11px;overflow:hidden;flex-shrink:0;border:2px solid color-mix(in srgb,var(--m-card) 55%,var(--m-bd2));background:linear-gradient(135deg,var(--m-pri),var(--m-link,var(--m-pri)));display:flex;align-items:center;justify-content:center;color:var(--m-pfg);font-size:1.25rem;font-weight:800}\n",
    ".mposter-av img{width:100%;height:100%;object-fit:cover;display:block}\n",
    ".mposter-bd{min-width:0;flex:1;display:flex;flex-direction:column;gap:4px}\n",
    ".mposter-tags{display:flex;flex-wrap:wrap;align-items:center;gap:4px}\n",
    ".mposter-nm{font-size:.98rem;font-weight:800;color:var(--m-txt);line-height:1.25;text-shadow:0 1px 3px rgba(0,0,0,.35);word-break:break-word}\n",
    "html[data-theme='light'] .mposter-nm{text-shadow:none}\n",
    ".mposter-sub{font-size:.73rem;color:var(--m-txt2)}\n",
    ".mfav-pill{display:inline-flex;align-items:center;gap:2px;padding:1.5px 7px;border-radius:99px;font-size:.69rem;font-weight:800;background:linear-gradient(135deg,#f59e0b,#fbbf24);color:#1f1300;white-space:nowrap}\n",
    ".msup-pill{display:inline-flex;align-items:center;gap:3px;padding:1.5px 7px;border-radius:99px;font-size:.69rem;font-weight:800;color:#fff;border:1px solid rgba(255,255,255,.35);white-space:nowrap}\n",
    ".msup-royal{background:linear-gradient(135deg,#1d4ed8,#06b6d4)}\n",
    ".msup-violet{background:linear-gradient(135deg,#7c3aed,#db2777)}\n",
    ".msup-emerald{background:linear-gradient(135deg,#0d9488,#10b981)}\n",
    ".msup-dot{display:inline-flex;align-items:center;justify-content:center;width:16px;height:16px;border-radius:4px;color:#fff;border:1px solid rgba(255,255,255,.45);text-decoration:none}\n",
    ".mplat-pill{display:inline-flex;align-items:center;gap:3px;padding:1.5px 6px;border-radius:5px;font-size:.68rem;font-weight:700;color:#fff;text-decoration:none;white-space:nowrap}</style>\n",
    "</head>\n",
    "<body>\n",
    "  <header class=\"m-topbar\">\n",
    "    <div class=\"m-brand\">\n",
    "      <span id=\"m-sync-dot\" class=\"m-sync-dot\" title=\"同步狀態\"></span>\n",
    "      <span class=\"m-brand-t\">📚 BookTracker</span>\n",
    "      <span id=\"m-ver-tag\" style=\"font-size:.66rem;color:var(--m-muted);font-weight:700;\">v5.0.24</span>\n",
    "    </div>\n",
    "    <div class=\"m-top-acts\">\n",
    "      <button type=\"button\" id=\"m-priv-pill\" class=\"m-icon-btn\" onclick=\"toggleMobilePrivacy()\" title=\"切換公開展示／PIN 解鎖私密簽名\">🛡️ 公開</button>\n",
    "      <button type=\"button\" class=\"m-icon-btn\" onclick=\"syncOfflineCache(true,null,true)\" title=\"檢查雲端更新\">🔄</button>\n",
    "      <button type=\"button\" class=\"m-icon-btn\" onclick=\"openSettingsSheet()\" title=\"外觀與系統設定\">⚙️</button>\n",
    "    </div>\n",
    "  </header>\n",
    "\n",
    "  <!-- 分頁 1：🔍 查書（書店現場單手盲按首頁） -->\n",
    "  <section id=\"mpanel-scan\">\n",
    "    <div class=\"card\">\n",
    "      <label class=\"btn btn-pri m-cta-big\" style=\"cursor:pointer;margin-bottom:9px;\">\n",
    "        📷 拍條碼查書（查已購・待購・外查入庫）\n",
    "        <input type=\"file\" accept=\"image/*\" capture=\"environment\" style=\"display:none;\" onchange=\"onPhotoPicked(event,'main')\" />\n",
    "      </label>\n",
    "      <div class=\"row\" style=\"margin-bottom:8px;\">\n",
    "        <input id=\"q\" placeholder=\"或輸入 ISBN、書名、創作者、東立書號 NE...\" style=\"margin-bottom:0;flex:1;\" />\n",
    "        <button type=\"button\" class=\"btn btn-pri\" style=\"flex:0 0 68px;min-height:42px;\" onclick=\"doSearch()\">查詢</button>\n",
    "      </div>\n",
    "      <div class=\"row\" style=\"gap:8px;\">\n",
    "        <button type=\"button\" class=\"btn btn-gray\" style=\"flex:1;min-height:42px;\" onclick=\"openManualForm()\">✍️ 手動錄入新書</button>\n",
    "        <label class=\"btn btn-gray\" style=\"flex:1;min-height:42px;font-size:.8rem;cursor:pointer;\">\n",
    "          <input type=\"checkbox\" id=\"chk-auto-ext\" checked style=\"width:16px;height:16px;margin:0;accent-color:var(--m-pri);\" /> 🌐 查無自動外查\n",
    "        </label>\n",
    "      </div>\n",
    "      <div style=\"display:flex;align-items:center;justify-content:space-between;margin-top:7px;font-size:.73rem;color:var(--m-muted);\">\n",
    "        <span id=\"m-offline-bar\">載入快取中...</span>\n",
    "      </div>\n",
    "      <div id=\"scan-msg\" style=\"font-size:.78rem;color:var(--m-link);margin-top:4px;\"></div>\n",
    "      <img id=\"previewImg\" style=\"display:none;max-width:100%;max-height:110px;border-radius:8px;margin-top:6px;object-fit:contain;\" />\n",
    "    </div>\n",
    "    <div id=\"out\"></div>\n",
    "  </section>\n",
    "\n",
    "  <!-- 分頁 2：🖼️ 書架（v5.1.0 HCI 精簡 3 層＋雙底部抽屜，釋放 38% 書封可視區） -->\n",
    "  <section id=\"mpanel-pur\" style=\"display:none;\">\n",
    "    <div class=\"card\" style=\"padding:10px 11px;\">\n",
    "      <div class=\"row\" style=\"margin-bottom:7px;\">\n",
    "        <input id=\"mpur-q\" placeholder=\"搜書名／作者／繪師／社團／書櫃...\" style=\"margin-bottom:0;flex:1;\" oninput=\"resetPurLimitAndRender()\" />\n",
    "      </div>\n",
    "      <div class=\"seg-bar\" style=\"margin-bottom:8px;\">\n",
    "        <button type=\"button\" id=\"mshelf-m-series\" class=\"seg-btn on\" onclick=\"setMobileShelfMode('series')\">📦 套書</button>\n",
    "        <button type=\"button\" id=\"mshelf-m-single\" class=\"seg-btn\" onclick=\"setMobileShelfMode('single')\">📖 單冊</button>\n",
    "        <button type=\"button\" id=\"mshelf-m-loc\" class=\"seg-btn\" onclick=\"setMobileShelfMode('loc')\">🗄️ 書櫃</button>\n",
    "      </div>\n",
    "      <div id=\"mcat-bar\" class=\"chips chips-scroll\"></div>\n",
    "      <select id=\"mpur-kind\" style=\"display:none;\" onchange=\"setMobilePurKind(this.value)\">\n",
    "        <option value=\"all\">全部載體</option>\n",
    "        <option value=\"physical\">實體書</option>\n",
    "        <option value=\"ebook\">電子書</option>\n",
    "        <option value=\"dual\">雙版本</option>\n",
    "        <option value=\"lent\">借出中</option>\n",
    "      </select>\n",
    "      <select id=\"mpur-sort\" style=\"display:none;\" onchange=\"resetPurLimitAndRender()\">\n",
    "        <option value=\"date:desc\">購買日（新→舊）</option>\n",
    "        <option value=\"date:asc\">購買日（舊→新）</option>\n",
    "        <option value=\"title:asc\">書名（A→Z）</option>\n",
    "        <option value=\"publisher:asc\">出版社</option>\n",
    "        <option value=\"rating:desc\">評分（高→低）</option>\n",
    "      </select>\n",
    "      <div id='mpur-cov-bar' style=\"font-size:.74rem;color:var(--m-muted);display:flex;justify-content:space-between;align-items:center;gap:6px;margin-top:4px;\"></div>\n",
    "    </div>\n",
    "    <div id=\"mpur-list\"></div>\n",
    "  </section>\n",
    "\n",
    "  <!-- 分頁 3：🛒 待購（直覺 3 狀態大膠囊＋左側書封縮圖＋加大勾選區） -->\n",
    "  <section id=\"mpanel-wl\" style=\"display:none;\">\n",
    "    <div class=\"card\" style=\"padding:10px 11px;\">\n",
    "      <div class=\"seg-bar\" style=\"margin-bottom:8px;\">\n",
    "        <button type=\"button\" id=\"mwl-tab-phys\" class=\"seg-btn on\" onclick=\"setMobileWlKind('physical')\">📦 實體待購</button>\n",
    "        <button type=\"button\" id=\"mwl-tab-eb\" class=\"seg-btn\" onclick=\"setMobileWlKind('ebook')\">📱 電子待購</button>\n",
    "      </div>\n",
    "      <div class=\"row\" style=\"gap:6px;margin-bottom:8px;\">\n",
    "        <button type=\"button\" id=\"mwl-rel-released\" class=\"btn btn-sm btn-pri\" style=\"flex:1;min-height:38px;\" onclick=\"setMobileRelMode('released')\">✅ 已發售</button>\n",
    "        <button type=\"button\" id=\"mwl-rel-unreleased\" class=\"btn btn-sm btn-gray\" style=\"flex:1;min-height:38px;\" onclick=\"setMobileRelMode('unreleased')\">⏳ 未發售</button>\n",
    "        <button type=\"button\" id=\"mwl-rel-all\" class=\"btn btn-sm btn-gray\" style=\"flex:1;min-height:38px;\" onclick=\"setMobileRelMode('all')\">📋 全部</button>\n",
    "      </div>\n",
    "      <div class=\"row\" style=\"margin-bottom:6px;\">\n",
    "        <input id=\"mwl-q\" placeholder=\"篩選待購書名／作者／出版社...\" style=\"margin-bottom:0;flex:1;\" oninput=\"renderMobileWishlists()\" />\n",
    "      </div>\n",
    "      <div id=\"mwl-summary\" style=\"font-size:.74rem;color:var(--m-muted);\"></div>\n",
    "    </div>\n",
    "    <div id=\"mwl-list\"></div>\n",
    "  </section>\n",
    "\n",
    "  <!-- 分頁 4：✨ 收藏（創作人關聯 ＋ 簽名收藏 ＋ 同人社團 3 段整合） -->\n",
    "  <section id=\"mpanel-col\" style=\"display:none;\">\n",
    "    <div class=\"card\" style=\"padding:10px 11px;\">\n",
    "      <div class=\"seg-bar\" style=\"margin-bottom:8px;\">\n",
    "        <button type=\"button\" id=\"mcol-sub-creators\" class=\"seg-btn on\" onclick=\"setMobileColSub('creators')\">👤 創作人</button>\n",
    "        <button type=\"button\" id=\"mcol-sub-sigs\" class=\"seg-btn\" onclick=\"setMobileColSub('signatures')\">✍️ 簽名</button>\n",
    "        <button type=\"button\" id=\"mcol-sub-circles\" class=\"seg-btn\" onclick=\"setMobileColSub('circles')\">🎪 同人社團</button>\n",
    "      </div>\n",
    "      <div class=\"row\" style=\"margin-bottom:7px;\">\n",
    "        <input id=\"mcol-q\" placeholder=\"搜尋創作者、筆名、社團、簽名物品...\" style=\"margin-bottom:0;flex:1;\" oninput=\"renderMobileCollection()\" />\n",
    "        <button type=\"button\" id=\"mcol-priv-btn\" class=\"btn btn-sm btn-gray\" style=\"min-height:40px;\" onclick=\"toggleMobilePrivacy()\">🛡️ 公開</button>\n",
    "      </div>\n",
    "      <div id=\"mcol-filter-bar\" class=\"chips chips-scroll\"></div>\n",
    "      <div id=\"mcol-summary\" style=\"font-size:.74rem;color:var(--m-muted);\"></div>\n",
    "    </div>\n",
    "    <div id=\"mcol-list\"></div>\n",
    "  </section>\n",
    "\n",
    "  <!-- 分頁 5：📊 更多（發售月曆／斷集 ＋ 消費統計／追蹤） -->\n",
    "  <section id=\"mpanel-more\" style=\"display:none;\">\n",
    "    <div class=\"card\">\n",
    "      <div class=\"seg-bar\">\n",
    "        <button type=\"button\" id=\"mmore-sub-cal\" data-compat=\"mtab-cal\" class=\"seg-btn on\" onclick=\"setMobileMoreSub('cal')\">📅 發售月曆／斷集</button>\n",
    "        <button type=\"button\" id=\"mmore-sub-stats\" data-compat=\"mtab-stats\" class=\"seg-btn\" onclick=\"setMobileMoreSub('stats')\">📈 消費統計／追蹤</button>\n",
    "      </div>\n",
    "    </div>\n",
    "    <div id=\"mmore-body\"></div>\n",
    "  </section>\n",
    "\n",
    "  <!-- 購物籃浮動列 -->\n",
    "  <div id=\"m-basket-bar\" class=\"basket-bar\">\n",
    "    <div id=\"m-basket-txt\" style=\"font-size:.8rem;font-weight:800;\"></div>\n",
    "    <div class=\"row\" style=\"gap:5px;\">\n",
    "      <button type=\"button\" class=\"btn btn-sm\" style=\"background:rgba(0,0,0,.22);color:inherit;\" onclick=\"clearBasket()\">清空</button>\n",
    "      <button type=\"button\" class=\"btn btn-sm\" style=\"background:#fff;color:#0f172a;\" onclick=\"checkoutBasket()\">✅ 一鍵轉已購</button>\n",
    "    </div>\n",
    "  </div>\n",
    "\n",
    "  <!-- 黃金 5 格底部導覽列 -->\n",
    "  <nav class=\"bnav\" aria-label=\"主導覽列\">\n",
    "    <button type=\"button\" id=\"mtab-pur\" class=\"bnav-btn\" onclick=\"switchMobileTab('pur')\"><span class=\"ico\">🖼️</span>書架</button>\n",
    "    <button type=\"button\" id=\"mtab-scan\" class=\"bnav-btn on\" onclick=\"switchMobileTab('scan')\"><span class=\"ico\">🔍</span>查書</button>\n",
    "    <button type=\"button\" id=\"mtab-wl\" class=\"bnav-btn\" onclick=\"switchMobileTab('wl')\"><span class=\"ico\">🛒</span>待購</button>\n",
    "    <button type=\"button\" id=\"mtab-col\" class=\"bnav-btn\" onclick=\"switchMobileTab('col')\"><span class=\"ico\">✨</span>收藏</button>\n",
    "    <button type=\"button\" id=\"mtab-more\" class=\"bnav-btn\" onclick=\"switchMobileTab('more')\"><span class=\"ico\">📊</span>更多</button>\n",
    "  </nav>\n",
    "\n",
    "  <!-- 統一底部滑出抽屜 (Bottom Sheet) -->\n",
    "  <div id=\"m-sheet-mask\" class=\"sheet-mask\" onclick=\"if(event.target===this)closeSheet()\">\n",
    "    <div class=\"sheet-box\">\n",
    "      <div class=\"sheet-handle\"></div>\n",
    "      <div class=\"sheet-hd\">\n",
    "        <h3 id=\"m-sheet-title\">詳情</h3>\n",
    "        <button type=\"button\" class=\"btn btn-sm btn-gray\" onclick=\"closeSheet()\">✕</button>\n",
    "      </div>\n",
    "      <div id=\"m-sheet-body\" class=\"sheet-body\"></div>\n",
    "    </div>\n",
    "  </div>\n",
    "\n",
    "  <div id=\"m-toast\" class=\"m-toast\"></div>\n",
    "\n",
    "  <script>\n",
    "// BookTracker Mobile App v5.0.24 — 核心狀態、11 套主題與贊助徽章雙端同步、唯一真相源書名／簽名規則、日期自癒正規化、離線快取、IndexedDB 縮圖 LRU、私密 PIN 記憶體層與共用元件\n",
    "\n",
    "const OFFLINE_KEY = \"bt_mobile_snap_v5\";\n",
    "const SHELF_MODE_KEY = \"bt_mobile_shelf_mode_v1\";\n",
    "const DRAWER_SORT_KEY = \"bt_mobile_drawer_sort_v1\";\n",
    "const SIG_PHOTO_OPTIN_KEY = \"bt_mob_sig_photo_optin_v1\";\n",
    "const COV_SHOW_KEY = \"bt_mobile_show_covers_v1\";\n",
    "const CACHE_TTL_MS=30*60*1000;\n",
    "\n",
    "let _offlineSnap = null;\n",
    "let _purData = [];\n",
    "let _wlData = { physical: [], ebook: [] };\n",
    "let _trackedData = [];\n",
    "let _personsData = [];\n",
    "let _circlesData = [];\n",
    "let _pubSigsData = [];\n",
    "let _privSigMem = []; // 嚴格僅存記憶體，絕不寫入 localStorage，關頁或鎖定立即清空\n",
    "let _privUnlocked = false;\n",
    "let _hasPrivatePin = false;\n",
    "\n",
    "let _seriesStatuses = {};\n",
    "let _bookCatOv = {};\n",
    "let _seriesCatOv = {};\n",
    "let _customShelfCats = [];\n",
    "let _seriesCovOv = {};\n",
    "let _djAffixRules = { enabled: true, prefixes: [\"【サイン本】\", \"【当選者用】\"], suffixes: [] };\n",
    "let _commAffixRules = { enabled: true, prefixes: [], suffixes: [] };\n",
    "let _nbSnap = null;\n",
    "let _rulesManifest = null;\n",
    "let _creatorRoleSetMob = null;\n",
    "let _creatorPrefixReMob = null;\n",
    "let _ignoredCreatorKeyMapMob = {};\n",
    "let _sensitiveContentReMob = null;\n",
    "\n",
    "let _mTab = \"scan\";\n",
    "let _isSyncing = false;\n",
    "let _showCovers = (localStorage.getItem(COV_SHOW_KEY) !== \"0\");\n",
    "let _mSafeMode = (localStorage.getItem(\"bt_mobile_safe_blur_v1\") === \"1\");\n",
    "let _shelfMode = localStorage.getItem(SHELF_MODE_KEY) || \"series\";\n",
    "let _drawerSort = localStorage.getItem(DRAWER_SORT_KEY) || \"asc\";\n",
    "let _purKind = \"all\";\n",
    "let _mShelfCat = \"all\";\n",
    "let _purLimit = 90;\n",
    "let _wlKind = \"physical\";\n",
    "let _wlRelMode = \"released\";\n",
    "let _basketMap = {};\n",
    "let _colSub = \"creators\";\n",
    "let _colFilter = \"all\";\n",
    "let _colFavGroup = \"all\";\n",
    "let _mSponsorBadgeStyle = localStorage.getItem(\"bt_mobile_sup_style_v1\") || \"royal\";\n",
    "let _moreSub = \"cal\";\n",
    "let _mCalMode = \"release\"; // v5.1.0: \"release\"（未來發售）| \"bought\"（入手書封）| \"finished\"（完讀書封）\n",
    "let _mCalYm = \"\";\n",
    "let _mCalDayCache = {};\n",
    "let _mShelfStyle = localStorage.getItem(\"bt_mob_shelf_style_v1\") || \"grid\";\n",
    "let _mShelfDensity = localStorage.getItem(\"bt_mob_shelf_density_v1\") || \"full\";\n",
    "let _mShelfCoverFit = localStorage.getItem(\"bt_mob_shelf_fit_v1\") || \"cover\";\n",
    "let _sigPhotoOptIn = {};\n",
    "try { _sigPhotoOptIn = JSON.parse(localStorage.getItem(SIG_PHOTO_OPTIN_KEY) || \"{}\") || {}; } catch (_) {}\n",
    "\n",
    "// ==================== 共用工具 ====================\n",
    "function esc(s) {\n",
    "  return String(s == null ? \"\" : s)\n",
    "    .replace(/&/g, \"&amp;\").replace(/</g, \"&lt;\").replace(/>/g, \"&gt;\")\n",
    "    .replace(/\"/g, \"&quot;\").replace(/'/g, \"&#39;\");\n",
    "}\n",
    "\n",
    "function escAttr(s) {\n",
    "  return esc(s);\n",
    "}\n",
    "\n",
    "function setStatus(msg, kind) {\n",
    "  const el = document.getElementById(\"scan-msg\");\n",
    "  if (!el) return;\n",
    "  el.textContent = String(msg || \"\");\n",
    "  el.style.color = kind === \"err\" ? \"#ef4444\" : (kind === \"ok\" ? \"#16a34a\" : \"var(--m-link)\");\n",
    "}\n",
    "\n",
    "function fmtDualCurrencyMob(sumNtd,sumJpy) {\n",
    "  const parts = [];\n",
    "  if (sumNtd > 0) parts.push(\"NT$\" + Math.round(sumNtd).toLocaleString(\"zh-TW\"));\n",
    "  if (sumJpy > 0) parts.push(\"¥\" + Math.round(sumJpy).toLocaleString(\"zh-TW\"));\n",
    "  return parts.length ? parts.join(\" + \") : \"NT$0\";\n",
    "}\n",
    "\n",
    "function loadOfflineCache() {\n",
    "  try {\n",
    "    const raw = localStorage.getItem(OFFLINE_KEY);\n",
    "    if (raw) {\n",
    "      const parsed = JSON.parse(raw);\n",
    "      if (parsed && typeof parsed === \"object\") {\n",
    "        delete parsed.signatures_private;\n",
    "        applySnapToMem(parsed);\n",
    "        updateOfflineBar();\n",
    "      }\n",
    "    }\n",
    "  } catch (_) {}\n",
    "}\n",
    "\n",
    "function _mTodayStr() {\n",
    "  const d = new Date();\n",
    "  return d.getFullYear() + \"-\" + (\"0\" + (d.getMonth() + 1)).slice(-2) + \"-\" + (\"0\" + d.getDate()).slice(-2);\n",
    "}\n",
    "\n",
    "// v5.0.24：統一解析手機端 ISO 日期（自癒舊版快取殘留的 JS Date 字串，如 \"Tue Dec 15 2026...\"，並安全忽略「舊表匯入」等非日期文字）\n",
    "function normalizeMobileIsoDate(raw) {\n",
    "  const s = String(raw == null ? \"\" : raw).trim();\n",
    "  if (!s) return \"\";\n",
    "  const mIso = s.match(/^(\\d{4})[-\\/](\\d{1,2})[-\\/](\\d{1,2})/);\n",
    "  if (mIso) {\n",
    "    return mIso[1] + \"-\" + (\"0\" + mIso[2]).slice(-2) + \"-\" + (\"0\" + mIso[3]).slice(-2);\n",
    "  }\n",
    "  if (/^[A-Za-z]{3}\\s+[A-Za-z]{3}\\s+\\d{1,2}\\s+\\d{4}/.test(s) || /^\\d{4}-\\d{2}-\\d{2}T/.test(s)) {\n",
    "    const dt = new Date(s);\n",
    "    if (!isNaN(dt.getTime())) {\n",
    "      return dt.getFullYear() + \"-\" + (\"0\" + (dt.getMonth() + 1)).slice(-2) + \"-\" + (\"0\" + dt.getDate()).slice(-2);\n",
    "    }\n",
    "  }\n",
    "  return \"\";\n",
    "}\n",
    "\n",
    "// v5.0.24：排序專用日期鍵（真實 YYYY-MM-DD 恆排在「舊表匯入」等無日期文字之前）\n",
    "function mobileDateSortKey(raw) {\n",
    "  const iso = normalizeMobileIsoDate(raw);\n",
    "  return iso ? (\"1_\" + iso) : (\"0_\" + String(raw || \"\").trim());\n",
    "}\n",
    "\n",
    "function _normFuzzy(s) {\n",
    "  return String(s || \"\").normalize(\"NFKC\").toLowerCase()\n",
    "    .replace(/[\\s\\u3000\\-_:：～~・．.、，,！!？?（）()\\[\\]【】〈〉《》「」『』\\/\\\\]+/g, \"\");\n",
    "}\n",
    "\n",
    "function showToast(msg, isErr) {\n",
    "  const el = document.getElementById(\"m-toast\");\n",
    "  if (!el) return;\n",
    "  el.textContent = String(msg || \"\");\n",
    "  el.className = \"m-toast show\" + (isErr ? \" err\" : \"\");\n",
    "  clearTimeout(showToast._t);\n",
    "  showToast._t = setTimeout(function () { el.className = \"m-toast\"; }, isErr ? 3600 : 2400);\n",
    "}\n",
    "\n",
    "function openSheet(title, bodyHtml) {\n",
    "  const t = document.getElementById(\"m-sheet-title\");\n",
    "  const b = document.getElementById(\"m-sheet-body\");\n",
    "  const m = document.getElementById(\"m-sheet-mask\");\n",
    "  if (t) t.textContent = String(title || \"詳情\");\n",
    "  if (b) b.innerHTML = bodyHtml || \"\";\n",
    "  if (m) m.classList.add(\"open\");\n",
    "}\n",
    "\n",
    "function closeSheet() {\n",
    "  const m = document.getElementById(\"m-sheet-mask\");\n",
    "  if (m) m.classList.remove(\"open\");\n",
    "}\n",
    "\n",
    "const _FALLBACK_ROLE_LABELS_MOB = {\n",
    "  \"原作\": 1, \"原案\": 1, \"原著\": 1, \"作者\": 1, \"著者\": 1, \"文\": 1, \"著\": 1,\n",
    "  \"作畫\": 1, \"作画\": 1, \"漫畫\": 1, \"漫画\": 1, \"漫畫家\": 1, \"漫画家\": 1,\n",
    "  \"繪者\": 1, \"绘者\": 1, \"繪師\": 1, \"绘师\": 1, \"插畫\": 1, \"插画\": 1, \"插圖\": 1, \"插图\": 1,\n",
    "  \"圖\": 1, \"图\": 1, \"繪\": 1, \"絵\": 1, \"畫家\": 1, \"画家\": 1, \"原作插畫\": 1, \"原作插画\": 1,\n",
    "  \"角色原案\": 1, \"角色設計\": 1, \"角色设计\": 1, \"人物原案\": 1, \"人物設定\": 1, \"人物设定\": 1, \"人設\": 1, \"人设\": 1,\n",
    "  \"キャラクター原案\": 1, \"キャラ原案\": 1, \"キャラクターデザイン\": 1, \"キャラデザイン\": 1, \"イラスト\": 1, \"イラストレーター\": 1,\n",
    "  \"監修\": 1, \"監製\": 1, \"總監修\": 1, \"構成\": 1, \"漫畫構成\": 1, \"協力\": 1, \"編劇\": 1, \"腳本\": 1, \"劇本\": 1,\n",
    "  \"譯者\": 1, \"翻譯\": 1, \"編輯部\": 1, \"編集部\": 1, \"不詳\": 1, \"未知\": 1, \"無\": 1, \"合著\": 1, \"多人\": 1\n",
    "};\n",
    "const _FALLBACK_ROLE_PREFIX_RE_MOB = /^(?:キャラクター原案|キャラ原案|キャラクターデザイン|キャラデザイン|角色原案協力|角色原案|角色設計|人物原案|人物設定|漫畫構成|原作插畫|原作|原著|原案|作者|著者|人設|作畫|作画|漫畫|漫画|繪者|繪師|插畫|插圖|畫家|監修|監製|構成|譯者|翻譯|文|著|圖|繪|絵)\\s*[:：／/・\\s]+\\s*/i;\n",
    "\n",
    "function _normCreatorNoiseKeyMob(s) {\n",
    "  return String(s || \"\").normalize(\"NFKC\").trim().toLowerCase().replace(/[\\s\\u3000・･\\-－_＿:：()（）\\[\\]【】/／\\\\]+/g, \"\");\n",
    "}\n",
    "\n",
    "function _applyMobileRulesManifest(manifest, ignoredList) {\n",
    "  _rulesManifest = (manifest && typeof manifest === \"object\") ? manifest : null;\n",
    "  const cr = (_rulesManifest && _rulesManifest.creators) || {};\n",
    "  if (Array.isArray(cr.role_labels) && cr.role_labels.length) {\n",
    "    const rset = {};\n",
    "    cr.role_labels.forEach(function (lbl) {\n",
    "      const k = _normCreatorNoiseKeyMob(lbl);\n",
    "      if (k) rset[k] = 1;\n",
    "    });\n",
    "    _creatorRoleSetMob = rset;\n",
    "  } else {\n",
    "    _creatorRoleSetMob = null;\n",
    "  }\n",
    "  _creatorPrefixReMob = null;\n",
    "  if (cr.role_prefix_regex) {\n",
    "    try { _creatorPrefixReMob = new RegExp(String(cr.role_prefix_regex), \"i\"); } catch (_) { _creatorPrefixReMob = null; }\n",
    "  }\n",
    "  const igMap = {};\n",
    "  const addIg = function (arr) {\n",
    "    if (!Array.isArray(arr)) return;\n",
    "    arr.forEach(function (x) {\n",
    "      const k = _normCreatorNoiseKeyMob(x);\n",
    "      if (k) igMap[k] = 1;\n",
    "    });\n",
    "  };\n",
    "  addIg(cr.ignored_persons);\n",
    "  addIg(cr.ignored_person_keys);\n",
    "  addIg(ignoredList);\n",
    "  _ignoredCreatorKeyMapMob = igMap;\n",
    "\n",
    "  _sensitiveContentReMob = null;\n",
    "  const sPat = _rulesManifest && _rulesManifest.category && _rulesManifest.category.sensitive_regex;\n",
    "  if (sPat) {\n",
    "    try { _sensitiveContentReMob = new RegExp(String(sPat), \"i\"); } catch (_) { _sensitiveContentReMob = null; }\n",
    "  }\n",
    "}\n",
    "\n",
    "function isCreatorRoleNoiseMob(name) {\n",
    "  const k = _normCreatorNoiseKeyMob(name);\n",
    "  if (!k) return true;\n",
    "  if (_creatorRoleSetMob) return !!_creatorRoleSetMob[k];\n",
    "  return !!_FALLBACK_ROLE_LABELS_MOB[k] || !!_FALLBACK_ROLE_LABELS_MOB[String(name || \"\").trim()];\n",
    "}\n",
    "\n",
    "function isIgnoredCreatorMob(name) {\n",
    "  const k = _normCreatorNoiseKeyMob(name);\n",
    "  if (!k) return true;\n",
    "  return !!_ignoredCreatorKeyMapMob[k];\n",
    "}\n",
    "\n",
    "function splitCreatorNamesMob(raw) {\n",
    "  const s = String(raw || \"\").trim();\n",
    "  if (!s) return [];\n",
    "  const pfxRe = _creatorPrefixReMob || _FALLBACK_ROLE_PREFIX_RE_MOB;\n",
    "  const out = [];\n",
    "  const seen = {};\n",
    "  s.split(/[,，、\\/／\\n;；|｜]+/).forEach(function (part) {\n",
    "    let cleaned = String(part || \"\").replace(/\\s*[（(][ァ-ヶー・･\\u3040-\\u309f\\s　]+[）)]\\s*$/, \"\").trim();\n",
    "    for (let i = 0; i < 3; i++) {\n",
    "      const nxt = cleaned.replace(pfxRe, \"\").trim();\n",
    "      if (nxt === cleaned) break;\n",
    "      cleaned = nxt;\n",
    "    }\n",
    "    cleaned = cleaned.replace(/^[\\s：:()（）\\[\\]【】]+|[\\s：:()（）\\[\\]【】]+$/g, \"\").trim();\n",
    "    if (!cleaned || isCreatorRoleNoiseMob(cleaned) || isIgnoredCreatorMob(cleaned)) return;\n",
    "    const k = _normCreatorNoiseKeyMob(cleaned);\n",
    "    if (k && !seen[k]) {\n",
    "      seen[k] = 1;\n",
    "      out.push(cleaned);\n",
    "    }\n",
    "  });\n",
    "  return out;\n",
    "}\n",
    "\n",
    "function renderCreatorPillsMob(raw, icon) {\n",
    "  const parts = splitCreatorNamesMob(raw);\n",
    "  if (!parts.length) return \"\";\n",
    "  return parts.map(function (p) {\n",
    "    const safe = esc(p).replace(/'/g, \"\\\\'\");\n",
    "    return \"<button type='button' class='creator-pill' onclick=\\\"event.stopPropagation();openCreatorSheet('\" + safe + \"')\\\">\" + (icon || \"👤\") + \" \" + esc(p) + \"</button>\";\n",
    "  }).join(\"\");\n",
    "}\n",
    "\n",
    "function isJpyBookMob(b) {\n",
    "  if (!b) return false;\n",
    "  if (String(b.circle || \"\").trim()) return true;\n",
    "  const hay = [b.store, b.url, b.publisher].join(\" \").toLowerCase();\n",
    "  return /(?:melonbooks|toranoana|メロンブックス|とらのあな|哈密瓜|虎之穴|dlsite|booth\\.pm|\\.co\\.jp\\/)/.test(hay);\n",
    "}\n",
    "\n",
    "function fmtMobilePrice(b, val) {\n",
    "  const n = Number(String(val || \"\").replace(/[^\\d]/g, \"\"));\n",
    "  if (!n || isNaN(n)) return \"\";\n",
    "  return (isJpyBookMob(b) ? \"¥\" : \"NT$\") + n.toLocaleString(\"zh-TW\");\n",
    "}\n",
    "\n",
    "function seriesNameOf(b) {\n",
    "  if (!b) return \"\";\n",
    "  if (b.series_name) return String(b.series_name).trim();\n",
    "  let s = String(b.title || \"\").trim();\n",
    "  s = s.replace(/[\\(\\[（【][^)\\]）】]*(?:限定|特裝|首刷|附錄|完結|END|完|全|\\d+)[^)\\]）】]*[\\)\\]）】]/gi, \"\");\n",
    "  s = s.replace(/\\s*(?:第?\\s*\\d+(?:\\.\\d+)?\\s*[集冊卷話]?)\\s*$/g, \"\");\n",
    "  return s.trim() || String(b.title || \"\").trim();\n",
    "}\n",
    "\n",
    "function parseVolNumStrict(b) {\n",
    "  const raw = String((b && (b.volume || b.title)) || \"\");\n",
    "  const m = raw.match(/(?:^|[（(\\[\\s第])0*(\\d{1,3}(?:\\.\\d+)?)(?:\\s*[集冊卷話）)\\]]|$)/);\n",
    "  return m ? parseFloat(m[1]) : 0;\n",
    "}\n",
    "\n",
    "// === BOOK_RULES_START ===\n",
    "// AUTO-GENERATED FROM core/rules/title.py — 請勿手改，修改規則請改 core/rules/title.py 後執行 python scripts/build_gas.py\n",
    "const BT_BOOK_RULES_CFG = {\n",
    "  \"display_policy\": \"explicit_column_only\",\n",
    "  \"signed_detect_regex\": \"(?:直筆\\\\s*サイン(?:入り?)?|サイン本|サイン入り|親筆簽名|簽名本|簽名書|簽名版)\",\n",
    "  \"signed_exclude_regex\": \"(?:複製|印刷)\\\\s*(?:サイン入り?|サイン本|サイン|簽名本|簽名書|簽名版|簽名)|サイン本(?:抽選|応募)(?:付|付き|券|対象)?|サイン会応募用(?:商品)?|応募用(?:商品)?|当選者用|抽選\",\n",
    "  \"signed_strip_regex\": \"\\\\s*(?:【\\\\s*(?:直筆\\\\s*サイン(?:入り?)?|サイン本|サイン入り|親筆簽名|簽名本|簽名書|簽名版)\\\\s*】|[\\\\(（\\\\[『「]\\\\s*(?:直筆\\\\s*サイン(?:入り?)?|サイン本|サイン入り|親筆簽名|簽名本|簽名書|簽名版)\\\\s*[\\\\)）\\\\]』」])\\\\s*\",\n",
    "  \"signed_compound_strip_regex\": \"\\\\s*【([^】]{1,48}?)(?:[\\\\+\\\\＋・･/／\\\\s\\\\-－]*)(?:直筆\\\\s*サイン(?:入り?)?|サイン本|サイン入り|親筆簽名|簽名本|簽名書|簽名版)(?:[\\\\+\\\\＋・･/／\\\\s\\\\-－]*([^】]{0,24}?))】\\\\s*\",\n",
    "  \"signed_bare_start_regex\": \"^(?:直筆\\\\s*サイン(?:入り?)?|サイン本|サイン入り|親筆簽名|簽名本|簽名書|簽名版)[\\\\s\\\\u3000・･/／\\\\-－:：]*\",\n",
    "  \"signed_bare_end_regex\": \"[\\\\s\\\\u3000・･/／\\\\-－:：]*(?:直筆\\\\s*サイン(?:入り?)?|サイン本|サイン入り|親筆簽名|簽名本|簽名書|簽名版)$\",\n",
    "  \"signed_bare_before_vol_regex\": \"\\\\s*(?:直筆\\\\s*サイン(?:入り?)?|サイン本)\\\\s*(?=\\\\d+[巻卷])\",\n",
    "  \"final_volume_regex\": \"(?:\\\\(\\\\s*\\\\d+\\\\s*\\\\)\\\\s*完|\\\\(\\\\s*\\\\d+\\\\s*完\\\\s*\\\\)|\\\\d+\\\\s*完(?:\\\\s|$|【|\\\\[|\\\\()|\\\\(\\\\s*完\\\\s*\\\\)|【\\\\s*完\\\\s*】|\\\\[\\\\s*完\\\\s*\\\\]|\\\\(\\\\s*全\\\\s*\\\\)|【\\\\s*全\\\\s*】|\\\\[\\\\s*全\\\\s*\\\\]|全[一1][冊册卷]|\\\\bEND\\\\b|完結|最終卷|最終回)\"\n",
    "};\n",
    "\n",
    "const _BT_SIGNED_EX_RE = new RegExp(BT_BOOK_RULES_CFG.signed_exclude_regex, \"gi\");\n",
    "const _BT_SIGNED_DET_RE = new RegExp(BT_BOOK_RULES_CFG.signed_detect_regex, \"i\");\n",
    "const _BT_SIGNED_STRIP_RE = new RegExp(BT_BOOK_RULES_CFG.signed_strip_regex, \"gi\");\n",
    "const _BT_SIGNED_COMP_RE = new RegExp(BT_BOOK_RULES_CFG.signed_compound_strip_regex, \"gi\");\n",
    "const _BT_SIGNED_START_RE = new RegExp(BT_BOOK_RULES_CFG.signed_bare_start_regex, \"i\");\n",
    "const _BT_SIGNED_END_RE = new RegExp(BT_BOOK_RULES_CFG.signed_bare_end_regex, \"i\");\n",
    "const _BT_SIGNED_BVOL_RE = new RegExp(BT_BOOK_RULES_CFG.signed_bare_before_vol_regex, \"gi\");\n",
    "const _BT_FINAL_VOL_RE = new RegExp(BT_BOOK_RULES_CFG.final_volume_regex, \"i\");\n",
    "\n",
    "function _btNormalizeSignedVal(v) {\n",
    "  if (v === true) return \"是\";\n",
    "  const s = String(v == null ? \"\" : v).normalize(\"NFKC\").trim().toLowerCase();\n",
    "  if (s === \"是\" || s === \"true\" || s === \"1\" || s === \"yes\" || s === \"y\" || s === \"signed\" || s === \"簽名\" || s === \"簽名書\" || s === \"簽名本\" || s === \"已簽名\" || s === \"直筆簽名\") {\n",
    "    return \"是\";\n",
    "  }\n",
    "  return \"\";\n",
    "}\n",
    "\n",
    "function _btNormalizeCompletedVal(v) {\n",
    "  if (v === true) return \"是\";\n",
    "  const s = String(v == null ? \"\" : v).normalize(\"NFKC\").trim().toLowerCase();\n",
    "  if (s === \"是\" || s === \"true\" || s === \"1\" || s === \"yes\" || s === \"y\" || s === \"完結\" || s === \"完\" || s === \"全\" || s === \"completed\") {\n",
    "    return \"是\";\n",
    "  }\n",
    "  return \"\";\n",
    "}\n",
    "\n",
    "function btIsConfirmedSigned(row) {\n",
    "  if (!row || typeof row !== \"object\") return false;\n",
    "  const colV = row[\"簽名書\"] !== undefined ? row[\"簽名書\"] : row.signed_book;\n",
    "  if (_btNormalizeSignedVal(colV) === \"是\") return true;\n",
    "  if (row._tags && row._tags.is_signed === true) return true;\n",
    "  return false;\n",
    "}\n",
    "\n",
    "function btIsConfirmedCompleted(rowOrTitle) {\n",
    "  let raw = \"\";\n",
    "  if (rowOrTitle && typeof rowOrTitle === \"object\") {\n",
    "    const colV = rowOrTitle[\"完結\"] !== undefined ? rowOrTitle[\"完結\"] : rowOrTitle.completed_book;\n",
    "    if (_btNormalizeCompletedVal(colV) === \"是\") return true;\n",
    "    if (rowOrTitle._tags && rowOrTitle._tags.is_completed === true) return true;\n",
    "    raw = String(rowOrTitle[\"書名\"] || rowOrTitle.title || \"\").trim();\n",
    "  } else {\n",
    "    raw = String(rowOrTitle || \"\").trim();\n",
    "  }\n",
    "  if (!raw) return false;\n",
    "  return _BT_FINAL_VOL_RE.test(raw.normalize(\"NFKC\"));\n",
    "}\n",
    "\n",
    "function btDetectSignedTitle(rawTitle) {\n",
    "  const raw = String(rawTitle || \"\").normalize(\"NFKC\").trim();\n",
    "  if (!raw) return false;\n",
    "  return _BT_SIGNED_DET_RE.test(raw.replace(_BT_SIGNED_EX_RE, \" \"));\n",
    "}\n",
    "\n",
    "function btExtractSignedCleanup(rawTitle) {\n",
    "  const raw = String(rawTitle || \"\").trim();\n",
    "  if (!raw || !btDetectSignedTitle(raw)) {\n",
    "    return { is_signed: false, clean_title: raw, event_note: \"\" };\n",
    "  }\n",
    "  let cleaned = raw.replace(_BT_SIGNED_STRIP_RE, \" \");\n",
    "  const eventParts = [];\n",
    "  cleaned = cleaned.replace(_BT_SIGNED_COMP_RE, function (whole, pre, post) {\n",
    "    if (new RegExp(BT_BOOK_RULES_CFG.signed_exclude_regex, \"i\").test(whole)) return whole;\n",
    "    const trimRe = /^[\\s+＋・･/／\\-－\\u3000]+|[\\s+＋・･/／\\-－\\u3000]+$/g;\n",
    "    const p1 = String(pre || \"\").replace(trimRe, \"\");\n",
    "    const p2 = String(post || \"\").replace(trimRe, \"\");\n",
    "    const joined = [p1, p2].filter(Boolean).join(\" \").trim();\n",
    "    if (joined && eventParts.indexOf(joined) < 0) eventParts.push(joined);\n",
    "    return \" \";\n",
    "  });\n",
    "  if (btDetectSignedTitle(cleaned)) {\n",
    "    cleaned = cleaned.replace(_BT_SIGNED_START_RE, \"\");\n",
    "    cleaned = cleaned.replace(_BT_SIGNED_END_RE, \"\");\n",
    "    cleaned = cleaned.replace(_BT_SIGNED_BVOL_RE, \" \");\n",
    "  }\n",
    "  cleaned = cleaned.replace(/([】』」])\\s+/g, \"$1\").replace(/\\s{2,}/g, \" \").trim();\n",
    "  return {\n",
    "    is_signed: true,\n",
    "    clean_title: cleaned || raw,\n",
    "    event_note: eventParts.join(\" / \"),\n",
    "  };\n",
    "}\n",
    "\n",
    "function btStripSignedMarkers(rawTitle) {\n",
    "  return btExtractSignedCleanup(rawTitle).clean_title;\n",
    "}\n",
    "\n",
    "function btPadVolumeLabel(volRaw, padZero) {\n",
    "  const s = String(volRaw || \"\").trim();\n",
    "  if (!s || s === \"全\" || !padZero) return s;\n",
    "  const m = s.match(/^(\\d+)(\\.\\d+)?(.*)$/);\n",
    "  if (m) {\n",
    "    const num = parseInt(m[1], 10);\n",
    "    const pfx = (num >= 1 && num <= 9) ? (\"0\" + num) : String(num);\n",
    "    return pfx + (m[2] || \"\") + (m[3] || \"\");\n",
    "  }\n",
    "  return s;\n",
    "}\n",
    "\n",
    "function btBuildNormalizedTitle(seriesName, volRaw, edition, origTitle, fmt, keepSuffix) {\n",
    "  const series = String(seriesName || \"\").trim();\n",
    "  if (!series) return String(origTitle || \"\").trim();\n",
    "  const vClean = String(volRaw || \"\").trim();\n",
    "  let core = series;\n",
    "  if (vClean) {\n",
    "    if (fmt === \"space_paren_pad\") {\n",
    "      core = series + \" (\" + btPadVolumeLabel(vClean, true) + \")\";\n",
    "    } else if (fmt === \"tight_paren_pad\") {\n",
    "      core = series + \"(\" + btPadVolumeLabel(vClean, true) + \")\";\n",
    "    } else if (fmt === \"space_pad\") {\n",
    "      core = series + \" \" + btPadVolumeLabel(vClean, true);\n",
    "    } else {\n",
    "      core = series + \" \" + btPadVolumeLabel(vClean, false);\n",
    "    }\n",
    "  }\n",
    "  if (keepSuffix) {\n",
    "    const parts = [];\n",
    "    const ed = String(edition || \"\").trim();\n",
    "    if (ed && ed !== \"普通版\") parts.push(ed);\n",
    "    if (/[（(\\[]\\s*完\\s*[）)\\]]|\\s完\\s*$/.test(String(origTitle || \"\"))) {\n",
    "      if (parts.indexOf(\"完\") < 0) parts.push(\"完\");\n",
    "    }\n",
    "    if (parts.length) core = core + \" \" + parts.join(\" \");\n",
    "  }\n",
    "  return core.trim();\n",
    "}\n",
    "// === BOOK_RULES_END ===\n",
    "\n",
    "function isMobileSignedBook(b) {\n",
    "  return btIsConfirmedSigned(b);\n",
    "}\n",
    "\n",
    "function isMobileCompletedBook(b) {\n",
    "  return btIsConfirmedCompleted(b);\n",
    "}\n",
    "\n",
    "function _matchAffixPattern(txt, pat, isPrefix) {\n",
    "  if (!pat) return null;\n",
    "  const escRe = pat.replace(/[.+?^${}()|[\\]\\\\]/g, \"\\\\$&\").replace(/\\*/g, \"[^\\\\s【】\\\\[\\\\]]*\");\n",
    "  try {\n",
    "    const re = new RegExp(isPrefix ? (\"^\\\\s*\" + escRe + \"\\\\s*\") : (\"\\\\s*\" + escRe + \"\\\\s*$\"), \"i\");\n",
    "    return re.test(txt) ? re : null;\n",
    "  } catch (_) { return null; }\n",
    "}\n",
    "\n",
    "function formatMobileDisplayTitle(b) {\n",
    "  let t = String((b && b.title) || \"\").trim();\n",
    "  const isDj = !!(b && (b.circle || /同人/.test(String(b.edition || \"\"))));\n",
    "  const rules = isDj ? _djAffixRules : _commAffixRules;\n",
    "  // v5.0.17 嚴格統一：簽名徽章只認 Y 欄（signed_book === \"是\"），絕不因前後綴或書名關鍵字偷上徽章\n",
    "  const isSigned = isMobileSignedBook(b);\n",
    "  if (rules && rules.enabled) {\n",
    "    (rules.prefixes || []).forEach(function (p) {\n",
    "      const re = _matchAffixPattern(t, p, true);\n",
    "      if (re) { t = t.replace(re, \"\").trim(); }\n",
    "    });\n",
    "    (rules.suffixes || []).forEach(function (p) {\n",
    "      const re = _matchAffixPattern(t, p, false);\n",
    "      if (re) { t = t.replace(re, \"\").trim(); }\n",
    "    });\n",
    "  }\n",
    "  return { text: t || String((b && b.title) || \"\"), isSigned: isSigned };\n",
    "}\n",
    "\n",
    "function getBookAttrs(x) {\n",
    "  const mt = String((x && x.media_type) || \"\").trim();\n",
    "  const isDual = (mt === \"實體+電子\" || mt === \"雙版本\");\n",
    "  const isEbook = isDual || mt === \"電子書\" || /bookwalker/i.test(String((x && x.store) || \"\"));\n",
    "  const isPhys = isDual || !isEbook;\n",
    "  return {\n",
    "    isDual: isDual,\n",
    "    isEbook: isEbook,\n",
    "    isPhys: isPhys,\n",
    "    loc: String((x && x.location) || \"\").trim(),\n",
    "    read: String((x && x.read_status) || \"\").trim(),\n",
    "    loan: String((x && x.loan_status) || \"\").trim(),\n",
    "    circle: String((x && x.circle) || \"\").trim()\n",
    "  };\n",
    "}\n",
    "\n",
    "function parseMobileNoteCat(note) {\n",
    "  const m = String(note || \"\").match(/\\[分類:([^\\[\\]\\r\\n]+)\\]/);\n",
    "  if (!m) return \"\";\n",
    "  const v = m[1].trim();\n",
    "  if (v === \"輕小說\" || v === \"小說\") return \"novel\";\n",
    "  if (v === \"漫畫\") return \"manga\";\n",
    "  if (v === \"同人本\" || v === \"同人\") return \"doujin\";\n",
    "  return v;\n",
    "}\n",
    "\n",
    "function _getMobileFinishedDateRe(globalFlag) {\n",
    "  const raw = _rulesManifest && _rulesManifest.note_tags && _rulesManifest.note_tags.finished_date_regex;\n",
    "  const pat = raw ? String(raw) : \"\\\\[完讀[:：]\\\\s*(\\\\d{4}-\\\\d{2}-\\\\d{2})\\\\s*\\\\]\";\n",
    "  try { return new RegExp(pat, globalFlag ? \"g\" : \"\"); } catch (_) {}\n",
    "  return globalFlag ? /\\[完讀[:：]\\s*\\d{4}-\\d{2}-\\d{2}\\s*\\]/g : /\\[完讀[:：]\\s*(\\d{4}-\\d{2}-\\d{2})\\s*\\]/;\n",
    "}\n",
    "\n",
    "function parseMobileFinishedDate(note) {\n",
    "  const m = String(note || \"\").match(_getMobileFinishedDateRe(false));\n",
    "  return m ? m[1] : \"\";\n",
    "}\n",
    "\n",
    "function applyMobileFinishedDate(note, dateStr) {\n",
    "  const cleaned = String(note || \"\").replace(_getMobileFinishedDateRe(true), \" \").replace(/\\s+/g, \" \").trim();\n",
    "  const fd = String(dateStr || \"\").trim().slice(0, 10);\n",
    "  if (!/^\\d{4}-\\d{2}-\\d{2}$/.test(fd)) return cleaned;\n",
    "  return (cleaned ? cleaned + \" \" : \"\") + \"[完讀:\" + fd + \"]\";\n",
    "}\n",
    "\n",
    "function fmtHalfStarMob(val) {\n",
    "  const n = parseFloat(val);\n",
    "  if (isNaN(n) || n <= 0) return \"\";\n",
    "  const r = Math.round(n * 2) / 2;\n",
    "  return \"★\" + (Number.isInteger(r) ? String(r) : r.toFixed(1));\n",
    "}\n",
    "\n",
    "function applyMobileNoteCat(note, cat) {\n",
    "  const cleaned = String(note || \"\").replace(/\\s*\\[分類:[^\\[\\]\\r\\n]+\\]\\s*/g, \" \").trim();\n",
    "  if (!cat) return cleaned;\n",
    "  const label = cat === \"novel\" ? \"輕小說\" : (cat === \"manga\" ? \"漫畫\" : (cat === \"doujin\" ? \"同人本\" : cat));\n",
    "  return (cleaned ? cleaned + \" \" : \"\") + \"[分類:\" + label + \"]\";\n",
    "}\n",
    "\n",
    "function classifyMobileCat(x, t) {\n",
    "  const noteCat = parseMobileNoteCat(x && x.note);\n",
    "  if (noteCat) return noteCat;\n",
    "  const ovk = String(x.record_id || x.book_key || x.title || \"\");\n",
    "  if (ovk && _bookCatOv[ovk]) return _bookCatOv[ovk];\n",
    "  const sn = seriesNameOf(x);\n",
    "  if (sn && _seriesCatOv[sn]) return _seriesCatOv[sn];\n",
    "  if ((t && t.circle) || /同人/i.test(String(x.edition || \"\"))) return \"doujin\";\n",
    "  if (/輕小說|小說|文庫|novel/i.test([x.title, x.edition, x.note].join(\" \"))) return \"novel\";\n",
    "  return \"manga\";\n",
    "}\n",
    "\n",
    "function isMobileSensitive(x, cat) {\n",
    "  if (cat === \"doujin\") return true;\n",
    "  const hay = [x.title, x.edition, x.note, x.store, x.url].join(\" \");\n",
    "  if (_sensitiveContentReMob) return _sensitiveContentReMob.test(hay);\n",
    "  return /(?:\\(限\\)|（限）|限制級|R18|R-18|18禁|成人|melonbooks|toranoana|哈密瓜|虎之穴)/i.test(hay);\n",
    "}\n",
    "\n",
    "function localFuzzyHit(qRaw, haystack, isbnVal) {\n",
    "  const ql = String(qRaw || \"\").trim();\n",
    "  if (!ql) return true;\n",
    "  const qd = ql.toLowerCase().replace(/[^0-9x]/g, \"\");\n",
    "  if ((qd.length === 13 || qd.length === 10) && isbnVal) {\n",
    "    if (String(isbnVal).toLowerCase().replace(/[^0-9x]/g, \"\") === qd) return true;\n",
    "  }\n",
    "  const qn = _normFuzzy(ql);\n",
    "  const hn = _normFuzzy(haystack);\n",
    "  if (!qn) return true;\n",
    "  if (hn.indexOf(qn) >= 0) return true;\n",
    "  const toks = ql.toLowerCase().split(/\\s+/).filter(Boolean);\n",
    "  if (toks.length >= 2) {\n",
    "    return toks.every(function (tk) { return hn.indexOf(_normFuzzy(tk)) >= 0; });\n",
    "  }\n",
    "  return false;\n",
    "}\n",
    "\n",
    "// ==================== IndexedDB 封面與簽名縮圖 LRU 快取 ====================\n",
    "const IDB_NAME = \"bt_mobile_covers_v2\";\n",
    "const IDB_STORE = \"covers\";\n",
    "let _idbPromise = null;\n",
    "const _memCovCache = {};\n",
    "const _inflightCov = {};\n",
    "\n",
    "function openCovDb() {\n",
    "  if (_idbPromise) return _idbPromise;\n",
    "  _idbPromise = new Promise(function (resolve) {\n",
    "    try {\n",
    "      const req = indexedDB.open(IDB_NAME, 1);\n",
    "      req.onupgradeneeded = function (ev) {\n",
    "        const db = ev.target.result;\n",
    "        if (!db.objectStoreNames.contains(IDB_STORE)) {\n",
    "          db.createObjectStore(IDB_STORE, { keyPath: \"k\" });\n",
    "        }\n",
    "      };\n",
    "      req.onsuccess = function () { resolve(req.result); };\n",
    "      req.onerror = function () { resolve(null); };\n",
    "    } catch (_) { resolve(null); }\n",
    "  });\n",
    "  return _idbPromise;\n",
    "}\n",
    "\n",
    "async function idbGetCover(k) {\n",
    "  if (_memCovCache[k]) return _memCovCache[k];\n",
    "  const db = await openCovDb();\n",
    "  if (!db) return \"\";\n",
    "  return new Promise(function (resolve) {\n",
    "    try {\n",
    "      const tx = db.transaction(IDB_STORE, \"readonly\");\n",
    "      const r = tx.objectStore(IDB_STORE).get(k);\n",
    "      r.onsuccess = function () {\n",
    "        const v = r.result && r.result.v;\n",
    "        if (v) _memCovCache[k] = v;\n",
    "        resolve(v || \"\");\n",
    "      };\n",
    "      r.onerror = function () { resolve(\"\"); };\n",
    "    } catch (_) { resolve(\"\"); }\n",
    "  });\n",
    "}\n",
    "\n",
    "async function idbPutCover(k, dataUrl) {\n",
    "  _memCovCache[k] = dataUrl;\n",
    "  const db = await openCovDb();\n",
    "  if (!db) return;\n",
    "  try {\n",
    "    const tx = db.transaction(IDB_STORE, \"readwrite\");\n",
    "    tx.objectStore(IDB_STORE).put({ k: k, v: dataUrl, ts: Date.now() });\n",
    "  } catch (_) {}\n",
    "}\n",
    "\n",
    "function compressDataUrlCanvas(dataUrl, maxW) {\n",
    "  return new Promise(function (resolve) {\n",
    "    const img = new Image();\n",
    "    img.onload = function () {\n",
    "      try {\n",
    "        let w = img.width, h = img.height;\n",
    "        if (w > maxW) { h = Math.round(h * (maxW / w)); w = maxW; }\n",
    "        const cv = document.createElement(\"canvas\");\n",
    "        cv.width = w; cv.height = h;\n",
    "        cv.getContext(\"2d\").drawImage(img, 0, 0, w, h);\n",
    "        const out = cv.toDataURL(\"image/webp\", 0.78);\n",
    "        resolve(out && out.indexOf(\"data:image/\") === 0 ? out : dataUrl);\n",
    "      } catch (_) { resolve(dataUrl); }\n",
    "    };\n",
    "    img.onerror = function () { resolve(dataUrl); };\n",
    "    img.src = dataUrl;\n",
    "  });\n",
    "}\n",
    "\n",
    "function _proxyFetchAndCache(imgEl, url, ck) {\n",
    "  if (_inflightCov[ck]) return;\n",
    "  _inflightCov[ck] = true;\n",
    "  google.script.run.withSuccessHandler(function (r) {\n",
    "    delete _inflightCov[ck];\n",
    "    if (r && r.ok && r.data_url) {\n",
    "      compressDataUrlCanvas(r.data_url, 260).then(function (slim) {\n",
    "        idbPutCover(ck, slim);\n",
    "        imgEl.onerror = null;\n",
    "        imgEl.src = slim;\n",
    "        imgEl.classList.add(\"loaded\");\n",
    "      });\n",
    "    } else {\n",
    "      imgEl.classList.remove(\"loaded\");\n",
    "      imgEl.style.display = \"none\";\n",
    "    }\n",
    "  }).withFailureHandler(function () {\n",
    "    delete _inflightCov[ck];\n",
    "    imgEl.classList.remove(\"loaded\");\n",
    "    imgEl.style.display = \"none\";\n",
    "  }).mobileProxyCover(url);\n",
    "}\n",
    "\n",
    "function loadCoverIntoImg(imgEl, url, cacheKey) {\n",
    "  if (!imgEl || !url) return;\n",
    "  const ck = cacheKey || url;\n",
    "  idbGetCover(ck).then(function (cached) {\n",
    "    if (cached) {\n",
    "      imgEl.src = cached;\n",
    "      imgEl.classList.add(\"loaded\");\n",
    "      return;\n",
    "    }\n",
    "    imgEl.referrerPolicy = \"no-referrer\";\n",
    "    imgEl.onload = function () { imgEl.classList.add(\"loaded\"); };\n",
    "    imgEl.onerror = function () { _proxyFetchAndCache(imgEl, url, ck); };\n",
    "    imgEl.src = url;\n",
    "  });\n",
    "}\n",
    "\n",
    "// ==================== 快照同步與主題設定 ====================\n",
    "function applySnapToMem(snap) {\n",
    "  if (!snap || typeof snap !== \"object\") return;\n",
    "  _offlineSnap = snap;\n",
    "  _purData = Array.isArray(snap.purchased) ? snap.purchased : [];\n",
    "  _wlData = {\n",
    "    physical: Array.isArray(snap.physical) ? snap.physical : [],\n",
    "    ebook: Array.isArray(snap.ebook) ? snap.ebook : []\n",
    "  };\n",
    "  _trackedData = Array.isArray(snap.tracked) ? snap.tracked : [];\n",
    "  _personsData = Array.isArray(snap.persons) ? snap.persons : [];\n",
    "  _circlesData = Array.isArray(snap.doujin_circles) ? snap.doujin_circles : [];\n",
    "  _pubSigsData = Array.isArray(snap.signatures_public) ? snap.signatures_public : [];\n",
    "  _hasPrivatePin = !!snap.has_private_pin;\n",
    "  _seriesStatuses = snap.series_statuses || {};\n",
    "  _bookCatOv = snap.book_category_overrides || {};\n",
    "  _seriesCatOv = snap.series_category_overrides || {};\n",
    "  _customShelfCats = Array.isArray(snap.custom_shelf_categories) ? snap.custom_shelf_categories : [];\n",
    "  _seriesCovOv = snap.series_cover_overrides || {};\n",
    "  if (snap.doujin_affix_rules) _djAffixRules = snap.doujin_affix_rules;\n",
    "  if (snap.commercial_affix_rules) _commAffixRules = snap.commercial_affix_rules;\n",
    "  if (snap.shelf_prefs && typeof snap.shelf_prefs === \"object\") {\n",
    "    const followDk = (localStorage.getItem(\"bt_mob_follow_desktop_v1\") !== \"0\");\n",
    "    if ((followDk || !localStorage.getItem(\"bt_mob_shelf_style_v1\")) && snap.shelf_prefs.shelf_style) _mShelfStyle = snap.shelf_prefs.shelf_style;\n",
    "    if ((followDk || !localStorage.getItem(\"bt_mob_shelf_density_v1\")) && snap.shelf_prefs.card_density) _mShelfDensity = snap.shelf_prefs.card_density;\n",
    "    if ((followDk || !localStorage.getItem(\"bt_mob_shelf_fit_v1\")) && snap.shelf_prefs.cover_fit) _mShelfCoverFit = snap.shelf_prefs.cover_fit;\n",
    "  }\n",
    "  if (snap.ui_prefs && typeof snap.ui_prefs === \"object\") {\n",
    "    if (snap.ui_prefs.sponsor_badge_style) {\n",
    "      _mSponsorBadgeStyle = String(snap.ui_prefs.sponsor_badge_style || \"royal\").trim().toLowerCase();\n",
    "      try { localStorage.setItem(\"bt_mobile_sup_style_v1\", _mSponsorBadgeStyle); } catch (_) {}\n",
    "    }\n",
    "    const followDk = (localStorage.getItem(\"bt_mob_follow_desktop_v1\") !== \"0\");\n",
    "    if (followDk) {\n",
    "      if (snap.ui_prefs.theme_style && _MOBILE_VALID_STYLES.indexOf(snap.ui_prefs.theme_style) >= 0) {\n",
    "        document.documentElement.setAttribute(\"data-style\", snap.ui_prefs.theme_style);\n",
    "        try { localStorage.setItem(\"bt_mobile_style\", snap.ui_prefs.theme_style); } catch (_) {}\n",
    "      }\n",
    "      if (snap.ui_prefs.theme_mode === \"light\") {\n",
    "        document.documentElement.setAttribute(\"data-theme\", \"light\");\n",
    "        try { localStorage.setItem(\"bt_mobile_theme\", \"light\"); } catch (_) {}\n",
    "      } else if (snap.ui_prefs.theme_mode === \"dark\") {\n",
    "        document.documentElement.removeAttribute(\"data-theme\");\n",
    "        try { localStorage.setItem(\"bt_mobile_theme\", \"dark\"); } catch (_) {}\n",
    "      }\n",
    "    }\n",
    "  }\n",
    "  _applyMobileRulesManifest(snap.rules_manifest, snap.ignored_persons);\n",
    "  _nbSnap = snap.newbooks_snap || null;\n",
    "}\n",
    "\n",
    "function saveOfflineSnap(snap) {\n",
    "  if (!snap) return;\n",
    "  snap.synced_ts = Date.now();\n",
    "  // 雙重保險：確保任何私密簽名絕不會被存進 localStorage\n",
    "  delete snap.signatures_private;\n",
    "  applySnapToMem(snap);\n",
    "  try { localStorage.setItem(OFFLINE_KEY, JSON.stringify(snap)); } catch (_) {}\n",
    "  updateOfflineBar();\n",
    "}\n",
    "\n",
    "function updateOfflineBar(customMsg) {\n",
    "  const dot = document.getElementById(\"m-sync-dot\");\n",
    "  const bar = document.getElementById(\"m-offline-bar\");\n",
    "  if (dot) {\n",
    "    dot.className = \"m-sync-dot\" + (_isSyncing ? \" busy\" : (!navigator.onLine ? \" off\" : \"\"));\n",
    "  }\n",
    "  if (bar) {\n",
    "    if (customMsg) { bar.textContent = customMsg; return; }\n",
    "    if (!_offlineSnap) { bar.textContent = \"尚未同步書單\"; return; }\n",
    "    bar.textContent = \"已購 \" + _purData.length + \"・待購 \" + (_wlData.physical.length + _wlData.ebook.length) + \"・v#\" + (_offlineSnap.revision || 1);\n",
    "  }\n",
    "}\n",
    "\n",
    "function syncOfflineCache(forceFull, onDone, showNotify) {\n",
    "  if (_isSyncing) return;\n",
    "  _isSyncing = true;\n",
    "  updateOfflineBar(\"⏳ 同步雲端中...\");\n",
    "  const localRev = (_offlineSnap && _offlineSnap.revision) ? _offlineSnap.revision : 0;\n",
    "  google.script.run.withSuccessHandler(function (r) {\n",
    "    _isSyncing = false;\n",
    "    if (r && r.ok && r.unchanged) {\n",
    "      if (_offlineSnap) {\n",
    "        _offlineSnap.synced_ts = Date.now();\n",
    "        try { localStorage.setItem(OFFLINE_KEY, JSON.stringify(_offlineSnap)); } catch (_) {}\n",
    "      }\n",
    "      updateOfflineBar();\n",
    "      if (typeof onDone === \"function\") onDone(true);\n",
    "      if (showNotify) showToast(\"✅ 雲端無新變動（v#\" + (r.revision || localRev) + \"），沿用離線快取！\");\n",
    "      return;\n",
    "    }\n",
    "    if (r && r.ok) {\n",
    "      const savedScrollY = window.scrollY || 0;\n",
    "      saveOfflineSnap(r);\n",
    "      if (_mTab === \"pur\") renderMobilePurchased();\n",
    "      if (_mTab === \"wl\") renderMobileWishlists();\n",
    "      if (_mTab === \"col\") renderMobileCollection();\n",
    "      if (_mTab === \"more\") renderMobileMore();\n",
    "      if (savedScrollY > 0) {\n",
    "        requestAnimationFrame(function () { window.scrollTo(0, savedScrollY); });\n",
    "      }\n",
    "      if (typeof onDone === \"function\") onDone(true);\n",
    "      if (showNotify) showToast(\"✅ 已同步書單（已購 \" + _purData.length + \"・公開簽名 \" + _pubSigsData.length + \"）\");\n",
    "    } else {\n",
    "      updateOfflineBar(\"⚠️ 同步失敗\");\n",
    "      if (typeof onDone === \"function\") onDone(false);\n",
    "    }\n",
    "  }).withFailureHandler(function () {\n",
    "    _isSyncing = false;\n",
    "    updateOfflineBar(_offlineSnap ? \"✈️ 離線快查模式\" : \"❌ 連線失敗\");\n",
    "    if (typeof onDone === \"function\") onDone(false);\n",
    "  }).mobileCheckAndSync(localRev, !!forceFull);\n",
    "}\n",
    "\n",
    "// ==================== 1B 隱私開關（PIN 即時解鎖私密簽名，絕不落盤） ====================\n",
    "function updatePrivacyUiBadges() {\n",
    "  const txt = _privUnlocked ? (\"🔒 私密(\" + _privSigMem.length + \")\") : \"🛡️ 公開\";\n",
    "  const topBtn = document.getElementById(\"m-priv-pill\");\n",
    "  if (topBtn) {\n",
    "    topBtn.textContent = txt;\n",
    "    topBtn.className = \"m-icon-btn\" + (_privUnlocked ? \" priv-on\" : \"\");\n",
    "  }\n",
    "  const colBtn = document.getElementById(\"mcol-priv-btn\");\n",
    "  if (colBtn) {\n",
    "    colBtn.textContent = txt;\n",
    "    colBtn.className = \"btn btn-sm \" + (_privUnlocked ? \"btn-amber\" : \"btn-gray\");\n",
    "  }\n",
    "}\n",
    "\n",
    "function lockMobilePrivacy(silent) {\n",
    "  _privUnlocked = false;\n",
    "  _privSigMem = [];\n",
    "  updatePrivacyUiBadges();\n",
    "  if (_mTab === \"col\") renderMobileCollection();\n",
    "  if (!silent) showToast(\"🛡️ 已切回公開展示模式並清空私密記憶體\");\n",
    "}\n",
    "\n",
    "function toggleMobilePrivacy() {\n",
    "  if (_privUnlocked) {\n",
    "    lockMobilePrivacy(false);\n",
    "    return;\n",
    "  }\n",
    "  openPrivacyPinSheet();\n",
    "}\n",
    "\n",
    "function openPrivacyPinSheet() {\n",
    "  if (!_hasPrivatePin) {\n",
    "    openSheet(\"🔐 首次設定私密查詢 PIN 碼\",\n",
    "      \"<p class='meta' style='margin-top:0;'>為了確保在外使用時他人無法誤看「🔒 不可公開」簽名，請設定一組 <strong>4～8 位 PIN 碼</strong>（雲端僅存 SHA-256 雜湊，且私密簽名絕不寫入手機快取，關頁即清）。</p>\" +\n",
    "      \"<label class='flbl'>設定新 PIN 碼（4～8 位數字或英數）</label>\" +\n",
    "      \"<input id='m-pin-new' type='password' inputmode='numeric' maxlength='8' placeholder='例如 4～6 位數字' />\" +\n",
    "      \"<label class='flbl'>再次輸入確認</label>\" +\n",
    "      \"<input id='m-pin-confirm' type='password' inputmode='numeric' maxlength='8' placeholder='再輸入一次' />\" +\n",
    "      \"<button type='button' class='btn btn-pri' style='width:100%;' onclick='submitSetPrivatePin(false)'>🔐 建立 PIN 碼並解鎖本次查詢</button>\"\n",
    "    );\n",
    "    return;\n",
    "  }\n",
    "  openSheet(\"🔒 輸入 PIN 碼檢視私密簽名\",\n",
    "    \"<p class='meta' style='margin-top:0;'>解鎖後僅暫存於本次頁面記憶體（不寫入快取），隨時可點頂部開關一鍵切回「🛡️ 公開」模式。</p>\" +\n",
    "    \"<label class='flbl'>私密查詢 PIN 碼</label>\" +\n",
    "    \"<input id='m-pin-input' type='password' inputmode='numeric' maxlength='8' placeholder='輸入 4～8 位 PIN 碼' onkeydown=\\\"if(event.key==='Enter')submitUnlockPrivatePin()\\\" />\" +\n",
    "    \"<button type='button' id='btn-pin-unlock' class='btn btn-amber' style='width:100%;' onclick='submitUnlockPrivatePin()'>🔓 驗證並載入私密簽名</button>\"\n",
    "  );\n",
    "  setTimeout(function () { const el = document.getElementById(\"m-pin-input\"); if (el) el.focus(); }, 60);\n",
    "}\n",
    "\n",
    "function submitSetPrivatePin(isChange) {\n",
    "  const cur = isChange ? String((document.getElementById(\"m-pin-cur\") && document.getElementById(\"m-pin-cur\").value) || \"\").trim() : \"\";\n",
    "  const p1 = String((document.getElementById(\"m-pin-new\") && document.getElementById(\"m-pin-new\").value) || \"\").trim();\n",
    "  const p2 = String((document.getElementById(\"m-pin-confirm\") && document.getElementById(\"m-pin-confirm\").value) || \"\").trim();\n",
    "  if (p1.length < 4 || p1.length > 8) return showToast(\"PIN 碼須為 4～8 位\", true);\n",
    "  if (p1 !== p2) return showToast(\"兩次輸入的 PIN 碼不一致\", true);\n",
    "  google.script.run.withSuccessHandler(function (r) {\n",
    "    if (r && r.ok) {\n",
    "      _hasPrivatePin = true;\n",
    "      if (_offlineSnap) { _offlineSnap.has_private_pin = true; try { localStorage.setItem(OFFLINE_KEY, JSON.stringify(_offlineSnap)); } catch (_) {} }\n",
    "      showToast(\"✅ PIN 碼設定完成，正在解鎖私密簽名...\");\n",
    "      _fetchPrivateWithPin(p1);\n",
    "    } else {\n",
    "      showToast((r && r.error) || \"設定失敗\", true);\n",
    "    }\n",
    "  }).withFailureHandler(function (e) { showToast(\"設定失敗：\" + e, true); }).mobileSetPrivatePin(p1, cur);\n",
    "}\n",
    "\n",
    "function submitUnlockPrivatePin() {\n",
    "  const pin = String((document.getElementById(\"m-pin-input\") && document.getElementById(\"m-pin-input\").value) || \"\").trim();\n",
    "  if (!pin) return showToast(\"請輸入 PIN 碼\", true);\n",
    "  const btn = document.getElementById(\"btn-pin-unlock\");\n",
    "  if (btn) { btn.disabled = true; btn.textContent = \"⏳ 驗證中...\"; }\n",
    "  _fetchPrivateWithPin(pin, function () {\n",
    "    if (btn) { btn.disabled = false; btn.textContent = \"🔓 驗證並載入私密簽名\"; }\n",
    "  });\n",
    "}\n",
    "\n",
    "function _fetchPrivateWithPin(pin, onFinally) {\n",
    "  google.script.run.withSuccessHandler(function (r) {\n",
    "    if (typeof onFinally === \"function\") onFinally();\n",
    "    if (r && r.ok) {\n",
    "      _privSigMem = Array.isArray(r.items) ? r.items : [];\n",
    "      _privUnlocked = true;\n",
    "      updatePrivacyUiBadges();\n",
    "      closeSheet();\n",
    "      if (_mTab === \"col\") renderMobileCollection();\n",
    "      showToast(\"🔓 已載入 \" + _privSigMem.length + \" 筆私密簽名（僅暫存本次記憶體）\");\n",
    "    } else if (r && r.needs_setup) {\n",
    "      _hasPrivatePin = false;\n",
    "      openPrivacyPinSheet();\n",
    "    } else {\n",
    "      showToast((r && r.error) || \"PIN 碼驗證失敗\", true);\n",
    "    }\n",
    "  }).withFailureHandler(function (e) {\n",
    "    if (typeof onFinally === \"function\") onFinally();\n",
    "    showToast(\"驗證失敗：\" + e, true);\n",
    "  }).mobileFetchPrivateSignatures(pin);\n",
    "}\n",
    "\n",
    "// ==================== 分頁切換與設定抽屜 ====================\n",
    "function switchMobileTab(t) {\n",
    "  _mTab = t;\n",
    "  [\"pur\", \"scan\", \"wl\", \"col\", \"more\"].forEach(function (k) {\n",
    "    const b = document.getElementById(\"mtab-\" + k);\n",
    "    const p = document.getElementById(\"mpanel-\" + k);\n",
    "    if (b) b.className = \"bnav-btn\" + (t === k ? \" on\" : \"\");\n",
    "    if (p) p.style.display = (t === k ? \"block\" : \"none\");\n",
    "  });\n",
    "  updateBasketBar();\n",
    "  if (t === \"pur\") renderMobilePurchased();\n",
    "  if (t === \"wl\") renderMobileWishlists();\n",
    "  if (t === \"col\") renderMobileCollection();\n",
    "  if (t === \"more\") renderMobileMore();\n",
    "}\n",
    "\n",
    "const _MOBILE_VALID_STYLES = [\"eslite\", \"linear\", \"bookwalker\", \"gallery\", \"soft_mist\", \"warm_paper\", \"kyoto_moss\", \"midnight_study\", \"vintage_library\", \"sakura_washi\", \"cyber_neon\"];\n",
    "const _MOBILE_THEME_CARDS = [\n",
    "  { id: \"soft_mist\", name: \"🌊 霧灰藍\", sw: [\"#f2f4f7\", \"#3b5b8c\", \"#0f1520\"] },\n",
    "  { id: \"eslite\", name: \"🏛️ 誠品書店\", sw: [\"#f6f3ec\", \"#935f1a\", \"#11100f\"] },\n",
    "  { id: \"warm_paper\", name: \"📜 溫潤紙感\", sw: [\"#f7f4ee\", \"#a85030\", \"#171412\"] },\n",
    "  { id: \"kyoto_moss\", name: \"🍵 京都松綠\", sw: [\"#fafafa\", \"#2f5d50\", \"#0e1512\"] },\n",
    "  { id: \"midnight_study\", name: \"🕯️ 深夜書房\", sw: [\"#14161a\", \"#d9a05b\", \"#f3f1ec\"] },\n",
    "  { id: \"vintage_library\", name: \"🏰 復古圖書館\", sw: [\"#16110e\", \"#c99a45\", \"#7a2e2e\"] },\n",
    "  { id: \"sakura_washi\", name: \"🌸 櫻花和紙\", sw: [\"#fdf7f9\", \"#b8336a\", \"#171118\"] },\n",
    "  { id: \"cyber_neon\", name: \"⚡ 賽博霓虹\", sw: [\"#080a14\", \"#00d4ee\", \"#f43f9e\"] },\n",
    "  { id: \"linear\", name: \"⬛ Linear\", sw: [\"#0a0b0e\", \"#5e6ad2\", \"#f7f8fa\"] },\n",
    "  { id: \"bookwalker\", name: \"🛍️ 書城電商\", sw: [\"#f3f8fc\", \"#0068d9\", \"#0b111c\"] },\n",
    "  { id: \"gallery\", name: \"🌸 和風畫廊\", sw: [\"#120f17\", \"#f472b6\", \"#fdf7fa\"] }\n",
    "];\n",
    "function setMobileThemeStyle(st, fromManual) {\n",
    "  const v = _MOBILE_VALID_STYLES.indexOf(st) >= 0 ? st : \"eslite\";\n",
    "  document.documentElement.setAttribute(\"data-style\", v);\n",
    "  try {\n",
    "    localStorage.setItem(\"bt_mobile_style\", v);\n",
    "    if (fromManual) localStorage.setItem(\"bt_mob_follow_desktop_v1\", \"0\");\n",
    "  } catch (_) {}\n",
    "  if (fromManual) openSettingsSheet();\n",
    "}\n",
    "\n",
    "function toggleMobileFollowDesktop() {\n",
    "  const cur = (localStorage.getItem(\"bt_mob_follow_desktop_v1\") !== \"0\");\n",
    "  const next = !cur;\n",
    "  try { localStorage.setItem(\"bt_mob_follow_desktop_v1\", next ? \"1\" : \"0\"); } catch (_) {}\n",
    "  if (next && _offlineSnap && _offlineSnap.ui_prefs) {\n",
    "    applySnapToMem(_offlineSnap);\n",
    "    showToast(\"☁️ 已開啟跟隨電腦端風格與書架設定\");\n",
    "  } else {\n",
    "    showToast(next ? \"☁️ 已開啟自動跟隨電腦端風格\" : \"📱 已切換為手機獨立自訂風格\");\n",
    "  }\n",
    "  if (_mTab === \"pur\") renderMobilePurchased();\n",
    "  openSettingsSheet();\n",
    "}\n",
    "\n",
    "function setMobileThemeModeDirect(mode) {\n",
    "  const isLight = (mode === \"light\");\n",
    "  if (isLight) {\n",
    "    document.documentElement.setAttribute(\"data-theme\", \"light\");\n",
    "    try { localStorage.setItem(\"bt_mobile_theme\", \"light\"); } catch (_) {}\n",
    "  } else {\n",
    "    document.documentElement.removeAttribute(\"data-theme\");\n",
    "    try { localStorage.setItem(\"bt_mobile_theme\", \"dark\"); } catch (_) {}\n",
    "  }\n",
    "  try { localStorage.setItem(\"bt_mob_follow_desktop_v1\", \"0\"); } catch (_) {}\n",
    "  openSettingsSheet();\n",
    "}\n",
    "\n",
    "function toggleMobileDarkLight() {\n",
    "  const isL = document.documentElement.getAttribute(\"data-theme\") === \"light\";\n",
    "  setMobileThemeModeDirect(isL ? \"dark\" : \"light\");\n",
    "}\n",
    "\n",
    "function openSettingsSheet() {\n",
    "  const curStyle = document.documentElement.getAttribute(\"data-style\") || \"eslite\";\n",
    "  const isL = document.documentElement.getAttribute(\"data-theme\") === \"light\";\n",
    "  const followDk = (localStorage.getItem(\"bt_mob_follow_desktop_v1\") !== \"0\");\n",
    "  const themeGridHtml = \"<div class='m-theme-grid'>\" + _MOBILE_THEME_CARDS.map(function (th) {\n",
    "    const sw = th.sw.map(function (c) { return \"<span class='m-swatch' style='background:\" + c + \";'></span>\"; }).join(\"\");\n",
    "    return \"<button type='button' class='m-theme-card\" + (curStyle === th.id ? \" on\" : \"\") + \"' onclick=\\\"setMobileThemeStyle('\" + th.id + \"',true)\\\">\" +\n",
    "      \"<strong style='font-size:.78rem;'>\" + esc(th.name) + \"</strong>\" +\n",
    "      \"<span class='m-swatches'>\" + sw + \"</span></button>\";\n",
    "  }).join(\"\") + \"</div>\";\n",
    "  openSheet(\"⚙️ 外觀風格與系統設定\",\n",
    "    \"<div class='item' style='margin-top:0;margin-bottom:10px;display:flex;align-items:center;justify-content:space-between;gap:8px;'>\" +\n",
    "      \"<div><strong style='font-size:.82rem;'>☁️ 自動跟隨電腦端風格</strong><div class='meta' style='margin-top:1px;'>電腦切換主題或深淺時，同步後手機自動跟上</div></div>\" +\n",
    "      \"<button type='button' class='btn btn-sm \" + (followDk ? \"btn-pri\" : \"btn-gray\") + \"' style='min-height:36px;flex-shrink:0;' onclick='toggleMobileFollowDesktop()'>\" + (followDk ? \"已開啟\" : \"手機自訂\") + \"</button>\" +\n",
    "    \"</div>\" +\n",
    "    \"<div class='m-sheet-grid'>\" +\n",
    "      \"<button type='button' class='m-sheet-btn\" + (!isL ? \" on\" : \"\") + \"' onclick=\\\"setMobileThemeModeDirect('dark')\\\">🌙 深色模式</button>\" +\n",
    "      \"<button type='button' class='m-sheet-btn\" + (isL ? \" on\" : \"\") + \"' onclick=\\\"setMobileThemeModeDirect('light')\\\">☀️ 淺色模式</button>\" +\n",
    "    \"</div>\" +\n",
    "    \"<label class='flbl'>🎨 11 套旗艦風格主題（點擊色票即時預覽）</label>\" +\n",
    "    themeGridHtml +\n",
    "    \"<select id='m-style-sel' style='display:none;' onchange='setMobileThemeStyle(this.value,true)'>\" +\n",
    "      _MOBILE_THEME_CARDS.map(function (th) {\n",
    "        return \"<option value='\" + th.id + \"'\" + (curStyle === th.id ? \" selected\" : \"\") + \">\" + esc(th.name) + \"</option>\";\n",
    "      }).join(\"\") +\n",
    "    \"</select>\" +\n",
    "    \"<label class='flbl'>💾 本機封面快取上限（MB）</label>\" +\n",
    "    \"<input id='m-cov-maxmb' type='number' min='10' max='500' value='\" + esc(localStorage.getItem(\"bt_mob_cov_maxmb\") || \"80\") + \"' onchange=\\\"try{localStorage.setItem('bt_mob_cov_maxmb',this.value||'80');}catch(_){}\\\" />\" +\n",
    "    \"<div class='stack'>\" +\n",
    "      \"<button type='button' class='btn btn-gray' style='min-height:42px;' onclick=\\\"_showCovers=!_showCovers;try{localStorage.setItem(COV_SHOW_KEY,_showCovers?'1':'0');}catch(_){} showToast(_showCovers?'🖼️ 已開啟書架封面':'🚫 已隱藏書架封面'); if(_mTab==='pur')renderMobilePurchased(); openSettingsSheet();\\\">\" + (_showCovers ? \"🖼️ 書架封面：開啟中（點此關閉）\" : \"🖼️ 書架封面：關閉中（點此開啟）\") + \"</button>\" +\n",
    "      \"<button type='button' class='btn btn-amber' onclick='openPrivacyPinSheet()'>\" + (_hasPrivatePin ? \"🔐 檢視／解鎖私密簽名（PIN）\" : \"🔐 設定私密簽名查詢 PIN 碼\") + \"</button>\" +\n",
    "      (_hasPrivatePin ? \"<button type='button' class='btn btn-gray' onclick='openChangePinSheet()'>🔑 變更私密 PIN 碼</button>\" : \"\") +\n",
    "      \"<button type='button' class='btn btn-blue' onclick='closeSheet();syncOfflineCache(true,null,true)'>☁️ 強制從 Google 試算表全量重新同步</button>\" +\n",
    "    \"</div>\" +\n",
    "    \"<div class='meta' style='margin-top:10px;text-align:center;'>上次同步：\" + esc((_offlineSnap && _offlineSnap.synced_at) || \"尚未同步\") + \"｜已購 \" + _purData.length + \"・待購 \" + (_wlData.physical.length + _wlData.ebook.length) + \"・創作人 \" + _personsData.length + \"・公開簽名 \" + _pubSigsData.length + \"</div>\"\n",
    "  );\n",
    "}\n",
    "\n",
    "function openChangePinSheet() {\n",
    "  openSheet(\"🔑 變更私密 PIN 碼\",\n",
    "    \"<label class='flbl'>目前 PIN 碼</label><input id='m-pin-cur' type='password' inputmode='numeric' maxlength='8' />\" +\n",
    "    \"<label class='flbl'>新 PIN 碼（4～8 位）</label><input id='m-pin-new' type='password' inputmode='numeric' maxlength='8' />\" +\n",
    "    \"<label class='flbl'>確認新 PIN 碼</label><input id='m-pin-confirm' type='password' inputmode='numeric' maxlength='8' />\" +\n",
    "    \"<button type='button' class='btn btn-pri' style='width:100%;' onclick='submitSetPrivatePin(true)'>💾 儲存新 PIN 碼</button>\"\n",
    "  );\n",
    "}\n",
    "\n",
    "// ==================== 統一手機端滾輪自動展開引擎（與電腦端對齊） ====================\n",
    "const _mobAutoObservers = {};\n",
    "function setupMobileAutoLoad(key, sentinelEl, onLoadMore) {\n",
    "  if (_mobAutoObservers[key]) {\n",
    "    try { _mobAutoObservers[key].disconnect(); } catch (_) {}\n",
    "    delete _mobAutoObservers[key];\n",
    "  }\n",
    "  if (!sentinelEl || typeof IntersectionObserver === \"undefined\") return;\n",
    "  let fired = false;\n",
    "  const obs = new IntersectionObserver(function (entries) {\n",
    "    if (fired) return;\n",
    "    for (let i = 0; i < entries.length; i++) {\n",
    "      if (entries[i].isIntersecting) {\n",
    "        fired = true;\n",
    "        obs.disconnect();\n",
    "        delete _mobAutoObservers[key];\n",
    "        requestAnimationFrame(function () { onLoadMore(); });\n",
    "        break;\n",
    "      }\n",
    "    }\n",
    "  }, { root: null, rootMargin: \"280px 0px\", threshold: 0.01 });\n",
    "  obs.observe(sentinelEl);\n",
    "  _mobAutoObservers[key] = obs;\n",
    "}\n",
    "\n",
    "// =========================================================================\n",
    "// BookTracker Mobile v5.0.24 — views/scan.js\n",
    "// 條碼掃描（ZXing WASM + BarcodeDetector）、台灣 IP 雙源直查 + GAS 查書、\n",
    "// 候選比對與一鍵入庫表單\n",
    "// =========================================================================\n",
    "\n",
    "let _lastCandidates = [];\n",
    "let _lastSearchQuery = \"\";\n",
    "let _lastMatchedItems = [];\n",
    "\n",
    "function normalizeIsbnMob(v) {\n",
    "  return String(v || \"\").replace(/[^0-9Xx]/g, \"\").toUpperCase();\n",
    "}\n",
    "\n",
    "function isValidIsbn13(s) {\n",
    "  if (!/^(978|979)\\d{10}$/.test(s)) return false;\n",
    "  let sum = 0;\n",
    "  for (let i = 0; i < 12; i++) sum += parseInt(s[i], 10) * (i % 2 === 0 ? 1 : 3);\n",
    "  return ((10 - (sum % 10)) % 10) === parseInt(s[12], 10);\n",
    "}\n",
    "\n",
    "function pickBestIsbn(rawList) {\n",
    "  const cands = (rawList || []).map(function (x) { return normalizeIsbnMob(x); }).filter(Boolean);\n",
    "  for (let i = 0; i < cands.length; i++) if (isValidIsbn13(cands[i])) return cands[i];\n",
    "  for (let j = 0; j < cands.length; j++) if (/^(978|979)\\d{10}$/.test(cands[j])) return cands[j];\n",
    "  for (let k = 0; k < cands.length; k++) if (/^\\d{10,13}$/.test(cands[k])) return cands[k];\n",
    "  return cands[0] || \"\";\n",
    "}\n",
    "\n",
    "async function onPhotoPicked(ev, targetTab) {\n",
    "  const inputEl = (ev && ev.target) ? ev.target : ev;\n",
    "  const file = inputEl && inputEl.files && inputEl.files[0];\n",
    "  if (!file) return;\n",
    "  setStatus(\"📷 正在辨識照片中的書籍條碼…\", \"info\");\n",
    "  const found = [];\n",
    "  try {\n",
    "    if (typeof BarcodeDetector !== \"undefined\") {\n",
    "      try {\n",
    "        const bmp = await createImageBitmap(file);\n",
    "        const det = new BarcodeDetector({ formats: [\"ean_13\", \"ean_8\", \"code_128\", \"upc_a\", \"qr_code\"] });\n",
    "        const res = await det.detect(bmp);\n",
    "        (res || []).forEach(function (r) { if (r && r.rawValue) found.push(r.rawValue); });\n",
    "        if (bmp && bmp.close) bmp.close();\n",
    "      } catch (_) {}\n",
    "    }\n",
    "    if (!found.length && window.ZXingWASM && typeof window.ZXingWASM.readBarcodesFromImageFile === \"function\") {\n",
    "      try {\n",
    "        const zres = await window.ZXingWASM.readBarcodesFromImageFile(file, {\n",
    "          tryHarder: true,\n",
    "          formats: [\"EAN-13\", \"EAN-8\", \"Code128\", \"UPC-A\"]\n",
    "        });\n",
    "        (zres || []).forEach(function (r) { if (r && r.text) found.push(r.text); });\n",
    "      } catch (_) {}\n",
    "    }\n",
    "  } catch (err) {\n",
    "    setStatus(\"條碼辨識失敗：\" + err, \"err\");\n",
    "  } finally {\n",
    "    if (inputEl) inputEl.value = \"\";\n",
    "  }\n",
    "  const best = pickBestIsbn(found);\n",
    "  if (best) {\n",
    "    if (targetTab === \"pur\") {\n",
    "      const pInp = document.getElementById(\"mpur-q\");\n",
    "      if (pInp) pInp.value = best;\n",
    "      resetPurLimitAndRender();\n",
    "      showToast(\"✅ 已掃描條碼篩選書架：\" + best);\n",
    "      return;\n",
    "    }\n",
    "    if (targetTab === \"wl\") {\n",
    "      const wInp = document.getElementById(\"mwl-q\");\n",
    "      if (wInp) wInp.value = best;\n",
    "      renderMobileWishlists();\n",
    "      showToast(\"✅ 已掃描條碼篩選待購：\" + best);\n",
    "      return;\n",
    "    }\n",
    "    const inp = document.getElementById(\"q\");\n",
    "    if (inp) inp.value = best;\n",
    "    setStatus(\"✅ 掃描成功：\" + best + \"，正在比對書庫…\", \"ok\");\n",
    "    doSearch();\n",
    "  } else {\n",
    "    setStatus(\"⚠️ 照片中未偵測到清晰條碼，請靠近對焦重拍或手動輸入 ISBN / 書名。\", \"err\");\n",
    "  }\n",
    "}\n",
    "\n",
    "function localLookup(q) {\n",
    "  const raw = String(q || \"\").trim();\n",
    "  const qIsbn = normalizeIsbnMob(raw);\n",
    "  const isIsbnLike = /^(978|979)\\d{10}$/.test(qIsbn) || /^\\d{10}$/.test(qIsbn);\n",
    "  const hits = [];\n",
    "  function scanArr(arr, bucket, label) {\n",
    "    for (let i = 0; i < (arr || []).length; i++) {\n",
    "      const it = arr[i];\n",
    "      if (!it) continue;\n",
    "      let matched = false;\n",
    "      if (isIsbnLike && it.isbn && normalizeIsbnMob(it.isbn) === qIsbn) {\n",
    "        matched = true;\n",
    "      } else if (!isIsbnLike) {\n",
    "        const hay = [it.title, it.series_name, it.author, it.illustrator, it.circle, it.isbn, it.publisher].join(\" \");\n",
    "        if (localFuzzyHit(raw, hay, it.isbn)) matched = true;\n",
    "      }\n",
    "      if (matched) hits.push({ bucket: bucket, bucketLabel: label, item: it });\n",
    "    }\n",
    "  }\n",
    "  scanArr(_purData, \"purchased\", \"已購書庫\");\n",
    "  scanArr(_wlData.physical, \"physical\", \"實體待購\");\n",
    "  scanArr(_wlData.ebook, \"ebook\", \"電子待購\");\n",
    "  return hits;\n",
    "}\n",
    "\n",
    "function doSearch() {\n",
    "  const inp = document.getElementById(\"q\");\n",
    "  const q = String(inp ? inp.value : \"\").trim();\n",
    "  if (!q) {\n",
    "    showToast(\"請輸入 ISBN、東立書號或書名關鍵字\");\n",
    "    return;\n",
    "  }\n",
    "  _lastSearchQuery = q;\n",
    "  _lastCandidates = [];\n",
    "  const hits = localLookup(q);\n",
    "  _lastMatchedItems = hits;\n",
    "  const box = document.getElementById(\"out\");\n",
    "  if (!box) return;\n",
    "\n",
    "  const autoExt = !(document.getElementById(\"chk-auto-ext\") && !document.getElementById(\"chk-auto-ext\").checked);\n",
    "  if (hits.length > 0) {\n",
    "    setStatus(\"📚 書庫比對完成：找到 \" + hits.length + \" 筆相關紀錄\", \"ok\");\n",
    "    renderRes(q, hits, null, null);\n",
    "  } else if (autoExt) {\n",
    "    setStatus(\"🔍 本機書庫尚未收錄「\" + q + \"」，正在連線 7 大書源查詢…\", \"info\");\n",
    "    box.innerHTML = \"<div class='card'><div class='meta' style='text-align:center;padding:12px 0;'>⏳ 正在查詢誠品／openBD／金石堂／讀冊／國圖／東立…</div></div>\";\n",
    "    doOnlineLookup(q);\n",
    "  } else {\n",
    "    setStatus(\"ℹ️ 本機書庫無此書（已關閉自動連網反查）\", \"info\");\n",
    "    renderRes(q, [], [], []);\n",
    "  }\n",
    "}\n",
    "\n",
    "async function fetchMobileDirectSources(q) {\n",
    "  const raw = String(q || \"\").trim();\n",
    "  const cleanIsbn = normalizeIsbnMob(raw);\n",
    "  const isIsbn = /^(978|979)\\d{10}$/.test(cleanIsbn) || /^\\d{10}$/.test(cleanIsbn);\n",
    "  const out = { candidates: [], diag: [] };\n",
    "\n",
    "  try {\n",
    "    const esUrl = \"https://holmes.eslite.com/v1/search?q=\" + encodeURIComponent(isIsbn ? cleanIsbn : raw) + \"&page_size=8&page_no=1\";\n",
    "    const ctrl1 = typeof AbortController !== \"undefined\" ? new AbortController() : null;\n",
    "    const t1 = ctrl1 ? setTimeout(function () { try { ctrl1.abort(); } catch (_) {} }, 5500) : null;\n",
    "    const r1 = await fetch(esUrl, { signal: ctrl1 ? ctrl1.signal : undefined });\n",
    "    if (t1) clearTimeout(t1);\n",
    "    if (r1.ok) {\n",
    "      const j1 = await r1.json();\n",
    "      const prods = (j1 && (j1.results || j1.products)) || [];\n",
    "      let cnt1 = 0;\n",
    "      prods.forEach(function (p) {\n",
    "        const title = String(p.name || \"\").trim();\n",
    "        if (!title) return;\n",
    "        const isbn = normalizeIsbnMob(p.isbn13 || p.isbn10 || p.isbn || p.ean || \"\");\n",
    "        if (isIsbn && isbn && isbn !== cleanIsbn) return;\n",
    "        let pubDate = \"\";\n",
    "        const rawDt = String(p.publish_time || p.manufacturer_date || p.release_date || \"\");\n",
    "        const mUs = rawDt.match(/^(\\d{1,2})\\/(\\d{1,2})\\/(\\d{4})/);\n",
    "        if (mUs) pubDate = mUs[3] + \"-\" + (\"0\" + mUs[1]).slice(-2) + \"-\" + (\"0\" + mUs[2]).slice(-2);\n",
    "        else if (/^\\d{4}-\\d{2}-\\d{2}/.test(rawDt)) pubDate = rawDt.slice(0, 10);\n",
    "        let img = String(p.product_photo_url || \"\");\n",
    "        if (img && img.indexOf(\"http\") !== 0) img = \"https://s.eslite.com\" + img;\n",
    "        const auVal = Array.isArray(p.authors) ? p.authors.join(\" / \") : String(p.author || p.authors || \"\").trim();\n",
    "        const pubVal = Array.isArray(p.manufacturers) ? (p.manufacturers[0] || \"\") : String(p.manufacturer || p.manufacturers || p.supplier || \"\").trim();\n",
    "        const pidVal = p.id || p.eslite_sn || \"\";\n",
    "        out.candidates.push({\n",
    "          title: title,\n",
    "          author: auVal,\n",
    "          illustrator: Array.isArray(p.painter) ? p.painter.join(\" / \") : String(p.painter || \"\").trim(),\n",
    "          publisher: String(pubVal).trim(),\n",
    "          publish_date: pubDate,\n",
    "          list_price: Number(p.mprice || p.retail_price || p.price || p.final_price || 0) || 0,\n",
    "          sale_price: Number(p.final_price || p.price || 0) || 0,\n",
    "          isbn: isbn || (isIsbn ? cleanIsbn : \"\"),\n",
    "          image_url: img,\n",
    "          url: pidVal ? (\"https://www.eslite.com/product/\" + pidVal) : \"\",\n",
    "          store: \"誠品(手機直連)\"\n",
    "        });\n",
    "        cnt1++;\n",
    "      });\n",
    "      out.diag.push({ source: \"誠品(手機直連)\", ok: true, count: cnt1 });\n",
    "    } else {\n",
    "      out.diag.push({ source: \"誠品(手機直連)\", ok: false, count: 0, note: \"HTTP \" + r1.status });\n",
    "    }\n",
    "  } catch (e1) {\n",
    "    out.diag.push({ source: \"誠品(手機直連)\", ok: false, count: 0, note: (e1 && e1.name === \"AbortError\") ? \"逾時\" : \"CORS/網路\" });\n",
    "  }\n",
    "\n",
    "  if (isIsbn && cleanIsbn.indexOf(\"9784\") === 0) {\n",
    "    try {\n",
    "      const obUrl = \"https://api.openbd.jp/v1/get?isbn=\" + encodeURIComponent(cleanIsbn);\n",
    "      const r2 = await fetch(obUrl);\n",
    "      if (r2.ok) {\n",
    "        const j2 = await r2.json();\n",
    "        const item2 = Array.isArray(j2) && j2[0] && j2[0].summary ? j2[0].summary : null;\n",
    "        if (item2 && item2.title) {\n",
    "          let pd2 = String(item2.pubdate || \"\");\n",
    "          if (/^\\d{8}$/.test(pd2)) pd2 = pd2.slice(0, 4) + \"-\" + pd2.slice(4, 6) + \"-\" + pd2.slice(6, 8);\n",
    "          else if (/^\\d{6}$/.test(pd2)) pd2 = pd2.slice(0, 4) + \"-\" + pd2.slice(4, 6);\n",
    "          out.candidates.push({\n",
    "            title: String(item2.title || \"\").trim(),\n",
    "            author: String(item2.author || \"\").trim(),\n",
    "            illustrator: \"\",\n",
    "            publisher: String(item2.publisher || \"\").trim(),\n",
    "            publish_date: pd2,\n",
    "            list_price: 0,\n",
    "            sale_price: 0,\n",
    "            isbn: cleanIsbn,\n",
    "            image_url: String(item2.cover || \"\").trim(),\n",
    "            url: \"\",\n",
    "            store: \"openBD(手機直連)\"\n",
    "          });\n",
    "          out.diag.push({ source: \"openBD(手機直連)\", ok: true, count: 1 });\n",
    "        } else {\n",
    "          out.diag.push({ source: \"openBD(手機直連)\", ok: true, count: 0 });\n",
    "        }\n",
    "      }\n",
    "    } catch (_) {\n",
    "      out.diag.push({ source: \"openBD(手機直連)\", ok: false, count: 0, note: \"網路異常\" });\n",
    "    }\n",
    "  }\n",
    "  return out;\n",
    "}\n",
    "\n",
    "function _mergeMobileCands(directList, gasList) {\n",
    "  const out = [];\n",
    "  const seen = {};\n",
    "  function pushOne(c) {\n",
    "    if (!c || !c.title) return;\n",
    "    const key = (normalizeIsbnMob(c.isbn) || \"\") + \"|\" + String(c.title).toLowerCase().replace(/\\s+/g, \"\") + \"|\" + String(c.store || \"\");\n",
    "    if (seen[key]) return;\n",
    "    seen[key] = true;\n",
    "    out.push(c);\n",
    "  }\n",
    "  (directList || []).forEach(pushOne);\n",
    "  (gasList || []).forEach(pushOne);\n",
    "  return out;\n",
    "}\n",
    "\n",
    "function _fmtMobileDiag(diagArr) {\n",
    "  if (!Array.isArray(diagArr) || !diagArr.length) return \"\";\n",
    "  return diagArr.map(function (d) {\n",
    "    const name = esc(d.source || d.name || \"來源\");\n",
    "    if (d.count > 0) return \"<span style='color:#16a34a;font-weight:700;'>✓ \" + name + \"(\" + d.count + \")</span>\";\n",
    "    if (d.ok === false || d.error || d.note) return \"<span style='color:var(--m-muted);'>✗ \" + name + (d.note ? \":\" + esc(d.note) : \"\") + \"</span>\";\n",
    "    return \"<span style='color:var(--m-muted);'>· \" + name + \"(0)</span>\";\n",
    "  }).join(\" \");\n",
    "}\n",
    "\n",
    "function doOnlineLookup(q) {\n",
    "  const query = String(q || _lastSearchQuery || \"\").trim();\n",
    "  if (!query) return;\n",
    "  _lastSearchQuery = query;\n",
    "  setStatus(\"🌐 正在平行查詢手機直連與雲端書源…\", \"info\");\n",
    "\n",
    "  const cleanQIsbn = normalizeIsbnMob(query);\n",
    "  const qIsbnArg = (/^(978|979)\\d{10}$/.test(cleanQIsbn) || /^\\d{10}$/.test(cleanQIsbn)) ? cleanQIsbn : \"\";\n",
    "  const directPromise = fetchMobileDirectSources(query).catch(function () { return { candidates: [], diag: [] }; });\n",
    "  const gasPromise = new Promise(function (resolve) {\n",
    "    google.script.run\n",
    "      .withSuccessHandler(function (res) { resolve(res || {}); })\n",
    "      .withFailureHandler(function (err) { resolve({ ok: false, error: String(err), candidates: [], diagnostics: [] }); })\n",
    "      .mobileSearchOnline(query, qIsbnArg);\n",
    "  });\n",
    "\n",
    "  Promise.all([directPromise, gasPromise]).then(function (pair) {\n",
    "    const direct = pair[0] || { candidates: [], diag: [] };\n",
    "    const gasRes = pair[1] || {};\n",
    "    const merged = _mergeMobileCands(direct.candidates, gasRes.candidates || []);\n",
    "    const allDiag = (direct.diag || []).concat(Array.isArray(gasRes.diagnostics) ? gasRes.diagnostics : []);\n",
    "    _lastCandidates = merged;\n",
    "    if (merged.length > 0) setStatus(\"✅ 找到 \" + merged.length + \" 筆線上書目候選，請確認後入庫\", \"ok\");\n",
    "    else setStatus(\"ℹ️ 查無線上書目，可改用博客來網頁查詢或手動建檔\", \"info\");\n",
    "    renderRes(query, _lastMatchedItems, merged, allDiag);\n",
    "  });\n",
    "}\n",
    "\n",
    "function renderEntryCard(hit, idx) {\n",
    "  const it = hit.item || {};\n",
    "  const badgeCls = hit.bucket === \"purchased\" ? \"badge-ok\" : (hit.bucket === \"ebook\" ? \"badge-info\" : \"badge-warn\");\n",
    "  const disp = formatMobileDisplayTitle(it);\n",
    "  const pills = [renderCreatorPillsMob(it.author, \"✍️\"), renderCreatorPillsMob(it.illustrator, \"🎨\"), renderCreatorPillsMob(it.circle, \"🎪\")].filter(Boolean).join(\" \");\n",
    "  const metaParts = [];\n",
    "  if (it.publisher) metaParts.push(esc(it.publisher));\n",
    "  if (it.publish_date) metaParts.push(esc(it.publish_date));\n",
    "  if (it.isbn) metaParts.push(\"ISBN \" + esc(it.isbn));\n",
    "  if (it.sale_price || it.list_price) metaParts.push(fmtMobilePrice(it, it.sale_price || it.list_price));\n",
    "\n",
    "  let actions = \"\";\n",
    "  if (hit.bucket === \"physical\" || hit.bucket === \"ebook\") {\n",
    "    actions += \"<button type='button' class='btn btn-pri btn-sm' onclick='markBoughtLocal(\" + idx + \")'>✅ 標記已買</button>\";\n",
    "  }\n",
    "  actions += \"<button type='button' class='btn btn-gray btn-sm' onclick=\\\"openEditBookSheet('\" + escAttr(hit.bucket) + \"','\" + escAttr(it.book_key || it.title) + \"')\\\">✏️ 編輯</button>\";\n",
    "\n",
    "  return \"<div class='card'>\" +\n",
    "    \"<div style='display:flex;gap:6px;flex-wrap:wrap;margin-bottom:4px;'>\" +\n",
    "    \"<span class='tag \" + badgeCls + \"'>\" + esc(hit.bucketLabel) + \"</span>\" +\n",
    "    (disp.isSigned ? \"<span class='tag'>✍️ 簽名</span>\" : \"\") +\n",
    "    (isMobileCompletedBook(it) ? \"<span class='tag'>🏁 完結</span>\" : \"\") +\n",
    "    \"</div>\" +\n",
    "    \"<div style='font-weight:800;font-size:.95rem;word-break:break-word;'>\" + esc(disp.text) + \"</div>\" +\n",
    "    (metaParts.length ? \"<div class='meta' style='margin-top:3px;'>\" + metaParts.join(\" · \") + \"</div>\" : \"\") +\n",
    "    (pills ? \"<div style='margin-top:6px;display:flex;flex-wrap:wrap;gap:4px;'>\" + pills + \"</div>\" : \"\") +\n",
    "    \"<div class='row' style='margin-top:8px;'>\" + actions + \"</div>\" +\n",
    "    \"</div>\";\n",
    "}\n",
    "\n",
    "function renderRes(query, hits, cands, diagArr) {\n",
    "  const box = document.getElementById(\"out\");\n",
    "  if (!box) return;\n",
    "  let html = \"\";\n",
    "  const bklUrl = \"https://search.books.com.tw/search/query/key/\" + encodeURIComponent(query) + \"/cat/all\";\n",
    "\n",
    "  if (hits && hits.length) {\n",
    "    html += \"<div class='row' style='justify-content:space-between;align-items:center;margin:6px 2px;'>\" +\n",
    "      \"<strong style='font-size:.82rem;'>📚 純查表單（0 消耗）命中（\" + hits.length + \"）</strong>\" +\n",
    "      \"<button type='button' class='btn btn-gray btn-sm' onclick=\\\"doOnlineLookup('\" + escAttr(query) + \"')\\\">🌐 連網搜尋 7 大書庫並核對錄入</button></div>\";\n",
    "    for (let i = 0; i < Math.min(hits.length, 30); i++) html += renderEntryCard(hits[i], i);\n",
    "  }\n",
    "\n",
    "  if (cands !== null) {\n",
    "    html += \"<div class='row' style='justify-content:space-between;align-items:center;margin:8px 2px;'>\" +\n",
    "      \"<strong style='font-size:.82rem;'>🌐 線上書源候選（\" + cands.length + \"）</strong>\" +\n",
    "      \"<a class='btn btn-gray btn-sm' href='\" + escAttr(bklUrl) + \"' target='_blank' rel='noopener' style='text-decoration:none;'>🔗 博客來查詢</a></div>\";\n",
    "    if (diagArr && diagArr.length) {\n",
    "      html += \"<div class='card' style='padding:8px 10px;font-size:.72rem;line-height:1.6;'>\" + _fmtMobileDiag(diagArr) + \"</div>\";\n",
    "    }\n",
    "    if (cands.length > 0) {\n",
    "      html += \"<div class='chips' style='margin-bottom:8px;'>\";\n",
    "      cands.slice(0, 8).forEach(function (c, idx) {\n",
    "        html += \"<button type='button' class='chip \" + (idx === 0 ? \"on\" : \"\") + \"' id='cand-chip-\" + idx + \"' onclick='applyCand(\" + idx + \")'>\" +\n",
    "          esc((c.store || \"來源\") + \"：\" + String(c.title || \"\").slice(0, 14)) + \"</button>\";\n",
    "      });\n",
    "      html += \"</div><div id='online-form-wrap'></div>\";\n",
    "    } else {\n",
    "      const gUrl = \"https://www.google.com/search?q=\" + encodeURIComponent(query);\n",
    "      html += \"<div class='card' style='text-align:center;'>\" +\n",
    "        \"<div class='meta' style='margin-bottom:10px;'>查無直接命中的線上書目，可直接開啟博客來或 Google 確認書名，或手動建立書目。</div>\" +\n",
    "        \"<div class='row' style='justify-content:center;'>\" +\n",
    "        \"<a class='btn btn-pri btn-sm' href='\" + escAttr(bklUrl) + \"' target='_blank' rel='noopener' style='text-decoration:none;'>🔗 開啟博客來搜尋</a>\" +\n",
    "        \"<a class='btn btn-blue btn-sm' href='\" + escAttr(gUrl) + \"' target='_blank' rel='noopener' style='text-decoration:none;'>🔎 用 Google 搜尋此條碼／書名</a>\" +\n",
    "        \"<button type='button' class='btn btn-gray btn-sm' onclick=\\\"openManualWithQuery('\" + escAttr(query) + \"')\\\">✍️ 直接手動錄入（保留此條碼／書名・免等連網）</button>\" +\n",
    "        \"</div></div>\";\n",
    "    }\n",
    "  }\n",
    "\n",
    "  box.innerHTML = html;\n",
    "  if (cands && cands.length > 0) fillOnlineForm(cands[0], 0);\n",
    "}\n",
    "\n",
    "function applyCand(idx) {\n",
    "  const c = _lastCandidates[idx];\n",
    "  if (!c) return;\n",
    "  for (let i = 0; i < _lastCandidates.length; i++) {\n",
    "    const el = document.getElementById(\"cand-chip-\" + i);\n",
    "    if (el) el.classList.toggle(\"on\", i === idx);\n",
    "  }\n",
    "  fillOnlineForm(c, idx);\n",
    "}\n",
    "\n",
    "function fillOnlineForm(c) {\n",
    "  const wrap = document.getElementById(\"online-form-wrap\");\n",
    "  if (!wrap) return;\n",
    "  const book = c || {};\n",
    "  const sens = _mSafeMode && isMobileSensitive(book, classifyMobileCat(book, getBookAttrs(book)));\n",
    "  const covHtml = book.image_url\n",
    "    ? \"<div class='m-wl-thumb\" + (sens ? \" blur\" : \"\") + \"' style='width:60px;height:86px;border-radius:8px;'>\" +\n",
    "      \"<img id='mscan-preview-cov' referrerpolicy='no-referrer' alt='' /><span>📘</span></div>\"\n",
    "    : \"\";\n",
    "  const catOpts = [\"<option value=''>自動分類</option>\", \"<option value='manga'>商業漫畫</option>\", \"<option value='novel'>輕小說</option>\", \"<option value='doujin'>同人誌</option>\"];\n",
    "  (_customShelfCats || []).forEach(function (cc) {\n",
    "    const nm = typeof cc === \"string\" ? cc : (cc && cc.name);\n",
    "    if (nm) catOpts.push(\"<option value='\" + escAttr(nm) + \"'>\" + esc(nm) + \"</option>\");\n",
    "  });\n",
    "\n",
    "  wrap.innerHTML = \"<div class='card'>\" +\n",
    "    \"<div class='row' style='align-items:flex-start;margin-bottom:8px;'>\" + covHtml +\n",
    "    \"<div style='flex:1;min-width:0;'><span class='tag'>\" + esc(book.store || \"手動建檔\") + \"</span>\" +\n",
    "    \"<div class='meta' style='margin-top:4px;'>確認欄位無誤後，一鍵加入已購或待購清單</div></div></div>\" +\n",
    "    \"<label class='flbl'>書名 *</label><input id='add-title' value='\" + escAttr(book.title || \"\") + \"' />\" +\n",
    "    \"<div class='row'>\" +\n",
    "    \"<div style='flex:1;'><label class='flbl'>作者</label><input id='add-author' value='\" + escAttr(book.author || \"\") + \"' /></div>\" +\n",
    "    \"<div style='flex:1;'><label class='flbl'>繪師</label><input id='add-illustrator' value='\" + escAttr(book.illustrator || \"\") + \"' /></div>\" +\n",
    "    \"</div>\" +\n",
    "    \"<div style='text-align:right;margin:-4px 0 6px;'><button type='button' class='btn btn-gray btn-sm' onclick='swapMobFields()'>⇄ 互換作者／繪師</button></div>\" +\n",
    "    \"<div class='row'>\" +\n",
    "    \"<div style='flex:1;'><label class='flbl'>出版社／社團</label><input id='add-pub' value='\" + escAttr(book.publisher || \"\") + \"' /></div>\" +\n",
    "    \"<div style='flex:1;'><label class='flbl'>ISBN</label><input id='add-isbn' value='\" + escAttr(book.isbn || \"\") + \"' /></div>\" +\n",
    "    \"</div>\" +\n",
    "    \"<div class='row'>\" +\n",
    "    \"<div style='flex:1;'><label class='flbl'>出版日</label><input id='add-date' value='\" + escAttr(book.publish_date || \"\") + \"' placeholder='YYYY-MM-DD' /></div>\" +\n",
    "    \"<div style='flex:1;'><label class='flbl'>定價</label><input id='add-listp' type='number' value='\" + escAttr(book.list_price || \"\") + \"' /></div>\" +\n",
    "    \"<div style='flex:1;'><label class='flbl'>售價</label><input id='add-salep' type='number' value='\" + escAttr(book.sale_price || book.list_price || \"\") + \"' /></div>\" +\n",
    "    \"</div>\" +\n",
    "    \"<div class='row'>\" +\n",
    "    \"<div style='flex:1;'><label class='flbl'>版本</label><input id='add-ed' value='\" + escAttr(book.edition || \"普通版\") + \"' /></div>\" +\n",
    "    \"<div style='flex:1;'><label class='flbl'>書架分類</label><select id='add-cat'>\" + catOpts.join(\"\") + \"</select></div>\" +\n",
    "    \"</div>\" +\n",
    "    \"<div class='row' style='gap:14px;margin:4px 0 10px;'>\" +\n",
    "    \"<label style='font-size:.82rem;font-weight:700;display:flex;align-items:center;gap:4px;'><input type='checkbox' id='add-signed' style='width:16px;height:16px;margin:0;' /> ✍️ 簽名本</label>\" +\n",
    "    \"<label style='font-size:.82rem;font-weight:700;display:flex;align-items:center;gap:4px;'><input type='checkbox' id='add-completed' style='width:16px;height:16px;margin:0;' /> 🏁 完結卷</label>\" +\n",
    "    \"</div>\" +\n",
    "    \"<input type='hidden' id='add-img' value='\" + escAttr(book.image_url || \"\") + \"' />\" +\n",
    "    \"<input type='hidden' id='add-url' value='\" + escAttr(book.url || \"\") + \"' />\" +\n",
    "    \"<input type='hidden' id='add-store' value='\" + escAttr(book.store || \"手機入庫\") + \"' />\" +\n",
    "    \"<div class='row'>\" +\n",
    "    \"<button type='button' class='btn btn-pri' style='flex:1;' onclick=\\\"quickCommit('purchased')\\\">✅ 加入已購</button>\" +\n",
    "    \"<button type='button' class='btn btn-blue' style='flex:1;' onclick=\\\"quickCommit('physical')\\\">🛒 實體待購</button>\" +\n",
    "    \"<button type='button' class='btn btn-teal' style='flex:1;' onclick=\\\"quickCommit('ebook')\\\">📱 電子待購</button>\" +\n",
    "    \"</div></div>\";\n",
    "  if (book.image_url) {\n",
    "    const pvImg = document.getElementById(\"mscan-preview-cov\");\n",
    "    if (pvImg) loadCoverIntoImg(pvImg, book.image_url, \"scan_\" + (book.isbn || book.title || book.image_url));\n",
    "  }\n",
    "}\n",
    "\n",
    "function swapMobFields() {\n",
    "  const a = document.getElementById(\"add-author\");\n",
    "  const b = document.getElementById(\"add-illustrator\");\n",
    "  if (!a || !b) return;\n",
    "  const tmp = a.value;\n",
    "  a.value = b.value;\n",
    "  b.value = tmp;\n",
    "  showToast(\"已互換作者與繪師欄位\");\n",
    "}\n",
    "\n",
    "function quickCommit(target) {\n",
    "  const title = String((document.getElementById(\"add-title\") || {}).value || \"\").trim();\n",
    "  if (!title) return showToast(\"書名為必填欄位\", true);\n",
    "  const modeMap = {\n",
    "    purchased: \"purchased_physical\",\n",
    "    physical: \"wishlist_physical\",\n",
    "    ebook: \"wishlist_ebook\"\n",
    "  };\n",
    "  const destMode = modeMap[target] || target || \"purchased_physical\";\n",
    "  const selCat = String((document.getElementById(\"add-cat\") || {}).value || \"\").trim();\n",
    "  const imgUrl = String((document.getElementById(\"add-img\") || {}).value || \"\").trim();\n",
    "  const payload = {\n",
    "    title: title,\n",
    "    author: String((document.getElementById(\"add-author\") || {}).value || \"\").trim(),\n",
    "    illustrator: String((document.getElementById(\"add-illustrator\") || {}).value || \"\").trim(),\n",
    "    publisher: String((document.getElementById(\"add-pub\") || {}).value || \"\").trim(),\n",
    "    isbn: normalizeIsbnMob((document.getElementById(\"add-isbn\") || {}).value || \"\"),\n",
    "    publish_date: String((document.getElementById(\"add-date\") || {}).value || \"\").trim(),\n",
    "    list_price: Number((document.getElementById(\"add-listp\") || {}).value || 0) || 0,\n",
    "    sale_price: Number((document.getElementById(\"add-salep\") || {}).value || 0) || 0,\n",
    "    edition: String((document.getElementById(\"add-ed\") || {}).value || \"普通版\").trim(),\n",
    "    note: applyMobileNoteCat(\"\", selCat),\n",
    "    signed_book: !!(document.getElementById(\"add-signed\") && document.getElementById(\"add-signed\").checked),\n",
    "    completed_book: !!(document.getElementById(\"add-completed\") && document.getElementById(\"add-completed\").checked),\n",
    "    image_url: imgUrl,\n",
    "    cover_url: imgUrl,\n",
    "    url: String((document.getElementById(\"add-url\") || {}).value || \"\").trim(),\n",
    "    store: String((document.getElementById(\"add-store\") || {}).value || \"手機入庫\").trim(),\n",
    "    media_type: destMode === \"wishlist_ebook\" || destMode === \"purchased_ebook\" ? \"電子書\" : \"實體書\"\n",
    "  };\n",
    "  setStatus(\"☁️ 正在寫入雲端試算表…\", \"info\");\n",
    "  google.script.run\n",
    "    .withSuccessHandler(function (res) {\n",
    "      if (res && res.ok) {\n",
    "        showToast(\"✅ 已成功加入\" + (destMode.indexOf(\"purchased\") === 0 ? \"已購書庫\" : (destMode === \"wishlist_ebook\" ? \"電子待購\" : \"實體待購\")));\n",
    "        setStatus(\"✅ 入庫完成，正在同步最新雲端索引…\", \"ok\");\n",
    "        syncOfflineCache(true);\n",
    "      } else {\n",
    "        setStatus(\"❌ 入庫失敗：\" + ((res && res.error) || \"未知錯誤\"), \"err\");\n",
    "      }\n",
    "    })\n",
    "    .withFailureHandler(function (err) { setStatus(\"❌ 雲端寫入失敗：\" + err, \"err\"); })\n",
    "    .mobileQuickAddBook(payload, destMode);\n",
    "}\n",
    "\n",
    "function markBoughtLocal(idx) {\n",
    "  const hit = _lastMatchedItems[idx];\n",
    "  if (!hit || !hit.item) return;\n",
    "  const it = hit.item;\n",
    "  setStatus(\"☁️ 正在轉移至已購書庫…\", \"info\");\n",
    "  google.script.run\n",
    "    .withSuccessHandler(function (res) {\n",
    "      if (res && res.ok) {\n",
    "        showToast(\"✅ 已移至已購書庫！\");\n",
    "        syncOfflineCache(true);\n",
    "      } else {\n",
    "        setStatus(\"❌ 轉移失敗：\" + ((res && res.error) || \"未知錯誤\"), \"err\");\n",
    "      }\n",
    "    })\n",
    "    .withFailureHandler(function (err) { setStatus(\"❌ 轉移失敗：\" + err, \"err\"); })\n",
    "    .mobileBatchTransferPurchased([{\n",
    "      sheet: hit.bucket === \"ebook\" ? \"電子書待購買清單\" : \"待購買清單\",\n",
    "      book_key: it.book_key || it.title,\n",
    "      title: it.title,\n",
    "      isbn: it.isbn || \"\"\n",
    "    }]);\n",
    "}\n",
    "\n",
    "function openManualForm() {\n",
    "  openManualWithQuery(\"\");\n",
    "}\n",
    "\n",
    "function openManualWithQuery(q) {\n",
    "  const box = document.getElementById(\"out\");\n",
    "  if (!box) return;\n",
    "  const raw = String(q || \"\").trim();\n",
    "  const cleanIsbn = normalizeIsbnMob(raw);\n",
    "  const isIsbn = /^(978|979)\\d{10}$/.test(cleanIsbn) || /^\\d{10}$/.test(cleanIsbn);\n",
    "  box.innerHTML = \"<div id='online-form-wrap'></div>\";\n",
    "  fillOnlineForm({ title: isIsbn ? \"\" : raw, isbn: isIsbn ? cleanIsbn : \"\", store: \"手動建檔\" });\n",
    "}\n",
    "\n",
    "// =========================================================================\n",
    "// BookTracker Mobile v5.0.24 — views/bookshelf.js\n",
    "// 行動書架（套書／單冊／書櫃 3 視圖、安全模式模糊、封面快取列、\n",
    "// 系列集數 Bottom Sheet、自訂系列封面、單筆編輯與刪除）\n",
    "// =========================================================================\n",
    "\n",
    "let _mpurActiveSeries = null;\n",
    "let _mShelfSignedOnly = false;\n",
    "let _mShelfCompletedOnly = false;\n",
    "let _mShelfSort = \"date:desc\";\n",
    "\n",
    "function _findLiveMobileRow(sheetType, bookKey) {\n",
    "  const arr = sheetType === \"physical\" ? (_wlData.physical || []) : (sheetType === \"ebook\" ? (_wlData.ebook || []) : (_purData || []));\n",
    "  for (let i = 0; i < arr.length; i++) {\n",
    "    const it = arr[i];\n",
    "    if (it && (it.book_key === bookKey || it.title === bookKey || (it.record_id && it.record_id === bookKey))) return it;\n",
    "  }\n",
    "  return null;\n",
    "}\n",
    "\n",
    "function resetPurLimitAndRender() {\n",
    "  _purLimit = 90;\n",
    "  renderMobilePurchased();\n",
    "}\n",
    "\n",
    "function setMobileShelfMode(v) {\n",
    "  _shelfMode = v || \"series\";\n",
    "  try { localStorage.setItem(SHELF_MODE_KEY, _shelfMode); } catch (_) {}\n",
    "  renderMobilePurchased();\n",
    "}\n",
    "\n",
    "function setMobilePurKind(k) {\n",
    "  _purKind = k || \"all\";\n",
    "  resetPurLimitAndRender();\n",
    "}\n",
    "\n",
    "function setMobileShelfCat(c) {\n",
    "  _mShelfCat = c || \"all\";\n",
    "  resetPurLimitAndRender();\n",
    "}\n",
    "\n",
    "function toggleMobileSafeMode() {\n",
    "  _mSafeMode = !_mSafeMode;\n",
    "  try { localStorage.setItem(\"bt_mobile_safe_blur_v1\", _mSafeMode ? \"1\" : \"0\"); } catch (_) {}\n",
    "  showToast(_mSafeMode ? \"🙈 已開啟安全防窺模糊模式\" : \"👁️ 已關閉安全防窺模糊模式\");\n",
    "  renderMobilePurchased();\n",
    "}\n",
    "\n",
    "function enableMobileCoversQuick() {\n",
    "  _showCovers = !_showCovers;\n",
    "  try { localStorage.setItem(COV_SHOW_KEY, _showCovers ? \"1\" : \"0\"); } catch (_) {}\n",
    "  renderMobilePurchased();\n",
    "}\n",
    "\n",
    "function toggleMobileShelfStyleProp(prop, reopenDrawer) {\n",
    "  if (prop === \"style\") {\n",
    "    _mShelfStyle = (_mShelfStyle === \"wood\") ? \"grid\" : \"wood\";\n",
    "    try { localStorage.setItem(\"bt_mob_shelf_style_v1\", _mShelfStyle); } catch (_) {}\n",
    "  } else if (prop === \"density\") {\n",
    "    _mShelfDensity = (_mShelfDensity === \"minimal\") ? \"full\" : \"minimal\";\n",
    "    try { localStorage.setItem(\"bt_mob_shelf_density_v1\", _mShelfDensity); } catch (_) {}\n",
    "  } else if (prop === \"fit\") {\n",
    "    _mShelfCoverFit = (_mShelfCoverFit === \"fit\") ? \"cover\" : \"fit\";\n",
    "    try { localStorage.setItem(\"bt_mob_shelf_fit_v1\", _mShelfCoverFit); } catch (_) {}\n",
    "  }\n",
    "  renderMobilePurchased();\n",
    "  if (reopenDrawer) openMobileShelfStyleSheet();\n",
    "}\n",
    "\n",
    "function setMobileShelfSort(val) {\n",
    "  _mShelfSort = val || \"date:desc\";\n",
    "  const sel = document.getElementById(\"mpur-sort\");\n",
    "  if (sel) sel.value = _mShelfSort;\n",
    "  resetPurLimitAndRender();\n",
    "  openMobileFilterSheet();\n",
    "}\n",
    "\n",
    "function setMobilePurKindFromSheet(k) {\n",
    "  _purKind = k || \"all\";\n",
    "  const sel = document.getElementById(\"mpur-kind\");\n",
    "  if (sel) sel.value = _purKind;\n",
    "  resetPurLimitAndRender();\n",
    "  openMobileFilterSheet();\n",
    "}\n",
    "\n",
    "function openMobileFilterSheet() {\n",
    "  const kinds = [[\"all\", \"📚 全部載體\"], [\"physical\", \"📦 實體書\"], [\"ebook\", \"📱 電子書\"], [\"dual\", \"📦+📱 雙版本\"], [\"lent\", \"🤝 借出中\"]];\n",
    "  const sorts = [\n",
    "    [\"date:desc\", \"📅 購買日（新→舊）\"],\n",
    "    [\"date:asc\", \"📅 購買日（舊→新）\"],\n",
    "    [\"rating:desc\", \"⭐ 評分（高→低）\"],\n",
    "    [\"title:asc\", \"🔤 書名（A→Z）\"],\n",
    "    [\"publisher:asc\", \"🏢 出版社\"]\n",
    "  ];\n",
    "  openSheet(\"🎛️ 書架篩選與排序\",\n",
    "    \"<label class='flbl'>載體篩選</label>\" +\n",
    "    \"<div class='m-sheet-grid'>\" +\n",
    "      kinds.map(function (p) {\n",
    "        return \"<button type='button' class='m-sheet-btn\" + (_purKind === p[0] ? \" on\" : \"\") + \"' onclick=\\\"setMobilePurKindFromSheet('\" + p[0] + \"')\\\">\" + p[1] + \"</button>\";\n",
    "      }).join(\"\") +\n",
    "    \"</div>\" +\n",
    "    \"<label class='flbl'>排序方式</label>\" +\n",
    "    \"<div class='m-sheet-grid'>\" +\n",
    "      sorts.map(function (p) {\n",
    "        return \"<button type='button' class='m-sheet-btn\" + (_mShelfSort === p[0] ? \" on\" : \"\") + \"' onclick=\\\"setMobileShelfSort('\" + p[0] + \"')\\\">\" + p[1] + \"</button>\";\n",
    "      }).join(\"\") +\n",
    "    \"</div>\" +\n",
    "    \"<button type='button' class='btn btn-pri' style='width:100%;min-height:44px;' onclick='closeSheet()'>✅ 完成套用</button>\"\n",
    "  );\n",
    "}\n",
    "\n",
    "function openMobileShelfStyleSheet() {\n",
    "  openSheet(\"🎨 書架質感與防窺設定\",\n",
    "    \"<label class='flbl'>書架質感風格（同步電腦端）</label>\" +\n",
    "    \"<div class='m-sheet-grid'>\" +\n",
    "      \"<button type='button' class='m-sheet-btn\" + (_mShelfStyle !== \"wood\" ? \" on\" : \"\") + \"' onclick=\\\"if(_mShelfStyle==='wood')toggleMobileShelfStyleProp('style',true)\\\">🧱 現代格線</button>\" +\n",
    "      \"<button type='button' class='m-sheet-btn\" + (_mShelfStyle === \"wood\" ? \" on\" : \"\") + \"' onclick=\\\"if(_mShelfStyle!=='wood')toggleMobileShelfStyleProp('style',true)\\\">🪵 實木書櫃</button>\" +\n",
    "    \"</div>\" +\n",
    "    \"<label class='flbl'>卡片資訊密度</label>\" +\n",
    "    \"<div class='m-sheet-grid'>\" +\n",
    "      \"<button type='button' class='m-sheet-btn\" + (_mShelfDensity !== \"minimal\" ? \" on\" : \"\") + \"' onclick=\\\"if(_mShelfDensity==='minimal')toggleMobileShelfStyleProp('density',true)\\\">📋 完整資訊</button>\" +\n",
    "      \"<button type='button' class='m-sheet-btn\" + (_mShelfDensity === \"minimal\" ? \" on\" : \"\") + \"' onclick=\\\"if(_mShelfDensity!=='minimal')toggleMobileShelfStyleProp('density',true)\\\">✨ 極簡純書封</button>\" +\n",
    "    \"</div>\" +\n",
    "    \"<label class='flbl'>封面比例與防窺保護</label>\" +\n",
    "    \"<div class='m-sheet-grid'>\" +\n",
    "      \"<button type='button' class='m-sheet-btn\" + (_mShelfCoverFit !== \"fit\" ? \" on\" : \"\") + \"' onclick=\\\"if(_mShelfCoverFit==='fit')toggleMobileShelfStyleProp('fit',true)\\\">🖼️ 滿版整齊</button>\" +\n",
    "      \"<button type='button' class='m-sheet-btn\" + (_mShelfCoverFit === \"fit\" ? \" on\" : \"\") + \"' onclick=\\\"if(_mShelfCoverFit!=='fit')toggleMobileShelfStyleProp('fit',true)\\\">📐 完整不裁切</button>\" +\n",
    "      \"<button type='button' class='m-sheet-btn\" + (_mSafeMode ? \" on\" : \"\") + \"' onclick='toggleMobileSafeMode();openMobileShelfStyleSheet();'>\" + (_mSafeMode ? \"🙈 防窺模糊：開\" : \"👁️ 防窺模糊：關\") + \"</button>\" +\n",
    "      \"<button type='button' class='m-sheet-btn\" + (!_showCovers ? \" on\" : \"\") + \"' onclick='enableMobileCoversQuick();openMobileShelfStyleSheet();'>\" + (_showCovers ? \"🖼️ 封面顯示：開\" : \"🚫 封面顯示：關\") + \"</button>\" +\n",
    "    \"</div>\" +\n",
    "    \"<button type='button' class='btn btn-pri' style='width:100%;min-height:44px;' onclick='closeSheet()'>✅ 完成</button>\"\n",
    "  );\n",
    "}\n",
    "\n",
    "function refreshMobileShelfCovBar() {\n",
    "  const bar = document.getElementById(\"mpur-cov-bar\");\n",
    "  if (!bar) return;\n",
    "  const activeCnt = (_purKind !== \"all\" ? 1 : 0) + (_mShelfSort !== \"date:desc\" ? 1 : 0);\n",
    "  const styleTag = _mShelfStyle === \"wood\" ? \"🪵 實木\" : \"🎨 風格\";\n",
    "  bar.innerHTML =\n",
    "    \"<span style='font-weight:700;'>已購共 \" + (_purData || []).length + \" 冊\" + (_mSafeMode ? \" · 🙈防窺\" : \"\") + \"</span>\" +\n",
    "    \"<div style='display:flex;gap:6px;'>\" +\n",
    "    \"<button type='button' class='btn btn-sm \" + (activeCnt ? \"btn-pri\" : \"btn-gray\") + \"' style='min-height:36px;padding:6px 11px;' onclick='openMobileFilterSheet()'>🎛️ 篩選排序\" + (activeCnt ? \" (\" + activeCnt + \")\" : \"\") + \"</button>\" +\n",
    "    \"<button type='button' class='btn btn-sm btn-gray' style='min-height:36px;padding:6px 11px;' onclick='openMobileShelfStyleSheet()'>\" + styleTag + \"</button>\" +\n",
    "    \"</div>\";\n",
    "}\n",
    "\n",
    "function getMobileCustomCatList() {\n",
    "  const out = [];\n",
    "  const seen = {};\n",
    "  (_customShelfCats || []).forEach(function (c) {\n",
    "    const nm = typeof c === \"string\" ? c : (c && c.name);\n",
    "    if (nm && !seen[nm]) { seen[nm] = true; out.push(nm); }\n",
    "  });\n",
    "  return out;\n",
    "}\n",
    "\n",
    "function renderMobilePurchased() {\n",
    "  const host = document.getElementById(\"mpur-list\");\n",
    "  if (!host) return;\n",
    "  refreshMobileShelfCovBar();\n",
    "\n",
    "  const safeBtn = document.getElementById(\"mshelf-safe\");\n",
    "  if (safeBtn) safeBtn.className = \"btn btn-sm \" + (_mSafeMode ? \"btn-amber\" : \"btn-gray\");\n",
    "\n",
    "  [\"series\", \"single\", \"loc\"].forEach(function (m) {\n",
    "    const b = document.getElementById(\"mshelf-m-\" + m);\n",
    "    if (b) b.classList.toggle(\"on\", _shelfMode === m);\n",
    "  });\n",
    "\n",
    "  const catBar = document.getElementById(\"mcat-bar\");\n",
    "  if (catBar) {\n",
    "    const base = [[\"all\", \"全部\"], [\"manga\", \"商業漫畫\"], [\"novel\", \"輕小說\"], [\"doujin\", \"同人誌\"]];\n",
    "    getMobileCustomCatList().forEach(function (nm) { base.push([nm, nm]); });\n",
    "    const catHtml = base.map(function (p) {\n",
    "      return \"<button type='button' class='chip \" + (_mShelfCat === p[0] ? \"on\" : \"\") + \"' onclick=\\\"setMobileShelfCat('\" + escAttr(p[0]) + \"')\\\">\" + esc(p[1]) + \"</button>\";\n",
    "    }).join(\"\");\n",
    "    const flagHtml =\n",
    "      \"<button type='button' class='chip \" + (_mShelfSignedOnly ? \"on\" : \"\") + \"' onclick='_mShelfSignedOnly=!_mShelfSignedOnly;resetPurLimitAndRender();'>✍️ 簽名本</button>\" +\n",
    "      \"<button type='button' class='chip \" + (_mShelfCompletedOnly ? \"on\" : \"\") + \"' onclick='_mShelfCompletedOnly=!_mShelfCompletedOnly;resetPurLimitAndRender();'>🏁 完結</button>\";\n",
    "    catBar.innerHTML = catHtml + flagHtml;\n",
    "  }\n",
    "\n",
    "  const kw = String((document.getElementById(\"mpur-q\") || {}).value || \"\").trim();\n",
    "  const sortVal = _mShelfSort || String((document.getElementById(\"mpur-sort\") || {}).value || \"date:desc\");\n",
    "\n",
    "  let filtered = (_purData || []).filter(function (it) {\n",
    "    const attrs = getBookAttrs(it);\n",
    "    if (_purKind === \"physical\" && !attrs.isPhys) return false;\n",
    "    if (_purKind === \"ebook\" && !attrs.isEbook) return false;\n",
    "    if (_purKind === \"dual\" && !attrs.isDual) return false;\n",
    "    if (_purKind === \"lent\" && !attrs.loan) return false;\n",
    "    const cat = classifyMobileCat(it, attrs);\n",
    "    if (_mShelfCat !== \"all\" && cat !== _mShelfCat) return false;\n",
    "    if (_mShelfSignedOnly && !isMobileSignedBook(it)) return false;\n",
    "    if (_mShelfCompletedOnly && !isMobileCompletedBook(it)) return false;\n",
    "    if (kw) {\n",
    "      const hay = [it.title, it.series_name, it.author, it.illustrator, it.circle, it.publisher, it.location, it.isbn].join(\" \");\n",
    "      if (!localFuzzyHit(kw, hay, it.isbn)) return false;\n",
    "    }\n",
    "    return true;\n",
    "  });\n",
    "\n",
    "  filtered.sort(function (a, b) {\n",
    "    if (sortVal === \"date:asc\") return mobileDateSortKey(a.date).localeCompare(mobileDateSortKey(b.date));\n",
    "    if (sortVal === \"title:asc\") return String(a.title || \"\").localeCompare(String(b.title || \"\"), \"zh-Hant\");\n",
    "    if (sortVal === \"publisher:asc\") return String(a.publisher || \"\").localeCompare(String(b.publisher || \"\"), \"zh-Hant\");\n",
    "    if (sortVal === \"rating:desc\") return (Number(b.rating) || 0) - (Number(a.rating) || 0);\n",
    "    return mobileDateSortKey(b.date).localeCompare(mobileDateSortKey(a.date));\n",
    "  });\n",
    "\n",
    "  if (!filtered.length) {\n",
    "    host.innerHTML = \"<div class='card meta' style='text-align:center;padding:22px 12px;'>書架目前沒有符合條件的書籍。</div>\";\n",
    "    return;\n",
    "  }\n",
    "\n",
    "  if (_shelfMode === \"series\") {\n",
    "    const groups = {};\n",
    "    const order = [];\n",
    "    filtered.forEach(function (it) {\n",
    "      const sn = seriesNameOf(it) || \"未分類\";\n",
    "      if (!groups[sn]) { groups[sn] = []; order.push(sn); }\n",
    "      groups[sn].push(it);\n",
    "    });\n",
    "    order.sort(function (a, b) { return groups[b].length - groups[a].length || a.localeCompare(b, \"zh-Hant\"); });\n",
    "\n",
    "    const gridCls = \"shelf-grid\" + (_mShelfStyle === \"wood\" ? \" wood-mode\" : \"\") + (_mShelfDensity === \"minimal\" ? \" minimal-mode\" : \"\") + (_mShelfCoverFit === \"fit\" ? \" fit-mode\" : \"\");\n",
    "    let html = \"<div class='\" + gridCls + \"'>\";\n",
    "    order.slice(0, _purLimit).forEach(function (sn) {\n",
    "      const list = groups[sn];\n",
    "      const rep = list[0];\n",
    "      const rawOv = _seriesCovOv && _seriesCovOv[sn];\n",
    "      let covUrl = typeof rawOv === \"string\" ? rawOv : (rawOv && rawOv.cover_url ? String(rawOv.cover_url) : \"\");\n",
    "      if (!covUrl) {\n",
    "        for (let k = 0; k < list.length; k++) { if (list[k].cover_url) { covUrl = list[k].cover_url; break; } }\n",
    "      }\n",
    "      const sens = _mSafeMode && isMobileSensitive(rep, classifyMobileCat(rep, getBookAttrs(rep)));\n",
    "      const hasSigned = list.some(function (x) { return isMobileSignedBook(x); });\n",
    "      const hasDone = list.some(function (x) { return isMobileCompletedBook(x); });\n",
    "      let maxRating = 0;\n",
    "      list.forEach(function (x) { const rv = parseFloat(x.rating) || 0; if (rv > maxRating) maxRating = rv; });\n",
    "      const rateTag = maxRating > 0 ? \"<span class='shelf-rating-tl'>\" + fmtHalfStarMob(maxRating) + \"</span>\" : \"\";\n",
    "      const brBadges = (hasSigned ? \"<span>✍️</span>\" : \"\") + (hasDone ? \"<span>🏁</span>\" : \"\");\n",
    "      let covBox = \"\";\n",
    "      if (_showCovers) {\n",
    "        const imgTag = covUrl\n",
    "          ? \"<img referrerpolicy='no-referrer' loading='lazy' data-src='\" + escAttr(covUrl) + \"' alt='' onload=\\\"this.classList.add('loaded')\\\" />\"\n",
    "          : \"\";\n",
    "        covBox = \"<div class='shelf-cov\" + (sens ? \" blur\" : \"\") + \"'>\" +\n",
    "          \"<div class='no-cov'><span class='ph-ico'>📘</span><span class='ph-t'>\" + esc(sn) + \"</span></div>\" +\n",
    "          imgTag +\n",
    "          rateTag +\n",
    "          \"<span class='shelf-cnt'>\" + list.length + \" 冊</span>\" +\n",
    "          (brBadges ? \"<div class='shelf-bdg-br'>\" + brBadges + \"</div>\" : \"\") +\n",
    "          \"</div>\";\n",
    "      }\n",
    "      html += \"<div class='shelf-card' onclick=\\\"openSeriesDrawer('\" + escAttr(sn) + \"')\\\">\" +\n",
    "        covBox +\n",
    "        \"<div class='shelf-info'>\" +\n",
    "        \"<div class='shelf-t'>\" + esc(sn) + \"</div>\" +\n",
    "        \"<div class='shelf-sub'>\" + list.length + \" 冊\" + (rep.publisher ? \" · \" + esc(rep.publisher) : \"\") + \"</div>\" +\n",
    "        \"</div></div>\";\n",
    "    });\n",
    "    html += \"</div>\";\n",
    "    if (order.length > _purLimit) {\n",
    "      html += \"<button type='button' id='mpur-more-btn' class='btn btn-gray' style='width:100%;margin-top:8px;' onclick='_purLimit+=90;renderMobilePurchased()'>➕ 往下滑自動展開系列（剩餘 \" + (order.length - _purLimit) + \"）</button>\";\n",
    "    }\n",
    "    host.innerHTML = html;\n",
    "    setupMobileAutoLoad(\"mob_bookshelf\", document.getElementById(\"mpur-more-btn\"), function () {\n",
    "      _purLimit += 90;\n",
    "      renderMobilePurchased();\n",
    "    });\n",
    "\n",
    "    if (_showCovers) {\n",
    "      host.querySelectorAll(\"img[data-src]\").forEach(function (imgEl) {\n",
    "        const u = imgEl.getAttribute(\"data-src\");\n",
    "        if (u) loadCoverIntoImg(imgEl, u);\n",
    "      });\n",
    "    }\n",
    "    return;\n",
    "  }\n",
    "\n",
    "  if (_shelfMode === \"loc\") {\n",
    "    setupMobileAutoLoad(\"mob_bookshelf\", null, function () {});\n",
    "    const locs = {};\n",
    "    filtered.forEach(function (it) {\n",
    "      const loc = String(it.location || \"未設定書櫃位置\").trim();\n",
    "      if (!locs[loc]) locs[loc] = [];\n",
    "      locs[loc].push(it);\n",
    "    });\n",
    "    const keys = Object.keys(locs).sort(function (a, b) { return locs[b].length - locs[a].length; });\n",
    "    host.innerHTML = keys.map(function (loc) {\n",
    "      const arr = locs[loc];\n",
    "      return \"<div class='card'>\" +\n",
    "        \"<div class='row' style='justify-content:space-between;'><strong>🗄️ \" + esc(loc) + \"</strong><span class='tag'>\" + arr.length + \" 冊</span></div>\" +\n",
    "        \"<div class='meta' style='margin-top:6px;line-height:1.6;'>\" +\n",
    "        arr.slice(0, 8).map(function (x) { return esc(formatMobileDisplayTitle(x).text); }).join(\"、\") +\n",
    "        (arr.length > 8 ? \" …等\" : \"\") +\n",
    "        \"</div></div>\";\n",
    "    }).join(\"\");\n",
    "    return;\n",
    "  }\n",
    "\n",
    "  const singleSlice = filtered.slice(0, _purLimit);\n",
    "  let sHtml = singleSlice.map(function (it, idx) {\n",
    "    const disp = formatMobileDisplayTitle(it);\n",
    "    const pills = [renderCreatorPillsMob(it.author, \"✍️\"), renderCreatorPillsMob(it.illustrator, \"🎨\"), renderCreatorPillsMob(it.circle, \"🎪\")].filter(Boolean).join(\" \");\n",
    "    const sens = _mSafeMode && isMobileSensitive(it, classifyMobileCat(it, getBookAttrs(it)));\n",
    "    const covId = \"msingle-cov-\" + idx;\n",
    "    const thumbHtml = _showCovers\n",
    "      ? \"<div class='m-wl-thumb\" + (sens ? \" blur\" : \"\") + \"'>\" +\n",
    "        (it.cover_url ? \"<img id='\" + covId + \"' referrerpolicy='no-referrer' loading='lazy' alt='' />\" : \"\") +\n",
    "        \"<span>📘</span></div>\"\n",
    "      : \"\";\n",
    "    return \"<div class='card'>\" +\n",
    "      \"<div class='row' style='justify-content:space-between;align-items:flex-start;gap:9px;'>\" +\n",
    "      thumbHtml +\n",
    "      \"<div style='min-width:0;flex:1;'>\" +\n",
    "      \"<div style='font-weight:800;font-size:.9rem;word-break:break-word;'>\" + esc(disp.text) + \"</div>\" +\n",
    "      \"<div class='meta' style='margin-top:3px;'>\" +\n",
    "      [it.publisher, it.publish_date, it.rating ? fmtHalfStarMob(it.rating) : \"\", it.location ? (\"🗄️\" + it.location) : \"\", it.sale_price ? fmtMobilePrice(it, it.sale_price) : \"\"].filter(Boolean).map(esc).join(\" · \") +\n",
    "      \"</div>\" +\n",
    "      (it.reading_note ? \"<div class='meta' style='margin-top:3px;color:var(--m-txt2);'>📝 \" + esc(it.reading_note) + \"</div>\" : \"\") +\n",
    "      (pills ? \"<div style='margin-top:5px;display:flex;flex-wrap:wrap;gap:4px;'>\" + pills + \"</div>\" : \"\") +\n",
    "      \"</div>\" +\n",
    "      \"<button type='button' class='btn btn-gray btn-sm' onclick=\\\"openEditBookSheet('purchased','\" + escAttr(it.book_key || it.title) + \"')\\\">✏️</button>\" +\n",
    "      \"</div></div>\";\n",
    "  }).join(\"\");\n",
    "  if (filtered.length > _purLimit) {\n",
    "    sHtml += \"<button type='button' id='mpur-more-btn' class='btn btn-gray' style='width:100%;margin-top:8px;' onclick='_purLimit+=90;renderMobilePurchased()'>➕ 往下滑自動展開單冊（剩餘 \" + (filtered.length - _purLimit) + \"）</button>\";\n",
    "  }\n",
    "  host.innerHTML = sHtml;\n",
    "  setupMobileAutoLoad(\"mob_bookshelf\", document.getElementById(\"mpur-more-btn\"), function () {\n",
    "    _purLimit += 90;\n",
    "    renderMobilePurchased();\n",
    "  });\n",
    "\n",
    "  if (_showCovers) {\n",
    "    singleSlice.forEach(function (it, idx) {\n",
    "      if (!it || !it.cover_url) return;\n",
    "      const img = document.getElementById(\"msingle-cov-\" + idx);\n",
    "      if (img) loadCoverIntoImg(img, it.cover_url, \"bk_\" + (it.record_id || it.book_key || it.title));\n",
    "    });\n",
    "  }\n",
    "}\n",
    "\n",
    "function toggleMobileDrawerSort() {\n",
    "  _drawerSort = (_drawerSort === \"asc\") ? \"desc\" : \"asc\";\n",
    "  try { localStorage.setItem(DRAWER_SORT_KEY, _drawerSort); } catch (_) {}\n",
    "  if (_mpurActiveSeries) openSeriesDrawer(_mpurActiveSeries);\n",
    "}\n",
    "\n",
    "function openSeriesDrawer(seriesName) {\n",
    "  _mpurActiveSeries = seriesName;\n",
    "  const items = (_purData || []).filter(function (it) { return seriesNameOf(it) === seriesName; });\n",
    "  items.sort(function (a, b) {\n",
    "    const diff = parseVolNumStrict(a) - parseVolNumStrict(b) || String(a.title || \"\").localeCompare(String(b.title || \"\"), \"zh-Hant\");\n",
    "    return _drawerSort === \"asc\" ? diff : -diff;\n",
    "  });\n",
    "\n",
    "  let body = \"<div class='row' style='justify-content:space-between;align-items:center;margin-bottom:10px;'>\" +\n",
    "    \"<span class='tag'>共 \" + items.length + \" 冊</span>\" +\n",
    "    \"<button type='button' class='btn btn-gray btn-sm' onclick='toggleMobileDrawerSort()'>\" + (_drawerSort === \"asc\" ? \"🔼 集數小→大\" : \"🔽 集數大→小\") + \"</button></div>\";\n",
    "\n",
    "  items.forEach(function (it) {\n",
    "    const disp = formatMobileDisplayTitle(it);\n",
    "    const pills = [renderCreatorPillsMob(it.author, \"✍️\"), renderCreatorPillsMob(it.illustrator, \"🎨\"), renderCreatorPillsMob(it.circle, \"🎪\")].filter(Boolean).join(\" \");\n",
    "    body += \"<div class='card' style='padding:10px;'>\" +\n",
    "      \"<div class='row' style='justify-content:space-between;align-items:flex-start;'>\" +\n",
    "      \"<div style='min-width:0;flex:1;'>\" +\n",
    "      \"<div style='font-weight:800;font-size:.88rem;'>\" + esc(disp.text) + \"</div>\" +\n",
    "      \"<div class='meta' style='margin-top:2px;'>\" +\n",
    "      [it.edition, it.publish_date, it.media_type, it.read_status].filter(Boolean).map(esc).join(\" · \") +\n",
    "      \"</div>\" +\n",
    "      (pills ? \"<div style='margin-top:5px;display:flex;flex-wrap:wrap;gap:4px;'>\" + pills + \"</div>\" : \"\") +\n",
    "      \"</div>\" +\n",
    "      \"<div class='row' style='gap:4px;'>\" +\n",
    "      (it.cover_url ? \"<button type='button' class='btn btn-gray btn-sm' title='設為系列封面' onclick=\\\"setMobileSeriesCover('\" + escAttr(seriesName) + \"','\" + escAttr(it.cover_url) + \"')\\\">⭐</button>\" : \"\") +\n",
    "      \"<button type='button' class='btn btn-gray btn-sm' onclick=\\\"openEditBookSheet('purchased','\" + escAttr(it.book_key || it.title) + \"')\\\">✏️</button>\" +\n",
    "      \"</div></div></div>\";\n",
    "  });\n",
    "  openSheet(\"📘 \" + seriesName, body);\n",
    "}\n",
    "\n",
    "function setMobileSeriesCover(seriesName, coverUrl) {\n",
    "  _seriesCovOv[seriesName] = coverUrl;\n",
    "  try { localStorage.setItem(\"bt_mob_series_cov_v1\", JSON.stringify(_seriesCovOv)); } catch (_) {}\n",
    "  showToast(\"⭐ 已設為「\" + seriesName + \"」代表封面\");\n",
    "  renderMobilePurchased();\n",
    "}\n",
    "\n",
    "function openEditBookSheet(sheetType, bookKey) {\n",
    "  const it = _findLiveMobileRow(sheetType, bookKey);\n",
    "  if (!it) return showToast(\"找不到該書籍資料，請先同步雲端\", true);\n",
    "  const curCat = parseMobileNoteCat(it.note) || \"\";\n",
    "  const curFin = parseMobileFinishedDate(it.note) || \"\";\n",
    "  const curRate = parseFloat(it.rating) || 0;\n",
    "  const rateOpts = [\"<option value=''>未評分</option>\"];\n",
    "  for (let rv = 5.0; rv >= 0.5; rv -= 0.5) {\n",
    "    const rStr = Number.isInteger(rv) ? String(rv) : rv.toFixed(1);\n",
    "    const sel = (Math.abs(curRate - rv) < 0.01) ? \" selected\" : \"\";\n",
    "    rateOpts.push(\"<option value='\" + rStr + \"'\" + sel + \">★ \" + rStr + \"</option>\");\n",
    "  }\n",
    "  const catOpts = [\n",
    "    \"<option value=''\" + (!curCat ? \" selected\" : \"\") + \">自動分類</option>\",\n",
    "    \"<option value='manga'\" + (curCat === \"manga\" ? \" selected\" : \"\") + \">商業漫畫</option>\",\n",
    "    \"<option value='novel'\" + (curCat === \"novel\" ? \" selected\" : \"\") + \">輕小說</option>\",\n",
    "    \"<option value='doujin'\" + (curCat === \"doujin\" ? \" selected\" : \"\") + \">同人誌</option>\"\n",
    "  ];\n",
    "  getMobileCustomCatList().forEach(function (nm) {\n",
    "    catOpts.push(\"<option value='\" + escAttr(nm) + \"'\" + (curCat === nm ? \" selected\" : \"\") + \">\" + esc(nm) + \"</option>\");\n",
    "  });\n",
    "  const body =\n",
    "    \"<label class='flbl'>書名</label><input id='ed-title' value='\" + escAttr(it.title || \"\") + \"' />\" +\n",
    "    \"<div class='row'>\" +\n",
    "    \"<div style='flex:1;'><label class='flbl'>作者</label><input id='ed-author' value='\" + escAttr(it.author || \"\") + \"' /></div>\" +\n",
    "    \"<div style='flex:1;'><label class='flbl'>繪師</label><input id='ed-illustrator' value='\" + escAttr(it.illustrator || \"\") + \"' /></div>\" +\n",
    "    \"</div>\" +\n",
    "    \"<div class='row'>\" +\n",
    "    \"<div style='flex:1;'><label class='flbl'>書櫃位置</label><input id='ed-loc' value='\" + escAttr(it.location || \"\") + \"' /></div>\" +\n",
    "    \"<div style='flex:1;'><label class='flbl'>閱讀進度</label><select id='ed-read'>\" +\n",
    "    [\"\", \"未看\", \"閱讀中\", \"已讀\"].map(function (v) { return \"<option value='\" + v + \"'\" + (String(it.read_status || \"\") === v ? \" selected\" : \"\") + \">\" + (v || \"未設定\") + \"</option>\"; }).join(\"\") +\n",
    "    \"</select></div>\" +\n",
    "    \"</div>\" +\n",
    "    \"<div class='row'>\" +\n",
    "    \"<div style='flex:1;'><label class='flbl'>⭐ 個人評分（半星）</label><select id='ed-rating'>\" + rateOpts.join(\"\") + \"</select></div>\" +\n",
    "    \"<div style='flex:1;'><label class='flbl'>📖 完讀日期</label><input id='ed-fin' type='date' value='\" + escAttr(curFin) + \"' /></div>\" +\n",
    "    \"</div>\" +\n",
    "    \"<div class='row'>\" +\n",
    "    \"<div style='flex:1;'><label class='flbl'>社團</label><input id='ed-circle' value='\" + escAttr(it.circle || \"\") + \"' /></div>\" +\n",
    "    \"<div style='flex:1;'><label class='flbl'>書架分類</label><select id='ed-cat'>\" + catOpts.join(\"\") + \"</select></div>\" +\n",
    "    \"</div>\" +\n",
    "    \"<label class='flbl'>📝 閱讀心得（獨立欄位 AC）</label><textarea id='ed-rnote' rows='2' placeholder='記錄一句話心得或書摘...'>\" + esc(it.reading_note || \"\") + \"</textarea>\" +\n",
    "    \"<label class='flbl'>備註</label><input id='ed-note' value='\" + escAttr(it.note || \"\") + \"' />\" +\n",
    "    \"<div class='row' style='gap:14px;margin:4px 0 8px;flex-wrap:wrap;'>\" +\n",
    "    (function () {\n",
    "      const confirmed = isMobileSignedBook(it);\n",
    "      const autoHint = !confirmed && btDetectSignedTitle(it.title || \"\");\n",
    "      return \"<label style='font-size:.82rem;font-weight:700;display:flex;align-items:center;gap:4px;'><input type='checkbox' id='ed-signed'\" + ((confirmed || autoHint) ? \" checked\" : \"\") + \" style='width:16px;height:16px;margin:0;' /> ✍️ 簽名本\" + (autoHint ? \" <span style='font-size:.7rem;color:var(--m-pri);font-weight:700;'>（依書名預勾，存檔後生效）</span>\" : \"\") + \"</label>\";\n",
    "    })() +\n",
    "    \"<label style='font-size:.82rem;font-weight:700;display:flex;align-items:center;gap:4px;'><input type='checkbox' id='ed-completed'\" + (isMobileCompletedBook(it) ? \" checked\" : \"\") + \" style='width:16px;height:16px;margin:0;' /> 🏁 完結卷</label>\" +\n",
    "    \"</div>\" +\n",
    "    \"<div class='row' style='margin-top:8px;'>\" +\n",
    "    \"<button type='button' class='btn btn-pri' style='flex:2;' onclick=\\\"saveEditBookSheet('\" + escAttr(sheetType) + \"','\" + escAttr(bookKey) + \"')\\\">💾 儲存變更至雲端 29 欄</button>\" +\n",
    "    \"<button type='button' class='btn btn-red' style='flex:1;' onclick=\\\"deleteBookFromModal('\" + escAttr(sheetType) + \"','\" + escAttr(bookKey) + \"')\\\">🗑️ 刪除</button>\" +\n",
    "    \"</div>\";\n",
    "  openSheet(\"✏️ 編輯書籍資訊\", body);\n",
    "}\n",
    "\n",
    "function saveEditBookSheet(sheetType, bookKey) {\n",
    "  const it = _findLiveMobileRow(sheetType, bookKey);\n",
    "  if (!it) return;\n",
    "  const rawNote = String((document.getElementById(\"ed-note\") || {}).value || \"\").trim();\n",
    "  const selCat = String((document.getElementById(\"ed-cat\") || {}).value || \"\").trim();\n",
    "  const selRead = String((document.getElementById(\"ed-read\") || {}).value || \"\").trim();\n",
    "  let finDate = String((document.getElementById(\"ed-fin\") || {}).value || \"\").trim();\n",
    "  if (selRead === \"已讀\" && !finDate) finDate = _mTodayStr();\n",
    "  let finalNote = applyMobileNoteCat(rawNote, selCat);\n",
    "  finalNote = applyMobileFinishedDate(finalNote, finDate);\n",
    "  const updates = {\n",
    "    title: String((document.getElementById(\"ed-title\") || {}).value || \"\").trim(),\n",
    "    author: String((document.getElementById(\"ed-author\") || {}).value || \"\").trim(),\n",
    "    illustrator: String((document.getElementById(\"ed-illustrator\") || {}).value || \"\").trim(),\n",
    "    location: String((document.getElementById(\"ed-loc\") || {}).value || \"\").trim(),\n",
    "    read_status: selRead,\n",
    "    rating: String((document.getElementById(\"ed-rating\") || {}).value || \"\").trim(),\n",
    "    circle: String((document.getElementById(\"ed-circle\") || {}).value || \"\").trim(),\n",
    "    note: finalNote,\n",
    "    reading_note: String((document.getElementById(\"ed-rnote\") || {}).value || \"\").trim(),\n",
    "    signed_book: (document.getElementById(\"ed-signed\") && document.getElementById(\"ed-signed\").checked) ? \"是\" : \"\",\n",
    "    completed_book: (document.getElementById(\"ed-completed\") && document.getElementById(\"ed-completed\").checked) ? \"是\" : \"\"\n",
    "  };\n",
    "  showToast(\"☁️ 正在儲存變更…\");\n",
    "  google.script.run\n",
    "    .withSuccessHandler(function (res) {\n",
    "      if (res && res.ok) { closeSheet(); showToast(\"✅ 已儲存書籍更新\"); syncOfflineCache(true); }\n",
    "      else showToast(\"❌ 儲存失敗：\" + ((res && res.error) || \"未知錯誤\"), true);\n",
    "    })\n",
    "    .withFailureHandler(function (err) { showToast(\"❌ 儲存失敗：\" + err, true); })\n",
    "    .mobileUpdateBook(sheetType, { record_id: it.record_id || \"\", book_key: it.book_key || \"\", orig_title: it.title || \"\", orig_isbn: it.isbn || \"\" }, updates);\n",
    "}\n",
    "\n",
    "function deleteBookFromModal(sheetType, bookKey) {\n",
    "  return deleteBookSheet(sheetType, bookKey);\n",
    "}\n",
    "\n",
    "function deleteBookSheet(sheetType, bookKey) {\n",
    "  const it = _findLiveMobileRow(sheetType, bookKey);\n",
    "  if (!it) return;\n",
    "  if (!confirm(\"確定要從雲端刪除「\" + (it.title || \"\") + \"」嗎？（系統會自動寫入雲端回滾紀錄）\")) return;\n",
    "  showToast(\"☁️ 正在安全刪除…\");\n",
    "  google.script.run\n",
    "    .withSuccessHandler(function (res) {\n",
    "      if (res && res.ok) { closeSheet(); showToast(\"🗑️ 已安全刪除並保留回滾備份\"); syncOfflineCache(true); }\n",
    "      else showToast(\"❌ 刪除失敗：\" + ((res && res.error) || \"未知錯誤\"), true);\n",
    "    })\n",
    "    .withFailureHandler(function (err) { showToast(\"❌ 刪除失敗：\" + err, true); })\n",
    "    .mobileDeleteBook(sheetType, { record_id: it.record_id || \"\", book_key: it.book_key || \"\", title: it.title || \"\", isbn: it.isbn || \"\" });\n",
    "}\n",
    "\n",
    "// =========================================================================\n",
    "// BookTracker Mobile v5.0.24 — views/wishlist.js\n",
    "// 待購清單（實體／電子切換、已發售／未發售篩選、雙幣別購物籃批次結帳）\n",
    "// =========================================================================\n",
    "\n",
    "let _mwlSortAsc = true;\n",
    "let _mwlLimit = 80;\n",
    "\n",
    "function setMobileWlKind(k) {\n",
    "  _wlKind = k || \"physical\";\n",
    "  _mwlLimit = 80;\n",
    "  renderMobileWishlists();\n",
    "}\n",
    "\n",
    "function setMobileRelMode(m) {\n",
    "  _wlRelMode = m || \"released\";\n",
    "  _mwlLimit = 80;\n",
    "  renderMobileWishlists();\n",
    "}\n",
    "\n",
    "function toggleMobileWlSortDir() {\n",
    "  _mwlSortAsc = !_mwlSortAsc;\n",
    "  renderMobileWishlists();\n",
    "}\n",
    "\n",
    "function renderMobileWishlists() {\n",
    "  const host = document.getElementById(\"mwl-list\");\n",
    "  if (!host) return;\n",
    "\n",
    "  const bPhys = document.getElementById(\"mwl-tab-phys\");\n",
    "  const bEb = document.getElementById(\"mwl-tab-eb\");\n",
    "  if (bPhys) {\n",
    "    bPhys.classList.toggle(\"on\", _wlKind === \"physical\");\n",
    "    bPhys.textContent = \"📦 實體待購 (\" + ((_wlData.physical || []).length) + \")\";\n",
    "  }\n",
    "  if (bEb) {\n",
    "    bEb.classList.toggle(\"on\", _wlKind === \"ebook\");\n",
    "    bEb.textContent = \"📱 電子待購 (\" + ((_wlData.ebook || []).length) + \")\";\n",
    "  }\n",
    "  [\"released\", \"unreleased\", \"all\"].forEach(function (rm) {\n",
    "    const rb = document.getElementById(\"mwl-rel-\" + rm);\n",
    "    if (rb) rb.className = \"btn btn-sm \" + (_wlRelMode === rm ? \"btn-pri\" : \"btn-gray\");\n",
    "  });\n",
    "\n",
    "  const rawList = (_wlKind === \"ebook\" ? _wlData.ebook : _wlData.physical) || [];\n",
    "  const kw = String((document.getElementById(\"mwl-q\") || {}).value || \"\").trim();\n",
    "  const today = _mTodayStr();\n",
    "\n",
    "  const list = rawList.filter(function (it) {\n",
    "    const dt = String(it.publish_date || \"\").slice(0, 10);\n",
    "    if (_wlRelMode === \"released\" && dt && dt > today) return false;\n",
    "    if (_wlRelMode === \"unreleased\" && (!dt || dt <= today)) return false;\n",
    "    if (kw) {\n",
    "      const hay = [it.title, it.series_name, it.author, it.illustrator, it.circle, it.publisher, it.isbn].join(\" \");\n",
    "      if (!localFuzzyHit(kw, hay, it.isbn)) return false;\n",
    "    }\n",
    "    return true;\n",
    "  });\n",
    "\n",
    "  list.sort(function (a, b) {\n",
    "    const da = String(a.publish_date || \"9999-12-31\");\n",
    "    const db = String(b.publish_date || \"9999-12-31\");\n",
    "    const cmp = da.localeCompare(db) || String(a.title || \"\").localeCompare(String(b.title || \"\"), \"zh-Hant\");\n",
    "    return _mwlSortAsc ? cmp : -cmp;\n",
    "  });\n",
    "\n",
    "  const sumBar = document.getElementById(\"mwl-summary\");\n",
    "  if (sumBar) {\n",
    "    sumBar.innerHTML = \"<div class='row' style='justify-content:space-between;align-items:center;'>\" +\n",
    "      \"<span>顯示 \" + list.length + \" 筆待購書</span>\" +\n",
    "      \"<button type='button' class='btn btn-gray btn-sm' onclick='toggleMobileWlSortDir()'>\" + (_mwlSortAsc ? \"🔼 日期近→遠\" : \"🔽 日期遠→近\") + \"</button></div>\";\n",
    "  }\n",
    "\n",
    "  if (!list.length) {\n",
    "    host.innerHTML = \"<div class='card meta' style='text-align:center;padding:22px 12px;'>目前沒有符合條件的待購書目。</div>\";\n",
    "    setupMobileAutoLoad(\"mob_wishlist\", null, function () {});\n",
    "    updateBasketBar();\n",
    "    return;\n",
    "  }\n",
    "\n",
    "  const visWl = list.slice(0, _mwlLimit);\n",
    "  let wlHtml = visWl.map(function (it, idx) {\n",
    "    const key = _wlKind + \"::\" + (it.book_key || it.title);\n",
    "    const checked = !!_basketMap[key];\n",
    "    const dt = String(it.publish_date || \"\").slice(0, 10);\n",
    "    const isFuture = dt && dt > today;\n",
    "    const disp = formatMobileDisplayTitle(it);\n",
    "    const pills = [renderCreatorPillsMob(it.author, \"✍️\"), renderCreatorPillsMob(it.illustrator, \"🎨\"), renderCreatorPillsMob(it.circle, \"🎪\")].filter(Boolean).join(\" \");\n",
    "    const moveTarget = _wlKind === \"physical\" ? \"ebook\" : \"physical\";\n",
    "    const moveLabel = _wlKind === \"physical\" ? \"轉電子\" : \"轉實體\";\n",
    "    const covId = \"mwl-cov-\" + idx;\n",
    "    const sens = _mSafeMode && isMobileSensitive(it, classifyMobileCat(it, getBookAttrs(it)));\n",
    "    const thumbHtml = \"<div class='m-wl-thumb\" + (sens ? \" blur\" : \"\") + \"'>\" +\n",
    "      ((_showCovers && it.cover_url) ? \"<img id='\" + covId + \"' alt='' />\" : \"\") +\n",
    "      \"<span>📘</span></div>\";\n",
    "\n",
    "    return \"<div class='card' style='padding:10px 11px;\" + (checked ? \"border-color:var(--m-pri);background:var(--m-psoft);\" : \"\") + \"'>\" +\n",
    "      \"<div class='row' style='align-items:flex-start;gap:8px;'>\" +\n",
    "      \"<label class='m-chk-hit'><input type='checkbox' \" + (checked ? \"checked\" : \"\") + \" onchange=\\\"toggleBasketItem('\" + escAttr(_wlKind) + \"','\" + escAttr(it.book_key || it.title) + \"')\\\" /></label>\" +\n",
    "      thumbHtml +\n",
    "      \"<div style='flex:1;min-width:0;'>\" +\n",
    "      \"<div style='font-weight:800;font-size:.88rem;line-height:1.3;word-break:break-word;'>\" + esc(disp.text) + \"</div>\" +\n",
    "      \"<div class='meta' style='margin-top:3px;'>\" +\n",
    "      (dt ? (\"<span class='tag'>\" + esc(dt) + (isFuture ? \" 未發售\" : \" 已發售\") + \"</span> \") : \"\") +\n",
    "      [it.publisher, it.sale_price || it.list_price ? fmtMobilePrice(it, it.sale_price || it.list_price) : \"\"].filter(Boolean).map(esc).join(\" · \") +\n",
    "      \"</div>\" +\n",
    "      (pills ? \"<div style='margin-top:5px;display:flex;flex-wrap:wrap;gap:4px;'>\" + pills + \"</div>\" : \"\") +\n",
    "      \"<div class='row' style='margin-top:8px;gap:6px;'>\" +\n",
    "      \"<button type='button' class='btn btn-gray btn-sm' style='min-height:34px;' onclick=\\\"moveWishlistItemMob('\" + escAttr(_wlKind) + \"','\" + escAttr(moveTarget) + \"','\" + escAttr(it.book_key || it.title) + \"')\\\">⇄ \" + moveLabel + \"</button>\" +\n",
    "      \"<button type='button' class='btn btn-gray btn-sm' style='min-height:34px;' onclick=\\\"openEditBookSheet('\" + escAttr(_wlKind) + \"','\" + escAttr(it.book_key || it.title) + \"')\\\">✏️ 編輯</button>\" +\n",
    "      \"</div></div></div></div>\";\n",
    "  }).join(\"\");\n",
    "  if (list.length > _mwlLimit) {\n",
    "    wlHtml += \"<button type='button' id='mwl-more-btn' class='btn btn-gray' style='width:100%;margin-top:8px;' onclick='_mwlLimit+=80;renderMobileWishlists()'>➕ 往下滑自動展開待購（剩餘 \" + (list.length - _mwlLimit) + \"）</button>\";\n",
    "  }\n",
    "  host.innerHTML = wlHtml;\n",
    "  setupMobileAutoLoad(\"mob_wishlist\", document.getElementById(\"mwl-more-btn\"), function () {\n",
    "    _mwlLimit += 80;\n",
    "    renderMobileWishlists();\n",
    "  });\n",
    "\n",
    "  if (_showCovers) {\n",
    "    visWl.forEach(function (it, idx) {\n",
    "      if (!it || !it.cover_url) return;\n",
    "      const img = document.getElementById(\"mwl-cov-\" + idx);\n",
    "      if (img) loadCoverIntoImg(img, it.cover_url, \"wl_\" + (it.record_id || it.book_key || it.title));\n",
    "    });\n",
    "  }\n",
    "\n",
    "  updateBasketBar();\n",
    "}\n",
    "\n",
    "function toggleBasketItem(bucket, bookKey) {\n",
    "  const sy = window.scrollY || 0;\n",
    "  const key = bucket + \"::\" + bookKey;\n",
    "  if (_basketMap[key]) delete _basketMap[key];\n",
    "  else {\n",
    "    const it = _findLiveMobileRow(bucket, bookKey);\n",
    "    if (it) _basketMap[key] = { sheet: bucket, item: it };\n",
    "  }\n",
    "  renderMobileWishlists();\n",
    "  if (sy > 0) requestAnimationFrame(function () { window.scrollTo(0, sy); });\n",
    "}\n",
    "\n",
    "function clearBasket() {\n",
    "  _basketMap = {};\n",
    "  renderMobileWishlists();\n",
    "}\n",
    "\n",
    "function updateBasketBar() {\n",
    "  const bar = document.getElementById(\"m-basket-bar\");\n",
    "  const txt = document.getElementById(\"m-basket-txt\");\n",
    "  if (!bar || !txt) return;\n",
    "  const keys = Object.keys(_basketMap);\n",
    "  if (!keys.length) {\n",
    "    bar.classList.remove(\"show\");\n",
    "    return;\n",
    "  }\n",
    "  let sumNtd = 0;\n",
    "  let sumJpy = 0;\n",
    "  keys.forEach(function (k) {\n",
    "    const it = _basketMap[k].item || {};\n",
    "    const p = Number(it.sale_price || it.list_price || 0) || 0;\n",
    "    if (isJpyBookMob(it)) sumJpy += p;\n",
    "    else sumNtd += p;\n",
    "  });\n",
    "  txt.textContent = \"🛒 已選 \" + keys.length + \" 本 · \" + fmtDualCurrencyMob(sumNtd,sumJpy);\n",
    "  bar.classList.add(\"show\");\n",
    "}\n",
    "\n",
    "function checkoutBasket() {\n",
    "  const keys = Object.keys(_basketMap);\n",
    "  if (!keys.length) return;\n",
    "  const items = keys.map(function (k) {\n",
    "    const rec = _basketMap[k];\n",
    "    const it = rec.item || {};\n",
    "    return {\n",
    "      sheet: rec.sheet === \"ebook\" ? \"電子書待購買清單\" : \"待購買清單\",\n",
    "      book_key: it.book_key || it.title,\n",
    "      title: it.title || \"\",\n",
    "      isbn: it.isbn || \"\"\n",
    "    };\n",
    "  });\n",
    "  showToast(\"☁️ 正在批次結帳 \" + items.length + \" 本書籍…\");\n",
    "  google.script.run\n",
    "    .withSuccessHandler(function (res) {\n",
    "      if (res && res.ok) {\n",
    "        _basketMap = {};\n",
    "        updateBasketBar();\n",
    "        showToast(\"✅ 已批次轉移 \" + items.length + \" 本至已購書庫！\");\n",
    "        syncOfflineCache(true);\n",
    "      } else showToast(\"❌ 批次轉移失敗：\" + ((res && res.error) || \"未知錯誤\"), true);\n",
    "    })\n",
    "    .withFailureHandler(function (err) { showToast(\"❌ 批次轉移失敗：\" + err, true); })\n",
    "    .mobileBatchTransferPurchased(items);\n",
    "}\n",
    "\n",
    "function moveWishlistItemMob(fromSheet, toSheet, bookKey) {\n",
    "  const it = _findLiveMobileRow(fromSheet, bookKey);\n",
    "  if (!it) return;\n",
    "  showToast(\"☁️ 正在搬移至\" + (toSheet === \"ebook\" ? \"電子待購\" : \"實體待購\") + \"…\");\n",
    "  google.script.run\n",
    "    .withSuccessHandler(function (res) {\n",
    "      if (res && res.ok) { showToast(\"✅ 已搬移完成\"); syncOfflineCache(true); }\n",
    "      else showToast(\"❌ 搬移失敗：\" + ((res && res.error) || \"未知錯誤\"), true);\n",
    "    })\n",
    "    .withFailureHandler(function (err) { showToast(\"❌ 搬移失敗：\" + err, true); })\n",
    "    .mobileMoveWishlist(fromSheet, toSheet, { record_id: it.record_id || \"\", book_key: it.book_key || \"\", title: it.title || \"\", isbn: it.isbn || \"\" });\n",
    "}\n",
    "\n",
    "// =========================================================================\n",
    "// BookTracker Mobile v5.0.24 — views/collection.js\n",
    "// 全新「✨ 收藏」分頁（v5.0.15 海報圖卡牆＋最愛分群＋多平台贊助中＋12 大平台彩標）：\n",
    "//   1. 👤 創作人關聯（海報圖卡牆：商業書／同人誌／社團／最愛分群／獨立贊助徽章／12 平台連結）\n",
    "//   2. ✍️ 簽名收藏（2B 精緻文字＋徽章畫廊 + 2A 單創作者自選實拍圖本機快取）\n",
    "//   3. 點擊創作者膠囊開啟 Creator Relation Bottom Sheet（openCreatorSheet）\n",
    "// =========================================================================\n",
    "\n",
    "const _M_PLATFORMS_FALLBACK = [\n",
    "  { key: \"pixiv\", label: \"Pixiv\", color: \"#0096FA\" },\n",
    "  { key: \"x\", label: \"X\", color: \"#18181B\" },\n",
    "  { key: \"fanbox\", label: \"FANBOX\", color: \"#D97706\" },\n",
    "  { key: \"patreon\", label: \"Patreon\", color: \"#E63946\" },\n",
    "  { key: \"fantia\", label: \"Fantia\", color: \"#059669\" },\n",
    "  { key: \"fanza\", label: \"FANZA\", color: \"#BE123C\" },\n",
    "  { key: \"dlsite\", label: \"DLsite\", color: \"#1D4ED8\" },\n",
    "  { key: \"booth\", label: \"BOOTH\", color: \"#F43F5E\" },\n",
    "  { key: \"skeb\", label: \"Skeb\", color: \"#0F766E\" },\n",
    "  { key: \"discord\", label: \"Discord\", color: \"#5865F2\" },\n",
    "  { key: \"youtube\", label: \"YouTube\", color: \"#DC2626\" },\n",
    "  { key: \"site\", label: \"官網\", color: \"#475569\" }\n",
    "];\n",
    "const _M_PLAT_ICONS = {\n",
    "  pixiv: \"P\", x: \"𝕏\", fanbox: \"F\", patreon: \"P\", fantia: \"★\",\n",
    "  fanza: \"F\", dlsite: \"D\", booth: \"B\", skeb: \"S\", discord: \"D\", youtube: \"▶\", site: \"🌐\"\n",
    "};\n",
    "\n",
    "function _getMobPlatforms() {\n",
    "  const m = _rulesManifest && _rulesManifest.creators && _rulesManifest.creators.platforms;\n",
    "  return (Array.isArray(m) && m.length) ? m : _M_PLATFORMS_FALLBACK;\n",
    "}\n",
    "\n",
    "function _normCreatorKeyMob(s) {\n",
    "  return String(s || \"\").trim().toLowerCase().replace(/[\\s\\u3000・･\\-_()（）【】\\[\\]]+/g, \"\");\n",
    "}\n",
    "\n",
    "let _mColLimit = 80;\n",
    "\n",
    "function setMobileColSub(sub) {\n",
    "  _colSub = sub || \"creators\";\n",
    "  _colFilter = \"all\";\n",
    "  _mColLimit = 80;\n",
    "  const bCr = document.getElementById(\"mcol-sub-creators\");\n",
    "  const bSg = document.getElementById(\"mcol-sub-sigs\");\n",
    "  const bCi = document.getElementById(\"mcol-sub-circles\");\n",
    "  if (bCr) bCr.classList.toggle(\"on\", _colSub === \"creators\");\n",
    "  if (bSg) bSg.classList.toggle(\"on\", _colSub === \"signatures\");\n",
    "  if (bCi) bCi.classList.toggle(\"on\", _colSub === \"circles\");\n",
    "  renderMobileCollection();\n",
    "}\n",
    "\n",
    "function openMobileCircleSheet(circleName) {\n",
    "  const cn = String(circleName || \"\").trim();\n",
    "  if (!cn) return;\n",
    "  const nk = _normCreatorKeyMob(cn);\n",
    "  const owned = (_purData || []).filter(function (b) {\n",
    "    return b && (_normCreatorKeyMob(b.circle) === nk || _normCreatorKeyMob(b.publisher) === nk);\n",
    "  });\n",
    "  const wl = (_wlData.physical || []).concat(_wlData.ebook || []).filter(function (b) {\n",
    "    return b && (_normCreatorKeyMob(b.circle) === nk || _normCreatorKeyMob(b.publisher) === nk);\n",
    "  });\n",
    "  let body = \"<div class='meta' style='margin-bottom:8px;'>已購 \" + owned.length + \" 本 · 待購 \" + wl.length + \" 本</div>\";\n",
    "  if (owned.length) {\n",
    "    body += \"<div class='flbl'>📚 已收同人作品</div>\" + owned.slice(0, 60).map(function (b) {\n",
    "      return \"<div class='item' style='cursor:pointer;' onclick=\\\"openEditBookSheet('purchased','\" + escAttr(b.book_key || b.title) + \"')\\\">\" +\n",
    "        \"<strong style='font-size:.84rem;'>\" + esc(formatMobileDisplayTitle(b).text) + \"</strong>\" +\n",
    "        \"<div class='meta'>\" + esc([normalizeMobileIsoDate(b.date) || b.date, b.location, isMobileSignedBook(b) ? \"✍️ 簽名本\" : \"\"].filter(Boolean).join(\" · \")) + \"</div></div>\";\n",
    "    }).join(\"\");\n",
    "  }\n",
    "  if (wl.length) {\n",
    "    body += \"<div class='flbl' style='margin-top:10px;'>🛒 待購同人作品</div>\" + wl.slice(0, 30).map(function (b) {\n",
    "      return \"<div class='item'><strong style='font-size:.84rem;'>\" + esc(formatMobileDisplayTitle(b).text) + \"</strong></div>\";\n",
    "    }).join(\"\");\n",
    "  }\n",
    "  if (!owned.length && !wl.length) body += \"<div class='meta'>目前尚無關聯書籍紀錄。</div>\";\n",
    "  openSheet(\"🎪 社團：\" + cn, body);\n",
    "}\n",
    "\n",
    "function setMobileColFilter(f) {\n",
    "  _colFilter = f || \"all\";\n",
    "  _colFavGroup = \"all\";\n",
    "  _mColLimit = 80;\n",
    "  renderMobileCollection();\n",
    "}\n",
    "\n",
    "function setMobileColFavGroup(fg) {\n",
    "  _colFavGroup = fg || \"all\";\n",
    "  _mColLimit = 80;\n",
    "  renderMobileCollection();\n",
    "}\n",
    "\n",
    "function _getAllVisibleSignaturesMob() {\n",
    "  const list = [];\n",
    "  (_pubSigsData || []).forEach(function (s) {\n",
    "    if (s) list.push(Object.assign({ visibility: \"public\" }, s));\n",
    "  });\n",
    "  if (_privUnlocked && Array.isArray(_privSigMem)) {\n",
    "    _privSigMem.forEach(function (s) {\n",
    "      if (s) list.push(Object.assign({ visibility: \"private\" }, s));\n",
    "    });\n",
    "  }\n",
    "  return list;\n",
    "}\n",
    "\n",
    "function _buildCreatorIndexMob() {\n",
    "  const map = {};\n",
    "  const aliasToKey = {};\n",
    "\n",
    "  function ensureCreator(name) {\n",
    "    const clean = String(name || \"\").trim();\n",
    "    if (!clean) return null;\n",
    "    if (typeof isCreatorRoleNoiseMob === \"function\" && isCreatorRoleNoiseMob(clean)) return null;\n",
    "    if (typeof isIgnoredCreatorMob === \"function\" && isIgnoredCreatorMob(clean)) return null;\n",
    "    const nk = _normCreatorKeyMob(clean);\n",
    "    if (!nk) return null;\n",
    "    const targetKey = aliasToKey[nk] || nk;\n",
    "    if (!map[targetKey]) {\n",
    "      map[targetKey] = {\n",
    "        key: targetKey, name: clean, roles: [], aliases: [], circles: [],\n",
    "        commercial: [], doujin: [], wishlist: [], signatures: [],\n",
    "        links: {}, is_favorite: false, favorite_group: \"\",\n",
    "        is_supporting: false, support_platforms: [],\n",
    "        avatar_media: \"\", banner_media: \"\", rep_cover: \"\", rep_is_doujin: false, latest_date: \"\"\n",
    "      };\n",
    "    }\n",
    "    aliasToKey[nk] = targetKey;\n",
    "    return map[targetKey];\n",
    "  }\n",
    "\n",
    "  (_personsData || []).forEach(function (p) {\n",
    "    if (!p || !p.display_name) return;\n",
    "    const rec = ensureCreator(p.display_name);\n",
    "    if (!rec) return;\n",
    "    (p.roles || []).forEach(function (r) { if (r && rec.roles.indexOf(r) < 0) rec.roles.push(r); });\n",
    "    (p.aliases || []).forEach(function (al) {\n",
    "      const a = String(al || \"\").trim();\n",
    "      if (!a) return;\n",
    "      if (rec.aliases.indexOf(a) < 0) rec.aliases.push(a);\n",
    "      const ank = _normCreatorKeyMob(a);\n",
    "      if (ank) aliasToKey[ank] = rec.key;\n",
    "    });\n",
    "    if (p.links && typeof p.links === \"object\") rec.links = Object.assign({}, rec.links, p.links);\n",
    "    if (p.is_favorite) rec.is_favorite = true;\n",
    "    if (p.favorite_group) rec.favorite_group = String(p.favorite_group).trim();\n",
    "    if (p.is_supporting) rec.is_supporting = true;\n",
    "    if (Array.isArray(p.support_platforms) && p.support_platforms.length) rec.support_platforms = p.support_platforms.slice();\n",
    "    if (p.avatar_media && /^https?:\\/\\//i.test(p.avatar_media)) rec.avatar_media = p.avatar_media;\n",
    "    if (p.banner_media && /^https?:\\/\\//i.test(p.banner_media)) rec.banner_media = p.banner_media;\n",
    "  });\n",
    "\n",
    "  (_circlesData || []).forEach(function (c) {\n",
    "    if (!c || !c.circle_name) return;\n",
    "    const cname = String(c.circle_name).trim();\n",
    "    const authors = Array.isArray(c.authors) ? c.authors : splitCreatorNamesMob(c.authors);\n",
    "    authors.forEach(function (a) {\n",
    "      const rec = ensureCreator(a);\n",
    "      if (rec && rec.circles.indexOf(cname) < 0) rec.circles.push(cname);\n",
    "    });\n",
    "  });\n",
    "\n",
    "  (_purData || []).forEach(function (b) {\n",
    "    if (!b) return;\n",
    "    const isDj = classifyMobileCat(b, getBookAttrs(b)) === \"doujin\" || !!b.circle;\n",
    "    const names = splitCreatorNamesMob(b.author).concat(splitCreatorNamesMob(b.illustrator));\n",
    "    const cov = String(b.cover_url || \"\").trim();\n",
    "    const dt = normalizeMobileIsoDate(b.date);\n",
    "    const seenBook = {};\n",
    "    names.forEach(function (nm) {\n",
    "      const rec = ensureCreator(nm);\n",
    "      if (!rec || seenBook[rec.key]) return;\n",
    "      seenBook[rec.key] = true;\n",
    "      if (isDj) rec.doujin.push(b);\n",
    "      else rec.commercial.push(b);\n",
    "      if (dt && dt > rec.latest_date) rec.latest_date = dt;\n",
    "      if (cov && (!rec.rep_cover || (!isDj && rec.rep_is_doujin))) {\n",
    "        rec.rep_cover = cov;\n",
    "        rec.rep_is_doujin = isDj;\n",
    "      }\n",
    "      if (b.circle && rec.circles.indexOf(b.circle) < 0) rec.circles.push(b.circle);\n",
    "    });\n",
    "  });\n",
    "\n",
    "  (_wlData.physical || []).concat(_wlData.ebook || []).forEach(function (b) {\n",
    "    if (!b) return;\n",
    "    const names = splitCreatorNamesMob(b.author).concat(splitCreatorNamesMob(b.illustrator));\n",
    "    const seenBook = {};\n",
    "    names.forEach(function (nm) {\n",
    "      const rec = ensureCreator(nm);\n",
    "      if (!rec || seenBook[rec.key]) return;\n",
    "      seenBook[rec.key] = true;\n",
    "      rec.wishlist.push(b);\n",
    "    });\n",
    "  });\n",
    "\n",
    "  _getAllVisibleSignaturesMob().forEach(function (s) {\n",
    "    const names = splitCreatorNamesMob(s.signer);\n",
    "    const seenSig = {};\n",
    "    names.forEach(function (nm) {\n",
    "      const rec = ensureCreator(nm);\n",
    "      if (!rec || seenSig[rec.key]) return;\n",
    "      seenSig[rec.key] = true;\n",
    "      rec.signatures.push(s);\n",
    "    });\n",
    "  });\n",
    "\n",
    "  return { map: map, aliasToKey: aliasToKey };\n",
    "}\n",
    "\n",
    "function toggleSigCreatorPhotoOptIn(signerName) {\n",
    "  const nk = _normCreatorKeyMob(signerName);\n",
    "  if (!nk) return;\n",
    "  if (_sigPhotoOptIn[nk]) {\n",
    "    delete _sigPhotoOptIn[nk];\n",
    "    showToast(\"已關閉「\" + signerName + \"」的實拍圖快取顯示\");\n",
    "  } else {\n",
    "    _sigPhotoOptIn[nk] = true;\n",
    "    showToast(\"📸 已為「\" + signerName + \"」開啟公開簽名實拍圖快取\");\n",
    "  }\n",
    "  try { localStorage.setItem(SIG_PHOTO_OPTIN_KEY, JSON.stringify(_sigPhotoOptIn)); } catch (_) {}\n",
    "  renderMobileCollection();\n",
    "}\n",
    "\n",
    "function _findLinkedBookMob(linkedBookId) {\n",
    "  const rid = String(linkedBookId || \"\").trim();\n",
    "  if (!rid) return null;\n",
    "  for (let i = 0; i < (_purData || []).length; i++) {\n",
    "    const b = _purData[i];\n",
    "    if (b && String(b.record_id || \"\").trim() === rid) return b;\n",
    "  }\n",
    "  return null;\n",
    "}\n",
    "\n",
    "function _findLinkedBookCoverMob(linkedBookId) {\n",
    "  const b = _findLinkedBookMob(linkedBookId);\n",
    "  return (b && b.cover_url) ? String(b.cover_url).trim() : \"\";\n",
    "}\n",
    "\n",
    "function _renderSignatureCardMob(s) {\n",
    "  const isPriv = s.visibility === \"private\";\n",
    "  const nk = _normCreatorKeyMob(s.signer);\n",
    "  const photoOptIn = !isPriv && !!_sigPhotoOptIn[nk];\n",
    "  const pubThumb = !isPriv ? String(s.thumb_url || s.photo_url || \"\").trim() : \"\";\n",
    "  const linkedBookCover = (!pubThumb && _showCovers && s.linked_book_id)\n",
    "    ? _findLinkedBookCoverMob(s.linked_book_id)\n",
    "    : \"\";\n",
    "\n",
    "  const badges = [];\n",
    "  if (isPriv) badges.push(\"<span class='tag' style='background:rgba(217,119,6,.18);color:#d97706;'>🔒 私密</span>\");\n",
    "  if (s.item_type) badges.push(\"<span class='tag'>\" + esc(s.item_type) + \"</span>\");\n",
    "  if (s.sig_type) badges.push(\"<span class='tag'>\" + esc(s.sig_type) + \"</span>\");\n",
    "  if (s.dedication) badges.push(\"<span class='tag'>上款：\" + esc(s.dedication) + \"</span>\");\n",
    "  if (linkedBookCover) badges.push(\"<span class='tag badge-info'>📘 原書封面預覽</span>\");\n",
    "\n",
    "  const meta = [s.acquire_date, s.event_name, s.channel, s.storage_loc, s.condition].filter(Boolean).map(esc).join(\" · \");\n",
    "  const signerPills = renderCreatorPillsMob(s.signer, \"✍️\");\n",
    "\n",
    "  let photoBlock = \"\";\n",
    "  if (!isPriv && pubThumb) {\n",
    "    if (photoOptIn) {\n",
    "      photoBlock = \"<div style='margin-top:8px;'>\" +\n",
    "        \"<img data-sig-src='\" + escAttr(pubThumb) + \"' referrerpolicy='no-referrer' style='width:100%;max-height:180px;object-fit:contain;border-radius:10px;border:1px solid var(--m-border);' />\" +\n",
    "        \"<div style='text-align:right;margin-top:4px;'><button type='button' class='btn btn-gray btn-sm' onclick=\\\"toggleSigCreatorPhotoOptIn('\" + escAttr(s.signer || \"\") + \"')\\\">🙈 隱藏實拍圖</button></div></div>\";\n",
    "    } else {\n",
    "      photoBlock = \"<div style='margin-top:7px;'><button type='button' class='btn btn-gray btn-sm' onclick=\\\"toggleSigCreatorPhotoOptIn('\" + escAttr(s.signer || \"\") + \"')\\\">📸 載入此創作者實拍圖</button></div>\";\n",
    "    }\n",
    "  } else if (linkedBookCover) {\n",
    "    const lb = _findLinkedBookMob(s.linked_book_id);\n",
    "    const lbSens = _mSafeMode && lb && isMobileSensitive(lb, classifyMobileCat(lb, getBookAttrs(lb)));\n",
    "    photoBlock = \"<div class='row' style='margin-top:8px;gap:10px;align-items:center;'>\" +\n",
    "      \"<div class='m-wl-thumb\" + (lbSens ? \" blur\" : \"\") + \"' style='width:50px;height:72px;'>\" +\n",
    "      \"<img data-sig-src='\" + escAttr(linkedBookCover) + \"' referrerpolicy='no-referrer' alt='' />\" +\n",
    "      \"<span>📘</span></div>\" +\n",
    "      \"<div class='meta' style='flex:1;'>📘 原書封面預覽（待補實拍照片；日後於電腦端補上傳實拍後自動切換）</div>\" +\n",
    "      \"</div>\";\n",
    "  }\n",
    "\n",
    "  return \"<div class='sig-card\" + (isPriv ? \" priv\" : \"\") + \"'>\" +\n",
    "    \"<div style='display:flex;gap:5px;flex-wrap:wrap;margin-bottom:5px;'>\" + badges.join(\"\") + \"</div>\" +\n",
    "    \"<div style='font-weight:800;font-size:.94rem;word-break:break-word;'>\" + esc(s.item_title || \"未命名簽名品\") + \"</div>\" +\n",
    "    (signerPills ? \"<div style='margin-top:5px;display:flex;flex-wrap:wrap;gap:4px;'>\" + signerPills + \"</div>\" : \"\") +\n",
    "    (meta ? \"<div class='meta' style='margin-top:5px;'>\" + meta + \"</div>\" : \"\") +\n",
    "    (s.note ? \"<div class='meta' style='margin-top:4px;font-style:italic;'>📝 \" + esc(s.note) + \"</div>\" : \"\") +\n",
    "    photoBlock +\n",
    "    \"</div>\";\n",
    "}\n",
    "\n",
    "function renderMobileCollection() {\n",
    "  const host = document.getElementById(\"mcol-list\");\n",
    "  const chipsEl = document.getElementById(\"mcol-filter-bar\");\n",
    "  const sumEl = document.getElementById(\"mcol-summary\");\n",
    "  if (!host) return;\n",
    "  updatePrivacyUiBadges();\n",
    "\n",
    "  const kw = String((document.getElementById(\"mcol-q\") || {}).value || \"\").trim();\n",
    "\n",
    "  if (_colSub === \"creators\") {\n",
    "    const idxObj = _buildCreatorIndexMob();\n",
    "    const allCreators = Object.keys(idxObj.map).map(function (k) { return idxObj.map[k]; });\n",
    "    const favCnt = allCreators.filter(function (c) { return c.is_favorite; }).length;\n",
    "    const supCnt = allCreators.filter(function (c) { return c.is_supporting; }).length;\n",
    "\n",
    "    if (chipsEl) {\n",
    "      let fHtml = [\n",
    "        [\"all\", \"全部 (\" + allCreators.length + \")\"],\n",
    "        [\"favorite\", \"❤️ 最愛 (\" + favCnt + \")\"],\n",
    "        [\"supporting\", \"✦ 贊助中 (\" + supCnt + \")\"],\n",
    "        [\"signed\", \"✍️ 有簽名\"],\n",
    "        [\"cross\", \"🌐 商業＋同人\"]\n",
    "      ].map(function (p) {\n",
    "        return \"<button type='button' class='chip \" + (_colFilter === p[0] ? \"on\" : \"\") + \"' onclick=\\\"setMobileColFilter('\" + p[0] + \"')\\\">\" + p[1] + \"</button>\";\n",
    "      }).join(\"\");\n",
    "      if (_colFilter === \"favorite\") {\n",
    "        const fgMap = {};\n",
    "        allCreators.forEach(function (c) { if (c.is_favorite && c.favorite_group) fgMap[c.favorite_group] = (fgMap[c.favorite_group] || 0) + 1; });\n",
    "        const fgs = Object.keys(fgMap);\n",
    "        if (fgs.length) {\n",
    "          fHtml += \"<div style='width:100%;display:flex;gap:5px;overflow-x:auto;padding-top:4px;'>\" +\n",
    "            \"<button type='button' class='chip \" + (_colFavGroup === \"all\" ? \"on\" : \"\") + \"' onclick=\\\"setMobileColFavGroup('all')\\\">全部最愛</button>\" +\n",
    "            fgs.map(function (fg) {\n",
    "              return \"<button type='button' class='chip \" + (_colFavGroup === fg ? \"on\" : \"\") + \"' onclick=\\\"setMobileColFavGroup('\" + escAttr(fg) + \"')\\\">\" + esc(fg) + \" (\" + fgMap[fg] + \")</button>\";\n",
    "            }).join(\"\") + \"</div>\";\n",
    "        }\n",
    "      }\n",
    "      chipsEl.innerHTML = fHtml;\n",
    "    }\n",
    "\n",
    "    let arr = allCreators.filter(function (c) {\n",
    "      if (_colFilter === \"favorite\") {\n",
    "        if (!c.is_favorite) return false;\n",
    "        if (_colFavGroup !== \"all\" && c.favorite_group !== _colFavGroup) return false;\n",
    "      }\n",
    "      if (_colFilter === \"supporting\" && !c.is_supporting) return false;\n",
    "      if (_colFilter === \"signed\" && !c.signatures.length) return false;\n",
    "      if (_colFilter === \"cross\" && !(c.commercial.length > 0 && (c.doujin.length > 0 || c.circles.length > 0))) return false;\n",
    "      if (kw) {\n",
    "        const hay = [c.name, c.favorite_group].concat(c.aliases, c.circles, c.roles).join(\" \");\n",
    "        if (!localFuzzyHit(kw, hay, \"\")) return false;\n",
    "      }\n",
    "      return true;\n",
    "    });\n",
    "\n",
    "    arr.sort(function (a, b) {\n",
    "      const wa = (a.is_favorite ? 2 : 0) + (a.is_supporting ? 1 : 0);\n",
    "      const wb = (b.is_favorite ? 2 : 0) + (b.is_supporting ? 1 : 0);\n",
    "      if (wb !== wa) return wb - wa;\n",
    "      const sa = a.signatures.length * 10 + a.commercial.length + a.doujin.length;\n",
    "      const sb = b.signatures.length * 10 + b.commercial.length + b.doujin.length;\n",
    "      return sb - sa || a.name.localeCompare(b.name, \"zh-Hant\");\n",
    "    });\n",
    "\n",
    "    if (sumEl) {\n",
    "      sumEl.textContent = \"共 \" + arr.length + \" 位創作者\" + (_privUnlocked ? \"（已合併 \" + _privSigMem.length + \" 筆私密簽名）\" : \"（🛡️ 公開模式）\");\n",
    "    }\n",
    "\n",
    "    if (!arr.length) {\n",
    "      host.innerHTML = \"<div class='card meta' style='text-align:center;padding:22px 12px;'>找不到符合條件的創作者紀錄。</div>\";\n",
    "      setupMobileAutoLoad(\"mob_collection\", null, function () {});\n",
    "      return;\n",
    "    }\n",
    "\n",
    "    const plats = _getMobPlatforms();\n",
    "    const platMap = {};\n",
    "    plats.forEach(function (pl) { platMap[pl.key] = pl; });\n",
    "    const supCls = _mSponsorBadgeStyle === \"violet\" ? \"msup-violet\" : (_mSponsorBadgeStyle === \"emerald\" ? \"msup-emerald\" : \"msup-royal\");\n",
    "    const supIco = _mSponsorBadgeStyle === \"violet\" ? \"👑\" : (_mSponsorBadgeStyle === \"emerald\" ? \"🛡️\" : \"✦\");\n",
    "\n",
    "    let cHtml = arr.slice(0, _mColLimit).map(function (c) {\n",
    "      const avUrl = c.avatar_media || (_showCovers ? c.rep_cover : \"\");\n",
    "      const bnUrl = c.banner_media || (_showCovers ? c.rep_cover : \"\");\n",
    "      const blur = (_mSafeMode || !_privUnlocked) && c.rep_is_doujin && !c.banner_media;\n",
    "      const bgStyle = bnUrl ? \"background-image:url('\" + escAttr(bnUrl) + \"');\" : \"\";\n",
    "      const bgCls = \"mposter-bg\" + (bnUrl ? \"\" : \" fallback\") + (blur ? \" mposter-blur\" : \"\");\n",
    "\n",
    "      const tags = [];\n",
    "      if (c.is_favorite) {\n",
    "        tags.push(\"<span class='mfav-pill'>❤️ \" + esc(c.favorite_group || \"最愛\") + \"</span>\");\n",
    "      }\n",
    "      if (c.is_supporting) {\n",
    "        const dots = (c.support_platforms || []).map(function (pk) {\n",
    "          const pl = platMap[pk];\n",
    "          if (!pl) return \"\";\n",
    "          const u = pk === \"x\" ? (c.links.x || c.links.twitter || \"\") : (c.links[pk] || \"\");\n",
    "          const ic = _M_PLAT_ICONS[pk] || \"•\";\n",
    "          if (u) {\n",
    "            return \"<a class='msup-dot' href='\" + escAttr(u) + \"' target='_blank' rel='noopener' onclick='event.stopPropagation()' style='background:\" + pl.color + \";'>\" + ic + \"</a>\";\n",
    "          }\n",
    "          return \"<span class='msup-dot' style='background:\" + pl.color + \";'>\" + ic + \"</span>\";\n",
    "        }).join(\"\");\n",
    "        tags.push(\"<span class='msup-pill \" + supCls + \"' onclick='event.stopPropagation()'>\" + supIco + \" 贊助中\" + dots + \"</span>\");\n",
    "      }\n",
    "      let pCnt = 0;\n",
    "      plats.forEach(function (pl) {\n",
    "        const u = pl.key === \"x\" ? (c.links.x || c.links.twitter || \"\") : (c.links[pl.key] || \"\");\n",
    "        if (u && pCnt < 2) {\n",
    "          pCnt++;\n",
    "          tags.push(\"<a class='mplat-pill' href='\" + escAttr(u) + \"' target='_blank' rel='noopener' onclick='event.stopPropagation()' style='background:\" + pl.color + \";'>\" + esc(pl.label) + \" ↗</a>\");\n",
    "        }\n",
    "      });\n",
    "\n",
    "      const stats = [];\n",
    "      if (c.commercial.length) stats.push(\"📘 商業 \" + c.commercial.length);\n",
    "      if (c.doujin.length) stats.push(\"🎨 同人 \" + c.doujin.length);\n",
    "      if (c.signatures.length) stats.push(\"✍️ 簽名 \" + c.signatures.length);\n",
    "      if (c.wishlist.length) stats.push(\"🛒 待購 \" + c.wishlist.length);\n",
    "\n",
    "      return \"<div class='mposter\" + (c.is_favorite ? \" fav\" : \"\") + \"' onclick=\\\"openCreatorSheet('\" + escAttr(c.name) + \"')\\\">\" +\n",
    "        \"<div class='\" + bgCls + \"'\" + (bgStyle ? \" style=\\\"\" + bgStyle + \"\\\"\" : \"\") + \"></div>\" +\n",
    "        \"<div class='mposter-scrim'></div>\" +\n",
    "        \"<div class='mposter-in'>\" +\n",
    "          \"<div class='mposter-av'>\" +\n",
    "            (avUrl ? \"<img data-sig-src='\" + escAttr(avUrl) + \"' referrerpolicy='no-referrer' loading='lazy' class='\" + (blur ? \"mposter-blur\" : \"\") + \"' onerror=\\\"this.style.display='none'\\\" />\" : esc(String(c.name || \"？\").slice(0, 1))) +\n",
    "          \"</div>\" +\n",
    "          \"<div class='mposter-bd'>\" +\n",
    "            (tags.length ? \"<div class='mposter-tags'>\" + tags.join(\"\") + \"</div>\" : \"\") +\n",
    "            \"<div class='mposter-nm'>\" + esc(c.name) + (c.roles.length ? \" <span style='font-size:.7rem;opacity:.82;font-weight:600;'>\" + esc(c.roles.slice(0, 2).join(\"・\")) + \"</span>\" : \"\") + \"</div>\" +\n",
    "            \"<div class='mposter-sub'>\" + (c.latest_date ? esc(c.latest_date) + \" · \" : \"\") + (stats.join(\" ｜ \") || \"查看作品 ›\") + \"</div>\" +\n",
    "          \"</div>\" +\n",
    "        \"</div></div>\";\n",
    "    }).join(\"\");\n",
    "    if (arr.length > _mColLimit) {\n",
    "      cHtml += \"<button type='button' id='mcol-more-btn' class='btn btn-gray' style='width:100%;margin-top:8px;' onclick='_mColLimit+=80;renderMobileCollection()'>➕ 往下滑自動展開創作者（剩餘 \" + (arr.length - _mColLimit) + \"）</button>\";\n",
    "    }\n",
    "    host.innerHTML = cHtml;\n",
    "    host.querySelectorAll(\"img[data-sig-src]\").forEach(function (img) {\n",
    "      const u = img.getAttribute(\"data-sig-src\");\n",
    "      if (u && typeof loadCoverIntoImg === \"function\") loadCoverIntoImg(img, u);\n",
    "    });\n",
    "    setupMobileAutoLoad(\"mob_collection\", document.getElementById(\"mcol-more-btn\"), function () {\n",
    "      _mColLimit += 80;\n",
    "      renderMobileCollection();\n",
    "    });\n",
    "    return;\n",
    "  }\n",
    "\n",
    "  if (_colSub === \"circles\") {\n",
    "    if (chipsEl) {\n",
    "      chipsEl.innerHTML = [[\"all\", \"全部社團\"], [\"owned\", \"📚 有已購作品\"], [\"notify\", \"🔔 新刊白名單\"]].map(function (p) {\n",
    "        return \"<button type='button' class='chip \" + (_colFilter === p[0] ? \"on\" : \"\") + \"' onclick=\\\"setMobileColFilter('\" + p[0] + \"')\\\">\" + p[1] + \"</button>\";\n",
    "      }).join(\"\");\n",
    "    }\n",
    "    const ownedByCircle = {};\n",
    "    (_purData || []).forEach(function (b) {\n",
    "      if (!b || !b.circle) return;\n",
    "      const ck = _normCreatorKeyMob(b.circle);\n",
    "      if (!ck) return;\n",
    "      ownedByCircle[ck] = (ownedByCircle[ck] || 0) + 1;\n",
    "    });\n",
    "    const seenC = {};\n",
    "    const cList = [];\n",
    "    (_circlesData || []).forEach(function (c) {\n",
    "      const nm = String((c && c.circle_name) || \"\").trim();\n",
    "      if (!nm) return;\n",
    "      const ck = _normCreatorKeyMob(nm);\n",
    "      if (seenC[ck]) return;\n",
    "      seenC[ck] = true;\n",
    "      const auths = Array.isArray(c.authors) ? c.authors : splitCreatorNamesMob(c.authors);\n",
    "      cList.push({ name: nm, authors: auths, owned: ownedByCircle[ck] || 0, notify: !!c.notify_new_releases });\n",
    "    });\n",
    "    (_purData || []).forEach(function (b) {\n",
    "      if (!b || !b.circle) return;\n",
    "      const nm = String(b.circle).trim();\n",
    "      const ck = _normCreatorKeyMob(nm);\n",
    "      if (!ck || seenC[ck]) return;\n",
    "      seenC[ck] = true;\n",
    "      cList.push({ name: nm, authors: splitCreatorNamesMob(b.illustrator || b.author), owned: ownedByCircle[ck] || 0, notify: false });\n",
    "    });\n",
    "    const filteredC = cList.filter(function (c) {\n",
    "      if (_colFilter === \"owned\" && c.owned <= 0) return false;\n",
    "      if (_colFilter === \"notify\" && !c.notify) return false;\n",
    "      if (kw) {\n",
    "        const hay = [c.name].concat(c.authors).join(\" \");\n",
    "        if (!localFuzzyHit(kw, hay, \"\")) return false;\n",
    "      }\n",
    "      return true;\n",
    "    }).sort(function (a, b) {\n",
    "      return b.owned - a.owned || a.name.localeCompare(b.name, \"zh-Hant\");\n",
    "    });\n",
    "    if (sumEl) {\n",
    "      const totalOwnedDj = filteredC.reduce(function (acc, c) { return acc + c.owned; }, 0);\n",
    "      sumEl.textContent = \"共 \" + filteredC.length + \" 個同人社團 · 關聯已購 \" + totalOwnedDj + \" 冊\";\n",
    "    }\n",
    "    if (!filteredC.length) {\n",
    "      host.innerHTML = \"<div class='card meta' style='text-align:center;padding:22px 12px;'>找不到符合條件的同人社團。</div>\";\n",
    "      setupMobileAutoLoad(\"mob_collection\", null, function () {});\n",
    "      return;\n",
    "    }\n",
    "    let cirHtml = filteredC.slice(0, _mColLimit).map(function (c) {\n",
    "      const badges = [];\n",
    "      badges.push(\"<span class='tag'>📚 已購 \" + c.owned + \" 冊</span>\");\n",
    "      if (c.notify) badges.push(\"<span class='tag badge-info'>🔔 新刊偵測</span>\");\n",
    "      return \"<div class='card' style='cursor:pointer;' onclick=\\\"openMobileCircleSheet('\" + escAttr(c.name) + \"')\\\">\" +\n",
    "        \"<div class='row' style='justify-content:space-between;'><strong>🎪 \" + esc(c.name) + \"</strong><span class='meta'>查看作品 ›</span></div>\" +\n",
    "        (c.authors.length ? \"<div class='meta' style='margin-top:3px;'>🎨 關聯繪師：\" + esc(c.authors.slice(0, 4).join(\"、\")) + \"</div>\" : \"\") +\n",
    "        \"<div style='display:flex;gap:5px;flex-wrap:wrap;margin-top:7px;'>\" + badges.join(\"\") + \"</div></div>\";\n",
    "    }).join(\"\");\n",
    "    if (filteredC.length > _mColLimit) {\n",
    "      cirHtml += \"<button type='button' id='mcol-more-btn' class='btn btn-gray' style='width:100%;margin-top:8px;' onclick='_mColLimit+=80;renderMobileCollection()'>➕ 往下滑自動展開社團（剩餘 \" + (filteredC.length - _mColLimit) + \"）</button>\";\n",
    "    }\n",
    "    host.innerHTML = cirHtml;\n",
    "    setupMobileAutoLoad(\"mob_collection\", document.getElementById(\"mcol-more-btn\"), function () {\n",
    "      _mColLimit += 80;\n",
    "      renderMobileCollection();\n",
    "    });\n",
    "    return;\n",
    "  }\n",
    "\n",
    "  // ✍️ 簽名收藏子頁\n",
    "  if (chipsEl) {\n",
    "    const fList = [[\"all\", \"全部簽名\"], [\"親筆簽名\", \"親筆簽名\"], [\"簽繪\", \"簽繪\"], [\"書籍\", \"書籍\"], [\"色紙\", \"色紙\"]];\n",
    "    if (_privUnlocked) fList.push([\"private\", \"🔒 僅私密\"]);\n",
    "    chipsEl.innerHTML = fList.map(function (p) {\n",
    "      return \"<button type='button' class='chip \" + (_colFilter === p[0] ? \"on\" : \"\") + \"' onclick=\\\"setMobileColFilter('\" + escAttr(p[0]) + \"')\\\">\" + p[1] + \"</button>\";\n",
    "    }).join(\"\");\n",
    "  }\n",
    "\n",
    "  const sigs = _getAllVisibleSignaturesMob().filter(function (s) {\n",
    "    if (_colFilter === \"private\" && s.visibility !== \"private\") return false;\n",
    "    if (_colFilter !== \"all\" && _colFilter !== \"private\") {\n",
    "      if (((s.sig_type || \"\") + \" \" + (s.item_type || \"\")).indexOf(_colFilter) < 0) return false;\n",
    "    }\n",
    "    if (kw) {\n",
    "      const hay = [s.item_title, s.signer, s.signer_role, s.event_name, s.channel, s.note, s.dedication].join(\" \");\n",
    "      if (!localFuzzyHit(kw, hay, \"\")) return false;\n",
    "    }\n",
    "    return true;\n",
    "  });\n",
    "\n",
    "  if (sumEl) {\n",
    "    sumEl.textContent = \"顯示 \" + sigs.length + \" 筆簽名\" + (_privUnlocked ? \"（含私密 \" + _privSigMem.length + \" 筆，僅存記憶體）\" : \"（🛡️ 公開模式，點右側按鈕可輸入 PIN 解鎖私密）\");\n",
    "  }\n",
    "\n",
    "  if (!sigs.length) {\n",
    "    host.innerHTML = \"<div class='card meta' style='text-align:center;padding:22px 12px;'>\" +\n",
    "      (_privUnlocked ? \"目前沒有符合條件的簽名收藏紀錄。\" : \"目前沒有公開簽名紀錄；若要查看私密簽名，請點「🛡️ 公開」輸入 PIN 碼解鎖。\") + \"</div>\";\n",
    "    setupMobileAutoLoad(\"mob_collection\", null, function () {});\n",
    "    return;\n",
    "  }\n",
    "\n",
    "  let sigHtml = sigs.slice(0, _mColLimit).map(function (s) { return _renderSignatureCardMob(s); }).join(\"\");\n",
    "  if (sigs.length > _mColLimit) {\n",
    "    sigHtml += \"<button type='button' id='mcol-more-btn' class='btn btn-gray' style='width:100%;margin-top:8px;' onclick='_mColLimit+=80;renderMobileCollection()'>➕ 往下滑自動展開簽名（剩餘 \" + (sigs.length - _mColLimit) + \"）</button>\";\n",
    "  }\n",
    "  host.innerHTML = sigHtml;\n",
    "  setupMobileAutoLoad(\"mob_collection\", document.getElementById(\"mcol-more-btn\"), function () {\n",
    "    _mColLimit += 80;\n",
    "    renderMobileCollection();\n",
    "  });\n",
    "  host.querySelectorAll(\"img[data-sig-src]\").forEach(function (imgEl) {\n",
    "    const u = imgEl.getAttribute(\"data-sig-src\");\n",
    "    if (u) loadCoverIntoImg(imgEl, u);\n",
    "  });\n",
    "}\n",
    "\n",
    "function openCreatorSheet(creatorName) {\n",
    "  const clean = String(creatorName || \"\").trim();\n",
    "  if (!clean) return;\n",
    "  const idxObj = _buildCreatorIndexMob();\n",
    "  const nk = _normCreatorKeyMob(clean);\n",
    "  const c = idxObj.map[idxObj.aliasToKey[nk] || nk];\n",
    "  if (!c) {\n",
    "    openSheet(\"👤 \" + clean, \"<div class='meta' style='padding:14px 0;text-align:center;'>目前書庫與簽名收藏中查無此創作者的關聯紀錄。</div>\");\n",
    "    return;\n",
    "  }\n",
    "\n",
    "  let body = \"\";\n",
    "  if (c.roles.length || c.aliases.length || c.circles.length) {\n",
    "    body += \"<div class='card' style='padding:10px 12px;'>\";\n",
    "    if (c.roles.length) body += \"<div style='margin-bottom:4px;display:flex;gap:4px;flex-wrap:wrap;'>\" + c.roles.map(function (r) { return \"<span class='tag'>\" + esc(r) + \"</span>\"; }).join(\"\") + \"</div>\";\n",
    "    if (c.aliases.length) body += \"<div class='meta'>別名：\" + esc(c.aliases.join(\"、\")) + \"</div>\";\n",
    "    if (c.circles.length) body += \"<div class='meta' style='margin-top:3px;'>🎪 關聯社團：\" + esc(c.circles.join(\"、\")) + \"</div>\";\n",
    "    body += \"</div>\";\n",
    "  }\n",
    "\n",
    "  body += \"<div class='stat-grid' style='margin-bottom:12px;'>\" +\n",
    "    \"<div class='stat-tile'><div class='stat-val'>\" + c.commercial.length + \"</div><div class='stat-lbl'>📘 商業書</div></div>\" +\n",
    "    \"<div class='stat-tile'><div class='stat-val'>\" + c.doujin.length + \"</div><div class='stat-lbl'>🎨 同人誌</div></div>\" +\n",
    "    \"<div class='stat-tile'><div class='stat-val'>\" + c.signatures.length + \"</div><div class='stat-lbl'>✍️ 簽名收藏</div></div>\" +\n",
    "    \"</div>\";\n",
    "\n",
    "  if (c.signatures.length) {\n",
    "    body += \"<div style='font-weight:800;font-size:.82rem;margin:8px 2px;'>✍️ 簽名收藏（\" + c.signatures.length + \"）</div>\";\n",
    "    c.signatures.forEach(function (s) { body += _renderSignatureCardMob(s); });\n",
    "  } else if (!_privUnlocked && _hasPrivatePin) {\n",
    "    body += \"<div class='card' style='padding:9px 12px;'><div class='row' style='justify-content:space-between;align-items:center;'>\" +\n",
    "      \"<span class='meta'>尚無公開簽名（可解鎖私密檢查是否收過）</span>\" +\n",
    "      \"<button type='button' class='btn btn-amber btn-sm' onclick='toggleMobilePrivacy()'>🔓 PIN 解鎖</button></div></div>\";\n",
    "  }\n",
    "\n",
    "  if (c.commercial.length) {\n",
    "    body += \"<div style='font-weight:800;font-size:.82rem;margin:8px 2px;'>📘 已購商業書（\" + c.commercial.length + \"）</div><div class='card' style='padding:8px 12px;'>\" +\n",
    "      c.commercial.slice(0, 25).map(function (b) {\n",
    "        return \"<div style='padding:5px 0;border-bottom:1px solid var(--m-border);font-size:.82rem;'>\" + esc(formatMobileDisplayTitle(b).text) +\n",
    "          (b.publisher ? \" <span class='meta'>(\" + esc(b.publisher) + \")</span>\" : \"\") + \"</div>\";\n",
    "      }).join(\"\") + \"</div>\";\n",
    "  }\n",
    "\n",
    "  if (c.doujin.length) {\n",
    "    body += \"<div style='font-weight:800;font-size:.82rem;margin:8px 2px;'>🎨 已購同人誌（\" + c.doujin.length + \"）</div><div class='card' style='padding:8px 12px;'>\" +\n",
    "      c.doujin.slice(0, 25).map(function (b) {\n",
    "        return \"<div style='padding:5px 0;border-bottom:1px solid var(--m-border);font-size:.82rem;'>\" + esc(formatMobileDisplayTitle(b).text) +\n",
    "          (b.circle ? \" <span class='meta'>[\" + esc(b.circle) + \"]</span>\" : \"\") + \"</div>\";\n",
    "      }).join(\"\") + \"</div>\";\n",
    "  }\n",
    "\n",
    "  if (c.wishlist.length) {\n",
    "    body += \"<div style='font-weight:800;font-size:.82rem;margin:8px 2px;'>🛒 待購清單（\" + c.wishlist.length + \"）</div><div class='card' style='padding:8px 12px;'>\" +\n",
    "      c.wishlist.slice(0, 15).map(function (b) {\n",
    "        return \"<div style='padding:5px 0;border-bottom:1px solid var(--m-border);font-size:.82rem;'>\" + esc(formatMobileDisplayTitle(b).text) + \"</div>\";\n",
    "      }).join(\"\") + \"</div>\";\n",
    "  }\n",
    "\n",
    "  openSheet(\"👤 \" + c.name, body);\n",
    "  const sb = document.getElementById(\"m-sheet-body\");\n",
    "  if (sb) {\n",
    "    sb.querySelectorAll(\"img[data-sig-src]\").forEach(function (imgEl) {\n",
    "      const u = imgEl.getAttribute(\"data-sig-src\");\n",
    "      if (u) loadCoverIntoImg(imgEl, u);\n",
    "    });\n",
    "  }\n",
    "}\n",
    "\n",
    "// =========================================================================\n",
    "// BookTracker Mobile v5.0.24 — views/more.js\n",
    "// 「📊 更多」分頁：發售月曆／斷集偵測 + 消費統計／追蹤系列 + App 啟動初始化\n",
    "// =========================================================================\n",
    "\n",
    "function setMobileMoreSub(sub) {\n",
    "  _moreSub = sub || \"cal\";\n",
    "  const bCal = document.getElementById(\"mmore-sub-cal\");\n",
    "  const bSt = document.getElementById(\"mmore-sub-stats\");\n",
    "  if (bCal) bCal.classList.toggle(\"on\", _moreSub === \"cal\");\n",
    "  if (bSt) bSt.classList.toggle(\"on\", _moreSub === \"stats\");\n",
    "  renderMobileMore();\n",
    "}\n",
    "\n",
    "function renderMobileMore() {\n",
    "  if (_moreSub === \"cal\") renderMobileCalTab();\n",
    "  else renderMobileStats();\n",
    "}\n",
    "\n",
    "function openSingleCalModal(b) {\n",
    "  if (!b) return;\n",
    "  const base = (_offlineSnap && _offlineSnap.webapp_url) || \"\";\n",
    "  const url = base ? (base + \"?action=ics&title=\" + encodeURIComponent(b.title || \"\") + \"&date=\" + encodeURIComponent(b.publish_date || \"\")) : \"\";\n",
    "  openSheet(\"📅 加入行事曆\", \"<div class='meta' style='margin-bottom:10px;'>\" + esc(b.title || \"\") + \"（\" + esc(b.publish_date || \"\") + \"）</div>\" +\n",
    "    (url ? \"<a class='btn btn-pri' style='width:100%;text-decoration:none;display:block;text-align:center;' href='\" + escAttr(url) + \"' target='_blank'>📥 下載 .ics 行事曆檔</a>\" : \"<div class='meta'>請先同步雲端網址</div>\"));\n",
    "}\n",
    "\n",
    "function setMobileCalMode(m) {\n",
    "  _mCalMode = m || \"release\";\n",
    "  renderMobileCalTab();\n",
    "}\n",
    "\n",
    "function shiftMobileCalMonth(delta) {\n",
    "  const today = _mTodayStr();\n",
    "  const baseYm = _mCalYm || today.slice(0, 7);\n",
    "  const parts = baseYm.split(\"-\").map(Number);\n",
    "  const d = new Date(parts[0], (parts[1] || 1) - 1 + delta, 1);\n",
    "  _mCalYm = d.getFullYear() + \"-\" + (\"0\" + (d.getMonth() + 1)).slice(-2);\n",
    "  renderMobileCalTab();\n",
    "}\n",
    "\n",
    "function _mobCalBookBucket(b, mode) {\n",
    "  if (mode !== \"release\") return \"purchased\";\n",
    "  return (b && b._calBucket) || (getBookAttrs(b).isEbook ? \"ebook\" : \"physical\");\n",
    "}\n",
    "\n",
    "function _renderMobCalBookCard(b, mode, dateStr, idxKey) {\n",
    "  const disp = formatMobileDisplayTitle(b);\n",
    "  const attrs = getBookAttrs(b);\n",
    "  const sens = _mSafeMode && isMobileSensitive(b, classifyMobileCat(b, attrs));\n",
    "  const bucket = _mobCalBookBucket(b, mode);\n",
    "  const key = b.book_key || b.title || \"\";\n",
    "  const badges = [];\n",
    "  if (dateStr) badges.push(\"<span class='tag'>\" + esc(dateStr) + \"</span>\");\n",
    "  if (disp.isSigned) badges.push(\"<span class='tag badge-warn'>✍️ 簽名</span>\");\n",
    "  if (isMobileCompletedBook(b)) badges.push(\"<span class='tag badge-ok'>🏁 完結</span>\");\n",
    "  if (b.rating) badges.push(\"<span class='tag badge-info'>\" + esc(fmtHalfStarMob(b.rating)) + \"</span>\");\n",
    "  const priceTxt = (b.sale_price || b.list_price) ? fmtMobilePrice(b, b.sale_price || b.list_price) : \"\";\n",
    "  const meta = [b.publisher, b.circle ? (\"🎪\" + b.circle) : \"\", b.location ? (\"🗄️\" + b.location) : \"\", priceTxt].filter(Boolean).map(esc).join(\" · \");\n",
    "  const pills = [renderCreatorPillsMob(b.author, \"✍️\"), renderCreatorPillsMob(b.illustrator, \"🎨\"), renderCreatorPillsMob(b.circle, \"🎪\")].filter(Boolean).join(\" \");\n",
    "  const thumbHtml = _showCovers\n",
    "    ? \"<div class='m-wl-thumb\" + (sens ? \" blur\" : \"\") + \"'>\" +\n",
    "      (b.cover_url ? \"<img data-cal-src='\" + escAttr(b.cover_url) + \"' data-cal-ck='\" + escAttr(\"bk_\" + (b.record_id || key)) + \"' referrerpolicy='no-referrer' loading='lazy' alt='' />\" : \"\") +\n",
    "      \"<span>📘</span></div>\"\n",
    "    : \"\";\n",
    "  const icsBtn = (mode === \"release\" && b.publish_date)\n",
    "    ? \"<button type='button' class='btn btn-gray btn-sm' onclick=\\\"openSingleCalModal({title:'\" + escAttr(b.title || \"\") + \"',publish_date:'\" + escAttr(String(b.publish_date || \"\").slice(0, 10)) + \"'})\\\">📅</button>\"\n",
    "    : \"\";\n",
    "  return \"<div class='card' style='padding:10px 11px;'>\" +\n",
    "    \"<div class='row' style='justify-content:space-between;align-items:flex-start;gap:9px;'>\" +\n",
    "    thumbHtml +\n",
    "    \"<div style='min-width:0;flex:1;'>\" +\n",
    "    (badges.length ? \"<div style='display:flex;flex-wrap:wrap;gap:4px;margin-bottom:4px;'>\" + badges.join(\"\") + \"</div>\" : \"\") +\n",
    "    \"<div style='font-weight:800;font-size:.88rem;line-height:1.3;word-break:break-word;'>\" + esc(disp.text) + \"</div>\" +\n",
    "    (meta ? \"<div class='meta' style='margin-top:3px;'>\" + meta + \"</div>\" : \"\") +\n",
    "    (b.reading_note ? \"<div class='meta' style='margin-top:3px;color:var(--m-txt2);'>📝 \" + esc(b.reading_note) + \"</div>\" : \"\") +\n",
    "    (pills ? \"<div style='margin-top:5px;display:flex;flex-wrap:wrap;gap:4px;'>\" + pills + \"</div>\" : \"\") +\n",
    "    \"</div>\" +\n",
    "    \"<div style='display:flex;flex-direction:column;gap:5px;flex-shrink:0;'>\" +\n",
    "    \"<button type='button' class='btn btn-gray btn-sm' onclick=\\\"openEditBookSheet('\" + escAttr(bucket) + \"','\" + escAttr(key) + \"')\\\">✏️</button>\" +\n",
    "    icsBtn +\n",
    "    \"</div></div></div>\";\n",
    "}\n",
    "\n",
    "function _hydrateMobCalImages(rootEl) {\n",
    "  if (!rootEl || !_showCovers) return;\n",
    "  rootEl.querySelectorAll(\"img[data-cal-src]\").forEach(function (imgEl) {\n",
    "    const u = imgEl.getAttribute(\"data-cal-src\");\n",
    "    const ck = imgEl.getAttribute(\"data-cal-ck\") || u;\n",
    "    if (u) loadCoverIntoImg(imgEl, u, ck);\n",
    "  });\n",
    "}\n",
    "\n",
    "function openMobileCalDaySheet(isoDate) {\n",
    "  const entry = (_mCalDayCache || {})[isoDate];\n",
    "  const arr = (entry && entry.items) || [];\n",
    "  const mode = (entry && entry.mode) || _mCalMode || \"bought\";\n",
    "  const modeLbl = mode === \"release\" ? \"🗓️ 發售待購\" : (mode === \"finished\" ? \"📖 完讀書單\" : \"🛍️ 入手書單\");\n",
    "  if (!arr.length) {\n",
    "    openSheet(modeLbl + \"｜\" + isoDate, \"<div class='meta' style='text-align:center;padding:16px 0;'>當日無書籍紀錄</div>\");\n",
    "    return;\n",
    "  }\n",
    "  const body = arr.map(function (b, i) {\n",
    "    return _renderMobCalBookCard(b, mode, \"\", \"day_\" + i);\n",
    "  }).join(\"\");\n",
    "  openSheet(modeLbl + \"｜\" + isoDate + \"（\" + arr.length + \" 冊）\", body);\n",
    "  _hydrateMobCalImages(document.getElementById(\"m-sheet-body\"));\n",
    "}\n",
    "\n",
    "function _renderMobileCoverCalendarHtml(mode) {\n",
    "  const today = _mTodayStr();\n",
    "  const ym = _mCalYm || today.slice(0, 7);\n",
    "  const parts = ym.split(\"-\").map(Number);\n",
    "  const yr = parts[0], mo = parts[1];\n",
    "  const firstDow = new Date(yr, mo - 1, 1).getDay();\n",
    "  const daysInMonth = new Date(yr, mo, 0).getDate();\n",
    "  const byDay = {};\n",
    "  const monthItems = [];\n",
    "  let sumNtd = 0;\n",
    "  let sumJpy = 0;\n",
    "  const srcList = (mode === \"release\")\n",
    "    ? (_wlData.physical || []).map(function (x) { return Object.assign({ _calBucket: \"physical\" }, x); })\n",
    "        .concat((_wlData.ebook || []).map(function (x) { return Object.assign({ _calBucket: \"ebook\" }, x); }))\n",
    "    : (_purData || []);\n",
    "  let undatedBoughtCnt = 0;\n",
    "  srcList.forEach(function (b) {\n",
    "    if (!b) return;\n",
    "    let dStr = \"\";\n",
    "    if (mode === \"release\") dStr = normalizeMobileIsoDate(b.publish_date);\n",
    "    else if (mode === \"bought\") {\n",
    "      dStr = normalizeMobileIsoDate(b.date);\n",
    "      if (!dStr) undatedBoughtCnt++;\n",
    "    } else dStr = normalizeMobileIsoDate(parseMobileFinishedDate(b.note || \"\"));\n",
    "    if (dStr && dStr.slice(0, 7) === ym) {\n",
    "      const dd = parseInt(dStr.slice(8, 10), 10);\n",
    "      if (dd >= 1 && dd <= daysInMonth) {\n",
    "        if (!byDay[dd]) byDay[dd] = [];\n",
    "        byDay[dd].push(b);\n",
    "        monthItems.push({ dStr: dStr, book: b });\n",
    "        const p = Number(b.sale_price || b.list_price || 0) || 0;\n",
    "        if (isJpyBookMob(b)) sumJpy += p;\n",
    "        else sumNtd += p;\n",
    "      }\n",
    "    }\n",
    "  });\n",
    "  let totalInMonth = monthItems.length;\n",
    "  const nextDayCache = {};\n",
    "\n",
    "  let html = \"<div class='card' style='padding:10px;'>\" +\n",
    "    \"<div class='row' style='justify-content:space-between;margin-bottom:4px;'>\" +\n",
    "    \"<button type='button' class='btn btn-gray btn-sm' style='min-height:38px;min-width:44px;' onclick='shiftMobileCalMonth(-1)'>◀</button>\" +\n",
    "    \"<div style='text-align:center;'>\" +\n",
    "    \"<strong style='font-size:.9rem;'>\" + yr + \" 年 \" + mo + \" 月（\" + totalInMonth + \" 冊）</strong>\" +\n",
    "    ((sumNtd > 0 || sumJpy > 0) ? \"<div class='meta' style='margin-top:1px;'>\" + esc(fmtDualCurrencyMob(sumNtd, sumJpy)) + \"</div>\" : \"\") +\n",
    "    \"</div>\" +\n",
    "    \"<button type='button' class='btn btn-gray btn-sm' style='min-height:38px;min-width:44px;' onclick='shiftMobileCalMonth(1)'>▶</button>\" +\n",
    "    \"</div>\" +\n",
    "    \"<div class='meta' style='text-align:center;margin-bottom:6px;font-size:.71rem;'>👆 點任一有書的日期格即可展開當日完整書名清單</div>\" +\n",
    "    \"<div class='mcal-grid'>\" +\n",
    "    [\"日\", \"一\", \"二\", \"三\", \"四\", \"五\", \"六\"].map(function (w) { return \"<div class='mcal-hd'>\" + w + \"</div>\"; }).join(\"\");\n",
    "  for (let b = 0; b < firstDow; b++) html += \"<div></div>\";\n",
    "  for (let d = 1; d <= daysInMonth; d++) {\n",
    "    const iso = ym + \"-\" + (\"0\" + d).slice(-2);\n",
    "    const arr = byDay[d] || [];\n",
    "    if (arr.length) nextDayCache[iso] = { mode: mode, items: arr };\n",
    "    let rep = arr[0];\n",
    "    if (arr.length > 1) {\n",
    "      for (let k = 0; k < arr.length; k++) { if (arr[k].cover_url) { rep = arr[k]; break; } }\n",
    "    }\n",
    "    let inner = \"<div class='mcal-day'>\" + d + \"</div>\";\n",
    "    if (rep && rep.cover_url && _showCovers) {\n",
    "      const sens = _mSafeMode && isMobileSensitive(rep, classifyMobileCat(rep, getBookAttrs(rep)));\n",
    "      inner += \"<div class='mcal-thumb-wrap\" + (sens ? \" blur\" : \"\") + \"'>\" +\n",
    "        \"<img class='mcal-thumb' data-cal-src='\" + escAttr(rep.cover_url) + \"' data-cal-ck='\" + escAttr(\"bk_\" + (rep.record_id || rep.book_key || rep.title)) + \"' referrerpolicy='no-referrer' loading='lazy' alt='' />\" +\n",
    "        \"<span>📘</span></div>\";\n",
    "    } else if (arr.length) {\n",
    "      inner += \"<div class='mcal-cnt'>📘\" + arr.length + \"</div>\";\n",
    "    }\n",
    "    if (arr.length > 1) inner += \"<div class='mcal-cnt'>+\" + (arr.length - 1) + \"</div>\";\n",
    "    const clickAttr = arr.length ? (\" onclick=\\\"openMobileCalDaySheet('\" + iso + \"')\\\"\") : \"\";\n",
    "    html += \"<div class='mcal-cell\" + (arr.length ? \" has-books\" : \"\") + (iso === today ? \" today\" : \"\") + \"'\" + clickAttr + \">\" + inner + \"</div>\";\n",
    "  }\n",
    "  html += \"</div></div>\";\n",
    "  _mCalDayCache = nextDayCache;\n",
    "  return { html: html, monthItems: monthItems, yr: yr, mo: mo, sumNtd: sumNtd, sumJpy: sumJpy, undatedBoughtCnt: undatedBoughtCnt };\n",
    "}\n",
    "\n",
    "function renderMobileCalTab() {\n",
    "  const host = document.getElementById(\"mmore-body\");\n",
    "  if (!host) return;\n",
    "  const today = _mTodayStr();\n",
    "  let html = \"<div class='seg-bar'>\" +\n",
    "    \"<button type='button' class='seg-btn\" + (_mCalMode === \"release\" ? \" on\" : \"\") + \"' onclick=\\\"setMobileCalMode('release')\\\">🗓️ 未來發售</button>\" +\n",
    "    \"<button type='button' class='seg-btn\" + (_mCalMode === \"bought\" ? \" on\" : \"\") + \"' onclick=\\\"setMobileCalMode('bought')\\\">🛍️ 入手書封</button>\" +\n",
    "    \"<button type='button' class='seg-btn\" + (_mCalMode === \"finished\" ? \" on\" : \"\") + \"' onclick=\\\"setMobileCalMode('finished')\\\">📖 完讀書封</button>\" +\n",
    "    \"</div>\";\n",
    "  const calObj = _renderMobileCoverCalendarHtml(_mCalMode);\n",
    "  html += calObj.html;\n",
    "\n",
    "  if (_mCalMode !== \"release\") {\n",
    "    const modeLbl = _mCalMode === \"finished\" ? \"📖 本月完讀書單明細\" : \"🛍️ 本月入手書單明細\";\n",
    "    const mItems = calObj.monthItems.slice().sort(function (a, b) {\n",
    "      return b.dStr.localeCompare(a.dStr) || String(a.book.title || \"\").localeCompare(String(b.book.title || \"\"), \"zh-Hant\");\n",
    "    });\n",
    "    const spendSub = (calObj.sumNtd > 0 || calObj.sumJpy > 0) ? (\" · \" + fmtDualCurrencyMob(calObj.sumNtd, calObj.sumJpy)) : \"\";\n",
    "    html += \"<div style='font-weight:800;font-size:.82rem;margin:6px 2px;'>\" + modeLbl + \"（\" + calObj.yr + \"/\" + calObj.mo + \" 共 \" + mItems.length + \" 冊\" + esc(spendSub) + \"）</div>\";\n",
    "    if (!mItems.length) {\n",
    "      html += \"<div class='card meta' style='text-align:center;padding:18px 12px;'>本月尚無\" + (_mCalMode === \"finished\" ? \"完讀\" : \"入手\") + \"紀錄，點上方 ◀ ▶ 可切換其他月份。</div>\";\n",
    "    } else {\n",
    "      html += mItems.slice(0, 100).map(function (it, idx) {\n",
    "        return _renderMobCalBookCard(it.book, _mCalMode, it.dStr, \"m_\" + idx);\n",
    "      }).join(\"\");\n",
    "    }\n",
    "    if (_mCalMode === \"bought\" && calObj.undatedBoughtCnt > 0) {\n",
    "      html += \"<div class='meta' style='text-align:center;padding:8px 4px;font-size:.73rem;'>ℹ️ 另有 \" + calObj.undatedBoughtCnt + \" 冊未填具體購買日期（如舊表匯入），皆完整保留於「🖼️ 書架」中。</div>\";\n",
    "    }\n",
    "    host.innerHTML = html;\n",
    "    _hydrateMobCalImages(host);\n",
    "    return;\n",
    "  }\n",
    "\n",
    "  const upcoming = (_wlData.physical || []).concat(_wlData.ebook || []).filter(function (b) {\n",
    "    const d = String(b.publish_date || \"\").slice(0, 10);\n",
    "    return d && d >= today;\n",
    "  }).sort(function (a, b) {\n",
    "    return String(a.publish_date || \"\").localeCompare(String(b.publish_date || \"\"));\n",
    "  });\n",
    "\n",
    "  const serVols = {};\n",
    "  (_purData || []).forEach(function (b) {\n",
    "    if (!b || classifyMobileCat(b, getBookAttrs(b)) === \"doujin\" || b.circle) return;\n",
    "    const sn = seriesNameOf(b);\n",
    "    if (!sn) return;\n",
    "    const st = (_seriesStatuses && _seriesStatuses[sn]) || \"\";\n",
    "    if (st === \"暫緩\" || st === \"棄坑\" || st === \"paused\" || st === \"dropped\") return;\n",
    "    const n = parseVolNumStrict(b);\n",
    "    if (n > 0 && n <= 200 && Math.floor(n) === n) {\n",
    "      if (!serVols[sn]) serVols[sn] = {};\n",
    "      serVols[sn][n] = true;\n",
    "    }\n",
    "  });\n",
    "\n",
    "  const gaps = [];\n",
    "  Object.keys(serVols).forEach(function (sn) {\n",
    "    const nums = Object.keys(serVols[sn]).map(Number).sort(function (a, b) { return a - b; });\n",
    "    if (nums.length < 2) return;\n",
    "    const maxV = nums[nums.length - 1];\n",
    "    const missing = [];\n",
    "    for (let v = 1; v < maxV; v++) if (!serVols[sn][v]) missing.push(v);\n",
    "    if (missing.length > 0 && missing.length <= 15) gaps.push({ series: sn, missing: missing, maxV: maxV });\n",
    "  });\n",
    "  gaps.sort(function (a, b) { return a.missing.length - b.missing.length; });\n",
    "\n",
    "  html += \"<div style='font-weight:800;font-size:.82rem;margin:6px 2px;'>📅 即將發售待購（\" + upcoming.length + \"）</div>\";\n",
    "  if (!upcoming.length) {\n",
    "    html += \"<div class='card meta' style='text-align:center;'>近期尚無預定發售的待購書籍</div>\";\n",
    "  } else {\n",
    "    html += upcoming.slice(0, 30).map(function (b) {\n",
    "      return \"<div class='card' style='padding:10px 12px;'>\" +\n",
    "        \"<div class='row' style='justify-content:space-between;'><span class='tag'>\" + esc(String(b.publish_date).slice(0, 10)) + \"</span>\" +\n",
    "        \"<span class='meta'>\" + esc(b.publisher || \"\") + \"</span></div>\" +\n",
    "        \"<div style='font-weight:800;font-size:.88rem;margin-top:4px;'>\" + esc(formatMobileDisplayTitle(b).text) + \"</div></div>\";\n",
    "    }).join(\"\");\n",
    "  }\n",
    "\n",
    "  html += \"<div style='font-weight:800;font-size:.82rem;margin:10px 2px 6px;'>🧩 疑似缺集提醒（\" + gaps.length + \" 系列）</div>\";\n",
    "  if (!gaps.length) {\n",
    "    html += \"<div class='card meta' style='text-align:center;'>太棒了！目前商業書架沒有偵測到集數斷層。</div>\";\n",
    "  } else {\n",
    "    html += gaps.slice(0, 30).map(function (g) {\n",
    "      return \"<div class='card' style='padding:10px 12px;cursor:pointer;' onclick=\\\"openSeriesDrawer('\" + escAttr(g.series) + \"')\\\">\" +\n",
    "        \"<div style='font-weight:800;font-size:.88rem;'>\" + esc(g.series) + \"</div>\" +\n",
    "        \"<div class='meta' style='margin-top:3px;'>缺第 \" + esc(g.missing.join(\"、\")) + \" 集（目前收到第 \" + g.maxV + \" 集）</div></div>\";\n",
    "    }).join(\"\");\n",
    "  }\n",
    "\n",
    "  host.innerHTML = html;\n",
    "  _hydrateMobCalImages(host);\n",
    "}\n",
    "\n",
    "async function renderMobileStats() {\n",
    "  const host = document.getElementById(\"mmore-body\");\n",
    "  if (!host) return;\n",
    "  let sumNtd = 0;\n",
    "  let sumJpy = 0;\n",
    "  (_purData || []).forEach(function (b) {\n",
    "    const p = Number(b.sale_price || b.list_price || 0) || 0;\n",
    "    if (isJpyBookMob(b)) sumJpy += p;\n",
    "    else sumNtd += p;\n",
    "  });\n",
    "\n",
    "  const sigCount = (_pubSigsData || []).length + (_privUnlocked ? _privSigMem.length : 0);\n",
    "\n",
    "  let html = \"<div class='stat-grid' style='margin-bottom:12px;'>\" +\n",
    "    \"<div class='stat-tile'><div class='stat-val'>\" + (_purData || []).length + \"</div><div class='stat-lbl'>🖼️ 已購總冊數</div></div>\" +\n",
    "    \"<div class='stat-tile'><div class='stat-val'>\" + ((_wlData.physical || []).length + (_wlData.ebook || []).length) + \"</div><div class='stat-lbl'>🛒 待購總冊數</div></div>\" +\n",
    "    \"<div class='stat-tile'><div class='stat-val'>\" + sigCount + \"</div><div class='stat-lbl'>✍️ 簽名收藏</div></div></div>\";\n",
    "\n",
    "  html += \"<div class='card'>\" +\n",
    "    \"<div style='font-weight:800;font-size:.88rem;margin-bottom:6px;'>💰 累計藏書花費</div>\" +\n",
    "    \"<div style='font-size:1.15rem;font-weight:900;color:var(--m-accent);'>\" + esc(fmtDualCurrencyMob(sumNtd,sumJpy)) + \"</div>\" +\n",
    "    \"<div class='meta' style='margin-top:4px;'>創作人主檔：\" + (_personsData || []).length + \" 位 · 同人社團：\" + (_circlesData || []).length + \" 個</div></div>\";\n",
    "\n",
    "  html += \"<div style='font-weight:800;font-size:.82rem;margin:10px 2px 6px;'>⭐ 追蹤系列清單（\" + (_trackedData || []).length + \"）</div>\";\n",
    "  if (!(_trackedData || []).length) {\n",
    "    html += \"<div class='card meta' style='text-align:center;'>目前尚無追蹤系列紀錄</div>\";\n",
    "  } else {\n",
    "    html += (_trackedData || []).slice(0, 60).map(function (t) {\n",
    "      return \"<div class='card' style='padding:10px 12px;'>\" +\n",
    "        \"<div class='row' style='justify-content:space-between;'><div style='font-weight:800;font-size:.88rem;'>\" + esc(t.series_name || \"\") + \"</div>\" +\n",
    "        \"<span class='tag'>\" + (t.enabled ? \"追蹤中\" : \"已停用\") + \"</span></div>\" +\n",
    "        \"<div class='meta' style='margin-top:3px;'>已買 \" + (t.bought_count || 0) + \" · 待買 \" + (t.wishlist_count || 0) + (t.max_vol ? \" · 最高 \" + esc(t.max_vol) : \"\") + \"</div></div>\";\n",
    "    }).join(\"\");\n",
    "  }\n",
    "  host.innerHTML = html;\n",
    "  _hydrateMobCalImages(host);\n",
    "}\n",
    "\n",
    "// =========================================================================\n",
    "// App 啟動初始化\n",
    "// =========================================================================\n",
    "(function bootstrapMobileApp() {\n",
    "  try {\n",
    "    const savedCovOv = JSON.parse(localStorage.getItem(\"bt_mob_series_cov_v1\") || \"{}\") || {};\n",
    "    _seriesCovOv = Object.assign({}, _seriesCovOv, savedCovOv);\n",
    "  } catch (_) {}\n",
    "\n",
    "  if (window.ZXingWASM && typeof window.ZXingWASM.prepareZXingModule === \"function\") {\n",
    "    try {\n",
    "      window.ZXingWASM.prepareZXingModule({\n",
    "        overrides: { locateFile: function (p) { return \"https://cdn.jsdelivr.net/npm/zxing-wasm@2.2.4/dist/reader/\" + p; } }\n",
    "      });\n",
    "    } catch (_) {}\n",
    "  }\n",
    "\n",
    "  const qInp = document.getElementById(\"q\");\n",
    "  if (qInp) {\n",
    "    qInp.addEventListener(\"keydown\", function (ev) {\n",
    "      if (ev.key === \"Enter\") { ev.preventDefault(); doSearch(); }\n",
    "    });\n",
    "  }\n",
    "\n",
    "  window.addEventListener(\"beforeunload\", function () {\n",
    "    _privUnlocked = false;\n",
    "    _privSigMem = [];\n",
    "  });\n",
    "\n",
    "  loadOfflineCache();\n",
    "  updatePrivacyUiBadges();\n",
    "  switchMobileTab(\"scan\");\n",
    "  syncOfflineCache(false);\n",
    "})();\n",
    "  </script>\n",
    "</body>\n",
    "</html>"
  ].join("");
  // === MOBILE_HTML_END ===
}


// ==================== v4.14.0：500 萬儲存格配額監控、隱藏鎖定表同步與 Google Drive 分塊備份 ====================

function getSheetQuota_() {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  const sheets = ss.getSheets();
  const MAX_CELLS = 5000000;
  let usedCells = 0;
  const perSheet = [];
  for (let i = 0; i < sheets.length; i++) {
    const sh = sheets[i];
    const rows = sh.getMaxRows();
    const cols = sh.getMaxColumns();
    const cells = rows * cols;
    usedCells += cells;
    perSheet.push({
      name: sh.getName(),
      hidden: sh.isSheetHidden(),
      max_rows: rows,
      max_cols: cols,
      data_rows: Math.max(0, sh.getLastRow() - 1),
      cells: cells
    });
  }
  const usagePct = Math.round((usedCells * 10000.0) / MAX_CELLS) / 100.0;
  return {
    used_cells: usedCells,
    max_cells: MAX_CELLS,
    usage_pct: usagePct,
    warning: usagePct >= 70.0,
    critical: usagePct >= 85.0,
    sheet_count: sheets.length,
    per_sheet: perSheet
  };
}


function syncHiddenTable_(tableName, rows) {
  const tableMap = {
    "category_overrides": { name: SHEET_CATEGORY_OVERRIDES, headers: CATEGORY_OVERRIDES_HEADERS, hidden: true },
    "series_relations": { name: SHEET_SERIES_RELATIONS, headers: SERIES_RELATIONS_HEADERS, hidden: true },
    "decisions": { name: SHEET_DECISIONS, headers: DECISIONS_HEADERS, hidden: true },
    "source_links": { name: SHEET_SOURCE_LINKS, headers: SOURCE_LINKS_HEADERS, hidden: true },
    "persons": { name: SHEET_PERSONS, headers: PERSONS_HEADERS, hidden: false, color: "#1d4ed8", legacyName: "_人物主檔" },
    "person_external_ids": { name: SHEET_PERSON_EXTERNAL_IDS, headers: PERSON_EXTERNAL_IDS_HEADERS, hidden: true },
    "signatures_public": { name: SHEET_SIGNATURES_PUBLIC, headers: SIGNATURES_HEADERS, hidden: false, color: "#92400e" },
    "signatures_private": { name: SHEET_SIGNATURES_PRIVATE, headers: SIGNATURES_HEADERS, hidden: true }
  };
  const spec = tableMap[String(tableName || "").trim()];
  if (!spec) throw new Error("不支援的備份分頁：" + tableName);
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  if (spec.legacyName && !ss.getSheetByName(spec.name)) {
    const legSh = ss.getSheetByName(spec.legacyName);
    if (legSh) {
      try { legSh.setName(spec.name); } catch (_) {}
    }
  }
  const sh = spec.hidden
    ? ensureHiddenSheet_(ss, spec.name, spec.headers)
    : ensureSheet_(ss, spec.name, spec.headers, spec.color || "#92400e");
  const out = [];
  for (let i = 0; i < rows.length; i++) {
    const obj = rows[i] || {};
    const line = [];
    for (let c = 0; c < spec.headers.length; c++) {
      const k = spec.headers[c];
      const v = (obj[k] !== undefined && obj[k] !== null) ? obj[k] : "";
      line.push(typeof v === "object" ? JSON.stringify(v) : String(v));
    }
    out.push(line);
  }
  safeRewriteSheetRows_(sh, spec.headers.length, out, false, false);
  if (spec.hidden) {
    try { sh.hideSheet(); } catch (_) {}
  } else {
    try { sh.showSheet(); } catch (_) {}
  }
  if (isSheetProtectionEnabled_()) {
    try { ensureSingleSheetProtected_(sh); } catch (_) {}
  }
  return { table_name: tableName, sheet_name: spec.name, hidden: spec.hidden, rows: out.length };
}


function getOrCreateBackupFolder_(folderName) {
  const fname = String(folderName || "BookTracker_Backups").trim() || "BookTracker_Backups";
  const it = DriveApp.getFoldersByName(fname);
  if (it.hasNext()) return it.next();
  return DriveApp.createFolder(fname);
}


function pruneDriveBackups_(folder, keepCount) {
  const keep = Math.max(1, parseInt(keepCount || 30, 10) || 30);
  const files = [];
  const it = folder.getFiles();
  while (it.hasNext()) {
    const f = it.next();
    const nm = f.getName();
    if (nm.indexOf("BookTracker_DB_") === 0) {
      files.push({ file: f, name: nm, ts: f.getDateCreated().getTime() });
    }
  }
  files.sort(function (a, b) { return a.ts - b.ts; });
  const pruned = [];
  while (files.length > keep) {
    const oldest = files.shift();
    try {
      oldest.file.setTrashed(true);
      pruned.push(oldest.name);
    } catch (_) {}
  }
  return pruned;
}


/**
 * v4.15.0：公開授權入口函式（於 Apps Script 編輯器上方下拉選單選擇「authorizeDriveBackup」點「▶ 執行」即可完成 Google Drive 授權並建立資料夾）
 */
function authorizeDriveBackup() {
  const folder = getOrCreateBackupFolder_("BookTracker_Backups");
  const url = folder.getUrl();
  Logger.log("✅ Google Drive 備份授權完成！資料夾網址：" + url);
  return { ok: true, folder_name: folder.getName(), folder_id: folder.getId(), folder_url: url };
}


function driveBackupList_(folderName) {
  const folder = getOrCreateBackupFolder_(folderName);
  const items = [];
  const it = folder.getFiles();
  while (it.hasNext()) {
    const f = it.next();
    const nm = f.getName();
    if (nm.indexOf("BookTracker_DB_") !== 0) continue;
    items.push({
      file_id: f.getId(),
      filename: nm,
      size_bytes: f.getSize(),
      created_at: Utilities.formatDate(f.getDateCreated(), Session.getScriptTimeZone(), "yyyy-MM-dd HH:mm:ss")
    });
  }
  items.sort(function (a, b) { return String(b.created_at).localeCompare(String(a.created_at)); });
  return { folder_name: folder.getName(), folder_id: folder.getId(), folder_url: folder.getUrl(), count: items.length, files: items };
}


function driveBackupUpload_(body) {
  const folder = getOrCreateBackupFolder_(body.folder_name || "BookTracker_Backups");
  const filename = String(body.filename || ("BookTracker_DB_" + Utilities.formatDate(new Date(), Session.getScriptTimeZone(), "yyyy-MM-dd") + ".db.zip")).trim();
  const b64 = String(body.content_b64 || "");
  if (!b64) throw new Error("缺少備份檔案內容");
  const bytes = Utilities.base64Decode(b64);
  const blob = Utilities.newBlob(bytes, "application/octet-stream", filename);
  // 若同日已有同名檔，先移至垃圾桶避免重複堆疊
  const dupIt = folder.getFilesByName(filename);
  while (dupIt.hasNext()) {
    try { dupIt.next().setTrashed(true); } catch (_) {}
  }
  const created = folder.createFile(blob);
  const pruned = pruneDriveBackups_(folder, body.keep_count || 30);
  return {
    ok: true,
    file_id: created.getId(),
    filename: created.getName(),
    size_bytes: created.getSize(),
    folder_id: folder.getId(),
    folder_url: folder.getUrl(),
    pruned_drive: pruned
  };
}


function _getChunkSubfolder_(parentFolder, uploadId, createIfMissing) {
  const subName = ".bt_chunks_" + String(uploadId || "").replace(/[^A-Za-z0-9_\-]/g, "");
  const it = parentFolder.getFoldersByName(subName);
  if (it.hasNext()) return it.next();
  return createIfMissing ? parentFolder.createFolder(subName) : null;
}


function driveBackupInit_(body) {
  const folder = getOrCreateBackupFolder_(body.folder_name || "BookTracker_Backups");
  const sub = _getChunkSubfolder_(folder, body.upload_id, true);
  return { ok: true, upload_id: body.upload_id, temp_folder_id: sub.getId() };
}


function driveBackupChunk_(body) {
  const folder = getOrCreateBackupFolder_(body.folder_name || "BookTracker_Backups");
  const sub = _getChunkSubfolder_(folder, body.upload_id, true);
  const idx = parseInt(body.chunk_index || 0, 10) || 0;
  const bytes = Utilities.base64Decode(String(body.content_b64 || ""));
  const cname = "chunk_" + ("0000" + idx).slice(-4) + ".bin";
  sub.createFile(Utilities.newBlob(bytes, "application/octet-stream", cname));
  return { ok: true, upload_id: body.upload_id, chunk_index: idx, bytes: bytes.length };
}


function driveBackupFinalize_(body) {
  const folder = getOrCreateBackupFolder_(body.folder_name || "BookTracker_Backups");
  const sub = _getChunkSubfolder_(folder, body.upload_id, false);
  if (!sub) throw new Error("找不到分塊暫存目錄：" + body.upload_id);
  const totalChunks = parseInt(body.total_chunks || 0, 10) || 0;
  const merged = [];
  for (let i = 0; i < totalChunks; i++) {
    const cname = "chunk_" + ("0000" + i).slice(-4) + ".bin";
    const it = sub.getFilesByName(cname);
    if (!it.hasNext()) throw new Error("缺少分塊檔案：" + cname);
    const chunkBytes = it.next().getBlob().getBytes();
    for (let b = 0; b < chunkBytes.length; b++) merged.push(chunkBytes[b]);
  }
  const filename = String(body.filename || "BookTracker_DB.db.zip").trim();
  const dupIt = folder.getFilesByName(filename);
  while (dupIt.hasNext()) {
    try { dupIt.next().setTrashed(true); } catch (_) {}
  }
  const created = folder.createFile(Utilities.newBlob(merged, "application/octet-stream", filename));
  try { sub.setTrashed(true); } catch (_) {}
  const pruned = pruneDriveBackups_(folder, body.keep_count || 30);
  return {
    ok: true,
    file_id: created.getId(),
    filename: created.getName(),
    size_bytes: created.getSize(),
    folder_id: folder.getId(),
    folder_url: folder.getUrl(),
    chunks_merged: totalChunks,
    pruned_drive: pruned
  };
}


// ==================== v5.0.18：Telegram 24H 雲端 Webhook 接手引擎 ====================

function tgEscapeHtml_(s) {
  return String(s || "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}

function tgApiPost_(token, method, payload) {
  try {
    const resp = UrlFetchApp.fetch("https://api.telegram.org/bot" + token + "/" + method, {
      method: "post",
      contentType: "application/json",
      muteHttpExceptions: true,
      payload: JSON.stringify(payload || {})
    });
    return JSON.parse(resp.getContentText() || "{}");
  } catch (err) {
    Logger.log("tgApiPost_ error (" + method + "): " + err);
    return { ok: false, error: String(err) };
  }
}

function tgScannerBtn_(scannerUrl, label) {
  if (!scannerUrl || scannerUrl.indexOf("https://") !== 0) return null;
  // 個人與群組 100% 相容：一律使用標準 url 按鈕以外部瀏覽器直開，絕不觸發群組 BUTTON_TYPE_INVALID
  return { text: label || "🌐 外部瀏覽器開啟手機版", url: scannerUrl };
}

const TG_WL_FILTERS_ = ["phys", "eb", "rel", "unrel", "all"];
const TG_WL_FILTER_LABELS_ = {
  phys: "📦 實體待購",
  eb: "📱 電子待購",
  rel: "🔥 已發售待買",
  unrel: "⏳ 未來未發售",
  all: "📚 全部待購"
};
const TG_WL_SORTS_ = ["pub_asc", "pub_desc", "added_desc", "publisher", "title"];
const TG_WL_SORT_LABELS_ = {
  pub_asc: "📅 出版 舊→新",
  pub_desc: "📅 出版 新→舊",
  added_desc: "🆕 加入新→舊",
  publisher: "🏢 出版社",
  title: "🔤 書名"
};
const TG_NB_FILTERS_ = ["focus", "vip", "tracked", "all"];
const TG_NB_FILTER_LABELS_ = {
  focus: "👑 關注+追蹤",
  vip: "👑 僅特別關注",
  tracked: "⭐ 僅追蹤續集",
  all: "🆕 全部新書"
};
const TG_NB_TIMES_ = ["all", "future", "month", "released"];
const TG_NB_TIME_LABELS_ = {
  all: "📅 全部時間",
  future: "⏳ 未來未發售",
  month: "📆 本月發售",
  released: "✅ 已發售"
};
const TG_NB_SORTS_ = ["vip_first", "pub_asc", "pub_desc", "publisher"];
const TG_NB_SORT_LABELS_ = {
  vip_first: "👑 關注優先",
  pub_asc: "📅 出版 舊→新",
  pub_desc: "📅 出版 新→舊",
  publisher: "🏢 出版社"
};
const TG_UPCOMING_DAYS_ = [7, 14, 30, 60, 365];
const TG_UPCOMING_DAY_LABELS_ = {
  7: "7 天內",
  14: "14 天內",
  30: "30 天內",
  60: "60 天內",
  365: "全部未來"
};

function tgGetDisplayPrefs_() {
  const def = {
    wl_filter: "phys",
    wl_sort: "pub_asc",
    nb_filter: "focus",
    nb_time: "all",
    nb_sort: "vip_first",
    upcoming_days: 30,
    page_size: 10
  };
  try {
    const raw = PropertiesService.getScriptProperties().getProperty(PROP_TG_DISPLAY_PREFS);
    if (!raw) return def;
    const p = JSON.parse(raw) || {};
    const ps = parseInt(p.page_size, 10);
    const ud = parseInt(p.upcoming_days, 10);
    return {
      wl_filter: TG_WL_FILTERS_.indexOf(p.wl_filter) >= 0 ? p.wl_filter : def.wl_filter,
      wl_sort: TG_WL_SORTS_.indexOf(p.wl_sort) >= 0 ? p.wl_sort : def.wl_sort,
      nb_filter: TG_NB_FILTERS_.indexOf(p.nb_filter) >= 0 ? p.nb_filter : def.nb_filter,
      nb_time: TG_NB_TIMES_.indexOf(p.nb_time) >= 0 ? p.nb_time : def.nb_time,
      nb_sort: TG_NB_SORTS_.indexOf(p.nb_sort) >= 0 ? p.nb_sort : def.nb_sort,
      upcoming_days: TG_UPCOMING_DAYS_.indexOf(ud) >= 0 ? ud : def.upcoming_days,
      page_size: [5, 10, 15, 20].indexOf(ps) >= 0 ? ps : 10
    };
  } catch (_) {
    return def;
  }
}

function tgNextInArr_(cur, arr) {
  const i = arr.indexOf(cur);
  return arr[(i >= 0 ? i + 1 : 0) % arr.length];
}

function tgSortWishlistItems_(items, sortBy) {
  function pd_(r) { return String(r["出版日"] || "").trim().slice(0, 10); }
  function ti_(r) { return String(r["書名"] || "").trim().toLowerCase(); }
  const out = items.slice();
  if (sortBy === "pub_desc") {
    out.sort(function (a, b) {
      const pa = pd_(a.r), pb = pd_(b.r);
      if (!!pa !== !!pb) return pa ? -1 : 1;
      if (pa !== pb) return pb.localeCompare(pa);
      return ti_(a.r).localeCompare(ti_(b.r));
    });
    return out;
  }
  if (sortBy === "added_desc") {
    out.sort(function (a, b) {
      const da = String(a.r["新增日期"] || a.r["更新時間"] || "").trim();
      const db = String(b.r["新增日期"] || b.r["更新時間"] || "").trim();
      if (da !== db) return db.localeCompare(da);
      return b.idx - a.idx;
    });
    return out;
  }
  if (sortBy === "publisher") {
    out.sort(function (a, b) {
      const pubA = String(a.r["出版社"] || "").trim() || "\uffff";
      const pubB = String(b.r["出版社"] || "").trim() || "\uffff";
      if (pubA !== pubB) return pubA.localeCompare(pubB);
      const pa = pd_(a.r) || "9999-99-99", pb = pd_(b.r) || "9999-99-99";
      if (pa !== pb) return pa.localeCompare(pb);
      return ti_(a.r).localeCompare(ti_(b.r));
    });
    return out;
  }
  if (sortBy === "title") {
    out.sort(function (a, b) {
      const cmp = ti_(a.r).localeCompare(ti_(b.r));
      if (cmp !== 0) return cmp;
      return (pd_(a.r) || "9999-99-99").localeCompare(pd_(b.r) || "9999-99-99");
    });
    return out;
  }
  out.sort(function (a, b) {
    const pa = pd_(a.r), pb = pd_(b.r);
    if (!!pa !== !!pb) return pa ? -1 : 1;
    if (pa !== pb) return (pa || "9999-99-99").localeCompare(pb || "9999-99-99");
    return ti_(a.r).localeCompare(ti_(b.r));
  });
  return out;
}

function tgSortNewbooks_(items, sortBy) {
  function pd_(b) { return String(b.publish_date || "").trim().slice(0, 10); }
  function ti_(b) { return String(b.title || "").trim().toLowerCase(); }
  function rk_(b) { return b.is_vip ? 0 : ((b.is_tracked || b.status === "tracked") ? 1 : 2); }
  const out = items.slice();
  if (sortBy === "pub_asc") {
    out.sort(function (a, b) {
      const pa = pd_(a), pb = pd_(b);
      if (!!pa !== !!pb) return pa ? -1 : 1;
      if (pa !== pb) return (pa || "9999-99-99").localeCompare(pb || "9999-99-99");
      if (rk_(a) !== rk_(b)) return rk_(a) - rk_(b);
      return ti_(a).localeCompare(ti_(b));
    });
    return out;
  }
  if (sortBy === "pub_desc") {
    out.sort(function (a, b) {
      const pa = pd_(a), pb = pd_(b);
      if (!!pa !== !!pb) return pa ? -1 : 1;
      if (pa !== pb) return pb.localeCompare(pa);
      if (rk_(a) !== rk_(b)) return rk_(a) - rk_(b);
      return ti_(a).localeCompare(ti_(b));
    });
    return out;
  }
  if (sortBy === "publisher") {
    out.sort(function (a, b) {
      const pubA = String(a.publisher || "").trim() || "\uffff";
      const pubB = String(b.publisher || "").trim() || "\uffff";
      if (pubA !== pubB) return pubA.localeCompare(pubB);
      const pa = pd_(a) || "9999-99-99", pb = pd_(b) || "9999-99-99";
      if (pa !== pb) return pa.localeCompare(pb);
      return ti_(a).localeCompare(ti_(b));
    });
    return out;
  }
  out.sort(function (a, b) {
    if (rk_(a) !== rk_(b)) return rk_(a) - rk_(b);
    const pa = pd_(a), pb = pd_(b);
    if (!!pa !== !!pb) return pa ? -1 : 1;
    if (pa !== pb) return (pa || "9999-99-99").localeCompare(pb || "9999-99-99");
    return ti_(a).localeCompare(ti_(b));
  });
  return out;
}

function tgMainMenuMarkup_(scannerUrl) {
  const rows = [
    [
      { text: "📅 近期發售新書", callback_data: "m:week" },
      { text: "🛒 待購清單總覽", callback_data: "m:wl" }
    ],
    [
      { text: "🧩 斷集缺卷清單", callback_data: "m:gap:0" },
      { text: "📊 書庫統計總覽", callback_data: "m:stats" }
    ],
    [
      { text: "🆕 新書清單總覽", callback_data: "m:new" },
      { text: "✍️ 簽名書清單", callback_data: "m:sig:0" }
    ],
    [
      { text: "🔍 查書與拍照說明", callback_data: "m:search" },
      { text: "🎨 社團／創作者", callback_data: "m:creators" }
    ]
  ];
  const btn = tgScannerBtn_(scannerUrl);
  if (btn) rows.push([btn]);
  return { inline_keyboard: rows };
}

function tgScannerMarkup_(scannerUrl) {
  const rows = [[{ text: "🏠 開啟功能主選單", callback_data: "m:home" }]];
  const btn = tgScannerBtn_(scannerUrl);
  if (btn) rows.push([btn]);
  return { inline_keyboard: rows };
}

function tgTopCreatorsAndCircles_(st) {
  const auMap = {};
  const cirMap = {};
  [st.purchased || [], st.wishlist || [], st.ebook_wishlist || []].forEach(function (arr) {
    arr.forEach(function (r) {
      ["作者", "繪師"].forEach(function (k) {
        String(r[k] || "").replace(/／/g, "/").split("/").forEach(function (p) {
          const n = p.trim();
          if (n.length >= 2) auMap[n] = (auMap[n] || 0) + 1;
        });
      });
      const c = String(r["社團"] || "").trim();
      if (c.length >= 2) cirMap[c] = (cirMap[c] || 0) + 1;
    });
  });
  const topAu = Object.keys(auMap).map(function (k) { return [k, auMap[k]]; }).sort(function (a, b) { return b[1] - a[1]; }).slice(0, 6);
  const topCir = Object.keys(cirMap).map(function (k) { return [k, cirMap[k]]; }).sort(function (a, b) { return b[1] - a[1]; }).slice(0, 4);
  return { topAu: topAu, topCir: topCir };
}

function tgRenderMenuView_(routeKey, st, scannerUrl) {
  const parts = String(routeKey || "m:home").split(":");
  const sec = parts[1] || "home";
  const homeBtn = { text: "🏠 返回主選單", callback_data: "m:home" };
  const todayStr = Utilities.formatDate(new Date(), Session.getScriptTimeZone(), "yyyy-MM-dd");

  if (sec === "home") {
    return {
      text: "📚 <b>BookTracker 24H 追書選單</b>\n點下方按鈕直接在聊天室瀏覽待購、新書、簽名書與統計，或直接輸入 <b>ISBN／書名</b> 查書一鍵入庫！",
      markup: tgMainMenuMarkup_(scannerUrl)
    };
  }
  if (sec === "week") {
    const prefs = tgGetDisplayPrefs_();
    let days = prefs.upcoming_days;
    if (parts.length > 2) {
      const rawD = String(parts[2] || "").trim().toLowerCase();
      if (rawD === "all") days = 365;
      else {
        const parsedD = parseInt(rawD, 10);
        if (TG_UPCOMING_DAYS_.indexOf(parsedD) >= 0) days = parsedD;
      }
    }
    let page = Math.max(0, parseInt(parts[3] || "0", 10) || 0);
    const endDate = Utilities.formatDate(new Date(Date.now() + days * 86400000), Session.getScriptTimeZone(), "yyyy-MM-dd");
    const items = [];
    const seen = {};
    [["📦 實體", st.wishlist || []], ["📱 電子", st.ebook_wishlist || []]].forEach(function (g) {
      g[1].forEach(function (r) {
        const pd = String(r["出版日"] || "").slice(0, 10);
        const ti = String(r["書名"] || "").trim();
        const k = ti.toLowerCase();
        if (pd && pd >= todayStr && pd <= endDate && ti && !seen[k]) {
          seen[k] = true;
          items.push({ pd: pd, title: ti, src: g[0] });
        }
      });
    });
    const snapW = (typeof loadMobileNewbooksSnapshot_ === "function") ? (loadMobileNewbooksSnapshot_() || {}) : {};
    const snapArr = Array.isArray(snapW.newbooks) ? snapW.newbooks : (Array.isArray(snapW.books) ? snapW.books : []);
    snapArr.forEach(function (b) {
      if (!(b.is_vip || b.is_tracked || b.status === "tracked")) return;
      const pd = String(b.publish_date || "").slice(0, 10);
      const ti = String(b.title || "").trim();
      const k = ti.toLowerCase();
      if (pd && pd >= todayStr && pd <= endDate && ti && !seen[k]) {
        seen[k] = true;
        items.push({ pd: pd, title: ti, src: b.is_vip ? "👑 關注" : "⭐ 續集" });
      }
    });
    items.sort(function (a, b) { return a.pd.localeCompare(b.pd) || a.title.localeCompare(b.title); });
    const dayLbl = TG_UPCOMING_DAY_LABELS_[days] || (days + " 天內");
    const perPage = prefs.page_size;
    const maxPage = Math.max(0, Math.floor((Math.max(1, items.length) - 1) / perPage));
    if (page > maxPage) page = maxPage;
    const chunk = items.slice(page * perPage, (page + 1) * perPage);
    let txt = "📅 <b>近期發售（" + dayLbl + "・共 " + items.length + " 本・第 " + (page + 1) + "/" + (maxPage + 1) + " 頁）</b>\n";
    txt += !chunk.length
      ? "目前此區間內暫無待購或關注書籍發售，可點下方按鈕拉長天數或切換查看全部新書。"
      : chunk.map(function (it, i) {
          return (page * perPage + i + 1) + ". <code>" + it.pd + "</code> 《" + tgEscapeHtml_(it.title) + "》(" + it.src + ")";
        }).join("\n");
    const dayRow = [
      { text: days === 7 ? "• 7天" : "7天", callback_data: "m:week:7:0" },
      { text: days === 14 ? "• 14天" : "14天", callback_data: "m:week:14:0" },
      { text: days === 30 ? "• 30天" : "30天", callback_data: "m:week:30:0" },
      { text: days === 60 ? "• 60天" : "60天", callback_data: "m:week:60:0" },
      { text: days === 365 ? "• 全部" : "全部", callback_data: "m:week:365:0" }
    ];
    const navW = [];
    if (page > 0) navW.push({ text: "⬅️ 上頁", callback_data: "m:week:" + days + ":" + (page - 1) });
    if (page < maxPage) navW.push({ text: "➡️ 下頁", callback_data: "m:week:" + days + ":" + (page + 1) });
    navW.push(homeBtn);
    return {
      text: txt,
      markup: {
        inline_keyboard: [
          dayRow,
          [{ text: "🆕 改看新書清單總覽（可切全部／未來）", callback_data: "m:new" }],
          navW
        ]
      }
    };
  }
  if (sec === "wl") {
    const prefs = tgGetDisplayPrefs_();
    let kind = prefs.wl_filter;
    let sortBy = prefs.wl_sort;
    let page = 0;
    if (parts.length === 3 && TG_WL_FILTERS_.indexOf(parts[2]) >= 0) {
      kind = parts[2];
    } else if (parts.length === 4) {
      if (TG_WL_FILTERS_.indexOf(parts[2]) >= 0) kind = parts[2];
      if (TG_WL_SORTS_.indexOf(parts[3]) >= 0) sortBy = parts[3];
      else page = Math.max(0, parseInt(parts[3] || "0", 10) || 0);
    } else if (parts.length >= 5) {
      if (TG_WL_FILTERS_.indexOf(parts[2]) >= 0) kind = parts[2];
      if (TG_WL_SORTS_.indexOf(parts[3]) >= 0) sortBy = parts[3];
      page = Math.max(0, parseInt(parts[4] || "0", 10) || 0);
    }
    const phys = (st.wishlist || []).map(function (r, i) { return { b: "📦", r: r, idx: i }; });
    const eb = (st.ebook_wishlist || []).map(function (r, i) { return { b: "📱", r: r, idx: i + 100000 }; });
    const mixed = phys.concat(eb);
    let srcArr = phys;
    if (kind === "eb") srcArr = eb;
    else if (kind === "rel") {
      srcArr = mixed.filter(function (it) {
        const pd = String(it.r["出版日"] || "").trim().slice(0, 10);
        return pd && pd <= todayStr;
      });
    } else if (kind === "unrel") {
      srcArr = mixed.filter(function (it) {
        const pd = String(it.r["出版日"] || "").trim().slice(0, 10);
        return pd && pd > todayStr;
      });
    } else if (kind === "all") {
      srcArr = mixed;
    } else {
      kind = "phys";
      srcArr = phys;
    }
    const sorted = tgSortWishlistItems_(srcArr, sortBy);
    const lbl = TG_WL_FILTER_LABELS_[kind] || "📦 實體待購";
    const sortLbl = TG_WL_SORT_LABELS_[sortBy] || "📅 出版近→遠";
    const perPage = prefs.page_size;
    const maxPage = Math.max(0, Math.floor((Math.max(1, sorted.length) - 1) / perPage));
    if (page > maxPage) page = maxPage;
    const chunk = sorted.slice(page * perPage, (page + 1) * perPage);
    const showBadge = (kind === "rel" || kind === "unrel" || kind === "all");
    let txt = "🛒 <b>" + lbl + "（共 " + sorted.length + " 本・第 " + (page + 1) + "/" + (maxPage + 1) + " 頁）</b>\n<i>排序：" + sortLbl + "</i>\n";
    txt += !chunk.length ? "目前沒有符合此條件的待購書籍，可點下方按鈕切換篩選。" : chunk.map(function (it, i) {
      const idx = page * perPage + i + 1;
      const r = it.r;
      const pr = r["優惠價"] || r["定價"] || "";
      const pd = String(r["出版日"] || "").slice(0, 10);
      const meta = [r["出版社"] || "", pd, pr ? ("$" + pr) : ""].filter(Boolean).join("｜");
      const pfx = showBadge ? (it.b + " ") : "";
      return idx + ". " + pfx + "《" + tgEscapeHtml_(r["書名"] || "") + "》" + (meta ? ("\n   <i>" + tgEscapeHtml_(meta) + "</i>") : "");
    }).join("\n");
    const nextKind = tgNextInArr_(kind, TG_WL_FILTERS_);
    const nextSort = tgNextInArr_(sortBy, TG_WL_SORTS_);
    const nav = [];
    if (page > 0) nav.push({ text: "⬅️ 上頁", callback_data: "m:wl:" + kind + ":" + sortBy + ":" + (page - 1) });
    if (page < maxPage) nav.push({ text: "➡️ 下頁", callback_data: "m:wl:" + kind + ":" + sortBy + ":" + (page + 1) });
    nav.push(homeBtn);
    return {
      text: txt,
      markup: {
        inline_keyboard: [
          [
            { text: kind === "phys" ? "• 📦 實體" : "📦 實體", callback_data: "m:wl:phys:" + sortBy + ":0" },
            { text: kind === "eb" ? "• 📱 電子" : "📱 電子", callback_data: "m:wl:eb:" + sortBy + ":0" },
            { text: kind === "rel" ? "• 🔥 已發售" : "🔥 已發售", callback_data: "m:wl:rel:" + sortBy + ":0" },
            { text: kind === "unrel" ? "• ⏳ 未發售" : "⏳ 未發售", callback_data: "m:wl:unrel:" + sortBy + ":0" }
          ],
          [
            { text: "📚 篩選：" + lbl + " ▸", callback_data: "m:wl:" + nextKind + ":" + sortBy + ":0" },
            { text: "🔄 " + sortLbl + " ▸", callback_data: "m:wl:" + kind + ":" + nextSort + ":0" }
          ],
          nav
        ]
      }
    };
  }
  if (sec === "new") {
    const prefs = tgGetDisplayPrefs_();
    let scope = prefs.nb_filter;
    let tWin = prefs.nb_time;
    let sortBy = prefs.nb_sort;
    let page = 0;
    if (parts.length === 3) {
      if (TG_NB_FILTERS_.indexOf(parts[2]) >= 0) scope = parts[2];
      else page = Math.max(0, parseInt(parts[2] || "0", 10) || 0);
    } else if (parts.length >= 6) {
      if (TG_NB_FILTERS_.indexOf(parts[2]) >= 0) scope = parts[2];
      if (TG_NB_TIMES_.indexOf(parts[3]) >= 0) tWin = parts[3];
      if (TG_NB_SORTS_.indexOf(parts[4]) >= 0) sortBy = parts[4];
      page = Math.max(0, parseInt(parts[5] || "0", 10) || 0);
    }
    const snap = (typeof loadMobileNewbooksSnapshot_ === "function") ? (loadMobileNewbooksSnapshot_() || {}) : {};
    const rawBooks = Array.isArray(snap.newbooks) ? snap.newbooks : (Array.isArray(snap.books) ? snap.books : []);
    const monthStr = todayStr.slice(0, 7);
    let scoped = rawBooks;
    if (scope === "vip") scoped = rawBooks.filter(function (b) { return !!b.is_vip; });
    else if (scope === "tracked") scoped = rawBooks.filter(function (b) { return !!(b.is_tracked || b.status === "tracked"); });
    else if (scope === "all") {
      scoped = rawBooks.filter(function (b) {
        return b.status !== "purchased" && b.status !== "wishlist" && !b.dismissed && !b.is_blacklisted;
      });
    } else {
      scope = "focus";
      scoped = rawBooks.filter(function (b) { return !!(b.is_vip || b.is_tracked || b.status === "tracked"); });
    }
    let timed = scoped;
    if (tWin === "future") {
      timed = scoped.filter(function (b) { return String(b.publish_date || "").trim().slice(0, 10) > todayStr; });
    } else if (tWin === "month") {
      timed = scoped.filter(function (b) { return String(b.publish_date || "").trim().slice(0, 7) === monthStr; });
    } else if (tWin === "released") {
      timed = scoped.filter(function (b) {
        const pd = String(b.publish_date || "").trim().slice(0, 10);
        return pd && pd <= todayStr;
      });
    } else {
      tWin = "all";
    }
    const books = tgSortNewbooks_(timed, sortBy);
    const scopeLbl = TG_NB_FILTER_LABELS_[scope] || "👑 關注+追蹤";
    const timeLbl = TG_NB_TIME_LABELS_[tWin] || "📅 全部時間";
    const sortLbl = TG_NB_SORT_LABELS_[sortBy] || "👑 關注優先";
    const perPage = prefs.page_size;
    const maxPage = Math.max(0, Math.floor((Math.max(1, books.length) - 1) / perPage));
    if (page > maxPage) page = maxPage;
    const chunk = books.slice(page * perPage, (page + 1) * perPage);
    let txt = "🆕 <b>" + scopeLbl + "｜" + timeLbl + "（共 " + books.length + " 本・第 " + (page + 1) + "/" + (maxPage + 1) + " 頁）</b>\n<i>排序：" + sortLbl + (snap.updated_at ? ("｜更新：" + tgEscapeHtml_(snap.updated_at)) : "") + "</i>\n";
    txt += !chunk.length ? "目前沒有符合此條件的新書（可點下方按鈕切換範圍或時間區間）。" : chunk.map(function (b, i) {
      const idx = page * perPage + i + 1;
      const tag = b.is_vip ? "👑" : ((b.is_tracked || b.status === "tracked") ? "⭐" : "•");
      const pub = String(b.publisher || "");
      const pd = String(b.publish_date || "").slice(0, 10);
      const tail = (pub || pd) ? ("（" + tgEscapeHtml_([pub, pd].filter(Boolean).join(" ")) + "）") : "";
      return idx + ". " + tag + "《" + tgEscapeHtml_(b.title || "") + "》" + tail;
    }).join("\n");
    const nextTime = tgNextInArr_(tWin, TG_NB_TIMES_);
    const nextSort = tgNextInArr_(sortBy, TG_NB_SORTS_);
    const nav = [];
    if (page > 0) nav.push({ text: "⬅️ 上頁", callback_data: "m:new:" + scope + ":" + tWin + ":" + sortBy + ":" + (page - 1) });
    if (page < maxPage) nav.push({ text: "➡️ 下頁", callback_data: "m:new:" + scope + ":" + tWin + ":" + sortBy + ":" + (page + 1) });
    nav.push(homeBtn);
    return {
      text: txt,
      markup: {
        inline_keyboard: [
          [
            { text: scope === "focus" ? "• 👑 關注+追蹤" : "👑 關注+追蹤", callback_data: "m:new:focus:" + tWin + ":" + sortBy + ":0" },
            { text: scope === "vip" ? "• 👑 VIP" : "👑 VIP", callback_data: "m:new:vip:" + tWin + ":" + sortBy + ":0" },
            { text: scope === "tracked" ? "• ⭐ 續集" : "⭐ 續集", callback_data: "m:new:tracked:" + tWin + ":" + sortBy + ":0" },
            { text: scope === "all" ? "• 🆕 全部" : "🆕 全部", callback_data: "m:new:all:" + tWin + ":" + sortBy + ":0" }
          ],
          [
            { text: timeLbl + " ▸", callback_data: "m:new:" + scope + ":" + nextTime + ":" + sortBy + ":0" },
            { text: "🔄 " + sortLbl + " ▸", callback_data: "m:new:" + scope + ":" + tWin + ":" + nextSort + ":0" }
          ],
          nav
        ]
      }
    };
  }
  if (sec === "gap") {
    return {
      text: "🧩 <b>斷集缺卷偵測</b>\n完整跨系列斷集分析請於電腦在線輪詢模式查看，或點下方開啟手機版「📊 更多 → 斷集」瀏覽。",
      markup: tgScannerMarkup_(scannerUrl)
    };
  }
  if (sec === "stats") {
    const pur = st.purchased || [];
    const wl = st.wishlist || [];
    const ewl = st.ebook_wishlist || [];
    let sig = 0;
    [pur, wl, ewl].forEach(function (arr) {
      arr.forEach(function (r) { if (normalizeSignedJs_(r["簽名書"]) === "是") sig++; });
    });
    return {
      text: "📊 <b>BookTracker 雲端書庫統計</b>\n• ✅ 已購買藏書：<b>" + pur.length + "</b> 本\n• 📦 實體待購買：<b>" + wl.length + "</b> 本\n• 📱 電子待購買：<b>" + ewl.length + "</b> 本\n• ✍️ 簽名書收藏：<b>" + sig + "</b> 本",
      markup: { inline_keyboard: [[{ text: "🛒 看待購清單", callback_data: "m:wl" }, { text: "✍️ 看簽名書", callback_data: "m:sig:0" }], [homeBtn]] }
    };
  }
  if (sec === "sig") {
    const prefs = tgGetDisplayPrefs_();
    let page = Math.max(0, parseInt(parts[2] || "0", 10) || 0);
    const sigRows = [];
    [["✅ 已購", st.purchased || []], ["📦 待購", st.wishlist || []], ["📱 電子待購", st.ebook_wishlist || []]].forEach(function (g) {
      g[1].forEach(function (r) { if (normalizeSignedJs_(r["簽名書"]) === "是") sigRows.push([g[0], r]); });
    });
    const perPage = prefs.page_size;
    const maxPage = Math.max(0, Math.floor((Math.max(1, sigRows.length) - 1) / perPage));
    if (page > maxPage) page = maxPage;
    const chunk = sigRows.slice(page * perPage, (page + 1) * perPage);
    let txt = "✍️ <b>簽名書清單（共 " + sigRows.length + " 本・第 " + (page + 1) + "/" + (maxPage + 1) + " 頁）</b>\n";
    txt += !chunk.length ? "書單中尚無 Y 欄已標記「簽名書=是」的書籍。" : chunk.map(function (it, i) {
      return (page * perPage + i + 1) + ". " + it[0] + "《" + tgEscapeHtml_(it[1]["書名"] || "") + "》";
    }).join("\n");
    const nav = [];
    if (page > 0) nav.push({ text: "⬅️ 上頁", callback_data: "m:sig:" + (page - 1) });
    if (page < maxPage) nav.push({ text: "➡️ 下頁", callback_data: "m:sig:" + (page + 1) });
    nav.push(homeBtn);
    return { text: txt, markup: { inline_keyboard: [nav] } };
  }
  if (sec === "search") {
    const rowsS = [[homeBtn]];
    const btn = tgScannerBtn_(scannerUrl);
    if (btn) rowsS.unshift([btn]);
    return {
      text: "🔍 <b>直接查書說明</b>\n• 直接輸入 <b>13 碼 ISBN</b> 或 <b>書名關鍵字</b> 立即比對書庫並一鍵入庫！\n• 群組可直接點選單按鈕或輸入 <code>/menu</code>、<code>/circle 社團</code>、<code>/author 作者</code>。",
      markup: { inline_keyboard: rowsS }
    };
  }
  if (sec === "creators") {
    const top = tgTopCreatorsAndCircles_(st);
    const kb = [];
    for (let i = 0; i < top.topAu.length; i += 2) {
      const r = [{ text: "🖋️ " + top.topAu[i][0].slice(0, 12) + " (" + top.topAu[i][1] + ")", callback_data: "m:cr_a:" + i }];
      if (top.topAu[i + 1]) r.push({ text: "🖋️ " + top.topAu[i + 1][0].slice(0, 12) + " (" + top.topAu[i + 1][1] + ")", callback_data: "m:cr_a:" + (i + 1) });
      kb.push(r);
    }
    for (let i = 0; i < top.topCir.length; i += 2) {
      const r = [{ text: "🎨 " + top.topCir[i][0].slice(0, 12) + " (" + top.topCir[i][1] + ")", callback_data: "m:cr_c:" + i }];
      if (top.topCir[i + 1]) r.push({ text: "🎨 " + top.topCir[i + 1][0].slice(0, 12) + " (" + top.topCir[i + 1][1] + ")", callback_data: "m:cr_c:" + (i + 1) });
      kb.push(r);
    }
    kb.push([homeBtn]);
    return { text: "🎨 <b>熱門創作者與同人社團快選</b>\n點下方按鈕查看藏書，或輸入 <code>/author 名字</code>／<code>/circle 社團</code>。", markup: { inline_keyboard: kb } };
  }
  if (sec === "cr_a" || sec === "cr_c") {
    const idx = parseInt(parts[2] || "0", 10) || 0;
    const top = tgTopCreatorsAndCircles_(st);
    const arr = sec === "cr_a" ? top.topAu : top.topCir;
    let txt = "找不到指定的創作者或社團。";
    if (arr[idx]) {
      const name = arr[idx][0];
      const kw = name.toLowerCase();
      const hits = [];
      [["✅ 已購", st.purchased || []], ["📦 待購", st.wishlist || []], ["📱 電子待購", st.ebook_wishlist || []]].forEach(function (g) {
        g[1].forEach(function (r) {
          const hay = sec === "cr_a" ? (String(r["作者"] || "") + " " + String(r["繪師"] || "")).toLowerCase() : String(r["社團"] || "").toLowerCase();
          if (hay.indexOf(kw) >= 0) hits.push("• " + g[0] + "《" + tgEscapeHtml_(r["書名"] || "") + "》");
        });
      });
      txt = (sec === "cr_a" ? "🖋️ 創作者" : "🎨 同人社團") + "<b>「" + tgEscapeHtml_(name) + "」藏書（" + hits.length + " 本）</b>\n" + hits.slice(0, 15).join("\n");
    }
    return { text: txt, markup: { inline_keyboard: [[{ text: "🔙 回到熱門列表", callback_data: "m:creators" }, homeBtn]] } };
  }
  return tgRenderMenuView_("m:home", st, scannerUrl);
}

function handleTelegramWebhook_(update) {
  const sp = PropertiesService.getScriptProperties();
  const token = String(sp.getProperty(PROP_TG_TOKEN) || "").trim();
  const scannerUrl = String(sp.getProperty(PROP_TG_SCANNER_URL) || "").trim();
  let allowed = [];
  try {
    allowed = JSON.parse(sp.getProperty(PROP_TG_ALLOWED_CHATS) || "[]") || [];
  } catch (_) { allowed = []; }
  if (!token || !allowed.length) return { handled: false, reason: "not_configured" };

  function isAllowed_(cid) {
    return allowed.indexOf(String(cid || "").trim()) >= 0;
  }

  function sendMsg_(chatId, htmlText, markup) {
    const p = {
      chat_id: String(chatId),
      text: String(htmlText || "").slice(0, 4000),
      parse_mode: "HTML",
      disable_web_page_preview: true
    };
    if (markup) p.reply_markup = markup;
    return tgApiPost_(token, "sendMessage", p);
  }

  // 1. 互動按鈕回呼（原生選單切換 ＋ 一鍵入庫）
  if (update && update.callback_query) {
    const cb = update.callback_query;
    const cbId = String(cb.id || "");
    const chatId = (cb.message && cb.message.chat && cb.message.chat.id) || (cb.from && cb.from.id) || "";
    if (!isAllowed_(chatId)) {
      if (cbId) tgApiPost_(token, "answerCallbackQuery", { callback_query_id: cbId, text: "未授權的對話 ID", show_alert: true });
      return { handled: false, rejected: true };
    }
    const cbData = String(cb.data || "");
    const parts = cbData.split(":");
    if (parts[0] === "m") {
      if (cbId) tgApiPost_(token, "answerCallbackQuery", { callback_query_id: cbId });
      const stM = readCurrentState_();
      const view = tgRenderMenuView_(cbData, stM, scannerUrl);
      const msgId = cb.message && cb.message.message_id;
      if (msgId) {
        const ed = tgApiPost_(token, "editMessageText", {
          chat_id: String(chatId),
          message_id: msgId,
          text: String(view.text || "").slice(0, 4000),
          parse_mode: "HTML",
          disable_web_page_preview: true,
          reply_markup: view.markup
        });
        if (ed && ed.ok) return { handled: true, action: "menu_edit" };
      }
      sendMsg_(chatId, view.text, view.markup);
      return { handled: true, action: "menu_send" };
    }
    if (parts.length === 3 && parts[0] === "tgadd") {
      const destCode = parts[1];
      const tok = parts[2];
      const rawJson = CacheService.getScriptCache().get("tg_cand_" + tok);
      if (!rawJson) {
        tgApiPost_(token, "answerCallbackQuery", { callback_query_id: cbId, text: "查詢結果已過期，請重新查詢", show_alert: true });
        return { handled: true, expired: true };
      }
      const bookObj = JSON.parse(rawJson);
      const destMap = { physical: "wishlist_physical", ebook: "wishlist_ebook", purchased: "purchased_physical" };
      const resAdd = mobileQuickAddBook(bookObj, destMap[destCode] || "wishlist_physical");
      if (resAdd && resAdd.ok) {
        tgApiPost_(token, "answerCallbackQuery", { callback_query_id: cbId, text: "已寫入 " + (resAdd.destination || "書單") });
        sendMsg_(chatId, "✅ <b>雲端入庫完成</b>\n書名：《" + tgEscapeHtml_(resAdd.title || bookObj.title) + "》\n目標：" + tgEscapeHtml_(resAdd.destination || destCode), tgScannerMarkup_(scannerUrl));
      } else {
        tgApiPost_(token, "answerCallbackQuery", { callback_query_id: cbId, text: "寫入失敗", show_alert: true });
        sendMsg_(chatId, "❌ 寫入失敗：" + tgEscapeHtml_((resAdd && resAdd.error) || "未知錯誤"));
      }
      return { handled: true, action: "quick_add" };
    }
    return { handled: false };
  }

  // 2. 一般訊息
  const msg = update && (update.message || update.edited_message);
  if (!msg || !msg.chat) return { handled: false };
  const chatId = msg.chat.id;
  if (!isAllowed_(chatId)) return { handled: false, rejected: true };

  // 2a. 傳送條碼照片（GAS 24H 雲端模式無法離線解碼圖片，無縫引導開啟外部手機掃碼頁或選單）
  if (Array.isArray(msg.photo) && msg.photo.length > 0) {
    sendMsg_(
      chatId,
      "📷 <b>目前為 24H 雲端 Webhook 模式</b>\n" +
      "請點下方按鈕直接用外部瀏覽器開啟「手機掃碼頁」，或直接輸入 13 碼 ISBN／書名關鍵字！",
      tgScannerMarkup_(scannerUrl)
    );
    return { handled: true, action: "photo_guide" };
  }

  const text = String(msg.text || "").trim();
  if (!text) return { handled: false };
  const spIdx = text.indexOf(" ");
  const cmd = (spIdx >= 0 ? text.slice(0, spIdx) : text).toLowerCase().split("@")[0];
  const arg = spIdx >= 0 ? text.slice(spIdx + 1).trim() : "";

  if (cmd === "/start" || cmd === "/menu" || cmd === "/help") {
    const viewHome = tgRenderMenuView_("m:home", {}, scannerUrl);
    sendMsg_(chatId, viewHome.text, viewHome.markup);
    return { handled: true, action: "menu" };
  }

  const st = readCurrentState_();
  if (cmd === "/stats") {
    const viewSt = tgRenderMenuView_("m:stats", st, scannerUrl);
    sendMsg_(chatId, viewSt.text, viewSt.markup);
    return { handled: true, action: "stats" };
  }
  if (cmd === "/week") {
    const viewWk = tgRenderMenuView_("m:week", st, scannerUrl);
    sendMsg_(chatId, viewWk.text, viewWk.markup);
    return { handled: true, action: "week" };
  }

  if (cmd === "/circle" || cmd === "/author") {
    if (!arg) {
      sendMsg_(chatId, "請輸入關鍵字，例如：<code>" + cmd + " 關鍵字</code>", tgScannerMarkup_(scannerUrl));
      return { handled: true };
    }
    const kw = arg.toLowerCase();
    const hits = [];
    const groups = [["✅ 已購", st.purchased || []], ["📦 待購", st.wishlist || []], ["📱 電子待購", st.ebook_wishlist || []]];
    groups.forEach(function (g) {
      g[1].forEach(function (r) {
        const hay = cmd === "/circle"
          ? String(r["社團"] || "").toLowerCase()
          : (String(r["作者"] || "") + " " + String(r["繪師"] || "")).toLowerCase();
        if (hay.indexOf(kw) >= 0) hits.push("• " + g[0] + "《" + tgEscapeHtml_(r["書名"] || "") + "》");
      });
    });
    if (!hits.length) {
      sendMsg_(chatId, "查無包含「" + tgEscapeHtml_(arg) + "」的藏書紀錄。", tgScannerMarkup_(scannerUrl));
    } else {
      sendMsg_(chatId, "🔍 <b>「" + tgEscapeHtml_(arg) + "」相關藏書（" + hits.length + " 本）</b>\n" + hits.slice(0, 15).join("\n"), tgScannerMarkup_(scannerUrl));
    }
    return { handled: true, action: cmd.slice(1) };
  }

  // ISBN 或書名查書
  const cleanIsbn = normalizeIsbnJs_(text);
  const qLow = text.toLowerCase();
  const localLines = [];
  const groups = [["✅ 已購買", st.purchased || []], ["📦 實體待購", st.wishlist || []], ["📱 電子待購", st.ebook_wishlist || []]];
  groups.forEach(function (g) {
    g[1].forEach(function (r) {
      const rIsbn = normalizeIsbnJs_(r["ISBN"] || "");
      const rTitle = String(r["書名"] || "");
      const rSer = String(r["系列名"] || "");
      if ((cleanIsbn && rIsbn && rIsbn === cleanIsbn) || (rTitle.toLowerCase().indexOf(qLow) >= 0) || (rSer && rSer.toLowerCase().indexOf(qLow) >= 0)) {
        localLines.push("• " + g[0] + "《" + tgEscapeHtml_(rTitle) + "》");
      }
    });
  });

  const outLines = [];
  if (localLines.length) {
    outLines.push("📚 <b>你的試算表命中 " + localLines.length + " 筆：</b>");
    Array.prototype.push.apply(outLines, localLines.slice(0, 6));
  } else {
    outLines.push("🔍 試算表尚未收錄「" + tgEscapeHtml_(text) + "」");
  }

  const onlineRes = mobileSearchOnline(text, cleanIsbn);
  const best = onlineRes && onlineRes.online_book;
  let markup = tgScannerMarkup_(scannerUrl);
  if (best && best.title) {
    outLines.push("");
    outLines.push("🌐 <b>線上反查（" + tgEscapeHtml_(best.store || "雲端書源") + "）：</b>");
    outLines.push("《<b>" + tgEscapeHtml_(best.title) + "</b>》");
    outLines.push("作者：" + tgEscapeHtml_(best.author || "未知") + "｜出版社：" + tgEscapeHtml_(best.publisher || "未知"));
    const tok = Utilities.getUuid().replace(/-/g, "").slice(0, 10);
    CacheService.getScriptCache().put("tg_cand_" + tok, JSON.stringify(best), 600);
    const kb = [
      [
        { text: "📦 加實體待購", callback_data: "tgadd:physical:" + tok },
        { text: "📱 加電子待購", callback_data: "tgadd:ebook:" + tok }
      ],
      [
        { text: "✅ 記為已購買", callback_data: "tgadd:purchased:" + tok },
        { text: "🏠 返回主選單", callback_data: "m:home" }
      ]
    ];
    const btnUrl = tgScannerBtn_(scannerUrl, "🌐 開啟手機掃碼頁");
    if (btnUrl) kb.push([btnUrl]);
    markup = { inline_keyboard: kb };
  }
  sendMsg_(chatId, outLines.join("\n"), markup);
  return { handled: true, action: "query", local_hits: localLines.length, has_online: !!(best && best.title) };
}
