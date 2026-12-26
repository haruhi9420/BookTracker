const DEFAULT_BASE = "http://127.0.0.1:8765";

function renderAuthBox(auth) {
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
}

async function loadState() {
  const res = await chrome.storage.local.get(["bt_api_base", "bt_store_auth"]);
  const base = res.bt_api_base || DEFAULT_BASE;
  document.getElementById("inp-base").value = base;
  if (res.bt_store_auth) renderAuthBox(res.bt_store_auth);
  await checkConn();
}

async function checkConn() {
  const st = document.getElementById("conn-status");
  const cs = document.getElementById("crawl-status");
  st.textContent = "⏳ 測試連線中...";
  chrome.runtime.sendMessage({ type: "api_call", path: "/api/doujin/ping", method: "GET" }, (r) => {
    const extVer = (chrome.runtime.getManifest && chrome.runtime.getManifest().version) || "";
    if (r && r.ok) {
      const ds = r.doujin_settings || {};
      // v4.8.0：嚴格比對獨立套件版本（required_extension_version），不再錯誤與主程式 app_version 綁定！
      const targetExtVer = String(
        r.required_extension_version
        || (r.extension_status && r.extension_status.bundled_version)
        || ""
      ).trim();
      const verMatch = !extVer || !targetExtVer || extVer === targetExtVer;
      const extTag = extVer ? ` ｜ 套件 v${extVer}${verMatch ? " ✅" : ` ⚠️請更新至 v${targetExtVer}`}` : "";
      st.innerHTML = `<strong style="color:${verMatch ? "#86efac" : "#fde68a"};">🟢 已連線 BookTracker v${r.app_version || "4.8.0"}${extTag}</strong><br/><span class="muted">已登錄社團：${r.circles_count || 0} 個｜任一本提醒：${ds.notify_any_owned_circle_author !== false ? "開啟" : "關閉"}</span>`;
    } else {
      st.innerHTML = `<strong style="color:#fca5a5;">🔴 尚未連線本機 BookTracker${extVer ? `（套件 v${extVer}）` : ""}</strong><br/><span class="muted">請先啟動 BookTracker.exe 再重試</span>`;
    }
  });
  chrome.runtime.sendMessage({ type: "get_crawl_status" }, (r) => {
    if (r && r.status) {
      const s = r.status;
      cs.textContent = s.last_run
        ? `背景巡檢：${s.last_run} ${s.last_target} (${s.last_result})`
        : "背景巡檢：待機中（需於 BookTracker「同人社團」分頁開啟）";
    }
    if (r && r.store_auth) renderAuthBox(r.store_auth);
  });
}

document.getElementById("btn-capture-circle")?.addEventListener("click", async () => {
  const st = document.getElementById("capture-circle-status");
  const btn = document.getElementById("btn-capture-circle");
  if (btn) btn.disabled = true;
  if (st) st.innerHTML = `<span style="color:#fde68a;">⏳ 正在擷取目前分頁的社團並同步試算表...</span>`;
  try {
    const tabs = await chrome.tabs.query({ active: true, currentWindow: true });
    const tab = tabs && tabs[0];
    const url = String((tab && tab.url) || "");
    if (!tab || !tab.id || (!url.includes("melonbooks.co.jp") && !url.includes("toranoana.jp"))) {
      if (st) st.innerHTML = `<span style="color:#fca5a5;">⚠️ 請先切換到哈密瓜（Melonbooks）或虎之穴（Toranoana）的社團／目錄／商品分頁。</span>`;
      if (btn) btn.disabled = false;
      return;
    }
    chrome.tabs.sendMessage(tab.id, { type: "capture_current_page_circles" }, (res) => {
      if (btn) btn.disabled = false;
      if (chrome.runtime.lastError) {
        if (st) st.innerHTML = `<span style="color:#fca5a5;">⚠️ 無法連線至目前分頁（請重新整理該商店分頁後再試）。</span>`;
        return;
      }
      if (res && res.ok) {
        const syncTag = res.sheet_synced ? "☁️ 已同步試算表" : "已寫入本機";
        if (st) {
          st.innerHTML = `<span style="color:#86efac;">✅ 收錄完成！${res.summary || ""}（新增 ${res.added || 0}・更新 ${res.updated || 0}・總計 ${res.total_circles || ""}｜${syncTag}）</span>`;
        }
        checkConn();
      } else {
        if (st) st.innerHTML = `<span style="color:#fca5a5;">⚠️ ${(res && res.error) || "收錄失敗，請確認本機 BookTracker 已開啟"}</span>`;
      }
    });
  } catch (err) {
    if (btn) btn.disabled = false;
    if (st) st.innerHTML = `<span style="color:#fca5a5;">⚠️ ${String(err && err.message || err)}</span>`;
  }
});

