/**
 * BookTracker 追書小幫手 - Google Apps Script 橋接腳本（v4.14.0）
 * ============================================================
 * v4.14.0 升級重點（第 0 階段一次到位：28 欄作品群組＋全隱藏鎖定備份表＋500 萬格配額監控＋Google Drive 每日分塊備份）：
 * 1. 三張主書單正式擴充為標準 28 欄（新增 AB 欄「作品群組」），追蹤系列與行動書架索引同步支援作品群組，100% 向後相容既有 A–AA 欄。
 * 2. 預建並隱藏鎖定 7 張備份／延伸分頁：簽名收藏（v4.14 先隱藏、v5.0 啟用顯示）、_簽名收藏_私密、_分類覆寫、_系列關係、_決策紀錄、_來源指紋、_人物主檔，全面納入分頁保護鎖。
 * 3. 新增 get_sheet_quota 計算 500 萬儲存格配額使用率，以及 DriveApp 分塊備份接收器（BookTracker_Backups 自動留存最新 30 份）。
 *
 * 更新部署方式：
 * 1. 全選貼上覆蓋 Code.gs 並按 Ctrl+S 儲存。
 * 2. 右上角「部署」->「管理部署作業」-> 鉛筆編輯 -> 版本選「新版本」->「部署」（原 /exec 網址不變！）。
 */

const GAS_VERSION = "5.0.4";
const API_TOKEN = "";
// （選填）若需啟用 Google Custom Search API 作為最後一層搜尋備援，請填入 API Key 與搜尋引擎 ID（留空即不啟用）
const GOOGLE_CSE_API_KEY = "";
const GOOGLE_CSE_CX = "";

const PROP_SHEET_REVISION = "bt_sheet_revision";
const PROP_MOBILE_INDEX_REV = "bt_mobile_index_rev";
const PROP_SHEET_PROTECTION_ON = "bt_sheet_protection_on";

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

// 標準 28 欄結構（A–AB：M 欄備註純個人文字，N–T 獨立屬性欄，U=ISBN，V=辨識鍵，W=系統ID，X=獨立系列名，Y=簽名書，Z=完結，AA=繪師，AB=作品群組）
const WISHLIST_HEADERS = [
  "已購買", "書名", "集數", "版本",
  "作者", "出版社", "出版日", "定價", "優惠價",
  "書店來源", "連結", "加入日期", "備註",
  "載體類型", "閱讀進度", "個人評分", "書櫃位置", "書況", "借閱狀態", "社團",
  "ISBN", "辨識鍵", "系統ID", "系列名", "簽名書", "完結", "繪師", "作品群組"
];

const PURCHASED_HEADERS = [
  "購買日期", "書名", "集數", "版本",
  "作者", "出版社", "出版日", "定價", "優惠價",
  "書店來源", "連結", "加入日期", "備註",
  "載體類型", "閱讀進度", "個人評分", "書櫃位置", "書況", "借閱狀態", "社團",
  "ISBN", "辨識鍵", "系統ID", "系列名", "簽名書", "完結", "繪師", "作品群組"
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
const PERSONS_HEADERS = ["person_id", "display_name", "roles_json", "aliases_json", "affiliation", "links_json", "note", "updated_at"];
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
  "ISBN", "備註", "封面網址", "系列名", "書店來源", "簽名書", "完結", "繪師", "作品群組"
];

