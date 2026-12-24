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
    if (r && r.ok) {
      const ds = r.doujin_settings || {};
      st.innerHTML = `<strong style="color:#86efac;">🟢 已連線 BookTracker v${r.app_version || "4.2.0"}</strong><br/><span class="muted">已登錄社團：${r.circles_count || 0} 個｜任一本提醒：${ds.notify_any_owned_circle_author !== false ? "開啟" : "關閉"}</span>`;
    } else {
      st.innerHTML = `<strong style="color:#fca5a5;">🔴 尚未連線本機 BookTracker</strong><br/><span class="muted">請先啟動 BookTracker.exe 再重試</span>`;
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

document.getElementById("btn-check-auth").addEventListener("click", () => {
  const box = document.getElementById("auth-status-box");
  if (box) box.textContent = "⏳ 正在檢測哈密瓜與虎之穴登入／R18 狀態...";
  chrome.runtime.sendMessage({ type: "check_auth_now" }, (r) => {
    if (r && r.ok) renderAuthBox(r.store_auth);
    else if (box) box.textContent = "⚠️ 檢測失敗，請確認網路連線。";
  });
});

document.getElementById("btn-audit-store")?.addEventListener("click", () => {
  const st = document.getElementById("audit-status");
  const btn = document.getElementById("btn-audit-store");
  if (btn) btn.disabled = true;
  if (st) st.textContent = "⏳ 正在逐本核對哈密瓜／虎之穴詳情頁（請勿關閉瀏覽器）...";
  chrome.runtime.sendMessage({ type: "audit_store_books" }, (r) => {
    if (btn) btn.disabled = false;
    if (r && r.ok) {
      st.innerHTML = `<span style="color:#86efac;">✅ 校正完成（共掃描 ${r.scanned || 0} 本）！商業社歸位 ${r.fixed_commercial || 0} 本、移出誤登社團 ${r.removed_circles || 0} 個、補齊繪師 ${r.fixed_authors || 0} 本、重抓無遮罩封面 ${r.fixed_covers || 0} 張！</span>`;
    } else {
      st.innerHTML = `<span style="color:#fca5a5;">⚠️ ${(r && r.error) || "校正失敗，請確認本機 BookTracker 已開啟且商店已登入"}</span>`;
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

document.getElementById("btn-open-ui").addEventListener("click", async () => {
  const res = await chrome.storage.local.get(["bt_api_base"]);
  const base = (res.bt_api_base || DEFAULT_BASE).replace(/\/+$/, "");
  chrome.tabs.create({ url: `${base}/?tab=doujin` });
});

loadState();
