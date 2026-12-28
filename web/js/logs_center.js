/**
 * BookTracker LOG 中心擴充模組（web/js/logs_center.js，零編譯原生 JS）
 * 負責：
 *  1. 檔案大小輪轉（50 MB 預設）與封存上限（500 MB 預設／淘汰或僅提醒）設定面板
 *  2. 立即手動封存目前 LOG 為 .zip 壓縮檔
 *  3. 歷史封存檔（logs/archive/BookTracker_LOG_*.zip）清單瀏覽與串流關鍵字檢索
 */
(function () {
  if (window.__btLogsCenterInit) return;
  window.__btLogsCenterInit = true;

  function _esc(s) {
    return String(s || "").replace(/[&<>"']/g, (c) => ({
      "&": "&amp;",
      "<": "&lt;",
      ">": "&gt;",
      '"': "&quot;",
      "'": "&#39;",
    }[c]));
  }

  function _toast(msg, isErr) {
    if (typeof window.showToast === "function") {
      window.showToast(msg, Boolean(isErr));
    }
  }

  async function _req(url, opts) {
    const resp = await fetch(url, opts || {});
    const data = await resp.json().catch(() => ({ ok: false, error: `HTTP ${resp.status}` }));
    if (!resp.ok || data.ok === false) {
      throw new Error(data.error || `HTTP ${resp.status}`);
    }
    return data;
  }

  function mountArchivePanel() {
    const tabLogs = document.getElementById("tab-logs");
    if (!tabLogs || document.getElementById("bt-logs-archive-card")) return;

    const card = document.createElement("div");
    card.id = "bt-logs-archive-card";
    card.className = "card";
    card.style.marginTop = "14px";
    card.innerHTML = `
      <div style="display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:8px;margin-bottom:10px;">
        <h3 style="margin:0;font-size:1.02rem;">🗜️ 檔案大小封存歸檔中心（50 MB 自動壓縮 ／ 500 MB 上限控管）</h3>
        <div style="display:flex;gap:8px;flex-wrap:wrap;">
          <button type="button" id="btn-log-rotate-now" class="btn btn-sm btn-accent">🗜️ 立即封存目前 LOG (.zip)</button>
          <button type="button" id="btn-log-archives-refresh" class="btn btn-sm">🔄 重新整理封存清單</button>
        </div>
      </div>

      <div class="toolbar" style="margin-bottom:10px;flex-wrap:wrap;gap:8px;">
        <label style="font-size:0.82rem;display:inline-flex;align-items:center;gap:5px;">
          單檔壓縮上限 (MB)：
          <input type="number" id="log-cfg-max-file-mb" min="1" max="200" value="50" style="width:74px;" />
        </label>
        <label style="font-size:0.82rem;display:inline-flex;align-items:center;gap:5px;">
          封存總量上限 (MB)：
          <input type="number" id="log-cfg-max-archive-mb" min="50" max="5000" step="50" value="500" style="width:86px;" />
        </label>
        <label style="font-size:0.82rem;display:inline-flex;align-items:center;gap:5px;">
          超量策略：
          <select id="log-cfg-overflow-policy">
            <option value="prune_oldest">自動淘汰最舊封存檔（推薦）</option>
            <option value="warn_only">僅提醒不自動刪除</option>
          </select>
        </label>
        <button type="button" id="btn-log-save-archive-cfg" class="btn btn-sm btn-primary">💾 儲存封存策略</button>
        <span id="log-archive-summary" style="font-size:0.82rem;color:var(--muted);"></span>
      </div>

      <div class="toolbar" style="margin-bottom:10px;flex-wrap:wrap;gap:8px;">
        <select id="log-archive-select" style="min-width:260px;">
          <option value="">（尚無歷史封存檔）</option>
        </select>
        <input type="text" id="log-archive-keyword" placeholder="在所選 .zip 封存檔中串流檢索關鍵字／trace_id..." style="min-width:240px;flex:1;" />
        <button type="button" id="btn-log-archive-search" class="btn btn-sm btn-primary">🔍 檢索此封存檔</button>
      </div>

      <div id="log-archive-results" class="log-stream" style="max-height:320px;display:none;"></div>
    `;
    tabLogs.appendChild(card);

    document.getElementById("btn-log-save-archive-cfg").addEventListener("click", saveArchiveConfig);
    document.getElementById("btn-log-rotate-now").addEventListener("click", rotateLogsNow);
    document.getElementById("btn-log-archives-refresh").addEventListener("click", loadLogArchives);
    document.getElementById("btn-log-archive-search").addEventListener("click", searchSelectedArchive);
    document.getElementById("log-archive-keyword").addEventListener("keydown", (ev) => {
      if (ev.key === "Enter") searchSelectedArchive();
    });
  }

  async function loadLogArchives() {
    mountArchivePanel();
    try {
      const [cfgRes, archRes] = await Promise.all([
        _req("/api/logs/config"),
        _req("/api/logs/archives"),
      ]);
      const cfg = cfgRes.config || {};
      const fEl = document.getElementById("log-cfg-max-file-mb");
      const aEl = document.getElementById("log-cfg-max-archive-mb");
      const pEl = document.getElementById("log-cfg-overflow-policy");
      if (fEl && cfg.max_file_mb) fEl.value = cfg.max_file_mb;
      if (aEl && cfg.max_archive_total_mb) aEl.value = cfg.max_archive_total_mb;
      if (pEl && cfg.archive_overflow_policy) pEl.value = cfg.archive_overflow_policy;

      const list = archRes.archives || [];
      const sumEl = document.getElementById("log-archive-summary");
      if (sumEl) {
        const warnTxt = archRes.overflow_warning ? " ⚠️ 已超過容量上限" : "";
        sumEl.textContent = `目前共 ${archRes.archive_count || 0} 份封存（${archRes.archive_total_mb || 0} / ${archRes.max_archive_total_mb || 500} MB）${warnTxt}`;
      }
      const sel = document.getElementById("log-archive-select");
      if (sel) {
        const cur = sel.value;
        if (!list.length) {
          sel.innerHTML = `<option value="">（尚無歷史封存檔）</option>`;
        } else {
          sel.innerHTML = list
            .map((a) => `<option value="${_esc(a.filename)}">${_esc(a.filename)}（${a.size_kb} KB・${_esc(a.created_at)}）</option>`)
            .join("");
          if (list.some((a) => a.filename === cur)) sel.value = cur;
        }
      }
    } catch (_) {}
  }

  async function saveArchiveConfig() {
    try {
      const max_file_mb = parseInt(document.getElementById("log-cfg-max-file-mb").value || "50", 10);
      const max_archive_total_mb = parseInt(document.getElementById("log-cfg-max-archive-mb").value || "500", 10);
      const archive_overflow_policy = document.getElementById("log-cfg-overflow-policy").value || "prune_oldest";
      await _req("/api/logs/config", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ max_file_mb, max_archive_total_mb, archive_overflow_policy }),
      });
      _toast(`✅ 已更新封存策略：單檔 ${max_file_mb} MB ／ 總上限 ${max_archive_total_mb} MB`);
      await loadLogArchives();
    } catch (err) {
      _toast("儲存封存策略失敗：" + err.message, true);
    }
  }

  async function rotateLogsNow() {
    try {
      const res = await _req("/api/logs/rotate_now", { method: "POST" });
      if (res.rotated) {
        _toast(`🗜️ 已封存至 ${res.archive_name}`);
      } else {
        _toast(res.message || "目前活動 LOG 為空");
      }
      await loadLogArchives();
      if (typeof window.loadLogs === "function") window.loadLogs();
    } catch (err) {
      _toast("手動封存失敗：" + err.message, true);
    }
  }

  async function searchSelectedArchive() {
    const sel = document.getElementById("log-archive-select");
    const box = document.getElementById("log-archive-results");
    if (!sel || !sel.value || !box) {
      _toast("請先選擇一份封存檔", true);
      return;
    }
    const kw = (document.getElementById("log-archive-keyword").value || "").trim();
    box.style.display = "block";
    box.innerHTML = `<div style="padding:14px;text-align:center;color:var(--muted);">🔍 串流檢索封存檔中...</div>`;
    try {
      const qs = new URLSearchParams({ keyword: kw, limit: "200" });
      const res = await _req(`/api/logs/archives/${encodeURIComponent(sel.value)}?${qs.toString()}`);
      const rows = res.entries || [];
      if (!rows.length) {
        box.innerHTML = `<div style="padding:14px;text-align:center;color:var(--muted);">已掃描 ${res.scanned_count || 0} 筆，未找到符合條件的歷史紀錄。</div>`;
        return;
      }
      box.innerHTML = rows
        .map((e) => {
          const det = e.details ? `<div class="log-details">${_esc(e.details)}</div>` : "";
          const tid = e.trace_id ? `<span class="log-act" style="margin-left:6px;">#${_esc(e.trace_id)}</span>` : "";
          return `
            <div class="log-row lvl-${_esc(e.level)}">
              <span class="log-ts">${_esc(e.ts)}</span>
              <span><span class="log-lvl ${_esc(e.level)}">${_esc(e.level)}</span></span>
              <span><span class="log-cat">${_esc(e.category || e.module || "系統")}</span></span>
              <div class="log-msg">${_esc(e.message)}<span class="log-act">${_esc(e.action)}</span>${tid}${det}</div>
            </div>
          `;
        })
        .join("");
    } catch (err) {
      box.innerHTML = `<div style="padding:14px;text-align:center;color:#f87171;">❌ ${_esc(err.message)}</div>`;
    }
  }

  window.BTLogsCenter = {
    mountArchivePanel,
    loadLogArchives,
    rotateLogsNow,
    searchSelectedArchive,
  };

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", () => {
      mountArchivePanel();
      loadLogArchives();
    });
  } else {
    mountArchivePanel();
    loadLogArchives();
  }
})();
