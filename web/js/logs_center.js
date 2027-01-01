/**
 * BookTracker LOG 中心與統一操作回滾中心擴充模組（web/js/logs_center.js，v5.1.12，零編譯原生 JS）
 * 負責：
 *  1. 「📋 紀錄 LOG」頂部雙子分頁切換：📜 活動紀錄與封存 ｜ ♻️ 統一操作回滾中心
 *  2. 統一收容全系統本機可逆操作（SQLite undo_snapshots 最近 100 筆：書籍／系列群組／決策／簽名／雙版本合併）＋ ☁️ 雲端回滾庫
 *  3. 提供 trace_id 雙向索引供一般 LOG 列自動顯示「[↩️ 可還原]」徽章並一鍵定位
 *  4. 檔案大小輪轉（50 MB 預設）與封存上限（500 MB 預設）設定面板與 .zip 歷史檢索
 */
(function () {
  if (window.__btLogsCenterInit) return;
  window.__btLogsCenterInit = true;

  let _activeLogsSub = "activity"; // "activity" | "rollback"
  let _rbModule = "ALL";           // "ALL" | "BOOKS" | "SERIES" | "COLLECTION" | "CLOUD"
  let _rbEntries = [];
  let _rbCounts = {};
  let _rbTraceMap = {};            // trace_id -> undo_id（僅未還原之最新一筆）
  let _focusUndoId = "";

  const MOD_LABELS = {
    BOOKS: "📚 書籍與一致化",
    SERIES: "🧭 系列與群組",
    COLLECTION: "✍️ 創作者與收藏",
    DOUJIN: "🎨 同人社團",
    SYSTEM: "⚙️ 系統設定",
  };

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

  function setLogsSubTab(sub) {
    _activeLogsSub = sub === "rollback" ? "rollback" : "activity";
    const tabLogs = document.getElementById("tab-logs");
    if (!tabLogs) return;
    const rbCard = document.getElementById("bt-logs-rollback-card");
    const archCard = document.getElementById("bt-logs-archive-card");
    const btnAct = document.getElementById("btn-logs-sub-activity");
    const btnRb = document.getElementById("btn-logs-sub-rollback");

    // 原始活動紀錄卡為 #tab-logs 內除了導覽條、回滾卡與封存卡以外的子卡
    Array.from(tabLogs.children).forEach((ch) => {
      if (ch.id === "bt-logs-subbar") return;
      if (ch.id === "bt-logs-rollback-card") {
        ch.style.display = _activeLogsSub === "rollback" ? "block" : "none";
      } else {
        ch.style.display = _activeLogsSub === "activity" ? "" : "none";
      }
    });
    if (archCard) archCard.style.display = _activeLogsSub === "activity" ? "block" : "none";
    if (rbCard) rbCard.style.display = _activeLogsSub === "rollback" ? "block" : "none";
    if (btnAct) btnAct.className = `btn btn-sm ${_activeLogsSub === "activity" ? "btn-primary" : ""}`;
    if (btnRb) btnRb.className = `btn btn-sm ${_activeLogsSub === "rollback" ? "btn-primary" : ""}`;

    if (_activeLogsSub === "rollback") {
      loadRollbackCenter();
    }
  }

  function mountSubNavAndRollbackPanel() {
    const tabLogs = document.getElementById("tab-logs");
    if (!tabLogs) return;

    if (!document.getElementById("bt-logs-subbar")) {
      const bar = document.createElement("div");
      bar.id = "bt-logs-subbar";
      bar.className = "card";
      bar.style.cssText = "margin-bottom:12px;padding:10px 14px;display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:8px;";
      bar.innerHTML = `
        <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;">
          <button type="button" id="btn-logs-sub-activity" class="btn btn-sm btn-primary">📜 活動紀錄與封存</button>
          <button type="button" id="btn-logs-sub-rollback" class="btn btn-sm">♻️ 統一操作回滾中心 <span id="bt-rb-restorable-badge" class="badge badge-blue" style="margin-left:4px;">0</span></button>
        </div>
        <span style="font-size:0.8rem;color:var(--muted);">全系統可逆操作統一收容（本機最近 100 筆 SQLite 快照 ＋ 雲端回滾庫）</span>
      `;
      tabLogs.insertBefore(bar, tabLogs.firstChild);
      document.getElementById("btn-logs-sub-activity").addEventListener("click", () => setLogsSubTab("activity"));
      document.getElementById("btn-logs-sub-rollback").addEventListener("click", () => setLogsSubTab("rollback"));
    }

    if (!document.getElementById("bt-logs-rollback-card")) {
      const rb = document.createElement("div");
      rb.id = "bt-logs-rollback-card";
      rb.className = "card";
      rb.style.display = "none";
      rb.innerHTML = `
        <div style="display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:8px;margin-bottom:10px;">
          <div>
            <h3 style="margin:0;font-size:1.06rem;">♻️ 統一操作回滾與還原中心</h3>
            <div style="font-size:0.81rem;color:var(--muted);margin-top:2px;">
              收容全站「書籍刪除／編修／一致化／雙版本合併」、「系列群組與決策／已整理隱藏」、「簽名刪除」與「☁️ 雲端試算表回滾庫」，一鍵還原並自動走統一寫入閘道同步。
            </div>
          </div>
          <button type="button" id="btn-rb-refresh" class="btn btn-sm">🔄 重新整理</button>
        </div>
        <div id="bt-rb-mod-bar" style="display:flex;gap:6px;flex-wrap:wrap;margin-bottom:12px;"></div>
        <div id="bt-rb-list" style="display:flex;flex-direction:column;gap:8px;"></div>
      `;
      const bar = document.getElementById("bt-logs-subbar");
      tabLogs.insertBefore(rb, bar ? bar.nextSibling : tabLogs.firstChild);
      document.getElementById("btn-rb-refresh").addEventListener("click", loadRollbackCenter);
    }
  }

  function renderRbModBar() {
    const bar = document.getElementById("bt-rb-mod-bar");
    if (!bar) return;
    const c = _rbCounts || {};
    const tabs = [
      { k: "ALL", lbl: `全部本機 (${c.ALL || 0})` },
      { k: "BOOKS", lbl: `📚 書籍與一致化 (${c.BOOKS || 0})` },
      { k: "SERIES", lbl: `🧭 系列與群組 (${c.SERIES || 0})` },
      { k: "COLLECTION", lbl: `✍️ 創作者與收藏 (${c.COLLECTION || 0})` },
      { k: "CLOUD", lbl: "☁️ 雲端試算表回滾庫" },
    ];
    bar.innerHTML = tabs.map((t) =>
      `<button type="button" class="btn btn-sm ${_rbModule === t.k ? "btn-primary" : ""}" data-rb-mod="${t.k}">${t.lbl}</button>`
    ).join("");
    bar.querySelectorAll("[data-rb-mod]").forEach((btn) => {
      btn.addEventListener("click", () => {
        _rbModule = btn.dataset.rbMod;
        loadRollbackCenter();
      });
    });
  }

  async function refreshRollbackIndexSilent() {
    try {
      const res = await _req("/api/rollback/list?limit=100");
      _rbEntries = res.entries || [];
      _rbCounts = res.counts || {};
      _rbTraceMap = {};
      _rbEntries.forEach((e) => {
        if (!e.restored && e.trace_id && !_rbTraceMap[e.trace_id]) {
          _rbTraceMap[e.trace_id] = e.id;
        }
      });
      const badge = document.getElementById("bt-rb-restorable-badge");
      if (badge) badge.textContent = String(_rbCounts.RESTORABLE || 0);
    } catch (_) {}
  }

  async function loadRollbackCenter() {
    mountSubNavAndRollbackPanel();
    const box = document.getElementById("bt-rb-list");
    if (!box) return;
    renderRbModBar();
    box.innerHTML = `<div style="padding:18px;text-align:center;color:var(--muted);">⏳ 載入統一回滾紀錄中...</div>`;

    if (_rbModule === "CLOUD") {
      try {
        const res = await _req("/api/sheet/cloud_rollback?limit=50");
        const rows = res.records || res.items || [];
        if (!rows.length) {
          box.innerHTML = `<div style="padding:20px;text-align:center;color:var(--muted);border:1px dashed var(--border);border-radius:10px;">☁️ 雲端回滾庫目前沒有紀錄（或尚未連線 Google 試算表）。</div>`;
          return;
        }
        box.innerHTML = rows.map((r) => `
          <div style="display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:8px;padding:10px 12px;border:1px solid var(--border);border-radius:10px;background:var(--surface-inset);">
            <div style="min-width:220px;flex:1;">
              <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                <span class="badge badge-blue">☁️ 雲端</span>
                <span class="badge">${_esc(r.sheet || r.sheet_name || "")}</span>
                <strong>${_esc(r.title || r.action || "雲端紀錄")}</strong>
                <span style="font-size:0.76rem;color:var(--muted);">${_esc(r.timestamp || r.time || "")}</span>
              </div>
              <div style="font-size:0.78rem;color:var(--muted);margin-top:3px;">動作：${_esc(r.action || "")}｜來源：${_esc(r.source || "")}</div>
            </div>
            <button type="button" class="btn btn-sm btn-primary" data-cloud-rb-row="${_esc(r.row_num)}">↩️ 從雲端救回</button>
          </div>
        `).join("");
        box.querySelectorAll("[data-cloud-rb-row]").forEach((btn) => {
          btn.addEventListener("click", async () => {
            const rnum = Number(btn.dataset.cloudRbRow || 0);
            if (!rnum || !confirm("確定從雲端試算表回滾庫救回此列資料嗎？")) return;
            btn.disabled = true;
            try {
              await _req("/api/sheet/cloud_rollback/restore", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ row_num: rnum }),
              });
              _toast("✅ 已從雲端回滾庫救回書籍！");
              if (typeof window.loadCachedSheetState === "function") window.loadCachedSheetState();
              loadRollbackCenter();
            } catch (err) {
              _toast("雲端救回失敗：" + err.message, true);
              btn.disabled = false;
            }
          });
        });
      } catch (err) {
        box.innerHTML = `<div style="padding:18px;text-align:center;color:#f87171;">❌ 讀取雲端回滾庫失敗：${_esc(err.message)}</div>`;
      }
      return;
    }

    try {
      const params = new URLSearchParams({ limit: "100" });
      if (_rbModule && _rbModule !== "ALL") params.set("module", _rbModule);
      const res = await _req("/api/rollback/list?" + params.toString());
      _rbEntries = res.entries || [];
      _rbCounts = res.counts || {};
      const badge = document.getElementById("bt-rb-restorable-badge");
      if (badge) badge.textContent = String(_rbCounts.RESTORABLE || 0);
      renderRbModBar();

      if (!_rbEntries.length) {
        box.innerHTML = `<div style="padding:20px;text-align:center;color:var(--muted);border:1px dashed var(--border);border-radius:10px;">目前此分類尚無可回滾的操作紀錄。</div>`;
        return;
      }

      box.innerHTML = _rbEntries.map((e) => {
        const isFocus = _focusUndoId && _focusUndoId === e.id;
        const modLbl = MOD_LABELS[e.module] || e.module;
        const statusHtml = e.restored
          ? `<span class="badge" style="opacity:0.75;">✅ 已還原（${_esc(e.restored_at)}）</span>`
          : `<button type="button" class="btn btn-sm btn-primary" data-rb-restore="${_esc(e.id)}">↩️ 一鍵還原</button>`;
        return `
          <div data-rb-card="${_esc(e.id)}" style="display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:10px;padding:10px 12px;border:1.5px solid ${isFocus ? "var(--primary)" : "var(--border)"};border-radius:10px;background:${e.restored ? "var(--panel-2)" : "var(--surface-inset)"};opacity:${e.restored ? "0.72" : "1"};">
            <div style="min-width:240px;flex:1;">
              <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                <span class="badge badge-blue">${_esc(modLbl)}</span>
                <strong style="font-size:0.88rem;">${_esc(e.label)}</strong>
                <span class="badge" style="font-size:0.72rem;">影響 ${e.count || 1} 項</span>
                <span style="font-size:0.75rem;color:var(--muted);">${_esc(e.created_at)}</span>
                ${e.trace_id ? `<code style="font-size:0.7rem;opacity:0.75;">#${_esc(e.trace_id)}</code>` : ""}
              </div>
              ${e.summary ? `<div style="font-size:0.78rem;color:var(--muted);margin-top:3px;">${_esc(e.summary)}</div>` : ""}
            </div>
            <div>${statusHtml}</div>
          </div>
        `;
      }).join("");

      box.querySelectorAll("[data-rb-restore]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          const uid = btn.dataset.rbRestore;
          const ent = _rbEntries.find((x) => x.id === uid);
          if (!ent) return;
          if (!confirm(`確定要一鍵還原以下操作嗎？\n\n「${ent.label}」\n時間：${ent.created_at}\n摘要：${ent.summary || "共 " + ent.count + " 項"}`)) return;
          btn.disabled = true;
          btn.textContent = "⏳ 還原中...";
          try {
            await _req("/api/rollback/restore", {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ id: uid, local_first: true }),
            });
            _toast(`♻️ 已完成還原「${ent.label}」！`);
            if (typeof window.loadCachedSheetState === "function") window.loadCachedSheetState();
            if (typeof window.refreshSeriesHub === "function") window.refreshSeriesHub();
            if (window.BTCollectionHub && typeof window.BTCollectionHub.refresh === "function") window.BTCollectionHub.refresh();
            if (typeof window.loadLogs === "function") window.loadLogs();
            await loadRollbackCenter();
          } catch (err) {
            _toast("還原失敗：" + err.message, true);
            btn.disabled = false;
            btn.textContent = "↩️ 一鍵還原";
          }
        });
      });

      if (_focusUndoId) {
        const hit = box.querySelector(`[data-rb-card="${CSS.escape(_focusUndoId)}"]`);
        if (hit) hit.scrollIntoView({ behavior: "smooth", block: "center" });
        _focusUndoId = "";
      }
    } catch (err) {
      box.innerHTML = `<div style="padding:18px;text-align:center;color:#f87171;">❌ 載入回滾清單失敗：${_esc(err.message)}</div>`;
    }
  }

  window.openLogsRollbackCenter = (focusUndoId = "") => {
    _focusUndoId = String(focusUndoId || "").trim();
    _rbModule = "ALL";
    if (typeof window.switchTab === "function") {
      window.switchTab("logs");
    } else {
      document.querySelector('[data-tab="logs"]')?.click();
    }
    mountSubNavAndRollbackPanel();
    setLogsSubTab("rollback");
  };

  function mountArchivePanel() {
    mountSubNavAndRollbackPanel();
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
    refreshRollbackIndexSilent();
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
    loadRollbackCenter,
    refreshRollbackIndexSilent,
    setLogsSubTab,
    getRestorableTraceMap: () => ({ ..._rbTraceMap }),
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
