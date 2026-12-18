/**
 * BookTracker 追書小幫手 - Google Apps Script 橋接腳本（v3.0.5）
 * ============================================================
 * v3.0.5 升級重點（全系統表單更動零遺失與一鍵補救防護）：
 * 1. 全域文件鎖（`LockService.getDocumentLock()`）：所有寫入型 action 皆自動排隊依序執行，杜絕電腦與手機同時寫入互相覆蓋。
 * 2. 安全覆寫引擎（`safeRewriteSheetRows_`）：全面改為「先寫入新資料列、最後只清除尾巴多餘列」，絕不再先把整張表清空！
 * 3. 單次原子合併（`batch_normalize_and_delete`）：整理精靈「精準單列刪除＋改名規格化」改為單次 HTTP 請求在記憶體內一次完成，徹底消滅半套寫入風險。
 * 4. 完整原列補回（`restore_rows`）：配合電腦端「♻️ 操作還原中心（最近 15 筆 Undo 回收筒）」，誤刪書籍或改錯欄位可一鍵以原本完整 15 欄補回試算表！
 *
 * 更新部署方式：
 * 1. 全選貼上覆蓋 Code.gs 並按 Ctrl+S 儲存。
 * 2. 右上角「部署」->「管理部署作業」-> 鉛筆編輯 -> 版本選「新版本」->「部署」（原 /exec 網址不變！）。
 */

const GAS_VERSION = "3.0.5";
const API_TOKEN = "";
// （選填）若需啟用 Google Custom Search API 作為最後一層搜尋備援，請填入 API Key 與搜尋引擎 ID（留空即不啟用）
const GOOGLE_CSE_API_KEY = "";
const GOOGLE_CSE_CX = "";

const PROP_SHEET_REVISION = "bt_sheet_revision";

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
const SHEET_SETTINGS_BACKUP = "_BookTracker設定備份";

const LEGACY_UNBOUGHT_SHEET = "未購買";
const LEGACY_BOUGHT_SHEET = "已購買";
const LEGACY_MISSING_SHEET = "沒買待補，缺太多";
const LEGACY_EXTRA_SHEET = "工作表9";

// 標準 15 欄結構（含「ISBN」於第 14 欄，「辨識鍵」於第 15 欄）
const WISHLIST_HEADERS = [
  "已購買", "書名", "集數", "版本",
  "作者", "出版社", "出版日", "定價", "優惠價",
  "書店來源", "連結", "加入日期", "備註", "ISBN", "辨識鍵"
];

const PURCHASED_HEADERS = [
  "購買日期", "書名", "集數", "版本",
  "作者", "出版社", "出版日", "定價", "優惠價",
  "書店來源", "連結", "加入日期", "備註", "ISBN", "辨識鍵"
];

const TRACKED_HEADERS = [
  "啟用追蹤", "系列名", "目前最高集數", "追蹤來源",
  "待買冊數", "已買冊數", "最新更新日", "備註"
];

const COL_ISBN = 13; // 0-based index (第 14 欄)
const COL_KEY = 14;  // 0-based index (第 15 欄)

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
 * 強制設定 15 欄正確儲存格格式（定價／優惠價為整數 "0"、ISBN 與日期為純文字 "@"）
 */
function apply15ColFormats_(sheet, numRows, isPurchased) {
  if (!sheet || numRows <= 0) return;
  if (isPurchased) {
    sheet.getRange(2, 1, numRows, 1).setNumberFormat("@"); // 購買日期
  }
  sheet.getRange(2, 3, numRows, 1).setNumberFormat("@");   // 集數
  sheet.getRange(2, 7, numRows, 1).setNumberFormat("@");   // 出版日
  sheet.getRange(2, 8, numRows, 2).setNumberFormat("0");   // 定價 & 優惠價
  sheet.getRange(2, 12, numRows, 1).setNumberFormat("@");  // 加入日期
  sheet.getRange(2, 14, numRows, 2).setNumberFormat("@");  // ISBN & 辨識鍵（絕不轉科學記號）
}


/**
 * v3.0.5：安全覆寫分頁資料列（「先寫入新資料、最後只清除尾巴多餘列」— 永遠不先把整張表清空！）
 */
