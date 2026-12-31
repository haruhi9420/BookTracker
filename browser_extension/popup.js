const DEFAULT_BASE = "http://127.0.0.1:8765";
let _currentBase = DEFAULT_BASE;
let _auditPollTimer = null;
let _lastAuthState = null;
let _lastAuditRunning = false;

function _dotForAuth(st) {
  if (!st || st.logged_in === null || st.logged_in === undefined) return "⚪";
  if (st.logged_in) return st.r18_ok ? "🟢" : "🟡";
  return "🔴";
}

function updateMaintBadge(auth, auditState) {
  const badge = document.getElementById("maint-badge");
  const details = document.getElementById("maint-details");
  if (!badge) return;
  if (auditState && auditState.running) {
    badge.textContent = `⏳ 校正 ${auditState.done || 0}/${auditState.total || 0}`;
    if (details) details.open = true;
    return;
  }
  const mDot = _dotForAuth(auth && auth.melonbooks);
  const tDot = _dotForAuth(auth && auth.toranoana);
  badge.textContent = `🍈${mDot} 🐯${tDot}`;
  if (details && (mDot === "🔴" || tDot === "🔴")) {
    details.open = true;
  }
}

function renderAuthBox(auth) {
  _lastAuthState = auth || null;
  const box = document.getElementById("auth-status-box");
  if (!box) return;
  const fmt = (name, st, loginUrl) => {
    if (!st || st.logged_in === null || st.logged_in === undefined) {
      return `<div>${name}：<span style="color:#94a3b8;">⚪ 尚未檢測</span></div>`;
    }
    if (st.logged_in) {
      const r18 = st.r18_ok ? "（R18 正常）" : "（⚠️ 請確認 R18 開關）";
      return `<div>${name}：<span style="color:#86efac;">🟢 已登入${r18}</span> <span style="color:#64748b;">${st.checked_at || ""}</span></div>`;
    }
    return `<div>${name}：<span style="color:#fca5a5;">🔴 未登入／過期</span> <a href="${loginUrl}" target="_blank" style="color:#93c5fd;">前往登入 ↗</a></div>`;
  };
  box.innerHTML =
    fmt("🍈 哈密瓜", auth && auth.melonbooks, "https://www.melonbooks.co.jp/mypage/login.php") +
    fmt("🐯 虎之穴", auth && auth.toranoana, "https://ec.toranoana.jp/tora_r/ec/mypage/");
  if (!_lastAuditRunning) updateMaintBadge(_lastAuthState, null);
}

async function detectActiveTabContext() {
  const card = document.getElementById("ctx-card");
  const titleEl = document.getElementById("ctx-title");
  const pillEl = document.getElementById("ctx-site-pill");
  const capBtn = document.getElementById("btn-capture-circle");
  const capSt = document.getElementById("capture-circle-status");
  if (!card) return;
  try {
    const tabs = await chrome.tabs.query({ active: true, currentWindow: true });
    const url = String((tabs && tabs[0] && tabs[0].url) || "");
    if (url.includes("melonbooks.co.jp")) {
      card.style.display = "block";
      if (titleEl) titleEl.textContent = "🍈 哈密瓜分頁快捷";
      if (pillEl) pillEl.textContent = "Melonbooks";
      if (capBtn) capBtn.style.display = "inline-flex";
      if (capSt && !capSt.textContent) capSt.textContent = "支援單頁／總覽／商品頁，收錄後立即同步試算表。";
    } else if (url.includes("toranoana.jp")) {
      card.style.display = "block";
      if (titleEl) titleEl.textContent = "🐯 虎之穴分頁快捷";
      if (pillEl) pillEl.textContent = "Toranoana";
      if (capBtn) capBtn.style.display = "inline-flex";
      if (capSt && !capSt.textContent) capSt.textContent = "支援社團頁與商品頁，收錄後立即同步試算表。";
    } else if (
      url.includes("books.com.tw") ||
      url.includes("eslite.com") ||
      url.includes("kingstone.com.tw") ||
      url.includes("bookwalker.com.tw") ||
      url.includes("bookwalker.jp")
    ) {
      const storeLabel = url.includes("books.com.tw")
        ? "博客來"
        : url.includes("eslite.com")
          ? "誠品線上"
          : url.includes("kingstone.com.tw")
            ? "金石堂"
            : "BOOK☆WALKER";
      card.style.display = "block";
      if (titleEl) titleEl.textContent = `📍 已連線 ${storeLabel}`;
      if (pillEl) pillEl.textContent = "自動查重中";
      if (capBtn) capBtn.style.display = "none";
      if (capSt) capSt.textContent = "商品頁與清單頁會自動比對書庫並顯示一鍵收錄面板。";
    } else {
      card.style.display = "none";
    }
  } catch (_) {
    card.style.display = "none";
  }
}

