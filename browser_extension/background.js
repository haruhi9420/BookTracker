/**
 * BookTracker 同人追書伴侶 — Manifest V3 Background Service Worker
 * 負責：
 *  1. 代理 Content Script 與本機 http://127.0.0.1:<port>/api/doujin/* 通訊（免受 HTTPS→HTTP Mixed Content 阻擋）
 *  2. 監控商店分頁活動時間，僅在使用者閒置且手動開啟「低頻背景慢爬」時，緩慢補齊社團／繪師資料
 */

const DEFAULT_BASE = "http://127.0.0.1:8765";
let lastStoreActivityTs = Date.now();
let lastKeepaliveTs = 0;
let lastCrawlStatus = { running: false, last_run: "", last_target: "", last_result: "", new_releases_found: 0 };
let storeAuthCache = {
  melonbooks: { logged_in: null, r18_ok: null, checked_at: "", reason: "" },
  toranoana: { logged_in: null, r18_ok: null, checked_at: "", reason: "" },
};

async function getApiBase() {
  try {
    const res = await chrome.storage.local.get(["bt_api_base"]);
    return String(res.bt_api_base || DEFAULT_BASE).replace(/\/+$/, "");
  } catch (_) {
    return DEFAULT_BASE;
  }
}

function getExtVersionBg() {
  try {
    return String((chrome.runtime.getManifest && chrome.runtime.getManifest().version) || "");
  } catch (_) {
    return "";
  }
}

const MAX_CONCURRENT_LOCAL_API = 3;
let _activeLocalApiCount = 0;
const _localApiWaitQueue = [];

function _runWithLocalApiSlot(taskFn) {
  return new Promise((resolve, reject) => {
    const startTask = () => {
      _activeLocalApiCount += 1;
      Promise.resolve()
        .then(taskFn)
        .then(resolve, reject)
        .finally(() => {
          _activeLocalApiCount = Math.max(0, _activeLocalApiCount - 1);
          const next = _localApiWaitQueue.shift();
          if (next) next();
        });
    };
    if (_activeLocalApiCount < MAX_CONCURRENT_LOCAL_API) {
      startTask();
    } else {
      _localApiWaitQueue.push(startTask);
    }
  });
}

async function _fetchLocalApiOnce(path, method = "GET", body = null, timeoutMs = 15000) {
  const base = await getApiBase();
  const opts = { method, headers: {} };
  const extVer = getExtVersionBg();
  if (extVer) opts.headers["X-BookTracker-Ext-Version"] = extVer;
  if (body !== null) {
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(body);
  }
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), timeoutMs);
  opts.signal = ctrl.signal;
  try {
    const resp = await fetch(`${base}${path}`, opts);
    const text = await resp.text();
    let json = {};
    try {
      json = JSON.parse(text || "{}");
    } catch (_) {
      json = { ok: false, error: `HTTP ${resp.status}` };
    }
    if (!resp.ok && json.ok !== false) {
      json.ok = false;
      json.error = json.error || `HTTP ${resp.status}`;
    }
    json._httpStatus = resp.status;
    return json;
  } finally {
    clearTimeout(timer);
  }
}

// 1 秒微批次合併器：多社團分頁同時開啟時，將背景自動收錄的 /api/doujin/works/ingest 合併為 1 筆請求
let _ingestBatchTimer = null;
let _ingestBatchCircles = [];
let _ingestBatchWorks = [];
let _ingestBatchResolvers = [];

function _enqueueCoalescedIngest(body) {
  return new Promise((resolve) => {
    if (Array.isArray(body.circles)) _ingestBatchCircles.push(...body.circles);
    if (Array.isArray(body.works)) _ingestBatchWorks.push(...body.works);
    _ingestBatchResolvers.push(resolve);
    if (_ingestBatchTimer) return;
    _ingestBatchTimer = setTimeout(async () => {
      _ingestBatchTimer = null;
      const circles = _ingestBatchCircles;
      const works = _ingestBatchWorks;
      const resolvers = _ingestBatchResolvers;
      _ingestBatchCircles = [];
      _ingestBatchWorks = [];
      _ingestBatchResolvers = [];
      let res;
      try {
        res = await callLocalApi("/api/doujin/works/ingest", "POST", {
          source: "manual_browse",
          circles,
          works,
          _coalesced: true,
        });
      } catch (err) {
        res = { ok: false, error: String(err && err.message || err) };
      }
      resolvers.forEach((fn) => {
        try { fn(res); } catch (_) {}
      });
    }, 1000);
  });
}

async function callLocalApi(path, method = "GET", body = null) {
  const isCoalesceableIngest = (
    method === "POST"
    && path === "/api/doujin/works/ingest"
    && body
    && !body._coalesced
    && !body.sync_sheet_now
    && String(body.source || "manual_browse") === "manual_browse"
  );
  if (isCoalesceableIngest) {
    return _enqueueCoalescedIngest(body);
  }
  const cleanBody = (body && body._coalesced) ? { ...body, _coalesced: undefined } : body;
  const maxAttempts = method === "GET" || path === "/api/doujin/match" || path === "/api/doujin/works/ingest" ? 3 : 2;
  let lastErr = null;
  for (let attempt = 1; attempt <= maxAttempts; attempt++) {
    try {
      const res = await _runWithLocalApiSlot(() => _fetchLocalApiOnce(path, method, cleanBody, 15000));
      const st = Number(res._httpStatus || 200);
      delete res._httpStatus;
      if (st >= 500 && attempt < maxAttempts) {
        await new Promise((r) => setTimeout(r, 350 * Math.pow(2, attempt - 1)));
        continue;
      }
      return res;
    } catch (err) {
      lastErr = err;
      if (attempt < maxAttempts) {
        await new Promise((r) => setTimeout(r, 350 * Math.pow(2, attempt - 1)));
        continue;
      }
    }
  }
  throw lastErr || new Error("本機 BookTracker 連線逾時");
}

function cleanCircleNameBg(raw) {
  let s = String(raw || "").replace(/[\u00a0\u3000]+/g, " ").replace(/\s+/g, " ").trim();
  for (let i = 0; i < 3; i++) {
    const nxt = s
      .replace(/\s*[(（\[]\s*(?:作品[数數]|登録[数數]|商品[数數]|該当)\s*[:：]?\s*\d+\s*(?:件|冊|点|作品)?\s*[)）\]]\s*$/i, "")
      .replace(/\s*[(（\[]\s*\d+\s*(?:作品|件|冊|点)\s*[)）\]]\s*$/i, "")
      .replace(/\s*作品[数數]\s*[:：]\s*\d+\s*$/i, "")
      .trim();
    if (nxt === s) break;
    s = nxt;
  }
  return s;
}

let _rulesManifestCache = null;
let _rulesManifestLastSyncTs = 0;

function _normalizeDoujinKeyBg(raw) {
  return cleanCircleNameBg(raw)
    .normalize("NFKC")
    .toLowerCase()
    .replace(/[\s\u3000・·\-－_＿:：~～!！?？,，.。()（）\[\]【】「」『』/／\\]+/g, "");
}

async function syncRulesManifestBg(force = false) {
  const now = Date.now();
  if (!force && _rulesManifestCache && (now - _rulesManifestLastSyncTs) < 15 * 60 * 1000) {
    return _rulesManifestCache;
  }
  try {
    const res = await callLocalApi("/api/rules/manifest", "GET");
    if (res && res.ok && res.manifest) {
      _rulesManifestCache = res.manifest;
      _rulesManifestLastSyncTs = now;
      await chrome.storage.local.set({ bt_rules_manifest: res.manifest }).catch(() => null);
      return _rulesManifestCache;
    }
  } catch (_) {}
  if (!_rulesManifestCache) {
    try {
      const st = await chrome.storage.local.get(["bt_rules_manifest"]);
      if (st && st.bt_rules_manifest) _rulesManifestCache = st.bt_rules_manifest;
    } catch (_) {}
  }
  return _rulesManifestCache;
}

function reportExtensionLogBg(level, action, message, details = "") {
  return callLocalApi("/api/logs/ingest", "POST", {
    source: "browser_extension",
    module: "EXTENSION",
    level: String(level || "INFO").toUpperCase(),
    action: String(action || "extension.event"),
    message: String(message || ""),
    details: String(details || ""),
  }).catch(() => null);
}

function isCommercialImprintNameBg(raw) {
  const s = cleanCircleNameBg(raw);
  if (!s) return false;
  const d = (_rulesManifestCache && _rulesManifestCache.doujin) || null;
  if (d) {
    const k = _normalizeDoujinKeyBg(s);
    const allExact = []
      .concat(Array.isArray(d.commercial_brands) ? d.commercial_brands : [])
      .concat(Array.isArray(d.commercial_imprint_overrides) ? d.commercial_imprint_overrides : []);
    if (allExact.some((b) => _normalizeDoujinKeyBg(b) === k)) return true;
    if (Array.isArray(d.commercial_imprint_regexes) && d.commercial_imprint_regexes.length) {
      for (const pat of d.commercial_imprint_regexes) {
        try {
          if (new RegExp(String(pat), "i").test(s)) return true;
        } catch (_) {}
      }
      return false;
    }
  }
  return /(?:文庫(?:[A-Za-z0-9Ｊ・\-\s]*)$|コミックス|\bCOMICS?\b|(?:ノベルズ|ノベルス|ノベル)$|^MFC(?:\s|$|・)|(?:キューン|フォワード|ピクシブ)シリーズ$|カドカワBOOKS|MFブックス|PASH!ブックス|メロンブックス|melonbooks|とらのあな|toranoana|KADOKAWA|角川書店|富士見書房|SBクリエイティブ|講談社|集英社|小学館|芳文社|一迅社|秋田書店|白泉社|双葉社|竹書房|ワニマガジン|WANIMAGAZINE|コアマガジン|ジーオーティー|キルタイムコミュニケーション|文苑堂|茜新社|三和出版|富士美出版|エンジェル出版|フランス書院|スクウェア・エニックス|オーバーラップ|ホビージャパン)/i.test(s);
}

