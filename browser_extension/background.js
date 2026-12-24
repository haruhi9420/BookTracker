/**
 * BookTracker 同人追書伴侶 — Manifest V3 Background Service Worker
 * 負責：
 *  1. 代理 Content Script 與本機 http://127.0.0.1:<port>/api/doujin/* 通訊（免受 HTTPS→HTTP Mixed Content 阻擋）
 *  2. 監控商店分頁活動時間，僅在使用者閒置且手動開啟「低頻背景慢爬」時，緩慢補齊社團／繪師資料
 */

const DEFAULT_BASE = "http://127.0.0.1:8765";
let lastStoreActivityTs = Date.now();
let lastCrawlStatus = { running: false, last_run: "", last_target: "", last_result: "" };

async function getApiBase() {
  try {
    const res = await chrome.storage.local.get(["bt_api_base"]);
    return String(res.bt_api_base || DEFAULT_BASE).replace(/\/+$/, "");
  } catch (_) {
    return DEFAULT_BASE;
  }
}

async function callLocalApi(path, method = "GET", body = null) {
  const base = await getApiBase();
  const opts = { method, headers: {} };
  if (body !== null) {
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(body);
  }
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
  return json;
}

function parseMelonCircleHtml(html, circleId) {
  const clean = (s) => String(s || "").replace(/<[^>]+>/g, " ").replace(/&amp;/g, "&").replace(/&nbsp;/g, " ").replace(/\s+/g, " ").trim();
  const mName = html.match(/<h1[^>]*class=["'][^"']*page-header[^"']*["'][^>]*>([\s\S]*?)<\/h1>/i);
  const circleName = mName ? clean(mName[1]) : "";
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
  const circleName = mName ? clean(mName[1]).replace(/\s*の商品一覧.*$/, "").trim() : "";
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

async function runOneIdleCrawlStep() {
  if (lastCrawlStatus.running) return;
  try {
    const q = await callLocalApi("/api/doujin/crawl_queue", "GET");
    if (!q || !q.ok || !q.enabled || !Array.isArray(q.tasks) || !q.tasks.length) {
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

    const task = q.tasks[0];
    lastCrawlStatus.running = true;
    lastCrawlStatus.last_target = `${task.circle_name || task.circle_id} (${task.kind})`;

    const resp = await fetch(task.url, { credentials: "include" });
    if (resp.ok) {
      const html = await resp.text();
      const parsed = task.kind === "melon_circle"
        ? parseMelonCircleHtml(html, task.circle_id)
        : parseToraCircleHtml(html, task.circle_id);
      if ((parsed.circles && parsed.circles.length) || (parsed.works && parsed.works.length)) {
        await callLocalApi("/api/doujin/works/ingest", "POST", parsed);
      }
      lastCrawlStatus.last_result = `✅ 已更新 ${parsed.works.length} 筆作品`;
    } else {
      lastCrawlStatus.last_result = `⚠️ HTTP ${resp.status}`;
    }
    lastCrawlStatus.last_run = new Date().toLocaleTimeString();
  } catch (err) {
    lastCrawlStatus.last_result = `⚠️ ${String(err).slice(0, 60)}`;
  } finally {
    lastCrawlStatus.running = false;
  }
}

chrome.runtime.onInstalled.addListener(() => {
  chrome.alarms.create("bt_doujin_idle_crawl", { periodInMinutes: 2 });
});

chrome.alarms.onAlarm.addListener((alarm) => {
  if (alarm.name === "bt_doujin_idle_crawl") {
    runOneIdleCrawlStep();
  }
});

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (!msg || typeof msg !== "object") return false;
  if (msg.type === "store_activity") {
    lastStoreActivityTs = Date.now();
    sendResponse({ ok: true });
    return false;
  }
  if (msg.type === "get_crawl_status") {
    sendResponse({ ok: true, status: lastCrawlStatus });
    return false;
  }
  if (msg.type === "api_call") {
    callLocalApi(msg.path, msg.method || "GET", msg.body !== undefined ? msg.body : null)
      .then((data) => sendResponse(data))
      .catch((err) => sendResponse({ ok: false, error: `無法連線本機 BookTracker（請確認主程式已啟動）：${err.message || err}` }));
    return true;
  }
  return false;
});