async function loadState() {
  const res = await chrome.storage.local.get(["bt_api_base", "bt_store_auth"]);
  _currentBase = (res.bt_api_base || DEFAULT_BASE).replace(/\/+$/, "");
  const inp = document.getElementById("inp-base");
  if (inp) inp.value = _currentBase;
  if (res.bt_store_auth) renderAuthBox(res.bt_store_auth);
  await detectActiveTabContext();
  await checkConn();
}

async function checkConn() {
  const st = document.getElementById("conn-status");
  const cs = document.getElementById("crawl-status");
  const dot = document.getElementById("conn-dot");
  if (st) st.textContent = "⏳ 測試連線中...";
  chrome.runtime.sendMessage({ type: "api_call", path: "/api/doujin/ping", method: "GET" }, (r) => {
    const extVer = (chrome.runtime.getManifest && chrome.runtime.getManifest().version) || "";
    if (r && r.ok) {
      const ds = r.doujin_settings || {};
      // v4.8.0+：嚴格比對獨立套件版本（required_extension_version），絕不與主程式 app_version 混用
      const targetExtVer = String(
        r.required_extension_version
        || (r.extension_status && r.extension_status.bundled_version)
        || ""
      ).trim();
      const verMatch = !extVer || !targetExtVer || extVer === targetExtVer;
      if (dot) dot.className = "conn-dot " + (verMatch ? "ok" : "warn");
      const extTag = extVer ? ` ｜ 套件 v${extVer}${verMatch ? " ✅" : ` ⚠️請更新至 v${targetExtVer}`}` : "";
      if (st) {
        st.innerHTML = `<strong style="color:${verMatch ? "#86efac" : "#fde68a"};">已連線 v${r.app_version || "5.1.8"}${extTag}</strong><br/><span class="muted">社團 ${r.circles_count || 0} 個｜任一本提醒：${ds.notify_any_owned_circle_author !== false ? "開" : "關"}</span>`;
      }
    } else {
      if (dot) dot.className = "conn-dot err";
      if (st) {
        st.innerHTML = `<strong style="color:#fca5a5;">尚未連線本機 BookTracker${extVer ? `（套件 v${extVer}）` : ""}</strong><br/><span class="muted">請先啟動 BookTracker.exe 再重試</span>`;
      }
    }
  });
  chrome.runtime.sendMessage({ type: "get_crawl_status" }, (r) => {
    if (cs && r && r.status) {
      const s = r.status;
      cs.textContent = s.last_run
        ? `背景巡檢：${s.last_run} ${s.last_target} (${s.last_result})`
        : "背景巡檢：待機中";
    }
    if (r && r.store_auth) renderAuthBox(r.store_auth);
  });
}

document.getElementById("btn-open-home")?.addEventListener("click", () => {
  chrome.tabs.create({ url: _currentBase || DEFAULT_BASE });
});

document.getElementById("btn-toggle-settings")?.addEventListener("click", (e) => {
  const drawer = document.getElementById("settings-drawer");
  if (!drawer) return;
  const open = drawer.classList.toggle("open");
  e.currentTarget.classList.toggle("on", open);
});