function parseMelonCircleHtml(html, circleId) {
  const clean = (s) => String(s || "").replace(/<[^>]+>/g, " ").replace(/&amp;/g, "&").replace(/&nbsp;/g, " ").replace(/\s+/g, " ").trim();
  const mName = html.match(/<h1[^>]*class=["'][^"']*page-header[^"']*["'][^>]*>([\s\S]*?)<\/h1>/i);
  const circleName = mName ? cleanCircleNameBg(clean(mName[1])) : "";
  const authors = [];
  const mPen = html.match(/(?:ペンネーム|作家名)[\s\S]{0,80}?<td[^>]*>([\s\S]*?)<\/td>/i);
  if (mPen) {
    clean(mPen[1]).split(/[,、/\n]+/).forEach((x) => {
      const t = x.trim();
      if (t && t !== "-" && !authors.includes(t)) authors.push(t);
    });
  }
  const mPixiv = html.match(/https?:\/\/(?:www\.)?pixiv\.net\/[^\s"'<>]+/i);
  const mTw = html.match(/https?:\/\/(?:www\.)?(?:twitter\.com|x\.com)\/[^\s"'<>]+/i);
  const works = [];
  const reItem = /href=["']([^"']*\/detail\/detail\.php\?product_id=(\d+)[^"']*)["'][^>]*>([\s\S]*?)<\/a>/gi;
  const seenP = new Set();
  let m;
  while ((m = reItem.exec(html)) !== null && works.length < 40) {
    const pid = m[2];
    const title = clean(m[3]);
    if (!pid || !title || seenP.has(pid) || title.length < 2) continue;
    seenP.add(pid);
    works.push({
      store: "melonbooks",
      product_id: pid,
      title,
      circle_name: circleName,
      melon_circle_id: circleId,
      authors,
      url: `https://www.melonbooks.co.jp/detail/detail.php?product_id=${pid}`,
    });
  }
  const nowStr = new Date().toISOString().slice(0, 16).replace("T", " ");
  return {
    circles: circleName ? [{
      circle_name: circleName,
      authors,
      melon_circle_id: circleId,
      pixiv_url: mPixiv ? mPixiv[0] : "",
      twitter_url: mTw ? mTw[0] : "",
      last_crawled_at: nowStr,
    }] : [],
    works,
  };
}

function parseToraCircleHtml(html, circleId) {
  const clean = (s) => String(s || "").replace(/<[^>]+>/g, " ").replace(/&amp;/g, "&").replace(/&nbsp;/g, " ").replace(/\s+/g, " ").trim();
  const mName = html.match(/<h1[^>]*class=["'][^"']*p-heading-01[^"']*["'][^>]*>([\s\S]*?)<\/h1>/i);
  const circleName = mName ? cleanCircleNameBg(clean(mName[1]).replace(/\s*の商品一覧.*$/, "").trim()) : "";
  const authors = [];
  const reAct = /name=["']product-list-actor["'][^>]*>([\s\S]*?)<\/a>/gi;
  let ma;
  while ((ma = reAct.exec(html)) !== null && authors.length < 10) {
    const a = clean(ma[1]);
    if (a && !authors.includes(a)) authors.push(a);
  }
  const works = [];
  const reItem = /href=["']([^"']*\/item\/(\d+)\/?[^"']*)["'][^>]*>([\s\S]*?)<\/a>/gi;
  const seenP = new Set();
  let m;
  while ((m = reItem.exec(html)) !== null && works.length < 40) {
    const pid = m[2];
    const title = clean(m[3]);
    if (!pid || !title || seenP.has(pid) || title.length < 2) continue;
    seenP.add(pid);
    works.push({
      store: "toranoana",
      product_id: pid,
      title,
      circle_name: circleName,
      tora_circle_id: circleId,
      authors,
      url: `https://ec.toranoana.jp/tora_r/ec/item/${pid}/`,
    });
  }
  const nowStr = new Date().toISOString().slice(0, 16).replace("T", " ");
  return {
    circles: circleName ? [{
      circle_name: circleName,
      authors,
      tora_circle_id: circleId,
      last_crawled_at: nowStr,
    }] : [],
    works,
  };
}

function detectStoreAuthFromHtml(store, html, finalUrl) {
  const u = String(finalUrl || "").toLowerCase();
  const h = String(html || "");
  if (store === "melonbooks") {
    const isLoginPage = u.includes("/mypage/login") || /name=["']login_id["']|会員ログイン/i.test(h);
    const hasLogoutOrMy = /ログアウト|mypage\/history\.php|マイページ/i.test(h);
    const r18Blocked = /18歳未満|年齢認証|adult_auth/i.test(h) && !/r18_mode|adult_view=1|成人向け表示中/i.test(h);
    const loggedIn = !isLoginPage && hasLogoutOrMy;
    return {
      logged_in: loggedIn,
      r18_ok: loggedIn && !r18Blocked,
      reason: !loggedIn ? "尚未登入或 Session 已過期" : (r18Blocked ? "已登入但未開啟 R18 顯示" : "已登入（R18 正常）"),
    };
  }
  const isToraLogin = u.includes("/login") || u.includes("auth.toranoana") || /会員ログイン|ログインID/i.test(h);
  const hasToraMy = /ログアウト|マイページ|注文履歴/i.test(h);
  const toraR18Blocked = /18歳未満の方の閲覧|年齢確認/i.test(h);
  const loggedIn = !isToraLogin && hasToraMy;
  return {
    logged_in: loggedIn,
    r18_ok: loggedIn && !toraR18Blocked,
    reason: !loggedIn ? "尚未登入或 Session 已過期" : (toraR18Blocked ? "已登入但未通過 R18 確認" : "已登入（R18 正常）"),
  };
}

async function checkStoreAuth(store) {
  const checkUrl = store === "melonbooks"
    ? "https://www.melonbooks.co.jp/mypage/"
    : "https://ec.toranoana.jp/tora_r/ec/mypage/";
  try {
    const resp = await fetch(checkUrl, { credentials: "include", redirect: "follow" });
    const html = await resp.text();
    const det = detectStoreAuthFromHtml(store, html, resp.url || checkUrl);
    const nowStr = new Date().toLocaleTimeString();
    storeAuthCache[store] = { ...det, checked_at: nowStr };
    try { await chrome.storage.local.set({ bt_store_auth: storeAuthCache }); } catch (_) {}
    await callLocalApi("/api/doujin/auth_status", "POST", { store, ...det }).catch(() => null);
    updateExtBadge();
    return storeAuthCache[store];
  } catch (err) {
    return { logged_in: false, r18_ok: false, checked_at: new Date().toLocaleTimeString(), reason: String(err).slice(0, 60) };
  }
}

function updateExtBadge() {
  try {
    const expired = (storeAuthCache.melonbooks.logged_in === false) || (storeAuthCache.toranoana.logged_in === false);
    if (lastCrawlStatus.new_releases_found > 0) {
      chrome.action.setBadgeText({ text: "NEW" });
      chrome.action.setBadgeBackgroundColor({ color: "#ec4899" });
    } else if (expired) {
      chrome.action.setBadgeText({ text: "!" });
      chrome.action.setBadgeBackgroundColor({ color: "#ef4444" });
    } else {
      chrome.action.setBadgeText({ text: "" });
    }
  } catch (_) {}
}

async function runOneIdleCrawlStep() {
  if (lastCrawlStatus.running) return;
  try {
    const q = await callLocalApi("/api/doujin/crawl_queue", "GET");
    if (!q || !q.ok) return;

    // 1. 低頻自然保活＋登入狀態檢查（每 30 分鐘最多檢查一次，絕不存帳密）
    if (q.keepalive_enabled !== false && (Date.now() - lastKeepaliveTs) > 30 * 60 * 1000) {
      lastKeepaliveTs = Date.now();
      await checkStoreAuth("melonbooks");
      await checkStoreAuth("toranoana");
    }

    if (!q.enabled || !Array.isArray(q.tasks) || !q.tasks.length) {
      return;
    }
    const idleMs = (Number(q.idle_sec) || 300) * 1000;
    if (Date.now() - lastStoreActivityTs < idleMs) {
      return;
    }
    // 確認目前沒有使用者正在聚焦瀏覽哈密瓜或虎之穴分頁
    const activeTabs = await chrome.tabs.query({ active: true });
    const viewingStore = activeTabs.some((t) =>
      String(t.url || "").includes("melonbooks.co.jp") || String(t.url || "").includes("toranoana.jp")
    );
    if (viewingStore) return;

    // 過濾掉已偵測登出之商店任務（自動暫停、絕不硬撞風控）
    const task = q.tasks.find((t) => {
      const st = t.store || (t.kind === "melon_circle" ? "melonbooks" : "toranoana");
      return storeAuthCache[st]?.logged_in !== false;
    });
    if (!task) {
      lastCrawlStatus.last_result = "⚠️ 商店已登出，自動暫停巡檢";
      updateExtBadge();
      return;
    }

    const stKey = task.store || (task.kind === "melon_circle" ? "melonbooks" : "toranoana");
    lastCrawlStatus.running = true;
    lastCrawlStatus.last_target = `${task.circle_name || task.circle_id} (${task.kind})`;

    const resp = await fetch(task.url, { credentials: "include", redirect: "follow" });
    if (resp.ok) {
      const html = await resp.text();
      const authChk = detectStoreAuthFromHtml(stKey, html, resp.url || task.url);
      if (!authChk.logged_in) {
        storeAuthCache[stKey] = { ...authChk, checked_at: new Date().toLocaleTimeString() };
        await callLocalApi("/api/doujin/auth_status", "POST", { store: stKey, ...authChk }).catch(() => null);
        lastCrawlStatus.last_result = `⚠️ ${stKey} 登入已過期，已自動暫停`;
        updateExtBadge();
        return;
      }
      const parsed = task.kind === "melon_circle"
        ? parseMelonCircleHtml(html, task.circle_id)
        : parseToraCircleHtml(html, task.circle_id);
      if ((parsed.circles && parsed.circles.length) || (parsed.works && parsed.works.length)) {
        // v4.13.0：對列表頁缺發售日的前 3 筆最新作品補查單頁精準「発売日」，讓期間把關 100% 準確
        const missingDateWorks = (parsed.works || []).filter((w) => !w.release_date && w.url).slice(0, 3);
        for (const w of missingDateWorks) {
          try {
            const pResp = await fetch(w.url, { credentials: "include" });
            if (pResp.ok) {
              const pHtml = await pResp.text();
              const dm = pHtml.match(/(?:発売日|発行日)[\s\S]{0,60}?(20\d{2})\s*[-/年.]\s*(\d{1,2})\s*[-/月.]\s*(\d{1,2})/i);
              if (dm) {
                w.release_date = `${dm[1]}-${String(dm[2]).padStart(2, "0")}-${String(dm[3]).padStart(2, "0")}`;
              }
            }
          } catch (_) {}
        }
        const ing = await callLocalApi("/api/doujin/works/ingest", "POST", { ...parsed, source: "scheduled_crawl" });
        const newCnt = Number((ing && ing.new_releases_count) || 0);
        if (newCnt > 0) {
          lastCrawlStatus.new_releases_found += newCnt;
          lastCrawlStatus.last_result = `🆕 發現 ${newCnt} 本社團新刊！（共 ${parsed.works.length} 筆）`;
        } else {
          lastCrawlStatus.last_result = `✅ 已更新 ${parsed.works.length} 筆作品`;
        }
      } else {
        lastCrawlStatus.last_result = "✅ 本輪無變動";
      }
    } else {
      lastCrawlStatus.last_result = `⚠️ HTTP ${resp.status}`;
    }
    lastCrawlStatus.last_run = new Date().toLocaleTimeString();
    updateExtBadge();
  } catch (err) {
    lastCrawlStatus.last_result = `⚠️ ${String(err).slice(0, 60)}`;
  } finally {
    lastCrawlStatus.running = false;
  }
}

function parseBookwalkerListHtml(html, defaultCat) {
  const clean = (s) => String(s || "").replace(/<[^>]+>/g, " ").replace(/&amp;/g, "&").replace(/&quot;/g, '"').replace(/&#039;/g, "'").replace(/&nbsp;/g, " ").replace(/\s+/g, " ").trim();
  const out = [];
  const seen = new Set();
  const chunks = String(html || "").split(/class=["'][^"']*book_package[^"']*["']/i).slice(1);
  for (const ck of chunks) {
    const seg = ck.slice(0, 3200);
    const mPid = seg.match(/href=["'][^"']*\/product\/(\d+)/i);
    if (!mPid) continue;
    const pid = mPid[1];
    if (seen.has(pid)) continue;
    const mTitle = seg.match(/<h4[^>]*class=["'][^"']*bookname[^"']*["'][^>]*>([\s\S]*?)<\/h4>/i);
    const title = mTitle ? clean(mTitle[1]) : "";
    if (!title) continue;
    seen.add(pid);
    const mAuth = seg.match(/<h5[^>]*class=["'][^"']*booknamesub[^"']*["'][^>]*>([\s\S]*?)<\/h5>/i);
    const mCurP = seg.match(/class=["'][^"']*bprice-current[^"']*["'][^>]*>([\s\S]*?)<\/span>/i);
    const mOrigP = seg.match(/class=["'][^"']*bprice-origin[^"']*["'][^>]*>([\s\S]*?)<\/del>/i);
    const pCur = mCurP ? parseInt(clean(mCurP[1]).replace(/[^\d]/g, ""), 10) || "" : "";
    const pOrig = mOrigP ? parseInt(clean(mOrigP[1]).replace(/[^\d]/g, ""), 10) || "" : "";
    const badges = [];
    if (/紙電同步/.test(seg)) badges.push("紙電同步");
    if (/已完結/.test(seg)) badges.push("已完結");
    out.push({
      title,
      author: mAuth ? clean(mAuth[1]) : "",
      list_price: pOrig || pCur,
      sale_price: pCur || pOrig,
      category: defaultCat,
      badges,
      url: `https://www.bookwalker.com.tw/product/${pid}`,
      image_url: `https://taiwan-image.bookwalker.com.tw/product/${pid}/${pid}_1.jpg`,
    });
  }
  return out;
}

async function syncBookwalkerNewbooksFromBrowser() {
  const targets = [
    { url: "https://www.bookwalker.com.tw/search?order=sell_desc&m=3", cat: "輕小說" },
    { url: "https://www.bookwalker.com.tw/search?order=sell_desc&m=2", cat: "漫畫" },
    { url: "https://www.bookwalker.com.tw/block/47", cat: "輕小說" },
  ];
  const all = [];
  const seen = new Set();
  for (const t of targets) {
    try {
      const resp = await fetch(t.url, { credentials: "include" });
      if (!resp.ok || resp.status === 202) continue;
      const html = await resp.text();
      for (const it of parseBookwalkerListHtml(html, t.cat)) {
        if (!seen.has(it.url)) {
          seen.add(it.url);
          all.push(it);
        }
      }
    } catch (_) {}
  }
  if (!all.length) {
    return { ok: false, error: "目前未讀到新書列表（請先在瀏覽器開啟任一 BOOK☆WALKER 頁面通過驗證後再按一次，或直接點頁面上的同步橫幅）" };
  }
  return await callLocalApi("/api/books/ingest_ebook_newbooks", "POST", { items: all });
}

function cleanMelonCoverUrlBg(rawUrl) {
  let u = String(rawUrl || "").trim();
  if (!u) return "";
  if (u.startsWith("//")) u = "https:" + u;
  if (/(?:now_printing|noimage|no_image|18ban|adult_alert|caution)/i.test(u)) return "";
  try {
    const parsed = new URL(u);
    if (parsed.hostname.includes("melonbooks") && parsed.pathname.includes("resize_image.php")) {
      const imgParam = parsed.searchParams.get("image");
      if (imgParam) {
        return `https://${parsed.hostname}${parsed.pathname}?image=${encodeURIComponent(imgParam)}`;
      }
    }
    return parsed.href;
  } catch (_) {
    return u;
  }
}

function parseMelonDetailHtmlBg(html) {
  const clean = (s) => String(s || "").replace(/<[^>]+>/g, " ").replace(/&amp;/g, "&").replace(/&quot;/g, '"').replace(/&nbsp;/g, " ").replace(/\s+/g, " ").trim();
  const roleNoise = new Set(["原作", "作画", "作畫", "漫画", "漫畫", "イラスト", "キャラクター原案", "キャラ原案", "ネーム構成", "ネーム", "構成", "監修", "原案", "著", "絵", "繪", "文", "插畫", "繪者", "譯者", "編劇", "腳本", "劇本", "責任編集", "編集", "アンソロジー", "他", "ほか", "など"]);
  const cleanAuthor = (s) => {
    let t = clean(s).replace(/^(?:キャラクター原案|キャラ原案|ネーム構成|原作|作画|作畫|漫画|漫畫|イラスト|構成|監修|原案|著|絵|文)\s*[:：／/\s]+/i, "").trim();
    return (!t || roleNoise.has(t)) ? "" : t;
  };
  let circleName = "";
  let melonCircleId = "";
  let publisher = "";
  let labelName = "";
  const authors = [];
  let releaseDate = "";
  const reRow = /<tr[^>]*>[\s\S]*?<th[^>]*>([\s\S]*?)<\/th>[\s\S]*?<td[^>]*>([\s\S]*?)<\/td>[\s\S]*?<\/tr>/gi;
  let m;
  while ((m = reRow.exec(html)) !== null) {
    const th = clean(m[1]);
    const tdHtml = m[2];
    const td = clean(tdHtml);
    if (!th || !td) continue;
    if (th.includes("サークル名")) {
      const mc = tdHtml.match(/circle_id=(\d+)/i);
      if (mc) melonCircleId = mc[1];
      const ma = tdHtml.match(/<a[^>]*circle_id=[^>]*>([\s\S]*?)<\/a>/i);
      circleName = cleanCircleNameBg(ma ? clean(ma[1]) : td);
    } else if (th.includes("出版社")) {
      const ma = tdHtml.match(/<a[^>]*>([\s\S]*?)<\/a>/i);
      publisher = cleanCircleNameBg(ma ? clean(ma[1]) : td);
    } else if (th.includes("レーベル")) {
      const ma = tdHtml.match(/<a[^>]*>([\s\S]*?)<\/a>/i);
      labelName = cleanCircleNameBg(ma ? clean(ma[1]) : td);
    } else if (th.includes("作家名")) {
      const reA = /<a[^>]*text_type=author[^>]*>([\s\S]*?)<\/a>/gi;
      let ma;
      while ((ma = reA.exec(tdHtml)) !== null) {
        const nm = cleanAuthor(ma[1]);
        if (nm && !authors.includes(nm)) authors.push(nm);
      }
      if (!authors.length) {
        td.split(/[,、/\n]+/).forEach((x) => { const s = cleanAuthor(x); if (s && !authors.includes(s)) authors.push(s); });
      }
    } else if (th.includes("発行日") && !releaseDate) {
      const md = td.match(/(20\d{2}|19\d{2})[\/\-年](\d{1,2})[\/\-月](\d{1,2})/);
      if (md) releaseDate = `${md[1]}-${String(md[2]).padStart(2, "0")}-${String(md[3]).padStart(2, "0")}`;
    }
  }
  const isCommercial = (!circleName && Boolean(publisher || labelName)) || isCommercialImprintNameBg(circleName);
  const finalPub = publisher || (isCommercial ? (labelName || circleName) : "");
  // v4.4.1：嚴格優先從 .item-img 商品主圖區塊擷取封面，避免誤抓頁首或側欄推薦書縮圖
  let coverUrl = "";
  const itemImgBlock = html.match(/<div[^>]*class=["'][^"']*item-img[^"']*["'][^>]*>[\s\S]{0,6000}?<\/div>/i);
  if (itemImgBlock) {
    const mMain = itemImgBlock[0].match(/(?:src|data-src)=["']([^"']*melonbooks\.akamaized\.net\/user_data\/packages\/resize_image\.php\?[^"']+)["']/i);
    if (mMain) coverUrl = cleanMelonCoverUrlBg(mMain[1].replace(/&amp;/g, "&"));
  }
  if (!coverUrl) {
    const mOg = html.match(/property=["']og:image["'][^>]*content=["']([^"']+)["']/i)
      || html.match(/src=["']([^"']*melonbooks\.akamaized\.net\/user_data\/packages\/resize_image\.php\?[^"']+)["']/i);
    if (mOg) coverUrl = cleanMelonCoverUrlBg(mOg[1].replace(/&amp;/g, "&"));
  }
  return {
    is_commercial: isCommercial,
    circle_name: isCommercial ? "" : circleName,
    melon_circle_id: isCommercial ? "" : melonCircleId,
    publisher: finalPub,
    authors,
    release_date: releaseDate,
    cover_url: coverUrl,
  };
}

function parseToraDetailHtmlBg(html) {
  const clean = (s) => String(s || "").replace(/<[^>]+>/g, " ").replace(/&amp;/g, "&").replace(/&nbsp;/g, " ").replace(/\s+/g, " ").trim();
  let circleName = "";
  let toraCircleId = "";
  let publisher = "";
  const authors = [];
  let releaseDate = "";
  const reRow = /<tr[^>]*>[\s\S]*?<t[hd][^>]*>([\s\S]*?)<\/t[hd]>[\s\S]*?<td[^>]*>([\s\S]*?)<\/td>[\s\S]*?<\/tr>/gi;
  let m;
  while ((m = reRow.exec(html)) !== null) {
    const th = clean(m[1]);
    const tdHtml = m[2];
    const td = clean(tdHtml);
    if (th.includes("サークル")) {
      const mc = tdHtml.match(/\/cot\/circle\/(\d+)/i);
      if (mc) toraCircleId = mc[1];
      const ma = tdHtml.match(/<a[^>]*\/cot\/circle\/[^>]*>([\s\S]*?)<\/a>/i);
      circleName = cleanCircleNameBg(ma ? clean(ma[1]) : td);
    } else if (th.includes("出版社") || th.includes("メーカー") || th.includes("レーベル")) {
      if (!publisher) publisher = cleanCircleNameBg(td);
    } else if (th.includes("作家")) {
      const reA = /<a[^>]*spec-actor[^>]*>([\s\S]*?)<\/a>/gi;
      let ma;
      while ((ma = reA.exec(tdHtml)) !== null) {
        const nm = clean(ma[1]);
        if (nm && !authors.includes(nm)) authors.push(nm);
      }
      if (!authors.length) {
        td.split(/[,、/\n]+/).forEach((x) => { const s = x.trim(); if (s && !authors.includes(s)) authors.push(s); });
      }
    } else if (th.includes("発行日") && !releaseDate) {
      const md = td.match(/(20\d{2}|19\d{2})[\/\-年](\d{1,2})[\/\-月](\d{1,2})/);
      if (md) releaseDate = `${md[1]}-${String(md[2]).padStart(2, "0")}-${String(md[3]).padStart(2, "0")}`;
    }
  }
  const isCommercial = (!circleName && Boolean(publisher)) || isCommercialImprintNameBg(circleName);
  const finalPub = publisher || (isCommercial ? circleName : "");
  const mImg = html.match(/https?:\/\/ecdnimg\.toranoana\.jp\/[^\s"'<>]+/i);
  return {
    is_commercial: isCommercial,
    circle_name: isCommercial ? "" : circleName,
    tora_circle_id: isCommercial ? "" : toraCircleId,
    publisher: finalPub,
    authors,
    release_date: releaseDate,
    cover_url: mImg ? mImg[0] : "",
  };
}

// v4.4.1：真正背景分段校正（每 10 本即時存檔至 BookTracker ＋ chrome.storage.local 斷點續跑 ＋ alarms 防休眠，關掉 Popup 照樣穩定跑完）
let auditWorkerActive = false;
let auditStopFlag = false;

async function getAuditStateBg() {
  try {
    const r = await chrome.storage.local.get(["bt_audit_state"]);
    return r.bt_audit_state || { running: false, done: 0, total: 0, updated: 0, fixed_commercial: 0, removed_circles: 0, fixed_authors: 0, fixed_covers: 0, failed: 0, last_message: "" };
  } catch (_) {
    return { running: false, done: 0, total: 0 };
  }
}

async function saveAuditStateBg(st) {
  try { await chrome.storage.local.set({ bt_audit_state: st }); } catch (_) {}
  try {
    if (st.running && st.total > 0) {
      chrome.action.setBadgeText({ text: String(st.done) });
      chrome.action.setBadgeBackgroundColor({ color: "#f59e0b" });
    } else {
      updateExtBadge();
    }
  } catch (_) {}
}

async function runAuditBackgroundLoop() {
  if (auditWorkerActive) return;
  const stor = await chrome.storage.local.get(["bt_audit_state", "bt_audit_queue"]);
  const st = stor.bt_audit_state;
  const queue = Array.isArray(stor.bt_audit_queue) ? stor.bt_audit_queue : [];
  if (!st || !st.running || !queue.length) {
    if (st && st.running) {
      st.running = false;
      st.finished_at = new Date().toLocaleTimeString();
      await saveAuditStateBg(st);
    }
    try { chrome.alarms.clear("bt_audit_keepalive"); } catch (_) {}
    return;
  }

  auditWorkerActive = true;
  auditStopFlag = false;
  const CHUNK_SIZE = 10;
  let chunk = [];

  const flushChunk = async (isFinal = false) => {
    if (!chunk.length) return;
    const batch = chunk.slice();
    chunk = [];
    try {
      const applied = await callLocalApi("/api/doujin/apply_store_audit", "POST", { items: batch, defer_sync: !isFinal });
      if (applied && applied.ok) {
        st.updated = (st.updated || 0) + Number(applied.updated || 0);
        st.fixed_commercial = (st.fixed_commercial || 0) + Number(applied.fixed_commercial || 0);
        st.removed_circles = (st.removed_circles || 0) + Number(applied.removed_circles || 0);
        st.fixed_authors = (st.fixed_authors || 0) + Number(applied.fixed_authors || 0);
        st.fixed_covers = (st.fixed_covers || 0) + Number(applied.fixed_covers || 0);
      }
    } catch (err) {
      st.last_error = String(err && err.message || err).slice(0, 80);
    }
  };

  try {
    while (st.done < queue.length && !auditStopFlag) {
      const t = queue[st.done];
      st.current_title = t.orig_title || "";
      try {
        const resp = await fetch(t.url, { credentials: "include", redirect: "follow" });
        if (resp.ok) {
          const html = await resp.text();
          const parsed = t.store === "melonbooks" ? parseMelonDetailHtmlBg(html) : parseToraDetailHtmlBg(html);
          chunk.push({
            sheet_type: t.sheet_type,
            record_id: t.record_id,
            book_key: t.book_key,
            orig_title: t.orig_title,
            orig_isbn: t.orig_isbn,
            ...parsed,
          });
        } else {
          st.failed = (st.failed || 0) + 1;
        }
      } catch (_) {
        st.failed = (st.failed || 0) + 1;
      }
      st.done += 1;

      if (chunk.length >= CHUNK_SIZE || st.done >= queue.length) {
        await flushChunk(st.done >= queue.length);
        st.last_message = `進度 ${st.done}/${st.total}｜商業歸位 ${st.fixed_commercial}・補繪師 ${st.fixed_authors}・重抓封面 ${st.fixed_covers}`;
        await saveAuditStateBg(st);
      }
      await new Promise((r) => setTimeout(r, 150));
    }

    await flushChunk(true);
    let postAuditTriggered = false;
    if (!auditStopFlag) {
      try {
        const pa = await callLocalApi("/api/doujin/start_local_audit", "POST", { mode: "post_audit" });
        postAuditTriggered = Boolean(pa && pa.ok && pa.started);
      } catch (_) {}
    }
    st.running = false;
    st.current_title = "";
    st.finished_at = new Date().toLocaleTimeString();
    st.last_message = auditStopFlag
      ? `⏹️ 已手動暫停（已存 ${st.done}/${st.total} 本：商業歸位 ${st.fixed_commercial}・補繪師 ${st.fixed_authors}・封面 ${st.fixed_covers}）`
      : `✅ 階段 1 商品頁校正完成（${st.done}/${st.total} 本：商業歸位 ${st.fixed_commercial}・補繪師 ${st.fixed_authors}・封面 ${st.fixed_covers}）${postAuditTriggered ? "；已自動交棒本機執行階段 2 補繪師＋階段 3 社團清單救簽名書封面！" : "！"}`;
    await saveAuditStateBg(st);
    await chrome.storage.local.remove(["bt_audit_queue"]);
    try { chrome.alarms.clear("bt_audit_keepalive"); } catch (_) {}
  } finally {
    auditWorkerActive = false;
  }
}

async function startAuditStoreBooksBg() {
  const cur = await getAuditStateBg();
  if (cur.running && auditWorkerActive) {
    return { ok: true, started: true, already_running: true, state: cur };
  }
  const res = await callLocalApi("/api/doujin/store_audit_targets?sweep=1", "GET");
  if (!res || !res.ok) return res || { ok: false, error: "無法取得待校正清單" };
  const targets = Array.isArray(res.targets) ? res.targets : [];
  if (!targets.length) {
    const emptySt = { running: false, done: 0, total: 0, updated: 0, fixed_commercial: 0, removed_circles: 0, fixed_authors: 0, fixed_covers: 0, failed: 0, last_message: "目前書單內沒有哈密瓜／虎之穴商品連結" };
    await saveAuditStateBg(emptySt);
    return { ok: true, started: false, state: emptySt };
  }
  const initSt = {
    running: true,
    done: 0,
    total: targets.length,
    updated: 0,
    fixed_commercial: 0,
    removed_circles: 0,
    fixed_authors: 0,
    fixed_covers: 0,
    failed: 0,
    current_title: "啟動背景校正中...",
    started_at: new Date().toLocaleTimeString(),
    finished_at: "",
    last_message: `已啟動背景分段校正（共 ${targets.length} 本，每 10 本即時存檔，可放心關閉此視窗）`,
  };
  await chrome.storage.local.set({ bt_audit_queue: targets, bt_audit_state: initSt });
  await saveAuditStateBg(initSt);
  try { chrome.alarms.create("bt_audit_keepalive", { periodInMinutes: 1 }); } catch (_) {}
  // 非同步背景啟動，不阻塞 Popup sendResponse
  runAuditBackgroundLoop();
  return { ok: true, started: true, state: initSt };
}

function _stripHtmlTagsBg(s) {
  return String(s || "")
    .replace(/<[^>]+>/g, " ")
    .replace(/&amp;/g, "&")
    .replace(/&lt;/g, "<")
    .replace(/&gt;/g, ">")
    .replace(/&quot;/g, '"')
    .replace(/&#39;/g, "'")
    .replace(/&nbsp;/g, " ")
    .replace(/\s+/g, " ")
    .trim();
}

function parseBooksComListHtmlBg(html, categoryLabel) {
  const items = [];
  const seen = new Set();
  // 依實測 DOM 切分 div.item（近期新書主要列表）
  const parts = String(html || "").split(/<div\s+class="item(?:\s+last)?">/i);
  for (let i = 1; i < parts.length; i++) {
    const block = parts[i].slice(0, 3200);
    const titleM = block.match(/<h4[^>]*>\s*<a[^>]*href="([^"]*\/products\/[^"]+)"[^>]*>([\s\S]*?)<\/a>/i);
    if (!titleM) continue;
    let url = titleM[1].trim();
    if (url.startsWith("//")) url = "https:" + url;
    else if (url.startsWith("/")) url = "https://www.books.com.tw" + url;
    url = url.split("?")[0];
    if (seen.has(url)) continue;
    const title = _stripHtmlTagsBg(titleM[2]);
    if (!title || title.length < 2) continue;
    const isEbook = /\/products\/E05/i.test(url) || title.includes("電子書");
    if (isEbook) continue;

    let author = "";
    let publisher = "";
    let publishDate = "";
    const infoM = block.match(/<li\s+class="info"[^>]*>([\s\S]*?)<\/li>/i);
    if (infoM) {
      const infoHtml = infoM[1];
      const aAuth = infoHtml.match(/<a[^>]*adv_author[^>]*>([\s\S]*?)<\/a>/i) || infoHtml.match(/<a[^>]*>([\s\S]*?)<\/a>/i);
      if (aAuth) author = _stripHtmlTagsBg(aAuth[1]);
      const spanM = infoHtml.match(/<span[^>]*>([\s\S]*?)<\/span>/i);
      if (spanM) {
        const pubA = spanM[1].match(/<a[^>]*>([\s\S]*?)<\/a>/i);
        if (pubA) publisher = _stripHtmlTagsBg(pubA[1]);
        const dM = _stripHtmlTagsBg(spanM[1]).match(/(20\d{2})[-/年](\d{1,2})[-/月](\d{1,2})/);
        if (dM) publishDate = `${dM[1]}-${String(dM[2]).padStart(2, "0")}-${String(dM[3]).padStart(2, "0")}`;
      }
    }
    const priceM = block.match(/<li\s+class="set2"[^>]*>([\s\S]*?)<\/li>/i);
    let salePrice = null;
    let listPrice = null;
    if (priceM) {
      const pt = _stripHtmlTagsBg(priceM[1]).replace(/\s+/g, "");
      const sm = pt.match(/(?:折|特價|優惠價)[^\d元]{0,6}(\d{2,5})元/) || pt.match(/(\d{2,5})元/);
      if (sm) salePrice = parseInt(sm[1], 10);
      const dm = pt.match(/(\d{2})折/);
      if (salePrice && dm) {
        const d = parseInt(dm[1], 10);
        if (d >= 50 && d <= 99) listPrice = Math.round(salePrice / (d / 100));
      }
    }
    let imageUrl = "";
    const imgM = block.match(/data-original="([^"]+)"/i) || block.match(/<img[^>]*class="cover"[^>]*src="(https?:\/\/[^"]+)"/i);
    if (imgM) {
      const rawImg = imgM[1].replace(/&amp;/g, "&");
      const inner = rawImg.match(/i=(https?:\/\/[^&]+)/);
      imageUrl = inner ? `https://im2.book.com.tw/image/getImage?i=${inner[1]}` : rawImg.split("?")[0];
    }
    seen.add(url);
    items.push({
      store: "博客來",
      title,
      author,
      publisher,
      publish_date: publishDate,
      list_price: listPrice,
      sale_price: salePrice,
      image_url: imageUrl,
      url,
      category: categoryLabel,
      is_ebook: false,
    });
  }
  return items;
}

async function syncBooksComNewbooksFromBrowser(opts = {}) {
  const skipEnrich = Boolean(opts && opts.skipEnrich);
  const targets = [
    { cat: "輕小說", url: "https://www.books.com.tw/web/books_nbtopm_15/?o=1&v=1&page=1" },
    { cat: "輕小說", url: "https://www.books.com.tw/web/books_nbtopm_15/?o=1&v=1&page=2" },
    { cat: "漫畫", url: "https://www.books.com.tw/web/books_nbtopm_16/?o=1&v=1&page=1" },
    { cat: "漫畫", url: "https://www.books.com.tw/web/books_nbtopm_16/?o=1&v=1&page=2" },
  ];
  const allItems = [];
  const seenUrl = new Set();
  let cfBlocked = false;

  for (const t of targets) {
    try {
      const resp = await fetch(t.url, { credentials: "include" });
      if (resp.status === 403 || resp.headers.get("cf-mitigated")) {
        cfBlocked = true;
        break;
      }
      if (!resp.ok) continue;
      const html = await resp.text();
      if (/Just a moment|cf-browser-verification|challenge-platform/i.test(html.slice(0, 4000))) {
        cfBlocked = true;
        break;
      }
      const parsed = parseBooksComListHtmlBg(html, t.cat);
      for (const it of parsed) {
        if (it.url && !seenUrl.has(it.url)) {
          seenUrl.add(it.url);
          allItems.push(it);
        }
      }
    } catch (_) {}
  }

  if (!allItems.length) {
    if (cfBlocked) {
      await chrome.storage.local.set({ bt_books_cf_blocked_ts: Date.now() }).catch(() => null);
    }
    return {
      ok: false,
      blocked: cfBlocked,
      error: cfBlocked
        ? "博客來目前需先於瀏覽器分頁正常載入一次（請點下方快捷連結開啟新書頁，確認畫面顯示後點「📥 送入每日新書」或再按一次同步）"
        : "未讀取到博客來新書資料，請先開啟任一博客來新書分頁後重試",
    };
  }

  await chrome.storage.local.set({
    bt_books_list_sync_ts: Date.now(),
    bt_books_cf_blocked_ts: 0,
  }).catch(() => null);

  const ingestRes = await callLocalApi("/api/books/ingest_store_newbooks", "POST", {
    store: "博客來",
    store_id: "books",
    items: allItems,
  });
  // 第 2 階段：列表批發合併完 Discord 速報後，再溫和補完剩餘仍缺核心欄位的單頁（不阻塞主回應）
  if (!skipEnrich) {
    try {
      await enrichPendingBooksComFromBrowser(10);
    } catch (_) {}
  }
  return ingestRes;
}

function parseBooksComProductHtmlBg(html, url) {
  const out = { url, ok: true, isbn: "", author: "", illustrator: "", publisher: "", publish_date: "", list_price: "", sale_price: "", image_url: "" };
  const s = String(html || "");
  if (!s) return { url, ok: false };
  // 1. JSON-LD (schema.org/Book)
  const ldRe = /<script[^>]*type=["']application\/ld\+json["'][^>]*>([\s\S]*?)<\/script>/gi;
  let m;
  while ((m = ldRe.exec(s)) !== null) {
    try {
      const obj = JSON.parse(m[1].trim());
      const arr = Array.isArray(obj) ? obj : [obj];
      for (const node of arr) {
        if (!node || typeof node !== "object") continue;
        if (!out.isbn && (node.isbn || node.gtin13)) {
          const digits = String(node.isbn || node.gtin13).replace(/[^0-9Xx]/g, "");
          if (digits.length === 13 || digits.length === 10) out.isbn = digits;
        }
        if (!out.author && node.author) {
          if (Array.isArray(node.author)) out.author = node.author.map(a => (a && a.name) || a).filter(Boolean).join(" / ");
          else if (typeof node.author === "object" && node.author.name) out.author = String(node.author.name);
          else if (typeof node.author === "string") out.author = node.author;
        }
        if (!out.publisher && node.publisher) {
          out.publisher = (typeof node.publisher === "object" && node.publisher.name) ? String(node.publisher.name) : String(node.publisher);
        }
        if (!out.publish_date && node.datePublished) {
          const dm = String(node.datePublished).match(/(20\d{2}|19\d{2})[-/](\d{1,2})[-/](\d{1,2})/);
          if (dm) out.publish_date = `${dm[1]}-${dm[2].padStart(2, "0")}-${dm[3].padStart(2, "0")}`;
        }
        if (!out.image_url && node.image) {
          const im = Array.isArray(node.image) ? node.image[0] : node.image;
          if (typeof im === "string" && im.startsWith("http")) out.image_url = im;
        }
        if (node.offers) {
          const off = Array.isArray(node.offers) ? node.offers[0] : node.offers;
          if (off && off.price && !out.sale_price) out.sale_price = String(off.price).replace(/[^\d]/g, "");
        }
      }
    } catch (_) {}
  }
  // 2. HTML 書目欄位補齊
  if (!out.isbn) {
    const im = s.match(/ISBN(?:13)?\s*[：:]\s*([0-9\-]{10,17})/i);
    if (im) out.isbn = im[1].replace(/[^0-9Xx]/g, "");
  }
  if (!out.illustrator) {
    const ilm = s.match(/(?:繪者|繪師|插畫)\s*[：:]\s*(?:<[^>]+>\s*)*([^<\n\r]{1,40})/i);
    if (ilm) out.illustrator = ilm[1].replace(/\s+/g, " ").trim();
  }
  if (!out.publisher) {
    const pm = s.match(/出版社\s*[：:]\s*(?:<[^>]+>)*\s*([^<\r\n]+)/i);
    if (pm) out.publisher = _stripHtmlTagsBg(pm[1]).trim();
  }
  if (!out.publish_date) {
    const dm = s.match(/出版日期\s*[：:]\s*(20\d{2}|19\d{2})[/-](\d{1,2})[/-](\d{1,2})/i);
    if (dm) out.publish_date = `${dm[1]}-${dm[2].padStart(2, "0")}-${dm[3].padStart(2, "0")}`;
  }
  if (!out.list_price) {
    const lpm = s.match(/定價\s*[：:]\s*(?:<[^>]+>)*\s*(\d{2,5})\s*元/i);
    if (lpm) out.list_price = lpm[1];
  }
  if (!out.sale_price) {
    const spm = s.match(/優惠價\s*[：:]\s*(?:<[^>]+>)*\s*(?:\d+\s*折\s*)?(?:<[^>]+>)*\s*(\d{2,5})\s*元/i);
    if (spm) out.sale_price = spm[1];
  }
  if (!out.image_url) {
    const ogm = s.match(/<meta[^>]+property=["']og:image["'][^>]+content=["']([^"']+)["']/i);
    if (ogm && ogm[1].startsWith("http")) out.image_url = ogm[1].replace(/&amp;/g, "&");
  }
  return out;
}

let _booksEnrichRunning = false;
async function enrichPendingBooksComFromBrowser(maxItems = 6, preloadedItems = null) {
  if (_booksEnrichRunning) return { ok: true, busy: true };
  _booksEnrichRunning = true;
  try {
    let items = Array.isArray(preloadedItems) ? preloadedItems : null;
    if (!items) {
      const pend = await callLocalApi(`/api/books/ext_pending_enrich?limit=${maxItems}`, "GET");
      items = (pend && pend.ok && Array.isArray(pend.items)) ? pend.items : [];
    }
    if (!items.length) return { ok: true, enriched: 0 };
    const results = [];
    let hitCf = false;
    for (let i = 0; i < items.length; i++) {
      const it = items[i];
      if (!it || !it.url) continue;
      try {
        const resp = await fetch(it.url, { credentials: "include" });
        if (resp.status === 403 || resp.headers.get("cf-mitigated")) {
          hitCf = true;
          break;
        }
        if (!resp.ok) {
          results.push({ url: it.url, ok: false });
          continue;
        }
        const html = await resp.text();
        if (/Just a moment|cf-browser-verification|challenge-platform/i.test(html.slice(0, 4000))) {
          hitCf = true;
          break;
        }
        const parsed = parseBooksComProductHtmlBg(html, it.url);
        parsed.book_key = it.book_key || "";
        results.push(parsed);
      } catch (_) {}
      if (i + 1 < items.length) {
        await new Promise((r) => setTimeout(r, 1100));
      }
    }
    if (hitCf) {
      await chrome.storage.local.set({ bt_books_cf_blocked_ts: Date.now() }).catch(() => null);
    }
    if (!results.length) return { ok: true, enriched: 0, blocked: hitCf };
    return await callLocalApi("/api/books/ext_apply_enrich", "POST", { items: results });
  } finally {
    _booksEnrichRunning = false;
  }
}

let _booksPipelineRunning = false;
async function runBooksComBackgroundPipeline() {
  if (_booksPipelineRunning || _booksEnrichRunning) return;
  _booksPipelineRunning = true;
  try {
    const storeState = await chrome.storage.local.get(["bt_books_list_sync_ts", "bt_books_cf_blocked_ts"]).catch(() => ({}));
    const now = Date.now();
    const lastCfTs = Number(storeState.bt_books_cf_blocked_ts || 0);
    // 若先前碰到 Cloudflare 驗證頁，禮貌冷卻 60 分鐘不硬撞（手動點同步或重開博客來分頁後即解除）
    if (lastCfTs > 0 && (now - lastCfTs) < 60 * 60 * 1000) {
      return;
    }

    const pend = await callLocalApi("/api/books/ext_pending_enrich?limit=6", "GET").catch(() => null);
    if (!pend || !pend.ok) return;

    const lastListTs = Number(storeState.bt_books_list_sync_ts || 0);
    const listCooldownOk = (now - lastListTs) >= 15 * 60 * 1000;
    let itemsToEnrich = Array.isArray(pend.items) ? pend.items : [];

    // 第 1 階段（最高優先）：若需要更新博客來新書列表且不在 15 分鐘防連發冷卻中，
    // 先抓 4 頁新書列表批發合併補齊 Discord 速報，大幅減少後續單頁查詢！
    if (pend.needs_list_sync && listCooldownOk) {
      await chrome.storage.local.set({ bt_books_list_sync_ts: now }).catch(() => null);
      const listRes = await syncBooksComNewbooksFromBrowser({ skipEnrich: true }).catch(() => null);
      if (listRes && listRes.blocked) {
        return; // 遇驗證頁立即停手，絕不接著硬查單頁
      }
      if (listRes && listRes.ok) {
        // 列表批發合併完成後重新領取「真正仍缺核心欄位」的剩餘項目
        const pendAfter = await callLocalApi("/api/books/ext_pending_enrich?limit=6", "GET").catch(() => null);
        itemsToEnrich = (pendAfter && pendAfter.ok && Array.isArray(pendAfter.items)) ? pendAfter.items : [];
      }
    }

    // 第 2 階段：僅對列表批發後仍缺核心欄位（選項 A）的書籍做溫和單頁補完
    if (itemsToEnrich.length > 0) {
      await enrichPendingBooksComFromBrowser(6, itemsToEnrich);
    }
  } finally {
    _booksPipelineRunning = false;
  }
}

// ==================== v5.0.4（方案 B）：博客來即時條碼／書名代搜中繼 ====================
function parseBooksComSearchHtmlBg(html, queryIsbn = "") {
  const out = [];
  const seenUrl = new Set();
  const s = String(html || "");
  if (!s) return out;
  const blocks = s.split(/<div[^>]+class=["'][^"']*\btable-td\b[^"']*["'][^>]*>/i).slice(1, 10);
  const scanBlocks = blocks.length ? blocks : s.split(/<tr[^>]*id=["']itemlist_/i).slice(1, 10);

  for (const blk of scanBlocks) {
    const mLink = blk.match(/<h4[^>]*>[\s\S]*?<a[^>]+href=["']([^"']*books\.com\.tw\/(?:redirect\/move\/key\/[^"']+|products\/[^"']+))["'][^>]*>([\s\S]*?)<\/a>/i)
      || blk.match(/<a[^>]+href=["'](https?:\/\/www\.books\.com\.tw\/products\/[A-Za-z0-9]+[^"']*)["'][^>]*title=["']([^"']+)["']/i)
      || blk.match(/<a[^>]+href=["'](\/\/www\.books\.com\.tw\/products\/[A-Za-z0-9]+[^"']*)["'][^>]*>([\s\S]*?)<\/a>/i);
    if (!mLink) continue;
    let rawHref = String(mLink[1] || "").replace(/&amp;/g, "&").trim();
    if (rawHref.startsWith("//")) rawHref = "https:" + rawHref;
    let prodUrl = rawHref;
    const mProdId = rawHref.match(/\/products\/([A-Za-z0-9]{6,20})/i) || blk.match(/books\.com\.tw\/products\/([A-Za-z0-9]{6,20})/i);
    if (mProdId) prodUrl = `https://www.books.com.tw/products/${mProdId[1]}`;
    if (!prodUrl || seenUrl.has(prodUrl)) continue;
    const title = _stripHtmlTagsBg(mLink[2] || "").trim();
    if (!title || title.length < 2) continue;
    seenUrl.add(prodUrl);

    const mAu = blk.match(/author\/[^"']*["'][^>]*>([\s\S]*?)<\/a>/i);
    const author = mAu ? _stripHtmlTagsBg(mAu[1]).trim() : "";
    const mPub = blk.match(/pub_main\/[^"']*["'][^>]*>([\s\S]*?)<\/a>/i)
      || blk.match(/出版社[：:]\s*(?:<[^>]+>)*\s*([^<\r\n]+)/i);
    const publisher = mPub ? _stripHtmlTagsBg(mPub[1]).trim() : "";
    const mDate = blk.match(/出版日期[：:]\s*(\d{4}[\/\-]\d{1,2}[\/\-]\d{1,2})/) || blk.match(/(\d{4}[\/\-]\d{1,2}[\/\-]\d{1,2})/);
    const pubDate = mDate ? mDate[1].replace(/\//g, "-") : "";
    const mSp = blk.match(/<strong>(\d{2,5})<\/strong>\s*元/i) || blk.match(/優惠價[\s\S]{0,60}?(\d{2,5})\s*元/i);
    const mLp = blk.match(/定價[\s\S]{0,40}?(\d{2,5})\s*元/i);
    const sp = mSp ? mSp[1] : (mLp ? mLp[1] : "");
    const lp = mLp ? mLp[1] : sp;
    const mImg = blk.match(/(?:data-src|src)=["'](https?:\/\/im[12]\.book\.com\.tw\/image\/getImage\?[^"']+|https?:\/\/[^"']+\.(?:jpg|jpeg|png|webp)[^"']*)["']/i);
    const img = mImg ? mImg[1].replace(/&amp;/g, "&") : "";

    out.push({
      title,
      author,
      publisher,
      publish_date: pubDate,
      list_price: lp,
      sale_price: sp,
      isbn: String(queryIsbn || ""),
      store: "博客來(套件代搜)",
      url: prodUrl,
      image_url: img,
    });
    if (out.length >= 4) break;
  }
  return out;
}

let _booksRelayPolling = false;
async function pollBooksSearchRelayOnce() {
  if (_booksRelayPolling) return;
  _booksRelayPolling = true;
  try {
    const qRes = await callLocalApi("/api/books/ext_search_books_queue?limit=2", "GET").catch(() => null);
    if (!qRes || !qRes.ok || !Array.isArray(qRes.tasks) || !qRes.tasks.length) return;

    const st = await chrome.storage.local.get(["bt_books_cf_blocked_ts"]).catch(() => ({}));
    const lastCfTs = Number(st.bt_books_cf_blocked_ts || 0);
    const inCfCooldown = lastCfTs > 0 && (Date.now() - lastCfTs) < 60 * 60 * 1000;

    for (const task of qRes.tasks) {
      const reqId = String(task.req_id || "").trim();
      const query = String(task.query || "").trim();
      const isbn = String(task.isbn || "").trim();
      if (!reqId || !query) continue;

      if (inCfCooldown) {
        await callLocalApi("/api/books/ext_search_books_result", "POST", { req_id: reqId, status: "blocked", blocked: true, items: [] }).catch(() => null);
        continue;
      }

      try {
        const sUrl = `https://search.books.com.tw/search/query/key/${encodeURIComponent(query)}/cat/all`;
        const resp = await fetch(sUrl, { credentials: "include" });
        if (resp.status === 403 || resp.headers.get("cf-mitigated")) {
          await chrome.storage.local.set({ bt_books_cf_blocked_ts: Date.now() }).catch(() => null);
          await callLocalApi("/api/books/ext_search_books_result", "POST", { req_id: reqId, status: "blocked", blocked: true, items: [] }).catch(() => null);
          continue;
        }
        if (!resp.ok) {
          await callLocalApi("/api/books/ext_search_books_result", "POST", { req_id: reqId, status: `http_${resp.status}`, items: [] }).catch(() => null);
          continue;
        }
        const html = await resp.text();
        if (/Just a moment|cf-browser-verification|challenge-platform/i.test(html.slice(0, 4000))) {
          await chrome.storage.local.set({ bt_books_cf_blocked_ts: Date.now() }).catch(() => null);
          await callLocalApi("/api/books/ext_search_books_result", "POST", { req_id: reqId, status: "blocked", blocked: true, items: [] }).catch(() => null);
          continue;
        }
        const items = parseBooksComSearchHtmlBg(html, isbn);
        // 若為 ISBN 精準搜尋且首筆為商品頁，補抓一次詳情頁補齊完整作者／繪師／ISBN／出版日
        if (isbn && items.length >= 1 && items[0].url && items[0].url.includes("/products/")) {
          try {
            const pResp = await fetch(items[0].url, { credentials: "include" });
            if (pResp.ok) {
              const pHtml = await pResp.text();
              if (!/Just a moment|cf-browser-verification/i.test(pHtml.slice(0, 3000))) {
                const det = parseBooksComProductHtmlBg(pHtml, items[0].url);
                if (det.ok) {
                  if (det.isbn) items[0].isbn = det.isbn;
                  if (det.author) items[0].author = det.author;
                  if (det.illustrator) items[0].illustrator = det.illustrator;
                  if (det.publisher) items[0].publisher = det.publisher;
                  if (det.publish_date) items[0].publish_date = det.publish_date;
                  if (det.list_price) items[0].list_price = det.list_price;
                  if (det.sale_price) items[0].sale_price = det.sale_price;
                  if (det.image_url) items[0].image_url = det.image_url;
                }
              }
            }
          } catch (_) {}
        }
        await callLocalApi("/api/books/ext_search_books_result", "POST", {
          req_id: reqId,
          status: items.length ? "ok" : "empty",
          items,
        }).catch(() => null);
      } catch (err) {
        await callLocalApi("/api/books/ext_search_books_result", "POST", {
          req_id: reqId,
          status: "error",
          items: [],
        }).catch(() => null);
      }
    }
  } finally {
    _booksRelayPolling = false;
  }
}

// ==================== v5.0.6：台灣角川官網 403 退回瀏覽器伴侶套件代抓中繼 ====================
function parseKadokawaCategoryHtmlBg(html, categoryLabel = "輕小說", limit = 24) {
  const src = String(html || "");
  if (!src) return [];
  const items = [];
  const seen = new Set();
  const blocks = src.split(/<div[^>]+class="[^"]*\bproduct-item\b[^"]*"[^>]*>/i).slice(1);
  for (const blk of blocks) {
    const chunk = blk.slice(0, 6000);
    const mHref = chunk.match(/href="([^"]*\/products\/[^"]+)"/i);
    if (!mHref) continue;
    let url = mHref[1].replace(/&amp;/g, "&").trim();
    if (url.startsWith("/")) url = "https://www.kadokawa.com.tw" + url;
    if (seen.has(url)) continue;

    let rawTitle = "";
    const mT = chunk.match(/class="[^"]*(?:product-title|title)[^"]*"[^>]*>([\s\S]*?)<\/(?:div|a|span|h\d)>/i)
      || chunk.match(/title="([^"]+)"/i);
    if (mT) rawTitle = mT[1].replace(/<[^>]+>/g, " ").replace(/&amp;/g, "&").replace(/&quot;/g, '"').replace(/\s+/g, " ").trim();
    if (!rawTitle || /(?:周邊|壓克力|掛軸|抱枕|滑鼠墊|胸章|立牌)/.test(rawTitle)) continue;

    let pubDate = "";
    const mDt = rawTitle.match(/(20\d{2})\s*年\s*(\d{1,2})\s*月\s*(上旬|中旬|下旬)?/);
    if (mDt) {
      const day = mDt[3] === "上旬" ? 5 : (mDt[3] === "中旬" ? 15 : 25);
      pubDate = `${mDt[1]}-${String(mDt[2]).padStart(2, "0")}-${String(day).padStart(2, "0")}`;
    }
    const title = rawTitle
      .replace(/^[✨🔥🌟📣🎬🎁💥]+\s*/, "")
      .replace(/^預購[-－:：\s]*/, "")
      .replace(/【[^】]*(?:出貨|發售|預購)[^】]*】/g, "")
      .replace(/\s+/g, " ")
      .trim();
    if (!title) continue;

    const mIsbn = url.match(/\/products\/((?:97[89]|471)\d{10})/);
    const isbn = mIsbn ? mIsbn[1] : "";

    const priceNums = [];
    const reP = /NT\$\s*([\d,]+)/g;
    let mp;
    while ((mp = reP.exec(chunk)) !== null) {
      const n = parseInt(mp[1].replace(/,/g, ""), 10);
      if (!isNaN(n) && n > 0) priceNums.push(n);
    }
    const listPrice = priceNums.length ? Math.max(...priceNums) : null;
    const salePrice = priceNums.length ? Math.min(...priceNums) : null;

    let imgUrl = "";
    const mImg = chunk.match(/data-src="([^"]+)"/i)
      || chunk.match(/background-image:\s*url\(['"]?(https?:\/\/[^'")]+)/i)
      || chunk.match(/<img[^>]+src="([^"]+)"/i);
    if (mImg) {
      imgUrl = mImg[1].replace(/&amp;/g, "&").trim();
      if (imgUrl.startsWith("//")) imgUrl = "https:" + imgUrl;
    }

    seen.add(url);
    items.push({
      title,
      author: "",
      publisher: "台灣角川",
      category: categoryLabel,
      publish_date: pubDate,
      list_price: listPrice,
      sale_price: salePrice,
      url,
      image_url: imgUrl,
      isbn,
    });
    if (items.length >= limit) break;
  }
  return items;
}

let _kadokawaRelayPolling = false;
async function pollKadokawaRelayOnce() {
  if (_kadokawaRelayPolling) return;
  _kadokawaRelayPolling = true;
  try {
    const qRes = await callLocalApi("/api/books/ext_fetch_kadokawa_queue?limit=1", "GET").catch(() => null);
    if (!qRes || !qRes.ok || !Array.isArray(qRes.tasks) || !qRes.tasks.length) return;

    const st = await chrome.storage.local.get(["bt_kado_waf_blocked_ts"]).catch(() => ({}));
    const lastBlk = Number(st.bt_kado_waf_blocked_ts || 0);
    const inCooldown = lastBlk > 0 && (Date.now() - lastBlk) < 30 * 60 * 1000;

    for (const task of qRes.tasks) {
      const reqId = String(task.req_id || "").trim();
      const plan = Array.isArray(task.plan) ? task.plan : [];
      const limit = Math.max(8, Math.min(36, Number(task.limit || 24)));
      if (!reqId || !plan.length) continue;

      if (inCooldown) {
        await callLocalApi("/api/books/ext_fetch_kadokawa_result", "POST", { req_id: reqId, status: "blocked", blocked: true, items: [] }).catch(() => null);
        continue;
      }

      const collected = [];
      const seenUrls = new Set();
      let blocked = false;
      for (const step of plan) {
        const slug = String(step.slug || "").trim();
        const label = String(step.label || "輕小說").trim();
        if (!slug) continue;
        try {
          const url = `https://www.kadokawa.com.tw/categories/${encodeURIComponent(slug)}?page=1&sort_by=newest&order_by=desc`;
          const resp = await fetch(url, { credentials: "include" });
          if (resp.status === 403 || resp.headers.get("cf-mitigated")) {
            blocked = true;
            await chrome.storage.local.set({ bt_kado_waf_blocked_ts: Date.now() }).catch(() => null);
            break;
          }
          if (!resp.ok) continue;
          const html = await resp.text();
          if (/The site is now busy|Just a moment|cf-browser-verification/i.test(html.slice(0, 4000))) {
            blocked = true;
            await chrome.storage.local.set({ bt_kado_waf_blocked_ts: Date.now() }).catch(() => null);
            break;
          }
          const parsed = parseKadokawaCategoryHtmlBg(html, label, limit);
          for (const it of parsed) {
            if (!seenUrls.has(it.url)) {
              seenUrls.add(it.url);
              collected.push(it);
            }
          }
        } catch (_) {}
      }

      await callLocalApi("/api/books/ext_fetch_kadokawa_result", "POST", {
        req_id: reqId,
        status: collected.length ? "ok" : (blocked ? "blocked" : "empty"),
        blocked: blocked && !collected.length,
        items: collected,
      }).catch(() => null);
    }
  } finally {
    _kadokawaRelayPolling = false;
  }
}

setInterval(() => {
  pollBooksSearchRelayOnce().catch(() => null);
  pollKadokawaRelayOnce().catch(() => null);
}, 2500);

chrome.runtime.onInstalled.addListener(() => {
  chrome.alarms.create("bt_doujin_idle_crawl", { periodInMinutes: 2 });
  chrome.alarms.create("bt_books_search_relay", { periodInMinutes: 1 });
  // v4.4.7 / v4.13.3 / v5.0.4 / v5.0.6：每次安裝或按「↻ 重新載入」時立刻主動報到版本號並同步規則 Manifest
  callLocalApi("/api/doujin/ping", "GET").catch(() => null);
  syncRulesManifestBg(true).catch(() => null);
  pollBooksSearchRelayOnce().catch(() => null);
  pollKadokawaRelayOnce().catch(() => null);
});

chrome.runtime.onStartup.addListener(() => {
  chrome.alarms.create("bt_doujin_idle_crawl", { periodInMinutes: 2 });
  chrome.alarms.create("bt_books_search_relay", { periodInMinutes: 1 });
  callLocalApi("/api/doujin/ping", "GET").catch(() => null);
  syncRulesManifestBg(false).catch(() => null);
  pollBooksSearchRelayOnce().catch(() => null);
  pollKadokawaRelayOnce().catch(() => null);
});

chrome.alarms.onAlarm.addListener((alarm) => {
  if (alarm.name === "bt_doujin_idle_crawl") {
    // v4.8.0 / v4.12.3 / v4.13.3：例行喚醒順便報到版本號、同步規則 Manifest、巡檢同人社團與博客來新書
    callLocalApi("/api/doujin/ping", "GET").catch(() => null);
    syncRulesManifestBg(false).catch(() => null);
    runOneIdleCrawlStep();
    runBooksComBackgroundPipeline().catch(() => null);
  } else if (alarm.name === "bt_books_search_relay") {
    pollBooksSearchRelayOnce().catch(() => null);
    pollKadokawaRelayOnce().catch(() => null);
  } else if (alarm.name === "bt_audit_keepalive") {
    runAuditBackgroundLoop();
  }
});

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (!msg || typeof msg !== "object") return false;
  if (msg.type === "store_activity") {
    lastStoreActivityTs = Date.now();
    sendResponse({ ok: true });
    return false;
  }
  if (msg.type === "get_rules_manifest") {
    syncRulesManifestBg(Boolean(msg.force))
      .then((manifest) => sendResponse({ ok: Boolean(manifest), manifest: manifest || null }))
      .catch((err) => sendResponse({ ok: false, error: String(err) }));
    return true;
  }
  if (msg.type === "report_log") {
    reportExtensionLogBg(msg.level, msg.action, msg.message, msg.details);
    sendResponse({ ok: true });
    return false;
  }
  if (msg.type === "get_crawl_status") {
    sendResponse({ ok: true, status: lastCrawlStatus, store_auth: storeAuthCache });
    return false;
  }
  if (msg.type === "check_auth_now") {
    Promise.all([checkStoreAuth("melonbooks"), checkStoreAuth("toranoana")])
      .then(([m, t]) => sendResponse({ ok: true, store_auth: { melonbooks: m, toranoana: t } }))
      .catch((err) => sendResponse({ ok: false, error: String(err) }));
    return true;
  }
  if (msg.type === "sync_bw_newbooks") {
    syncBookwalkerNewbooksFromBrowser()
      .then((res) => sendResponse(res))
      .catch((err) => sendResponse({ ok: false, error: String(err) }));
    return true;
  }
  if (msg.type === "sync_books_newbooks") {
    syncBooksComNewbooksFromBrowser()
      .then((res) => sendResponse(res))
      .catch((err) => sendResponse({ ok: false, error: String(err) }));
    return true;
  }
  if (msg.type === "audit_store_books") {
    startAuditStoreBooksBg()
      .then((res) => sendResponse(res))
      .catch((err) => sendResponse({ ok: false, error: String(err) }));
    return true;
  }
  if (msg.type === "get_audit_status") {
    getAuditStateBg()
      .then((st) => sendResponse({ ok: true, state: st }))
      .catch((err) => sendResponse({ ok: false, error: String(err) }));
    return true;
  }
  if (msg.type === "stop_audit_store_books") {
    auditStopFlag = true;
    getAuditStateBg()
      .then((st) => sendResponse({ ok: true, state: st }))
      .catch((err) => sendResponse({ ok: false, error: String(err) }));
    return true;
  }
  if (msg.type === "api_call") {
    if (sender && sender.tab && String(sender.tab.url || "").includes("books.com.tw")) {
      chrome.storage.local.set({ bt_books_cf_blocked_ts: 0 }).catch(() => null);
    }
    callLocalApi(msg.path, msg.method || "GET", msg.body !== undefined ? msg.body : null)
      .then((data) => sendResponse(data))
      .catch((err) => sendResponse({ ok: false, error: `無法連線本機 BookTracker（請確認主程式已啟動）：${err.message || err}` }));
    return true;
  }
  return false;
});
