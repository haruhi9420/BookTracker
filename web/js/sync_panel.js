/**
 * BookTracker 雲端寫入閘道、500 萬格配額監控、雙軌自動備份（雲端輕量核心＋本地完整含圖路徑）與一鍵智慧恢復面板（web/js/sync_panel.js，v5.1.15）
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
        <h3 style="margin:0;font-size:1.04rem;">☁️ 雲端寫入閘道、雙軌自動備份（雲端輕量＋本地完整含圖）與一鍵智慧恢復（v5.1.15）</h3>
        <div style="display:flex;gap:8px;flex-wrap:wrap;">
          <button type="button" id="btn-sp-refresh" class="btn btn-sm">🔄 重新整理狀態</button>
          <button type="button" id="btn-sp-check-quota" class="btn btn-sm btn-accent">📊 檢查試算表配額</button>
          <button type="button" id="btn-sp-backup-now" class="btn btn-sm btn-primary">💾 立即執行雙軌備份</button>
        </div>
      </div>

      <div id="sp-gateway-bar" style="padding:10px 12px;border-radius:10px;border:1px solid var(--border);background:var(--panel-2);margin-bottom:10px;font-size:0.86rem;">
        正在讀取雲端寫入閘道狀態...
      </div>

      <div id="sp-quota-bar" style="display:none;padding:10px 12px;border-radius:10px;border:1px solid var(--border);background:var(--panel-2);margin-bottom:10px;font-size:0.86rem;"></div>

      <!-- ☁️ 軌 1：雲端 GAS 每日輕量核心備份（不含圖片，永不超時） -->
      <div style="padding:10px 12px;border-radius:10px;border:1px solid var(--border);background:var(--panel-2);margin-bottom:10px;">
        <div style="font-weight:700;font-size:0.88rem;margin-bottom:6px;">☁️ 軌 1｜每日雲端 GAS 輕量核心備份（僅含精簡 DB ＋ 全部系統設定檔 ＋ 結構檔，<strong>不含圖片</strong>確保上傳秒傳不超時）</div>
        <div class="toolbar" style="flex-wrap:wrap;gap:10px;">
          <label style="font-size:0.83rem;display:inline-flex;align-items:center;gap:5px;cursor:pointer;">
            <input type="checkbox" id="sp-bak-enabled" checked /> 啟用每日自動備份
          </label>
          <label style="font-size:0.83rem;display:inline-flex;align-items:center;gap:5px;">
            本機留存(份)：<input type="number" id="sp-bak-local-keep" min="1" max="90" value="7" style="width:62px;" />
          </label>
          <label style="font-size:0.83rem;display:inline-flex;align-items:center;gap:5px;">
            Drive 留存(份)：<input type="number" id="sp-bak-drive-keep" min="1" max="365" value="30" style="width:66px;" />
          </label>
          <label style="font-size:0.83rem;display:inline-flex;align-items:center;gap:5px;cursor:pointer;" title="勾選＝包含全部系統設定與個人連線／密鑰（config.json）；不勾＝去密鑰純系統設定（config_portable.json）">
            <input type="checkbox" id="sp-bak-full-cfg" /> 🔑 含完整系統設定與密鑰（config.json）
          </label>
          <label style="font-size:0.83rem;display:inline-flex;align-items:center;gap:5px;cursor:pointer;">
            <input type="checkbox" id="sp-bak-encrypt" /> 🔐 雲端備份密碼加密（.btenc）
          </label>
        </div>
      </div>

      <!-- 📂 軌 2：本地完整備份路徑（同步雲端硬碟資料夾／OneDrive／NAS，含全部 4 區圖片實體） -->
      <div style="padding:10px 12px;border-radius:10px;border:1px solid rgba(16,185,129,0.42);background:rgba(16,185,129,0.08);margin-bottom:10px;">
        <div style="font-weight:700;font-size:0.88rem;margin-bottom:6px;">📂 軌 2｜本地完整備份路徑（同步打包 <strong>DB ＋ 全部系統設定 ＋ 全部 4 區圖片實體</strong>成單一完整包，適合指向 Google Drive 電腦版／OneDrive／NAS 自動同步）</div>
        <div class="toolbar" style="flex-wrap:wrap;gap:8px;margin-bottom:6px;">
          <input type="text" id="sp-full-dir" placeholder="留空＝停用；例：G:\\我的雲端硬碟\\BookTracker_FullBackup 或 D:\\Backup" style="min-width:280px;flex:1;" />
          <button type="button" id="btn-sp-browse-full-dir" class="btn btn-sm">📁 瀏覽選資料夾</button>
          <label style="font-size:0.82rem;display:inline-flex;align-items:center;gap:5px;">
            留存(份)：<input type="number" id="sp-full-keep" min="1" max="30" value="3" style="width:58px;" />
          </label>
        </div>
        <div class="toolbar" style="flex-wrap:wrap;gap:10px;">
          <label style="font-size:0.82rem;display:inline-flex;align-items:center;gap:5px;cursor:pointer;">
            <input type="checkbox" id="sp-full-include-cfg" checked /> 🔑 含完整系統設定與密鑰（config.json）
          </label>
          <label style="font-size:0.82rem;display:inline-flex;align-items:center;gap:5px;cursor:pointer;" title="預設關閉＝不加密純 .zip，本地出事免記密碼直接點「一鍵恢復」">
            <input type="checkbox" id="sp-full-encrypt" /> 🔐 本地完整包啟用加密（.btenc；預設不加密）
          </label>
          <span style="margin-left:auto;display:inline-flex;gap:8px;align-items:center;flex-wrap:wrap;">
            <input type="password" id="sp-bak-password" placeholder="共用加密密碼（留空維持原密碼）" style="width:210px;" />
            <button type="button" id="btn-sp-save-bak-cfg" class="btn btn-sm btn-primary">💾 儲存雙軌備份設定</button>
          </span>
        </div>
      </div>

      <!-- 📦 自訂選擇性匯出備份檔（即時顯示各區檔案數與容量 MB） -->
      <div style="padding:10px 12px;border-radius:10px;border:1px solid var(--border);background:var(--surface-inset);margin-bottom:10px;">
        <div style="font-weight:700;font-size:0.88rem;margin-bottom:6px;">📦 自訂手動匯出結構化備份檔（每次打包自動內嵌 <code>backup_manifest.json</code> 供一鍵智慧恢復）</div>
        <div class="toolbar" style="flex-wrap:wrap;gap:10px;margin-bottom:6px;">
          <label style="font-size:0.82rem;display:inline-flex;align-items:center;gap:5px;cursor:pointer;">
            <input type="checkbox" id="sp-exp-db" checked /> <span id="sp-lbl-db">🗄️ 核心資料庫（booktracker.db）</span>
          </label>
          <label style="font-size:0.82rem;display:inline-flex;align-items:center;gap:5px;cursor:pointer;">
            <input type="checkbox" id="sp-exp-portable-cfg" checked /> ⚙️ 全部系統設定檔（去密鑰）
          </label>
          <label style="font-size:0.82rem;display:inline-flex;align-items:center;gap:5px;cursor:pointer;">
            <input type="checkbox" id="sp-exp-full-cfg" /> 🔑 含完整系統設定與密鑰（config.json）
          </label>
          <label style="font-size:0.82rem;display:inline-flex;align-items:center;gap:5px;cursor:pointer;">
            <input type="checkbox" id="sp-exp-personal" checked /> <span id="sp-lbl-personal">🖼️ 個人上傳圖片（創作者圖・公開簽名照・自訂書封）</span>
          </label>
          <label style="font-size:0.82rem;display:inline-flex;align-items:center;gap:5px;cursor:pointer;">
            <input type="checkbox" id="sp-exp-private" checked /> <span id="sp-lbl-private">🔒 私密簽名實拍圖</span>
          </label>
          <label style="font-size:0.82rem;display:inline-flex;align-items:center;gap:5px;cursor:pointer;">
            <input type="checkbox" id="sp-exp-all-covers" /> <span id="sp-lbl-covers">📚 全部已下載書籍封面圖（data/covers/）</span>
          </label>
          <label style="font-size:0.82rem;display:inline-flex;align-items:center;gap:5px;cursor:pointer;">
            <input type="checkbox" id="sp-exp-encrypt" /> 🔐 密碼加密匯出（.btenc；不勾＝不加密）
          </label>
          <button type="button" id="btn-sp-export-bundle" class="btn btn-sm btn-primary">📥 打包並下載備份檔</button>
        </div>
        <div id="sp-export-hint" style="display:none;font-size:0.78rem;color:var(--warn);margin-bottom:4px;">💡 提醒：您已勾選「含完整系統設定與密鑰」但未勾選加密，產出檔將為不加密 <code>.zip</code>（僅限本人電腦保管，切勿外傳）。</div>
        <div id="sp-export-result" style="font-size:0.8rem;color:var(--muted);"></div>
      </div>

      <!-- ♻️ 一鍵智慧恢復（支援上傳任意 .zip/.btenc 或直接從下方清單還原） -->
      <div style="padding:10px 12px;border-radius:10px;border:1px solid rgba(59,130,246,0.4);background:rgba(59,130,246,0.08);margin-bottom:10px;">
        <div style="font-weight:700;font-size:0.88rem;margin-bottom:6px;">♻️ 一鍵智慧恢復（自動讀取 <code>backup_manifest.json</code> 歸位資料庫、全部系統設定與各分區圖片；支援不加密 <code>.zip</code> 與加密 <code>.btenc</code>；覆寫前自動備份原 DB 與原設定）</div>
        <div class="toolbar" style="flex-wrap:wrap;gap:8px;">
          <input type="file" id="sp-restore-file" accept=".zip,.btenc" style="font-size:0.82rem;" />
          <input type="password" id="sp-restore-pwd" placeholder="僅 .btenc 加密檔需填密碼（不加密檔免填）" style="min-width:250px;flex:1;" />
          <button type="button" id="btn-sp-inspect-upload" class="btn btn-sm">🔍 預檢備份內容</button>
          <button type="button" id="btn-sp-restore-upload" class="btn btn-sm btn-danger" disabled>♻️ 確認一鍵恢復</button>
        </div>
        <div id="sp-restore-preview" style="margin-top:6px;font-size:0.81rem;color:var(--muted);"></div>
      </div>

      <div id="sp-drive-status" style="font-size:0.83rem;margin-bottom:8px;"></div>
      <div id="sp-local-full-list" style="font-size:0.83rem;color:var(--muted);margin-bottom:10px;"></div>
      <div id="sp-backups-list" style="font-size:0.83rem;color:var(--muted);margin-bottom:10px;"></div>
      <div id="sp-jobs-box" style="font-size:0.83rem;color:var(--muted);"></div>
    `;
    tabSettings.appendChild(card);

    document.getElementById("btn-sp-refresh").addEventListener("click", refreshAll);
    document.getElementById("btn-sp-check-quota").addEventListener("click", checkSheetQuota);
    document.getElementById("btn-sp-backup-now").addEventListener("click", runBackupNow);
    document.getElementById("btn-sp-save-bak-cfg").addEventListener("click", saveBackupConfig);
    document.getElementById("btn-sp-browse-full-dir").addEventListener("click", browseLocalFullDir);
    document.getElementById("btn-sp-export-bundle").addEventListener("click", exportCustomBackup);

    const updateExportHint = () => {
      const fullOn = Boolean(document.getElementById("sp-exp-full-cfg")?.checked);
      const encOn = Boolean(document.getElementById("sp-exp-encrypt")?.checked);
      const hint = document.getElementById("sp-export-hint");
      if (hint) hint.style.display = (fullOn && !encOn) ? "block" : "none";
    };
    document.getElementById("sp-exp-full-cfg")?.addEventListener("change", updateExportHint);
    document.getElementById("sp-exp-encrypt")?.addEventListener("change", updateExportHint);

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

  async function browseLocalFullDir() {
    const btn = document.getElementById("btn-sp-browse-full-dir");
    if (btn) btn.disabled = true;
    try {
      const res = await _req("/api/backup/browse_dir", { method: "POST" });
      if (!res.canceled && res.path) {
        document.getElementById("sp-full-dir").value = res.path;
        _toast(`📂 已選擇本地完整備份路徑：${res.path}（請點「💾 儲存雙軌備份設定」套用）`);
      }
    } catch (err) {
      _toast("開啟資料夾視窗失敗：" + err.message, true);
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  function _formatManifestSummary(info) {
    const c = info.counts || {};
    const parts = [];
    if (info.has_database) parts.push(`🗄️ 資料庫（Schema v${info.db_schema_version || "?"}）`);
    if (info.has_full_config) parts.push("🔑 完整系統設定檔（含連線與密鑰）");
    else if (info.has_portable_config) parts.push("⚙️ 全部系統設定檔（去密鑰）");
    if (c.creators_media) parts.push(`🎨 創作者圖 ${c.creators_media} 檔`);
    if (c.collection_public) parts.push(`✍️ 公開簽名照 ${c.collection_public} 檔`);
    if (c.collection_private) parts.push(`🔒 私密簽名照 ${c.collection_private} 檔`);
    if (c.custom_covers) parts.push(`🖼️ 自訂書封 ${c.custom_covers} 檔`);
    if (c.all_covers) parts.push(`📚 全部已下載書籍封面圖 ${c.all_covers} 檔`);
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
      encrypt: Boolean(document.getElementById("sp-exp-encrypt")?.checked),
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
      const mb = (Number(res.size_bytes || 0) / (1024 * 1024)).toFixed(2);
      const m = res.manifest || {};
      const c = m.counts || {};
      const summary = `已產出 <code>${_esc(res.filename)}</code>（${mb} MB・個人圖 ${(c.creators_media || 0) + (c.collection_public || 0) + (c.collection_private || 0)} 檔・書籍封面 ${(c.custom_covers || 0) + (c.all_covers || 0)} 檔）`;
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
    pv.textContent = "⏳ 正在解析 backup_manifest.json 結構...";
    try {
      const fd = new FormData();
      fd.append("file", _inspectedUploadFile);
      const pwd = document.getElementById("sp-restore-pwd")?.value || "";
      if (pwd) fd.append("password", pwd);
      const res = await _req("/api/backup/inspect", { method: "POST", body: fd });
      pv.innerHTML = `✅ <strong>結構預檢通過</strong>（${_esc(res.schema)}${res.created_at ? "・建立於 " + _esc(res.created_at) : ""}）：<br/>${_formatManifestSummary(res)}`;
      document.getElementById("btn-sp-restore-upload").disabled = false;
    } catch (err) {
      pv.innerHTML = `<span style="color:var(--danger);">❌ 預檢失敗：${_esc(err.message)}</span>`;
      document.getElementById("btn-sp-restore-upload").disabled = true;
    }
  }

  async function restoreUploadedBackup() {
    if (!_inspectedUploadFile) return _toast("請先選擇並預檢備份檔", true);
    if (!confirm(`確定從「${_inspectedUploadFile.name}」執行一鍵智慧恢復嗎？\n\n系統會自動先備份目前資料庫至 data/backups/db/、舊設定至 data/backups/config/，再依 backup_manifest.json 完整歸位。`)) return;
    const btn = document.getElementById("btn-sp-restore-upload");
    btn.disabled = true;
    btn.textContent = "⏳ 一鍵恢復中...";
    try {
      const fd = new FormData();
      fd.append("file", _inspectedUploadFile);
      const pwd = document.getElementById("sp-restore-pwd")?.value || "";
      if (pwd) fd.append("password", pwd);
      const res = await _req("/api/backup/restore", { method: "POST", body: fd });
      const cfgMsg = res.restored_config_mode === "full" ? "・完整系統設定已還原" : (res.restored_config_mode === "portable" ? "・純系統設定已合併" : "");
      _toast(`♻️ 一鍵恢復完成（資料庫：${res.restored_db ? "已還原" : "未更動"}・圖片歸位 ${res.restored_media_total || 0} 檔${cfgMsg}），即將重新整理畫面！`);
      setTimeout(() => window.location.reload(), 900);
    } catch (err) {
      _toast("一鍵恢復失敗：" + err.message, true);
      btn.disabled = false;
      btn.textContent = "♻️ 確認一鍵恢復";
    }
  }

  async function restoreLocalBackupFile(filename, source) {
    try {
      const pwd = document.getElementById("sp-restore-pwd")?.value || "";
      const src = source || "";
      const info = await _req("/api/backup/inspect", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ filename, password: pwd, source: src }),
      });
      const detail = _formatManifestSummary(info).replace(/<[^>]+>/g, "");
      if (!confirm(`確定從備份「${filename}」執行一鍵智慧恢復嗎？\n\n偵測內容：${detail}\n\n（覆寫前會自動備份現有資料庫至 data/backups/db/、舊設定至 data/backups/config/）`)) return;
      const res = await _req("/api/backup/restore", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ filename, password: pwd, source: src, restore_db: true, restore_media: true, restore_config: true }),
      });
      const cfgMsg = res.restored_config_mode === "full" ? "・完整系統設定已還原" : (res.restored_config_mode === "portable" ? "・純系統設定已合併" : "");
      _toast(`♻️ 一鍵恢復完成（資料庫：${res.restored_db ? "已還原" : "未更動"}・圖片歸位 ${res.restored_media_total || 0} 檔${cfgMsg}），即將重新整理畫面！`);
      setTimeout(() => window.location.reload(), 900);
    } catch (err) {
      _toast("一鍵恢復失敗：" + err.message, true);
    }
  }

  function _renderBackupFileRows(el, list, titleText, source) {
    if (!el) return;
    if (!list.length) {
      el.innerHTML = "";
      return;
    }
    const qSrc = source ? `?source=${encodeURIComponent(source)}` : "";
    el.innerHTML = `<div style="font-weight:700;margin-bottom:5px;color:var(--text);">${titleText}（共 ${list.length} 份）：</div>` +
      `<div style="display:flex;flex-direction:column;gap:5px;">` +
      list.slice(0, 8).map((b) => `
        <div style="display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:6px;padding:6px 10px;border-radius:8px;border:1px solid var(--border);background:var(--panel-2);">
          <span>${b.encrypted ? "🔐" : "🗜️"} <code>${_esc(b.filename)}</code> <span style="opacity:0.78;">(${b.size_mb} MB・${_esc(b.created_at)})</span></span>
          <span style="display:flex;gap:6px;">
            <a href="/api/backup/download/${encodeURIComponent(b.filename)}${qSrc}" class="btn btn-sm" style="text-decoration:none;padding:2px 8px;font-size:0.74rem;">⬇️ 下載</a>
            <button type="button" class="btn btn-sm btn-primary" data-sp-restore-fn="${_esc(b.filename)}" data-sp-restore-src="${_esc(source || "")}" style="padding:2px 8px;font-size:0.74rem;">♻️ 一鍵恢復</button>
          </span>
        </div>
      `).join("") + `</div>`;
    el.querySelectorAll("[data-sp-restore-fn]").forEach((btn) => {
      btn.addEventListener("click", () => restoreLocalBackupFile(btn.dataset.spRestoreFn, btn.dataset.spRestoreSrc));
    });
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
          斷路器：${brk ? `<span style="color:var(--danger);font-weight:700;">已開啟（暫停自動重送）</span>` : `<span style="color:var(--success);font-weight:700;">正常運作</span>`}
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
        document.getElementById("sp-bak-full-cfg").checked = Boolean(c.include_full_config);
        document.getElementById("sp-bak-encrypt").checked = Boolean(c.encrypt_enabled);
        document.getElementById("sp-full-dir").value = c.local_full_backup_dir || "";
        document.getElementById("sp-full-keep").value = c.local_full_keep_count || 3;
        document.getElementById("sp-full-include-cfg").checked = c.local_full_include_full_config !== false;
        document.getElementById("sp-full-encrypt").checked = Boolean(c.local_full_encrypt);

        // 更新各區實際檔案數與容量 MB 標籤
        const ss = bakRes.storage_summary || {};
        if (ss.db) {
          const el = document.getElementById("sp-lbl-db");
          if (el) el.textContent = `🗄️ 核心資料庫（booktracker.db・${ss.db.size_mb} MB）`;
        }
        if (ss.personal_non_private) {
          const el = document.getElementById("sp-lbl-personal");
          const p = ss.personal_non_private;
          if (el) el.textContent = `🖼️ 個人上傳圖片（創作者 ${(ss.creators || {}).count || 0}・公開簽名 ${(ss.collection_public || {}).count || 0}・自訂書封 ${(ss.custom_covers || {}).count || 0} 檔・${p.size_mb} MB）`;
        }
        if (ss.collection_private) {
          const el = document.getElementById("sp-lbl-private");
          if (el) el.textContent = `🔒 私密簽名實拍圖（${ss.collection_private.count} 檔・${ss.collection_private.size_mb} MB）`;
        }
        if (ss.covers) {
          const el = document.getElementById("sp-lbl-covers");
          if (el) el.textContent = `📚 全部已下載書籍封面圖（${ss.covers.count.toLocaleString()} 檔・${ss.covers.size_mb} MB）`;
        }

        const drvBox = document.getElementById("sp-drive-status");
        if (drvBox) {
          const banners = [];
          if (c.last_drive_error) {
            const isPerm = /DriveApp|權限|permission/i.test(c.last_drive_error);
            const hint = isPerm
              ? "（請至 Apps Script 編輯器上方下拉選單選擇 <code>authorizeDriveBackup</code> → 點「▶ 執行」允許雲端硬碟權限，再重新部署一次新版本即可！）"
              : "";
            banners.push(`<div style="padding:8px 10px;border-radius:8px;border:1px solid rgba(245,158,11,0.5);background:rgba(245,158,11,0.12);margin-bottom:6px;">⚠️ <strong>Google Drive 上傳提醒：</strong>${_esc(c.last_drive_error)} ${hint}</div>`);
          } else if (c.last_drive_file_id) {
            const openBtn = c.last_drive_folder_url
              ? ` <a href="${_esc(c.last_drive_folder_url)}" target="_blank" rel="noopener" class="btn btn-sm" style="margin-left:8px;text-decoration:none;">📂 開啟 Google Drive 備份資料夾</a>`
              : "";
            banners.push(`<div style="padding:8px 10px;border-radius:8px;border:1px solid rgba(16,185,129,0.45);background:rgba(16,185,129,0.1);margin-bottom:6px;">✅ <strong>☁️ Google Drive 輕量核心備份正常</strong>（最新：<code>${_esc(c.last_backup_filename || "")}</code>・${_esc(c.last_backup_at || "")}）${openBtn}</div>`);
          }
          if (c.local_full_backup_dir) {
            if (c.last_local_full_error) {
              banners.push(`<div style="padding:8px 10px;border-radius:8px;border:1px solid rgba(239,68,68,0.45);background:rgba(239,68,68,0.1);">❌ <strong>📂 本地完整備份路徑異常：</strong>${_esc(c.last_local_full_error)}</div>`);
            } else if (c.last_local_full_filename) {
              banners.push(`<div style="padding:8px 10px;border-radius:8px;border:1px solid rgba(16,185,129,0.45);background:rgba(16,185,129,0.1);">✅ <strong>📂 本地完整備份路徑已同步</strong>（最新：<code>${_esc(c.last_local_full_filename)}</code>・${_esc(c.last_local_full_at || "")} → <code>${_esc(c.local_full_backup_dir)}</code>）</div>`);
            }
          }
          drvBox.innerHTML = banners.join("");
        }

        _renderBackupFileRows(
          document.getElementById("sp-local-full-list"),
          bakRes.local_full_backups || [],
          "📂 本地完整備份路徑清單（含 DB＋系統設定＋全部 4 區圖片實體）",
          "local_full"
        );

        const listEl = document.getElementById("sp-backups-list");
        const list = bakRes.local_backups || [];
        if (!list.length) {
          listEl.textContent = "本機 data/backups/ 尚無備份檔（點擊上方「立即執行雙軌備份」或「打包並下載備份檔」即可建立）。";
        } else {
          _renderBackupFileRows(listEl, list, "📦 本機 data/backups/ 備份清單", "");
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
      const color = q.critical ? "var(--danger)" : (q.warning ? "var(--warn)" : "var(--success)");
      qBox.innerHTML = `
        <strong>📊 Google 試算表 500 萬格配額監控：</strong>
        已使用 <strong style="color:${color};">${Number(q.used_cells || 0).toLocaleString()} / ${Number(q.max_cells || 5000000).toLocaleString()} 格（${pct}%）</strong>
        ｜ 共 ${q.sheet_count || 0} 張分頁
        ${q.critical ? " ⚠️ 警告：已達 85% 警戒線，建議清理冗餘空列！" : (q.warning ? " 提醒：已超過 70% 使用率。" : " ✅ 空間充裕")}
      `;
    } catch (err) {
      qBox.innerHTML = `<span style="color:var(--danger);">❌ 查詢配額失敗：${_esc(err.message)}</span>`;
    }
  }

  async function saveBackupConfig() {
    try {
      const payload = {
        enabled: document.getElementById("sp-bak-enabled").checked,
        local_keep_count: parseInt(document.getElementById("sp-bak-local-keep").value || "7", 10),
        drive_keep_count: parseInt(document.getElementById("sp-bak-drive-keep").value || "30", 10),
        include_full_config: document.getElementById("sp-bak-full-cfg").checked,
        encrypt_enabled: document.getElementById("sp-bak-encrypt").checked,
        local_full_backup_dir: document.getElementById("sp-full-dir").value.trim(),
        local_full_keep_count: parseInt(document.getElementById("sp-full-keep").value || "3", 10),
        local_full_include_full_config: document.getElementById("sp-full-include-cfg").checked,
        local_full_encrypt: document.getElementById("sp-full-encrypt").checked,
      };
      const pwd = document.getElementById("sp-bak-password").value;
      if (pwd) payload.password = pwd;
      await _req("/api/backup/config", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      document.getElementById("sp-bak-password").value = "";
      _toast("✅ 已儲存雙軌自動備份（雲端輕量核心＋本地完整備份路徑）設定！");
      refreshAll();
    } catch (err) {
      _toast("儲存失敗：" + err.message, true);
    }
  }

  async function runBackupNow() {
    const btn = document.getElementById("btn-sp-backup-now");
    if (btn) {
      btn.disabled = true;
      btn.textContent = "⏳ 雙軌備份打包中...";
    }
    try {
      const res = await _req("/api/sync/backup_db_now", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ upload_to_drive: true }),
      });
      const drv = res.drive || {};
      const lf = res.local_full || {};
      const fullTag = lf.enabled
        ? (lf.ok ? ` ＋ 本地完整含圖包 ${lf.filename} 已完成` : `（⚠️ 本地完整路徑失敗：${lf.error}）`)
        : "";
      const msg = drv.uploaded
        ? `✅ 雲端輕量快照 ${res.filename} 已上傳 Drive${fullTag}！`
        : `✅ 本機輕量快照 ${res.filename} 已完成${fullTag}（Drive：${drv.error || "略過"}）`;
      _toast(msg);
      refreshAll();
    } catch (err) {
      _toast("備份失敗：" + err.message, true);
    } finally {
      if (btn) {
        btn.disabled = false;
        btn.textContent = "💾 立即執行雙軌備份";
      }
    }
  }

  window.BTSyncPanel = { mountPanel, refreshAll, checkSheetQuota, runBackupNow, exportCustomBackup, restoreLocalBackupFile };

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", refreshAll);
  } else {
    refreshAll();
  }
})();