document.getElementById("btn-capture-circle")?.addEventListener("click", async () => {
  const st = document.getElementById("capture-circle-status");
  const btn = document.getElementById("btn-capture-circle");
  if (btn) btn.disabled = true;
  if (st) st.innerHTML = `<span style="color:#fde68a;">⏳ 正在擷取目前分頁社團並同步試算表...</span>`;
  try {
    const tabs = await chrome.tabs.query({ active: true, currentWindow: true });
    const tab = tabs && tabs[0];
    const url = String((tab && tab.url) || "");
    if (!tab || !tab.id || (!url.includes("melonbooks.co.jp") && !url.includes("toranoana.jp"))) {
      if (st) st.innerHTML = `<span style="color:#fca5a5;">⚠️ 請切換到哈密瓜或虎之穴分頁。</span>`;
      if (btn) btn.disabled = false;
      return;
    }
    chrome.tabs.sendMessage(tab.id, { type: "capture_current_page_circles" }, (res) => {
      if (btn) btn.disabled = false;
      if (chrome.runtime.lastError) {
        if (st) st.innerHTML = `<span style="color:#fca5a5;">⚠️ 無法連線分頁（請重整該商店頁後再試）。</span>`;
        return;
      }
      if (res && res.ok) {
        const syncTag = res.sheet_synced ? "☁️ 已同步試算表" : "已寫入本機";
        if (st) {
          st.innerHTML = `<span style="color:#86efac;">✅ ${res.summary || "收錄完成"}（+${res.added || 0} / 更新 ${res.updated || 0}｜${syncTag}）</span>`;
        }
        checkConn();
      } else {
        if (st) st.innerHTML = `<span style="color:#fca5a5;">⚠️ ${(res && res.error) || "收錄失敗"}</span>`;
      }
    });
  } catch (err) {
    if (btn) btn.disabled = false;
    if (st) st.innerHTML = `<span style="color:#fca5a5;">⚠️ ${String((err && err.message) || err)}</span>`;
  }
});

function _sendMsgAsync(msg) {
  return new Promise((resolve) => {
    chrome.runtime.sendMessage(msg, (r) => resolve(r || { ok: false, error: "無回應" }));
  });
}

function _setSyncButtonsDisabled(disabled) {
  for (const id of ["btn-sync-all-nb", "btn-sync-books-nb", "btn-sync-bw-nb"]) {
    const el = document.getElementById(id);
    if (el) el.disabled = disabled;
  }
}

document.getElementById("btn-sync-all-nb")?.addEventListener("click", async () => {
  const st = document.getElementById("nb-sync-status");
  _setSyncButtonsDisabled(true);
  if (st) st.innerHTML = `<span style="color:#fde68a;">⏳ [1/2] 正在同步博客來新書（小說＋漫畫）...</span>`;
  const rBooks = await _sendMsgAsync({ type: "sync_books_newbooks" });
  const booksPart = rBooks && rBooks.ok
    ? `📚 博客來 +${rBooks.added || 0}（讀 ${rBooks.received || 0}）`
    : `📚 博客來失敗（${(rBooks && rBooks.error) || "請先開博客來"}）`;

  if (st) st.innerHTML = `<span style="color:#fde68a;">${booksPart}<br/>⏳ [2/2] 正在同步 BOOK☆WALKER 電子新書...</span>`;
  const rBw = await _sendMsgAsync({ type: "sync_bw_newbooks" });
  const bwPart = rBw && rBw.ok
    ? `📘 BW +${rBw.added || 0}（交叉標記 ${rBw.matched_existing || 0}）`
    : `📘 BW 失敗（${(rBw && rBw.error) || "請先開 BW"}）`;

  _setSyncButtonsDisabled(false);
  const allOk = Boolean(rBooks && rBooks.ok && rBw && rBw.ok);
  if (st) {
    st.innerHTML = `<span style="color:${allOk ? "#86efac" : "#fde68a"};">${allOk ? "✅ " : "⚠️ "}${booksPart}<br/>${bwPart}</span>`;
  }
});

document.getElementById("btn-sync-books-nb")?.addEventListener("click", async () => {
  const st = document.getElementById("nb-sync-status");
  _setSyncButtonsDisabled(true);
  if (st) st.innerHTML = `<span style="color:#fde68a;">⏳ 正在讀取博客來輕小說＋漫畫近期新書...</span>`;
  const r = await _sendMsgAsync({ type: "sync_books_newbooks" });
  _setSyncButtonsDisabled(false);
  if (st) {
    st.innerHTML = r && r.ok
      ? `<span style="color:#86efac;">✅ 博客來同步完成：讀取 ${r.received || 0} 本（淨新增 ${r.added || 0} 本）</span>`
      : `<span style="color:#fca5a5;">⚠️ ${(r && r.error) || "讀取失敗，請先開啟博客來網頁再試"}</span>`;
  }
});

