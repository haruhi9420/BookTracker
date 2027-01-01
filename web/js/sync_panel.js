/**
 * BookTracker 雲端寫入閘道、500 萬格配額監控、選擇性結構備份與一鍵智慧恢復面板（web/js/sync_panel.js，v5.1.13）
 */
(function () {
  if (window.__btSyncPanelInit) return;
  window.__btSyncPanelInit = true;

  let _inspectedUploadFile = null;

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
        <h3 style="margin:0;font-size:1.04rem;">☁️ 雲端寫入閘道、結構化備份匯出與一鍵智慧恢復（v5.1.13）</h3>
        <div style="display:flex;gap:8px;flex-wrap:wrap;">
          <button type="button" id="btn-sp-refresh" class="btn btn-sm">🔄 重新整理狀態</button>
          <button type="button" id="btn-sp-check-quota" class="btn btn-sm btn-accent">📊 檢查試算表配額</button>
          <button type="button" id="btn-sp-backup-now" class="btn btn-sm btn-primary">💾 立即備份（DB＋個人圖片 → 本機＋Drive）</button>
        </div>
      </div>

      <div id="sp-gateway-bar" style="padding:10px 12px;border-radius:10px;border:1px solid var(--border);background:var(--panel-2);margin-bottom:10px;font-size:0.86rem;">
        正在讀取雲端寫入閘道狀態...
      </div>

      <div id="sp-quota-bar" style="display:none;padding:10px 12px;border-radius:10px;border:1px solid var(--border);background:var(--panel-2);margin-bottom:10px;font-size:0.86rem;"></div>

      <div class="toolbar" style="margin-bottom:10px;flex-wrap:wrap;gap:10px;">
        <label style="font-size:0.84rem;display:inline-flex;align-items:center;gap:5px;">
          <input type="checkbox" id="sp-bak-enabled" checked /> 啟用每日自動快照（含 DB＋個人珍貴圖片）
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

      <!-- 📦 自訂選擇性匯出備份檔（內嵌 backup_manifest.json 資料結構） -->
      <div style="padding:10px 12px;border-radius:10px;border:1px solid var(--border);background:var(--surface-inset);margin-bottom:10px;">
        <div style="font-weight:700;font-size:0.88rem;margin-bottom:6px;">📦 自訂匯出結構化備份檔（每次打包自動內嵌 <code>backup_manifest.json</code> 資料結構供系統自動恢復）</div>
        <div class="toolbar" style="flex-wrap:wrap;gap:10px;margin-bottom:6px;">
          <label style="font-size:0.82rem;display:inline-flex;align-items:center;gap:5px;cursor:pointer;">
            <input type="checkbox" id="sp-exp-db" checked /> 🗄️ 核心資料庫（booktracker.db）
          </label>
          <label style="font-size:0.82rem;display:inline-flex;align-items:center;gap:5px;cursor:pointer;">
            <input type="checkbox" id="sp-exp-portable-cfg" checked /> ⚙️ 純設定檔（主題／分流／VIP／黑名單・不含密鑰）
          </label>
          <label style="font-size:0.82rem;display:inline-flex;align-items:center;gap:5px;cursor:pointer;" title="換電腦全套搬家專用，強制搭配密碼認證加密（.btenc）防止密鑰明文外洩">
            <input type="checkbox" id="sp-exp-full-cfg" /> 🔑 含完整連線與密鑰 config.json（強制加密）
          </label>
          <label style="font-size:0.82rem;display:inline-flex;align-items:center;gap:5px;cursor:pointer;">
            <input type="checkbox" id="sp-exp-personal" checked /> 🖼️ 個人上傳圖片（創作者頭像／橫幅・公開簽名照・自訂書封）
          </label>
          <label style="font-size:0.82rem;display:inline-flex;align-items:center;gap:5px;cursor:pointer;">
            <input type="checkbox" id="sp-exp-private" checked /> 🔒 含私密簽名照
          </label>
          <label style="font-size:0.82rem;display:inline-flex;align-items:center;gap:5px;cursor:pointer;">
            <input type="checkbox" id="sp-exp-all-covers" /> 📚 含全部書店書封快取（換電腦搬家免重抓）
          </label>
          <label style="font-size:0.82rem;display:inline-flex;align-items:center;gap:5px;cursor:pointer;">
            <input type="checkbox" id="sp-exp-encrypt" /> 🔐 密碼加密匯出（.btenc）
          </label>
          <button type="button" id="btn-sp-export-bundle" class="btn btn-sm btn-primary">📥 打包並下載備份檔</button>
        </div>
        <div id="sp-export-result" style="font-size:0.8rem;color:var(--muted);"></div>
      </div>

      <!-- ♻️ 一鍵智慧恢復（支援從電腦選擇任意 .zip/.btenc 或本機備份清單直接還原） -->
      <div style="padding:10px 12px;border-radius:10px;border:1px solid rgba(59,130,246,0.4);background:rgba(59,130,246,0.08);margin-bottom:10px;">
        <div style="font-weight:700;font-size:0.88rem;margin-bottom:6px;">♻️ 一鍵智慧恢復（自動讀取備份結構歸位資料庫與所有分區圖片；覆寫前自動留存現有 DB 備份）</div>
        <div class="toolbar" style="flex-wrap:wrap;gap:8px;">
          <input type="file" id="sp-restore-file" accept=".zip,.btenc" style="font-size:0.82rem;" />
          <input type="password" id="sp-restore-pwd" placeholder="若為 .btenc 加密檔請填密碼（留空自動用已存密碼）" style="min-width:250px;flex:1;" />
          <button type="button" id="btn-sp-inspect-upload" class="btn btn-sm">🔍 預檢備份內容</button>
          <button type="button" id="btn-sp-restore-upload" class="btn btn-sm btn-danger" disabled>♻️ 確認一鍵恢復</button>
        </div>
        <div id="sp-restore-preview" style="margin-top:6px;font-size:0.81rem;color:var(--muted);"></div>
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
    document.getElementById("btn-sp-export-bundle").addEventListener("click", exportCustomBackup);
    const fullCfgChk = document.getElementById("sp-exp-full-cfg");
    const encChk = document.getElementById("sp-exp-encrypt");
    if (fullCfgChk && encChk) {
      fullCfgChk.addEventListener("change", () => {
        if (fullCfgChk.checked) encChk.checked = true;
      });
    }
    document.getElementById("sp-restore-file").addEventListener("change", () => {
      const inp = document.getElementById("sp-restore-file");
      _inspectedUploadFile = (inp && inp.files && inp.files[0]) ? inp.files[0] : null;
      document.getElementById("btn-sp-restore-upload").disabled = true;
      document.getElementById("sp-restore-preview").textContent = _inspectedUploadFile
        ? `已選擇檔案：${_inspectedUploadFile.name}，請點「🔍 預檢備份內容」確認結構後再一鍵恢復。`
        : "";
    });
    document.getElementById("btn-sp-inspect-upload").addEventListener("click", inspectUploadedBackup);
    document.getElementById("btn-sp-restore-upload").addEventListener("click", restoreUploadedBackup);
  }

  function _formatManifestSummary(info) {
    const c = info.counts || {};
    const parts = [];
    if (info.has_database) parts.push(`🗄️ 資料庫（Schema v${info.db_schema_version || "?"}）`);
    if (info.has_full_config) parts.push("🔑 完整設定檔（含連線與密鑰）");
    else if (info.has_portable_config) parts.push("⚙️ 純設定檔（主題／分流／VIP・去密鑰）");
    if (c.creators_media) parts.push(`🎨 創作者圖 ${c.creators_media} 檔`);
    if (c.collection_public) parts.push(`✍️ 公開簽名照 ${c.collection_public} 檔`);
    if (c.collection_private) parts.push(`🔒 私密簽名照 ${c.collection_private} 檔`);
    if (c.custom_covers) parts.push(`🖼️ 自訂書封 ${c.custom_covers} 檔`);
    if (c.all_covers) parts.push(`📚 全部書封 ${c.all_covers} 檔`);
    return parts.join(" ｜ ") || "（無可識別內容）";
  }

  async function exportCustomBackup() {
    const btn = document.getElementById("btn-sp-export-bundle");
    const out = document.getElementById("sp-export-result");
    const payload = {
      include_db: Boolean(document.getElementById("sp-exp-db")?.checked),
      include_portable_config: Boolean(document.getElementById("sp-exp-portable-cfg")?.checked),
      include_full_config: Boolean(document.getElementById("sp-exp-full-cfg")?.checked),
      include_personal_media: Boolean(document.getElementById("sp-exp-personal")?.checked),
      include_private_media: Boolean(document.getElementById("sp-exp-private")?.checked),
      include_all_covers: Boolean(document.getElementById("sp-exp-all-covers")?.checked),
      encrypt: Boolean(document.getElementById("sp-exp-encrypt")?.checked) || Boolean(document.getElementById("sp-exp-full-cfg")?.checked),
    };
    if (!payload.include_db && !payload.include_personal_media && !payload.include_all_covers && !payload.include_portable_config && !payload.include_full_config) {
      return _toast("請至少勾選一項要匯出的項目", true);
    }
    btn.disabled = true;
    btn.textContent = "⏳ 打包結構化備份中...";
    try {
      const res = await _req("/api/backup/export", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const kb = (Number(res.size_bytes || 0) / 1024).toFixed(1);
      const m = res.manifest || {};
      const c = m.counts || {};
      const summary = `已產出 <code>${_esc(res.filename)}</code>（${kb} KB・個人圖 ${(c.creators_media || 0) + (c.collection_public || 0) + (c.collection_private || 0)} 檔・書封 ${(c.custom_covers || 0) + (c.all_covers || 0)} 檔）`;
      if (out) {
        out.innerHTML = `✅ ${summary} <a href="${_esc(res.download_url)}" class="btn btn-sm btn-success" style="margin-left:8px;text-decoration:none;">⬇️ 立即下載</a>`;
      }
      _toast(`✅ 已打包備份檔：${res.filename}，開始下載！`);
      if (res.download_url) {
        const a = document.createElement("a");
        a.href = res.download_url;
        a.download = res.filename;
        document.body.appendChild(a);
        a.click();
        a.remove();
      }
      refreshAll();
    } catch (err) {
      _toast("匯出備份失敗：" + err.message, true);
    } finally {
      btn.disabled = false;
      btn.textContent = "📥 打包並下載備份檔";
    }
  }

  async function inspectUploadedBackup() {
    if (!_inspectedUploadFile) return _toast("請先選擇要預檢的備份檔（.zip 或 .btenc）", true);
    const pv = document.getElementById("sp-restore-preview");
    pv.textContent = "⏳ 正在解密並解析 backup_manifest.json 結構...";
    try {
      const fd = new FormData();
      fd.append("file", _inspectedUploadFile);
      const pwd = document.getElementById("sp-restore-pwd")?.value || "";
      if (pwd) fd.append("password", pwd);
      const res = await _req("/api/backup/inspect", { method: "POST", body: fd });
      pv.innerHTML = `✅ <strong>結構預檢通過</strong>（${_esc(res.schema)}${res.created_at ? "・建立於 " + _esc(res.created_at) : ""}）：<br/>${_formatManifestSummary(res)}`;
      document.getElementById("btn-sp-restore-upload").disabled = false;
    } catch (err) {
      pv.innerHTML = `<span style="color:#ef4444;">❌ 預檢失敗：${_esc(err.message)}</span>`;
      document.getElementById("btn-sp-restore-upload").disabled = true;
    }
  }

  async function restoreUploadedBackup() {
    if (!_inspectedUploadFile) return _toast("請先選擇並預檢備份檔", true);
    if (!confirm(`確定從「${_inspectedUploadFile.name}」執行一鍵智慧恢復嗎？\n\n系統會自動先備份目前資料庫至 data/backups/db/，再依 backup_manifest.json 還原資料庫與所有分區圖片。`)) return;
    const btn = document.getElementById("btn-sp-restore-upload");
    btn.disabled = true;
    btn.textContent = "⏳ 一鍵恢復中...";
    try {
      const fd = new FormData();
      fd.append("file", _inspectedUploadFile);
      const pwd = document.getElementById("sp-restore-pwd")?.value || "";
      if (pwd) fd.append("password", pwd);
      const res = await _req("/api/backup/restore", { method: "POST", body: fd });
      const cfgMsg = res.restored_config_mode === "full" ? "・完整設定已還原" : (res.restored_config_mode === "portable" ? "・純設定已合併" : "");
      _toast(`♻️ 一鍵恢復完成（資料庫：${res.restored_db ? "已還原" : "未更動"}・圖片歸位 ${res.restored_media_total || 0} 檔${cfgMsg}），即將重新整理畫面！`);
      setTimeout(() => window.location.reload(), 900);
    } catch (err) {
      _toast("一鍵恢復失敗：" + err.message, true);
      btn.disabled = false;
      btn.textContent = "♻️ 確認一鍵恢復";
    }
  }

  async function restoreLocalBackupFile(filename) {
    try {
      const pwd = document.getElementById("sp-restore-pwd")?.value || "";
      const info = await _req("/api/backup/inspect", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ filename, password: pwd }),
      });
      const detail = _formatManifestSummary(info).replace(/<[^>]+>/g, "");
      if (!confirm(`確定從本機備份「${filename}」執行一鍵智慧恢復嗎？\n\n偵測內容：${detail}\n\n（覆寫前會自動將現有資料庫安全備份至 data/backups/db/）`)) return;
      const res = await _req("/api/backup/restore", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ filename, password: pwd, restore_db: true, restore_media: true, restore_config: true }),
      });
      const cfgMsg = res.restored_config_mode === "full" ? "・完整設定已還原" : (res.restored_config_mode === "portable" ? "・純設定已合併" : "");
      _toast(`♻️ 一鍵恢復完成（資料庫：${res.restored_db ? "已還原" : "未更動"}・圖片歸位 ${res.restored_media_total || 0} 檔${cfgMsg}），即將重新整理畫面！`);
      setTimeout(() => window.location.reload(), 900);
    } catch (err) {
      _toast("一鍵恢復失敗：" + err.message, true);
    }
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
          listEl.textContent = "本機尚無備份檔（點擊上方「立即備份」或「打包並下載備份檔」即可建立）。";
        } else {
          listEl.innerHTML = `<div style="font-weight:700;margin-bottom:5px;color:var(--text);">📦 本機備份檔案清單（共 ${list.length} 份・支援直接下載或一鍵智慧恢復）：</div>` +
            `<div style="display:flex;flex-direction:column;gap:5px;">` +
            list.slice(0, 8).map((b) => `
              <div style="display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:6px;padding:6px 10px;border-radius:8px;border:1px solid var(--border);background:var(--panel-2);">
                <span>${b.encrypted ? "🔐" : "🗜️"} <code>${_esc(b.filename)}</code> <span style="opacity:0.78;">(${b.size_mb} MB・${_esc(b.created_at)})</span></span>
                <span style="display:flex;gap:6px;">
                  <a href="/api/backup/download/${encodeURIComponent(b.filename)}" class="btn btn-sm" style="text-decoration:none;padding:2px 8px;font-size:0.74rem;">⬇️ 下載</a>
                  <button type="button" class="btn btn-sm btn-primary" data-sp-restore-fn="${_esc(b.filename)}" style="padding:2px 8px;font-size:0.74rem;">♻️ 一鍵恢復</button>
                </span>
              </div>
            `).join("") + `</div>`;
          listEl.querySelectorAll("[data-sp-restore-fn]").forEach((btn) => {
            btn.addEventListener("click", () => restoreLocalBackupFile(btn.dataset.spRestoreFn));
          });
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
      _toast("✅ 已儲存每日自動備份與 Google Drive 設定！");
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
        ? `✅ 已建立結構化備份 ${res.filename}（含個人圖片）並上傳至 Google Drive！`
        : `✅ 已建立本機結構化備份 ${res.filename}（Drive：${drv.error || "尚未設定 GAS 或略過"}）`;
      _toast(msg);
      refreshAll();
    } catch (err) {
      _toast("備份失敗：" + err.message, true);
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  window.BTSyncPanel = { mountPanel, refreshAll, checkSheetQuota, runBackupNow, exportCustomBackup, restoreLocalBackupFile };

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", refreshAll);
  } else {
    refreshAll();
  }
})();