function safeRewriteSheetRows_(sheet, colCount, rows, isWishlist, apply15Col) {
  const oldNum = Math.max(0, sheet.getLastRow() - 1);
  const newNum = Array.isArray(rows) ? rows.length : 0;
  if (newNum > 0) {
    if (apply15Col !== false) {
      apply15ColFormats_(sheet, newNum, !isWishlist);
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
    .addItem("初始化標準分頁（15欄含 ISBN，不動舊資料）", "menuInitSheets")
    .addItem("刷新並修正表單（補ISBN欄・統出版社・自動分流）", "menuRefreshAndFix")
    .addItem("將已勾選書籍轉移至「已購買清單(新)」", "menuTransferPurchased")
    .addItem("重新依集數排序（由小至大）", "menuSortSheets")
    .addToUi();
}

function menuInitSheets() {
  initStandardSheets_();
  bumpSheetRevision_();
  SpreadsheetApp.getActiveSpreadsheet().toast("已建立／檢查標準 15 欄分頁（含 ISBN），舊分頁完整保留！", "📚 追書小幫手", 5);
}

function menuRefreshAndFix() {
  const res = refreshAndFixSheets_(DEFAULT_PHYSICAL_PUBLISHERS);
  bumpSheetRevision_();
  SpreadsheetApp.getActiveSpreadsheet().toast(
    "刷新完成！實體待購 " + res.physical_count + " 本、電子書待購 " + res.ebook_count + " 本（已對齊 15 欄含 ISBN）",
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


/**
 * ★ 任何試算表手動編輯皆自動遞增雲端版本戳；若在待購分頁第 1 欄勾選「已購買」則自動轉移至「已購買清單(新)」！
 */
function onEdit(e) {
  try {
    if (!e || !e.range) return;
    const sheet = e.range.getSheet();
    const sheetName = sheet.getName();
    if (sheetName !== SHEET_SETTINGS_BACKUP) {
      bumpSheetRevision_();
    }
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
    rowValues[COL_ISBN] = normalizeIsbnJs_(rowValues[COL_ISBN]);
    if (sheetName === SHEET_EBOOK_WISHLIST) {
      const noteStr = String(rowValues[12] || "").trim();
      if (noteStr.indexOf("電子書") < 0) {
        rowValues[12] = noteStr ? ("[電子書] " + noteStr) : "[電子書]";
      }
    }

    const today = Utilities.formatDate(new Date(), Session.getScriptTimeZone(), "yyyy-MM-dd");
    const purchasedRow = [today].concat(rowValues.slice(1));
    purchasedSheet.appendRow(purchasedRow);
    sheet.deleteRow(row);
    sortPurchasedSheet_();

    ss.toast("已自動將《" + title + "》轉移至「" + SHEET_PURCHASED + "」！", "📚 追書小幫手", 4);
  } catch (err) {
    Logger.log("onEdit error: " + err);
  }
}


function doGet(e) {
  const token = (e && e.parameter && e.parameter.token) ? e.parameter.token : "";
  const page = (e && e.parameter && e.parameter.page) ? String(e.parameter.page).toLowerCase() : "";
  if (API_TOKEN && token !== API_TOKEN) {
    if (page === "mobile") {
      return HtmlService.createHtmlOutput("<h2 style='font-family:sans-serif;padding:24px;'>🔒 Token 驗證失敗，請在網址加上 ?page=mobile&token=你的密鑰</h2>");
    }
    return jsonResponse_({ ok: false, error: "Token 驗證失敗" });
  }
  if (page === "mobile") {
    return HtmlService.createHtmlOutput(buildMobileScannerHtml_())
      .setTitle("📚 BookTracker 手機掃碼查書")
      .addMetaTag("viewport", "width=device-width, initial-scale=1, maximum-scale=1, user-scalable=no")
      .setXFrameOptionsMode(HtmlService.XFrameOptionsMode.ALLOWALL);
  }
  const reqAction = (e && e.parameter && e.parameter.action) ? String(e.parameter.action).toLowerCase() : "";
  if (reqAction === "check_revision") {
    return jsonResponse_({ ok: true, revision: getSheetRevision_(), version: GAS_VERSION });
  }
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  const sheets = ss.getSheets().filter(function (s) {
    return s.getName() !== SHEET_SETTINGS_BACKUP;
  }).map(function (s) {
    return { name: s.getName(), gid: s.getSheetId(), rows: Math.max(0, s.getLastRow() - 1), cols: s.getLastColumn() };
  });
  return jsonResponse_({
    ok: true,
    spreadsheet_name: ss.getName(),
    spreadsheet_url: ss.getUrl(),
    sheets: sheets,
    revision: getSheetRevision_(),
    version: GAS_VERSION
  });
}


const WRITE_ACTIONS_MAP_ = {
  init_sheets: true,
  add_books: true,
  replace_wishlist: true,
  transfer_purchased: true,
  sync_tracked_series: true,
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
  save_settings_backup: true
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
      return jsonResponse_({ ok: true, result: { revision: getSheetRevision_(), version: GAS_VERSION } });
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
      res.revision = (res.added > 0) ? bumpSheetRevision_() : getSheetRevision_();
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
        body.updates || {}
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
        body.isbn || ""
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


/**
 * 自動無痛升級舊版 14 欄（無 ISBN）或更舊 15 欄（含系列名）至最新 15 欄（無系列名、含 ISBN）！
 */
function migrateSheetSchemaIfNeeded_(sheet, targetHeaders, hasCheckboxCol1) {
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
  if (same) return false;

  const numRows = Math.max(0, sheet.getLastRow() - 1);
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
    const newRow = [];
    for (let t = 0; t < targetHeaders.length; t++) {
      const hName = targetHeaders[t];
      const srcIdx = colIndexMap[hName];
      let val = (srcIdx !== undefined) ? oldVals[r][srcIdx] : (t === 0 && hasCheckboxCol1 ? false : "");
      if (hName === "出版社") val = normalizePublisherJs_(val);
      if (hName === "出版日" || hName === "加入日期" || hName === "購買日期") val = normalizeDateJs_(val);
      if (hName === "定價" || hName === "優惠價") val = normalizePriceJs_(val);
      if (hName === "ISBN") val = normalizeIsbnJs_(val);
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
    apply15ColFormats_(sheet, newRows.length, !hasCheckboxCol1);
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


function initStandardSheets_() {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  const s1 = ensureSheet_(ss, SHEET_WISHLIST, WISHLIST_HEADERS, "#1e3a8a");
  const sE = ensureSheet_(ss, SHEET_EBOOK_WISHLIST, WISHLIST_HEADERS, "#0f766e");
  const s2 = ensureSheet_(ss, SHEET_PURCHASED, PURCHASED_HEADERS, "#14532d");
  const s3 = ensureSheet_(ss, SHEET_TRACKED, TRACKED_HEADERS, "#4c1d95");
  migrateSheetSchemaIfNeeded_(s1, WISHLIST_HEADERS, true);
  migrateSheetSchemaIfNeeded_(sE, WISHLIST_HEADERS, true);
  migrateSheetSchemaIfNeeded_(s2, PURCHASED_HEADERS, false);
  return {
    wishlist_rows: Math.max(0, s1.getLastRow() - 1),
    ebook_wishlist_rows: Math.max(0, sE.getLastRow() - 1),
    purchased_rows: Math.max(0, s2.getLastRow() - 1),
    tracked_rows: Math.max(0, s3.getLastRow() - 1)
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
  const wishlist = rowsToObjectsDynamic_(ss.getSheetByName(SHEET_WISHLIST));
  const ebookWishlist = rowsToObjectsDynamic_(ss.getSheetByName(SHEET_EBOOK_WISHLIST));
  const purchased = rowsToObjectsDynamic_(ss.getSheetByName(SHEET_PURCHASED));
  const tracked = rowsToObjectsDynamic_(ss.getSheetByName(SHEET_TRACKED));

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
    spreadsheet_name: ss.getName(),
    spreadsheet_url: ss.getUrl(),
    sheets: ss.getSheets().filter(function (s) {
      return s.getName() !== SHEET_SETTINGS_BACKUP;
    }).map(function (s) {
      return { name: s.getName(), gid: s.getSheetId(), rows: Math.max(0, s.getLastRow() - 1) };
    }),
    wishlist: wishlist,
    ebook_wishlist: ebookWishlist,
    purchased: purchased,
    tracked: tracked,
    legacy_bought_titles: legacyBoughtTitles
  };
}


function bookObjToWishlistRow_(b) {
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
    normalizeIsbnJs_(b.isbn || ""),
    b.book_key || ""
  ];
}


function extractSeriesPrefixForSort_(row) {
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
    toAppend.push(bookObjToWishlistRow_(b));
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

  const rows = books.map(bookObjToWishlistRow_);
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

  const migratedPhys = migrateSheetSchemaIfNeeded_(sPhys, WISHLIST_HEADERS, true);
  const migratedEbook = migrateSheetSchemaIfNeeded_(sEbook, WISHLIST_HEADERS, true);
  const migratedPur = migrateSheetSchemaIfNeeded_(sPur, PURCHASED_HEADERS, false);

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
    purRows[i][COL_ISBN] = normalizeIsbnJs_(purRows[i][COL_ISBN]);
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
      row[COL_ISBN] = normalizeIsbnJs_(row[COL_ISBN]);
      if (sheetName === SHEET_EBOOK_WISHLIST) {
        const noteStr = String(row[12] || "").trim();
        if (noteStr.indexOf("電子書") < 0) {
          row[12] = noteStr ? ("[電子書] " + noteStr) : "[電子書]";
        }
      }
      moved.push([today].concat(row.slice(1)));
    } else {
      remain.push(row);
    }
  }

  if (moved.length > 0) {
    const pStart = purchasedSheet.getLastRow() + 1;
    purchasedSheet.getRange(pStart, 1, moved.length, PURCHASED_HEADERS.length).setValues(moved);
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
      const noteStr = String(r[12] || "");
      if (noteStr.indexOf("電子書") >= 0) dest = "ebook";
      else if (isPhysicalPublisherJs_(r[5], physicalPublishers, ebookPublishers, defaultTarget)) dest = "physical";
      else dest = "ebook";
    }
    if (dest === "physical") {
      r[12] = String(r[12] || "").replace(/^\[電子書\]\s*/, "").trim();
      toPhys.push([false].concat(r.slice(1)));
    } else {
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
      const u = it.updates || {};
      const row = rows[hitU].slice();
      if (!isWishlist && u.purchased_date !== undefined) row[0] = normalizeDateJs_(u.purchased_date) || String(u.purchased_date || "");
      if (u.title !== undefined && String(u.title).trim()) row[1] = String(u.title).trim();
      if (u.volume_label !== undefined) row[2] = String(u.volume_label || "").trim();
      if (u.edition !== undefined) row[3] = String(u.edition || "普通版").trim() || "普通版";
      if (u.author !== undefined) row[4] = String(u.author || "").trim();
      if (u.publisher !== undefined) row[5] = normalizePublisherJs_(u.publisher);
      if (u.publish_date !== undefined) row[6] = normalizeDateJs_(u.publish_date);
      if (u.list_price !== undefined) row[7] = normalizePriceJs_(u.list_price);
      if (u.sale_price !== undefined) row[8] = normalizePriceJs_(u.sale_price);
      if (u.store !== undefined) row[9] = String(u.store || "").trim();
      if (u.url !== undefined) row[10] = String(u.url || "").trim();
      if (u.note !== undefined) row[12] = String(u.note || "").trim();
      if (u.isbn !== undefined) row[COL_ISBN] = normalizeIsbnJs_(u.isbn);
      if (u.book_key !== undefined && String(u.book_key).trim()) row[COL_KEY] = String(u.book_key).trim();
      rows[hitU] = row;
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
        normalizeIsbnJs_(r["ISBN"] || r.isbn || ""),
        String(r["辨識鍵"] || r.book_key || title)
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
function updateBookRow_(sheetType, bookKey, origTitle, origIsbn, updates) {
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
  const targetKey = String(bookKey || "").trim();
  const targetIsbn = normalizeIsbnJs_(origIsbn || "");
  const targetTitle = String(origTitle || "").trim();

  let hitIdx = -1;
  if (targetKey) {
    for (let i = 0; i < rows.length; i++) {
      if (String(rows[i][COL_KEY] || rows[i][1] || "").trim() === targetKey) { hitIdx = i; break; }
    }
  }
  if (hitIdx < 0 && targetIsbn) {
    for (let i = 0; i < rows.length; i++) {
      if (normalizeIsbnJs_(rows[i][COL_ISBN]) === targetIsbn) { hitIdx = i; break; }
    }
  }
  if (hitIdx < 0 && targetTitle) {
    for (let i = 0; i < rows.length; i++) {
      if (String(rows[i][1] || "").trim() === targetTitle) { hitIdx = i; break; }
    }
  }
  if (hitIdx < 0) {
    return { updated: 0, sheet: sheetName };
  }

  const u = updates || {};
  const r = rows[hitIdx].slice();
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
  if (u.note !== undefined) r[12] = String(u.note || "").trim();
  if (u.isbn !== undefined) r[COL_ISBN] = normalizeIsbnJs_(u.isbn);
  if (u.book_key !== undefined && String(u.book_key).trim()) r[COL_KEY] = String(u.book_key).trim();

  rows[hitIdx] = r;
  apply15ColFormats_(sheet, numRows, !isWishlist);
  sheet.getRange(2, 1, numRows, headers.length).setValues(rows);
  if (isWishlist) {
    sheet.getRange(2, 1, numRows, 1).insertCheckboxes();
    sortWishlistSheetByName_(sheetName);
  } else {
    sortPurchasedSheet_();
  }
  return { updated: 1, sheet: sheetName, title: r[1] };
}


/**
 * 將待購書籍在「待購買清單（實體）」⇄「電子書待購買清單」間安全搬移
 */
function moveWishlistTarget_(fromSheet, toSheet, bookKey, title, isbn) {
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
  const targetKey = String(bookKey || "").trim();
  const targetIsbn = normalizeIsbnJs_(isbn || "");
  const targetTitle = String(title || "").trim();

  let hitIdx = -1;
  if (targetKey) {
    for (let i = 0; i < rows.length; i++) {
      if (String(rows[i][COL_KEY] || rows[i][1] || "").trim() === targetKey) { hitIdx = i; break; }
    }
  }
  if (hitIdx < 0 && targetIsbn) {
    for (let i = 0; i < rows.length; i++) {
      if (normalizeIsbnJs_(rows[i][COL_ISBN]) === targetIsbn) { hitIdx = i; break; }
    }
  }
  if (hitIdx < 0 && targetTitle) {
    for (let i = 0; i < rows.length; i++) {
      if (String(rows[i][1] || "").trim() === targetTitle) { hitIdx = i; break; }
    }
  }
  if (hitIdx < 0) return { moved: 0, destination: dstName };

  const movedRow = rows[hitIdx].slice();
  movedRow[0] = false;
  const remain = [];
  for (let i = 0; i < rows.length; i++) {
    if (i !== hitIdx) remain.push(rows[i]);
  }

  safeRewriteSheetRows_(srcSheet, WISHLIST_HEADERS.length, remain, true, true);

  const dstSheet = ensureSheet_(ss, dstName, WISHLIST_HEADERS, dstBg);
  migrateSheetSchemaIfNeeded_(dstSheet, WISHLIST_HEADERS, true);
  dstSheet.getRange(dstSheet.getLastRow() + 1, 1, 1, WISHLIST_HEADERS.length).setValues([movedRow]);
  sortWishlistSheetByName_(dstName);

  return { moved: 1, from: srcName, destination: dstName, title: String(movedRow[1] || "") };
}


/**
 * v3.0.0：動態讀取使用者在設定頁勾選的任意額外自訂分頁（相容 15 欄標準表與單欄／多欄自訂表）
 */
function readExtraSheetsDynamic_(sheetNames) {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  const extraSheets = {};
  const stdSet = {};
  stdSet[SHEET_WISHLIST] = true;
  stdSet[SHEET_EBOOK_WISHLIST] = true;
  stdSet[SHEET_PURCHASED] = true;
  stdSet[SHEET_TRACKED] = true;
  stdSet[SHEET_SETTINGS_BACKUP] = true;

  for (let i = 0; i < sheetNames.length; i++) {
    const name = String(sheetNames[i] || "").trim();
    if (!name || stdSet[name]) continue;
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
      const hitIdx = findSingleRowIndex_(rows, isWishlist, it, touchedIdx);
      if (hitIdx < 0) continue;

      touchedIdx[hitIdx] = true;
      const u = it.updates || {};
      const row = rows[hitIdx].slice();
      if (!isWishlist && u.purchased_date !== undefined) row[0] = normalizeDateJs_(u.purchased_date) || String(u.purchased_date || "");
      if (u.title !== undefined && String(u.title).trim()) row[1] = String(u.title).trim();
      if (u.volume_label !== undefined) row[2] = String(u.volume_label || "").trim();
      if (u.edition !== undefined) row[3] = String(u.edition || "普通版").trim() || "普通版";
      if (u.author !== undefined) row[4] = String(u.author || "").trim();
      if (u.publisher !== undefined) row[5] = normalizePublisherJs_(u.publisher);
      if (u.publish_date !== undefined) row[6] = normalizeDateJs_(u.publish_date);
      if (u.list_price !== undefined) row[7] = normalizePriceJs_(u.list_price);
      if (u.sale_price !== undefined) row[8] = normalizePriceJs_(u.sale_price);
      if (u.store !== undefined) row[9] = String(u.store || "").trim();
      if (u.url !== undefined) row[10] = String(u.url || "").trim();
      if (u.note !== undefined) row[12] = String(u.note || "").trim();
      if (u.isbn !== undefined) row[COL_ISBN] = normalizeIsbnJs_(u.isbn);
      if (u.book_key !== undefined && String(u.book_key).trim()) row[COL_KEY] = String(u.book_key).trim();
      rows[hitIdx] = row;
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
  sh.clearContents();
  sh.getRange(1, 1, 2, 3).setValues([
    ["備份時間", "版本", "JSON內容"],
    [nowStr, GAS_VERSION, jsonStr]
  ]);
  try { sh.hideSheet(); } catch (_) {}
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


function mergePurchasedBooks_(books) {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  const sheet = ensureSheet_(ss, SHEET_PURCHASED, PURCHASED_HEADERS, "#14532d");
  migrateSheetSchemaIfNeeded_(sheet, PURCHASED_HEADERS, false);

  const byKey = {};
  if (sheet.getLastRow() > 1) {
    const existing = sheet.getRange(2, 1, sheet.getLastRow() - 1, PURCHASED_HEADERS.length).getValues();
    for (let i = 0; i < existing.length; i++) {
      const row = existing[i];
      const title = String(row[1] || "").trim();
      if (!title) continue;
      row[5] = normalizePublisherJs_(row[5]);
      row[COL_ISBN] = normalizeIsbnJs_(row[COL_ISBN]);
      const key = String(row[COL_KEY] || title).trim();
      byKey[key] = row;
    }
  }

  let added = 0;
  let skipped = 0;
  for (let i = 0; i < books.length; i++) {
    const b = books[i];
    const title = String(b.title || "").trim();
    if (!title) continue;
    const key = String(b.book_key || title).trim();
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
      normalizeIsbnJs_(b.isbn || ""),
      key
    ];
    if (byKey[key]) {
      const cur = byKey[key];
      if (!cur[0] || cur[0] === "舊表匯入") {
        if (newRow[0] && newRow[0] !== "舊表匯入") cur[0] = newRow[0];
      }
      for (let colIdx = 4; colIdx <= 10; colIdx++) {
        if ((!cur[colIdx] || cur[colIdx] === "舊表匯入") && newRow[colIdx]) {
          cur[colIdx] = newRow[colIdx];
        }
      }
      if (!cur[COL_ISBN] && newRow[COL_ISBN]) cur[COL_ISBN] = newRow[COL_ISBN];
      cur[5] = normalizePublisherJs_(cur[5]);
      skipped++;
    } else {
      byKey[key] = newRow;
      added++;
    }
  }

  const allRows = [];
  for (const k in byKey) {
    allRows.push(byKey[k]);
  }
  sort15ColRows_(allRows);
  safeRewriteSheetRows_(sheet, PURCHASED_HEADERS.length, allRows, false, true);
  return { added: added, skipped: skipped, total_purchased: allRows.length };
}


function syncTrackedSeries_(seriesList) {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  const sheet = ensureSheet_(ss, SHEET_TRACKED, TRACKED_HEADERS, "#4c1d95");

  const existingPrefs = {};
  if (sheet.getLastRow() > 1) {
    const oldVals = sheet.getRange(2, 1, sheet.getLastRow() - 1, TRACKED_HEADERS.length).getValues();
    for (let i = 0; i < oldVals.length; i++) {
      const sName = String(oldVals[i][1] || "").trim();
      if (sName) {
        existingPrefs[sName] = {
          enabled: oldVals[i][0] !== false && oldVals[i][0] !== "FALSE",
          note: String(oldVals[i][7] || "")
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
    const note = s.note || (pref ? pref.note : "");
    rows.push([
      enabled,
      s.series_name || "",
      s.max_volume_label || "",
      s.sources || "",
      s.wishlist_count || 0,
      s.bought_count || 0,
      today,
      note
    ]);
  }

  rows.sort(function (a, b) { return String(a[1]).localeCompare(String(b[1])); });
  safeRewriteSheetRows_(sheet, TRACKED_HEADERS.length, rows, true, false);
  return { total_series: rows.length };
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


function lookupOnlineBooksGas_(rawQuery, originalIsbn, compareAll) {
  const q = String(rawQuery || "").trim();
  const normOrig = normalizeIsbnJs_(originalIsbn || "");
  const qIsbn = normalizeIsbnJs_(q);
  const isIsbnQuery = !!qIsbn && (qIsbn === q.replace(/[^0-9Xx]/g, "").toUpperCase());
  const fallbackQs = isIsbnQuery ? [] : buildFallbackQueriesGas_(q);
  const candidates = [];
  const seenInStore = {};

  function pushCand_(c) {
    if (!c || !c.title) return;
    const sKey = (c.store || "") + "::" + (c.isbn || c.title.toLowerCase());
    if (seenInStore[sKey]) return;
    seenInStore[sKey] = true;
    candidates.push(scoreCandidateGas_(c));
  }

  // 1. 誠品線上公開搜尋 API（查無時自動以剝雜訊關鍵字降級重搜）
  try {
    const esQs = [q].concat(fallbackQs);
    for (let qi = 0; qi < esQs.length; qi++) {
      const esUrl = "https://athena.eslite.com/api/v2/search?q=" + encodeURIComponent(esQs[qi]) + "&size=5&start=0&sell_out=0,1";
      const resp = UrlFetchApp.fetch(esUrl, {
        muteHttpExceptions: true,
        followRedirects: true,
        headers: { "User-Agent": "Mozilla/5.0 BookTracker/2.5" }
      });
      if (resp.getResponseCode() === 200) {
        const data = JSON.parse(resp.getContentText() || "{}");
        const hits = (data.hits && data.hits.hit) ? data.hits.hit : [];
        if (hits.length > 0) {
          for (let i = 0; i < hits.length; i++) {
            const f = hits[i].fields || hits[i] || {};
            const title = String(f.name || "").trim();
            if (!title) continue;
            const ve = parseVolAndEditionGas_(title);
            const author = Array.isArray(f.author) ? f.author.join(" / ") : String(f.author || "");
            let img = String(f.product_photo_url || "").trim();
            if (img && img.indexOf("http") !== 0) img = "https://s.eslite.com" + (img.charAt(0) === "/" ? "" : "/") + img;
            let purl = String(f.url || "").trim();
            if (purl && purl.indexOf("http") !== 0) purl = "https://www.eslite.com" + (purl.charAt(0) === "/" ? "" : "/") + purl;
            const lp = normalizePriceJs_(f.mprice);
            const sp = normalizePriceJs_(f.final_price || f.mprice);
            pushCand_({
              title: title,
              volume: ve.volume,
              edition: ve.edition,
              author: author,
              publisher: normalizePublisherJs_(f.manufacturer || ""),
              publish_date: normalizeDateJs_(f.manufacturer_date || ""),
              list_price: lp,
              sale_price: sp || lp,
              isbn: normalizeIsbnJs_(f.isbn || (isIsbnQuery ? normOrig : "")),
              store: "誠品線上",
              url: purl,
              image_url: img
            });
          }
          break;
        }
      }
    }
  } catch (err) {
    Logger.log("Eslite lookup error: " + err);
  }

  // 2. 金石堂搜尋（容錯輕量解析＋降級重搜）
  try {
    const ksQs = [q].concat(fallbackQs.slice(0, 2));
    for (let qi = 0; qi < ksQs.length; qi++) {
      const ksUrl = "https://www.kingstone.com.tw/search/key/" + encodeURIComponent(ksQs[qi]);
      const resp = UrlFetchApp.fetch(ksUrl, {
        muteHttpExceptions: true,
        followRedirects: true,
        headers: { "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36" }
      });
      if (resp.getResponseCode() === 200) {
        const html = resp.getContentText() || "";
        const cards = html.split(/class="displayunit"/i).slice(1, 5);
        if (cards.length > 0) {
          for (let i = 0; i < cards.length; i++) {
            const blk = cards[i];
            const mTitle = blk.match(/class="pdnamebox"[^>]*>[\s\S]*?<a[^>]+href="([^"]+)"[^>]*>([\s\S]*?)<\/a>/i);
            if (!mTitle) continue;
            const rawHref = mTitle[1];
            const title = mTitle[2].replace(/<[^>]+>/g, "").replace(/\s+/g, " ").trim();
            if (!title) continue;
            const mAu = blk.match(/class="author"[^>]*>([\s\S]*?)<\/div>/i);
            const author = mAu ? mAu[1].replace(/<[^>]+>/g, "").replace(/作者[:：]?/g, "").replace(/\s+/g, " ").trim() : "";
            const mPub = blk.match(/class="pub"[^>]*>([\s\S]*?)<\/div>/i);
            const pub = mPub ? normalizePublisherJs_(mPub[1].replace(/<[^>]+>/g, "").replace(/出版社[:：]?/g, "").trim()) : "";
            const mDate = blk.match(/(\d{4}[\/\-]\d{1,2}[\/\-]\d{1,2})/);
            const mPrice = blk.match(/class="sale_price"[^>]*>[\s\S]*?(\d{2,5})/i) || blk.match(/(\d{2,5})\s*元/);
            const mImg = blk.match(/data-src="([^"]+)"/i) || blk.match(/<img[^>]+src="(https?:\/\/[^"]+\.(?:jpg|jpeg|png|webp)[^"]*)"/i);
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
              isbn: isIsbnQuery ? normOrig : "",
              store: "金石堂",
              url: rawHref.indexOf("http") === 0 ? rawHref : ("https://www.kingstone.com.tw" + rawHref),
              image_url: mImg ? mImg[1] : ""
            });
          }
          break;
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
                  isbn: normalizeIsbnJs_(it.isbn || (isIsbnQuery ? normOrig : "")),
                  store: "金石堂",
                  url: String(it.url || ksUrl),
                  image_url: dImg
                });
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
              ksDetailHit = true;
            }
          }
          if (ksDetailHit) break;
        }
      }
    }
  } catch (err) {
    Logger.log("Kingstone lookup error: " + err);
  }

  // 2.5 國圖 ISBN 書目庫（isbn.ncl.edu.tw，涵蓋全台所有申請過 ISBN 之漫畫／輕小說／冷門絕版書）
  if (isIsbnQuery || compareAll || candidates.length < 2) {
    try {
      const nclInit = UrlFetchApp.fetch("https://isbn.ncl.edu.tw/NEW_ISBNNet/H30_SearchBooks.php?&Pfuncid=281&Pact=init4Simple", {
        muteHttpExceptions: true,
        followRedirects: true,
        headers: { "User-Agent": "Mozilla/5.0 BookTracker/" + GAS_VERSION }
      });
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
        if (nclResp.getResponseCode() === 200) {
          const nHtml = nclResp.getContentText() || "";
          const rbIdx = nHtml.indexOf("ResultBox");
          const slice = rbIdx >= 0 ? nHtml.substring(rbIdx, rbIdx + 24000) : "";
          const trMatches = slice.match(/<tr[\s\S]*?<\/tr>/gi) || [];
          let nclCnt = 0;
          for (let ti = 0; ti < trMatches.length && nclCnt < 4; ti++) {
            const tds = trMatches[ti].match(/<td[^>]*>([\s\S]*?)<\/td>/gi) || [];
            if (tds.length < 6) continue;
            const cleanTd_ = function (s) {
              return String(s || "").replace(/<[^>]+>/g, " ").replace(/&nbsp;/gi, " ").replace(/\s+/g, " ").trim();
            };
            const idxText = cleanTd_(tds[0]);
            if (!/^\d+$/.test(idxText)) continue;
            const nTitle = cleanTd_(tds[2]);
            if (!nTitle) continue;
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
      Logger.log("NCL ISBN lookup error: " + err);
    }
  }

  // 2.6 三民網路書店（sanmin.com.tw）
  if (isIsbnQuery || compareAll || candidates.length < 2) {
    try {
      const smUrl = isIsbnQuery
        ? ("https://www.sanmin.com.tw/search/index/?ct=ISBN&qu=" + encodeURIComponent(qIsbn || normOrig || q))
        : ("https://www.sanmin.com.tw/search/index/?ct=K&qu=" + encodeURIComponent(q));
      const smResp = UrlFetchApp.fetch(smUrl, {
        muteHttpExceptions: true,
        followRedirects: true,
        headers: { "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36" }
      });
      if (smResp.getResponseCode() === 200) {
        const sHtml = smResp.getContentText() || "";
        const blocks = sHtml.split(/<div\s+class=["']Info["']>/i).slice(1, 5);
        for (let bi = 0; bi < blocks.length; bi++) {
          const blk = blocks[bi];
          const mT = blk.match(/<div\s+class=["']Title["'][^>]*>[\s\S]*?<a[^>]+href=["']([^"']+)["'][^>]*>[\s\S]*?<h3[^>]*>([\s\S]*?)<\/h3>/i) ||
                     blk.match(/<a[^>]+href=["'](\/product\/index\/[^"']+)["'][^>]*>([\s\S]*?)<\/a>/i);
          if (!mT) continue;
          const href = mT[1];
          const sTitle = mT[2].replace(/<[^>]+>/g, "").replace(/\s+/g, " ").trim();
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
        }
      }
    } catch (err) {
      Logger.log("Sanmin lookup error: " + err);
    }
  }

  // 2.7 讀冊生活 TAAZE（taaze.tw，涵蓋大量新書與二手絕版書目）
  if (isIsbnQuery || compareAll || candidates.length < 2) {
    try {
      const tzUrl = "https://www.taaze.tw/rwd_searchResult.html?keyType%5B%5D=0&keyword%5B%5D=" + encodeURIComponent(isIsbnQuery ? (qIsbn || normOrig || q) : q);
      const tzResp = UrlFetchApp.fetch(tzUrl, {
        muteHttpExceptions: true,
        followRedirects: true,
        validateHttpsCertificates: false,
        headers: { "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36" }
      });
      if (tzResp.getResponseCode() === 200) {
        const tHtml = tzResp.getContentText() || "";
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
        }
      }
    } catch (err) {
      Logger.log("Taaze lookup error: " + err);
    }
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
  const cands = lookupOnlineBooksGas_(kw, originalIsbn || "", true);
  return {
    ok: true,
    candidates: cands,
    online_book: cands.length ? cands[0] : null
  };
}


function mobileMarkPurchased(sheetName, rowIndex) {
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

  if (sheetName === SHEET_EBOOK_WISHLIST) {
    const noteStr = String(rowValues[12] || "").trim();
    if (noteStr.indexOf("電子書") < 0) {
      rowValues[12] = noteStr ? ("[電子書] " + noteStr) : "[電子書]";
    }
  }
  const today = Utilities.formatDate(new Date(), Session.getScriptTimeZone(), "yyyy-MM-dd");
  const purchasedRow = [today].concat(rowValues.slice(1));
  purchasedSheet.appendRow(purchasedRow);
  sheet.deleteRow(rowIndex);
  sortPurchasedSheet_();
  const rev = bumpSheetRevision_();
  return { ok: true, title: title, purchased_date: today, revision: rev };
}


function mobileQuickAddBook(bookObj, destMode) {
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
  const store = String(b.store || "手機現場核對").trim();
  const url = String(b.url || "").trim();
  let note = String(b.note || "").trim();

  if (mode === "wishlist_auto") {
    const isPhys = isPhysicalPublisherJs_(cleanPub, DEFAULT_PHYSICAL_PUBLISHERS);
    const targetName = isPhys ? SHEET_WISHLIST : SHEET_EBOOK_WISHLIST;
    const sheet = ensureSheet_(ss, targetName, WISHLIST_HEADERS, isPhys ? "#1e3a8a" : "#0f766e");
    migrateSheetSchemaIfNeeded_(sheet, WISHLIST_HEADERS, true);
    if (!note) note = "手機手動／掃碼加入";
    const row = [
      false, t, vol, ed, author, cleanPub, cleanDate,
      cleanLp, cleanSp, store, url, today, note, cleanIsbn, t
    ];
    sheet.appendRow(row);
    const lastR = sheet.getLastRow();
    apply15ColFormats_(sheet, lastR - 1, false);
    sheet.getRange(lastR, 1).insertCheckboxes();
    sortWishlistSheetByName_(targetName);
    const revW = bumpSheetRevision_();
    return { ok: true, title: t, isbn: cleanIsbn, destination: targetName, revision: revW };
  }

  const purchasedSheet = ensureSheet_(ss, SHEET_PURCHASED, PURCHASED_HEADERS, "#14532d");
  migrateSheetSchemaIfNeeded_(purchasedSheet, PURCHASED_HEADERS, false);
  if (mode === "purchased_ebook") {
    if (note.indexOf("電子書") < 0) note = note ? ("[電子書] " + note) : "[電子書] 手機手動／掃碼登記";
  } else if (!note) {
    note = "手機手動／掃碼登記";
  }
  const pRow = [
    today, t, vol, ed, author, cleanPub, cleanDate,
    cleanLp, cleanSp, store, url, today, note, cleanIsbn, t
  ];
  purchasedSheet.appendRow(pRow);
  apply15ColFormats_(purchasedSheet, purchasedSheet.getLastRow() - 1, true);
  sortPurchasedSheet_();
  const revP = bumpSheetRevision_();
  const destLabel = (mode === "purchased_ebook") ? "已購買清單(新)（電子書）" : "已購買清單(新)（實體書）";
  return { ok: true, title: t, isbn: cleanIsbn, purchased_date: today, destination: destLabel, revision: revP };
}


function mobileQuickAddPurchased(title, isbn, publisher, price) {
  return mobileQuickAddBook({
    title: title, isbn: isbn, publisher: publisher, list_price: price, sale_price: price
  }, "purchased_physical");
}


/**
 * 手機端讀取「實體待購買清單」「電子書待購買清單」與「已購買清單(新)」索引（購物籃試算＋展場離線快取）
 */
function mobileGetWishlists() {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  function readWl_(sheetName) {
    const sh = ss.getSheetByName(sheetName);
    if (!sh || sh.getLastRow() <= 1) return [];
    const rows = rowsToObjectsDynamic_(sh);
    return rows.map(function (r) {
      return {
        sheet: sheetName,
        row: r._row,
        book_key: String(r["辨識鍵"] || r["書名"] || "").trim(),
        title: String(r["書名"] || "").trim(),
        volume: String(r["集數"] || "").trim(),
        edition: String(r["版本"] || "普通版").trim(),
        publisher: normalizePublisherJs_(r["出版社"] || ""),
        author: String(r["作者"] || "").trim(),
        publish_date: normalizeDateJs_(r["出版日"] || ""),
        list_price: normalizePriceJs_(r["定價"]) || 0,
        sale_price: normalizePriceJs_(r["優惠價"]) || normalizePriceJs_(r["定價"]) || 0,
        isbn: normalizeIsbnJs_(r["ISBN"] || "")
      };
    }).filter(function (x) { return !!x.title; });
  }
  function readPur_() {
    const out = [];
    const seenTitle = {};
    const sh = ss.getSheetByName(SHEET_PURCHASED);
    if (sh && sh.getLastRow() > 1) {
      const rows = rowsToObjectsDynamic_(sh);
      for (let i = 0; i < rows.length; i++) {
        const r = rows[i];
        const t = String(r["書名"] || "").trim();
        if (!t) continue;
        seenTitle[t.toLowerCase()] = true;
        out.push({
          sheet: SHEET_PURCHASED,
          title: t,
          volume: String(r["集數"] || "").trim(),
          edition: String(r["版本"] || "普通版").trim(),
          author: String(r["作者"] || "").trim(),
          publisher: normalizePublisherJs_(r["出版社"] || ""),
          publish_date: normalizeDateJs_(r["出版日"] || ""),
          sale_price: normalizePriceJs_(r["優惠價"]) || normalizePriceJs_(r["定價"]) || 0,
          date: normalizeDateJs_(r["購買日期"] || "") || String(r["購買日期"] || "").trim(),
          isbn: normalizeIsbnJs_(r["ISBN"] || ""),
          note: String(r["備註"] || "").trim()
        });
      }
    }
    const sLeg = ss.getSheetByName(LEGACY_BOUGHT_SHEET);
    if (sLeg && sLeg.getLastRow() > 1) {
      const vals = sLeg.getRange(2, 1, sLeg.getLastRow() - 1, Math.min(3, sLeg.getLastColumn())).getValues();
      for (let i = 0; i < vals.length; i++) {
        const t = String(vals[i][0] || "").trim();
        if (!t || seenTitle[t.toLowerCase()]) continue;
        seenTitle[t.toLowerCase()] = true;
        out.push({
          sheet: LEGACY_BOUGHT_SHEET,
          title: t,
          volume: "",
          edition: "",
          author: "",
          publisher: vals[i][1] ? normalizePublisherJs_(vals[i][1]) : "",
          publish_date: "",
          sale_price: 0,
          date: vals[i][2] ? normalizeDateJs_(vals[i][2]) : "舊表紀錄",
          isbn: "",
          note: "舊表紀錄"
        });
      }
    }
    return out;
  }
  return {
    ok: true,
    unchanged: false,
    version: GAS_VERSION,
    revision: getSheetRevision_(),
    synced_at: Utilities.formatDate(new Date(), Session.getScriptTimeZone() || "Asia/Taipei", "yyyy-MM-dd HH:mm"),
    physical: readWl_(SHEET_WISHLIST),
    ebook: readWl_(SHEET_EBOOK_WISHLIST),
    purchased: readPur_()
  };
}


/**
 * v3.0.2：輕量雲端版本戳同步 — 若雲端版本與手機本機版本一致則不讀任何分頁，直接回傳 unchanged: true（省時省配額）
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
      checked_at: Utilities.formatDate(new Date(), Session.getScriptTimeZone() || "Asia/Taipei", "yyyy-MM-dd HH:mm")
    };
  }
  return mobileGetWishlists();
}


/**
 * 手機端購物籃批次將已勾選待購書籍轉入「已購買清單(新)」
 */
function mobileBatchTransferPurchased(items) {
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
  }
  return { ok: true, transferred: total, revision: rev };
}


function buildMobileScannerHtml_() {
  return [
    "<!DOCTYPE html><html lang='zh-Hant'><head><meta charset='UTF-8'/><meta name='viewport' content='width=device-width,initial-scale=1'/>",
    "<style>",
    "*{box-sizing:border-box}body{margin:0;padding:12px 12px 92px;background:#0f172a;color:#f8fafc;font-family:'Microsoft JhengHei',system-ui,sans-serif}",
    ".card{background:#1e293b;border:1px solid #334155;border-radius:14px;padding:13px;margin-bottom:11px}",
    "h1{margin:0 0 4px;font-size:1.1rem;color:#93c5fd}p.sub{margin:0 0 8px;font-size:.76rem;color:#94a3b8}",
    ".mtabs{display:flex;gap:5px;margin-bottom:9px}.mtab{flex:1;min-width:0;padding:8px 3px;border-radius:10px;border:1px solid #475569;background:#0b1220;color:#cbd5e1;font-size:.77rem;font-weight:800;cursor:pointer;text-align:center}",
    ".mtab.on{background:#2563eb;border-color:#60a5fa;color:#fff}",
    "input,select{width:100%;padding:9px 11px;border-radius:9px;border:1px solid #475569;background:#0b1220;color:#fff;font-size:.92rem;margin-bottom:7px}",
    "label.flbl{display:block;font-size:.75rem;color:#93c5fd;font-weight:700;margin-bottom:3px}",
    ".row{display:flex;gap:7px}.col{flex:1;min-width:0}",
    ".btn{flex:1;min-width:0;padding:10px 7px;border:none;border-radius:10px;font-size:.83rem;font-weight:700;cursor:pointer;color:#fff;position:relative;overflow:hidden;text-align:center}",
    ".btn-sm{padding:6px 8px;font-size:.76rem;border-radius:8px;flex:none}",
    ".btn-blue{background:#2563eb}.btn-green{background:#16a34a}.btn-teal{background:#0f766e}.btn-amber{background:#d97706}.btn-purple{background:#7c3aed}.btn-gray{background:#475569}",
    ".file-overlay{position:absolute;inset:0;width:100%;height:100%;opacity:.001;cursor:pointer;font-size:40px}",
    "#previewImg{max-width:100%;max-height:130px;border-radius:8px;margin-top:8px;display:none;border:1px solid #475569}",
    ".res-box{border-radius:12px;padding:12px;margin-top:10px}.res-red{background:rgba(153,27,27,.45);border:2px solid #ef4444}",
    ".res-amber{background:rgba(146,64,14,.42);border:2px solid #f59e0b}.res-green{background:rgba(20,83,45,.42);border:2px solid #22c55e}",
    ".res-blue{background:rgba(30,58,138,.45);border:2px solid #3b82f6}",
    ".item{background:rgba(15,23,42,.78);border:1px solid #475569;border-radius:10px;padding:10px;margin-top:8px}",
    ".item > strong{display:block;font-size:.94rem;margin-bottom:4px}.meta{font-size:.79rem;color:#cbd5e1;margin-bottom:6px;line-height:1.45}",
    ".cover-row{display:flex;gap:9px;align-items:flex-start;margin-bottom:8px}",
    ".cover-img{width:68px;height:96px;object-fit:cover;border-radius:7px;border:1px solid #475569;flex-shrink:0;background:#0f172a}",
    ".chips{display:flex;flex-wrap:wrap;gap:4px;margin:-3px 0 8px}",
    ".chip{padding:3px 8px;border-radius:999px;font-size:.72rem;font-weight:700;background:#1e293b;color:#cbd5e1;border:1px solid #475569;cursor:pointer}",
    ".cmp-list{display:flex;flex-direction:column;gap:7px;max-height:240px;overflow-y:auto;margin:7px 0 10px}",
    ".cmp-card{background:#0b1220;border:1px solid #334155;border-radius:9px;padding:8px;font-size:.78rem}",
    ".cmp-card.on{border-color:#22c55e}",
    ".bdg{display:inline-block;padding:1px 6px;border-radius:999px;font-size:.69rem;font-weight:700;margin-right:4px;margin-top:2px}",
    ".bdg-b{background:#1d4ed8;color:#fff}.bdg-g{background:#15803d;color:#fff}.bdg-a{background:#b45309;color:#fff}.bdg-p{background:#6d28d9;color:#fff}.bdg-t{background:#0f766e;color:#fff}.bdg-r{background:#b91c1c;color:#fff}.bdg-s{background:#334155;color:#cbd5e1}",
    ".ftags{display:flex;flex-wrap:wrap;gap:3px;margin:4px 0 6px;font-size:.69rem}",
    ".fok{padding:1px 4px;border-radius:4px;background:rgba(22,163,74,.25);color:#86efac}.fno{padding:1px 4px;border-radius:4px;background:rgba(71,85,105,.38);color:#94a3b8}",
    ".stack{display:flex;flex-direction:column;gap:7px;margin-top:9px}",
    ".chk-lbl{display:flex;align-items:center;gap:6px;font-size:.78rem;color:#fde68a;margin:4px 0 8px}",
    ".chk-lbl input{width:auto;margin:0}",
    ".wl-card{display:flex;gap:9px;align-items:flex-start;background:#0b1220;border:1px solid #334155;border-radius:10px;padding:9px;margin-bottom:7px;cursor:pointer}",
    ".wl-card.unrel{opacity:.72;border-style:dashed;border-color:#818cf8;background:rgba(30,27,75,.36)}",
    ".wl-card.picked{border-style:solid;border-color:#22c55e;background:rgba(20,83,45,.32);opacity:1}",
    ".wl-card input{width:19px;height:19px;margin:2px 0 0;flex-shrink:0}",
    ".pur-card{background:#0b1220;border:1px solid #334155;border-radius:10px;padding:9px 10px;margin-bottom:7px}",
    ".pur-card.lent{border-color:#a855f7;background:rgba(88,28,135,.22)}",
    ".wl-sec-hdr{font-size:.76rem;font-weight:800;color:#93c5fd;padding:6px 9px;margin:8px 0 6px;border-radius:8px;background:rgba(30,58,138,.32);border:1px solid rgba(96,165,250,.35)}",
    ".wl-sec-hdr.unrel{color:#c7d2fe;background:rgba(49,46,129,.35);border-color:rgba(129,140,248,.4)}",
    ".mrel-row{display:flex;gap:4px;margin-bottom:6px}",
    ".mrel-btn{flex:1;min-width:0;padding:6px 2px;border-radius:999px;border:1px solid #475569;background:#0b1220;color:#94a3b8;font-size:.71rem;font-weight:800;cursor:pointer;text-align:center}",
    ".mrel-btn.on-rel{background:rgba(22,163,74,.28);border-color:#22c55e;color:#bbf7d0}",
    ".mrel-btn.on-unrel{background:rgba(99,102,241,.3);border-color:#818cf8;color:#e0e7ff}",
    ".mrel-btn.on-all{background:rgba(37,99,235,.3);border-color:#60a5fa;color:#dbeafe}",
    ".mrel-btn.on-lent{background:rgba(168,85,247,.32);border-color:#c084fc;color:#f3e8ff}",
    ".search-bar-row{display:flex;gap:6px;align-items:center;margin-bottom:5px}",
    ".search-bar-row input{margin-bottom:0;flex:1;min-width:0}",
    ".scan-mini{flex:0 0 auto;padding:8px 10px;border-radius:9px;background:#d97706;color:#fff;font-size:.82rem;font-weight:800;position:relative;overflow:hidden;cursor:pointer;white-space:nowrap}",
    ".basket-bar{position:fixed;left:0;right:0;bottom:0;background:rgba(15,23,42,.97);border-top:2px solid #22c55e;padding:9px 12px;display:none;align-items:center;justify-content:space-between;gap:8px;z-index:50}",
    "</style>",
    "<script src='https://cdn.jsdelivr.net/npm/zxing-wasm@2.2.4/dist/iife/reader/index.js'></script>",
    "</head><body>",
    "<div class='card' style='padding-bottom:10px;'>",
    "<h1>📚 BookTracker 手機查書 v" + GAS_VERSION + "</h1>",
    "<p class='sub'>⚡ 純本機表單零消耗查詢（條碼／模糊書名）＋ 購物籃 ＋ 已購買總表 ＋ 會場錄入</p>",
    "<div id='offlineBar' style='display:flex;align-items:center;justify-content:space-between;gap:6px;padding:5px 8px;margin-bottom:8px;border-radius:8px;background:#0b1220;border:1px solid #334155;font-size:.72rem;color:#93c5fd;'>",
    "<span id='offlineStatus'>☁️ 正在檢查本機表單快取...</span>",
    "<button type='button' class='btn btn-sm btn-gray' style='padding:4px 8px;font-size:.7rem;' onclick='syncOfflineCache(true,null,false)'>🔄 檢查更新</button>",
    "</div>",
    "<div class='mtabs'>",
    "<button type='button' id='mtab-scan' class='mtab on' onclick=\"switchMobileTab('scan')\">🔍 查書／掃碼</button>",
    "<button type='button' id='mtab-wl' class='mtab' onclick=\"switchMobileTab('wl')\">🛒 待購買清單</button>",
    "<button type='button' id='mtab-pur' class='mtab' onclick=\"switchMobileTab('pur')\">📚 已購買清單</button>",
    "</div>",
    "<div id='m-scan-controls'>",
    "<input id='q' type='text' placeholder='輸入條碼 ISBN/471、書名（支援跳字如 天使 12）或作者...' autocomplete='off'/>",
    "<div class='row' style='margin-bottom:7px;'>",
    "<button type='button' class='btn btn-blue' onclick='doSearch()'>⚡ 純查表單（0 消耗）</button>",
    "<button type='button' class='btn btn-green' onclick='doSmartSearch()'>🌐 查無即搜外部</button>",
    "</div>",
    "<div class='row' style='margin-bottom:7px;'>",
    "<label class='btn btn-amber' style='margin:0;'>📷 拍照掃條碼<input class='file-overlay' type='file' accept='image/*' capture='environment' onchange=\"onPhotoPicked(event,'main')\"/></label>",
    "<label class='btn btn-purple' style='margin:0;'>🖼️ 相簿選照片<input class='file-overlay' type='file' accept='image/*' onchange=\"onPhotoPicked(event,'main')\"/></label>",
    "</div>",
    "<button type='button' class='btn btn-teal' style='width:100%;margin-bottom:6px;' onclick='openManualForm()'>✍️ 手動錄入（會場／同人／無條碼）</button>",
    "<label class='chk-lbl' style='margin:0 0 2px;color:#cbd5e1;font-size:.74rem;'><input type='checkbox' id='chk-auto-ext' onchange='saveAutoExtPref()'/> 掃碼查無表單時自動搜外部（預設關閉＝0 外部消耗）</label>",
    "<img id='previewImg' alt=''/>",
    "</div>",
    "<div id='m-wl-controls' style='display:none;'>",
    "<div class='row' style='margin-bottom:6px;'>",
    "<button type='button' id='mwl-phys' class='btn btn-sm btn-blue' style='flex:1' onclick=\"setMobileWlKind('physical')\">📦 實體待購</button>",
    "<button type='button' id='mwl-ebook' class='btn btn-sm btn-gray' style='flex:1' onclick=\"setMobileWlKind('ebook')\">📱 電子書待購</button>",
    "</div>",
    "<div class='mrel-row'>",
    "<button type='button' id='mrel-released' class='mrel-btn on-rel' onclick=\"setMobileRelMode('released')\">✅ 已發售</button>",
    "<button type='button' id='mrel-unreleased' class='mrel-btn' onclick=\"setMobileRelMode('unreleased')\">⏳ 未發售</button>",
    "<button type='button' id='mrel-all' class='mrel-btn' onclick=\"setMobileRelMode('all')\">📋 全部(分區)</button>",
    "</div>",
    "<div class='search-bar-row'>",
    "<input id='mwl-q' type='text' placeholder='篩選書名／條碼／作者／出版社（0 消耗）...' oninput='renderMobileWishlists()'/>",
    "<label class='scan-mini' title='掃碼篩選待購'>📷 掃碼<input class='file-overlay' type='file' accept='image/*' capture='environment' onchange=\"onPhotoPicked(event,'wl')\"/></label>",
    "</div>",
    "<div id='mwl-summary' style='font-size:.75rem;color:#93c5fd;'></div>",
    "</div>",
    "<div id='m-pur-controls' style='display:none;'>",
    "<div class='mrel-row'>",
    "<button type='button' id='mpur-all' class='mrel-btn on-all' onclick=\"setMobilePurKind('all')\">📚 全部</button>",
    "<button type='button' id='mpur-phys' class='mrel-btn' onclick=\"setMobilePurKind('physical')\">📦 實體</button>",
    "<button type='button' id='mpur-ebook' class='mrel-btn' onclick=\"setMobilePurKind('ebook')\">📱 電子</button>",
    "<button type='button' id='mpur-lent' class='mrel-btn' onclick=\"setMobilePurKind('lent')\">🤝 借出中</button>",
    "</div>",
    "<div class='search-bar-row'>",
    "<input id='mpur-q' type='text' placeholder='篩選書名／條碼／作者／書櫃／借閱人（0 消耗）...' oninput='resetPurLimitAndRender()'/>",
    "<label class='scan-mini' title='掃碼查已購'>📷 掃碼<input class='file-overlay' type='file' accept='image/*' capture='environment' onchange=\"onPhotoPicked(event,'pur')\"/></label>",
    "</div>",
    "<div id='mpur-summary' style='font-size:.75rem;color:#86efac;'></div>",
    "</div>",
    "<div id='scanMsg' style='font-size:.79rem;color:#fde68a;margin-top:7px;display:none;'></div>",
    "</div>",
    "<div id='out'></div>",
    "<div id='mwl-list' style='display:none;'></div>",
    "<div id='mpur-list' style='display:none;'></div>",
    "<div id='basketBar' class='basket-bar'>",
    "<div><strong id='basketCnt' style='font-size:.88rem;color:#86efac;'>已勾 0 本</strong><div id='basketSum' style='font-size:.76rem;color:#fde68a;'>預估總額 $0</div></div>",
    "<button type='button' class='btn btn-green btn-sm' style='padding:9px 12px;' onclick='commitMobileBasket()'>✅ 結帳轉入已購買</button>",
    "</div>",
    "<script>",
    "let _onlineCands=[]; let _origIsbn=''; let _selIdx=-1; let _lastBook=null;",
    "let _mTab='scan'; let _wlData={physical:[],ebook:[]}; let _purData=[]; let _wlKind='physical'; let _wlRelMode='released'; let _purKind='all'; let _purLimit=100; let _basket={};",
    "const OFFLINE_KEY='bt_mobile_offline_v3'; const AUTO_EXT_KEY='bt_mobile_auto_ext_v1'; const CACHE_TTL_MS=30*60*1000;",
    "let _offlineSnap=null; let _isSyncing=false;",
    "try{_offlineSnap=JSON.parse(localStorage.getItem(OFFLINE_KEY)||'null');}catch(_){}",
    "function saveAutoExtPref(){try{const el=document.getElementById('chk-auto-ext');if(el)localStorage.setItem(AUTO_EXT_KEY,el.checked?'1':'0');}catch(_){}}",
    "try{const el=document.getElementById('chk-auto-ext');if(el&&localStorage.getItem(AUTO_EXT_KEY)==='1')el.checked=true;}catch(_){}",
    "function _mTodayStr(){const d=new Date();return d.getFullYear()+'-'+String(d.getMonth()+1).padStart(2,'0')+'-'+String(d.getDate()).padStart(2,'0');}",
    "function _mIsUnreleased(dt){const s=String(dt||'').trim().slice(0,10);return /^\\d{4}-\\d{2}-\\d{2}$/.test(s) && s>_mTodayStr();}",
    "function esc(s){return String(s||'').replace(/[&<>\"']/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','\"':'&quot;',\"'\":'&#39;'}[c];});}",
    "function setScanMsg(t){const el=document.getElementById('scanMsg');el.textContent=t||'';el.style.display=t?'block':'none';}",
    "function setChip(id,v){const el=document.getElementById(id);if(el)el.value=v;}",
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
    "  if(tokens.length>1){",
    "    return tokens.every(function(tk){const tn=_normFuzzy(tk); return hl.indexOf(tk)>=0 || (tn && hn.indexOf(tn)>=0);});",
    "  }",
    "  const qn=_normFuzzy(q); if(!qn)return false;",
    "  if(hn.indexOf(qn)>=0)return true;",
    "  if(qn.length>=2){",
    "    let qi=0; for(let hi=0;hi<hn.length&&qi<qn.length;hi++){if(hn[hi]===qn[qi])qi++;}",
    "    if(qi===qn.length)return true;",
    "  }",
    "  return false;",
    "}",
    "function parseNoteTags(note){",
    "  const s=String(note||'');",
    "  const isEbook=s.indexOf('[電子書]')>=0;",
    "  const mLoan=s.match(/\\[借出:([^|\\]]+)\\|([^\\]]*)\\]/);",
    "  const mRead=s.match(/\\[(未看|閱讀中|已讀)\\]/);",
    "  const mStar=s.match(/\\[★([1-5])\\]/);",
    "  const mLoc=s.match(/\\[櫃:([^\\]]+)\\]/);",
    "  const mCond=s.match(/\\[書況:([^\\]]+)\\]/);",
    "  let daysLent=0;",
    "  if(mLoan&&/^\\d{4}-\\d{2}-\\d{2}/.test(mLoan[2])){",
    "    const d1=new Date(mLoan[2].slice(0,10)+'T00:00:00'), d2=new Date(_mTodayStr()+'T00:00:00');",
    "    if(!isNaN(d1.getTime()))daysLent=Math.floor((d2-d1)/86400000);",
    "  }",
    "  return {isEbook:isEbook,loan:mLoan?{who:mLoan[1],date:mLoan[2],days:daysLent}:null,read:mRead?mRead[1]:'',star:mStar?Number(mStar[1]):0,loc:mLoc?mLoc[1]:'',cond:mCond?mCond[1]:''};",
    "}",
    "function applySnapToMem(snap){",
    "  if(!snap)return;",
    "  _wlData={physical:snap.physical||[],ebook:snap.ebook||[]};",
    "  _purData=snap.purchased||[];",
    "}",
    "function updateOfflineBar(modeText){",
    "  const el=document.getElementById('offlineStatus'); if(!el)return;",
    "  if(modeText){el.textContent=modeText; return;}",
    "  if(_offlineSnap){",
    "    const pCnt=(_offlineSnap.purchased||[]).length;",
    "    const wCnt=(_offlineSnap.physical||[]).length+(_offlineSnap.ebook||[]).length;",
    "    const revTxt=_offlineSnap.revision?(' v#'+_offlineSnap.revision):'';",
    "    const pre=navigator.onLine?'⚡ 零消耗快取':'✈️ 離線快查';",
    "    el.textContent=pre+revTxt+'｜已購 '+pCnt+'・待購 '+wCnt+'（'+(_offlineSnap.synced_at||'')+'）';",
    "  }else{el.textContent=navigator.onLine?'☁️ 尚未建立表單快取，請按右側檢查更新':'✈️ 離線模式（尚無快取）';}",
    "}",
    "function saveOfflineSnap(r){",
    "  if(!r||!r.ok)return;",
    "  _offlineSnap={revision:Number(r.revision||1),synced_at:r.synced_at||_mTodayStr(),synced_ts:Date.now(),physical:r.physical||[],ebook:r.ebook||[],purchased:r.purchased||[]};",
    "  applySnapToMem(_offlineSnap);",
    "  try{localStorage.setItem(OFFLINE_KEY,JSON.stringify(_offlineSnap));}catch(_){}",
    "  updateOfflineBar();",
    "}",
    "function persistMemSnap(newRev){",
    "  if(!_offlineSnap)_offlineSnap={revision:1,synced_at:_mTodayStr(),synced_ts:Date.now()};",
    "  if(newRev)_offlineSnap.revision=Number(newRev);",
    "  _offlineSnap.physical=_wlData.physical||[];",
    "  _offlineSnap.ebook=_wlData.ebook||[];",
    "  _offlineSnap.purchased=_purData||[];",
    "  try{localStorage.setItem(OFFLINE_KEY,JSON.stringify(_offlineSnap));}catch(_){}",
    "  updateOfflineBar();",
    "}",
    "function syncOfflineCache(showAlert, onDone, forceFull){",
    "  if(_isSyncing)return; _isSyncing=true;",
    "  const localRev=(_offlineSnap&&_offlineSnap.revision)?Number(_offlineSnap.revision):0;",
    "  updateOfflineBar(forceFull?'⏳ 強制同步試算表全書單...':'⏳ 檢查雲端版本戳（無變動不重讀表單）...');",
    "  google.script.run.withSuccessHandler(function(r){",
    "    _isSyncing=false;",
    "    if(r&&r.ok&&r.unchanged){",
    "      if(_offlineSnap){_offlineSnap.synced_ts=Date.now(); try{localStorage.setItem(OFFLINE_KEY,JSON.stringify(_offlineSnap));}catch(_){}}",
    "      updateOfflineBar();",
    "      if(typeof onDone==='function')onDone(true);",
    "      if(showAlert)alert('✅ 雲端表單無新變動（版本 v#'+(r.revision||localRev)+'），已沿用本機快取（0 全表讀取）！');",
    "      return;",
    "    }",
    "    if(r&&r.ok){",
    "      saveOfflineSnap(r);",
    "      if(_mTab==='wl')renderMobileWishlists();",
    "      if(_mTab==='pur')renderMobilePurchased();",
    "      if(typeof onDone==='function')onDone(true);",
    "      if(showAlert)alert('✅ 偵測到雲端更新（v#'+(r.revision||1)+'），已同步最新表單！（已購 '+_purData.length+' 本／待購 '+(_wlData.physical.length+_wlData.ebook.length)+' 本）');",
    "    }else{updateOfflineBar('⚠️ 同步失敗，繼續使用現有快取'); if(typeof onDone==='function')onDone(false);}",
    "  }).withFailureHandler(function(){",
    "    _isSyncing=false;",
    "    updateOfflineBar(_offlineSnap?'✈️ 離線快查模式（改用本機快取）':'❌ 連線失敗且尚無快取');",
    "    if(typeof onDone==='function')onDone(false);",
    "  }).mobileCheckAndSync(localRev, !!forceFull);",
    "}",
    "function localLookup(q){",
    "  const ql=String(q||'').trim();",
    "  const qd=ql.toLowerCase().replace(/[^0-9x]/g,'');",
    "  const isIsbn=(qd.length===13||qd.length===10);",
    "  const hitItem=function(b){",
    "    const hay=[b.title,b.author,b.publisher,b.isbn,b.note].join(' ');",
    "    return localFuzzyHit(ql, hay, b.isbn);",
    "  };",
    "  const pur=(_purData||[]).filter(hitItem).slice(0,25);",
    "  const wl=(_wlData.physical||[]).concat(_wlData.ebook||[]).filter(hitItem).slice(0,25);",
    "  return {ok:true,local_only:true,offline:!navigator.onLine,query:ql,isbn:isIsbn?qd:'',purchased:pur,wishlist:wl};",
    "}",
    "if(_offlineSnap){applySnapToMem(_offlineSnap);}",
    "updateOfflineBar();",
    "const _needInitialSync=!_offlineSnap || !(_offlineSnap.synced_ts) || ((Date.now()-_offlineSnap.synced_ts)>CACHE_TTL_MS);",
    "if(navigator.onLine && _needInitialSync){setTimeout(function(){syncOfflineCache(false);},350);}",
    "function setMobileRelMode(m){_wlRelMode=m; renderMobileWishlists();}",
    "function setMobilePurKind(k){_purKind=k; _purLimit=100; renderMobilePurchased();}",
    "function resetPurLimitAndRender(){_purLimit=100; renderMobilePurchased();}",
    "function switchMobileTab(t){",
    "  _mTab=t;",
    "  document.getElementById('mtab-scan').className='mtab'+(t==='scan'?' on':'');",
    "  document.getElementById('mtab-wl').className='mtab'+(t==='wl'?' on':'');",
    "  document.getElementById('mtab-pur').className='mtab'+(t==='pur'?' on':'');",
    "  document.getElementById('m-scan-controls').style.display=(t==='scan')?'block':'none';",
    "  document.getElementById('out').style.display=(t==='scan')?'block':'none';",
    "  document.getElementById('m-wl-controls').style.display=(t==='wl')?'block':'none';",
    "  document.getElementById('mwl-list').style.display=(t==='wl')?'block':'none';",
    "  document.getElementById('m-pur-controls').style.display=(t==='pur')?'block':'none';",
    "  document.getElementById('mpur-list').style.display=(t==='pur')?'block':'none';",
    "  updateBasketBar();",
    "  if(t==='wl'){if(!_offlineSnap&&navigator.onLine)syncOfflineCache(false); else renderMobileWishlists();}",
    "  if(t==='pur'){if(!_offlineSnap&&navigator.onLine)syncOfflineCache(false); else renderMobilePurchased();}",
    "}",
    "function setMobileWlKind(k){",
    "  _wlKind=k;",
    "  document.getElementById('mwl-phys').className='btn btn-sm '+(k==='physical'?'btn-blue':'btn-gray');",
    "  document.getElementById('mwl-ebook').className='btn btn-sm '+(k==='ebook'?'btn-teal':'btn-gray');",
    "  renderMobileWishlists();",
    "}",
    "function toggleBasketItem(uid,encItem){",
    "  if(_basket[uid])delete _basket[uid]; else _basket[uid]=JSON.parse(decodeURIComponent(encItem));",
    "  renderMobileWishlists();",
    "}",
    "function updateBasketBar(){",
    "  const keys=Object.keys(_basket);",
    "  const bar=document.getElementById('basketBar');",
    "  if(_mTab!=='wl'||!keys.length){bar.style.display='none';return;}",
    "  let sum=0; keys.forEach(function(k){sum+=Number(_basket[k].sale_price||0);});",
    "  document.getElementById('basketCnt').textContent='🛍️ 購物籃已拿 '+keys.length+' 本';",
    "  document.getElementById('basketSum').textContent='預估總金額 NT$'+sum.toLocaleString();",
    "  bar.style.display='flex';",
    "}",
    "function renderMobileWishlists(){",
    "  const kw=(document.getElementById('mwl-q').value||'').trim();",
    "  const pLen=_wlData.physical.length, eLen=_wlData.ebook.length;",
    "  document.getElementById('mwl-phys').textContent='📦 實體待購 ('+pLen+')';",
    "  document.getElementById('mwl-ebook').textContent='📱 電子書待購 ('+eLen+')';",
    "  const src=(_wlKind==='ebook')?_wlData.ebook:_wlData.physical;",
    "  const kwList=src.filter(function(x){return localFuzzyHit(kw,[x.title,x.publisher,x.author,x.isbn].join(' '),x.isbn);});",
    "  const todayStr=_mTodayStr();",
    "  const relList=kwList.filter(function(x){return !_mIsUnreleased(x.publish_date);});",
    "  const unrelList=kwList.filter(function(x){return _mIsUnreleased(x.publish_date);}).sort(function(a,b){return String(a.publish_date||'').localeCompare(String(b.publish_date||''));});",
    "  document.getElementById('mrel-released').textContent='✅ 已發售 ('+relList.length+')';",
    "  document.getElementById('mrel-released').className='mrel-btn'+(_wlRelMode==='released'?' on-rel':'');",
    "  document.getElementById('mrel-unreleased').textContent='⏳ 未發售 ('+unrelList.length+')';",
    "  document.getElementById('mrel-unreleased').className='mrel-btn'+(_wlRelMode==='unreleased'?' on-unrel':'');",
    "  document.getElementById('mrel-all').textContent='📋 全部 ('+kwList.length+')';",
    "  document.getElementById('mrel-all').className='mrel-btn'+(_wlRelMode==='all'?' on-all':'');",
    "  let relSum=0, unrelSum=0;",
    "  relList.forEach(function(x){relSum+=Number(x.sale_price||0);});",
    "  unrelList.forEach(function(x){unrelSum+=Number(x.sale_price||0);});",
    "  document.getElementById('mwl-summary').textContent='✅ 已發售 $'+relSum.toLocaleString()+'（'+relList.length+'本）｜ ⏳ 未發售 $'+unrelSum.toLocaleString()+'（'+unrelList.length+'本）';",
    "  function cardHtml(x){",
    "    const uid=x.sheet+'::'+x.book_key; const on=!!_basket[uid];",
    "    const isUnrel=_mIsUnreleased(x.publish_date);",
    "    const isToday=(String(x.publish_date||'').slice(0,10)===todayStr);",
    "    const tag=isUnrel?\" <span class='bdg bdg-p'>⏳ 未發售(\"+esc(String(x.publish_date).slice(5))+\")</span>\":(isToday?\" <span class='bdg bdg-a'>🔥 今日發售</span>\":\"\");",
    "    const enc=encodeURIComponent(JSON.stringify(x));",
    "    return \"<div class='wl-card \"+(isUnrel?'unrel ':'')+(on?'picked':'')+\"' onclick=\\\"toggleBasketItem('\"+esc(uid).replace(/'/g,\"\\\\'\")+\"','\"+enc+\"')\\\"><input type='checkbox' \"+(on?'checked':'')+\" onclick='event.stopPropagation();toggleBasketItem(\\\"\"+esc(uid).replace(/'/g,\"\\\\'\")+\"\\\",\\\"\"+enc+\"\\\")'/><div style='flex:1;min-width:0;'><strong style='font-size:.88rem;display:block;'>\"+esc(x.title)+tag+\"</strong><div style='font-size:.75rem;color:#cbd5e1;margin-top:2px;'>\"+esc(x.publisher||'社空')+'｜'+esc(x.edition||'普通版')+(x.sale_price?('｜$'+x.sale_price):'')+(x.publish_date?('｜'+x.publish_date):'')+(x.isbn?('｜ISBN '+esc(x.isbn)):'')+\"</div></div></div>\";",
    "  }",
    "  let html='';",
    "  if(_wlRelMode==='released'){",
    "    html=relList.length?relList.map(cardHtml).join(''):\"<div class='card' style='color:#94a3b8;text-align:center;'>目前無已發售待購書\"+(unrelList.length?('（另有 '+unrelList.length+' 本⏳未發售預購，可點上方檢視）'):'')+\"</div>\";",
    "  }else if(_wlRelMode==='unreleased'){",
    "    html=unrelList.length?unrelList.map(cardHtml).join(''):\"<div class='card' style='color:#94a3b8;text-align:center;'>目前無尚未發售的預購待購書</div>\";",
    "  }else{",
    "    if(!kwList.length){html=\"<div class='card' style='color:#94a3b8;text-align:center;'>目前無符合的待購書籍</div>\";}",
    "    else{",
    "      if(relList.length) html+=\"<div class='wl-sec-hdr'>✅ 已發售可購買（\"+relList.length+\" 本）</div>\"+relList.map(cardHtml).join('');",
    "      if(unrelList.length) html+=\"<div class='wl-sec-hdr unrel'>⏳ 尚未發售／預購中（\"+unrelList.length+\" 本）</div>\"+unrelList.map(cardHtml).join('');",
    "    }",
    "  }",
    "  document.getElementById('mwl-list').innerHTML=html;",
    "  updateBasketBar();",
    "}",
    "function renderMobilePurchased(){",
    "  const kw=(document.getElementById('mpur-q').value||'').trim();",
    "  const all=(_purData||[]).map(function(x){return {x:x,t:parseNoteTags(x.note)};});",
    "  const phys=all.filter(function(o){return !o.t.isEbook;});",
    "  const eb=all.filter(function(o){return o.t.isEbook;});",
    "  const lent=all.filter(function(o){return !!o.t.loan;});",
    "  document.getElementById('mpur-all').textContent='📚 全部 ('+all.length+')';",
    "  document.getElementById('mpur-all').className='mrel-btn'+(_purKind==='all'?' on-all':'');",
    "  document.getElementById('mpur-phys').textContent='📦 實體 ('+phys.length+')';",
    "  document.getElementById('mpur-phys').className='mrel-btn'+(_purKind==='physical'?' on-rel':'');",
    "  document.getElementById('mpur-ebook').textContent='📱 電子 ('+eb.length+')';",
    "  document.getElementById('mpur-ebook').className='mrel-btn'+(_purKind==='ebook'?' on-unrel':'');",
    "  document.getElementById('mpur-lent').textContent='🤝 借出 ('+lent.length+')';",
    "  document.getElementById('mpur-lent').className='mrel-btn'+(_purKind==='lent'?' on-lent':'');",
    "  let src=all; if(_purKind==='physical')src=phys; else if(_purKind==='ebook')src=eb; else if(_purKind==='lent')src=lent;",
    "  const matched=src.filter(function(o){const x=o.x; return localFuzzyHit(kw,[x.title,x.author,x.publisher,x.isbn,x.note,x.date].join(' '),x.isbn);});",
    "  document.getElementById('mpur-summary').textContent='⚡ 純本機篩選（0 系統消耗）：符合 '+matched.length+' / 共 '+src.length+' 本';",
    "  if(!matched.length){document.getElementById('mpur-list').innerHTML=\"<div class='card' style='color:#94a3b8;text-align:center;'>目前沒有符合條件的已購藏書</div>\"; return;}",
    "  const slice=matched.slice(0,_purLimit);",
    "  let html=slice.map(function(o){",
    "    const x=o.x, t=o.t;",
    "    let badges=t.isEbook?\"<span class='bdg bdg-t'>📱 電子書</span>\":\"<span class='bdg bdg-b'>📦 實體</span>\";",
    "    if(x.edition&&x.edition!=='普通版')badges+=\"<span class='bdg bdg-a'>\"+esc(x.edition)+'</span>';",
    "    if(t.read==='已讀')badges+=\"<span class='bdg bdg-g'>✅ 已讀</span>\";",
    "    else if(t.read==='閱讀中')badges+=\"<span class='bdg bdg-b'>📖 閱讀中</span>\";",
    "    if(t.star>0)badges+=\"<span class='bdg bdg-a'>\"+'★'.repeat(t.star)+'</span>';",
    "    if(t.loc)badges+=\"<span class='bdg bdg-s'>🗄️ \"+esc(t.loc)+'</span>';",
    "    if(t.cond)badges+=\"<span class='bdg bdg-s'>\"+esc(t.cond)+'</span>';",
    "    if(t.loan)badges+=\"<span class='bdg \"+(t.loan.days>=30?'bdg-r':'bdg-p')+\"'>🤝 借給 \"+esc(t.loan.who)+(t.loan.days>=30?(' ⚠️'+t.loan.days+'天'):'')+'</span>';",
    "    return \"<div class='pur-card \"+(t.loan?'lent':'')+\"'><strong style='font-size:.89rem;display:block;'>\"+esc(x.title)+\"</strong><div style='margin:2px 0 4px;'>\"+badges+\"</div><div style='font-size:.75rem;color:#cbd5e1;'>\"+esc(x.publisher||'社空')+(x.author?('｜'+esc(x.author)):'')+(x.date?('｜購買 '+esc(x.date)):'')+(x.sale_price?('｜$'+x.sale_price):'')+(x.isbn?('｜ISBN '+esc(x.isbn)):'')+\"</div></div>\";",
    "  }).join('');",
    "  if(matched.length>_purLimit){html+=\"<button type='button' class='btn btn-gray' style='width:100%;margin-top:4px;' onclick='_purLimit+=100;renderMobilePurchased()'>顯示更多（還有 \"+(matched.length-_purLimit)+\" 本）</button>\";}",
    "  document.getElementById('mpur-list').innerHTML=html;",
    "}",
    "function commitMobileBasket(){",
    "  const items=Object.keys(_basket).map(function(k){return _basket[k];});",
    "  if(!items.length)return;",
    "  const unrelPicked=items.filter(function(x){return _mIsUnreleased(x.publish_date);});",
    "  if(unrelPicked.length){",
    "    const pre=unrelPicked.slice(0,3).map(function(x){return '・'+x.title+'（'+x.publish_date+'）';}).join('\\n');",
    "    if(!confirm('⚠️ 注意：購物籃內有 '+unrelPicked.length+' 本尚未到發售日：\\n'+pre+'\\n\\n確定已提早入手或已付清預購，要轉入已購買嗎？'))return;",
    "  }",
    "  let sum=0; items.forEach(function(x){sum+=Number(x.sale_price||0);});",
    "  if(!confirm('確定將購物籃中 '+items.length+' 本書（預估 $'+sum.toLocaleString()+'）一次轉入「已購買清單(新)」嗎？'))return;",
    "  google.script.run.withSuccessHandler(function(r){",
    "    if(r&&r.ok){alert('✅ 已批次轉入 '+r.transferred+' 本至「已購買清單(新)」！'); _basket={}; syncOfflineCache(false);}",
    "    else alert('❌ 轉移失敗：'+(r&&r.error));",
    "  }).withFailureHandler(function(e){alert('❌ 轉移失敗：'+e);}).mobileBatchTransferPurchased(items);",
    "}",
    "if(typeof ZXingWASM!=='undefined'){",
    "  ZXingWASM.setZXingModuleOverrides({locateFile:function(p,pre){return p.endsWith('.wasm')?('https://cdn.jsdelivr.net/npm/zxing-wasm@2.2.4/dist/reader/'+p):(pre+p);}});",
    "  try{ZXingWASM.prepareZXingModule();}catch(_){}",
    "}",
    "document.getElementById('q').addEventListener('keydown',function(e){if(e.key==='Enter')doSearch();});",
    "function doSearch(val, autoExtIfNotFound){",
    "  const q=(val!==undefined?String(val):document.getElementById('q').value).trim();",
    "  if(!q)return; document.getElementById('q').value=q;",
    "  const runLocal_=function(){",
    "    const res=localLookup(q);",
    "    const hitAny=(res.purchased&&res.purchased.length)||(res.wishlist&&res.wishlist.length);",
    "    if(!hitAny && autoExtIfNotFound && navigator.onLine){doOnlineLookup(q); return;}",
    "    renderRes(res);",
    "  };",
    "  if(!_offlineSnap){",
    "    if(navigator.onLine){",
    "      document.getElementById('out').innerHTML=\"<div class='card'>⏳ 首次建立本機表單快取中（建立後所有查詢皆 0 系統消耗）...</div>\";",
    "      syncOfflineCache(false,function(ok){if(ok)runLocal_(); else document.getElementById('out').innerHTML=\"<div class='res-box res-red'>❌ 無法連線建立快取</div>\";},false);",
    "      return;",
    "    }",
    "    document.getElementById('out').innerHTML=\"<div class='res-box res-red'>✈️ 目前離線且尚未建立表單快取</div>\"; return;",
    "  }",
    "  runLocal_();",
    "}",
    "function doSmartSearch(val){doSearch(val, true);}",
    "function doOnlineLookup(qRaw){",
    "  const q=String(qRaw||document.getElementById('q').value||'').trim(); if(!q)return;",
    "  const qd=q.toLowerCase().replace(/[^0-9x]/g,'');",
    "  const isbn=(qd.length===13||qd.length===10)?qd:'';",
    "  document.getElementById('out').innerHTML=\"<div class='card'>🌐 正在跨 7 大書庫反查（誠品／金石堂／國圖 ISBN／三民／讀冊／Google Books／openBD）...</div>\";",
    "  google.script.run.withSuccessHandler(function(r){",
    "    const cands=(r&&r.ok&&r.candidates)?r.candidates:[];",
    "    _onlineCands=cands; _origIsbn=isbn; _selIdx=cands.length?0:-1;",
    "    renderEntryCard(",
    "      cands.length?'🔎 已跨書庫查得 '+cands.length+' 筆資料（請比對並核對後錄入）':'🟢 線上各書庫暫無此條碼（可點 Google 搜尋捷徑、搜同名普通版或手填）',",
    "      cands.length?'res-blue':'res-green',",
    "      cands[0]||{title:(isbn?'':q),isbn:isbn,edition:'普通版'}",
    "    );",
    "  }).withFailureHandler(function(err){document.getElementById('out').innerHTML=\"<div class='res-box res-red'>❌ 連網查詢失敗：\"+esc(err)+\"</div>\";}).mobileSearchOnline(q,isbn);",
    "}",
    "function openManualWithQuery(qRaw,isbnRaw){",
    "  _onlineCands=[]; _origIsbn=isbnRaw||''; _selIdx=-1;",
    "  renderEntryCard('✍️ 手動錄入（保留已掃條碼／書名・免等連網）','res-blue',{title:(isbnRaw?'':(qRaw||'')),isbn:(isbnRaw||''),edition:'普通版'});",
    "}",
    "function buildChipsHtml(id,list){return \"<div class='chips'>\"+list.map(function(v){return \"<button type='button' class='chip' onclick=\\\"setChip('\"+id+\"','\"+v+\"')\\\">\"+v+\"</button>\";}).join('')+'</div>';}",
    "function buildCompareHtml(){",
    "  if(!_onlineCands.length)return '';",
    "  let h=\"<div style='font-size:.78rem;font-weight:700;color:#fcd34d;margin-top:6px;'>📊 各書店資料量比對（共 \"+_onlineCands.length+\" 筆，可跨店「僅補缺漏」）：</div><div class='cmp-list'>\";",
    "  _onlineCands.forEach(function(c,i){",
    "    const sc=c.completeness_score||0, sm=c.completeness_max||7;",
    "    const scCls=sc>=6?'bdg-g':(sc>=4?'bdg-b':'bdg-a');",
    "    const stCls=(c.store||'').indexOf('我的書單')>=0?'bdg-p':((c.store||'').indexOf('openBD')>=0?'bdg-a':'bdg-b');",
    "    const okH=(c.filled_fields||[]).map(function(f){return \"<span class='fok'>✅\"+esc(f)+'</span>';}).join('');",
    "    const noH=(c.missing_fields||[]).map(function(f){return \"<span class='fno'>❌\"+esc(f)+'</span>';}).join('');",
    "    h+=\"<div class='cmp-card \"+(_selIdx===i?'on':'')+\"'><div><span class='bdg \"+stCls+\"'>\"+esc(c.store)+'</span><span class=\"bdg '+scCls+'\">完整度 '+sc+'/'+sm+' 欄</span><strong>'+esc(c.title)+'</strong></div>';",
    "    h+=\"<div style='color:#cbd5e1;margin-top:2px;'>\"+esc(c.author||'作者空')+'｜'+esc(c.publisher||'社空')+'｜'+esc(c.publish_date||'日空')+'｜$'+(c.sale_price||c.list_price||'?')+(c.template_hint?('（'+esc(c.template_hint)+'）'):'')+'</div>';",
    "    h+=\"<div class='ftags'>\"+okH+noH+'</div>';",
    "    h+=\"<div class='row'><button type='button' class='btn btn-sm btn-blue' style='flex:1' onclick='applyCand(\"+i+\",false)'>📥 套用範本</button><button type='button' class='btn btn-sm btn-gray' style='flex:1' onclick='applyCand(\"+i+\",true)'>➕ 僅補缺漏</button></div></div>\";",
    "  });",
    "  return h+'</div>';",
    "}",
    "function fillOnlineForm(b,onlyMissing,preserve){",
    "  b=b||{};",
    "  const cw=document.getElementById('m-cover-wrap');",
    "  if(cw&&(!onlyMissing||!cw.innerHTML)){cw.innerHTML=b.image_url?(\"<img class='cover-img' src='\"+esc(b.image_url)+\"' onerror=\\\"this.style.display='none'\\\"/>\"):\"\";}",
    "  const setV=function(id,v,prot){",
    "    const el=document.getElementById(id); if(!el)return;",
    "    const cur=(el.value||'').trim(), inc=(v!==undefined&&v!==null)?String(v).trim():'';",
    "    if(onlyMissing){if(!cur&&inc)el.value=inc; return;}",
    "    if(preserve&&prot&&cur&&!(id==='add-ed'&&cur==='普通版'))return;",
    "    el.value=inc;",
    "  };",
    "  setV('add-title',b.title||'',false); setV('add-vol',b.volume||'',false); setV('add-ed',b.edition||'普通版',true);",
    "  setV('add-author',b.author||'',false); setV('add-pub',b.publisher||'',false); setV('add-date',b.publish_date||'',false);",
    "  setV('add-lp',b.list_price||'',false); setV('add-sp',b.sale_price||'',true); setV('add-isbn',b.isbn||_origIsbn||'',true);",
    "  setV('add-store',b.store||'',true); setV('add-url',b.url||'',false);",
    "}",
    "function applyCand(i,onlyMissing){",
    "  if(!_onlineCands[i])return; _selIdx=i;",
    "  const pres=document.getElementById('chk-m-pres')&&document.getElementById('chk-m-pres').checked;",
    "  fillOnlineForm(_onlineCands[i],!!onlyMissing,!!pres);",
    "  const w=document.getElementById('m-cmp-wrap'); if(w)w.innerHTML=buildCompareHtml();",
    "}",
    "function reSearchByKeyword(){",
    "  const kw=(document.getElementById('re-kw').value||'').trim();",
    "  if(!kw){alert('請先輸入書名、作者或 ISBN 關鍵字');return;}",
    "  const btn=document.getElementById('btn-re-kw'); btn.disabled=true; btn.textContent='⏳比對中';",
    "  const curIsbn=(document.getElementById('add-isbn').value||'').trim()||_origIsbn;",
    "  google.script.run.withSuccessHandler(function(r){",
    "    btn.disabled=false; btn.textContent='🔎 搜全店';",
    "    if(r&&r.ok&&r.candidates&&r.candidates.length){",
    "      _onlineCands=r.candidates; _selIdx=-1;",
    "      const w=document.getElementById('m-cmp-wrap'); if(w)w.innerHTML=buildCompareHtml();",
    "    }else{alert('各書店與現有書單皆查無相符書目，請縮短關鍵字或直接手動填寫');}",
    "  }).withFailureHandler(function(e){btn.disabled=false;btn.textContent='🔎 搜全店';alert('搜尋失敗：'+e);}).mobileSearchOnline(kw,curIsbn);",
    "}",
    "function copyLastMobile(){",
    "  if(!_lastBook)return;",
    "  setChip('add-author',_lastBook.author||''); setChip('add-pub',_lastBook.publisher||'');",
    "  setChip('add-store',_lastBook.store||''); setChip('add-ed',_lastBook.edition||'普通版'); setChip('add-note',_lastBook.note||'');",
    "}",
    "function renderEntryCard(headerText,boxCls,initBook){",
    "  let h=\"<div class='res-box \"+boxCls+\"'><strong>\"+headerText+\"</strong><div class='item'>\";",
    "  h+=\"<div class='cover-row'><div id='m-cover-wrap'></div><div class='col'>\";",
    "  h+=\"<label class='flbl'>🔎 搜誠品／金石堂／國圖／三民／讀冊／Google／openBD／我的書單：</label>\";",
    "  h+=\"<div class='row'><input id='re-kw' placeholder='搜同名普通版或 9784 日文 ISBN...' style='margin-bottom:0'/><button id='btn-re-kw' class='btn btn-purple' style='flex:0 0 88px;padding:8px' onclick='reSearchByKeyword()'>🔎 搜全庫</button></div>\";",
    "  if(_origIsbn){h+=\"<a href='https://www.google.com/search?q=\"+encodeURIComponent(_origIsbn)+\"' target='_blank' rel='noopener' class='btn btn-sm btn-gray' style='display:inline-block;margin-top:5px;text-decoration:none;'>🔎 用 Google 搜尋條碼 \"+esc(_origIsbn)+\" ↗</a>\";}",
    "  h+=\"<label class='chk-lbl'><input type='checkbox' id='chk-m-pres' checked/> 🛡️ 防蓋寫：保留已填條碼／版本／來源／優惠價</label>\";",
    "  if(_lastBook)h+=\"<button type='button' class='btn btn-sm btn-gray' style='margin-bottom:4px' onclick='copyLastMobile()'>📋 套用上一筆錄入資料</button>\";",
    "  h+='</div></div>';",
    "  h+=\"<div id='m-cmp-wrap'>\"+buildCompareHtml()+'</div>';",
    "  h+=\"<label class='flbl'>書名（必填）</label><input id='add-title' placeholder='輸入完整書名（含集數）'/>\";",
    "  h+=\"<div class='row'><div class='col'><label class='flbl'>集數</label><input id='add-vol' placeholder='1 / 全'/></div><div class='col'><label class='flbl'>版本</label><input id='add-ed' placeholder='普通版'/></div></div>\";",
    "  h+=buildChipsHtml('add-ed',['普通版','首刷限定版','會場限定版','首刷特裝版','特裝版','同人誌']);",
    "  h+=\"<div class='row'><div class='col'><label class='flbl'>作者／社團</label><input id='add-author' placeholder='作者或社團'/></div><div class='col'><label class='flbl'>出版社</label><input id='add-pub' placeholder='東立／台灣角川...'/></div></div>\";",
    "  h+=buildChipsHtml('add-pub',['東立','台灣角川','青文','尖端','台灣東販','長鴻','平心','同人社團']);",
    "  h+=\"<div class='row'><div class='col'><label class='flbl'>出版日</label><input id='add-date' placeholder='YYYY-MM-DD'/></div><div class='col'><label class='flbl'>ISBN / 條碼</label><input id='add-isbn' placeholder='可留空'/></div></div>\";",
    "  h+=\"<div class='row'><div class='col'><label class='flbl'>定價</label><input id='add-lp' type='number'/></div><div class='col'><label class='flbl'>優惠價／實付價</label><input id='add-sp' type='number'/></div></div>\";",
    "  h+=\"<label class='flbl'>書店／會場來源</label><input id='add-store' placeholder='漫博 / 動漫節 / FF / 哈密瓜書店 / 虎之穴...'/>\";",
    "  h+=buildChipsHtml('add-store',['漫博','動漫節','國際書展','FF','CWT','哈密瓜書店','虎之穴','買動漫']);",
    "  h+=\"<label class='flbl'>備註</label><input id='add-note' placeholder='活動或附錄備註（選填）'/><input id='add-url' type='hidden'/>\";",
    "  h+=\"<label class='chk-lbl' style='color:#93c5fd;'><input type='checkbox' id='chk-m-keep'/> 🔁 連續錄入模式（送出後保留作者／出版社／來源／備註）</label>\";",
    "  h+=\"<div class='stack'>\";",
    "  h+=\"<button class='btn btn-green' onclick=\\\"quickCommit('purchased_physical')\\\">✅ 錄入「已購買清單(新)」（實體書）</button>\";",
    "  h+=\"<button class='btn btn-teal' onclick=\\\"quickCommit('purchased_ebook')\\\">📱 錄入「已購買清單(新)」（電子書）</button>\";",
    "  h+=\"<button class='btn btn-blue' onclick=\\\"quickCommit('wishlist_auto')\\\">📋 加入待購買清單（依出版社自動分流）</button>\";",
    "  h+='</div></div></div>';",
    "  document.getElementById('out').innerHTML=h;",
    "  fillOnlineForm(initBook||{edition:'普通版'},false,false);",
    "}",
    "function openManualForm(){",
    "  _onlineCands=[]; _origIsbn=''; _selIdx=-1;",
    "  renderEntryCard('✍️ 手動錄入書籍（會場限定版／同人誌／無條碼）','res-blue',{edition:'普通版'});",
    "}",
    "function renderRes(res){",
    "  if(!res||!res.ok){document.getElementById('out').innerHTML=\"<div class='res-box res-red'>\"+esc(res&&res.error||'查詢失敗')+\"</div>\";return;}",
    "  let html='';",
    "  const hitAny=(res.purchased&&res.purchased.length)||(res.wishlist&&res.wishlist.length);",
    "  if(hitAny){",
    "    html+=\"<div style='font-size:.73rem;color:#93c5fd;margin:4px 0 2px;'>⚡ 純本機快取比對完成（0 系統查詢消耗｜快取時間 \"+esc((_offlineSnap&&_offlineSnap.synced_at)||'')+\"）</div>\";",
    "  }",
    "  if(res.purchased&&res.purchased.length){",
    "    html+=\"<div class='res-box res-red'><strong>⚠️ 警告：這本書你已經買過了！（共 \"+res.purchased.length+\" 筆）</strong>\";",
    "    res.purchased.forEach(function(b){",
    "      const t=parseNoteTags(b.note);",
    "      const extra=(t.loc?('｜🗄️'+esc(t.loc)):'')+(t.read?('｜'+esc(t.read)):'')+(t.loan?('｜🤝借給'+esc(t.loan.who)):'');",
    "      html+=\"<div class='item'><strong>\"+esc(b.title)+\"</strong><div class='meta'>分頁：\"+esc(b.sheet)+\"｜購買日：\"+esc(b.date||'未記')+\"｜\"+esc(b.publisher||'社空')+(b.isbn?('｜ISBN '+esc(b.isbn)):'')+extra+\"</div></div>\";",
    "    });",
    "    html+='</div>';",
    "  }",
    "  if(res.wishlist&&res.wishlist.length){",
    "    html+=\"<div class='res-box res-amber'><strong>📋 在你的待購買清單中！（共 \"+res.wishlist.length+\" 筆・純提示不自動轉移）</strong>\";",
    "    res.wishlist.forEach(function(b){",
    "      const encB=encodeURIComponent(JSON.stringify({sheet:b.sheet,book_key:b.book_key||b.title,title:b.title,publisher:b.publisher||'',author:b.author||'',edition:b.edition||'普通版',sale_price:b.sale_price||0,isbn:b.isbn||''}));",
    "      html+=\"<div class='item'><strong>\"+esc(b.title)+\"</strong><div class='meta'>分頁：\"+esc(b.sheet)+\"｜\"+esc(b.publisher||'社空')+(b.sale_price?('｜$'+esc(b.sale_price)):'')+(b.publish_date?('｜'+esc(b.publish_date)):'')+(b.isbn?('｜ISBN '+esc(b.isbn)):'')+\"</div>\";",
    "      html+=\"<button class='btn btn-green' style='width:100%' onclick=\\\"markBoughtLocal('\"+encB+\"')\\\">✅ 我剛買了，立刻轉入「已購買清單(新)」</button></div>\";",
    "    });",
    "    html+='</div>';",
    "  }",
    "  if(hitAny){document.getElementById('out').innerHTML=html; return;}",
    "  const qEsc=esc(res.query||'').replace(/'/g,\"\\\\'\");",
    "  const iEsc=esc(res.isbn||'').replace(/'/g,\"\\\\'\");",
    "  html=\"<div class='res-box res-green'><strong>🟢 表單內無此書紀錄（純本機 0 消耗比對完成）</strong>\";",
    "  html+=\"<div class='item'><div class='meta'>已比對本機快取 <strong>已購 \"+_purData.length+\" 本</strong> ＋ <strong>待購 \"+(_wlData.physical.length+_wlData.ebook.length)+\" 本</strong>，皆查無「<strong>\"+esc(res.query||'')+\"</strong>」。<br/>未呼叫任何外部書店 API；若要錄入新書請自行點選下方動作：</div>\";",
    "  html+=\"<div class='stack'>\";",
    "  html+=\"<button class='btn btn-blue' onclick=\\\"doOnlineLookup('\"+qEsc+\"')\\\">🌐 連網搜尋 7 大書庫並核對錄入（消耗外部查詢）</button>\";",
    "  html+=\"<a class='btn btn-purple' style='text-decoration:none;display:block;' href='https://www.google.com/search?q=\"+encodeURIComponent(res.query||'')+\"' target='_blank' rel='noopener'>🔎 用 Google 搜尋此條碼／書名（新分頁免設定）↗</a>\";",
    "  html+=\"<button class='btn btn-teal' onclick=\\\"openManualWithQuery('\"+qEsc+\"','\"+iEsc+\"')\\\">✍️ 直接手動錄入（保留此條碼／書名・免等連網）</button>\";",
    "  html+=\"<button class='btn btn-gray' onclick=\\\"syncOfflineCache(false,function(){doSearch('\"+qEsc+\"');},false)\\\">🔄 檢查雲端變動後再查一次</button>\";",
    "  html+='</div></div></div>';",
    "  document.getElementById('out').innerHTML=html;",
    "}",
    "function markBoughtLocal(encItem){",
    "  const b=JSON.parse(decodeURIComponent(encItem));",
    "  if(!confirm('確定將《'+b.title+'》轉移至「已購買清單(新)」嗎？'))return;",
    "  google.script.run.withSuccessHandler(function(r){",
    "    if(r&&r.ok&&r.transferred>0){",
    "      _wlData.physical=_wlData.physical.filter(function(x){return !(x.sheet===b.sheet&&(x.book_key===b.book_key||x.title===b.title));});",
    "      _wlData.ebook=_wlData.ebook.filter(function(x){return !(x.sheet===b.sheet&&(x.book_key===b.book_key||x.title===b.title));});",
    "      _purData.unshift({sheet:'已購買清單(新)',title:b.title,publisher:b.publisher,author:b.author,edition:b.edition,sale_price:b.sale_price,date:_mTodayStr(),isbn:b.isbn,note:(b.sheet==='電子書待購買清單'?'[電子書]':'')});",
    "      persistMemSnap(r.revision);",
    "      alert('✅ 已轉入「已購買清單(新)」並同步更新本機快取：'+b.title);",
    "      doSearch(b.isbn||b.title);",
    "    }else{alert('❌ 轉移失敗：'+(r&&r.error||'試算表可能已變動，請先按「🔄 同步表單」'));}",
    "  }).withFailureHandler(function(e){alert('❌ 轉移失敗：'+e);}).mobileBatchTransferPurchased([{sheet:b.sheet,book_key:b.book_key,title:b.title}]);",
    "}",
    "function quickCommit(destMode){",
    "  const book={",
    "    title:(document.getElementById('add-title').value||'').trim(),",
    "    volume:(document.getElementById('add-vol').value||'').trim(),",
    "    edition:(document.getElementById('add-ed').value||'普通版').trim(),",
    "    author:(document.getElementById('add-author').value||'').trim(),",
    "    publisher:(document.getElementById('add-pub').value||'').trim(),",
    "    publish_date:(document.getElementById('add-date').value||'').trim(),",
    "    list_price:(document.getElementById('add-lp').value||'').trim(),",
    "    sale_price:(document.getElementById('add-sp').value||'').trim(),",
    "    isbn:(document.getElementById('add-isbn').value||'').trim(),",
    "    store:(document.getElementById('add-store').value||'手機現場核對').trim(),",
    "    note:(document.getElementById('add-note').value||'').trim(),",
    "    url:(document.getElementById('add-url').value||'').trim()",
    "  };",
    "  if(!book.title){alert('請先填寫書名');return;}",
    "  const keep=document.getElementById('chk-m-keep')&&document.getElementById('chk-m-keep').checked;",
    "  setScanMsg('⏳ 正在寫入 Google 試算表，請稍候...');",
    "  google.script.run.withSuccessHandler(function(r){",
    "    setScanMsg('');",
    "    if(r&&r.ok){",
    "      _lastBook=book;",
    "      if(destMode==='wishlist_auto'){",
    "        const targetArr=(r.destination==='待購買清單')?_wlData.physical:_wlData.ebook;",
    "        targetArr.unshift({sheet:r.destination||'待購買清單',book_key:book.title,title:book.title,volume:book.volume,edition:book.edition,author:book.author,publisher:book.publisher,publish_date:book.publish_date,sale_price:Number(book.sale_price||book.list_price||0),isbn:r.isbn||book.isbn});",
    "      }else{",
    "        const n=(destMode==='purchased_ebook'&&(book.note||'').indexOf('電子書')<0)?('[電子書] '+(book.note||'')).trim():(book.note||'');",
    "        _purData.unshift({sheet:'已購買清單(新)',title:book.title,volume:book.volume,edition:book.edition,author:book.author,publisher:book.publisher,publish_date:book.publish_date,sale_price:Number(book.sale_price||book.list_price||0),date:r.purchased_date||_mTodayStr(),isbn:r.isbn||book.isbn,note:n});",
    "      }",
    "      persistMemSnap(r.revision);",
    "      alert('✅ 已錄入「'+(r.destination||'試算表')+'」（已自動加入本機防重買快取）：'+r.title);",
    "      if(keep){",
    "        setChip('add-title',''); setChip('add-isbn',''); setChip('add-url','');",
    "        const vn=parseInt(book.volume,10); setChip('add-vol',(!isNaN(vn)&&vn>0)?String(vn+1):'');",
    "      }else{doSearch(book.isbn||book.title);}",
    "    }else alert('❌ 錄入失敗：'+(r&&r.error));",
    "  }).withFailureHandler(function(e){setScanMsg('');alert('❌ 寫入失敗：'+e);}).mobileQuickAddBook(book,destMode);",
    "}",
    "function pickBestIsbn(texts){",
    "  let fallback='';",
    "  for(const raw of texts){",
    "    const c=String(raw||'').replace(/[^0-9Xx]/g,'').toUpperCase();",
    "    const m13=c.match(/(97[89]\\d{10}|471\\d{10})/);",
    "    if(m13)return m13[1];",
    "    const mAny=c.match(/(\\d{13}|\\d{9}[0-9X])/);",
    "    if(mAny&&!fallback)fallback=mAny[1];",
    "  }",
    "  return fallback;",
    "}",
    "function loadImageEl(file){",
    "  return new Promise(function(resolve,reject){",
    "    const img=new Image(), url=URL.createObjectURL(file);",
    "    img.onload=function(){resolve({img:img,url:url});};",
    "    img.onerror=function(e){URL.revokeObjectURL(url);reject(new Error('瀏覽器無法解碼此圖檔格式'));};",
    "    img.src=url;",
    "  });",
    "}",
    "function toImageData(img,maxSide,rotate90){",
    "  const sw=img.naturalWidth||img.width, sh=img.naturalHeight||img.height;",
    "  const scale=Math.min(1,maxSide/Math.max(sw,sh));",
    "  const w=Math.max(1,Math.round(sw*scale)), h=Math.max(1,Math.round(sh*scale));",
    "  const cv=document.createElement('canvas');",
    "  cv.width=rotate90?h:w; cv.height=rotate90?w:h;",
    "  const ctx=cv.getContext('2d',{willReadFrequently:true});",
    "  if(rotate90){ctx.translate(cv.width/2,cv.height/2);ctx.rotate(Math.PI/2);ctx.drawImage(img,-w/2,-h/2,w,h);}",
    "  else{ctx.drawImage(img,0,0,w,h);}",
    "  return ctx.getImageData(0,0,cv.width,cv.height);",
    "}",
    "async function onPhotoPicked(ev, targetTab){",
    "  const file=ev.target.files&&ev.target.files[0]; ev.target.value='';",
    "  if(!file)return;",
    "  setScanMsg('⏳ C++ 條碼引擎多角度深度解析中（本機辨識 0 消耗）...');",
    "  let loaded=null;",
    "  try{",
    "    loaded=await loadImageEl(file);",
    "    if(targetTab==='main'||!targetTab){const pv=document.getElementById('previewImg'); if(pv){pv.src=loaded.url; pv.style.display='block';}}",
    "    const opts={formats:['EAN-13','EAN-8','UPC-A','Code128'],tryHarder:true,tryRotate:true,tryInvert:true,tryDownscale:true,downscaleFactor:2,maxNumberOfSymbols:6};",
    "    let found='';",
    "    if(typeof ZXingWASM!=='undefined'){",
    "      const passes=[[1600,false],[2400,false],[1600,true],[1000,false]];",
    "      for(const pair of passes){",
    "        const idata=toImageData(loaded.img,pair[0],pair[1]);",
    "        const res=await ZXingWASM.readBarcodesFromImageData(idata,opts);",
    "        found=pickBestIsbn((res||[]).map(function(x){return x.text;}));",
    "        if(found)break;",
    "      }",
    "    }",
    "    if(!found && 'BarcodeDetector' in window){",
    "      try{",
    "        const bd=new BarcodeDetector({formats:['ean_13','ean_8','upc_a','code_128']});",
    "        const codes=await bd.detect(loaded.img);",
    "        found=pickBestIsbn((codes||[]).map(function(c){return c.rawValue;}));",
    "      }catch(_){}",
    "    }",
    "    if(found){",
    "      const autoExt=!!(document.getElementById('chk-auto-ext')&&document.getElementById('chk-auto-ext').checked);",
    "      setScanMsg('✅ 成功辨識條碼（'+(autoExt?'查無自動搜外部':'純本機比對 0 消耗')+'）：'+found);",
    "      if(targetTab==='wl'){document.getElementById('mwl-q').value=found; renderMobileWishlists();}",
    "      else if(targetTab==='pur'){document.getElementById('mpur-q').value=found; resetPurLimitAndRender();}",
    "      else{doSearch(found, autoExt);}",
    "    }else{setScanMsg('⚠️ 無法辨識條碼，請確認條碼對焦清晰後重拍，或直接輸入書名／點「✍️ 手動錄入（會場）」');}",
    "  }catch(err){setScanMsg('❌ 讀圖失敗：'+(err&&err.message||err));}",
    "}",
    "</script></body></html>"
  ].join("");
}