document.getElementById("btn-sync-bw-nb")?.addEventListener("click", async () => {
  const st = document.getElementById("nb-sync-status");
  _setSyncButtonsDisabled(true);
  if (st) st.innerHTML = `<span style="color:#fde68a;">⏳ 正在抓取 BOOK☆WALKER 電子新書...</span>`;
  const r = await _sendMsgAsync({ type: "sync_bw_newbooks" });
  _setSyncButtonsDisabled(false);
  if (st) {
    st.innerHTML = r && r.ok
      ? `<span style="color:#86efac;">✅ BW 同步完成：新增 ${r.added || 0} 本，交叉標記 ${r.matched_existing || 0} 本「已有電子書」</span>`
      : `<span style="color:#fca5a5;">⚠️ ${(r && r.error) || "同步失敗（建議先開任一 BW 分頁再試）"}</span>`;
  }
});

document.getElementById("btn-check-auth")?.addEventListener("click", () => {
  const box = document.getElementById("auth-status-box");
  if (box) box.textContent = "⏳ 正在檢測哈密瓜與虎之穴登入／R18 狀態...";
  chrome.runtime.sendMessage({ type: "check_auth_now" }, (r) => {
    if (r && r.ok) renderAuthBox(r.store_auth);
    else if (box) box.textContent = "⚠️ 檢測失敗，請確認網路連線。";
  });
});

function renderAuditState(s) {
  const st = document.getElementById("audit-status");
  const btn = document.getElementById("btn-audit-store");
  const stopBtn = document.getElementById("btn-audit-stop");
  if (!st || !s) return;
  _lastAuditRunning = Boolean(s.running);
  updateMaintBadge(_lastAuthState, s);
  if (s.running) {
    if (btn) { btn.disabled = true; btn.textContent = `⏳ 校正中 (${s.done || 0}/${s.total || 0})`; }
    if (stopBtn) stopBtn.style.display = "inline-flex";
    st.innerHTML = `<span style="color:#fde68a;">⏳ 背景分段校正中（可關視窗）：${s.last_message || `${s.done || 0}/${s.total || 0}`}</span>`;
    if (!_auditPollTimer) _auditPollTimer = setInterval(pollAuditState, 1800);
  } else {
    if (btn) { btn.disabled = false; btn.textContent = "🧹 分段校正書單"; }
    if (stopBtn) stopBtn.style.display = "none";
    if (_auditPollTimer) { clearInterval(_auditPollTimer); _auditPollTimer = null; }
    st.innerHTML = s.last_message ? `<span style="color:#86efac;">${s.last_message}</span>` : "";
  }
}

function pollAuditState() {
  chrome.runtime.sendMessage({ type: "get_audit_status" }, (r) => {
    if (r && r.ok && r.state) renderAuditState(r.state);
  });
}

document.getElementById("btn-audit-store")?.addEventListener("click", () => {
  const st = document.getElementById("audit-status");
  const btn = document.getElementById("btn-audit-store");
  if (btn) btn.disabled = true;
  if (st) st.textContent = "⏳ 正在啟動背景分段校正...";
  chrome.runtime.sendMessage({ type: "audit_store_books" }, (r) => {
    if (r && r.ok && r.state) {
      renderAuditState(r.state);
    } else {
      if (btn) btn.disabled = false;
      if (st) st.innerHTML = `<span style="color:#fca5a5;">⚠️ ${(r && r.error) || "啟動校正失敗，請確認 BookTracker 已開啟"}</span>`;
    }
  });
});

document.getElementById("btn-audit-stop")?.addEventListener("click", () => {
  chrome.runtime.sendMessage({ type: "stop_audit_store_books" }, (r) => {
    if (r && r.ok && r.state) renderAuditState(r.state);
  });
});

document.getElementById("btn-save")?.addEventListener("click", async () => {
  const inp = document.getElementById("inp-base");
  _currentBase = (inp && inp.value.trim().replace(/\/+$/, "")) || DEFAULT_BASE;
  await chrome.storage.local.set({ bt_api_base: _currentBase });
  const drawer = document.getElementById("settings-drawer");
  if (drawer) drawer.classList.remove("open");
  document.getElementById("btn-toggle-settings")?.classList.remove("on");
  await checkConn();
});

pollAuditState();
loadState();
