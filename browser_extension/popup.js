const DEFAULT_BASE = "http://127.0.0.1:8765";

async function loadState() {
  const res = await chrome.storage.local.get(["bt_api_base"]);
  const base = res.bt_api_base || DEFAULT_BASE;
  document.getElementById("inp-base").value = base;
  await checkConn();
}

async function checkConn() {
  const st = document.getElementById("conn-status");
  const cs = document.getElementById("crawl-status");
  st.textContent = "⏳ 測試連線中...";
  chrome.runtime.sendMessage({ type: "api_call", path: "/api/doujin/ping", method: "GET" }, (r) => {
    if (r && r.ok) {
      const ds = r.doujin_settings || {};
      st.innerHTML = `<strong style="color:#86efac;">🟢 已連線 BookTracker v${r.app_version || "4.1.1"}</strong><br/><span class="muted">已登錄社團：${r.circles_count || 0} 個｜任一本提醒：${ds.notify_any_owned_circle_author !== false ? "開啟" : "關閉"}</span>`;
    } else {
      st.innerHTML = `<strong style="color:#fca5a5;">🔴 尚未連線本機 BookTracker</strong><br/><span class="muted">請先啟動 BookTracker.exe 再重試</span>`;
    }
  });
  chrome.runtime.sendMessage({ type: "get_crawl_status" }, (r) => {
    if (r && r.status) {
      const s = r.status;
      cs.textContent = s.last_run
        ? `背景慢爬：${s.last_run} ${s.last_target} (${s.last_result})`
        : "背景慢爬：待機中（需於 BookTracker「同人社團」分頁開啟）";
    }
  });
}

document.getElementById("btn-save").addEventListener("click", async () => {
  const val = (document.getElementById("inp-base").value || DEFAULT_BASE).trim().replace(/\/+$/, "");
  await chrome.storage.local.set({ bt_api_base: val });
  await checkConn();
});

document.getElementById("btn-open-ui").addEventListener("click", async () => {
  const res = await chrome.storage.local.get(["bt_api_base"]);
  const base = (res.bt_api_base || DEFAULT_BASE).replace(/\/+$/, "");
  chrome.tabs.create({ url: `${base}/?tab=doujin` });
});

loadState();