document.getElementById("btn-check-auth").addEventListener("click", () => {
  const box = document.getElementById("auth-status-box");
  if (box) box.textContent = "⏳ 正在檢測哈密瓜與虎之穴登入／R18 狀態...";
  chrome.runtime.sendMessage({ type: "check_auth_now" }, (r) => {
    if (r && r.ok) renderAuthBox(r.store_auth);
    else if (box) box.textContent = "⚠️ 檢測失敗，請確認網路連線。";
  });
});

let _auditPollTimer = null;

function renderAuditState(s) {
  const st = document.getElementById("audit-status");
  const btn = document.getElementById("btn-audit-store");
  const stopBtn = document.getElementById("btn-audit-stop");
  if (!st || !s) return;
  if (s.running) {
    if (btn) { btn.disabled = true; btn.textContent = `⏳ 背景校正中 (${s.done || 0}/${s.total || 0})...`; }
    if (stopBtn) stopBtn.style.display = "block";
    st.innerHTML = `<span style="color:#fde68a;">⏳ 背景分段執行中（可隨時關閉此視窗）<br/>${s.last_message || `${s.done || 0}/${s.total || 0}`}</span>`;
    if (!_auditPollTimer) {
      _auditPollTimer = setInterval(pollAuditState, 1800);
    }
  } else {
    if (btn) { btn.disabled = false; btn.textContent = "🧹 啟動背景分段校正（可關視窗）"; }
    if (stopBtn) stopBtn.style.display = "none";
    if (_auditPollTimer) { clearInterval(_auditPollTimer); _auditPollTimer = null; }
    if (s.last_message) {
      st.innerHTML = `<span style="color:#86efac;">${s.last_message}</span>`;
    }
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
      st.innerHTML = `<span style="color:#fca5a5;">⚠️ ${(r && r.error) || "啟動校正失敗，請確認本機 BookTracker 已開啟"}</span>`;
    }
  });
});

document.getElementById("btn-audit-stop")?.addEventListener("click", () => {
  chrome.runtime.sendMessage({ type: "stop_audit_store_books" }, (r) => {
    if (r && r.ok && r.state) renderAuditState(r.state);
  });
});

pollAuditState();

document.getElementById("btn-sync-books-nb")?.addEventListener("click", () => {
  const st = document.getElementById("books-sync-status");
  const btn = document.getElementById("btn-sync-books-nb");
  if (btn) btn.disabled = true;
  if (st) st.textContent = "⏳ 正在透過瀏覽器讀取博客來輕小說＋漫畫近期新書...";
  chrome.runtime.sendMessage({ type: "sync_books_newbooks" }, (r) => {
    if (btn) btn.disabled = false;
    if (r && r.ok) {
      st.innerHTML = `<span style="color:#86efac;">✅ 同步完成！共讀取 ${r.received || 0} 本博客來新書（淨新增 ${r.added || 0} 本，每日新書總計 ${r.total_books || 0} 本）！</span>`;
    } else {
      st.innerHTML = `<span style="color:#fca5a5;">⚠️ ${(r && r.error) || "讀取失敗，請先於瀏覽器開啟博客來網頁後再試"}</span>`;
    }
  });
});

document.getElementById("btn-sync-bw-nb")?.addEventListener("click", () => {
  const st = document.getElementById("bw-sync-status");
  if (st) st.textContent = "⏳ 正在抓取 BOOK☆WALKER 輕小說＋漫畫＋預購新書...";
  chrome.runtime.sendMessage({ type: "sync_bw_newbooks" }, (r) => {
    if (r && r.ok) {
      st.innerHTML = `<span style="color:#86efac;">✅ 同步完成！新增 ${r.added || 0} 本電子新刊，為 ${r.matched_existing || 0} 本現有新書標上「📱 已有電子書」！</span>`;
    } else {
      st.innerHTML = `<span style="color:#fca5a5;">⚠️ ${(r && r.error) || "同步失敗（建議先開任一 BOOK☆WALKER 分頁再重試）"}</span>`;
    }
  });
});

document.getElementById("btn-save").addEventListener("click", async () => {
  const base = document.getElementById("inp-base").value.trim().replace(/\/+$/, "") || DEFAULT_BASE;
  await chrome.storage.local.set({ bt_api_base: base });
  await checkConn();
});

loadState();