const COL_NOTE = 12;    // M 欄（純個人備註）
const COL_MEDIA = 13;   // N 欄（載體類型：實體書 / 電子書 / 實體+電子）
const COL_READ = 14;    // O 欄（閱讀進度：未看 / 閱讀中 / 已讀）
const COL_RATING = 15;  // P 欄（個人評分：1~5）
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
  if (raw === null || raw === undefined || raw === "") return "";
  const n = parseInt(String(raw).replace(/[^\d]/g, ""), 10);
  return (!isNaN(n) && n >= 1 && n <= 5) ? n : "";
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
  if (page === "mobile") {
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
    String(b.work_group !== undefined ? b.work_group : (b["作品群組"] || "")).trim()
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
        String(r["作品群組"] !== undefined ? r["作品群組"] : (r.work_group || "")).trim()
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


function hasProcessedOpId_(opId) {
  const cleanId = String(opId || "").trim();
  if (!cleanId) return false;
  try {
    const ss = SpreadsheetApp.getActiveSpreadsheet();
    const sh = ss.getSheetByName(SHEET_SYNC_LOG);
    if (!sh || sh.getLastRow() <= 1) return false;
    const vals = sh.getRange(2, 4, sh.getLastRow() - 1, 1).getValues();
    for (let i = vals.length - 1; i >= 0; i--) {
      if (String(vals[i][0] || "").trim() === cleanId) return true;
    }
  } catch (_) {}
  return false;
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
  if (cols < MOBILE_INDEX_HEADERS.length) return map;
  const vals = sh.getRange(2, 1, sh.getLastRow() - 1, MOBILE_INDEX_HEADERS.length).getValues();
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
        String(r[COL_WORK_GROUP] || "").trim()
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
        extractSeriesNameGas_(t), "", "", isFinalVolumeTitleJs_(t) ? "是" : "", "", ""
      ]);
    }
  }

  safeRewriteSheetRows_(idxSheet, MOBILE_INDEX_HEADERS.length, outRows, false, false);
  try {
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
      String(b.work_group !== undefined ? b.work_group : (b["作品群組"] || "")).trim()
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

  // 1. 誠品線上公開搜尋 API（v5.0.4：標準瀏覽器 UA、陣列型 manufacturer 拆解、美式日期轉標準格式）
  {
    let esStatus = "0";
    let esCnt = 0;
    try {
      const esQs = [q].concat(fallbackQs);
      for (let qi = 0; qi < esQs.length; qi++) {
        const esUrl = "https://athena.eslite.com/api/v2/search?q=" + encodeURIComponent(esQs[qi]) + "&size=5&start=0&sell_out=0,1";
        const resp = UrlFetchApp.fetch(esUrl, {
          muteHttpExceptions: true,
          followRedirects: true,
          headers: { "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126.0.0.0 Safari/537.36" }
        });
        esStatus = String(resp.getResponseCode());
        if (resp.getResponseCode() === 200) {
          const data = JSON.parse(resp.getContentText() || "{}");
          const hits = (data.hits && data.hits.hit) ? data.hits.hit : [];
          if (hits.length > 0) {
            for (let i = 0; i < hits.length; i++) {
              const f = hits[i].fields || hits[i] || {};
              const title = String(Array.isArray(f.name) ? (f.name[0] || "") : (f.name || "")).trim();
              if (!title) continue;
              const ve = parseVolAndEditionGas_(title);
              const author = Array.isArray(f.author) ? f.author.join(" / ") : String(f.author || "");
              const rawPub = Array.isArray(f.manufacturer) ? (f.manufacturer[0] || "") : (f.manufacturer || "");
              const rawIsbn = Array.isArray(f.isbn) ? (f.isbn[0] || "") : (f.isbn || "");
              let img = String(Array.isArray(f.product_photo_url) ? (f.product_photo_url[0] || "") : (f.product_photo_url || "")).trim();
              if (img && img.indexOf("http") !== 0) img = "https://s.eslite.com" + (img.charAt(0) === "/" ? "" : "/") + img;
              let purl = String(Array.isArray(f.url) ? (f.url[0] || "") : (f.url || "")).trim();
              if (purl && purl.indexOf("http") !== 0) purl = "https://www.eslite.com" + (purl.charAt(0) === "/" ? "" : "/") + purl;
              const lp = normalizePriceJs_(f.mprice);
              const sp = normalizePriceJs_(f.final_price || f.mprice);
              pushCand_({
                title: title,
                volume: ve.volume,
                edition: ve.edition,
                author: author,
                publisher: normalizePublisherJs_(rawPub),
                publish_date: normalizeDateJs_(f.manufacturer_date || ""),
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


function mobileLookupBook(rawQuery) {
  const q = String(rawQuery || "").trim();
  if (!q) return { ok: false, error: "請輸入條碼 ISBN 或書名關鍵字" };
  const isbnQ = normalizeIsbnJs_(q);
  const kwLower = q.toLowerCase();
  const ss = SpreadsheetApp.getActiveSpreadsheet();

  const matchesPurchased = [];
  const matchesWishlist = [];

  function scanSheet_(sheetName, isPur) {
    const sh = ss.getSheetByName(sheetName);
    if (!sh || sh.getLastRow() <= 1) return;
    const rows = rowsToObjectsDynamic_(sh);
    for (let i = 0; i < rows.length; i++) {
      const r = rows[i];
      const rIsbn = normalizeIsbnJs_(r["ISBN"]);
      const rTitle = String(r["書名"] || "");
      const hitByIsbn = (isbnQ && rIsbn && isbnQ === rIsbn);
      const hitByTitle = (!isbnQ && fuzzyMatchScoreGas_(q, rTitle + " " + String(r["作者"] || "")) >= 55);
      if (hitByIsbn || hitByTitle) {
        const item = {
          sheet: sheetName,
          row: r._row,
          title: rTitle,
          volume: String(r["集數"] || ""),
          edition: String(r["版本"] || "普通版"),
          publisher: String(r["出版社"] || ""),
          author: String(r["作者"] || ""),
          sale_price: r["優惠價"] || r["定價"] || "",
          isbn: rIsbn,
          date: isPur ? String(r["購買日期"] || "") : String(r["出版日"] || ""),
          match_type: hitByIsbn ? "ISBN 精準命中" : "書名命中"
        };
        if (isPur) matchesPurchased.push(item);
        else matchesWishlist.push(item);
      }
    }
  }

  scanSheet_(SHEET_PURCHASED, true);
  scanSheet_(SHEET_WISHLIST, false);
  scanSheet_(SHEET_EBOOK_WISHLIST, false);

  if (!isbnQ) {
    const sBo = ss.getSheetByName(LEGACY_BOUGHT_SHEET);
    if (sBo && sBo.getLastRow() > 1) {
      const vals = sBo.getRange(2, 1, sBo.getLastRow() - 1, Math.min(3, sBo.getLastColumn())).getValues();
      for (let i = 0; i < vals.length; i++) {
        const t = String(vals[i][0] || "").trim();
        if (t && t.toLowerCase().indexOf(kwLower) >= 0) {
          matchesPurchased.push({
            sheet: LEGACY_BOUGHT_SHEET,
            row: i + 2,
            title: t,
            volume: "",
            edition: "",
            publisher: vals[i][1] ? normalizePublisherJs_(vals[i][1]) : "",
            author: "",
            sale_price: "",
            isbn: "",
            date: vals[i][2] ? normalizeDateJs_(vals[i][2]) : "舊表紀錄",
            match_type: "舊已購買命中"
          });
        }
      }
    }
  }

  let status = "not_found";
  if (matchesPurchased.length > 0) status = "purchased";
  else if (matchesWishlist.length > 0) status = "wishlist";

  let onlineCandidates = [];
  if (status === "not_found") {
    onlineCandidates = lookupOnlineBooksGas_(q, isbnQ, false);
  }

  return {
    ok: true,
    query: q,
    isbn: isbnQ,
    status: status,
    purchased: matchesPurchased.slice(0, 15),
    wishlist: matchesWishlist.slice(0, 15),
    online_book: onlineCandidates.length ? onlineCandidates[0] : null,
    online_candidates: onlineCandidates
  };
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


function mobileMarkPurchased(sheetName, rowIndex) {
  let docLock = null;
  try {
    docLock = LockService.getDocumentLock();
    if (!docLock.tryLock(20000)) return { ok: false, error: "試算表正忙於寫入，請稍候 2 秒再試" };
  } catch (_) { docLock = null; }
  try {
    const ss = SpreadsheetApp.getActiveSpreadsheet();
    if (sheetName !== SHEET_WISHLIST && sheetName !== SHEET_EBOOK_WISHLIST) {
      return { ok: false, error: "僅支援從待購買清單轉移" };
    }
    const sheet = ss.getSheetByName(sheetName);
    if (!sheet || rowIndex <= 1 || rowIndex > sheet.getLastRow()) {
      return { ok: false, error: "找不到指定列，請重新查詢" };
    }
    migrateSheetSchemaIfNeeded_(sheet, WISHLIST_HEADERS, true);
    const purchasedSheet = ensureSheet_(ss, SHEET_PURCHASED, PURCHASED_HEADERS, "#14532d");
    migrateSheetSchemaIfNeeded_(purchasedSheet, PURCHASED_HEADERS, false);

    const rowValues = sheet.getRange(rowIndex, 1, 1, WISHLIST_HEADERS.length).getValues()[0];
    const title = String(rowValues[1] || "").trim();
    if (!title) return { ok: false, error: "該列書名為空" };

    rowValues[COL_MEDIA] = (sheetName === SHEET_EBOOK_WISHLIST) ? "電子書" : "實體書";
    if (!String(rowValues[COL_REC_ID] || "").trim()) rowValues[COL_REC_ID] = generateRecordIdJs_();
    appendCloudRollback_("mobile", "transfer", sheetName, rowValues[COL_REC_ID], title, rowArrayToObject_(WISHLIST_HEADERS, rowValues));

    const today = Utilities.formatDate(new Date(), Session.getScriptTimeZone(), "yyyy-MM-dd");
    const purchasedRow = [today].concat(rowValues.slice(1));
    purchasedSheet.appendRow(purchasedRow);
    sheet.deleteRow(rowIndex);
    sortPurchasedSheet_();
    const rev = bumpSheetRevision_();
    appendSyncLog_("mobile", "", "transfer", SHEET_PURCHASED, rowValues[COL_REC_ID], title, { from_sheet: sheetName, media_type: rowValues[COL_MEDIA] }, rev);
    return { ok: true, title: title, purchased_date: today, media_type: rowValues[COL_MEDIA], record_id: rowValues[COL_REC_ID], revision: rev };
  } finally {
    if (docLock) try { docLock.releaseLock(); } catch (_) {}
  }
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
        mediaType, "", "", "", "", "", circle, cleanIsbn, t, recId, seriesName, signedBook, completedBook, illustrator, String(b.work_group || "").trim()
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
      mediaType, "", "", "", "", "", circle, cleanIsbn, t, recId, seriesName, signedBook, completedBook, illustrator, String(b.work_group || "").trim()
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


function mobileQuickAddPurchased(title, isbn, publisher, price) {
  return mobileQuickAddBook({
    title: title, isbn: isbn, publisher: publisher, list_price: price, sale_price: price
  }, "purchased_physical");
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
        date: String(v[10] || "").trim(),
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
        illustrator: String(v[27] || "").trim()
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
  let doujinCirclesMob = readDoujinCirclesSheet_(ss);
  try {
    const bk = loadSettingsBackup_();
    const snap = bk && bk.found && bk.snapshot;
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
  } catch (_) {}
  let webAppUrl = "";
  try { webAppUrl = ScriptApp.getService().getUrl() || ""; } catch (_) {}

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
    doujin_circles: doujinCirclesMob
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


function mobileGetFullBootstrap(localRevision, forceFull) {
  return mobileCheckAndSync(localRevision, forceFull);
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
 * v4.0.0：手機端誤購退回待購清單
 */
function mobileRevertPurchased(spec, targetSheet) {
  let docLock = null;
  try {
    docLock = LockService.getDocumentLock();
    if (!docLock.tryLock(20000)) return { ok: false, error: "試算表正忙於寫入，請稍候再試" };
  } catch (_) { docLock = null; }
  try {
    const sp = spec || {};
    const rules = getSavedPublisherRules_();
    const res = revertPurchasedBooks_(
      sp.book_key ? [sp.book_key] : [],
      sp.title || "",
      sp.isbn || "",
      targetSheet || "auto",
      rules.physical_publishers,
      rules.ebook_publishers,
      rules.default_target_sheet
    );
    if (!res || !res.reverted) return { ok: false, error: "找不到可退回的已購書" };
    const rev = bumpSheetRevision_();
    appendSyncLog_("mobile", "", "revert", res.destination, sp.record_id || "", sp.title || "", { target: targetSheet || "auto" }, rev);
    return { ok: true, reverted: res.reverted, destination: res.destination, revision: rev };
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
      if (it.sheet === SHEET_EBOOK_WISHLIST) ebookKeys.push(k);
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


function buildMobileScannerHtml_() {
  let webAppUrl = "";
  try { webAppUrl = ScriptApp.getService().getUrl() || ""; } catch (_) {}
  return [
    "<!DOCTYPE html><html lang='zh-Hant'><head><meta charset='UTF-8'/><meta name='viewport' content='width=device-width,initial-scale=1,viewport-fit=cover'/>",
    "<script>(function(){try{const s=localStorage.getItem('bt_mobile_style')||'eslite';document.documentElement.setAttribute('data-style',s);if(localStorage.getItem('bt_mobile_theme')==='light')document.documentElement.setAttribute('data-theme','light');}catch(_){}})();</script>",
    "<style>",
    ":root{--m-bg:#090d16;--m-card:#141c2c;--m-inset:#0c1220;--m-bd:rgba(148,163,184,.22);--m-bd2:rgba(148,163,184,.36);--m-txt:#f8fafc;--m-txt2:#cbd5e1;--m-muted:#94a3b8;--m-link:#93c5fd;--m-pri:#2563eb;--m-pfg:#ffffff;--m-psoft:rgba(37,99,235,.18);--m-bnav:rgba(9,13,22,.96)}",
    "html[data-theme='light']{--m-bg:#f1f5f9;--m-card:#ffffff;--m-inset:#f8fafc;--m-bd:#e2e8f0;--m-bd2:#cbd5e1;--m-txt:#0f172a;--m-txt2:#334155;--m-muted:#64748b;--m-link:#1d4ed8;--m-pri:#2563eb;--m-pfg:#ffffff;--m-psoft:rgba(37,99,235,.12);--m-bnav:rgba(255,255,255,.96)}",
    "html[data-style='eslite']{--m-bg:#11100f;--m-card:#1a1816;--m-inset:#151311;--m-bd:rgba(217,164,65,.2);--m-bd2:rgba(217,164,65,.36);--m-txt:#f5f2eb;--m-txt2:#d6cfc3;--m-muted:#a39b8f;--m-link:#e8c06a;--m-pri:#d9a441;--m-pfg:#1a1408;--m-psoft:rgba(217,164,65,.18);--m-bnav:rgba(17,16,15,.96)}",
    "html[data-style='eslite'][data-theme='light']{--m-bg:#f6f3ec;--m-card:#ffffff;--m-inset:#efeae0;--m-bd:#e5ddd0;--m-bd2:#d5c9b6;--m-txt:#1c1917;--m-txt2:#44403c;--m-muted:#6e655a;--m-link:#9a5b13;--m-pri:#a66e22;--m-pfg:#ffffff;--m-psoft:rgba(166,110,34,.13);--m-bnav:rgba(255,255,255,.96)}",
    "html[data-style='linear']{--m-bg:#09090b;--m-card:#111114;--m-inset:#18181d;--m-bd:rgba(255,255,255,.1);--m-bd2:rgba(255,255,255,.18);--m-txt:#fafafa;--m-txt2:#d4d4d8;--m-muted:#a1a1aa;--m-link:#818cf8;--m-pri:#6366f1;--m-pfg:#ffffff;--m-psoft:rgba(99,102,241,.2);--m-bnav:rgba(9,9,11,.96)}",
    "html[data-style='linear'][data-theme='light']{--m-bg:#f8f8fa;--m-card:#ffffff;--m-inset:#f2f2f6;--m-bd:#e4e4e7;--m-bd2:#d4d4d8;--m-txt:#09090b;--m-txt2:#3f3f46;--m-muted:#71717a;--m-link:#4f46e5;--m-pri:#4f46e5;--m-pfg:#ffffff;--m-psoft:rgba(79,70,229,.12);--m-bnav:rgba(255,255,255,.96)}",
    "html[data-style='bookwalker']{--m-bg:#0b1322;--m-card:#131f36;--m-inset:#0e182b;--m-bd:rgba(148,163,184,.2);--m-bd2:rgba(56,189,248,.34);--m-txt:#f8fafc;--m-txt2:#cbd5e1;--m-muted:#94a3b8;--m-link:#38bdf8;--m-pri:#0ea5e9;--m-pfg:#ffffff;--m-psoft:rgba(14,165,233,.2);--m-bnav:rgba(11,19,34,.96)}",
    "html[data-style='bookwalker'][data-theme='light']{--m-bg:#f2f5fa;--m-card:#ffffff;--m-inset:#eff4fa;--m-bd:#dce4f0;--m-bd2:#c4d2e6;--m-txt:#0f172a;--m-txt2:#334155;--m-muted:#5a6b82;--m-link:#0068d9;--m-pri:#0068d9;--m-pfg:#ffffff;--m-psoft:rgba(0,104,217,.12);--m-bnav:rgba(255,255,255,.96)}",
    "html[data-style='gallery']{--m-bg:#0e0f19;--m-card:#171828;--m-inset:#121322;--m-bd:rgba(232,121,160,.2);--m-bd2:rgba(232,121,160,.36);--m-txt:#f8f7fc;--m-txt2:#d8d6e8;--m-muted:#9e9cb6;--m-link:#f4a3c1;--m-pri:#e879a0;--m-pfg:#230a15;--m-psoft:rgba(232,121,160,.18);--m-bnav:rgba(14,15,25,.96)}",
    "html[data-style='gallery'][data-theme='light']{--m-bg:#f9f6fa;--m-card:#ffffff;--m-inset:#f4eff7;--m-bd:#e8dfee;--m-bd2:#d6c7e2;--m-txt:#1f1d2b;--m-txt2:#47435e;--m-muted:#6e6a85;--m-link:#3d4e81;--m-pri:#c0396b;--m-pfg:#ffffff;--m-psoft:rgba(192,57,107,.12);--m-bnav:rgba(255,255,255,.96)}",
    "*{box-sizing:border-box}body{margin:0;padding:10px 10px 128px;background:var(--m-bg);color:var(--m-txt);font-family:'Microsoft JhengHei',system-ui,sans-serif;-webkit-tap-highlight-color:transparent}",
    ".card{background:var(--m-card);border:1px solid var(--m-bd);border-radius:14px;padding:12px;margin-bottom:10px;box-shadow:0 2px 10px rgba(0,0,0,.14)}",
    "html[data-theme='light'] .card{box-shadow:0 2px 8px rgba(15,23,42,.06)}",
    "h1{margin:0 0 3px;font-size:1.02rem;color:var(--m-link);font-weight:800}p.sub{margin:0 0 7px;font-size:.72rem;color:var(--m-muted)}",
    "input,select,textarea{width:100%;padding:8px 10px;border-radius:9px;border:1px solid var(--m-bd2);background:var(--m-inset);color:var(--m-txt);font-size:.86rem;margin-bottom:7px;font-family:inherit}",
    "label.flbl{display:block;font-size:.73rem;color:var(--m-link);font-weight:700;margin-bottom:3px}",
    ".row{display:flex;gap:6px;align-items:center}.col{flex:1;min-width:0}",
    ".btn{flex:1;min-width:0;padding:9px 7px;border:none;border-radius:10px;font-size:.8rem;font-weight:700;cursor:pointer;color:#fff;position:relative;overflow:hidden;text-align:center}",
    ".btn-sm{padding:6px 8px;font-size:.73rem;border-radius:8px;flex:none}",
    ".btn-blue{background:var(--m-pri);color:var(--m-pfg)}.btn-green{background:#16a34a}.btn-teal{background:#0f766e}.btn-amber{background:#d97706}.btn-purple{background:#7c3aed}.btn-red{background:#b91c1c}.btn-gray{background:var(--m-inset);color:var(--m-txt);border:1px solid var(--m-bd2)}",
    "html[data-theme='light'] .btn-gray{background:var(--m-inset);color:var(--m-txt);border:1px solid var(--m-bd2)}",
    ".file-overlay{position:absolute;inset:0;width:100%;height:100%;opacity:.001;cursor:pointer;font-size:40px}",
    "#previewImg{max-width:100%;max-height:130px;border-radius:8px;margin-top:7px;display:none;border:1px solid var(--m-bd2)}",
    ".res-box{border-radius:12px;padding:11px;margin-top:9px}.res-red{background:rgba(153,27,27,.42);border:2px solid #ef4444}",
    ".res-amber{background:rgba(146,64,14,.38);border:2px solid #f59e0b}.res-green{background:rgba(20,83,45,.38);border:2px solid #22c55e}",
    ".res-blue{background:rgba(30,58,138,.4);border:2px solid #3b82f6}",
    "html[data-theme='light'] .res-red{background:#fef2f2;color:#7f1d1d}html[data-theme='light'] .res-amber{background:#fffbeb;color:#78350f}html[data-theme='light'] .res-green{background:#f0fdf4;color:#14532d}html[data-theme='light'] .res-blue{background:#eff6ff;color:#1e3a8a}",
    ".item{background:var(--m-inset);border:1px solid var(--m-bd2);border-radius:10px;padding:9px;margin-top:7px}",
    ".item > strong{display:block;font-size:.9rem;margin-bottom:4px}.meta{font-size:.76rem;color:var(--m-txt2);margin-bottom:5px;line-height:1.45}",
    ".cover-row{display:flex;gap:9px;align-items:flex-start;margin-bottom:7px}",
    ".cover-img{width:64px;height:90px;object-fit:cover;border-radius:7px;border:1px solid var(--m-bd2);flex-shrink:0;background:var(--m-bg)}",
    ".chips{display:flex;flex-wrap:wrap;gap:4px;margin:-3px 0 7px}",
    ".chip{padding:3px 8px;border-radius:999px;font-size:.7rem;font-weight:700;background:var(--m-card);color:var(--m-txt2);border:1px solid var(--m-bd2);cursor:pointer}",
    ".cmp-list{display:flex;flex-direction:column;gap:6px;max-height:220px;overflow-y:auto;margin:6px 0 9px}",
    ".cmp-card{background:var(--m-inset);border:1px solid var(--m-bd);border-radius:9px;padding:8px;font-size:.76rem}.cmp-card.on{border-color:#22c55e}",
    ".bdg{display:inline-block;padding:1px 6px;border-radius:999px;font-size:.67rem;font-weight:700;margin-right:3px;margin-top:2px}",
    ".bdg-b{background:#1d4ed8;color:#fff}.bdg-g{background:#15803d;color:#fff}.bdg-a{background:#b45309;color:#fff}.bdg-p{background:#6d28d9;color:#fff}.bdg-t{background:#0f766e;color:#fff}.bdg-r{background:#b91c1c;color:#fff}.bdg-s{background:#334155;color:#cbd5e1}",
    "html[data-theme='light'] .bdg-s{background:#e2e8f0;color:#334155}",
    ".bdg-eb{background:#059669;color:#ecfdf5;border:1px solid #34d399;font-weight:900}.bdg-ph{background:#2563eb;color:#eff6ff;border:1px solid #60a5fa;font-weight:900}.bdg-dual{background:linear-gradient(135deg,#2563eb,#7c3aed);color:#fff;border:1px solid #c4b5fd;font-weight:900}",
    ".bk-media-pill{position:absolute;top:4px;left:4px;background:rgba(15,23,42,.88);color:#fff;font-size:.61rem;font-weight:900;padding:1px 5px;border-radius:6px;z-index:2}",
    ".bk-media-pill.is-eb{background:#059669;border:1px solid #34d399;color:#ecfdf5}.bk-media-pill.is-ph{background:#2563eb;border:1px solid #60a5fa;color:#eff6ff}.bk-media-pill.is-dual{background:linear-gradient(135deg,#2563eb,#7c3aed);border:1px solid #c4b5fd;color:#fff}",
    ".bk-gap-pill{position:absolute;bottom:4px;left:4px;z-index:3;padding:1px 5px;border-radius:5px;font-size:.6rem;font-weight:900;background:rgba(220,38,38,.94);color:#fef2f2;border:1px solid #fca5a5}",
    ".bk-br-stack{position:absolute;bottom:4px;right:4px;z-index:3;display:flex;flex-direction:column;align-items:flex-end;gap:3px;pointer-events:none}",
    ".bk-done-pill{display:inline-flex;align-items:center;padding:1px 5px;border-radius:5px;font-size:.6rem;font-weight:900;background:rgba(217,119,6,.94);color:#fffbeb;border:1px solid #fde68a}",
    ".bk-signed-pill{display:inline-flex;align-items:center;gap:2px;padding:2px 6px;border-radius:999px;font-size:.62rem;font-weight:900;background:linear-gradient(135deg,rgba(251,191,36,.97),rgba(217,119,6,.97));color:#3b1502;border:1px solid #fef08a;box-shadow:0 2px 7px rgba(0,0,0,.55)}",
    ".shelf-grid.safe-blur .bk-tile.is-sens .bk-cov img{filter:blur(16px) brightness(.72);transform:scale(1.12)}",
    ".bk-safe-tag{display:none;position:absolute;inset:0;z-index:3;align-items:center;justify-content:center;font-size:.68rem;font-weight:800;color:#fce7f3;background:rgba(15,23,42,.42);pointer-events:none}",
    ".shelf-grid.safe-blur .bk-tile.is-sens .bk-safe-tag{display:flex}",
    ".mcat-row{display:flex;flex-wrap:wrap;gap:4px;margin-bottom:6px}",
    ".mcat-btn{flex:1 1 auto;min-width:64px;padding:6px 5px;border-radius:10px;border:1px solid var(--m-bd2);background:var(--m-inset);color:var(--m-txt2);font-size:.69rem;font-weight:800;cursor:pointer;text-align:center;white-space:nowrap}",
    ".mcat-btn.on-all{background:var(--m-pri);border-color:var(--m-pri);color:var(--m-pfg)}.mcat-btn.on-novel{background:#92400e;border-color:#f59e0b;color:#fef3c7}.mcat-btn.on-manga{background:#0e7490;border-color:#38bdf8;color:#e0f2fe}.mcat-btn.on-doujin{background:#9d174d;border-color:#f472b6;color:#fce7f3}",
    ".mcat-btn.on-c-indigo{background:#4338ca;border-color:#818cf8;color:#eef2ff}.mcat-btn.on-c-violet{background:#6d28d9;border-color:#c084fc;color:#f5f3ff}.mcat-btn.on-c-emerald{background:#047857;border-color:#34d399;color:#ecfdf5}.mcat-btn.on-c-amber{background:#b45309;border-color:#fbbf24;color:#fffbeb}.mcat-btn.on-c-rose{background:#be123c;border-color:#fb7185;color:#fff1f2}.mcat-btn.on-c-sky{background:#0369a1;border-color:#38bdf8;color:#f0f9ff}.mcat-btn.on-c-teal{background:#0f766e;border-color:#2dd4bf;color:#f0fdfa}.mcat-btn.on-c-slate{background:#334155;border-color:#94a3b8;color:#f8fafc}",
    ".ftags{display:flex;flex-wrap:wrap;gap:3px;margin:4px 0 6px;font-size:.68rem}",
    ".fok{padding:1px 4px;border-radius:4px;background:rgba(22,163,74,.25);color:#86efac}.fno{padding:1px 4px;border-radius:4px;background:rgba(71,85,105,.38);color:#94a3b8}",
    "html[data-theme='light'] .fok{background:#dcfce7;color:#15803d}html[data-theme='light'] .fno{background:#f1f5f9;color:#475569}",
    "html[data-theme='light'] [style*='color:#86efac' i]{color:#15803d!important}html[data-theme='light'] [style*='color:#93c5fd' i]{color:#1d4ed8!important}html[data-theme='light'] [style*='color:#fde68a' i],html[data-theme='light'] [style*='color:#fdba74' i]{color:#b45309!important}html[data-theme='light'] [style*='color:#cbd5e1' i],html[data-theme='light'] [style*='color:#94a3b8' i]{color:#334155!important}",
    ".stack{display:flex;flex-direction:column;gap:6px;margin-top:8px}",
    ".chk-lbl{display:flex;align-items:center;gap:6px;font-size:.76rem;color:#fde68a;margin:3px 0 7px}.chk-lbl input{width:auto;margin:0}",
    "html[data-theme='light'] .chk-lbl{color:#b45309}",
    ".wl-card{display:flex;gap:8px;align-items:flex-start;background:var(--m-card);border:1px solid var(--m-bd);border-radius:11px;padding:9px;margin-bottom:7px;cursor:pointer}",
    ".wl-card.unrel{opacity:.82;border-style:dashed;border-color:#818cf8;background:rgba(30,27,75,.28)}",
    "html[data-theme='light'] .wl-card.unrel{background:#eef2ff}",
    ".wl-card.picked{border-style:solid;border-color:#22c55e;background:rgba(20,83,45,.28);opacity:1}",
    "html[data-theme='light'] .wl-card.picked{background:#f0fdf4}",
    ".wl-card input[type=checkbox]{width:18px;height:18px;margin:2px 0 0;flex-shrink:0}",
    ".wl-sec-hdr{font-size:.74rem;font-weight:800;color:var(--m-link);padding:5px 9px;margin:7px 0 6px;border-radius:8px;background:rgba(37,99,235,.15);border:1px solid rgba(96,165,250,.32)}",
    ".wl-sec-hdr.unrel{color:#a5b4fc;background:rgba(99,102,241,.16);border-color:rgba(129,140,248,.38)}",
    "html[data-theme='light'] .wl-sec-hdr.unrel{color:#4338ca}",
    ".mrel-row{display:flex;gap:4px;margin-bottom:6px}",
    ".mrel-btn{flex:1;min-width:0;padding:6px 2px;border-radius:999px;border:1px solid var(--m-bd2);background:var(--m-inset);color:var(--m-muted);font-size:.68rem;font-weight:800;cursor:pointer;text-align:center}",
    ".mrel-btn.on-rel{background:rgba(22,163,74,.24);border-color:#22c55e;color:#4ade80}",
    "html[data-theme='light'] .mrel-btn.on-rel{background:#dcfce7;color:#15803d}",
    ".mrel-btn.on-unrel{background:rgba(99,102,241,.28);border-color:#818cf8;color:#c7d2fe}",
    "html[data-theme='light'] .mrel-btn.on-unrel{background:#e0e7ff;color:#4338ca}",
    ".mrel-btn.on-all{background:rgba(37,99,235,.26);border-color:#60a5fa;color:#dbeafe}",
    "html[data-theme='light'] .mrel-btn.on-all{background:#dbeafe;color:#1d4ed8}",
    ".mrel-btn.on-lent{background:rgba(168,85,247,.28);border-color:#c084fc;color:#f3e8ff}",
    "html[data-theme='light'] .mrel-btn.on-lent{background:#f3e8ff;color:#6d28d9}",
    ".mrel-btn.on-sp{background:linear-gradient(135deg,#f59e0b,#d97706);border-color:#fde047;color:#fff}",
    ".search-bar-row{display:flex;gap:5px;align-items:center;margin-bottom:6px}.search-bar-row input{margin-bottom:0;flex:1;min-width:0}",
    ".scan-mini{flex:0 0 auto;padding:7px 9px;border-radius:9px;background:#d97706;color:#fff;font-size:.78rem;font-weight:800;position:relative;overflow:hidden;cursor:pointer;white-space:nowrap}",
    ".shelf-grid{display:grid;grid-template-columns:repeat(3,1fr);gap:8px}",
    ".bk-tile{background:var(--m-card);border:1px solid var(--m-bd);border-radius:11px;overflow:hidden;cursor:pointer;display:flex;flex-direction:column;position:relative;box-shadow:0 2px 8px rgba(0,0,0,.15)}",
    "html[data-theme='light'] .bk-tile{box-shadow:0 2px 6px rgba(15,23,42,.07)}",
    ".bk-tile.lent{border-color:#a855f7}",
    ".bk-tile.series-tile{box-shadow:3px 3px 0 #1e293b, 4px 4px 0 #475569}",
    "html[data-theme='light'] .bk-tile.series-tile{box-shadow:3px 3px 0 #e2e8f0, 4px 4px 0 #cbd5e1}",
    ".bk-cov{width:100%;aspect-ratio:2/3;background:linear-gradient(145deg,#1e3a8a,#0f172a);position:relative;overflow:hidden;display:flex;align-items:center;justify-content:center;padding:6px;text-align:center}",
    ".bk-cov::after{content:'';position:absolute;inset:0 auto 0 0;width:7px;background:linear-gradient(90deg,rgba(0,0,0,.32),rgba(255,255,255,.18) 45%,transparent);z-index:2;pointer-events:none}",
    ".bk-cov img{position:absolute;inset:0;width:100%;height:100%;object-fit:cover;z-index:1}",
    ".bk-cov-fb{font-size:.71rem;font-weight:800;color:#dbeafe;line-height:1.3;word-break:break-word;z-index:0}",
    ".bk-cov.has-cover .bk-cov-fb{display:none}",
    ".bk-cnt-pill{position:absolute;top:4px;right:4px;background:rgba(15,23,42,.88);border:1px solid #60a5fa;color:#93c5fd;font-size:.64rem;font-weight:800;padding:1px 6px;border-radius:999px;z-index:2}",
    ".bk-info{padding:6px 6px 7px;flex:1;display:flex;flex-direction:column;justify-content:space-between}",
    ".bk-title{font-size:.73rem;font-weight:800;line-height:1.25;color:var(--m-txt);display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}",
    ".bk-sub{font-size:.64rem;color:var(--m-muted);margin-top:3px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}",
    ".mcab-card{background:var(--m-card);border:1px solid var(--m-bd2);border-radius:12px;padding:10px;margin-bottom:9px}",
    ".mcab-hdr{display:flex;justify-content:space-between;align-items:center;font-size:.86rem;font-weight:800;color:#f59e0b;margin-bottom:6px}",
    ".mcab-tier{padding:6px 8px;border-radius:9px;background:var(--m-inset);border:1px solid var(--m-bd);border-bottom:3px solid #b45309;margin-bottom:6px}",
    ".mcab-tier-t{font-size:.73rem;font-weight:800;color:var(--m-link);margin-bottom:5px;display:flex;justify-content:space-between}",
    ".kpi-grid{display:grid;grid-template-columns:repeat(2,1fr);gap:7px;margin-bottom:9px}",
    ".kpi-box{background:var(--m-inset);border:1px solid var(--m-bd);border-radius:10px;padding:9px;text-align:center}",
    ".kpi-val{font-size:1.1rem;font-weight:900;color:var(--m-link);font-variant-numeric:tabular-nums}.kpi-lbl{font-size:.69rem;color:var(--m-muted);margin-top:2px}",
    ".prog-track{height:9px;border-radius:999px;background:var(--m-inset);border:1px solid var(--m-bd);overflow:hidden;margin:6px 0}",
    ".prog-fill{height:100%;background:linear-gradient(90deg,#22c55e,#3b82f6);transition:width .3s}",
    ".bnav{position:fixed;left:0;right:0;bottom:0;background:var(--m-bnav);border-top:1px solid var(--m-bd);display:flex;padding:5px 4px calc(5px + env(safe-area-inset-bottom));z-index:60;backdrop-filter:blur(10px)}",
    ".bnav-btn{flex:1;min-width:0;border:none;background:transparent;color:var(--m-muted);padding:4px 2px;border-radius:9px;cursor:pointer;display:flex;flex-direction:column;align-items:center;gap:2px;font-size:.66rem;font-weight:800}",
    ".bnav-btn .ico{font-size:1.12rem;line-height:1}.bnav-btn.on{color:var(--m-pri);background:var(--m-psoft)}",
    ".basket-bar{position:fixed;left:0;right:0;bottom:58px;background:var(--m-bnav);border-top:2px solid #22c55e;padding:8px 11px;display:none;align-items:center;justify-content:space-between;gap:8px;z-index:55}",
    ".mmodal-bg{position:fixed;inset:0;background:rgba(2,6,23,.78);display:none;align-items:flex-end;justify-content:center;z-index:90;padding:8px}",
    ".mmodal{background:var(--m-card);border:1px solid var(--m-bd2);border-radius:16px 16px 12px 12px;width:100%;max-width:520px;max-height:88vh;overflow-y:auto;padding:13px;color:var(--m-txt)}",
    ".mmodal-hdr{display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:9px;padding-bottom:7px;border-bottom:1px solid var(--m-bd)}",
    ".mmodal-hdr strong{font-size:.94rem;color:var(--m-link)}",
    "</style>",
    "<script src='https://cdn.jsdelivr.net/npm/zxing-wasm@2.2.4/dist/iife/reader/index.js'></script>",
    "</head><body>",
    "<div class='card' style='padding:10px 11px 9px;'>",
    "<div style='display:flex;align-items:center;justify-content:space-between;gap:6px;'>",
    "<div><h1>📚 BookTracker 行動書庫 v" + GAS_VERSION + "</h1><p class='sub' style='margin:0;'>⚡ 28 欄獨立書架・0 消耗查書・iOS/Android 行事曆・離線快取</p></div>",
    "<div style='display:flex;gap:4px;align-items:center;flex-shrink:0;'>",
    "<select id='m-style-sel' style='width:auto;margin:0;padding:4px 5px;font-size:.69rem;font-weight:700;border-radius:8px;' onchange='setMobileThemeStyle(this.value)' title='切換四大商業風格'><option value='eslite'>🏛️ 書店</option><option value='linear'>⬛ SaaS</option><option value='bookwalker'>🛍️ 書城</option><option value='gallery'>🌸 畫廊</option></select>",
    "<button type='button' id='m-theme-btn' class='btn btn-sm btn-gray' style='padding:5px 7px;font-size:.7rem;' onclick='toggleMobileTheme()'>☀️</button>",
    "<button type='button' class='btn btn-sm btn-gray' style='padding:5px 7px;font-size:.7rem;' onclick='syncOfflineCache(true,null,false)'>🔄</button>",
    "</div>",
    "</div>",
    "<div id='offlineBar' style='margin-top:6px;padding:4px 8px;border-radius:7px;background:var(--m-inset);border:1px solid var(--m-bd);font-size:.69rem;color:var(--m-link);'><span id='offlineStatus'>☁️ 正在檢查本機表單快取...</span></div>",
    "<div id='scanMsg' style='font-size:.77rem;color:#f59e0b;margin-top:6px;display:none;'></div>",
    "</div>",
    "<div id='m-pur-controls' style='display:none;'>",
    "<div class='card' style='padding:10px;'>",
    "<div id='mcat-bar' class='mcat-row'>",
    "<button type='button' id='mcat-all' class='mcat-btn on-all' onclick=\"setMobileShelfCat('all')\">📚 全部</button>",
    "<button type='button' id='mcat-novel' class='mcat-btn' onclick=\"setMobileShelfCat('novel')\">📖 小說</button>",
    "<button type='button' id='mcat-manga' class='mcat-btn' onclick=\"setMobileShelfCat('manga')\">💬 漫畫</button>",
    "<button type='button' id='mcat-doujin' class='mcat-btn' onclick=\"setMobileShelfCat('doujin')\">🎨 同人</button>",
    "</div>",
    "<div class='mrel-row'>",
    "<button type='button' id='mpur-all' class='mrel-btn on-all' onclick=\"setMobilePurKind('all')\">全部載體</button>",
    "<button type='button' id='mpur-phys' class='mrel-btn' onclick=\"setMobilePurKind('physical')\">📦 實體</button>",
    "<button type='button' id='mpur-ebook' class='mrel-btn' onclick=\"setMobilePurKind('ebook')\">📱 電子</button>",
    "<button type='button' id='mpur-dual' class='mrel-btn' onclick=\"setMobilePurKind('dual')\">📦+📱 雙版</button>",
    "<button type='button' id='mpur-lent' class='mrel-btn' onclick=\"setMobilePurKind('lent')\">🤝 借出</button>",
    "</div>",
    "<div class='row' style='margin-bottom:6px;'>",
    "<button type='button' id='mshelf-series' class='btn btn-sm btn-blue' style='flex:1' onclick=\"setMobileShelfMode('series')\">📦 套書</button>",
    "<button type='button' id='mshelf-single' class='btn btn-sm btn-gray' style='flex:1' onclick=\"setMobileShelfMode('single')\">📖 單冊</button>",
    "<button type='button' id='mshelf-cabinet' class='btn btn-sm btn-gray' style='flex:1' onclick=\"setMobileShelfMode('cabinet')\">🗄️ 書櫃</button>",
    "<button type='button' id='mshelf-safe' class='btn btn-sm btn-gray' style='flex:0.9' onclick='toggleMobileSafeMode()'>🙈 模糊</button>",
    "</div>",
    "<div class='row' style='margin-bottom:6px;'>",
    "<select id='mpur-sort' style='flex:1;margin-bottom:0;padding:6px 6px;font-size:.73rem;' onchange='renderMobilePurchased()'>",
    "<option value='date:desc'>購買日 (新→舊)</option><option value='date:asc'>購買日 (舊→新)</option>",
    "<option value='publish_date:desc'>出版日 (新→舊)</option><option value='title:asc'>書名 (A→Z)</option>",
    "<option value='publisher:asc'>出版社</option><option value='rating:desc'>評分 (高→低)</option>",
    "<option value='location:asc'>書櫃位置</option><option value='circle:asc'>社團名稱</option>",
    "</select>",
    "<select id='mpur-pub' style='flex:1;margin-bottom:0;padding:6px;font-size:.73rem;' onchange='resetPurLimitAndRender()'><option value=''>🏢 全部出版社</option></select>",
    "</div>",
    "<div class='row' style='margin-bottom:6px;'>",
    "<input id='mpur-cir-q' type='text' placeholder='🎨 快搜社團...' style='flex:0.85;margin-bottom:0;padding:6px 8px;font-size:.73rem;' oninput='refreshMobileCircleSelect()'/>",
    "<select id='mpur-cir' style='flex:1.15;margin-bottom:0;padding:6px;font-size:.73rem;' onchange='resetPurLimitAndRender()'><option value=''>🎨 全部社團</option></select>",
    "</div>",
    "<div class='search-bar-row'>",
    "<input id='mpur-q' type='text' placeholder='篩選書名／條碼／作者／社團／書櫃（0 消耗）...' oninput='resetPurLimitAndRender()'/>",
    "<label class='scan-mini' title='掃碼查已購'>📷 掃碼<input class='file-overlay' type='file' accept='image/*' capture='environment' onchange=\"onPhotoPicked(event,'pur')\"/></label>",
    "</div>",
    "<div id='mpur-cov-bar' style='margin:5px 0 4px;'></div>",
    "<div id='mpur-summary' style='font-size:.73rem;color:var(--m-link);font-weight:700;'></div>",
    "</div>",
    "</div>",
    "<div id='mpur-list' style='display:none;'></div>",
    "<div id='m-scan-controls'>",
    "<div class='card' style='padding:11px;'>",
    "<input id='q' type='text' placeholder='輸入條碼 ISBN/471、書名（支援跳字如 天使 12）或作者...' autocomplete='off'/>",
    "<div class='row' style='margin-bottom:6px;'>",
    "<button type='button' class='btn btn-blue' onclick='doSearch()'>⚡ 純查表單（0 消耗）</button>",
    "<button type='button' class='btn btn-green' onclick='doSmartSearch()'>🌐 查無即搜外部</button>",
    "</div>",
    "<div class='row' style='margin-bottom:6px;'>",
    "<label class='btn btn-amber' style='margin:0;'>📷 拍照掃條碼<input class='file-overlay' type='file' accept='image/*' capture='environment' onchange=\"onPhotoPicked(event,'main')\"/></label>",
    "<label class='btn btn-purple' style='margin:0;'>🖼️ 相簿選照片<input class='file-overlay' type='file' accept='image/*' onchange=\"onPhotoPicked(event,'main')\"/></label>",
    "</div>",
    "<button type='button' class='btn btn-teal' style='width:100%;margin-bottom:5px;' onclick='openManualForm()'>✍️ 手動錄入（會場／同人／無條碼）</button>",
    "<label class='chk-lbl' style='margin:0;color:var(--m-txt2);font-size:.72rem;'><input type='checkbox' id='chk-auto-ext' onchange='saveAutoExtPref()'/> 掃碼查無表單時自動搜外部（預設關閉＝0 外部消耗）</label>",
    "<img id='previewImg' alt=''/>",
    "</div>",
    "</div>",
    "<div id='out'></div>",
    "<div id='m-wl-controls' style='display:none;'>",
    "<div class='card' style='padding:10px;'>",
    "<div class='row' style='margin-bottom:6px;'>",
    "<button type='button' id='mwl-phys' class='btn btn-sm btn-blue' style='flex:1' onclick=\"setMobileWlKind('physical')\">📦 實體待購</button>",
    "<button type='button' id='mwl-ebook' class='btn btn-sm btn-gray' style='flex:1' onclick=\"setMobileWlKind('ebook')\">📱 電子待購</button>",
    "<button type='button' id='mwl-newbooks' class='btn btn-sm btn-gray' style='flex:1' onclick=\"setMobileWlKind('newbooks')\">🆕 同步新書</button>",
    "</div>",
    "<div id='mwl-rel-wrap' class='mrel-row'>",
    "<button type='button' id='mrel-released' class='mrel-btn on-rel' onclick=\"setMobileRelMode('released')\">✅ 已發售</button>",
    "<button type='button' id='mrel-unreleased' class='mrel-btn' onclick=\"setMobileRelMode('unreleased')\">⏳ 未發售</button>",
    "<button type='button' id='mrel-all' class='mrel-btn' onclick=\"setMobileRelMode('all')\">📋 全部</button>",
    "<button type='button' id='mrel-special' class='mrel-btn' onclick='toggleMobileWlSpecial()'>🎁 特裝</button>",
    "<button type='button' id='mrel-sort' class='mrel-btn' onclick='toggleMobileWlSortDir()' title='切換依出書時間升冪／降冪排列'>📅 新→舊</button>",
    "</div>",
    "<div class='search-bar-row'>",
    "<input id='mwl-q' type='text' placeholder='篩選書名／條碼／作者／出版社（0 消耗）...' oninput='renderMobileWishlists()'/>",
    "<label class='scan-mini' title='掃碼篩選待購'>📷 掃碼<input class='file-overlay' type='file' accept='image/*' capture='environment' onchange=\"onPhotoPicked(event,'wl')\"/></label>",
    "</div>",
    "<div id='mwl-summary' style='font-size:.73rem;color:var(--m-link);font-weight:700;'></div>",
    "</div>",
    "</div>",
    "<div id='mwl-list' style='display:none;'></div>",
    "<div id='m-cal-controls' style='display:none;'>",
    "<div class='card' style='padding:10px;'>",
    "<div class='row' style='margin-bottom:7px;'>",
    "<button type='button' id='mcal-sub-cal' class='btn btn-sm btn-blue' style='flex:1' onclick=\"setMobileCalSub('cal')\">📅 發售月曆與行事曆</button>",
    "<button type='button' id='mcal-sub-gap' class='btn btn-sm btn-gray' style='flex:1' onclick=\"setMobileCalSub('gap')\">🔍 藏書斷集偵測</button>",
    "</div>",
    "<div id='mcal-export-bar'>",
    "<div style='font-size:.72rem;color:var(--m-txt2);margin-bottom:5px;'>📆 <strong>點任一本書</strong>即可加入手機行事曆（自動偵測 iPhone / Android），或縮小範圍批次匯出：</div>",
    "<div class='row'>",
    "<button type='button' class='btn btn-sm btn-amber' style='flex:1' onclick=\"exportMobileIcsScope('vip')\">👑 僅特別關注</button>",
    "<button type='button' class='btn btn-sm btn-teal' style='flex:1' onclick=\"exportMobileIcsScope('wishlist')\">🛒 未發售待購</button>",
    "<button type='button' class='btn btn-sm btn-purple' style='flex:1' onclick=\"exportMobileIcsScope('checked')\">☑️ 匯出勾選 (<span id='calChkCnt'>0</span>)</button>",
    "</div>",
    "</div>",
    "</div>",
    "</div>",
    "<div id='mcal-list' style='display:none;'></div>",
    "<div id='m-stats-panel' style='display:none;'></div>",
    "<div id='basketBar' class='basket-bar'>",
    "<div><strong id='basketCnt' style='font-size:.86rem;color:#86efac;'>已勾 0 本</strong><div id='basketSum' style='font-size:.74rem;color:#fde68a;'>預估總額 $0</div></div>",
    "<button type='button' class='btn btn-green btn-sm' style='padding:8px 11px;' onclick='commitMobileBasket()'>✅ 結帳轉入已購買</button>",
    "</div>",
    "<nav class='bnav'>",
    "<button type='button' id='mtab-pur' class='bnav-btn' onclick=\"switchMobileTab('pur')\"><span class='ico'>🖼️</span>書架</button>",
    "<button type='button' id='mtab-scan' class='bnav-btn on' onclick=\"switchMobileTab('scan')\"><span class='ico'>🔍</span>查書</button>",
    "<button type='button' id='mtab-wl' class='bnav-btn' onclick=\"switchMobileTab('wl')\"><span class='ico'>🛒</span>待購</button>",
    "<button type='button' id='mtab-cal' class='bnav-btn' onclick=\"switchMobileTab('cal')\"><span class='ico'>📅</span>月曆</button>",
    "<button type='button' id='mtab-stats' class='bnav-btn' onclick=\"switchMobileTab('stats')\"><span class='ico'>⚙️</span>統計</button>",
    "</nav>",
    "<div id='mModalBg' class='mmodal-bg' onclick=\"if(event.target===this)closeMModal()\">",
    "<div class='mmodal'><div class='mmodal-hdr'><strong id='mModalTitle'>詳情</strong><button type='button' class='btn btn-sm btn-gray' onclick='closeMModal()'>✕</button></div><div id='mModalBody'></div></div>",
    "</div>",
    "<script>",
    "const WEBAPP_URL=" + JSON.stringify(webAppUrl) + ";",
    "const IS_IOS=/iPad|iPhone|iPod/i.test(navigator.userAgent||'')||(navigator.platform==='MacIntel'&&navigator.maxTouchPoints>1);",
    "let _onlineCands=[]; let _origIsbn=''; let _selIdx=-1; let _lastBook=null;",
    "let _mTab='scan'; let _wlData={physical:[],ebook:[]}; let _purData=[]; let _trackedData=[]; let _nbSnap={newbooks:[],budget:{},tracked_summary:[]};",
    "let _wlKind='physical'; let _wlRelMode='released'; let _wlSpecialOnly=false; let _wlSortDir=(localStorage.getItem('bt_mobile_wl_sort_v1')==='asc'?'asc':'desc'); let _mDrawerSortDir=(localStorage.getItem('bt_mobile_drawer_sort_v1')==='desc'?'desc':'asc'); let _mDrawerCurSn=''; let _purKind='all'; let _purLimit=90; let _basket={}; let _seriesStatuses={}; let _bookCatOv={}; let _seriesCatOv={}; let _customShelfCats=[]; let _seriesCovOv={}; let _doujinCircles=[];",
    "let _mShelfCat='all'; let _mSafeMode=(localStorage.getItem('bt_mobile_safe_blur_v1')==='1'); let _mCircleCounts={};",
    "function syncMobileThemeBtn(){const b=document.getElementById('m-theme-btn'); if(b){const isL=document.documentElement.getAttribute('data-theme')==='light'; b.textContent=isL?'🌙':'☀️';} const s=document.getElementById('m-style-sel'); if(s){s.value=document.documentElement.getAttribute('data-style')||'eslite';}}",
    "function setMobileThemeStyle(st){const v=(st==='linear'||st==='bookwalker'||st==='gallery')?st:'eslite'; document.documentElement.setAttribute('data-style',v); try{localStorage.setItem('bt_mobile_style',v);}catch(_){} syncMobileThemeBtn();}",
    "function toggleMobileTheme(){const isL=document.documentElement.getAttribute('data-theme')==='light'; if(isL){document.documentElement.removeAttribute('data-theme'); try{localStorage.setItem('bt_mobile_theme','dark');}catch(_){}} else{document.documentElement.setAttribute('data-theme','light'); try{localStorage.setItem('bt_mobile_theme','light');}catch(_){}} syncMobileThemeBtn();}",
    "syncMobileThemeBtn();",
    "function isMobileSpecialBook(x){const hay=String((x&&x.edition)||'')+' '+String((x&&x.title)||''); return /(?:特裝|限定|首刷|附錄|豪華|特典|典藏|愛藏)/i.test(hay);}",
    "function toggleMobileWlSpecial(){_wlSpecialOnly=!_wlSpecialOnly; renderMobileWishlists();}",
    "function toggleMobileWlSortDir(){_wlSortDir=(_wlSortDir==='desc'?'asc':'desc'); try{localStorage.setItem('bt_mobile_wl_sort_v1',_wlSortDir);}catch(_){} renderMobileWishlists();}",
    "function _parseMobVolSortKey(b){const raw=String((b&&b.volume)||'').normalize('NFKC').trim(); const t=String((b&&b.title)||'').normalize('NFKC').trim(); const subOff=function(s){if(/上|前/.test(s))return 0.1; if(/中/.test(s))return 0.2; if(/下|後|后/.test(s))return 0.3; return 0;}; let m=raw.match(/^0*(\\d+(?:\\.\\d+)?)\\s*([上中下前後后])?$/); if(m)return parseFloat(m[1])+subOff(m[2]||''); m=t.match(/[（(\\[]\\s*0*(\\d+(?:\\.\\d+)?)\\s*([上中下前後后])?\\s*[）)\\]]/)||t.match(/第\\s*0*(\\d+(?:\\.\\d+)?)\\s*([上中下前後后])?\\s*[集冊卷話]/)||t.match(/(?:Vol\\.?\\s*|\\s+)0*(\\d+(?:\\.\\d+)?)\\s*([上中下前後后])?(?:\\s*(?:完|完結|END|特裝|限定|首刷|附錄|\\(|（|\\[|【|$))/i); if(m)return parseFloat(m[1])+subOff(m[2]||''); if(/[（(\\[【]\\s*全\\s*[）)\\]】]|全[一1][冊册卷]/.test(t)||raw==='全')return 0.5; return Infinity;}",
    "function toggleMobileDrawerSort(){_mDrawerSortDir=(_mDrawerSortDir==='asc'?'desc':'asc'); try{localStorage.setItem('bt_mobile_drawer_sort_v1',_mDrawerSortDir);}catch(_){} if(_mDrawerCurSn)openSeriesDrawer(encodeURIComponent(_mDrawerCurSn));}",
    "function _extractIntVolMob(b){const raw=String((b&&b.volume)||'').trim(); let m=raw.match(/^0*(\\d+)$/); if(!m){const t=String((b&&b.title)||''); m=t.match(/[（(\\[]\\s*0*(\\d+)\\s*[）)\\]]/)||t.match(/第\\s*0*(\\d+)\\s*[集冊卷話]/)||t.match(/\\s+0*(\\d+)\\s*$/);} if(!m)return null; const n=parseInt(m[1],10); return (!isNaN(n)&&n>=1&&n<=300)?n:null;}",
    "function _parseMobCabinetTier(locStr){const s=String(locStr||'').trim(); if(!s)return {cabinet:'📍 未設定書櫃位置',tier:'未分類',isUnset:true}; const m=s.match(/^(.+?)\\s*[-－–—\\/／:：・_\\s]\\s*(.+)$/); if(m)return {cabinet:m[1].trim(),tier:m[2].trim(),isUnset:false}; return {cabinet:s,tier:'本櫃全部',isUnset:false};}",
    "function fmtDualCurrencyMob(ntd,jpy){const ps=[]; if(ntd>0)ps.push('NT$'+ntd.toLocaleString()); if(jpy>0)ps.push('¥'+jpy.toLocaleString()); return ps.length?ps.join(' ＋ '):'NT$0';}",
    "let _calSub='cal'; let _calChecked={};",
    "const OFFLINE_KEY='bt_mobile_offline_v4'; const AUTO_EXT_KEY='bt_mobile_auto_ext_v1'; const SHELF_MODE_KEY='bt_mobile_shelf_mode_v1'; const COV_PREF_KEY='bt_mobile_cov_pref_v1'; const CACHE_TTL_MS=30*60*1000;",
    "let _shelfMode=localStorage.getItem(SHELF_MODE_KEY)||'series';",
    "let _covPref={enabled:false,maxMb:50}; try{const p=JSON.parse(localStorage.getItem(COV_PREF_KEY)||'null'); if(p&&typeof p==='object'){_covPref.enabled=!!p.enabled; _covPref.maxMb=Number(p.maxMb||50);}}catch(_){}",
    "let _offlineSnap=null; let _isSyncing=false;",
    "try{_offlineSnap=JSON.parse(localStorage.getItem(OFFLINE_KEY)||'null');}catch(_){}",
    "function saveAutoExtPref(){try{const el=document.getElementById('chk-auto-ext');if(el)localStorage.setItem(AUTO_EXT_KEY,el.checked?'1':'0');}catch(_){}}",
    "try{const el=document.getElementById('chk-auto-ext');if(el&&localStorage.getItem(AUTO_EXT_KEY)==='1')el.checked=true;}catch(_){}",
    "function saveCovPref(){try{localStorage.setItem(COV_PREF_KEY,JSON.stringify(_covPref));}catch(_){}}",
    "function _mTodayStr(){const d=new Date();return d.getFullYear()+'-'+String(d.getMonth()+1).padStart(2,'0')+'-'+String(d.getDate()).padStart(2,'0');}",
    "function _mIsUnreleased(dt){const s=String(dt||'').trim().slice(0,10);return /^\\d{4}-\\d{2}-\\d{2}$/.test(s) && s>_mTodayStr();}",
    "function esc(s){return String(s||'').replace(/[&<>\"']/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','\"':'&quot;',\"'\":'&#39;'}[c];});}",
    "function setScanMsg(t){const el=document.getElementById('scanMsg');el.textContent=t||'';el.style.display=t?'block':'none';}",
    "function setChip(id,v){const el=document.getElementById(id);if(el)el.value=v;}",
    "function openMModal(title,html){document.getElementById('mModalTitle').textContent=title; document.getElementById('mModalBody').innerHTML=html; document.getElementById('mModalBg').style.display='flex';}",
    "function closeMModal(){document.getElementById('mModalBg').style.display='none';}",
    "function _normFuzzy(s){return String(s||'').toLowerCase().replace(/[\\s\\u3000()（）\\[\\]【】「」『』:：\\-－~～·・!！?？,，.。]/g,'');}",
    "function localFuzzyHit(rawQ, hay, isbnVal){",
    "  const q=String(rawQ||'').trim(); if(!q)return true;",
    "  const ql=q.toLowerCase(); const qd=ql.replace(/[^0-9x]/g,'');",
    "  const bi=String(isbnVal||'').replace(/[^0-9x]/g,'').toLowerCase();",
    "  if(qd.length>=10){return !!(bi && bi===qd);}",
    "  const hl=String(hay||'').toLowerCase();",
    "  if(hl.indexOf(ql)>=0)return true;",
    "  const tokens=ql.split(/\\s+/).filter(Boolean);",
    "  const hn=_normFuzzy(hay);",
    "  if(tokens.length>1){return tokens.every(function(tk){const tn=_normFuzzy(tk); return hl.indexOf(tk)>=0 || (tn && hn.indexOf(tn)>=0);});}",
    "  const qn=_normFuzzy(q); if(!qn)return false;",
    "  if(hn.indexOf(qn)>=0)return true;",
    "  if(qn.length>=2){let qi=0; for(let hi=0;hi<hn.length&&qi<qn.length;hi++){if(hn[hi]===qn[qi])qi++;} if(qi===qn.length)return true;}",
    "  return false;",
    "}",
    "function getBookAttrs(x){",
    "  const s=String(x.note||'');",
    "  const mLoan=s.match(/\\[借出:([^|\\]]+)\\|([^\\]]*)\\]/);",
    "  const mRead=s.match(/\\[(未看|閱讀中|已讀)\\]/);",
    "  const mStar=s.match(/\\[★([1-5])\\]/);",
    "  const mLoc=s.match(/\\[櫃:([^\\]]+)\\]/);",
    "  const mCond=s.match(/\\[書況:([^\\]]+)\\]/);",
    "  const media=(x.media_type==='實體+電子'||x.media_type==='雙版本')?'實體+電子':((x.media_type==='電子書'||x.media_type==='實體書')?x.media_type:(s.indexOf('[電子書]')>=0?'電子書':'實體書'));",
    "  const read=x.read_status||(mRead?mRead[1]:'');",
    "  const star=Number(x.rating||0)||(mStar?Number(mStar[1]):0);",
    "  const loc=x.location||(mLoc?mLoc[1]:'');",
    "  const cond=x.condition||(mCond?mCond[1]:'');",
    "  let loan=null;",
    "  const loanCol=String(x.loan_status||'').trim();",
    "  if(loanCol){const ps=loanCol.split('|'); loan={who:ps[0].trim(),date:(ps[1]||'').trim(),days:0};}",
    "  else if(mLoan){loan={who:mLoan[1].trim(),date:(mLoan[2]||'').trim(),days:0};}",
    "  if(loan&&/^\\d{4}-\\d{2}-\\d{2}/.test(loan.date)){const d1=new Date(loan.date.slice(0,10)+'T00:00:00'),d2=new Date(_mTodayStr()+'T00:00:00'); if(!isNaN(d1.getTime()))loan.days=Math.floor((d2-d1)/86400000);}",
    "  return {isDual:media==='實體+電子',isPhys:(media==='實體書'||media==='實體+電子'),isEbook:(media==='電子書'||media==='實體+電子'),media:media,read:read,star:star,loc:loc,cond:cond,loan:loan,circle:String(x.circle||'').trim()};",
    "}",
    "function isMobileJpyBook(x){const st=String((x&&x.store)||'').toLowerCase(); const u=String((x&&x.url)||'').toLowerCase(); return /(?:melonbooks|メロン|哈密瓜|toranoana|とらのあな|虎之穴|bookwalker\\.jp|booth|dlsite|同人)/i.test(st)||u.indexOf('melonbooks.co.jp')>=0||u.indexOf('toranoana.jp')>=0||u.indexOf('bookwalker.jp')>=0;}",
    "function fmtMobilePrice(x,val){const n=Number(val||0); if(!n)return ''; return (isMobileJpyBook(x)?'¥':'$')+n.toLocaleString();}",
    "function seriesNameOf(xOrTitle){if(xOrTitle&&typeof xOrTitle==='object'){const ex=String(xOrTitle.series_name||'').trim(); if(ex)return ex; xOrTitle=xOrTitle.title||'';} return String(xOrTitle||'').normalize('NFKC').replace(/[（(\\[【][^）)\\]】]*(?:限定|特裝|首刷|附錄|附書卡|完結|END|完|全|\\d+)[^）)\\]】]*[）)\\]】]/gi,' ').replace(/\\s*(?:首刷附錄版|首刷限定版|特裝版|限定版|附書卡|電子書|小說版|漫畫版)\\s*$/gi,' ').replace(/\\s*(?:第?\\s*0*\\d+(?:\\.\\d+)?\\s*[集冊卷話]?|Vol\\.?\\s*\\d+)\\s*$/gi,'').trim()||String(xOrTitle||'');}",
    "let _djAffixRules={enabled:true,prefixes:['【サイン本】','【当選者用】','【サイン会応募用商品】','【直筆サイン入り】'],suffixes:[]}; let _commAffixRules={enabled:true,prefixes:[],suffixes:[]};",
    "function _compileMobAffix(rule,isPref){const s=String(rule||'').normalize('NFKC').trim(); if(!s)return null; const b=s.split('*').map(function(p){return p.replace(/[.*+?^${}()|[\\]\\\\]/g,'\\\\$&');}).join('[^】\\\\]\\n]{0,45}'); try{return new RegExp(isPref?('^\\\\s*'+b+'\\\\s*'):('\\\\s*'+b+'\\\\s*$'),'i');}catch(_){return null;}}",
    "function isMobileSignedBook(xOrTitle,isDjHint){if(xOrTitle&&typeof xOrTitle==='object'){if(String(xOrTitle.signed_book||'').trim()==='是')return true; const raw=String(xOrTitle.title||''); if(isDjHint&&/(?:サイン|直筆|簽名|親簽|当選者用)/i.test(raw))return true; return false;} return !!(isDjHint&&/(?:サイン|直筆|簽名|親簽|当選者用)/i.test(String(xOrTitle||'')));}",
    "function isMobileCompletedBook(xOrTitle){if(xOrTitle&&typeof xOrTitle==='object'){if(String(xOrTitle.completed_book||'').trim()==='是')return true; xOrTitle=xOrTitle.title||'';} const s=String(xOrTitle||'').normalize('NFKC').trim(); return /(?:\\(\\s*\\d+\\s*\\)\\s*完|\\(\\s*\\d+\\s*完\\s*\\)|\\d+\\s*完(?:\\s|$|【|\\[|\\()|\\(\\s*完\\s*\\)|【\\s*完\\s*】|\\[\\s*完\\s*\\]|\\(\\s*全\\s*\\)|【\\s*全\\s*】|\\[\\s*全\\s*\\]|全[一1][冊册卷]|\\bEND\\b|完結|最終卷|最終回)/i.test(s);}",
    "function formatMobileDoujinTitle(xOrTitle,forceDj){let raw='',isDj=!!forceDj,explicitSigned=false; if(xOrTitle&&typeof xOrTitle==='object'){raw=String(xOrTitle.title||'').trim(); explicitSigned=(String(xOrTitle.signed_book||'').trim()==='是'); const cir=String(xOrTitle.circle||'').trim(),ed=String(xOrTitle.edition||''),st=String(xOrTitle.store||'').toLowerCase(),u=String(xOrTitle.url||'').toLowerCase(); if(cir||/同人/.test(ed)||u.indexOf('melonbooks')>=0||u.indexOf('toranoana')>=0||/melon|哈密瓜|tora|虎之穴|會場|comiket/.test(st))isDj=true;} else {raw=String(xOrTitle||'').trim();} const isSigned=explicitSigned||(isDj&&/(?:サイン|直筆|簽名|親簽|当選者用)/i.test(raw)); const rules=isDj?_djAffixRules:_commAffixRules; if(!raw||!rules||rules.enabled===false)return {text:raw,isSigned:isSigned,changed:false}; const pRegs=(rules.prefixes||[]).map(function(r){return _compileMobAffix(r,true);}).filter(Boolean); const sRegs=(rules.suffixes||[]).map(function(r){return _compileMobAffix(r,false);}).filter(Boolean); if(!pRegs.length&&!sRegs.length)return {text:raw,isSigned:isSigned,changed:false}; let cur=raw; for(let stp=0;stp<8;stp++){let chg=false; const cn=cur.normalize('NFKC'); for(let i=0;i<pRegs.length;i++){const m=cn.match(pRegs[i]); if(m&&m[0].length>0&&m[0].length<cn.length){cur=cur.slice(m[0].length).trim(); chg=true; break;}} if(chg)continue; for(let i=0;i<sRegs.length;i++){const m=cn.match(sRegs[i]); if(m&&m.index>0){cur=cur.slice(0,m.index).trim(); chg=true; break;}} if(!chg)break;} const out=cur.trim()||raw; return {text:out,isSigned:isSigned,changed:out!==raw};}",
    "const IDB_NAME='bt_mobile_covers_v1', IDB_STORE='covers'; let _idb=null; const _memCovUrl={}; const _covInflight={}; let _covRunId=0;",
    "function openCovDb(){return new Promise(function(res){if(_idb)return res(_idb); if(!('indexedDB' in window))return res(null); try{const r=indexedDB.open(IDB_NAME,1); r.onupgradeneeded=function(){const db=r.result; if(!db.objectStoreNames.contains(IDB_STORE))db.createObjectStore(IDB_STORE,{keyPath:'k'});}; r.onsuccess=function(){_idb=r.result;res(_idb);}; r.onerror=function(){res(null);};}catch(_){res(null);}});}",
    "function _compressDataUrlToThumb(dataUrl, maxW){return new Promise(function(resolve){if(!dataUrl||typeof document==='undefined')return resolve(dataUrl||''); const img=new Image(); img.onload=function(){try{const mw=maxW||260; let w=img.naturalWidth||img.width||0, h=img.naturalHeight||img.height||0; if(!w||!h)return resolve(dataUrl); if(w>mw){h=Math.max(1,Math.round(h*mw/w)); w=mw;} const cv=document.createElement('canvas'); cv.width=w; cv.height=h; const ctx=cv.getContext('2d'); if(!ctx)return resolve(dataUrl); ctx.drawImage(img,0,0,w,h); let out=''; try{out=cv.toDataURL('image/webp',0.78);}catch(_){} if(!out||out.indexOf('data:image/webp')!==0)out=cv.toDataURL('image/jpeg',0.78); resolve((out&&out.length<dataUrl.length)?out:dataUrl);}catch(_){resolve(dataUrl);}}; img.onerror=function(){resolve(dataUrl);}; img.src=dataUrl;});}",
    "async function idbGetCov(k){if(_memCovUrl[k])return _memCovUrl[k]; const db=await openCovDb(); if(!db)return ''; return new Promise(function(res){try{const tx=db.transaction(IDB_STORE,'readonly'); const rq=tx.objectStore(IDB_STORE).get(k); rq.onsuccess=function(){const rec=rq.result; const v=(rec&&rec.d)||''; if(v){_memCovUrl[k]=v; if(Date.now()-Number(rec.ts||0)>3600000){try{const txw=db.transaction(IDB_STORE,'readwrite'); txw.objectStore(IDB_STORE).put({k:k,d:v,bytes:v.length,ts:Date.now()});}catch(_){}}} res(v);}; rq.onerror=function(){res('');};}catch(_){res('');}});}",
    "async function idbPutCov(k,dataUrl,maxBytesOpt){const slim=await _compressDataUrlToThumb(dataUrl,260); _memCovUrl[k]=slim; const db=await openCovDb(); if(!db)return slim; const cap=maxBytesOpt||(Math.max(5,Number(_covPref.maxMb||50))*1024*1024); return new Promise(function(res){try{const tx=db.transaction(IDB_STORE,'readwrite'); const st=tx.objectStore(IDB_STORE); const rqAll=st.getAll(); rqAll.onsuccess=function(){const arr=rqAll.result||[]; let total=0; arr.forEach(function(x){if(x.k!==k)total+=Number(x.bytes||0);}); if(total+slim.length>cap){arr.filter(function(x){return x.k!==k;}).sort(function(a,b){return Number(a.ts||0)-Number(b.ts||0);}).forEach(function(old){if(total+slim.length>cap){st.delete(old.k); delete _memCovUrl[old.k]; total-=Number(old.bytes||0);}});} st.put({k:k,d:slim,bytes:slim.length,ts:Date.now()});}; tx.oncomplete=function(){res(slim);}; tx.onerror=function(){res(slim);};}catch(_){res(slim);}});}",
    "async function idbStats(){const db=await openCovDb(); if(!db)return {count:0,bytes:0}; return new Promise(function(res){try{const tx=db.transaction(IDB_STORE,'readonly'); const rq=tx.objectStore(IDB_STORE).getAll(); rq.onsuccess=function(){const arr=rq.result||[]; let b=0; arr.forEach(function(x){b+=Number(x.bytes||0);}); res({count:arr.length,bytes:b});}; rq.onerror=function(){res({count:0,bytes:0});};}catch(_){res({count:0,bytes:0});}});}",
    "async function idbClearAll(){Object.keys(_memCovUrl).forEach(function(k){delete _memCovUrl[k];}); const db=await openCovDb(); if(!db)return; return new Promise(function(res){try{const tx=db.transaction(IDB_STORE,'readwrite'); tx.objectStore(IDB_STORE).clear(); tx.oncomplete=function(){res(true);};}catch(_){res(false);}});}",
    "function _proxyFetchAndCache(k,u){if(_covInflight[k])return _covInflight[k]; _covInflight[k]=new Promise(function(resolve){google.script.run.withSuccessHandler(async function(r){delete _covInflight[k]; if(r&&r.ok&&r.data_url){const slim=await idbPutCov(k,r.data_url); resolve({ok:true,data_url:slim||r.data_url});} else resolve({ok:false,error:(r&&r.error)||'代理抓取失敗'});}).withFailureHandler(function(e){delete _covInflight[k]; resolve({ok:false,error:String(e||'連線逾時')});}).mobileProxyCover(u);}); return _covInflight[k];}",
    "function enableMobileCoversQuick(){_covPref.enabled=true; saveCovPref(); renderMobilePurchased();}",
    "async function refreshMobileShelfCovBar(){const el=document.getElementById('mpur-cov-bar'); if(!el)return; const cloudCnt=(_purData||[]).filter(function(x){return !!x.cover_url;}).length; if(!_covPref.enabled){el.innerHTML=\"<div style='display:flex;align-items:center;justify-content:space-between;gap:8px;padding:6px 9px;border-radius:9px;border:1px solid var(--m-bd2);background:var(--m-inset);font-size:.72rem;color:var(--m-txt2);'><span>🖼️ 手機書封尚未開啟（支援直連秒開＋縮圖快取）</span><button type='button' class='btn btn-sm btn-blue' style='white-space:nowrap;' onclick='enableMobileCoversQuick()'>✨ 一鍵開啟</button></div>\"; return;} const st=await idbStats(); const mb=(st.bytes/1048576).toFixed(2); const hint=cloudCnt?('🖼️ 已快取 '+st.count+' 張（'+mb+'/'+_covPref.maxMb+' MB・自動縮圖＋LRU）'):'🖼️ 雲端尚無封面網址（請於電腦書架點「☁️ 補推封面網址至手機」）'; el.innerHTML=\"<div style='display:flex;align-items:center;justify-content:space-between;gap:6px;font-size:.71rem;color:var(--m-muted);'><span>\"+hint+\"</span><button type='button' class='btn btn-sm btn-gray' style='padding:2px 7px;font-size:.68rem;' onclick=\\\"switchMobileTab('stats')\\\">⚙️ 管理</button></div>\";}",
    "async function hydrateShelfCovers(){refreshMobileShelfCovBar(); if(!_covPref.enabled)return; const myRun=++_covRunId; const imgs=[].slice.call(document.querySelectorAll('img[data-cov-k]')); const misses=[]; for(let i=0;i<imgs.length;i++){const img=imgs[i]; const k=img.getAttribute('data-cov-k'); const u=img.getAttribute('data-cov-u'); if(!k)continue; const hit=await idbGetCov(k); if(hit){img.src=hit; img.style.display='block'; if(img.parentElement)img.parentElement.classList.add('has-cover');} else if(u&&navigator.onLine){img.referrerPolicy='no-referrer'; img.src=u; img.style.display='block'; misses.push({img:img,k:k,u:u});}} if(!misses.length)return; let ptr=0; async function worker(){while(ptr<misses.length&&myRun===_covRunId){const it=misses[ptr++]; const pr=await _proxyFetchAndCache(it.k,it.u); if(myRun!==_covRunId)return; if(pr&&pr.ok&&pr.data_url){if(!it.img.complete||it.img.naturalWidth===0){it.img.src=pr.data_url; it.img.style.display='block'; if(it.img.parentElement)it.img.parentElement.classList.add('has-cover');}}}} await Promise.all([worker(),worker()]); refreshMobileShelfCovBar();}",
    "async function preloadMobileCovers(){if(!_covPref.enabled){alert('請先開啟上方「啟用手機封面顯示與首次讀取自動快取」開關');return;} const allWithUrl=(_purData||[]).filter(function(x){return !!x.cover_url;}); if(!allWithUrl.length){alert('目前雲端精簡索引尚無封面網址，請先在電腦端「🖼️ 藏書書架牆」點一次「☁️ 補推封面網址至手機」，再點下方「⚡ 強制全量重拉」或「🔄 版本戳輕量檢查」！');return;} const pending=[]; for(let i=0;i<allWithUrl.length&&pending.length<50;i++){const b=allWithUrl[i]; const k=b.record_id||b.isbn||b.book_key||b.title; const ex=await idbGetCov(k); if(!ex)pending.push({b:b,k:k});} if(!pending.length){alert('✅ 所有具封面網址的書籍皆已快取於本機！');return;} const btn=document.getElementById('btn-preload-cov'); if(btn){btn.disabled=true; btn.textContent='⏳ 預載縮圖中...';} let okCnt=0; let failCnt=0; const errMap={};",
    "  for(let i=0;i<pending.length;i++){const p=pending[i]; const pr=await _proxyFetchAndCache(p.k,p.b.cover_url); if(pr&&pr.ok&&pr.data_url){okCnt++;} else{failCnt++; const ek=String((pr&&pr.error)||'失敗').slice(0,36); errMap[ek]=(errMap[ek]||0)+1;} if(btn)btn.textContent='⏳ 已快取 '+okCnt+' / 失敗 '+failCnt+'（共 '+pending.length+'）';}",
    "  if(btn){btn.disabled=false; btn.textContent='⬇️ 接力預載下一批（50 張）';} renderMobileStats(); const errHint=failCnt?('\\n⚠️ 代理略過 '+failCnt+' 張（瀏覽書架時仍會以無 Referer 直連即時顯示）：'+Object.keys(errMap).slice(0,3).map(function(k){return k+'×'+errMap[k];}).join('、')):''; alert('✅ 封面縮圖預載完成：成功快取 '+okCnt+' 張（自動壓縮省空間＋滿額自動 LRU 淘汰最舊）！'+errHint);",
    "}",
    "function _findMobLinkedCircles(b){if(!b||!Array.isArray(_doujinCircles)||!_doujinCircles.length)return []; const names=[]; [b.illustrator,b.author].forEach(function(raw){String(raw||'').split(/[\\/／、,，&＆]+/).forEach(function(s){const k=_normFuzzy(s); if(k&&k.length>=2&&names.indexOf(k)<0)names.push(k);});}); if(!names.length)return []; const hits=[]; const seen={}; _doujinCircles.forEach(function(c){if(!c||!c.circle_name)return; const cAuths=(Array.isArray(c.authors)?c.authors:[]).map(function(a){return _normFuzzy(a);}).filter(Boolean); const matched=names.some(function(n){return cAuths.indexOf(n)>=0;}); if(matched&&!seen[c.circle_name]){seen[c.circle_name]=true; hits.push(c.circle_name);}}); return hits;}",
    "function swapMobFields(idA,idB){const a=document.getElementById(idA), b=document.getElementById(idB); if(!a||!b)return; const tmp=a.value; a.value=b.value; b.value=tmp;}",
    "function applySnapToMem(snap){if(!snap)return; _wlData={physical:snap.physical||[],ebook:snap.ebook||[]}; _purData=snap.purchased||[]; _trackedData=snap.tracked||[]; _nbSnap=snap.newbooks_snap||{newbooks:[],budget:{},tracked_summary:[]}; if(snap.doujin_affix_rules)_djAffixRules=snap.doujin_affix_rules; if(snap.commercial_affix_rules)_commAffixRules=snap.commercial_affix_rules; if(snap.series_statuses&&typeof snap.series_statuses==='object')_seriesStatuses=snap.series_statuses; if(snap.book_category_overrides&&typeof snap.book_category_overrides==='object')_bookCatOv=snap.book_category_overrides; if(snap.series_category_overrides&&typeof snap.series_category_overrides==='object')_seriesCatOv=snap.series_category_overrides; if(Array.isArray(snap.custom_shelf_categories))_customShelfCats=snap.custom_shelf_categories; if(snap.series_cover_overrides&&typeof snap.series_cover_overrides==='object')_seriesCovOv=snap.series_cover_overrides; if(Array.isArray(snap.doujin_circles))_doujinCircles=snap.doujin_circles;}",
    "function updateOfflineBar(modeText){const el=document.getElementById('offlineStatus'); if(!el)return; if(modeText){el.textContent=modeText; return;} if(_offlineSnap){const pCnt=(_offlineSnap.purchased||[]).length; const wCnt=(_offlineSnap.physical||[]).length+(_offlineSnap.ebook||[]).length; const revTxt=_offlineSnap.revision?(' v#'+_offlineSnap.revision):''; const pre=navigator.onLine?'⚡ 零消耗快取':'✈️ 離線快查'; el.textContent=pre+revTxt+'｜已購 '+pCnt+'・待購 '+wCnt+'（'+(_offlineSnap.synced_at||'')+'）';}else{el.textContent=navigator.onLine?'☁️ 尚未建立表單快取，請按右上「🔄 同步」':'✈️ 離線模式（尚無快取）';}}",
    "function saveOfflineSnap(r){if(!r||!r.ok)return; _offlineSnap={revision:Number(r.revision||1),synced_at:r.synced_at||_mTodayStr(),synced_ts:Date.now(),physical:r.physical||[],ebook:r.ebook||[],purchased:r.purchased||[],tracked:r.tracked||[],newbooks_snap:r.newbooks_snap||{newbooks:[],budget:{},tracked_summary:[]},doujin_affix_rules:r.doujin_affix_rules||_djAffixRules,commercial_affix_rules:r.commercial_affix_rules||_commAffixRules,series_statuses:r.series_statuses||_seriesStatuses,book_category_overrides:r.book_category_overrides||_bookCatOv,series_category_overrides:r.series_category_overrides||_seriesCatOv,custom_shelf_categories:Array.isArray(r.custom_shelf_categories)?r.custom_shelf_categories:_customShelfCats,series_cover_overrides:(r.series_cover_overrides&&typeof r.series_cover_overrides==='object')?r.series_cover_overrides:_seriesCovOv,doujin_circles:Array.isArray(r.doujin_circles)?r.doujin_circles:_doujinCircles}; applySnapToMem(_offlineSnap); try{localStorage.setItem(OFFLINE_KEY,JSON.stringify(_offlineSnap));}catch(_){} updateOfflineBar();}",
    "function persistMemSnap(newRev){if(!_offlineSnap)_offlineSnap={revision:1,synced_at:_mTodayStr(),synced_ts:Date.now()}; if(newRev)_offlineSnap.revision=Number(newRev); _offlineSnap.physical=_wlData.physical||[]; _offlineSnap.ebook=_wlData.ebook||[]; _offlineSnap.purchased=_purData||[]; _offlineSnap.tracked=_trackedData||[]; _offlineSnap.newbooks_snap=_nbSnap||{}; try{localStorage.setItem(OFFLINE_KEY,JSON.stringify(_offlineSnap));}catch(_){} updateOfflineBar();}",
    "function syncOfflineCache(showAlert, onDone, forceFull){",
    "  if(_isSyncing)return; _isSyncing=true;",
    "  const localRev=(_offlineSnap&&_offlineSnap.revision)?Number(_offlineSnap.revision):0;",
    "  updateOfflineBar(forceFull?'⏳ 強制同步試算表全書單...':'⏳ 檢查雲端版本戳（無變動不重讀表單）...');",
    "  google.script.run.withSuccessHandler(function(r){",
    "    _isSyncing=false;",
    "    if(r&&r.ok&&r.unchanged){if(_offlineSnap){_offlineSnap.synced_ts=Date.now(); try{localStorage.setItem(OFFLINE_KEY,JSON.stringify(_offlineSnap));}catch(_){}} updateOfflineBar(); if(typeof onDone==='function')onDone(true); if(showAlert)alert('✅ 雲端表單無新變動（v#'+(r.revision||localRev)+'），已沿用本機快取（0 全表讀取）！'); return;}",
    "    if(r&&r.ok){saveOfflineSnap(r); if(_mTab==='wl')renderMobileWishlists(); if(_mTab==='pur')renderMobilePurchased(); if(_mTab==='cal')renderMobileCalTab(); if(_mTab==='stats')renderMobileStats(); if(typeof onDone==='function')onDone(true); if(showAlert)alert('✅ 已同步最新書單（v#'+(r.revision||1)+'）：已購 '+_purData.length+' 本／待購 '+(_wlData.physical.length+_wlData.ebook.length)+' 本');}",
    "    else{updateOfflineBar('⚠️ 同步失敗，繼續使用現有快取'); if(typeof onDone==='function')onDone(false);}",
    "  }).withFailureHandler(function(){_isSyncing=false; updateOfflineBar(_offlineSnap?'✈️ 離線快查模式（改用本機快取）':'❌ 連線失敗且尚無快取'); if(typeof onDone==='function')onDone(false);}).mobileCheckAndSync(localRev, !!forceFull);",
    "}",
    "function localLookup(q){",
    "  const ql=String(q||'').trim(); const qd=ql.toLowerCase().replace(/[^0-9x]/g,''); const isIsbn=(qd.length===13||qd.length===10);",
    "  const hitItem=function(b){return localFuzzyHit(ql,[b.title,b.series_name,b.author,b.illustrator,b.publisher,b.circle,b.isbn,b.note].join(' '),b.isbn);};",
    "  const pur=(_purData||[]).filter(hitItem).slice(0,25);",
    "  const wl=(_wlData.physical||[]).concat(_wlData.ebook||[]).filter(hitItem).slice(0,25);",
    "  return {ok:true,local_only:true,offline:!navigator.onLine,query:ql,isbn:isIsbn?qd:'',purchased:pur,wishlist:wl};",
    "}",
    "if(_offlineSnap){applySnapToMem(_offlineSnap);}",
    "updateOfflineBar();",
    "const _needInitialSync=!_offlineSnap || !(_offlineSnap.synced_ts) || ((Date.now()-_offlineSnap.synced_ts)>CACHE_TTL_MS);",
    "if(navigator.onLine && _needInitialSync){setTimeout(function(){syncOfflineCache(false);},350);}",
    "function setMobileRelMode(m){_wlRelMode=m; renderMobileWishlists();}",
    "function setMobilePurKind(k){_purKind=k; _purLimit=90; renderMobilePurchased();}",
    "function setMobileShelfCat(c){_mShelfCat=c; _purLimit=90; renderMobilePurchased();}",
    "function toggleMobileSafeMode(){_mSafeMode=!_mSafeMode; try{localStorage.setItem('bt_mobile_safe_blur_v1',_mSafeMode?'1':'0');}catch(_){} renderMobilePurchased();}",
    "function parseMobileNoteCat(note){const m=String(note||'').match(/\\[分類:([^\\[\\]\\r\\n]+)\\]/); if(!m)return ''; const v=String(m[1]||'').trim(); if(!v)return ''; if(v==='輕小說'||v==='小說'||v==='novel')return 'novel'; if(v==='漫畫'||v==='manga')return 'manga'; if(v==='同人本'||v==='同人'||v==='doujin')return 'doujin'; return v;}",
    "function applyMobileNoteCat(note,cat){let s=String(note||'').replace(/\\[分類:[^\\[\\]\\r\\n]+\\]/g,'').replace(/\\s+/g,' ').trim(); const c=String(cat||'').replace(/[\\[\\]]/g,'').trim(); const mp={novel:'輕小說',manga:'漫畫',doujin:'同人本'}; const tag=mp[c]||(c&&c!=='auto'?c:''); if(tag)s=(s?s+' ':'')+'[分類:'+tag+']'; return s;}",
    "function getMobileCustomCatList(){const out=[]; const seen={}; (_customShelfCats||[]).forEach(function(it){if(!it||!it.name)return; const n=String(it.name).trim(); if(!n||seen[n])return; seen[n]=true; out.push({name:n,icon:String(it.icon||'🏷️'),color:String(it.color||'indigo')});}); return out;}",
    "function classifyMobileCat(x,t){const nc=parseMobileNoteCat(x.note); if(nc)return nc; const ovk=String(x.record_id||x.book_key||x.title||''); if(ovk&&_bookCatOv&&_bookCatOv[ovk])return _bookCatOv[ovk]; const sn=String(x.series_name||seriesNameOf(x)||'').trim(); if(sn&&_seriesCatOv){if(_seriesCatOv[sn])return _seriesCatOv[sn]; const nsn=_normFuzzy(sn); const ks=Object.keys(_seriesCatOv); for(let i=0;i<ks.length;i++){if(_normFuzzy(ks[i])===nsn&&_seriesCatOv[ks[i]])return _seriesCatOv[ks[i]];}} const cir=(t&&t.circle)||String(x.circle||'').trim(); const ed=String(x.edition||''); const st=String(x.store||''); const nt=String(x.note||''); if(cir||/同人/i.test(ed)||/會場|comiket|\\b(?:ff|cwt)\\d*/i.test(st))return 'doujin'; const hay=[x.title,ed,nt].join(' '); if(/輕小說|小說|文庫|novel/i.test(hay)||/^(?:三日月|平心|深空|威向|四季|魔豆|輕適)$/.test(String(x.publisher||'').trim()))return 'novel'; return 'manga';}",
    "function isMobileSensitive(x,cat){if(cat==='doujin')return true; return /(?:\\(限\\)|（限）|限制級|R18|R-18|18禁|成人|melonbooks|toranoana|哈密瓜|虎之穴)/i.test([x.title,x.edition,x.note,x.store,x.url].join(' '));}",
    "function refreshMobileCircleSelect(){const sel=document.getElementById('mpur-cir'); if(!sel)return; const cur=sel.value; const q=(document.getElementById('mpur-cir-q')&&document.getElementById('mpur-cir-q').value||'').trim().toLowerCase(); const names=Object.keys(_mCircleCounts).filter(function(n){return !q||n.toLowerCase().indexOf(q)>=0;}).sort(function(a,b){return (_mCircleCounts[b]-_mCircleCounts[a])||a.localeCompare(b,'zh-Hant');}); sel.innerHTML=\"<option value=''>🎨 全部社團 (\"+names.length+\")</option>\"+names.slice(0,150).map(function(n){return \"<option value='\"+esc(n)+\"'>\"+esc(n)+' ('+_mCircleCounts[n]+\")</option>\";}).join(''); if(cur&&names.indexOf(cur)>=0)sel.value=cur;}",
    "function setMobileShelfMode(m){_shelfMode=m; try{localStorage.setItem(SHELF_MODE_KEY,m);}catch(_){} renderMobilePurchased();}",
    "function resetPurLimitAndRender(){_purLimit=90; renderMobilePurchased();}",
    "function setMobileCalSub(s){_calSub=s; renderMobileCalTab();}",
    "function switchMobileTab(t){",
    "  _mTab=t;",
    "  ['pur','scan','wl','cal','stats'].forEach(function(k){const el=document.getElementById('mtab-'+k); if(el)el.className='bnav-btn'+(t===k?' on':'');});",
    "  document.getElementById('m-scan-controls').style.display=(t==='scan')?'block':'none';",
    "  document.getElementById('out').style.display=(t==='scan')?'block':'none';",
    "  document.getElementById('m-wl-controls').style.display=(t==='wl')?'block':'none';",
    "  document.getElementById('mwl-list').style.display=(t==='wl')?'block':'none';",
    "  document.getElementById('m-pur-controls').style.display=(t==='pur')?'block':'none';",
    "  document.getElementById('mpur-list').style.display=(t==='pur')?'block':'none';",
    "  document.getElementById('m-cal-controls').style.display=(t==='cal')?'block':'none';",
    "  document.getElementById('mcal-list').style.display=(t==='cal')?'block':'none';",
    "  document.getElementById('m-stats-panel').style.display=(t==='stats')?'block':'none';",
    "  updateBasketBar();",
    "  if(t==='wl'){if(!_offlineSnap&&navigator.onLine)syncOfflineCache(false); else renderMobileWishlists();}",
    "  if(t==='pur'){if(!_offlineSnap&&navigator.onLine)syncOfflineCache(false); else renderMobilePurchased();}",
    "  if(t==='cal'){if(!_offlineSnap&&navigator.onLine)syncOfflineCache(false); else renderMobileCalTab();}",
    "  if(t==='stats'){if(!_offlineSnap&&navigator.onLine)syncOfflineCache(false); else renderMobileStats();}",
    "}",
    "function sortBooksArr(arr, spec){",
    "  const ps=String(spec||'date:desc').split(':'); const f=ps[0], dir=(ps[1]==='asc'?1:-1);",
    "  return arr.slice().sort(function(a,b){",
    "    let va='', vb='';",
    "    if(f==='rating'){return ((Number(a.rating||0)-Number(b.rating||0))*dir);}",
    "    if(f==='date'){va=String(a.date||''); vb=String(b.date||'');}",
    "    else if(f==='publish_date'){va=String(a.publish_date||''); vb=String(b.publish_date||'');}",
    "    else if(f==='publisher'){va=String(a.publisher||''); vb=String(b.publisher||'');}",
    "    else if(f==='location'){va=String(a.location||''); vb=String(b.location||'');}",
    "    else if(f==='circle'){va=String(a.circle||''); vb=String(b.circle||'');}",
    "    else{va=String(a.title||''); vb=String(b.title||'');}",
    "    return va.localeCompare(vb,'zh-Hant')*dir;",
    "  });",
    "}",
    "function renderMobilePurchased(){",
    "  const kw=(document.getElementById('mpur-q').value||'').trim();",
    "  const sortSpec=(document.getElementById('mpur-sort')&&document.getElementById('mpur-sort').value)||'date:desc';",
    "  const all=(_purData||[]).map(function(x,idx){const t=getBookAttrs(x); const cat=classifyMobileCat(x,t); const cir=t.circle||(cat==='doujin'?String(x.publisher||'').trim():''); return {x:x,idx:idx,t:t,cat:cat,cir:cir,sens:isMobileSensitive(x,cat)};});",
    "  let cNov=0,cMan=0,cDou=0; const cCustom={}; const pubSet={}; _mCircleCounts={};",
    "  all.forEach(function(o){if(o.cat==='novel')cNov++; else if(o.cat==='doujin')cDou++; else if(o.cat==='manga')cMan++; else cCustom[o.cat]=(cCustom[o.cat]||0)+1; if(o.cir)_mCircleCounts[o.cir]=(_mCircleCounts[o.cir]||0)+1; const p=String(o.x.publisher||'').trim(); if(p&&o.cat!=='doujin'&&p!==o.cir&&!/melonbooks|toranoana|哈密瓜|虎之穴/i.test(p))pubSet[p]=true;});",
    "  const cList=getMobileCustomCatList(); const cNames={}; cList.forEach(function(c){cNames[c.name]=true;}); Object.keys(cCustom).forEach(function(k){if(!cNames[k])cList.push({name:k,icon:'🏷️',color:'indigo'});});",
    "  const catBar=document.getElementById('mcat-bar'); if(catBar){let ch=\"<button type='button' class='mcat-btn\"+(_mShelfCat==='all'?' on-all':'')+\"' onclick=\\\"setMobileShelfCat('all')\\\">📚 全部(\"+all.length+\")</button><button type='button' class='mcat-btn\"+(_mShelfCat==='novel'?' on-novel':'')+\"' onclick=\\\"setMobileShelfCat('novel')\\\">📖 小說(\"+cNov+\")</button><button type='button' class='mcat-btn\"+(_mShelfCat==='manga'?' on-manga':'')+\"' onclick=\\\"setMobileShelfCat('manga')\\\">💬 漫畫(\"+cMan+\")</button><button type='button' class='mcat-btn\"+(_mShelfCat==='doujin'?' on-doujin':'')+\"' onclick=\\\"setMobileShelfCat('doujin')\\\">🎨 同人(\"+cDou+\")</button>\"; cList.forEach(function(c){const cnt=cCustom[c.name]||0; const encC=encodeURIComponent(c.name); const onCls=(_mShelfCat===c.name)?(' on-c-'+c.color):''; ch+=\"<button type='button' class='mcat-btn\"+onCls+\"' onclick=\\\"setMobileShelfCat(decodeURIComponent('\"+encC+\"'))\\\">\"+esc(c.icon)+' '+esc(c.name)+'('+cnt+\")</button>\";}); catBar.innerHTML=ch;}",
    "  const pubSel=document.getElementById('mpur-pub'); if(pubSel){const pubs=Object.keys(pubSet).sort(function(a,b){return a.localeCompare(b,'zh-Hant');}); const sig=pubs.join('|'); if(pubSel.getAttribute('data-sig')!==sig){const cp=pubSel.value; pubSel.innerHTML=\"<option value=''>🏢 全部出版社(\"+pubs.length+\")</option>\"+pubs.map(function(p){return \"<option value='\"+esc(p)+\"'>\"+esc(p)+'</option>';}).join(''); pubSel.setAttribute('data-sig',sig); if(pubs.indexOf(cp)>=0)pubSel.value=cp;}}",
    "  refreshMobileCircleSelect();",
    "  const safeBtn=document.getElementById('mshelf-safe'); if(safeBtn){safeBtn.textContent=_mSafeMode?'🙈 開':'🙈 模糊'; safeBtn.className='btn btn-sm '+(_mSafeMode?'btn-purple':'btn-gray');}",
    "  const phys=all.filter(function(o){return o.t.isPhys;});",
    "  const eb=all.filter(function(o){return o.t.isEbook;});",
    "  const dual=all.filter(function(o){return o.t.isDual;});",
    "  const lent=all.filter(function(o){return !!o.t.loan;});",
    "  document.getElementById('mpur-all').textContent='全部('+all.length+')';",
    "  document.getElementById('mpur-all').className='mrel-btn'+(_purKind==='all'?' on-all':'');",
    "  document.getElementById('mpur-phys').textContent='📦 實體('+phys.length+')';",
    "  document.getElementById('mpur-phys').className='mrel-btn'+(_purKind==='physical'?' on-rel':'');",
    "  document.getElementById('mpur-ebook').textContent='📱 電子('+eb.length+')';",
    "  document.getElementById('mpur-ebook').className='mrel-btn'+(_purKind==='ebook'?' on-unrel':'');",
    "  const dualBtn=document.getElementById('mpur-dual'); if(dualBtn){dualBtn.textContent='雙版('+dual.length+')'; dualBtn.className='mrel-btn'+(_purKind==='dual'?' on-lent':'');}",
    "  document.getElementById('mpur-lent').textContent='🤝 借出('+lent.length+')';",
    "  document.getElementById('mpur-lent').className='mrel-btn'+(_purKind==='lent'?' on-lent':'');",
    "  document.getElementById('mshelf-series').className='btn btn-sm '+(_shelfMode==='series'?'btn-blue':'btn-gray');",
    "  document.getElementById('mshelf-single').className='btn btn-sm '+(_shelfMode==='single'?'btn-blue':'btn-gray');",
    "  const cabBtn=document.getElementById('mshelf-cabinet'); if(cabBtn)cabBtn.className='btn btn-sm '+(_shelfMode==='cabinet'?'btn-blue':'btn-gray');",
    "  let src=all; if(_purKind==='physical')src=phys; else if(_purKind==='ebook')src=eb; else if(_purKind==='dual')src=dual; else if(_purKind==='lent')src=lent;",
    "  const fPub=(document.getElementById('mpur-pub')&&document.getElementById('mpur-pub').value)||'';",
    "  const fCir=(document.getElementById('mpur-cir')&&document.getElementById('mpur-cir').value)||'';",
    "  const matchedObjs=src.filter(function(o){if(_mShelfCat!=='all'&&o.cat!==_mShelfCat)return false; if(fPub&&String(o.x.publisher||'').trim()!==fPub)return false; if(fCir&&o.cir!==fCir)return false; const x=o.x; return localFuzzyHit(kw,[x.title,x.author,x.illustrator,x.publisher,x.circle,x.location,x.isbn,x.note,x.date].join(' '),x.isbn);});",
    "  const sortedBooks=sortBooksArr(matchedObjs.map(function(o){return o.x;}), sortSpec);",
    "  const gridCls='shelf-grid'+(_mSafeMode?' safe-blur':'');",
    "  if(!sortedBooks.length){document.getElementById('mpur-summary').textContent='符合 0 / 共 '+src.length+' 本'; document.getElementById('mpur-list').innerHTML=\"<div class='card' style='color:var(--m-muted);text-align:center;'>目前沒有符合條件的已購藏書</div>\"; return;}",
    "  if(_shelfMode==='cabinet'){",
    "    const cabs={}; const cOrder=[]; let located=0;",
    "    sortedBooks.forEach(function(b){const t=getBookAttrs(b); if(t.loc)located++; const p=_parseMobCabinetTier(t.loc); if(!cabs[p.cabinet]){cabs[p.cabinet]={name:p.cabinet,isUnset:p.isUnset,tiers:{},tOrder:[],total:0}; cOrder.push(p.cabinet);} const c=cabs[p.cabinet]; c.total++; if(!c.tiers[p.tier]){c.tiers[p.tier]=[]; c.tOrder.push(p.tier);} c.tiers[p.tier].push(b);});",
    "    cOrder.sort(function(a,b){if(cabs[a].isUnset!==cabs[b].isUnset)return cabs[a].isUnset?1:-1; return a.localeCompare(b,'zh-Hant',{numeric:true});});",
    "    document.getElementById('mpur-summary').textContent='🗄️ 書櫃分層：'+cOrder.length+' 區（已定位 '+located+' / 共 '+sortedBooks.length+' 冊・點書封編輯書櫃）';",
    "    let html='';",
    "    cOrder.forEach(function(cn){",
    "      const c=cabs[cn]; c.tOrder.sort(function(a,b){return a.localeCompare(b,'zh-Hant',{numeric:true});});",
    "      html+=\"<div class='mcab-card'><div class='mcab-hdr'><span>🗄️ \"+esc(c.name)+\"</span><span class='bdg bdg-b'>\"+c.total+\" 冊</span></div>\";",
    "      c.tOrder.forEach(function(tn){",
    "        const arr=c.tiers[tn]; html+=\"<div class='mcab-tier'><div class='mcab-tier-t'><span>📚 \"+esc(tn)+\"</span><span>\"+arr.length+\" 冊</span></div><div class='\"+gridCls+\"'>\";",
    "        arr.slice(0,30).forEach(function(x){",
    "          const t=getBookAttrs(x); const cat=classifyMobileCat(x,t); const sens=isMobileSensitive(x,cat); const covKey=x.record_id||x.isbn||x.book_key||x.title;",
    "          const dS=formatMobileDoujinTitle(x,cat==='doujin'); const imgTag=(x.cover_url&&_covPref.enabled)?(\"<img referrerpolicy='no-referrer' data-cov-k='\"+esc(covKey)+\"' data-cov-u='\"+esc(x.cover_url)+\"' style='display:none' onload=\\\"this.parentElement.classList.add('has-cover')\\\" onerror=\\\"this.style.display='none';this.parentElement.classList.remove('has-cover')\\\"/>\"):'';",
    "          const enc=encodeURIComponent(JSON.stringify(x)); const mCls=(t.isDual?'is-dual':(t.isEbook?'is-eb':'is-ph')); const mTxt=(t.isDual?'雙版':(t.isEbook?'電子':'實體'));",
    "          const doneB=isMobileCompletedBook(x)?\"<span class='bk-done-pill'>🏁 完結</span>\":'';",
    "          const signB=(dS.isSigned||isMobileSignedBook(x,cat==='doujin'))?\"<span class='bk-signed-pill'>✍️ 簽名</span>\":'';",
    "          const brC=(doneB||signB)?(\"<div class='bk-br-stack'>\"+doneB+signB+'</div>'):'';",
    "          html+=\"<div class='bk-tile \"+(sens?'is-sens':'')+\"' onclick=\\\"openEditBookModal('purchased','\"+enc+\"')\\\"><div class='bk-cov'>\"+imgTag+\"<div class='bk-safe-tag'>🙈 模糊保護</div><span class='bk-media-pill \"+mCls+\"'>\"+mTxt+\"</span>\"+brC+\"<div class='bk-cov-fb'>\"+esc(dS.text.slice(0,18))+\"</div></div><div class='bk-info'><div class='bk-title'>\"+esc(dS.text)+\"</div></div></div>\";",
    "        });",
    "        html+='</div>'+(arr.length>30?\"<div style='font-size:.66rem;color:var(--m-muted);margin-top:4px;'>（尚有 \"+(arr.length-30)+\" 冊，可用搜尋篩選）</div>\":'')+'</div>';",
    "      });",
    "      html+='</div>';",
    "    });",
    "    document.getElementById('mpur-list').innerHTML=html; hydrateShelfCovers(); return;",
    "  }",
    "  if(_shelfMode==='series'){",
    "    const groups={}; const order=[];",
    "    sortedBooks.forEach(function(b){const t=getBookAttrs(b); const cat=classifyMobileCat(b,t); const sn=seriesNameOf(b); const gk=sn.toLowerCase().replace(/[\\s\\u3000]+/g,''); if(!groups[gk]){groups[gk]={key:gk,name:sn,cat:cat,items:[],cover:'',pub:b.publisher||'',cir:t.circle||'',media:t.media,sens:isMobileSensitive(b,cat),vols:{},hasEnd:false,hasSigned:false}; order.push(gk);} const g=groups[gk]; g.items.push(b); if(g.media!==t.media)g.media='實體+電子'; if(cat==='novel'&&g.cat==='manga')g.cat='novel'; if(!g.cover&&b.cover_url)g.cover=b.cover_url; if(isMobileSensitive(b,cat))g.sens=true; const vn=_extractIntVolMob(b); if(vn!==null)g.vols[vn]=true; if(isMobileCompletedBook(b))g.hasEnd=true; if(isMobileSignedBook(b,cat==='doujin'))g.hasSigned=true;});",
    "    document.getElementById('mpur-summary').textContent='🖼️ 套書書架：共 '+order.length+' 套（'+sortedBooks.length+' 冊・自動標示集數／缺集／完結）';",
    "    const slice=order.slice(0,_purLimit);",
    "    let html=\"<div class='\"+gridCls+\"'>\";",
    "    slice.forEach(function(gk){",
    "      const g=groups[gk]; const ovCov=(_seriesCovOv&&_seriesCovOv[g.name])||null; let chosenItem=g.items[0]; let chosenUrl=g.cover; if(ovCov){const bUid=String(ovCov.book_uid||''); const hitIt=bUid?g.items.find(function(it){return (it.record_id&&it.record_id===bUid)||(it.book_key&&it.book_key===bUid)||(it.title&&it.title===bUid);}):null; if(hitIt&&hitIt.cover_url){chosenItem=hitIt; chosenUrl=hitIt.cover_url;} else if(ovCov.cover_url){chosenUrl=ovCov.cover_url;}} const covKey=(chosenItem&&(chosenItem.record_id||chosenItem.isbn||chosenItem.book_key||chosenItem.title))||g.name;",
    "      const dG=formatMobileDoujinTitle(g.name,g.cat==='doujin');",
    "      const vNums=Object.keys(g.vols).map(function(n){return parseInt(n,10);}).sort(function(a,b){return a-b;});",
    "      const sSt=(_seriesStatuses&&_seriesStatuses[g.name])||'';",
    "      let vRange='', missCnt=0;",
    "      if(vNums.length){const mn=vNums[0],mx=vNums[vNums.length-1]; vRange=(mn===mx?('第'+mn+'集'):(mn+'–'+mx+'集')); if(g.cat!=='doujin'&&sSt!=='dropped'&&sSt!=='paused'&&mx>=2&&mx<=180){for(let vv=1;vv<mx;vv++){if(!g.vols[vv])missCnt++;}}}",
    "      const isDone=(sSt==='completed')||g.hasEnd;",
    "      const gapB=missCnt?\"<span class='bk-gap-pill'>⚠️ 缺\"+missCnt+\"集</span>\":'';",
    "      const doneB=isDone?\"<span class='bk-done-pill'>🏁 完結</span>\":'';",
    "      const signB=(dG.isSigned||g.hasSigned)?\"<span class='bk-signed-pill'>✍️ 簽名</span>\":'';",
    "      const brStack=(doneB||signB)?(\"<div class='bk-br-stack'>\"+doneB+signB+'</div>'):'';",
    "      const imgTag=(chosenUrl&&_covPref.enabled)?(\"<img referrerpolicy='no-referrer' data-cov-k='\"+esc(covKey)+\"' data-cov-u='\"+esc(chosenUrl)+\"' style='display:none' onload=\\\"this.parentElement.classList.add('has-cover')\\\" onerror=\\\"this.style.display='none';this.parentElement.classList.remove('has-cover')\\\"/>\"):'';",
    "      const mCls=(g.media==='實體+電子'?'is-dual':(g.media==='電子書'?'is-eb':'is-ph'));",
    "      const mTxt=(g.media==='實體+電子'?'📦+📱 雙版':(g.media==='電子書'?'📱 電子':'📦 實體'));",
    "      const subTxt=g.cat==='doujin'?('🎨 '+(g.cir||g.pub||'社團')):((vRange?(vRange+'｜'):'')+(g.pub||'未知社'));",
    "      html+=\"<div class='bk-tile series-tile \"+(g.sens?'is-sens':'')+\"' onclick=\\\"openSeriesDrawer('\"+encodeURIComponent(g.name)+\"')\\\"><div class='bk-cov'>\"+imgTag+\"<div class='bk-safe-tag'>🙈 模糊保護</div><span class='bk-media-pill \"+mCls+\"'>\"+mTxt+\"</span><span class='bk-cnt-pill'>共 \"+g.items.length+\" 冊</span>\"+gapB+brStack+\"<div class='bk-cov-fb'>\"+esc(dG.text.slice(0,22))+\"</div></div><div class='bk-info'><div class='bk-title'>\"+esc(dG.text)+\"</div><div class='bk-sub'>\"+esc(subTxt)+\"</div></div></div>\";",
    "    });",
    "    html+='</div>';",
    "    if(order.length>_purLimit)html+=\"<button type='button' class='btn btn-gray' style='width:100%;margin-top:8px;' onclick='_purLimit+=90;renderMobilePurchased()'>顯示更多套書（還有 \"+(order.length-_purLimit)+\" 套）</button>\";",
    "    document.getElementById('mpur-list').innerHTML=html;",
    "    hydrateShelfCovers(); return;",
    "  }",
    "  document.getElementById('mpur-summary').textContent='📖 單冊書架：符合 '+sortedBooks.length+' / 共 '+src.length+' 本（點書封可編輯 26 欄）';",
    "  const slice=sortedBooks.slice(0,_purLimit);",
    "  let html=\"<div class='\"+gridCls+\"'>\";",
    "  slice.forEach(function(x){",
    "    const t=getBookAttrs(x); const cat=classifyMobileCat(x,t); const sens=isMobileSensitive(x,cat); const covKey=x.record_id||x.isbn||x.book_key||x.title;",
    "    const dS=formatMobileDoujinTitle(x,cat==='doujin');",
    "    const doneBS=isMobileCompletedBook(x)?\"<span class='bk-done-pill'>🏁 完結</span>\":'';",
    "    const signBS=(dS.isSigned||isMobileSignedBook(x,cat==='doujin'))?\"<span class='bk-signed-pill'>✍️ 簽名</span>\":'';",
    "    const brS=(doneBS||signBS)?(\"<div class='bk-br-stack'>\"+doneBS+signBS+'</div>'):'';",
    "    const imgTag=(x.cover_url&&_covPref.enabled)?(\"<img referrerpolicy='no-referrer' data-cov-k='\"+esc(covKey)+\"' data-cov-u='\"+esc(x.cover_url)+\"' style='display:none' onload=\\\"this.parentElement.classList.add('has-cover')\\\" onerror=\\\"this.style.display='none';this.parentElement.classList.remove('has-cover')\\\"/>\"):'';",
    "    const enc=encodeURIComponent(JSON.stringify(x));",
    "    const pill=t.loan?'🤝':(t.star?('★'+t.star):(t.read==='已讀'?'✅':''));",
    "    const mCls=(t.isDual?'is-dual':(t.isEbook?'is-eb':'is-ph'));",
    "    const mTxt=(t.isDual?'📦+📱 雙版':(t.isEbook?'📱 電子':'📦 實體'));",
    "    html+=\"<div class='bk-tile \"+(t.loan?'lent ':'')+(sens?'is-sens':'')+\"' onclick=\\\"openEditBookModal('purchased','\"+enc+\"')\\\"><div class='bk-cov'>\"+imgTag+\"<div class='bk-safe-tag'>🙈 模糊保護</div><span class='bk-media-pill \"+mCls+\"'>\"+mTxt+\"</span>\"+(pill?\"<span class='bk-cnt-pill'>\"+pill+\"</span>\":\"\")+brS+\"<div class='bk-cov-fb'>\"+esc(dS.text.slice(0,22))+\"</div></div><div class='bk-info'><div class='bk-title'>\"+esc(dS.text)+\"</div><div class='bk-sub'>\"+esc(cat==='doujin'?('🎨 '+(t.circle||x.publisher||'')):(x.publisher||''))+(x.date?('｜'+x.date.slice(0,10)):'')+\"</div></div></div>\";",
    "  });",
    "  html+='</div>';",
    "  if(sortedBooks.length>_purLimit)html+=\"<button type='button' class='btn btn-gray' style='width:100%;margin-top:8px;' onclick='_purLimit+=90;renderMobilePurchased()'>顯示更多藏書（還有 \"+(sortedBooks.length-_purLimit)+\" 本）</button>\";",
    "  document.getElementById('mpur-list').innerHTML=html;",
    "  hydrateShelfCovers();",
    "}",
    "function openSeriesDrawer(encSn){",
    "  const sn=decodeURIComponent(encSn); _mDrawerCurSn=sn; const sk=sn.toLowerCase().replace(/[\\s\\u3000]+/g,'');",
    "  const rawList=(_purData||[]).filter(function(b){return seriesNameOf(b).toLowerCase().replace(/[\\s\\u3000]+/g,'')===sk;});",
    "  const dir=_mDrawerSortDir==='desc'?-1:1;",
    "  const list=rawList.slice().sort(function(a,b){const va=_parseMobVolSortKey(a), vb=_parseMobVolSortKey(b); const aInf=!isFinite(va), bInf=!isFinite(vb); if(aInf&&bInf)return String(a.title||'').localeCompare(String(b.title||''),'zh-Hant',{numeric:true}); if(aInf)return 1; if(bInf)return -1; if(va!==vb)return (va-vb)*dir; return String(a.title||'').localeCompare(String(b.title||''),'zh-Hant',{numeric:true});});",
    "  const sortLbl=_mDrawerSortDir==='desc'?'🔢 集數：降冪 (N→1)':'🔢 集數：升冪 (1→N)';",
    "  let h=\"<div style='display:flex;align-items:center;justify-content:space-between;gap:6px;margin-bottom:7px;flex-wrap:wrap;'><span style='font-size:.74rem;color:var(--m-muted);'>共收集 \"+list.length+\" 冊（點任一本編輯）：</span><button type='button' class='btn btn-sm btn-blue' onclick='toggleMobileDrawerSort()'>\"+sortLbl+\"</button></div>\";",
    "  list.forEach(function(x){",
    "    const t=getBookAttrs(x); const enc=encodeURIComponent(JSON.stringify(x));",
    "    const mLbl=t.isDual?'📦+📱 實體+電子':(t.isEbook?'📱 電子書':'📦 實體書');",
    "    const dDr=formatMobileDoujinTitle(x); const sTagDr=dDr.isSigned?\"<span class='bdg bdg-a'>✍️ 簽名</span> \":'';",
    "    const cTagDr=isMobileCompletedBook(x)?\"<span class='bdg bdg-a'>🏁 完結</span> \":'';",
    "    const lcDr=_findMobLinkedCircles(x); const lcTagDr=(!t.circle&&lcDr.length)?\"<span class='bdg bdg-p'>🎨 社團:\"+esc(lcDr[0])+\"</span> \":'';",
    "    const ilTxt=x.illustrator?('｜🎨'+esc(x.illustrator)):'';",
    "    h+=\"<div class='item' style='cursor:pointer;' onclick=\\\"openEditBookModal('purchased','\"+enc+\"')\\\"><strong>\"+cTagDr+sTagDr+lcTagDr+esc(dDr.text)+\"</strong><div class='meta'>\"+mLbl+(x.author?('｜✍️'+esc(x.author)):'')+ilTxt+(x.edition&&x.edition!=='普通版'?('｜'+esc(x.edition)):'')+(t.read?('｜'+esc(t.read)):'')+(t.star?('｜'+'★'.repeat(t.star)):'')+(t.loc?('｜🗄️'+esc(t.loc)):'')+(t.loan?('｜🤝借給'+esc(t.loan.who)):'')+(x.date?('｜'+esc(x.date)):'')+\"</div></div>\";",
    "  });",
    "  openMModal('📚 '+sn, h);",
    "}",
    "let _editingBookCtx=null;",
    "function openEditBookModal(sheetType, encBook){",
    "  const b=JSON.parse(decodeURIComponent(encBook)); const t=getBookAttrs(b);",
    "  _editingBookCtx={sheetType:sheetType, book:b};",
    "  const isPur=(sheetType==='purchased');",
    "  let h=''; const covKeyEd=b.record_id||b.isbn||b.book_key||b.title;",
    "  if(b.cover_url||_covPref.enabled)h+=\"<div id='ed-cov-wrap' style='text-align:center;margin-bottom:8px;display:\"+(b.cover_url?'block':'none')+\";'><img id='ed-cov-img' referrerpolicy='no-referrer' src='\"+esc(b.cover_url||'')+\"' style='height:110px;border-radius:8px;border:1px solid var(--m-bd2);' onerror=\\\"this.parentElement.style.display='none'\\\"/></div>\";",
    "  h+=\"<label class='flbl'>書名</label><input id='ed-title' value='\"+esc(b.title)+\"'/>\";",
    "  h+=\"<label class='flbl'>獨立系列名（X 欄・留空自動依書名推算）</label><input id='ed-series' value='\"+esc(b.series_name||seriesNameOf(b))+\"' placeholder='例：異世界旅記'/>\";",
    "  const edLinked=_findMobLinkedCircles(b);",
    "  if(edLinked.length){h+=\"<div style='margin:0 0 6px;padding:5px 8px;border-radius:8px;background:var(--m-inset);border:1px solid var(--m-bd2);font-size:.73rem;color:var(--m-link);'>🎨 關聯同人社團：<strong>\"+edLinked.map(esc).join('、')+\"</strong></div>\";}",
    "  h+=\"<div class='row'><div class='col'><label class='flbl'>✍️ 作者（文／原作）</label><input id='ed-author' value='\"+esc(b.author||'')+\"' placeholder='作者名'/></div><div class='col'><label class='flbl'>🎨 繪師（插畫／同人）</label><input id='ed-illustrator' value='\"+esc(b.illustrator||'')+\"' placeholder='繪師名（AA 欄）'/></div></div>\";",
    "  h+=\"<div style='margin:-3px 0 6px;display:flex;gap:5px;'><button type='button' class='btn btn-sm btn-gray' style='flex:1;padding:4px 6px;font-size:.72rem;' onclick=\\\"swapMobFields('ed-author','ed-illustrator')\\\">⇄ 一鍵互換作者／繪師</button></div>\";",
    "  h+=\"<div class='row'><div class='col'><label class='flbl'>載體類型</label><select id='ed-media'><option value='實體書' \"+(t.media==='實體書'?'selected':'')+\">📦 實體書</option><option value='電子書' \"+(t.media==='電子書'?'selected':'')+\">📱 電子書</option><option value='實體+電子' \"+(t.media==='實體+電子'?'selected':'')+\">📦+📱 實體+電子（雙版本）</option></select></div>\";",
    "  h+=\"<div class='col'><label class='flbl'>閱讀進度</label><select id='ed-read'><option value=''>未設定</option><option value='未看' \"+(t.read==='未看'?'selected':'')+\">未看</option><option value='閱讀中' \"+(t.read==='閱讀中'?'selected':'')+\">閱讀中</option><option value='已讀' \"+(t.read==='已讀'?'selected':'')+\">已讀</option></select></div></div>\";",
    "  h+=\"<div class='row'><div class='col'><label class='flbl'>個人評分 (1~5)</label><select id='ed-rating'><option value=''>未評分</option><option value='5' \"+(t.star===5?'selected':'')+\">★★★★★ (5)</option><option value='4' \"+(t.star===4?'selected':'')+\">★★★★ (4)</option><option value='3' \"+(t.star===3?'selected':'')+\">★★★ (3)</option><option value='2' \"+(t.star===2?'selected':'')+\">★★ (2)</option><option value='1' \"+(t.star===1?'selected':'')+\">★ (1)</option></select></div>\";",
    "  h+=\"<div class='col'><label class='flbl'>書櫃位置</label><input id='ed-loc' value='\"+esc(t.loc)+\"' placeholder='如 A櫃-2層'/></div></div>\";",
    "  h+=\"<div class='row'><div class='col'><label class='flbl'>書況</label><input id='ed-cond' value='\"+esc(t.cond)+\"' placeholder='全新/九成新/泛黃'/></div>\";",
    "  h+=\"<div class='col'><label class='flbl'>社團（同人用）</label><input id='ed-circle' value='\"+esc(t.circle)+\"' placeholder='社團名（選填）'/></div></div>\";",
    "  h+=\"<label class='flbl'>借閱狀態（格式：對象 | YYYY-MM-DD，清空即歸還）</label><div class='row'><input id='ed-loan' style='margin-bottom:0;' value='\"+esc(t.loan?(t.loan.who+(t.loan.date?(' | '+t.loan.date):'')):'')+\"' placeholder='例：朋友 | \"+_mTodayStr()+\"'/><button type='button' class='btn btn-sm btn-gray' onclick=\\\"document.getElementById('ed-loan').value=''\\\">已歸還</button></div>\";",
    "  const curCatTag=parseMobileNoteCat(b.note)||(_bookCatOv&&_bookCatOv[String(b.record_id||b.book_key||b.title||'')])||'';",
    "  const mobCustomCats=getMobileCustomCatList(); let extraCatOpts=''; let seenCur=(!curCatTag||curCatTag==='novel'||curCatTag==='manga'||curCatTag==='doujin'); mobCustomCats.forEach(function(c){if(c.name===curCatTag)seenCur=true; extraCatOpts+=\"<option value='\"+esc(c.name)+\"' \"+(curCatTag===c.name?'selected':'')+\">\"+esc(c.icon)+' '+esc(c.name)+'</option>';}); if(!seenCur&&curCatTag){extraCatOpts+=\"<option value='\"+esc(curCatTag)+\"' selected>🏷️ \"+esc(curCatTag)+'</option>';}",
    "  h+=\"<label class='flbl'>🏷️ 書籍分類（與電腦端全入口同步）</label><select id='ed-cat'><option value='auto' \"+(!curCatTag?'selected':'')+\">🤖 自動判定</option><option value='novel' \"+(curCatTag==='novel'?'selected':'')+\">📖 輕小說</option><option value='manga' \"+(curCatTag==='manga'?'selected':'')+\">💬 漫畫</option><option value='doujin' \"+(curCatTag==='doujin'?'selected':'')+\">🎨 同人本</option>\"+extraCatOpts+\"</select>\";",
    "  h+=\"<label class='chk-lbl' style='color:var(--m-txt);font-weight:800;'><input type='checkbox' id='ed-signed' \"+(String(b.signed_book||'').trim()==='是'?'checked':'')+\"/> ✍️ 標記為簽名書收藏（寫入專用 Y 欄・全分類書架顯示鎏金徽章）</label>\";",
    "  h+=\"<label class='chk-lbl' style='color:var(--m-txt);font-weight:800;'><input type='checkbox' id='ed-completed' \"+(isMobileCompletedBook(b)?'checked':'')+\"/> 🏁 標記為完結卷／單行本（寫入專用 Z 欄・書名整理後仍保留完結狀態）</label>\";",
    "  h+=\"<label class='flbl' style='margin-top:6px;'>個人純備註</label><input id='ed-note' value='\"+esc(String(b.note||'').replace(/\\[分類:[^\\[\\]\\r\\n]+\\]/g,'').trim())+\"' placeholder='純個人筆記'/>\";",
    "  h+=\"<details style='margin:6px 0;padding:7px 9px;border-radius:9px;border:1px solid var(--m-bd);background:var(--m-inset);'><summary style='cursor:pointer;font-size:.74rem;font-weight:700;color:var(--m-link);'>➕ 展開更多書目欄位（集數／版本／出版社／價格／ISBN）</summary><div style='margin-top:7px;'>\";",
    "  h+=\"<div class='row'><div class='col'><label class='flbl'>集數</label><input id='ed-vol' value='\"+esc(b.volume||'')+\"'/></div><div class='col'><label class='flbl'>版本</label><input id='ed-ed' value='\"+esc(b.edition||'普通版')+\"'/></div></div>\";",
    "  h+=\"<div class='row'><div class='col'><label class='flbl'>出版社</label><input id='ed-pub' value='\"+esc(b.publisher||'')+\"'/></div><div class='col'><label class='flbl'>出版日</label><input id='ed-pdate' value='\"+esc(b.publish_date||'')+\"' placeholder='YYYY-MM-DD'/></div></div>\";",
    "  h+=\"<div class='row'><div class='col'><label class='flbl'>ISBN</label><input id='ed-isbn' value='\"+esc(b.isbn||'')+\"'/></div><div class='col'><label class='flbl'>定價</label><input id='ed-lp' type='number' value='\"+esc(b.list_price||'')+\"'/></div></div>\";",
    "  h+=\"<div class='row'><div class='col'><label class='flbl'>優惠價</label><input id='ed-sp' type='number' value='\"+esc(b.sale_price||'')+\"'/></div><div class='col'></div></div>\";",
    "  h+='</div></details>';",
    "  h+=\"<div class='stack'>\";",
    "  h+=\"<button type='button' class='btn btn-green' onclick='saveEditBookModal()'>💾 儲存變更至雲端 27 欄</button>\";",
    "  if(!isPur){const toSt=(sheetType==='ebook'?'physical':'ebook'); h+=\"<button type='button' class='btn btn-purple' onclick=\\\"moveWlFromModal('\"+sheetType+\"','\"+toSt+\"')\\\">⇄ 搬移至\"+(toSt==='ebook'?'電子書待購':'實體待購')+\"</button>\";}",
    "  if(isPur&&b.sheet!=='已購買'){h+=\"<button type='button' class='btn btn-amber' onclick='revertPurFromModal()'>↩️ 誤購退回待購買清單</button>\";}",
    "  if(b.sheet!=='已購買'){h+=\"<button type='button' class='btn btn-red' onclick='deleteBookFromModal()'>🗑️ 刪除此書（含雲端回滾備份）</button>\";}",
    "  h+='</div>';",
    "  openMModal('✏️ 編輯藏書（27 欄）', h);",
    "  if(covKeyEd){idbGetCov(covKeyEd).then(function(hit){if(hit){const im=document.getElementById('ed-cov-img'); const wp=document.getElementById('ed-cov-wrap'); if(im&&wp){im.src=hit; wp.style.display='block';}}});}",
    "}",
    "function _findLiveMobileRow(sheetType, origB){const arr=(sheetType==='purchased')?_purData:((sheetType==='ebook')?_wlData.ebook:_wlData.physical); if(!Array.isArray(arr))return null; const rid=String(origB.record_id||'').trim(); if(rid){const hit=arr.find(function(x){return String(x.record_id||'').trim()===rid;}); if(hit)return hit;} const bk=String(origB.book_key||'').trim(), ot=String(origB.title||'').trim(), oi=String(origB.isbn||'').trim(); return arr.find(function(x){return (bk&&String(x.book_key||'').trim()===bk&&String(x.title||'').trim()===ot)||(oi&&String(x.isbn||'').trim()===oi&&String(x.title||'').trim()===ot)||(ot&&String(x.title||'').trim()===ot);})||null;}",
    "function saveEditBookModal(){",
    "  if(!_editingBookCtx)return; const ctx=_editingBookCtx; const b=ctx.book;",
    "  const edCat=(document.getElementById('ed-cat')&&document.getElementById('ed-cat').value)||'auto';",
    "  const finalNote=applyMobileNoteCat((document.getElementById('ed-note').value||'').trim(), edCat==='auto'?'':edCat);",
    "  const edSigned=(document.getElementById('ed-signed')&&document.getElementById('ed-signed').checked)?'是':'';",
    "  const edCompleted=(document.getElementById('ed-completed')&&document.getElementById('ed-completed').checked)?'是':'';",
    "  const upd={title:(document.getElementById('ed-title').value||'').trim()||b.title, series_name:(document.getElementById('ed-series').value||'').trim(), signed_book:edSigned, completed_book:edCompleted, media_type:document.getElementById('ed-media').value, read_status:document.getElementById('ed-read').value, rating:document.getElementById('ed-rating').value, location:(document.getElementById('ed-loc').value||'').trim(), condition:(document.getElementById('ed-cond').value||'').trim(), circle:(document.getElementById('ed-circle').value||'').trim(), loan_status:(document.getElementById('ed-loan').value||'').trim(), note:finalNote, volume_label:(document.getElementById('ed-vol').value||'').trim(), edition:(document.getElementById('ed-ed').value||'').trim()||'普通版', author:(document.getElementById('ed-author').value||'').trim(), illustrator:(document.getElementById('ed-illustrator')&&document.getElementById('ed-illustrator').value||'').trim(), publisher:(document.getElementById('ed-pub').value||'').trim(), publish_date:(document.getElementById('ed-pdate').value||'').trim(), isbn:(document.getElementById('ed-isbn').value||'').trim(), list_price:(document.getElementById('ed-lp').value||'').trim(), sale_price:(document.getElementById('ed-sp').value||'').trim()};",
    "  google.script.run.withSuccessHandler(function(r){",
    "    if(r&&r.ok){const patch=Object.assign({},upd,{volume:upd.volume_label,list_price:Number(upd.list_price||0),sale_price:Number(upd.sale_price||0),rating:Number(upd.rating||0)}); const live=_findLiveMobileRow(ctx.sheetType,b); if(live)Object.assign(live,patch); Object.assign(b,patch); persistMemSnap(r.revision); closeMModal(); if(_mTab==='pur')renderMobilePurchased(); if(_mTab==='wl')renderMobileWishlists(); if(_mTab==='cal')renderMobileCalTab(); if(_mTab==='stats')renderMobileStats(); alert('✅ 已儲存至試算表並即時更新畫面！');}",
    "    else alert('❌ 儲存失敗：'+(r&&r.error));",
    "  }).withFailureHandler(function(e){alert('❌ 儲存失敗：'+e);}).mobileUpdateBook(ctx.sheetType,{record_id:b.record_id||'',book_key:b.book_key||'',title:b.title,isbn:b.isbn||''},upd);",
    "}",
    "function deleteBookFromModal(){",
    "  if(!_editingBookCtx)return; const ctx=_editingBookCtx; const b=ctx.book;",
    "  if(!confirm('⚠️ 確定要從試算表刪除此筆書籍嗎？（刪除前將自動留存雲端回滾備份）\\n\\n《'+b.title+'》'))return;",
    "  google.script.run.withSuccessHandler(function(r){",
    "    if(r&&r.ok){closeMModal(); syncOfflineCache(false); alert('🗑️ 已安全刪除《'+b.title+'》');}",
    "    else alert('❌ 刪除失敗：'+(r&&r.error));",
    "  }).withFailureHandler(function(e){alert('❌ 刪除失敗：'+e);}).mobileDeleteBook(ctx.sheetType,{record_id:b.record_id||'',book_key:b.book_key||'',title:b.title,isbn:b.isbn||''});",
    "}",
    "function moveWlFromModal(fromSt,toSt){",
    "  if(!_editingBookCtx)return; const b=_editingBookCtx.book;",
    "  google.script.run.withSuccessHandler(function(r){if(r&&r.ok){closeMModal(); syncOfflineCache(false); alert('✅ 已搬移至「'+r.destination+'」');}else alert('❌ 搬移失敗：'+(r&&r.error));}).withFailureHandler(function(e){alert('❌ 失敗：'+e);}).mobileMoveWishlist(fromSt,toSt,{record_id:b.record_id||'',book_key:b.book_key||'',title:b.title,isbn:b.isbn||''});",
    "}",
    "function revertPurFromModal(){",
    "  if(!_editingBookCtx)return; const b=_editingBookCtx.book;",
    "  if(!confirm('確定將《'+b.title+'》退回待購買清單嗎？'))return;",
    "  google.script.run.withSuccessHandler(function(r){if(r&&r.ok){closeMModal(); syncOfflineCache(false); alert('✅ 已退回「'+r.destination+'」');}else alert('❌ 退回失敗：'+(r&&r.error));}).withFailureHandler(function(e){alert('❌ 失敗：'+e);}).mobileRevertPurchased({record_id:b.record_id||'',book_key:b.book_key||'',title:b.title,isbn:b.isbn||''},'auto');",
    "}",
    "function setMobileWlKind(k){",
    "  _wlKind=k;",
    "  document.getElementById('mwl-phys').className='btn btn-sm '+(k==='physical'?'btn-blue':'btn-gray');",
    "  document.getElementById('mwl-ebook').className='btn btn-sm '+(k==='ebook'?'btn-teal':'btn-gray');",
    "  document.getElementById('mwl-newbooks').className='btn btn-sm '+(k==='newbooks'?'btn-purple':'btn-gray');",
    "  document.getElementById('mwl-rel-wrap').style.display=(k==='newbooks')?'none':'flex';",
    "  renderMobileWishlists();",
    "}",
    "function toggleBasketItem(uid,encItem){if(_basket[uid])delete _basket[uid]; else _basket[uid]=JSON.parse(decodeURIComponent(encItem)); renderMobileWishlists();}",
    "function updateBasketBar(){const keys=Object.keys(_basket); const bar=document.getElementById('basketBar'); if(_mTab!=='wl'||_wlKind==='newbooks'||!keys.length){bar.style.display='none';return;} let sumNtd=0,sumJpy=0; keys.forEach(function(k){const it=_basket[k]; const v=Number(it.sale_price||0); if(isMobileJpyBook(it))sumJpy+=v; else sumNtd+=v;}); document.getElementById('basketCnt').textContent='🛍️ 購物籃已拿 '+keys.length+' 本'; document.getElementById('basketSum').textContent='預估總額 '+fmtDualCurrencyMob(sumNtd,sumJpy); bar.style.display='flex';}",
    "function addSyncedNewbookToWl(encB){",
    "  const b=JSON.parse(decodeURIComponent(encB));",
    "  google.script.run.withSuccessHandler(function(r){if(r&&r.ok){alert('✅ 已加入「'+r.destination+'」：'+r.title); syncOfflineCache(false);}else alert('❌ 加入失敗：'+(r&&r.error));}).withFailureHandler(function(e){alert('❌ 失敗：'+e);}).mobileQuickAddBook(b,'wishlist_auto');",
    "}",
    "function renderMobileWishlists(){",
    "  const kw=(document.getElementById('mwl-q').value||'').trim();",
    "  const pLen=_wlData.physical.length, eLen=_wlData.ebook.length, nList=(_nbSnap&&_nbSnap.newbooks)||[];",
    "  document.getElementById('mwl-phys').textContent='📦 實體 ('+pLen+')';",
    "  document.getElementById('mwl-ebook').textContent='📱 電子 ('+eLen+')';",
    "  document.getElementById('mwl-newbooks').textContent='🆕 新書 ('+nList.length+')';",
    "  if(_wlKind==='newbooks'){",
    "    const hit=nList.filter(function(x){return localFuzzyHit(kw,[x.title,x.publisher,x.author,x.illustrator,x.isbn].join(' '),x.isbn);});",
    "    document.getElementById('mwl-summary').textContent='🆕 電腦端已同步新書：共 '+hit.length+' 本（更新於 '+((_nbSnap&&_nbSnap.updated_at)||'尚未同步')+'）';",
    "    if(!hit.length){document.getElementById('mwl-list').innerHTML=\"<div class='card' style='color:#94a3b8;text-align:center;'>尚無同步新書（電腦端刷新新書後會自動同步特別關注／追蹤／當月新書到此處）</div>\"; updateBasketBar(); return;}",
    "    document.getElementById('mwl-list').innerHTML=hit.map(function(x){",
    "      const enc=encodeURIComponent(JSON.stringify(x));",
    "      const tag=x.is_vip?\"<span class='bdg bdg-a'>👑 特別關注</span>\":(x.is_tracked?\"<span class='bdg bdg-p'>⭐ 追蹤系列</span>\":\"\");",
    "      return \"<div class='card' style='padding:9px;margin-bottom:7px;'><strong style='font-size:.86rem;'>\"+esc(x.title)+\"</strong><div>\"+tag+\"<span class='bdg bdg-s'>\"+esc(x.publisher||'社空')+\"</span>\"+(x.publish_date?\"<span class='bdg bdg-b'>\"+esc(x.publish_date)+\"</span>\":\"\")+(x.sale_price?\"<span class='bdg bdg-g'>$\"+x.sale_price+\"</span>\":\"\")+\"</div><div class='row' style='margin-top:6px;'><button type='button' class='btn btn-sm btn-blue' style='flex:1' onclick=\\\"addSyncedNewbookToWl('\"+enc+\"')\\\">➕ 加入待購</button><button type='button' class='btn btn-sm btn-purple' style='flex:1' onclick=\\\"openSingleCalModal('\"+enc+\"')\\\">📅 加入行事曆</button></div></div>\";",
    "    }).join('');",
    "    updateBasketBar(); return;",
    "  }",
    "  const src=(_wlKind==='ebook')?_wlData.ebook:_wlData.physical;",
    "  const kwList=src.filter(function(x){if(_wlSpecialOnly&&!isMobileSpecialBook(x))return false; return localFuzzyHit(kw,[x.title,x.publisher,x.author,x.isbn].join(' '),x.isbn);});",
    "  const todayStr=_mTodayStr();",
    "  const sortWlByDate=function(arr){const d=_wlSortDir==='asc'?1:-1; return arr.slice().sort(function(a,b){const da=String(a.publish_date||'').trim().slice(0,10); const db=String(b.publish_date||'').trim().slice(0,10); const va=/^\\d{4}-\\d{2}-\\d{2}$/.test(da); const vb=/^\\d{4}-\\d{2}-\\d{2}$/.test(db); if(va&&vb&&da!==db)return da.localeCompare(db)*d; if(va&&!vb)return -1; if(!va&&vb)return 1; return String(a.title||'').localeCompare(String(b.title||''),'zh-Hant',{numeric:true});});};",
    "  const relList=sortWlByDate(kwList.filter(function(x){return !_mIsUnreleased(x.publish_date);}));",
    "  const unrelList=sortWlByDate(kwList.filter(function(x){return _mIsUnreleased(x.publish_date);}));",
    "  document.getElementById('mrel-released').textContent='✅ 已發售('+relList.length+')';",
    "  document.getElementById('mrel-released').className='mrel-btn'+(_wlRelMode==='released'?' on-rel':'');",
    "  document.getElementById('mrel-unreleased').textContent='⏳ 未發售('+unrelList.length+')';",
    "  document.getElementById('mrel-unreleased').className='mrel-btn'+(_wlRelMode==='unreleased'?' on-unrel':'');",
    "  document.getElementById('mrel-all').textContent='📋 全部('+kwList.length+')';",
    "  document.getElementById('mrel-all').className='mrel-btn'+(_wlRelMode==='all'?' on-all':'');",
    "  const spBtn=document.getElementById('mrel-special'); if(spBtn){spBtn.className='mrel-btn'+(_wlSpecialOnly?' on-sp':''); spBtn.textContent=_wlSpecialOnly?'🎁 特裝:開':'🎁 特裝';}",
    "  const wlSortBtn=document.getElementById('mrel-sort'); if(wlSortBtn){wlSortBtn.className='mrel-btn '+(_wlSortDir==='asc'?'on-unrel':'on-all'); wlSortBtn.textContent=(_wlSortDir==='asc'?'📅 舊→新':'📅 新→舊');}",
    "  let relNtd=0,relJpy=0,unrelNtd=0,unrelJpy=0; relList.forEach(function(x){const v=Number(x.sale_price||0); if(isMobileJpyBook(x))relJpy+=v; else relNtd+=v;}); unrelList.forEach(function(x){const v=Number(x.sale_price||0); if(isMobileJpyBook(x))unrelJpy+=v; else unrelNtd+=v;});",
    "  document.getElementById('mwl-summary').textContent='✅ 已發售 '+fmtDualCurrencyMob(relNtd,relJpy)+'（'+relList.length+'本）｜ ⏳ 未發售 '+fmtDualCurrencyMob(unrelNtd,unrelJpy)+'（'+unrelList.length+'本）';",
    "  function cardHtml(x){",
    "    const uid=x.sheet+'::'+(x.record_id||x.book_key); const on=!!_basket[uid];",
    "    const isUnrel=_mIsUnreleased(x.publish_date); const isToday=(String(x.publish_date||'').slice(0,10)===todayStr);",
    "    const tag=isUnrel?\" <span class='bdg bdg-p'>⏳ \"+esc(String(x.publish_date).slice(5))+\"</span>\":(isToday?\" <span class='bdg bdg-a'>🔥 今日發售</span>\":\"\");",
    "    const enc=encodeURIComponent(JSON.stringify(x));",
    "    const mTag=(_wlKind==='ebook'?\"<span class='bdg bdg-eb'>📱 電子書</span>\":\"<span class='bdg bdg-ph'>📦 實體書</span>\");",
    "    const dW=formatMobileDoujinTitle(x); const signW=dW.isSigned?\"<span class='bdg bdg-a'>✍️ 簽名</span>\":'';",
    "    return \"<div class='wl-card \"+(isUnrel?'unrel ':'')+(on?'picked':'')+\"' onclick=\\\"toggleBasketItem('\"+esc(uid).replace(/'/g,\"\\\\'\")+\"','\"+enc+\"')\\\"><input type='checkbox' \"+(on?'checked':'')+\" onclick='event.stopPropagation();toggleBasketItem(\\\"\"+esc(uid).replace(/'/g,\"\\\\'\")+\"\\\",\\\"\"+enc+\"\\\")'/><div style='flex:1;min-width:0;'><strong style='font-size:.85rem;display:block;'>\"+mTag+signW+esc(dW.text)+tag+\"</strong><div style='font-size:.73rem;color:var(--m-txt2);margin-top:2px;'>\"+esc(x.publisher||'社空')+'｜'+esc(x.edition||'普通版')+(x.sale_price?('｜'+fmtMobilePrice(x,x.sale_price)):'')+(x.publish_date?('｜'+x.publish_date):'')+\"</div></div><button type='button' class='btn btn-sm btn-gray' style='padding:4px 7px;' onclick=\\\"event.stopPropagation();openEditBookModal('\"+_wlKind+\"','\"+enc+\"')\\\">✏️</button></div>\";",
    "  }",
    "  let html='';",
    "  if(_wlRelMode==='released')html=relList.length?relList.map(cardHtml).join(''):\"<div class='card' style='color:#94a3b8;text-align:center;'>目前無已發售待購書</div>\";",
    "  else if(_wlRelMode==='unreleased')html=unrelList.length?unrelList.map(cardHtml).join(''):\"<div class='card' style='color:#94a3b8;text-align:center;'>目前無尚未發售待購書</div>\";",
    "  else{if(!kwList.length)html=\"<div class='card' style='color:#94a3b8;text-align:center;'>目前無符合的待購書籍</div>\"; else{if(relList.length)html+=\"<div class='wl-sec-hdr'>✅ 已發售（\"+relList.length+\" 本）</div>\"+relList.map(cardHtml).join(''); if(unrelList.length)html+=\"<div class='wl-sec-hdr unrel'>⏳ 未發售（\"+unrelList.length+\" 本）</div>\"+unrelList.map(cardHtml).join('');}}",
    "  document.getElementById('mwl-list').innerHTML=html;",
    "  updateBasketBar();",
    "}",
    "function commitMobileBasket(){",
    "  const items=Object.keys(_basket).map(function(k){return _basket[k];}); if(!items.length)return;",
    "  const unrelPicked=items.filter(function(x){return _mIsUnreleased(x.publish_date);});",
    "  if(unrelPicked.length){if(!confirm('⚠️ 注意：購物籃內有 '+unrelPicked.length+' 本尚未到發售日，確定已入手要轉入已購買嗎？'))return;}",
    "  let sumNtd=0, sumJpy=0; items.forEach(function(x){const v=Number(x.sale_price||0); if(isMobileJpyBook(x))sumJpy+=v; else sumNtd+=v;});",
    "  if(!confirm('確定將購物籃中 '+items.length+' 本書（預估 '+fmtDualCurrencyMob(sumNtd,sumJpy)+'）一次轉入「已購買清單(新)」嗎？'))return;",
    "  google.script.run.withSuccessHandler(function(r){if(r&&r.ok){alert('✅ 已批次轉入 '+r.transferred+' 本！'); _basket={}; syncOfflineCache(false);}else alert('❌ 轉移失敗：'+(r&&r.error));}).withFailureHandler(function(e){alert('❌ 轉移失敗：'+e);}).mobileBatchTransferPurchased(items);",
    "}",
    "function collectCalendarBooks(){",
    "  const seen={}; const out=[];",
    "  const add_=function(b,srcTag){const dt=String(b.publish_date||'').trim().slice(0,10); if(!/^\\d{4}-\\d{2}-\\d{2}$/.test(dt))return; const k=(b.title||'')+'::'+dt; if(seen[k])return; seen[k]=true; out.push({uid:k,title:b.title,publish_date:dt,publisher:b.publisher||'',edition:b.edition||'普通版',sale_price:b.sale_price||b.list_price||0,url:b.url||'',is_vip:!!b.is_vip,is_tracked:!!b.is_tracked,src:srcTag});};",
    "  (_wlData.physical||[]).forEach(function(b){add_(b,'wishlist');});",
    "  (_wlData.ebook||[]).forEach(function(b){add_(b,'wishlist');});",
    "  ((_nbSnap&&_nbSnap.newbooks)||[]).forEach(function(b){add_(b,b.is_vip?'vip':'newbook');});",
    "  out.sort(function(a,b){return a.publish_date.localeCompare(b.publish_date);});",
    "  return out;",
    "}",
    "function buildGoogleCalUrl(b){",
    "  const ymd=String(b.publish_date||'').replace(/-/g,''); if(ymd.length!==8)return '#';",
    "  const d1=new Date(b.publish_date+'T00:00:00Z'); const d2=new Date(d1.getTime()+86400000);",
    "  const ymd2=d2.toISOString().slice(0,10).replace(/-/g,'');",
    "  const text='📚 '+b.title+(b.publisher?(' ['+b.publisher+']'):'');",
    "  const det=[b.publisher?('出版社：'+b.publisher):'',b.edition?('版本：'+b.edition):'',b.sale_price?('價格：NT$'+b.sale_price):'',b.url?('連結：'+b.url):''].filter(Boolean).join('\\n');",
    "  return 'https://calendar.google.com/calendar/render?action=TEMPLATE&text='+encodeURIComponent(text)+'&dates='+ymd+'/'+ymd2+'&details='+encodeURIComponent(det);",
    "}",
    "function buildGasIcsUrl(b){",
    "  if(!WEBAPP_URL)return '';",
    "  return WEBAPP_URL+'?action=ics&title='+encodeURIComponent(b.title||'')+'&date='+encodeURIComponent(b.publish_date||'')+'&publisher='+encodeURIComponent(b.publisher||'')+'&edition='+encodeURIComponent(b.edition||'')+'&price='+encodeURIComponent(b.sale_price||'')+'&url='+encodeURIComponent(b.url||'');",
    "}",
    "function openSingleCalModal(encB){",
    "  const b=JSON.parse(decodeURIComponent(encB));",
    "  const gcal=buildGoogleCalUrl(b); const ics=buildGasIcsUrl(b);",
    "  const iosBtn=ics?\"<a class='btn btn-blue' style='display:block;text-decoration:none;' href='\"+esc(ics)+\"' target='_blank' rel='noopener'>🍎 加入 iPhone / Apple 行事曆 (.ics・含前一天提醒)</a>\":\"\";",
    "  const andBtn=\"<a class='btn btn-green' style='display:block;text-decoration:none;' href='\"+esc(gcal)+\"' target='_blank' rel='noopener'>📆 加入 Google 行事曆（Android / 跨平台）↗</a>\";",
    "  const body=\"<div class='item'><strong>\"+esc(b.title)+\"</strong><div class='meta'>發售日：<strong>\"+esc(b.publish_date||'未定')+\"</strong>｜\"+esc(b.publisher||'社空')+(b.sale_price?('｜$'+b.sale_price):'')+\"</div></div><div style='font-size:.74rem;color:#94a3b8;margin:7px 0;'>已自動偵測裝置（\"+(IS_IOS?'iOS / Apple':'Android / 一般裝置')+\"），點一下直接匯入單本發售日：</div><div class='stack'>\"+(IS_IOS?(iosBtn+andBtn):(andBtn+iosBtn))+'</div>';",
    "  openMModal('📅 加入單本新書至行事曆', body);",
    "}",
    "function toggleCalCheck(uid){if(_calChecked[uid])delete _calChecked[uid]; else _calChecked[uid]=true; const c=document.getElementById('calChkCnt'); if(c)c.textContent=Object.keys(_calChecked).length;}",
    "function exportMobileIcsScope(scope){",
    "  const today=_mTodayStr(); const all=collectCalendarBooks().filter(function(b){return b.publish_date>=today;});",
    "  let picked=[];",
    "  if(scope==='vip')picked=all.filter(function(b){return b.is_vip;});",
    "  else if(scope==='wishlist')picked=all.filter(function(b){return b.src==='wishlist';});",
    "  else picked=all.filter(function(b){return !!_calChecked[b.uid];});",
    "  if(!picked.length){alert('此範圍內沒有符合的未來發售新書（若選自訂勾選，請先勾選下方想匯出的書）'); return;}",
    "  const slim=picked.slice(0,30).map(function(b){return {title:b.title,date:b.publish_date,publisher:b.publisher,edition:b.edition,sale_price:b.sale_price};});",
    "  if(WEBAPP_URL){",
    "    const jsonStr=JSON.stringify(slim);",
    "    const b64=btoa(unescape(encodeURIComponent(jsonStr))).replace(/\\+/g,'-').replace(/\\//g,'_').replace(/=+$/,'');",
    "    window.open(WEBAPP_URL+'?action=ics_batch&b64='+encodeURIComponent(b64), '_blank');",
    "  }else{alert('尚未取得 GAS WebApp 網址，請點單本加入 Google 行事曆');}",
    "}",
    "function detectLocalGaps(){",
    "  const bySer={};",
    "  const feed=function(b,owned){const cat=classifyMobileCat(b,getBookAttrs(b)); if(cat==='doujin')return; const sn=seriesNameOf(b); const v=_extractIntVolMob(b); if(v===null||v<=0||v>200)return; if(!bySer[sn])bySer[sn]={name:sn,pub:b.publisher||'',author:b.author||'',owned:{},wl:{},maxV:0}; if(owned)bySer[sn].owned[v]=true; else bySer[sn].wl[v]=true; if(v>bySer[sn].maxV)bySer[sn].maxV=v;};",
    "  (_purData||[]).forEach(function(b){feed(b,true);});",
    "  (_wlData.physical||[]).concat(_wlData.ebook||[]).forEach(function(b){feed(b,false);});",
    "  const gaps=[];",
    "  Object.keys(bySer).forEach(function(sn){",
    "    const st=(_seriesStatuses&&_seriesStatuses[sn])||''; if(st==='dropped'||st==='paused')return;",
    "    const s=bySer[sn]; const ownedCnt=Object.keys(s.owned).length; if(ownedCnt<2||s.maxV<3)return;",
    "    const missing=[]; for(let v=1;v<s.maxV;v++){if(!s.owned[v]&&!s.wl[v])missing.push(v);}",
    "    if(missing.length&&missing.length<=25)gaps.push({name:sn,pub:s.pub,author:s.author,maxV:s.maxV,ownedCnt:ownedCnt,missing:missing});",
    "  });",
    "  gaps.sort(function(a,b){return a.missing.length-b.missing.length;});",
    "  return gaps;",
    "}",
    "function quickAddGap(sn,vol,pub,author,mode){",
    "  const title=sn+' ('+vol+')';",
    "  google.script.run.withSuccessHandler(function(r){if(r&&r.ok){alert('✅ 已登記《'+r.title+'》至「'+r.destination+'」'); syncOfflineCache(false);}else alert('❌ 失敗：'+(r&&r.error));}).withFailureHandler(function(e){alert('❌ 失敗：'+e);}).mobileQuickAddBook({title:title,volume:String(vol),publisher:pub,author:author,edition:'普通版',store:'手機斷集補登'},mode);",
    "}",
    "function renderMobileCalTab(){",
    "  document.getElementById('mcal-sub-cal').className='btn btn-sm '+(_calSub==='cal'?'btn-blue':'btn-gray');",
    "  document.getElementById('mcal-sub-gap').className='btn btn-sm '+(_calSub==='gap'?'btn-purple':'btn-gray');",
    "  document.getElementById('mcal-export-bar').style.display=(_calSub==='cal')?'block':'none';",
    "  if(_calSub==='gap'){",
    "    const gaps=detectLocalGaps();",
    "    if(!gaps.length){document.getElementById('mcal-list').innerHTML=\"<div class='card' style='text-align:center;color:#86efac;'>🎉 太棒了！目前藏書與待購書單無任何缺集斷號！</div>\"; return;}",
    "    document.getElementById('mcal-list').innerHTML=gaps.map(function(g){",
    "      const chips=g.missing.slice(0,12).map(function(v){",
    "        const snE=esc(g.name).replace(/'/g,\"\\\\'\"), pE=esc(g.pub).replace(/'/g,\"\\\\'\"), aE=esc(g.author).replace(/'/g,\"\\\\'\");",
    "        return \"<div style='display:flex;align-items:center;justify-content:space-between;gap:5px;padding:4px 0;border-top:1px solid #334155;font-size:.76rem;'><span>缺第 <strong>\"+v+\"</strong> 集</span><div style='display:flex;gap:4px;'><button type='button' class='btn btn-sm btn-blue' onclick=\\\"quickAddGap('\"+snE+\"',\"+v+\",'\"+pE+\"','\"+aE+\"','wishlist_auto')\\\">+待購</button><button type='button' class='btn btn-sm btn-green' onclick=\\\"quickAddGap('\"+snE+\"',\"+v+\",'\"+pE+\"','\"+aE+\"','purchased_physical')\\\">+已買</button></div></div>\";",
    "      }).join('');",
    "      return \"<div class='card' style='padding:10px;'><strong style='font-size:.88rem;color:#fde68a;'>\"+esc(g.name)+\"</strong><div style='font-size:.72rem;color:#94a3b8;margin:2px 0 6px;'>\"+esc(g.pub||'社空')+'｜已購 '+g.ownedCnt+' 冊・最高第 '+g.maxV+' 集・缺 '+g.missing.length+' 集</div>'+chips+'</div>';",
    "    }).join('');",
    "    return;",
    "  }",
    "  const today=_mTodayStr(); const books=collectCalendarBooks().filter(function(b){return b.publish_date>=today;});",
    "  if(!books.length){document.getElementById('mcal-list').innerHTML=\"<div class='card' style='text-align:center;color:#94a3b8;'>目前待購與同步新書中沒有未來發售日的書目</div>\"; return;}",
    "  const dToday=new Date(today+'T00:00:00');",
    "  let html=''; let curYm='';",
    "  books.forEach(function(b){",
    "    const ym=b.publish_date.slice(0,7); if(ym!==curYm){curYm=ym; html+=\"<div class='wl-sec-hdr'>📆 \"+ym+\" 發售預告</div>\";}",
    "    const dB=new Date(b.publish_date+'T00:00:00'); const diff=Math.round((dB-dToday)/86400000);",
    "    const dTag=diff===0?\"<span class='bdg bdg-r'>🔥 今天發售</span>\":(diff===1?\"<span class='bdg bdg-a'>⏰ 明天發售</span>\":(diff<=14?\"<span class='bdg bdg-p'>倒數 \"+diff+\" 天</span>\":\"<span class='bdg bdg-s'>\"+b.publish_date.slice(5)+\"</span>\"));",
    "    const chk=!!_calChecked[b.uid]; const enc=encodeURIComponent(JSON.stringify(b));",
    "    html+=\"<div class='wl-card' onclick=\\\"openSingleCalModal('\"+enc+\"')\\\"><input type='checkbox' \"+(chk?'checked':'')+\" onclick=\\\"event.stopPropagation();toggleCalCheck('\"+esc(b.uid).replace(/'/g,\"\\\\'\")+\"')\\\"/><div style='flex:1;min-width:0;'><strong style='font-size:.84rem;display:block;'>\"+esc(b.title)+\"</strong><div style='margin-top:2px;'>\"+dTag+(b.is_vip?\"<span class='bdg bdg-a'>👑 VIP</span>\":\"\")+(b.src==='wishlist'?\"<span class='bdg bdg-g'>🛒 待購</span>\":\"\")+\"<span style='font-size:.72rem;color:#94a3b8;'> \"+esc(b.publisher||'')+\"</span></div></div><span style='font-size:.76rem;color:#60a5fa;white-space:nowrap;'>📅 加入</span></div>\";",
    "  });",
    "  document.getElementById('mcal-list').innerHTML=html;",
    "}",
    "async function renderMobileStats(){",
    "  const pur=_purData||[]; const attrs=pur.map(getBookAttrs);",
    "  const physOnlyCnt=attrs.filter(function(t){return t.media==='實體書';}).length;",
    "  const ebOnlyCnt=attrs.filter(function(t){return t.media==='電子書';}).length;",
    "  const dualCnt=attrs.filter(function(t){return t.isDual;}).length;",
    "  const readCnt=attrs.filter(function(t){return t.read==='已讀';}).length;",
    "  const lentArr=pur.map(function(x,i){return {x:x,t:attrs[i]};}).filter(function(o){return !!o.t.loan;});",
    "  const overdue=lentArr.filter(function(o){return o.t.loan.days>=30;});",
    "  const ym=_mTodayStr().slice(0,7); let monthNtd=0, monthJpy=0;",
    "  pur.forEach(function(b){if(String(b.date||'').slice(0,7)===ym){const v=Number(b.sale_price||b.list_price||0); if(isMobileJpyBook(b))monthJpy+=v; else monthNtd+=v;}});",
    "  const budgetLimit=Number((_nbSnap&&_nbSnap.budget&&_nbSnap.budget.monthly_limit)||0);",
    "  const pct=budgetLimit>0?Math.min(100,Math.round(monthNtd*100/budgetLimit)):0;",
    "  const covSt=await idbStats(); const mb=(covSt.bytes/1048576).toFixed(2);",
    "  let h=\"<div class='card'><strong>📊 藏書總覽與本月雙幣消費</strong><div class='kpi-grid' style='margin-top:8px;'>\";",
    "  h+=\"<div class='kpi-box'><div class='kpi-val'>\"+pur.length+\"</div><div class='kpi-lbl'>總藏書（實 \"+physOnlyCnt+' / 電 '+ebOnlyCnt+(dualCnt?(' / 雙 '+dualCnt):'')+'）</div></div>';",
    "  h+=\"<div class='kpi-box'><div class='kpi-val' style='color:#22c55e;'>\"+(pur.length?Math.round(readCnt*100/pur.length):0)+\"%</div><div class='kpi-lbl'>已讀完成率（\"+readCnt+'/'+pur.length+'）</div></div>';",
    "  h+=\"<div class='kpi-box'><div class='kpi-val' style='color:#f59e0b;font-size:.94rem;'>\"+fmtDualCurrencyMob(monthNtd,monthJpy)+\"</div><div class='kpi-lbl'>本月購書花費（\"+ym+\"）</div></div>\";",
    "  h+=\"<div class='kpi-box'><div class='kpi-val' style='color:\"+(overdue.length?'#ef4444':'#a855f7')+\";'>\"+lentArr.length+\"</div><div class='kpi-lbl'>借出中\"+(overdue.length?('（⚠️逾期 '+overdue.length+'）'):'')+\"</div></div></div>\";",
    "  if(budgetLimit>0){h+=\"<div style='font-size:.74rem;color:var(--m-txt2);'>本月台幣預算上限 NT$\"+budgetLimit.toLocaleString()+'（已用 '+pct+'%）</div><div class=\"prog-track\"><div class=\"prog-fill\" style=\"width:'+pct+'%;'+(pct>=90?'background:#ef4444;':'')+'\"></div></div>';}",
    "  if(overdue.length){h+=\"<div class='res-box res-red' style='margin-top:7px;padding:8px;font-size:.75rem;'>⚠️ 借出超過 30 天提醒：\"+overdue.map(function(o){return esc(o.x.title)+'（'+esc(o.t.loan.who)+'・'+o.t.loan.days+'天）';}).join('、')+\"</div>\";}",
    "  h+='</div>';",
    "  h+=\"<div class='card'><strong>🖼️ 書架與封面離線快取設定</strong>\";",
    "  h+=\"<label class='flbl' style='margin-top:8px;'>書架預設視角</label><select onchange=\\\"setMobileShelfMode(this.value);renderMobileStats();\\\"><option value='series' \"+(_shelfMode==='series'?'selected':'')+\">📦 套書卡片（預設・不洗版）</option><option value='single' \"+(_shelfMode==='single'?'selected':'')+\">📖 單冊書架展開</option><option value='cabinet' \"+(_shelfMode==='cabinet'?'selected':'')+\">🗄️ 書櫃分層檢視</option></select>\";",
    "  const cloudCovCnt=pur.filter(function(x){return !!x.cover_url;}).length;",
    "  h+=\"<label class='chk-lbl' style='color:var(--m-txt);'><input type='checkbox' \"+(_covPref.enabled?'checked':'')+\" onchange=\\\"_covPref.enabled=this.checked;saveCovPref();renderMobileStats();\\\"/> 啟用手機封面顯示與首次讀取自動縮圖快取（自動壓縮省空間＋滿額自動 LRU 淘汰最舊）</label>\";",
    "  h+=\"<label class='flbl'>自訂本機快取空間上限（MB，可自行調控 5～1024）</label><div class='row' style='margin-bottom:6px;'><input type='number' id='m-cov-maxmb' min='5' max='1024' value='\"+(_covPref.maxMb||50)+\"' style='flex:1;margin-bottom:0;' /><button type='button' class='btn btn-sm btn-blue' onclick=\\\"const v=Math.max(5,Math.min(1024,parseInt(document.getElementById('m-cov-maxmb').value||'50',10)||50));_covPref.maxMb=v;saveCovPref();renderMobileStats();alert('✅ 已設定手機封面快取上限為 '+v+' MB');\\\">💾 套用</button></div>\";",
    "  h+=\"<div class='row' style='margin-bottom:6px;'>\"+[30,50,100,200].map(function(n){return \"<button type='button' class='btn btn-sm \"+(_covPref.maxMb===n?'btn-purple':'btn-gray')+\"' style='flex:1;padding:4px 0;' onclick=\\\"_covPref.maxMb=\"+n+\";saveCovPref();renderMobileStats();\\\">\"+n+\" MB</button>\";}).join('')+\"</div>\";",
    "  h+=\"<div style='font-size:.74rem;color:var(--m-link);margin-bottom:7px;font-weight:700;'>目前本機已快取：<strong>\"+covSt.count+\" 張</strong>・約 <strong>\"+mb+\" MB</strong> / <strong>\"+_covPref.maxMb+\" MB</strong>（雲端索引具封面網址：\"+cloudCovCnt+\" 本）</div>\";",
    "  h+=\"<div class='row'><button type='button' id='btn-preload-cov' class='btn btn-sm btn-blue' style='flex:1' onclick='preloadMobileCovers()'>⬇️ 接力預載下一批（50 張）</button><button type='button' class='btn btn-sm btn-red' onclick=\\\"idbClearAll().then(function(){renderMobileStats();alert('🧹 已清除手機本機封面快取，釋放手機空間');})\\\">🧹 清除快取</button></div></div>\";",
    "  h+=\"<div class='card'><strong>☁️ 雲端同步與追蹤系列（\"+_trackedData.length+\" 套）</strong><div class='row' style='margin:7px 0;'><button type='button' class='btn btn-sm btn-blue' style='flex:1' onclick='syncOfflineCache(true,null,false)'>🔄 版本戳輕量檢查</button><button type='button' class='btn btn-sm btn-amber' style='flex:1' onclick='syncOfflineCache(true,null,true)'>⚡ 強制全量重拉</button></div>\";",
    "  if(_trackedData.length){h+=\"<div style='max-height:180px;overflow-y:auto;font-size:.74rem;color:var(--m-txt2);'>\"+_trackedData.slice(0,40).map(function(t){return \"<div style='padding:4px 0;border-top:1px solid var(--m-bd);'>\"+(t.enabled?'🟢 ':'⏸️ ')+esc(t.series_name)+\" <span style='color:var(--m-muted);'>(最高 \"+esc(t.max_vol||'?')+\"｜已買 \"+t.bought_count+' / 待買 '+t.wishlist_count+\")</span></div>\";}).join('')+'</div>';}",
    "  h+='</div>';",
    "  document.getElementById('m-stats-panel').innerHTML=h;",
    "}",
    "if(typeof ZXingWASM!=='undefined'){ZXingWASM.setZXingModuleOverrides({locateFile:function(p,pre){return p.endsWith('.wasm')?('https://cdn.jsdelivr.net/npm/zxing-wasm@2.2.4/dist/reader/'+p):(pre+p);}}); try{ZXingWASM.prepareZXingModule();}catch(_){}}",
    "document.getElementById('q').addEventListener('keydown',function(e){if(e.key==='Enter')doSearch();});",
    "function doSearch(val, autoExtIfNotFound){",
    "  const q=(val!==undefined?String(val):document.getElementById('q').value).trim(); if(!q)return; document.getElementById('q').value=q;",
    "  const runLocal_=function(){const res=localLookup(q); const hitAny=(res.purchased&&res.purchased.length)||(res.wishlist&&res.wishlist.length); if(!hitAny && autoExtIfNotFound && navigator.onLine){doOnlineLookup(q); return;} renderRes(res);};",
    "  if(!_offlineSnap){if(navigator.onLine){document.getElementById('out').innerHTML=\"<div class='card'>⏳ 首次建立本機表單快取中（建立後所有查詢皆 0 系統消耗）...</div>\"; syncOfflineCache(false,function(ok){if(ok)runLocal_(); else document.getElementById('out').innerHTML=\"<div class='res-box res-red'>❌ 無法連線建立快取</div>\";},false); return;} document.getElementById('out').innerHTML=\"<div class='res-box res-red'>✈️ 目前離線且尚未建立表單快取</div>\"; return;}",
    "  runLocal_();",
    "}",
    "function doSmartSearch(val){doSearch(val, true);}",
    "let _onlineDiag=[];",
    "function _mobNormPubDirect(raw){let s=String(Array.isArray(raw)?(raw[0]||''):(raw||'')).trim(); if(/東立/.test(s))return '東立'; if(/角川/.test(s))return '台灣角川'; if(/青文/.test(s))return '青文'; if(/尖端/.test(s))return '尖端'; if(/東販/.test(s))return '台灣東販'; if(/長鴻/.test(s))return '長鴻'; return s.replace(/(?:股份有限公司|有限公司|出版社|出版)$/g,'').trim();}",
    "function _mobNormDateDirect(raw){const s=String(raw||'').trim(); const m=s.match(/(20\\d{2}|19\\d{2})[-/](\\d{1,2})[-/](\\d{1,2})/); if(m)return m[1]+'-'+('0'+m[2]).slice(-2)+'-'+('0'+m[3]).slice(-2); const mu=s.match(/^(\\d{1,2})\\/(\\d{1,2})\\/(20\\d{2}|19\\d{2})/); if(mu)return mu[3]+'-'+('0'+mu[1]).slice(-2)+'-'+('0'+mu[2]).slice(-2); return '';}",
    "function _mobScoreDirect(c){const checks=[['作者',!!c.author],['出版社',!!c.publisher],['出版日',!!c.publish_date],['價錢',!!(c.sale_price||c.list_price)],['ISBN',!!c.isbn],['封面',!!c.image_url],['連結',!!c.url]]; c.filled_fields=checks.filter(function(x){return x[1];}).map(function(x){return x[0];}); c.missing_fields=checks.filter(function(x){return !x[1];}).map(function(x){return x[0];}); c.completeness_score=c.filled_fields.length; c.completeness_max=checks.length; return c;}",
    "async function fetchMobileDirectSources(q,isbn){const out=[]; const diag=[]; try{const r=await fetch('https://athena.eslite.com/api/v2/search?q='+encodeURIComponent(q)+'&size=5&start=0&sell_out=0,1'); let cnt=0; if(r.ok){const d=await r.json(); const hits=(d&&d.hits&&d.hits.hit)?d.hits.hit:[]; hits.forEach(function(h){const f=(h&&h.fields)||h||{}; const t=String(Array.isArray(f.name)?(f.name[0]||''):(f.name||'')).trim(); if(!t)return; const au=Array.isArray(f.author)?f.author.join(' / '):String(f.author||''); let img=String(Array.isArray(f.product_photo_url)?(f.product_photo_url[0]||''):(f.product_photo_url||'')).trim(); if(img&&img.indexOf('http')!==0)img='https://s.eslite.com'+(img.charAt(0)==='/'?'':'/')+img; let u=String(Array.isArray(f.url)?(f.url[0]||''):(f.url||'')).trim(); if(u&&u.indexOf('http')!==0)u='https://www.eslite.com'+(u.charAt(0)==='/'?'':'/')+u; const lp=parseInt(String(f.mprice||'').replace(/[^\\d]/g,''),10)||''; const sp=parseInt(String(f.final_price||f.mprice||'').replace(/[^\\d]/g,''),10)||lp; const rawI=String(Array.isArray(f.isbn)?(f.isbn[0]||''):(f.isbn||isbn||'')).replace(/[^0-9Xx]/g,'').toUpperCase(); const mv=t.match(/(?:[（(\\[]\\s*0*(\\d{1,3}(?:\\.\\d+)?)\\s*[）)\\]]|\\s+0*(\\d{1,3}(?:\\.\\d+)?)(?:\\s*[:：]|\\s*$))/); const ed=/首刷附錄版/.test(t)?'首刷附錄版':(/首刷限定版/.test(t)?'首刷限定版':(/首刷特裝版/.test(t)?'首刷特裝版':(/特裝版/.test(t)?'特裝版':(/限定版/.test(t)?'限定版':'普通版')))); out.push(_mobScoreDirect({title:t,volume:mv?(mv[1]||mv[2]||''):'',edition:ed,author:au,publisher:_mobNormPubDirect(f.manufacturer),publish_date:_mobNormDateDirect(f.manufacturer_date),list_price:lp,sale_price:sp,isbn:rawI,store:'誠品線上(手機直連)',url:u,image_url:img})); cnt++;});} diag.push({store:'手機直連誠品',status:String(r.status),count:cnt});}catch(_){diag.push({store:'手機直連誠品',status:'ERR',count:0});} const jp=String(isbn||'').trim(); if(jp&&(jp.indexOf('9784')===0||jp.indexOf('9794')===0)){try{const r2=await fetch('https://api.openbd.jp/v1/get?isbn='+encodeURIComponent(jp)); let cnt2=0; if(r2.ok){const arr=await r2.json(); (arr||[]).forEach(function(e){if(!e||!e.summary||!e.summary.title)return; const sm=e.summary; let pd=String(sm.pubdate||''); if(/^\\d{8}$/.test(pd))pd=pd.substr(0,4)+'-'+pd.substr(4,2)+'-'+pd.substr(6,2); out.push(_mobScoreDirect({title:String(sm.title||'').trim(),volume:String(sm.volume||''),edition:'普通版',author:String(sm.author||''),publisher:String(sm.publisher||''),publish_date:pd,list_price:'',sale_price:'',isbn:jp,store:'openBD(手機直連)',url:'https://www.hanmoto.com/bd/isbn/'+jp,image_url:String(sm.cover||'')})); cnt2++;});} diag.push({store:'手機直連openBD',status:String(r2.status),count:cnt2});}catch(_){diag.push({store:'手機直連openBD',status:'ERR',count:0});}} return {candidates:out,diagnostics:diag};}",
    "function _mergeMobileCands(directCands,gasCands){const all=(directCands||[]).concat(gasCands||[]); const out=[]; const seen={}; all.forEach(function(c){if(!c||!c.title)return; const k=(c.store||'')+'::'+(c.isbn||c.title.toLowerCase()); if(seen[k])return; seen[k]=true; out.push(c);}); out.sort(function(a,b){return (Number(b.completeness_score||0)-Number(a.completeness_score||0));}); return out.slice(0,14);}",
    "function _fmtMobileDiag(diagArr){if(!diagArr||!diagArr.length)return ''; return '<div style=\"font-size:.7rem;color:var(--m-muted);margin-top:4px;word-break:break-all;\">📡 書源診斷：'+diagArr.map(function(d){return esc(d.store)+':'+(d.count>0?('<b>'+d.count+'</b>'):('0('+esc(d.status)+')'));}).join('｜')+'</div>';}",
    "function doOnlineLookup(qRaw){",
    "  const q=String(qRaw||document.getElementById('q').value||'').trim(); if(!q)return;",
    "  const qd=q.toLowerCase().replace(/[^0-9x]/g,''); const isbn=(qd.length===13||qd.length===10)?qd:'';",
    "  document.getElementById('out').innerHTML=\"<div class='card'>🌐 正在並行反查（手機台灣 IP 直連誠品/openBD ＋ GAS 金石堂／讀冊／國圖／三民／東立書號）...</div>\";",
    "  const directP=fetchMobileDirectSources(q,isbn);",
    "  const gasP=new Promise(function(resolve){google.script.run.withSuccessHandler(function(r){resolve(r||{ok:false,candidates:[],diagnostics:[]});}).withFailureHandler(function(err){resolve({ok:false,candidates:[],diagnostics:[{store:'GAS後端',status:String(err||'ERR'),count:0}]});}).mobileSearchOnline(q,isbn);});",
    "  Promise.all([directP,gasP]).then(function(pair){const dRes=pair[0]||{candidates:[],diagnostics:[]}; const gRes=pair[1]||{candidates:[],diagnostics:[]}; const cands=_mergeMobileCands(dRes.candidates,gRes.candidates); _onlineCands=cands; _onlineDiag=(dRes.diagnostics||[]).concat(gRes.diagnostics||[]); _origIsbn=isbn; _selIdx=cands.length?0:-1; renderEntryCard(cands.length?'🔎 已跨書庫查得 '+cands.length+' 筆資料（請比對並核對後錄入）':'🟢 線上各書庫暫無此條碼（可點博客來／Google 捷徑、搜同名普通版或手填）', cands.length?'res-blue':'res-green', cands[0]||{title:(isbn?'':q),isbn:isbn,edition:'普通版'});});",
    "}",
    "function openManualWithQuery(qRaw,isbnRaw){_onlineCands=[]; _origIsbn=isbnRaw||''; _selIdx=-1; renderEntryCard('✍️ 手動錄入（保留已掃條碼／書名・免等連網）','res-blue',{title:(isbnRaw?'':(qRaw||'')),isbn:(isbnRaw||''),edition:'普通版'});}",
    "function buildChipsHtml(id,list){return \"<div class='chips'>\"+list.map(function(v){return \"<button type='button' class='chip' onclick=\\\"setChip('\"+id+\"','\"+v+\"')\\\">\"+v+\"</button>\";}).join('')+'</div>';}",
    "function buildCompareHtml(){",
    "  const diagH=_fmtMobileDiag(_onlineDiag);",
    "  if(!_onlineCands.length)return diagH;",
    "  let h=\"<div style='font-size:.76rem;font-weight:700;color:#fcd34d;margin-top:5px;'>📊 各書店資料量比對（共 \"+_onlineCands.length+\" 筆）：</div>\"+diagH+\"<div class='cmp-list'>\";",
    "  _onlineCands.forEach(function(c,i){",
    "    const sc=c.completeness_score||0, sm=c.completeness_max||7; const scCls=sc>=6?'bdg-g':(sc>=4?'bdg-b':'bdg-a');",
    "    const okH=(c.filled_fields||[]).map(function(f){return \"<span class='fok'>✅\"+esc(f)+'</span>';}).join('');",
    "    const noH=(c.missing_fields||[]).map(function(f){return \"<span class='fno'>❌\"+esc(f)+'</span>';}).join('');",
    "    h+=\"<div class='cmp-card \"+(_selIdx===i?'on':'')+\"'><div><span class='bdg bdg-b'>\"+esc(c.store)+'</span><span class=\"bdg '+scCls+'\">完整度 '+sc+'/'+sm+'</span><strong>'+esc(c.title)+'</strong></div>';",
    "    h+=\"<div style='color:#cbd5e1;margin-top:2px;'>\"+esc(c.author||'作者空')+'｜'+esc(c.publisher||'社空')+'｜'+esc(c.publish_date||'日空')+'｜$'+(c.sale_price||c.list_price||'?')+'</div><div class=\"ftags\">'+okH+noH+'</div>';",
    "    h+=\"<div class='row'><button type='button' class='btn btn-sm btn-blue' style='flex:1' onclick='applyCand(\"+i+\",false)'>📥 套用範本</button><button type='button' class='btn btn-sm btn-gray' style='flex:1' onclick='applyCand(\"+i+\",true)'>➕ 僅補缺漏</button></div></div>\";",
    "  });",
    "  return h+'</div>';",
    "}",
    "function fillOnlineForm(b,onlyMissing,preserve){",
    "  b=b||{}; const cw=document.getElementById('m-cover-wrap');",
    "  if(cw&&(!onlyMissing||!cw.innerHTML)){cw.innerHTML=b.image_url?(\"<img class='cover-img' src='\"+esc(b.image_url)+\"' onerror=\\\"this.style.display='none'\\\"/>\"):'';}",
    "  const setV=function(id,v,prot){const el=document.getElementById(id); if(!el)return; const cur=(el.value||'').trim(), inc=(v!==undefined&&v!==null)?String(v).trim():''; if(onlyMissing){if(!cur&&inc)el.value=inc; return;} if(preserve&&prot&&cur&&!(id==='add-ed'&&cur==='普通版'))return; el.value=inc;};",
    "  setV('add-title',b.title||'',false); setV('add-vol',b.volume||'',false); setV('add-ed',b.edition||'普通版',true);",
    "  setV('add-author',b.author||'',false); setV('add-illustrator',b.illustrator||'',false); setV('add-pub',b.publisher||'',false); setV('add-date',b.publish_date||'',false);",
    "  setV('add-lp',b.list_price||'',false); setV('add-sp',b.sale_price||'',true); setV('add-isbn',b.isbn||_origIsbn||'',true);",
    "  setV('add-store',b.store||'',true); setV('add-url',b.url||'',false); setV('add-img',b.image_url||'',false);",
    "}",
    "function applyCand(i,onlyMissing){if(!_onlineCands[i])return; _selIdx=i; const pres=document.getElementById('chk-m-pres')&&document.getElementById('chk-m-pres').checked; fillOnlineForm(_onlineCands[i],!!onlyMissing,!!pres); const w=document.getElementById('m-cmp-wrap'); if(w)w.innerHTML=buildCompareHtml();}",
    "function reSearchByKeyword(){const kw=(document.getElementById('re-kw').value||'').trim(); if(!kw){alert('請先輸入關鍵字');return;} const btn=document.getElementById('btn-re-kw'); btn.disabled=true; btn.textContent='⏳'; const curIsbn=(document.getElementById('add-isbn').value||'').trim()||_origIsbn; const qd=kw.toLowerCase().replace(/[^0-9x]/g,''); const kwIsbn=(qd.length===13||qd.length===10)?qd:curIsbn; const dP=fetchMobileDirectSources(kw,kwIsbn); const gP=new Promise(function(resolve){google.script.run.withSuccessHandler(function(r){resolve(r||{ok:false,candidates:[],diagnostics:[]});}).withFailureHandler(function(e){resolve({ok:false,candidates:[],diagnostics:[{store:'GAS後端',status:String(e||'ERR'),count:0}]});}).mobileSearchOnline(kw,curIsbn);}); Promise.all([dP,gP]).then(function(pair){btn.disabled=false; btn.textContent='🔎 搜全庫'; const cands=_mergeMobileCands(pair[0].candidates,pair[1].candidates); _onlineCands=cands; _onlineDiag=(pair[0].diagnostics||[]).concat(pair[1].diagnostics||[]); _selIdx=-1; const w=document.getElementById('m-cmp-wrap'); if(w)w.innerHTML=buildCompareHtml(); if(!cands.length)alert('查無相符書目（可檢視下方書源診斷列）');});}",
    "function copyLastMobile(){if(!_lastBook)return; setChip('add-author',_lastBook.author||''); setChip('add-illustrator',_lastBook.illustrator||''); setChip('add-circle',_lastBook.circle||''); setChip('add-pub',_lastBook.publisher||''); setChip('add-store',_lastBook.store||''); setChip('add-ed',_lastBook.edition||'普通版'); setChip('add-note',_lastBook.note||'');}",
    "function renderEntryCard(headerText,boxCls,initBook){",
    "  let h=\"<div class='res-box \"+boxCls+\"'><strong>\"+headerText+\"</strong><div class='item'>\";",
    "  h+=\"<div class='cover-row'><div id='m-cover-wrap'></div><div class='col'>\";",
    "  h+=\"<label class='flbl'>🔎 跨書庫／東立書號／我的書單反查：</label><div class='row'><input id='re-kw' placeholder='搜同名普通版、東立書號 NE... 或 9784...' style='margin-bottom:0'/><button id='btn-re-kw' class='btn btn-purple' style='flex:0 0 82px;padding:7px' onclick='reSearchByKeyword()'>🔎 搜全庫</button></div>\";",
    "  if(_origIsbn)h+=\"<div class='row' style='margin-top:5px;'><a href='https://search.books.com.tw/search/query/key/\"+encodeURIComponent(_origIsbn)+\"/cat/all' target='_blank' rel='noopener' class='btn btn-sm btn-teal' style='flex:1;text-align:center;text-decoration:none;'>📚 博客來搜 \"+esc(_origIsbn)+\" ↗</a><a href='https://www.google.com/search?q=\"+encodeURIComponent(_origIsbn)+\"' target='_blank' rel='noopener' class='btn btn-sm btn-gray' style='flex:1;text-align:center;text-decoration:none;'>🔎 Google ↗</a></div>\";",
    "  h+=\"<label class='chk-lbl'><input type='checkbox' id='chk-m-pres' checked/> 🛡️ 防蓋寫：保留已填條碼／版本／來源／價錢</label>\";",
    "  if(_lastBook)h+=\"<button type='button' class='btn btn-sm btn-gray' style='margin-bottom:4px' onclick='copyLastMobile()'>📋 套用上一筆</button>\";",
    "  h+='</div></div><div id=\"m-cmp-wrap\">'+buildCompareHtml()+'</div>';",
    "  h+=\"<label class='flbl'>書名（必填）</label><input id='add-title' placeholder='輸入完整書名（含集數）'/>\";",
    "  h+=\"<div class='row'><div class='col'><label class='flbl'>集數</label><input id='add-vol' placeholder='1 / 全'/></div><div class='col'><label class='flbl'>版本</label><input id='add-ed' placeholder='普通版'/></div></div>\";",
    "  h+=buildChipsHtml('add-ed',['普通版','首刷限定版','會場限定版','首刷特裝版','特裝版','同人誌']);",
    "  h+=\"<div class='row'><div class='col'><label class='flbl'>✍️ 作者</label><input id='add-author' placeholder='作者／原作'/></div><div class='col'><label class='flbl'>🎨 繪師</label><input id='add-illustrator' placeholder='插畫／同人繪師'/></div></div>\";",
    "  h+=\"<div class='row' style='margin-top:-3px;margin-bottom:5px;'><div class='col'><label class='flbl'>社團（同人）</label><input id='add-circle' placeholder='選填' style='margin-bottom:0;'/></div><div style='display:flex;align-items:flex-end;'><button type='button' class='btn btn-sm btn-gray' style='padding:7px 9px;white-space:nowrap;' onclick=\\\"swapMobFields('add-author','add-illustrator')\\\">⇄ 互換</button></div></div>\";",
    "  h+=\"<div class='row'><div class='col'><label class='flbl'>出版社</label><input id='add-pub' placeholder='東立／台灣角川...'/></div><div class='col'><label class='flbl'>出版日</label><input id='add-date' placeholder='YYYY-MM-DD'/></div></div>\";",
    "  h+=buildChipsHtml('add-pub',['東立','台灣角川','青文','尖端','台灣東販','長鴻','平心','同人社團']);",
    "  h+=\"<div class='row'><div class='col'><label class='flbl'>定價</label><input id='add-lp' type='number'/></div><div class='col'><label class='flbl'>實付／優惠價</label><input id='add-sp' type='number'/></div></div>\";",
    "  h+=\"<div class='row'><div class='col'><label class='flbl'>ISBN / 條碼</label><input id='add-isbn' placeholder='可留空'/></div><div class='col'><label class='flbl'>書店／會場</label><input id='add-store' placeholder='漫博 / FF / 虎之穴'/></div></div>\";",
    "  h+=buildChipsHtml('add-store',['漫博','動漫節','國際書展','FF','CWT','哈密瓜書店','虎之穴','買動漫']);",
    "  const addCats=getMobileCustomCatList().map(function(c){return \"<option value='\"+esc(c.name)+\"'>\"+esc(c.icon)+' '+esc(c.name)+'</option>';}).join('');",
    "  h+=\"<label class='flbl'>🏷️ 書架分類（選填，預設自動判定）</label><select id='add-cat'><option value='auto'>🤖 自動判定</option><option value='novel'>📖 輕小說</option><option value='manga'>💬 漫畫</option><option value='doujin'>🎨 同人本</option>\"+addCats+\"</select>\";",
    "  h+=\"<div class='row' style='margin-bottom:4px;'><label class='chk-lbl' style='flex:1;margin:0;color:var(--m-txt);font-weight:700;'><input type='checkbox' id='add-signed'/> ✍️ 簽名書</label><label class='chk-lbl' style='flex:1;margin:0;color:var(--m-txt);font-weight:700;'><input type='checkbox' id='add-completed'/> 🏁 完結卷</label></div>\";",
    "  h+=\"<label class='flbl'>個人純備註</label><input id='add-note' placeholder='活動或附錄備註（選填）'/><input id='add-url' type='hidden'/><input id='add-img' type='hidden'/>\";",
    "  h+=\"<label class='chk-lbl' style='color:var(--m-link);'><input type='checkbox' id='chk-m-keep'/> 🔁 連續錄入模式（保留作者／社團／出版社／來源）</label>\";",
    "  h+=\"<div class='stack'>\";",
    "  h+=\"<button class='btn btn-green' onclick=\\\"quickCommit('purchased_physical')\\\">✅ 錄入「已購買清單(新)」（📦 實體書）</button>\";",
    "  h+=\"<button class='btn btn-teal' onclick=\\\"quickCommit('purchased_ebook')\\\">📱 錄入「已購買清單(新)」（📱 電子書）</button>\";",
    "  h+=\"<button class='btn btn-blue' onclick=\\\"quickCommit('wishlist_auto')\\\">📋 加入待購買清單（依出版社自動分流）</button>\";",
    "  h+='</div></div></div>';",
    "  document.getElementById('out').innerHTML=h;",
    "  fillOnlineForm(initBook||{edition:'普通版'},false,false);",
    "}",
    "function openManualForm(){_onlineCands=[]; _origIsbn=''; _selIdx=-1; renderEntryCard('✍️ 手動錄入書籍（會場限定版／同人誌／無條碼）','res-blue',{edition:'普通版'});}",
    "function renderRes(res){",
    "  if(!res||!res.ok){document.getElementById('out').innerHTML=\"<div class='res-box res-red'>\"+esc(res&&res.error||'查詢失敗')+\"</div>\";return;}",
    "  let html=''; const hitAny=(res.purchased&&res.purchased.length)||(res.wishlist&&res.wishlist.length);",
    "  if(hitAny)html+=\"<div style='font-size:.72rem;color:var(--m-link);margin:3px 0;'>⚡ 純本機快取比對完成（0 系統查詢消耗）</div>\";",
    "  if(res.purchased&&res.purchased.length){",
    "    html+=\"<div class='res-box res-red'><strong>⚠️ 警告：這本書你已經買過了！（共 \"+res.purchased.length+\" 筆）</strong>\";",
    "    res.purchased.forEach(function(b){const t=getBookAttrs(b); const dP=formatMobileDoujinTitle(b); const cTagP=isMobileCompletedBook(b)?\"<span class='bdg bdg-a'>🏁 完結</span> \":''; const sTagP=(dP.isSigned||isMobileSignedBook(b))?\"<span class='bdg bdg-a'>✍️ 簽名</span> \":''; const extra='｜'+(t.isDual?'📦+📱雙版':(t.isEbook?'📱電子':'📦實體'))+(t.loc?('｜🗄️'+esc(t.loc)):'')+(t.read?('｜'+esc(t.read)):'')+(t.loan?('｜🤝借給'+esc(t.loan.who)):''); html+=\"<div class='item'><strong>\"+cTagP+sTagP+esc(dP.text)+\"</strong><div class='meta'>分頁：\"+esc(b.sheet)+\"｜購買日：\"+esc(b.date||'未記')+\"｜\"+esc(b.publisher||'社空')+(b.isbn?('｜ISBN '+esc(b.isbn)):'')+extra+\"</div></div>\";});",
    "    html+='</div>';",
    "  }",
    "  if(res.wishlist&&res.wishlist.length){",
    "    html+=\"<div class='res-box res-amber'><strong>📋 在你的待購買清單中！（共 \"+res.wishlist.length+\" 筆）</strong>\";",
    "    res.wishlist.forEach(function(b){const dW=formatMobileDoujinTitle(b); const cTagW=isMobileCompletedBook(b)?\"<span class='bdg bdg-a'>🏁 完結</span> \":''; const sTagW=(dW.isSigned||isMobileSignedBook(b))?\"<span class='bdg bdg-a'>✍️ 簽名</span> \":''; const encB=encodeURIComponent(JSON.stringify({sheet:b.sheet,record_id:b.record_id||'',book_key:b.book_key||b.title,title:b.title,series_name:b.series_name||seriesNameOf(b),volume:b.volume||'',publisher:b.publisher||'',author:b.author||'',illustrator:b.illustrator||'',edition:b.edition||'普通版',publish_date:b.publish_date||'',sale_price:b.sale_price||0,isbn:b.isbn||'',note:b.note||'',cover_url:b.cover_url||'',signed_book:b.signed_book||'',completed_book:b.completed_book||''})); html+=\"<div class='item'><strong>\"+cTagW+sTagW+esc(dW.text)+\"</strong><div class='meta'>分頁：\"+esc(b.sheet)+\"｜\"+esc(b.publisher||'社空')+(b.illustrator?('｜🎨'+esc(b.illustrator)):'')+(b.sale_price?('｜'+fmtMobilePrice(b,b.sale_price)):'')+(b.publish_date?('｜'+esc(b.publish_date)):'')+\"</div><button class='btn btn-green' style='width:100%' onclick=\\\"markBoughtLocal('\"+encB+\"')\\\">✅ 我剛買了，立刻轉入「已購買清單(新)」</button></div>\";});",
    "    html+='</div>';",
    "  }",
    "  if(hitAny){document.getElementById('out').innerHTML=html; return;}",
    "  const qEsc=esc(res.query||'').replace(/'/g,\"\\\\'\"); const iEsc=esc(res.isbn||'').replace(/'/g,\"\\\\'\");",
    "  html=\"<div class='res-box res-green'><strong>🟢 表單內無此書紀錄（純本機 0 消耗比對完成）</strong><div class='item'><div class='meta'>已比對本機快取 <strong>已購 \"+_purData.length+\" 本</strong> ＋ <strong>待購 \"+(_wlData.physical.length+_wlData.ebook.length)+\" 本</strong>，皆查無「<strong>\"+esc(res.query||'')+\"</strong>」。</div><div class='stack'>\";",
    "  html+=\"<button class='btn btn-blue' onclick=\\\"doOnlineLookup('\"+qEsc+\"')\\\">🌐 連網搜尋 7 大書庫並核對錄入（消耗外部查詢）</button>\";",
    "  html+=\"<a class='btn btn-teal' style='text-decoration:none;display:block;' href='https://search.books.com.tw/search/query/key/\"+encodeURIComponent(res.query||'')+\"/cat/all' target='_blank' rel='noopener'>📚 開博客來搜此條碼／書名（新分頁）↗</a>\";",
    "  html+=\"<a class='btn btn-purple' style='text-decoration:none;display:block;' href='https://www.google.com/search?q=\"+encodeURIComponent(res.query||'')+\"' target='_blank' rel='noopener'>🔎 用 Google 搜尋此條碼／書名（新分頁）↗</a>\";",
    "  html+=\"<button class='btn btn-teal' onclick=\\\"openManualWithQuery('\"+qEsc+\"','\"+iEsc+\"')\\\">✍️ 直接手動錄入（保留此條碼／書名・免等連網）</button>\";",
    "  html+=\"<button class='btn btn-gray' onclick=\\\"syncOfflineCache(false,function(){doSearch('\"+qEsc+\"');},false)\\\">🔄 檢查雲端變動後再查一次</button>\";",
    "  html+='</div></div></div>';",
    "  document.getElementById('out').innerHTML=html;",
    "}",
    "function markBoughtLocal(encItem){",
    "  const b=JSON.parse(decodeURIComponent(encItem)); if(!confirm('確定將《'+b.title+'》轉移至「已購買清單(新)」嗎？'))return;",
    "  google.script.run.withSuccessHandler(function(r){",
    "    if(r&&r.ok&&r.transferred>0){",
    "      _wlData.physical=_wlData.physical.filter(function(x){return !(x.sheet===b.sheet&&(x.book_key===b.book_key||x.title===b.title));});",
    "      _wlData.ebook=_wlData.ebook.filter(function(x){return !(x.sheet===b.sheet&&(x.book_key===b.book_key||x.title===b.title));});",
    "      _purData.unshift({sheet:'已購買清單(新)',record_id:b.record_id||'',book_key:b.book_key||b.title,title:b.title,series_name:b.series_name||seriesNameOf(b),volume:b.volume||'',publisher:b.publisher,author:b.author,illustrator:b.illustrator||'',edition:b.edition,publish_date:b.publish_date||'',sale_price:b.sale_price,date:_mTodayStr(),media_type:(b.sheet==='電子書待購買清單'?'電子書':'實體書'),isbn:b.isbn,note:b.note||'',cover_url:b.cover_url||'',signed_book:b.signed_book||'',completed_book:b.completed_book||''});",
    "      persistMemSnap(r.revision); alert('✅ 已轉入「已購買清單(新)」：'+b.title); doSearch(b.isbn||b.title);",
    "    }else alert('❌ 轉移失敗：'+(r&&r.error||'請先同步表單'));",
    "  }).withFailureHandler(function(e){alert('❌ 失敗：'+e);}).mobileBatchTransferPurchased([{sheet:b.sheet,book_key:b.book_key,title:b.title}]);",
    "}",
    "function quickCommit(destMode){",
    "  const addCat=(document.getElementById('add-cat')&&document.getElementById('add-cat').value)||'auto';",
    "  const rawNote=(document.getElementById('add-note').value||'').trim();",
    "  const finalNote=applyMobileNoteCat(rawNote, addCat==='auto'?'':addCat);",
    "  const addSigned=(document.getElementById('add-signed')&&document.getElementById('add-signed').checked)?'是':'';",
    "  const addCompleted=(document.getElementById('add-completed')&&document.getElementById('add-completed').checked)?'是':'';",
    "  const book={title:(document.getElementById('add-title').value||'').trim(),volume:(document.getElementById('add-vol').value||'').trim(),edition:(document.getElementById('add-ed').value||'普通版').trim(),author:(document.getElementById('add-author').value||'').trim(),illustrator:(document.getElementById('add-illustrator')&&document.getElementById('add-illustrator').value||'').trim(),circle:(document.getElementById('add-circle').value||'').trim(),publisher:(document.getElementById('add-pub').value||'').trim(),publish_date:(document.getElementById('add-date').value||'').trim(),list_price:(document.getElementById('add-lp').value||'').trim(),sale_price:(document.getElementById('add-sp').value||'').trim(),isbn:(document.getElementById('add-isbn').value||'').trim(),store:(document.getElementById('add-store').value||'手機現場核對').trim(),note:finalNote,signed_book:addSigned,completed_book:addCompleted,url:(document.getElementById('add-url').value||'').trim(),image_url:(document.getElementById('add-img').value||'').trim()};",
    "  if(!book.title){alert('請先填寫書名');return;}",
    "  const keep=document.getElementById('chk-m-keep')&&document.getElementById('chk-m-keep').checked;",
    "  setScanMsg('⏳ 正在寫入 Google 試算表...');",
    "  google.script.run.withSuccessHandler(function(r){",
    "    setScanMsg('');",
    "    if(r&&r.ok){",
    "      _lastBook=book;",
    "      if(destMode==='wishlist_auto'){const targetArr=(r.destination==='待購買清單')?_wlData.physical:_wlData.ebook; targetArr.unshift({sheet:r.destination||'待購買清單',record_id:r.record_id||'',book_key:book.title,title:book.title,series_name:r.series_name||seriesNameOf(book),volume:book.volume,edition:book.edition,author:book.author,illustrator:book.illustrator,circle:book.circle,publisher:book.publisher,publish_date:book.publish_date,sale_price:Number(book.sale_price||book.list_price||0),media_type:r.media_type||'實體書',isbn:r.isbn||book.isbn,note:book.note||'',signed_book:book.signed_book||'',completed_book:book.completed_book||'',cover_url:book.image_url||''});}",
    "      else{_purData.unshift({sheet:'已購買清單(新)',record_id:r.record_id||'',book_key:book.title,title:book.title,series_name:r.series_name||seriesNameOf(book),volume:book.volume,edition:book.edition,author:book.author,illustrator:book.illustrator,circle:book.circle,publisher:book.publisher,publish_date:book.publish_date,sale_price:Number(book.sale_price||book.list_price||0),date:r.purchased_date||_mTodayStr(),media_type:r.media_type||(destMode==='purchased_ebook'?'電子書':'實體書'),isbn:r.isbn||book.isbn,note:book.note||'',signed_book:book.signed_book||'',completed_book:book.completed_book||'',cover_url:book.image_url||''});}",
    "      persistMemSnap(r.revision); alert('✅ 已錄入「'+(r.destination||'試算表')+'」：'+r.title);",
    "      if(keep){setChip('add-title',''); setChip('add-isbn',''); setChip('add-url',''); setChip('add-img',''); const vn=parseInt(book.volume,10); setChip('add-vol',(!isNaN(vn)&&vn>0)?String(vn+1):'');}else doSearch(book.isbn||book.title);",
    "    }else alert('❌ 錄入失敗：'+(r&&r.error));",
    "  }).withFailureHandler(function(e){setScanMsg('');alert('❌ 寫入失敗：'+e);}).mobileQuickAddBook(book,destMode);",
    "}",
    "function pickBestIsbn(texts){let fallback=''; for(const raw of texts){const c=String(raw||'').replace(/[^0-9Xx]/g,'').toUpperCase(); const m13=c.match(/(97[89]\\d{10}|471\\d{10})/); if(m13)return m13[1]; const mAny=c.match(/(\\d{13}|\\d{9}[0-9X])/); if(mAny&&!fallback)fallback=mAny[1];} return fallback;}",
    "function loadImageEl(file){return new Promise(function(resolve,reject){const img=new Image(), url=URL.createObjectURL(file); img.onload=function(){resolve({img:img,url:url});}; img.onerror=function(){URL.revokeObjectURL(url);reject(new Error('瀏覽器無法解碼此圖檔格式'));}; img.src=url;});}",
    "function toImageData(img,maxSide,rotate90){const sw=img.naturalWidth||img.width, sh=img.naturalHeight||img.height; const scale=Math.min(1,maxSide/Math.max(sw,sh)); const w=Math.max(1,Math.round(sw*scale)), h=Math.max(1,Math.round(sh*scale)); const cv=document.createElement('canvas'); cv.width=rotate90?h:w; cv.height=rotate90?w:h; const ctx=cv.getContext('2d',{willReadFrequently:true}); if(rotate90){ctx.translate(cv.width/2,cv.height/2);ctx.rotate(Math.PI/2);ctx.drawImage(img,-w/2,-h/2,w,h);}else{ctx.drawImage(img,0,0,w,h);} return ctx.getImageData(0,0,cv.width,cv.height);}",
    "async function onPhotoPicked(ev, targetTab){",
    "  const file=ev.target.files&&ev.target.files[0]; ev.target.value=''; if(!file)return;",
    "  setScanMsg('⏳ C++ 條碼引擎多角度深度解析中（本機辨識 0 消耗）...');",
    "  try{",
    "    const loaded=await loadImageEl(file);",
    "    if(targetTab==='main'||!targetTab){const pv=document.getElementById('previewImg'); if(pv){pv.src=loaded.url; pv.style.display='block';}}",
    "    const opts={formats:['EAN-13','EAN-8','UPC-A','Code128'],tryHarder:true,tryRotate:true,tryInvert:true,tryDownscale:true,downscaleFactor:2,maxNumberOfSymbols:6};",
    "    let found='';",
    "    if(typeof ZXingWASM!=='undefined'){for(const pair of [[1600,false],[2400,false],[1600,true],[1000,false]]){const res=await ZXingWASM.readBarcodesFromImageData(toImageData(loaded.img,pair[0],pair[1]),opts); found=pickBestIsbn((res||[]).map(function(x){return x.text;})); if(found)break;}}",
    "    if(!found && 'BarcodeDetector' in window){try{const bd=new BarcodeDetector({formats:['ean_13','ean_8','upc_a','code_128']}); const codes=await bd.detect(loaded.img); found=pickBestIsbn((codes||[]).map(function(c){return c.rawValue;}));}catch(_){}}",
    "    if(found){",
    "      const autoExt=!!(document.getElementById('chk-auto-ext')&&document.getElementById('chk-auto-ext').checked);",
    "      setScanMsg('✅ 成功辨識條碼：'+found);",
    "      if(targetTab==='wl'){document.getElementById('mwl-q').value=found; renderMobileWishlists();}",
    "      else if(targetTab==='pur'){document.getElementById('mpur-q').value=found; resetPurLimitAndRender();}",
    "      else{doSearch(found, autoExt);}",
    "    }else{setScanMsg('⚠️ 無法辨識條碼，請確認對焦清晰後重拍，或直接輸入書名／手動錄入');}",
    "  }catch(err){setScanMsg('❌ 讀圖失敗：'+(err&&err.message||err));}",
    "}",
    "</script></body></html>"
  ].join("");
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
    try { setSheetProtection_(true); } catch (_) {}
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
