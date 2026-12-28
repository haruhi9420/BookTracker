/**
 * BookTracker 雲端寫入閘道、500 萬格配額監控與 Google Drive 每日備份面板（web/js/sync_panel.js，v4.14.0）
 */
(function () {
  if (window.__btSyncPanelInit) return;
  window.__btSyncPanelInit = true;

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
    if (typeof window.showToast === "function") window.showToast(msg, Boolean(isErr));
  }

  async function _req(url, opts) {
    const resp = await fetch(url, opts || {});
    const data = await resp.json().catch(() => ({ ok: false, error: `HTTP ${resp.status}` }));
    if (!resp.ok || data.ok === false) throw new Error(data.error || `HTTP ${resp.status}`);
    return data;
  }

  function mountPanel() {
    const tabSettings = document.getElementById("tab-settings");
    if (!tabSettings || document.getElementById("bt-v414-sync-backup-card")) return;

    const card = document.createElement("div");
    card.id = "bt-v414-sync-backup-card";
    card.className = "card";
    card.style.marginTop = "14px";
    card.innerHTML = `
      <div style="display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:8px;margin-bottom:10px;">
        <h3 style="margin:0;font-size:1.04rem;">☁️ 雲端寫入閘道、500 萬儲存格配額與 Google Drive 每日自動備份（v4.14.0）</h3>
        <div style="display:flex;gap:8px;flex-wrap:wrap;">
          <button type="button" id="btn-sp-refresh" class="btn btn-sm">🔄 重新整理狀態</button>
          <button type="button" id="btn-sp-check-quota" class="btn btn-sm btn-accent">📊 檢查試算表配額</button>
          <button type="button" id="btn-sp-backup-now" class="btn btn-sm btn-primary">💾 立即備份 DB（本機＋Drive）</button>
        </div>
      </div>

      <div id="sp-gateway-bar" style="padding:10px 12px;border-radius:10px;border:1px solid var(--border);background:var(--panel-2);margin-bottom:10px;font-size:0.86rem;">
        正在讀取雲端寫入閘道狀態...
      </div>

      <div id="sp-quota-bar" style="display:none;padding:10px 12px;border-radius:10px;border:1px solid var(--border);background:var(--panel-2);margin-bottom:10px;font-size:0.86rem;"></div>

      <div class="toolbar" style="margin-bottom:10px;flex-wrap:wrap;gap:10px;">
        <label style="font-size:0.84rem;display:inline-flex;align-items:center;gap:5px;">
          <input type="checkbox" id="sp-bak-enabled" checked /> 啟用每日精簡 DB 快照
        </label>
        <label style="font-size:0.84rem;display:inline-flex;align-items:center;gap:5px;">
          本機留存(份)：
          <input type="number" id="sp-bak-local-keep" min="1" max="90" value="7" style="width:66px;" />
        </label>
        <label style="font-size:0.84rem;display:inline-flex;align-items:center;gap:5px;">
          Drive 留存(份)：
          <input type="number" id="sp-bak-drive-keep" min="1" max="365" value="30" style="width:72px;" />
        </label>
        <label style="font-size:0.84rem;display:inline-flex;align-items:center;gap:5px;">
          <input type="checkbox" id="sp-bak-encrypt" /> 🔐 啟用密碼認證加密（.btenc）
        </label>
        <input type="password" id="sp-bak-password" placeholder="加密密碼（留空維持原密碼）" style="width:200px;" />
        <button type="button" id="btn-sp-save-bak-cfg" class="btn btn-sm btn-primary">💾 儲存備份設定</button>
      </div>

      <div id="sp-drive-status" style="font-size:0.83rem;margin-bottom:8px;"></div>
      <div id="sp-backups-list" style="font-size:0.83rem;color:var(--muted);margin-bottom:10px;"></div>
      <div id="sp-jobs-box" style="font-size:0.83rem;color:var(--muted);"></div>
    `;
    tabSettings.appendChild(card);

    document.getElementById("btn-sp-refresh").addEventListener("click", refreshAll);
    document.getElementById("btn-sp-check-quota").addEventListener("click", checkSheetQuota);
    document.getElementById("btn-sp-backup-now").addEventListener("click", runBackupNow);
    document.getElementById("btn-sp-save-bak-cfg").addEventListener("click", saveBackupConfig);
  }

  async function refreshAll() {
    mountPanel();
    try {
      const [syncRes, bakRes, jobsRes] = await Promise.all([
        _req("/api/sync/status").catch(() => null),
        _req("/api/backup/status").catch(() => null),
        _req("/api/jobs?limit=10").catch(() => null),
      ]);

      const gwBox = document.getElementById("sp-gateway-bar");
      if (gwBox && syncRes) {
        const st = syncRes.status || syncRes;
        const pending = Number(st.pending_count || 0);
        const brk = Boolean(st.breaker_open);
        const resetBtn = brk
          ? `<button type="button" id="btn-sp-reset-breaker" class="btn btn-sm btn-danger" style="margin-left:10px;">🔓 重置斷路器並續傳</button>`
          : "";
        gwBox.innerHTML = `
          <strong>⚡ 寫入閘道狀態：</strong>
          待推送佇列 <strong>${pending}</strong> 筆 ｜
          斷路器：${brk ? `<span style="color:#ef4444;font-weight:700;">已開啟（暫停自動重送）</span>` : `<span style="color:#10b981;font-weight:700;">正常運作</span>`}
          ${resetBtn}
        `;
        const rBtn = document.getElementById("btn-sp-reset-breaker");
        if (rBtn) {
          rBtn.addEventListener("click", async () => {
            await _req("/api/sync/reset_breaker", { method: "POST" });
            _toast("✅ 已重置寫入閘道斷路器！");
            refreshAll();
          });
        }
      }

      if (bakRes && bakRes.ok) {
        const c = bakRes.config || {};
        document.getElementById("sp-bak-enabled").checked = Boolean(c.enabled);
        document.getElementById("sp-bak-local-keep").value = c.local_keep_count || 7;
        document.getElementById("sp-bak-drive-keep").value = c.drive_keep_count || 30;
        document.getElementById("sp-bak-encrypt").checked = Boolean(c.encrypt_enabled);
        const drvBox = document.getElementById("sp-drive-status");
        if (drvBox) {
          if (c.last_drive_error) {
            const isPerm = /DriveApp|權限|permission/i.test(c.last_drive_error);
            const hint = isPerm
              ? "（請至 Apps Script 編輯器上方下拉選單選擇 <code>authorizeDriveBackup</code> → 點「▶ 執行」允許雲端硬碟權限，再重新部署一次新版本即可！）"
              : "";
            drvBox.innerHTML = `<div style="padding:8px 10px;border-radius:8px;border:1px solid rgba(245,158,11,0.5);background:rgba(245,158,11,0.12);">⚠️ <strong>Google Drive 上傳提醒：</strong>${_esc(c.last_drive_error)} ${hint}</div>`;
          } else if (c.last_drive_file_id) {
            const openBtn = c.last_drive_folder_url
              ? ` <a href="${_esc(c.last_drive_folder_url)}" target="_blank" rel="noopener" class="btn btn-sm" style="margin-left:8px;text-decoration:none;">📂 開啟 Google Drive 備份資料夾</a>`
              : "";
            drvBox.innerHTML = `<div style="padding:8px 10px;border-radius:8px;border:1px solid rgba(16,185,129,0.45);background:rgba(16,185,129,0.1);">✅ <strong>Google Drive 雲端備份正常</strong>（最新上傳：<code>${_esc(c.last_backup_filename || "")}</code>・${_esc(c.last_backup_at || "")}）${openBtn}</div>`;
          } else {
            drvBox.innerHTML = "";
          }
        }
        const listEl = document.getElementById("sp-backups-list");
        const list = bakRes.local_backups || [];
        if (!list.length) {
          listEl.textContent = "本機尚無 SQLite 精簡快照（點擊上方「立即備份 DB」即可建立，資料夾不含 config.json 密鑰）。";
        } else {
          listEl.innerHTML = `<strong>📦 本機精簡快照（共 ${list.length} 份，上限 ${c.local_keep_count || 7} 份）：</strong>` +
            list.slice(0, 5).map((b) => `
              <span class="badge" style="margin:3px 6px 3px 0;">
                ${b.encrypted ? "🔐" : "🗜️"} ${_esc(b.filename)} (${b.size_mb} MB)
              </span>
            `).join("");
        }
      }

      const jobsBox = document.getElementById("sp-jobs-box");
      if (jobsBox && jobsRes && jobsRes.ok) {
        const jobs = jobsRes.jobs || [];
        if (!jobs.length) {
          jobsBox.textContent = "⚙️ 背景任務中心：目前無近期任務紀錄。";
        } else {
          jobsBox.innerHTML = `<strong>⚙️ 背景任務中心（執行中 ${jobsRes.active_count || 0}）：</strong> ` +
            jobs.slice(0, 4).map((j) => `<span class="badge" style="margin-right:6px;">${_esc(j.label)} [${_esc(j.status)} ${j.percent}%]</span>`).join("");
        }
      }
    } catch (_) {}
  }

  async function checkSheetQuota() {
    const qBox = document.getElementById("sp-quota-bar");
    if (!qBox) return;
    qBox.style.display = "block";
    qBox.textContent = "⏳ 正在向 Google 試算表查詢所有分頁儲存格總量...";
    try {
      const res = await _req("/api/sheet/quota");
      const q = res.quota || {};
      const pct = Number(q.usage_pct || 0);
      const color = q.critical ? "#ef4444" : (q.warning ? "#f59e0b" : "#10b981");
      qBox.innerHTML = `
        <strong>📊 Google 試算表 500 萬格配額監控：</strong>
        已使用 <strong style="color:${color};">${Number(q.used_cells || 0).toLocaleString()} / ${Number(q.max_cells || 5000000).toLocaleString()} 格（${pct}%）</strong>
        ｜ 共 ${q.sheet_count || 0} 張分頁
        ${q.critical ? " ⚠️ 警告：已達 85% 警戒線，建議清理冗餘空列！" : (q.warning ? " 提醒：已超過 70% 使用率。" : " ✅ 空間充裕")}
      `;
    } catch (err) {
      qBox.innerHTML = `<span style="color:#ef4444;">❌ 查詢配額失敗：${_esc(err.message)}</span>`;
    }
  }

  async function saveBackupConfig() {
    try {
      const payload = {
        enabled: document.getElementById("sp-bak-enabled").checked,
        local_keep_count: parseInt(document.getElementById("sp-bak-local-keep").value || "7", 10),
        drive_keep_count: parseInt(document.getElementById("sp-bak-drive-keep").value || "30", 10),
        encrypt_enabled: document.getElementById("sp-bak-encrypt").checked,
      };
      const pwd = document.getElementById("sp-bak-password").value;
      if (pwd) payload.password = pwd;
      await _req("/api/backup/config", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      document.getElementById("sp-bak-password").value = "";
      _toast("✅ 已儲存每日精簡 DB 與 Google Drive 備份設定！");
      refreshAll();
    } catch (err) {
      _toast("儲存失敗：" + err.message, true);
    }
  }

  async function runBackupNow() {
    const btn = document.getElementById("btn-sp-backup-now");
    if (btn) btn.disabled = true;
    try {
      const res = await _req("/api/sync/backup_db_now", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ upload_to_drive: true }),
      });
      const drv = res.drive || {};
      const msg = drv.uploaded
        ? `✅ 已建立精簡快照 ${res.filename} 並上傳至 Google Drive！`
        : `✅ 已建立本機精簡快照 ${res.filename}（Drive：${drv.error || "尚未設定 GAS 或略過"}）`;
      _toast(msg);
      refreshAll();
    } catch (err) {
      _toast("備份失敗：" + err.message, true);
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  window.BTSyncPanel = { mountPanel, refreshAll, checkSheetQuota, runBackupNow };

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", refreshAll);
  } else {
    refreshAll();
  }
})();
