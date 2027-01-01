/**
 * BookTracker 🧭 系列關係中心 & 資料健康檢查（web/js/series_hub.js，Stage 1 v4.15.0）
 * 掛載於「追蹤系列」分頁（#tab-tracked），提供：
 *  1. 🔗 實體＋BOOK☆WALKER 雙版本一鍵合併（升級為 實體+電子 ＋ 寫入永久防重墓碑）
 *  2. 🧭 作品群組（AB 作品群組 ＋ 外傳類型，不干擾本篇斷集警報）
 *  3. 🧩 疑似同名系列與決策紀錄（合併／設為同作品群組／標記不同系列／撤銷決策）
 *  4. 🩺 資料健康檢查（健康分數、重複載體、缺系統ID、未歸群組外傳與 config.legacy.json 安全清理）
 */
(function () {
  if (window.__btSeriesHubInit) return;
  window.__btSeriesHubInit = true;

  const REL_LABELS = {
    main: "本篇",
    spinoff: "外傳",
    prequel: "前傳",
    short: "短篇集",
    artbook: "畫集・設定集",
    manga_adapt: "衍生漫畫",
    other: "其他衍生",
  };

  let _activeSubTab = "dual";
  let _lastHubData = null;
  let _lastHealthData = null;
  let _similarLimit = 30;
  let _decisionsLimit = 20;

  function _captureShAnchor(rowKey) {
    return typeof window.captureScrollAnchor === "function"
      ? window.captureScrollAnchor(rowKey || "")
      : { scrollY: window.scrollY, rowKey: String(rowKey || "") };
  }

  function _restoreShAnchor(anchor) {
    if (!anchor) return;
    if (typeof window.restoreScrollAnchor === "function") {
      window.restoreScrollAnchor(anchor);
    } else {
      requestAnimationFrame(() => window.scrollTo({ top: anchor.scrollY || 0, behavior: "instant" }));
    }
  }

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

  function mountSeriesHub() {
    const tabTracked = document.getElementById("tab-tracked");
    if (!tabTracked || document.getElementById("bt-v415-series-hub-card")) return;

    const card = document.createElement("div");
    card.id = "bt-v415-series-hub-card";
    card.className = "card";
    card.style.marginTop = "14px";
    card.innerHTML = `
      <div style="display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:8px;margin-bottom:10px;">
        <div>
          <h2 style="margin:0 0 4px 0;font-size:1.08rem;">🧭 系列關係中心 & 資料健康檢查（v4.15.0）</h2>
          <p style="margin:0;font-size:0.83rem;color:var(--muted);">
            統一管理實體＋BOOK☆WALKER 雙版本合併（含防重墓碑）、作品群組與外傳關係（AB 欄）、疑似同名決策紀錄與全庫健康檢查。
          </p>
        </div>
        <button type="button" id="btn-sh-refresh" class="btn btn-sm btn-primary">🔄 重新掃描全書庫</button>
      </div>

      <div id="sh-subtabs" class="status-bar" style="margin-top:0;margin-bottom:12px;gap:6px;flex-wrap:wrap;">
        <button type="button" class="status-pill active-all" data-sh-tab="dual">🔗 雙版本合併 (0)</button>
        <button type="button" class="status-pill" data-sh-tab="groups">🧭 作品群組與外傳 (0)</button>
        <button type="button" class="status-pill" data-sh-tab="similar">🧩 疑似同名與決策 (0)</button>
        <button type="button" class="status-pill" data-sh-tab="health">🩺 資料健康檢查</button>
      </div>

      <div id="sh-panel-body" style="font-size:0.86rem;">載入中...</div>
    `;
    tabTracked.appendChild(card);

    document.getElementById("btn-sh-refresh").addEventListener("click", loadSeriesHub);
    card.querySelectorAll("[data-sh-tab]").forEach((btn) => {
      btn.addEventListener("click", () => {
        _activeSubTab = btn.dataset.shTab || "dual";
        card.querySelectorAll("[data-sh-tab]").forEach((b) => b.classList.remove("active-all"));
        btn.classList.add("active-all");
        renderActivePanel();
      });
    });
  }

  async function loadSeriesHub(anchor) {
    mountSeriesHub();
    try {
      const [hub, health] = await Promise.all([
        _req("/api/series/hub"),
        _req("/api/series/health"),
      ]);
      _lastHubData = hub;
      _lastHealthData = health;
      const card = document.getElementById("bt-v415-series-hub-card");
      if (card) {
        const setTxt = (tab, txt) => {
          const b = card.querySelector(`[data-sh-tab="${tab}"]`);
          if (b) b.textContent = txt;
        };
        setTxt("dual", `🔗 雙版本合併 (${hub.dual_count || 0})`);
        setTxt("groups", `🧭 作品群組與外傳 (${hub.group_count || 0})`);
        setTxt("similar", `🧩 疑似同名與決策 (${hub.similar_count || 0})`);
        setTxt("health", `🩺 資料健康檢查 (${health.score ?? 100} 分)`);
      }
      renderActivePanel();
      if (anchor) _restoreShAnchor(anchor);
    } catch (err) {
      const body = document.getElementById("sh-panel-body");
      if (body) body.innerHTML = `<div style="color:#ef4444;">❌ 載入系列關係中心失敗：${_esc(err.message)}</div>`;
    }
  }

  function renderActivePanel() {
    const body = document.getElementById("sh-panel-body");
    if (!body) return;
    if (_activeSubTab === "dual") renderDualPanel(body);
    else if (_activeSubTab === "groups") renderGroupsPanel(body);
    else if (_activeSubTab === "similar") renderSimilarPanel(body);
    else renderHealthPanel(body);
  }

  function renderDualPanel(body) {
    const hub = _lastHubData || {};
    const list = hub.dual_candidates || [];
    const stats = hub.source_links_stats || {};
    const head = `<div style="margin-bottom:10px;color:var(--muted);">已建立來源指紋 <strong>${stats.total_links || 0}</strong> 筆（含防重墓碑 <strong>${stats.tombstone_count || 0}</strong> 筆：合併刪除之 BOOK☆WALKER／電子書日後再匯入書櫃時將自動略過，不再重複收錄）。</div>`;
    if (!list.length) {
      body.innerHTML = head + `<div style="padding:16px;text-align:center;color:var(--muted);border:1px dashed var(--border);border-radius:10px;">✅ 目前沒有偵測到重複拆分之「實體書 ＋ 電子書」同書配對！</div>`;
      return;
    }
    body.innerHTML = head + list.map((c, idx) => `
      <div style="display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:10px;padding:10px 12px;border:1px solid var(--border);border-radius:10px;background:var(--panel-2);margin-bottom:8px;">
        <div style="flex:1;min-width:260px;line-height:1.55;">
          <div><strong>📦 保留主書：</strong>${_esc(c.keep.title)} <span class="badge">${_esc(c.keep.media_type)}</span> <span class="badge">${_esc(c.keep.store || c.keep.publisher || "實體")}</span></div>
          <div style="color:var(--muted);font-size:0.82rem;"><strong>📱 吸收來源：</strong>${_esc(c.absorb.title)}（${_esc(c.absorb.media_type)}・${_esc(c.absorb.store || "電子書")}）→ 寫入永久防重墓碑</div>
        </div>
        <button type="button" class="btn btn-sm btn-success" data-merge-dual-idx="${idx}">🔗 合併為「實體+電子」</button>
      </div>
    `).join("");

    body.querySelectorAll("[data-merge-dual-idx]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const c = list[Number(btn.dataset.mergeDualIdx)];
        if (!c) return;
        const anchor = _captureShAnchor("");
        btn.disabled = true;
        try {
          await _req("/api/series/merge_dual", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              keep_record_id: c.keep.record_id,
              absorb_record_id: c.absorb.record_id,
              keep_sheet_type: c.keep_sheet_type,
              absorb_sheet_type: c.absorb_sheet_type,
            }),
          });
          _toast(`✅ 已合併「${c.keep.title}」為實體+電子並寫入防重墓碑！`);
          loadSeriesHub(anchor);
        } catch (err) {
          _toast("合併失敗：" + err.message, true);
          btn.disabled = false;
        }
      });
    });
  }

  function renderGroupsPanel(body) {
    const hub = _lastHubData || {};
    const groups = hub.groups || [];
    const allSeries = hub.all_series || [];
    const datalistOpts = allSeries.map((s) => `<option value="${_esc(s.series_name)}"></option>`).join("");

    const formHtml = `
      <div style="padding:10px 12px;border:1px solid var(--border);border-radius:10px;background:var(--panel-2);margin-bottom:12px;">
        <div style="font-weight:700;margin-bottom:8px;">➕ 建立／更新作品群組（保留各自書名，透過 AB 作品群組串聯本篇與外傳）</div>
        <div class="toolbar" style="flex-wrap:wrap;gap:8px;margin-bottom:6px;">
          <input type="text" id="sh-grp-name" placeholder="作品群組名稱（例：星光物語系列）" style="min-width:200px;" />
          <input type="text" id="sh-grp-main" list="sh-series-datalist" placeholder="本篇系列名" style="min-width:190px;" />
          <input type="text" id="sh-grp-sub" list="sh-series-datalist" placeholder="外傳／短篇集／畫集系列名（可填多個，用逗號分隔）" style="min-width:260px;flex:1;" />
          <select id="sh-grp-sub-rel">
            <option value="spinoff">外傳 (spinoff)</option>
            <option value="short">短篇集 (short)</option>
            <option value="prequel">前傳 (prequel)</option>
            <option value="artbook">畫集・設定集 (artbook)</option>
            <option value="manga_adapt">衍生漫畫 (manga_adapt)</option>
          </select>
          <button type="button" id="btn-sh-save-group" class="btn btn-sm btn-primary">💾 建立／儲存群組</button>
        </div>
        <datalist id="sh-series-datalist">${datalistOpts}</datalist>
      </div>
    `;

    const listHtml = !groups.length
      ? `<div style="padding:16px;text-align:center;color:var(--muted);border:1px dashed var(--border);border-radius:10px;">尚未建立任何作品群組（外傳系列編入群組後，將自動排除本篇斷集誤報）。</div>`
      : groups.map((g) => {
          const memHtml = (g.members || []).map((m) =>
            `<span class="badge" style="margin:2px 6px 2px 0;">${_esc(REL_LABELS[m.relation_type] || m.relation_type)}：${_esc(m.series_name)}</span>`
          ).join("");
          return `
            <div style="display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:8px;padding:10px 12px;border:1px solid var(--border);border-radius:10px;background:var(--panel-2);margin-bottom:8px;">
              <div>
                <div style="font-weight:700;margin-bottom:4px;">🧭 ${_esc(g.group_name)}</div>
                <div>${memHtml || "<span style='color:var(--muted);'>（無成員）</span>"}</div>
              </div>
              <button type="button" class="btn btn-sm btn-danger" data-del-gid="${_esc(g.group_id)}">🗑️ 解散群組</button>
            </div>
          `;
        }).join("");

    body.innerHTML = formHtml + listHtml;

    document.getElementById("btn-sh-save-group").addEventListener("click", async () => {
      const gname = document.getElementById("sh-grp-name").value.trim();
      const mainS = document.getElementById("sh-grp-main").value.trim();
      const subRaw = document.getElementById("sh-grp-sub").value.trim();
      const subRel = document.getElementById("sh-grp-sub-rel").value || "spinoff";
      if (!gname) return _toast("請輸入作品群組名稱", true);
      const members = [];
      if (mainS) members.push({ series_name: mainS, relation_type: "main", sort_order: 0 });
      subRaw.split(/[,，、]+/).map((x) => x.trim()).filter(Boolean).forEach((sn, i) => {
        members.push({ series_name: sn, relation_type: subRel, sort_order: i + 1 });
      });
      try {
        const anchor = _captureShAnchor("");
        const res = await _req("/api/series/group", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ group_name: gname, members }),
        });
        _toast(`✅ 已儲存作品群組「${gname}」（同步標記 ${res.updated_books || 0} 本書）！`);
        loadSeriesHub(anchor);
      } catch (err) {
        _toast("建立群組失敗：" + err.message, true);
      }
    });

    body.querySelectorAll("[data-del-gid]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const gid = btn.dataset.delGid;
        if (!confirm("確定解散此作品群組？（僅清空 AB 作品群組標記，絕不刪除書籍）")) return;
        const anchor = _captureShAnchor("");
        try {
          await _req(`/api/series/group/${encodeURIComponent(gid)}`, { method: "DELETE" });
          _toast("已解散作品群組");
          loadSeriesHub(anchor);
        } catch (err) {
          _toast("解散失敗：" + err.message, true);
        }
      });
    });
  }

  function renderSimilarPanel(body) {
    const hub = _lastHubData || {};
    const pairs = hub.similar_pairs || [];
    const decisions = hub.decisions || [];
    const visPairs = pairs.slice(0, _similarLimit);
    const visDecs = decisions.slice(0, _decisionsLimit);

    const pairsHtml = !pairs.length
      ? `<div style="padding:14px;text-align:center;color:var(--muted);border:1px dashed var(--border);border-radius:10px;margin-bottom:12px;">✅ 目前無待確認的疑似同名或外傳配對！</div>`
      : visPairs.map((p, idx) => `
          <div data-row-anchor="sh_pair:${_esc(p.series_a)}|${_esc(p.series_b)}" style="display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:8px;padding:10px 12px;border:1px solid var(--border);border-radius:10px;background:var(--panel-2);margin-bottom:8px;">
            <div style="flex:1;min-width:240px;">
              <strong>${_esc(p.series_a)}</strong> (${p.count_a} 本・${_esc(p.relation_label_a)})
              <span style="margin:0 6px;color:var(--muted);">↔</span>
              <strong>${_esc(p.series_b)}</strong> (${p.count_b} 本・${_esc(p.relation_label_b)})
              <span class="badge" style="margin-left:6px;">${p.recommended_action === "series_franchise" ? "建議設為同作品群組" : "建議統一書名（書名一致化）"}</span>
            </div>
            <div style="display:flex;gap:6px;flex-wrap:wrap;">
              <button type="button" class="btn btn-sm btn-primary" data-dec-idx="${idx}" data-dec-type="series_franchise">🧭 設為同作品群組</button>
              <button type="button" class="btn btn-sm btn-success" data-norm-idx="${idx}" title="開啟書名一致化整理精靈，直接統一這兩個系列的真實書名（不再建立別名遮罩）">🧹 統一書名</button>
              <button type="button" class="btn btn-sm" data-dec-idx="${idx}" data-dec-type="series_distinct">🚫 不同系列（永不提醒）</button>
            </div>
          </div>
        `).join("") + (pairs.length > visPairs.length
          ? `<div style="text-align:center;margin:8px 0 12px;"><button type="button" id="btn-sh-sim-more" class="btn btn-sm">➕ 往下滾動自動展開配對（尚餘 ${pairs.length - visPairs.length} 組）</button></div>`
          : "");

    const decHtml = `
      <div style="margin-top:12px;">
        <div style="font-weight:700;margin-bottom:6px;">📋 近期決策紀錄（共 ${hub.decisions_count || 0} 筆｜已鎖定一致化書籍 ${hub.normalized_book_count || 0} 本）</div>
        ${!decisions.length
          ? `<div style="color:var(--muted);font-size:0.82rem;">尚無決策紀錄。</div>`
          : visDecs.map((d) => `
              <div data-row-anchor="sh_dec:${_esc(d.decision_key)}" style="display:flex;align-items:center;justify-content:space-between;gap:8px;padding:6px 10px;border-bottom:1px solid var(--border);font-size:0.82rem;">
                <span><code>${_esc(d.decision_type)}</code> ${_esc(d.decision_key)} <span style="color:var(--muted);">(${_esc(d.decided_at)})</span></span>
                <button type="button" class="btn btn-sm" data-revoke-dk="${_esc(d.decision_key)}">↩️ 撤銷</button>
              </div>
            `).join("") + (decisions.length > visDecs.length
              ? `<div style="text-align:center;margin-top:8px;"><button type="button" id="btn-sh-dec-more" class="btn btn-sm">➕ 往下滾動自動展開決策紀錄（尚餘 ${decisions.length - visDecs.length} 筆）</button></div>`
              : "")}
      </div>
    `;

    body.innerHTML = pairsHtml + decHtml;

    const simMore = document.getElementById("btn-sh-sim-more");
    if (simMore) {
      const loadMoreSim = () => { _similarLimit += 30; renderSimilarPanel(body); };
      simMore.onclick = loadMoreSim;
      if (typeof window.setupAutoLoadObserver === "function") window.setupAutoLoadObserver("series_hub_similar", simMore, loadMoreSim);
    } else if (typeof window.setupAutoLoadObserver === "function") {
      window.setupAutoLoadObserver("series_hub_similar", null, () => {});
    }

    const decMore = document.getElementById("btn-sh-dec-more");
    if (decMore) {
      const loadMoreDec = () => { _decisionsLimit += 30; renderSimilarPanel(body); };
      decMore.onclick = loadMoreDec;
      if (typeof window.setupAutoLoadObserver === "function") window.setupAutoLoadObserver("series_hub_decisions", decMore, loadMoreDec);
    } else if (typeof window.setupAutoLoadObserver === "function") {
      window.setupAutoLoadObserver("series_hub_decisions", null, () => {});
    }

    body.querySelectorAll("[data-norm-idx]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const p = pairs[Number(btn.dataset.normIdx)];
        if (!p) return;
        const sa = String(p.series_a || "").trim();
        const sb = String(p.series_b || "").trim();
        // v5.0.11：使用 OR 語法（系列A | 系列B）同時精準帶出兩邊系列的全部書籍，零遺漏
        const seed = (sa && sb && sa !== sb) ? `${sa} | ${sb}` : (sa || sb);
        if (typeof window.openNormalizeBooksWizard === "function") {
          window.openNormalizeBooksWizard(seed);
        }
      });
    });

    body.querySelectorAll("[data-dec-idx]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const p = pairs[Number(btn.dataset.decIdx)];
        const dtype = btn.dataset.decType;
        if (!p) return;
        const anchor = _captureShAnchor("");
        btn.disabled = true;
        try {
          await _req("/api/series/decide", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              decision_type: dtype,
              series_a: p.series_a,
              series_b: p.series_b,
              relation_a: p.relation_a,
              relation_b: p.relation_b,
            }),
          });
          _toast("✅ 已記錄系列決策！");
          loadSeriesHub(anchor);
        } catch (err) {
          _toast("寫入決策失敗：" + err.message, true);
          btn.disabled = false;
        }
      });
    });

    body.querySelectorAll("[data-revoke-dk]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const anchor = _captureShAnchor("");
        try {
          await _req("/api/series/decide/revoke", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ decision_key: btn.dataset.revokeDk }),
          });
          _toast("↩️ 已撤銷決策紀錄");
          loadSeriesHub(anchor);
        } catch (err) {
          _toast("撤銷失敗：" + err.message, true);
        }
      });
    });
  }

  function renderHealthPanel(body) {
    const h = _lastHealthData || {};
    const iss = h.issues || {};
    const score = Number(h.score ?? 100);
    const color = score >= 85 ? "#10b981" : (score >= 60 ? "#f59e0b" : "#ef4444");
    const legacyCard = iss.legacy_config_exists
      ? `<div style="margin-top:10px;padding:10px 12px;border:1px solid var(--border);border-radius:10px;background:var(--panel-2);display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:8px;">
          <span>📦 偵測到過渡期舊備份 <code>config.legacy.json</code>（${((iss.legacy_config_size_bytes || 0) / 1024).toFixed(1)} KB）。若確認系統運作穩定，可歸檔至 <code>data/backups/</code> 後安全移除。</span>
          <button type="button" id="btn-sh-clean-legacy" class="btn btn-sm">🧹 安全歸檔並清理</button>
        </div>`
      : "";

    body.innerHTML = `
      <div style="padding:12px 14px;border:1px solid var(--border);border-radius:10px;background:var(--panel-2);margin-bottom:10px;">
        <div style="font-size:1rem;font-weight:700;margin-bottom:6px;">🩺 書庫資料健康分數：<span style="color:${color};">${score} / 100</span>（共掃描 ${h.total_books || 0} 本藏書）</div>
        <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:8px;font-size:0.84rem;">
          <div>🔗 未合併實體＋電子重複：<strong>${iss.dual_duplicates_count || 0}</strong> 組</div>
          <div>🆔 缺少不可變系統ID：<strong>${iss.missing_record_id_count || 0}</strong> 本</div>
          <div>🧭 尚未歸入作品群組的外傳：<strong>${iss.unassigned_spinoffs_count || 0}</strong> 個系列</div>
          <div>🪦 永久防重墓碑數：<strong>${iss.tombstone_links_count || 0}</strong> 筆（孤兒 ${iss.orphan_source_links_count || 0}）</div>
        </div>
      </div>
      ${legacyCard}
    `;

    const cleanBtn = document.getElementById("btn-sh-clean-legacy");
    if (cleanBtn) {
      cleanBtn.addEventListener("click", async () => {
        if (!confirm("確定將過渡期 config.legacy.json 歸檔備份至 data/backups/ 並移除原檔嗎？")) return;
        try {
          await _req("/api/series/health/cleanup_legacy_config", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ confirm: true }),
          });
          _toast("✅ 已安全歸檔並清理 config.legacy.json！");
          loadSeriesHub();
        } catch (err) {
          _toast("清理失敗：" + err.message, true);
        }
      });
    }
  }

  window.BTSeriesHub = { mountSeriesHub, loadSeriesHub };

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", loadSeriesHub);
  } else {
    loadSeriesHub();
  }
})();
