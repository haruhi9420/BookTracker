/**
 * BookTracker v5.0.0 — 👤 創作人共通樞紐 ＋ ✍️ 簽名收藏館前端模組（web/js/collection_hub.js）
 * --------------------------------------------------------------------------------------
 * - 零編譯原生 ES6，100% 遵循 CSS 變數設計，確保 4 套主題於深色／淺色模式下皆具備高對比可讀性。
 * - 內建全域「🛡️ 公開展示模式」開關：開啟後所有請求自動附帶 ?public_mode=1，
 *   嚴格隱藏不可公開（private）簽名、私密計數、私密實拍圖與上款文字。
 * - 提供創作人主檔 CRUD、書庫建議初稿（只建議不自動合併）、合併人物、拆分同名、
 *   一站式三區作品展示牆（商業書＋同人社團作品＋簽名收藏）、簽名收藏 CRUD、
 *   多人聯簽、實拍圖分區上傳、一鍵轉換既有簽名書、以及雲端試算表分流同步。
 */
(function () {
  "use strict";

  const BUILTIN_ROLES = [
    "作者", "漫畫家", "繪師", "聲優", "作畫監督",
    "作曲者", "歌手", "偶像明星", "Vtuber", "Youtuber"
  ];
  const BUILTIN_ITEM_TYPES = [
    "書籍", "色紙", "海報", "拍立得", "簽名照", "CD・唱片", "周邊", "其他"
  ];
  const BUILTIN_SIGN_STYLES = [
    "親筆簽名", "親筆簽繪", "印刷簽", "複製簽", "其他"
  ];
  const ACQUIRE_METHODS = [
    "簽名會", "抽選", "通販", "展場", "二手購入", "贈品", "其他"
  ];

  const colState = {
    initialized: false,
    publicMode: false,
    subTab: "persons", // "persons" | "signatures"
    persons: [],
    signatures: [],
    publicCount: 0,
    privateCount: 0,
    personQuery: "",
    personRole: "",
    sigVisibility: "",
    sigRole: "",
    sigItemType: "",
    sigQuery: "",
    drafts: [],
    editingMediaKeys: [],
    editingMediaZone: "collection_public",
  };

  function esc(str) {
    return String(str == null ? "" : str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function toast(msg, isErr) {
    if (typeof window.showToast === "function") {
      window.showToast(msg, !!isErr);
    } else {
      console.log(isErr ? "[ERR]" : "[OK]", msg);
    }
  }

  async function reqJson(url, opts) {
    const res = await fetch(url, opts || {});
    const data = await res.json().catch(() => ({ ok: false, error: "伺服器回應非 JSON" }));
    if (!res.ok || data.ok === false) {
      throw new Error(data.error || ("HTTP " + res.status));
    }
    return data;
  }

  function pmParam(hasQuery) {
    if (!colState.publicMode) return "";
    return (hasQuery ? "&" : "?") + "public_mode=1";
  }

  function mediaUrl(visibility, mediaKey) {
    const zone = visibility === "private" ? "collection_private" : "collection_public";
    return `/api/media/${zone}/${encodeURIComponent(mediaKey)}` + pmParam(false);
  }

  function injectStyles() {
    if (document.getElementById("bt-collection-styles")) return;
    const st = document.createElement("style");
    st.id = "bt-collection-styles";
    st.textContent = `
      .btc-shell { display: flex; flex-direction: column; gap: 14px; }
      .btc-topbar {
        display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between;
        gap: 12px; padding: 14px 18px; border-radius: var(--radius, 14px);
        background: var(--panel); border: 1px solid var(--border); box-shadow: var(--shadow-card);
      }
      .btc-subtabs { display: flex; gap: 8px; flex-wrap: wrap; }
      .btc-subtab-btn {
        padding: 8px 15px; border-radius: 10px; border: 1px solid var(--border-strong);
        background: var(--surface-inset); color: var(--text-2); font-weight: 700;
        font-size: 0.88rem; cursor: pointer; transition: all 0.14s ease;
      }
      .btc-subtab-btn:hover { border-color: var(--primary); color: var(--text); }
      .btc-subtab-btn.active {
        background: var(--primary); color: #fff; border-color: var(--primary);
      }
      .btc-public-toggle {
        display: inline-flex; align-items: center; gap: 8px; padding: 7px 14px;
        border-radius: 999px; border: 2px solid var(--border-strong);
        background: var(--surface-inset); color: var(--text); font-weight: 700;
        font-size: 0.85rem; cursor: pointer; user-select: none;
      }
      .btc-public-toggle.on {
        border-color: #16a34a; background: rgba(22, 163, 74, 0.16); color: var(--text);
      }
      .btc-public-banner {
        padding: 10px 14px; border-radius: 10px; border: 1px solid #16a34a;
        background: rgba(22, 163, 74, 0.13); color: var(--text); font-size: 0.85rem;
        font-weight: 600; display: flex; align-items: center; justify-content: space-between; gap: 10px;
      }
      .btc-grid {
        display: grid; grid-template-columns: repeat(auto-fill, minmax(300px, 1fr)); gap: 14px;
      }
      .btc-card {
        background: var(--panel); border: 1px solid var(--border); border-radius: 12px;
        padding: 14px 16px; display: flex; flex-direction: column; gap: 8px;
        box-shadow: var(--shadow-card);
      }
      .btc-card-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 8px; }
      .btc-title { font-size: 1.02rem; font-weight: 800; color: var(--text); word-break: break-word; }
      .btc-meta { font-size: 0.82rem; color: var(--muted); line-height: 1.45; }
      .btc-chips { display: flex; flex-wrap: wrap; gap: 5px; }
      .btc-chip {
        display: inline-flex; align-items: center; gap: 4px; padding: 2px 9px;
        border-radius: 999px; font-size: 0.76rem; font-weight: 700;
        background: var(--surface-inset); color: var(--text-2); border: 1px solid var(--border-strong);
      }
      .btc-chip-pub {
        background: rgba(22, 163, 74, 0.16); color: var(--text); border-color: rgba(22, 163, 74, 0.55);
      }
      .btc-chip-priv {
        background: rgba(217, 119, 6, 0.18); color: var(--text); border-color: rgba(217, 119, 6, 0.6);
      }
      .btc-chip-role {
        background: rgba(59, 130, 246, 0.16); color: var(--text); border-color: rgba(59, 130, 246, 0.45);
      }
      .btc-thumb-row { display: flex; gap: 8px; flex-wrap: wrap; margin-top: 4px; }
      .btc-thumb {
        width: 72px; height: 72px; object-fit: cover; border-radius: 8px;
        border: 1px solid var(--border-strong); cursor: zoom-in; background: var(--surface-inset);
      }
      .btc-actions { display: flex; flex-wrap: wrap; gap: 6px; margin-top: auto; padding-top: 6px; border-top: 1px solid var(--border); }
      .btc-modal-backdrop {
        position: fixed; inset: 0; z-index: 950; background: rgba(0, 0, 0, 0.62);
        display: flex; align-items: center; justify-content: center; padding: 18px;
      }
      .btc-modal {
        width: min(760px, 96vw); max-height: 88vh; overflow-y: auto;
        background: var(--panel-solid, var(--panel)); color: var(--text);
        border: 1px solid var(--border-strong); border-radius: 14px; padding: 18px 20px;
        box-shadow: 0 20px 50px rgba(0, 0, 0, 0.45);
      }
      .btc-modal-wide { width: min(980px, 96vw); }
      .btc-form-grid {
        display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 10px;
      }
      .btc-field { display: flex; flex-direction: column; gap: 4px; }
      .btc-field label { font-size: 0.8rem; font-weight: 700; color: var(--text-2); }
      .btc-wall-sec {
        margin-top: 12px; padding: 12px; border-radius: 10px;
        background: var(--surface-inset); border: 1px solid var(--border);
      }
      .btc-wall-sec h4 { margin: 0 0 8px 0; font-size: 0.94rem; color: var(--text); }
      .btc-signer-row { display: flex; gap: 8px; align-items: center; margin-bottom: 6px; flex-wrap: wrap; }
      .btc-empty {
        text-align: center; padding: 32px 16px; color: var(--muted); font-size: 0.9rem;
        border: 1px dashed var(--border-strong); border-radius: 12px; background: var(--surface-inset);
      }
    `;
    document.head.appendChild(st);
  }

  function ensureShell() {
    const root = document.getElementById("bt-collection-root");
    if (!root) return null;
    injectStyles();
    if (!colState.initialized) {
      colState.initialized = true;
      root.innerHTML = `
        <div class="btc-shell">
          <div class="btc-topbar">
            <div class="btc-subtabs">
              <button type="button" class="btc-subtab-btn active" id="btc-tab-persons">👤 創作人共通樞紐</button>
              <button type="button" class="btc-subtab-btn" id="btc-tab-signatures">✍️ 簽名收藏館</button>
            </div>
            <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
              <button type="button" id="btc-btn-public-mode" class="btc-public-toggle" title="開啟後立即隱藏所有不可公開簽名、私密計數與私密實拍圖，安全展示收藏給親友">
                <span id="btc-pm-icon">🔓</span>
                <span id="btc-pm-label">公開展示模式：關閉</span>
              </button>
              <button type="button" id="btc-btn-refresh" class="btn btn-sm">🔄 重新載入</button>
            </div>
          </div>
          <div id="btc-public-banner" class="btc-public-banner" style="display:none;">
            <span>🛡️ <strong>公開展示模式已啟動</strong> — 目前已全面隔離「🔒 不可公開」簽名紀錄、私密筆數與私密實拍圖區，可安心截圖或向朋友展示收藏！</span>
            <button type="button" class="btn btn-sm" id="btc-btn-exit-pm">退出公開模式</button>
          </div>
          <div id="btc-body"></div>
        </div>
        <div id="btc-modal-host"></div>
      `;

      document.getElementById("btc-tab-persons").addEventListener("click", () => switchSubTab("persons"));
      document.getElementById("btc-tab-signatures").addEventListener("click", () => switchSubTab("signatures"));
      document.getElementById("btc-btn-public-mode").addEventListener("click", () => setPublicMode(!colState.publicMode));
      document.getElementById("btc-btn-exit-pm").addEventListener("click", () => setPublicMode(false));
      document.getElementById("btc-btn-refresh").addEventListener("click", () => loadAll());
    }
    updateTopBarUI();
    return root;
  }

  function updateTopBarUI() {
    const btnPer = document.getElementById("btc-tab-persons");
    const btnSig = document.getElementById("btc-tab-signatures");
    if (btnPer) btnPer.classList.toggle("active", colState.subTab === "persons");
    if (btnSig) btnSig.classList.toggle("active", colState.subTab === "signatures");

    const pmBtn = document.getElementById("btc-btn-public-mode");
    const pmIcon = document.getElementById("btc-pm-icon");
    const pmLabel = document.getElementById("btc-pm-label");
    const banner = document.getElementById("btc-public-banner");
    if (pmBtn) pmBtn.classList.toggle("on", colState.publicMode);
    if (pmIcon) pmIcon.textContent = colState.publicMode ? "🛡️" : "🔓";
    if (pmLabel) pmLabel.textContent = colState.publicMode ? "公開展示模式：開啟中" : "公開展示模式：關閉";
    if (banner) banner.style.display = colState.publicMode ? "flex" : "none";
  }

  function switchSubTab(sub) {
    colState.subTab = sub === "signatures" ? "signatures" : "persons";
    updateTopBarUI();
    renderCurrentBody();
  }

  function setPublicMode(on) {
    colState.publicMode = !!on;
    if (colState.publicMode && colState.sigVisibility === "private") {
      colState.sigVisibility = "";
    }
    updateTopBarUI();
    loadAll();
    toast(colState.publicMode ? "🛡️ 已開啟公開展示模式（私密簽名與圖庫已全面隔離）" : "🔓 已關閉公開展示模式");
  }

  async function loadPersons() {
    const qs = new URLSearchParams();
    if (colState.personQuery) qs.set("q", colState.personQuery);
    if (colState.personRole) qs.set("role", colState.personRole);
    if (colState.publicMode) qs.set("public_mode", "1");
    const qstr = qs.toString();
    const data = await reqJson("/api/persons" + (qstr ? "?" + qstr : ""));
    colState.persons = data.persons || [];
  }

  async function loadSignatures() {
    const qs = new URLSearchParams();
    if (colState.publicMode) {
      qs.set("public_mode", "1");
    } else if (colState.sigVisibility) {
      qs.set("visibility", colState.sigVisibility);
    }
    if (colState.sigRole) qs.set("role", colState.sigRole);
    if (colState.sigItemType) qs.set("item_type", colState.sigItemType);
    if (colState.sigQuery) qs.set("q", colState.sigQuery);
    const qstr = qs.toString();
    const data = await reqJson("/api/signatures" + (qstr ? "?" + qstr : ""));
    colState.signatures = data.signatures || [];
    colState.publicCount = data.public_count || 0;
    colState.privateCount = data.private_count || 0;
  }

  async function loadAll() {
    if (!ensureShell()) return;
    try {
      await Promise.all([loadPersons(), loadSignatures()]);
      renderCurrentBody();
    } catch (err) {
      toast("載入創作人與簽名館失敗：" + err.message, true);
    }
  }

  function renderCurrentBody() {
    const body = document.getElementById("btc-body");
    if (!body) return;
    if (colState.subTab === "persons") {
      renderPersonsView(body);
    } else {
      renderSignaturesView(body);
    }
  }

  // ==================== 👤 Sub-Tab 1: 創作人共通樞紐 ====================

  function renderPersonsView(container) {
    const roleOpts = ['<option value="">全部身分（10 大內建＋自訂）</option>']
      .concat(BUILTIN_ROLES.map(r => `<option value="${esc(r)}" ${colState.personRole === r ? "selected" : ""}>${esc(r)}</option>`))
      .join("");

    const cardsHtml = colState.persons.length
      ? colState.persons.map(p => {
          const roles = (p.roles || []).map(r => `<span class="btc-chip btc-chip-role">${esc(r)}</span>`).join("");
          const aliases = (p.alias_names || []).length
            ? `<div class="btc-meta">🏷️ 別名／筆名：${esc((p.alias_names || []).join("、"))}</div>`
            : "";
          const aff = p.affiliation ? `<div class="btc-meta">🏢 所屬／社團：${esc(p.affiliation)}</div>` : "";
          const splitBtn = (p.alias_names || []).length
            ? `<button type="button" class="btn btn-sm" data-act="split" data-id="${esc(p.person_id)}">✂️ 拆分同名</button>`
            : "";
          return `
            <div class="btc-card">
              <div class="btc-card-head">
                <div class="btc-title">👤 ${esc(p.display_name)}</div>
                <span class="btc-chip">✍️ 簽名 ${p.signature_count || 0}</span>
              </div>
              <div class="btc-chips">${roles || '<span class="btc-chip">未指定身分</span>'}</div>
              ${aliases}
              ${aff}
              ${p.note ? `<div class="btc-meta">📝 ${esc(p.note)}</div>` : ""}
              <div class="btc-actions">
                <button type="button" class="btn btn-sm btn-primary" data-act="wall" data-id="${esc(p.person_id)}">🖼️ 一站式作品牆</button>
                <button type="button" class="btn btn-sm" data-act="edit" data-id="${esc(p.person_id)}">✏️ 編輯</button>
                ${splitBtn}
                <button type="button" class="btn btn-sm btn-danger" data-act="del" data-id="${esc(p.person_id)}">🗑️</button>
              </div>
            </div>
          `;
        }).join("")
      : `<div class="btc-empty">尚未建立創作人主檔。可點擊上方「➕ 新增創作人」或「✨ 掃描書庫產生建議初稿」快速建檔！</div>`;

    container.innerHTML = `
      <div class="card">
        <div class="toolbar" style="justify-content:space-between;">
          <div class="toolbar">
            <input type="text" id="btc-per-q" placeholder="搜尋創作人姓名、別名或所屬..." value="${esc(colState.personQuery)}" style="min-width:220px;" />
            <select id="btc-per-role">${roleOpts}</select>
            <button type="button" class="btn btn-sm btn-primary" id="btc-per-search">🔍 搜尋</button>
          </div>
          <div class="toolbar">
            <button type="button" class="btn btn-sm btn-success" id="btc-per-add">➕ 新增創作人</button>
            <button type="button" class="btn btn-sm btn-accent" id="btc-per-drafts">✨ 掃描書庫建議初稿</button>
            <button type="button" class="btn btn-sm" id="btc-per-merge">🔗 合併兩位人物</button>
          </div>
        </div>
        <div class="btc-meta" style="margin-top:8px;">
          共 <strong>${colState.persons.length}</strong> 位創作人。點擊任一張卡片的「🖼️ 一站式作品牆」可跨商業書、同人社團與簽名收藏統一瀏覽。
        </div>
      </div>
      <div class="btc-grid" id="btc-persons-grid">${cardsHtml}</div>
    `;

    document.getElementById("btc-per-search").addEventListener("click", async () => {
      colState.personQuery = document.getElementById("btc-per-q").value.trim();
      colState.personRole = document.getElementById("btc-per-role").value;
      await loadPersons();
      renderCurrentBody();
    });
    document.getElementById("btc-per-q").addEventListener("keydown", (e) => {
      if (e.key === "Enter") document.getElementById("btc-per-search").click();
    });
    document.getElementById("btc-per-role").addEventListener("change", () => {
      document.getElementById("btc-per-search").click();
    });
    document.getElementById("btc-per-add").addEventListener("click", () => openPersonModal(null));
    document.getElementById("btc-per-drafts").addEventListener("click", () => openDraftsModal());
    document.getElementById("btc-per-merge").addEventListener("click", () => openMergeModal());

    const grid = document.getElementById("btc-persons-grid");
    grid.addEventListener("click", async (e) => {
      const btn = e.target.closest("button[data-act]");
      if (!btn) return;
      const act = btn.dataset.act;
      const pid = btn.dataset.id;
      const person = colState.persons.find(x => x.person_id === pid);
      if (act === "wall") {
        await openPersonWall(pid);
      } else if (act === "edit" && person) {
        openPersonModal(person);
      } else if (act === "split" && person) {
        openSplitModal(person);
      } else if (act === "del" && person) {
        if (!confirm(`確定刪除創作人「${person.display_name}」主檔？（不會刪除書籍或簽名紀錄，僅解除主檔）`)) return;
        try {
          await reqJson(`/api/persons/${encodeURIComponent(pid)}`, { method: "DELETE" });
          toast(`已刪除創作人：${person.display_name}`);
          await loadAll();
        } catch (err) {
          toast("刪除失敗：" + err.message, true);
        }
      }
    });
  }

  async function openPersonWall(personId) {
    try {
      const data = await reqJson(`/api/persons/${encodeURIComponent(personId)}` + pmParam(false));
      const p = data.person || {};
      const roles = (p.roles || []).map(r => `<span class="btc-chip btc-chip-role">${esc(r)}</span>`).join("");
      const comHtml = (data.commercial_books || []).length
        ? (data.commercial_books || []).map(b => `
            <div style="padding:6px 0;border-bottom:1px solid var(--border);display:flex;justify-content:space-between;gap:8px;flex-wrap:wrap;">
              <div><strong>${esc(b.title)}</strong> <span class="btc-chip">${esc(b.sheet_label)}</span> <span class="btc-chip">${esc(b.matched_as)}</span>${b.signed_book ? ' <span class="btc-chip btc-chip-pub">✍️ 簽名書</span>' : ""}</div>
              <div class="btc-meta">${esc(b.publisher || "")} ${b.media_type ? "・" + esc(b.media_type) : ""}</div>
            </div>`).join("")
        : '<div class="btc-meta">尚無關聯商業書籍。</div>';

      const cirChips = (data.doujin_circles || []).map(c => `<span class="btc-chip">🎨 ${esc(c.circle_name)}</span>`).join("");
      const djHtml = (data.doujin_books || []).length
        ? (data.doujin_books || []).map(b => `
            <div style="padding:6px 0;border-bottom:1px solid var(--border);display:flex;justify-content:space-between;gap:8px;flex-wrap:wrap;">
              <div><strong>${esc(b.title)}</strong> <span class="btc-chip">${esc(b.circle || "")}</span>${b.signed_book ? ' <span class="btc-chip btc-chip-pub">✍️ 簽名書</span>' : ""}</div>
              <div class="btc-meta">${esc(b.sheet_label)}</div>
            </div>`).join("")
        : '<div class="btc-meta">尚無關聯同人作品。</div>';

      const sigHtml = (data.signatures || []).length
        ? (data.signatures || []).map(s => {
            const visChip = s.visibility === "private"
              ? '<span class="btc-chip btc-chip-priv">🔒 不可公開</span>'
              : '<span class="btc-chip btc-chip-pub">🌐 可公開</span>';
            const imgs = (s.media_keys || []).map(mk =>
              `<img class="btc-thumb" src="${mediaUrl(s.visibility, mk)}" alt="簽名實拍圖" onclick="window.open(this.src,'_blank')" />`
            ).join("");
            return `
              <div style="padding:8px 0;border-bottom:1px solid var(--border);">
                <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                  <strong>✍️ ${esc(s.item_title)}</strong>
                  ${visChip}
                  <span class="btc-chip">${esc(s.item_type)}</span>
                  <span class="btc-chip">${esc(s.sign_style)}</span>
                </div>
                <div class="btc-meta" style="margin-top:4px;">
                  ${s.event_name ? "活動：" + esc(s.event_name) + " ・ " : ""}${s.acquired_at || ""}${s.location ? " ・ 保存：" + esc(s.location) : ""}
                </div>
                ${imgs ? `<div class="btc-thumb-row">${imgs}</div>` : ""}
              </div>`;
          }).join("")
        : '<div class="btc-meta">尚無關聯簽名收藏（或已於公開展示模式中隱藏）。</div>';

      showModal(`
        <div class="btc-modal btc-modal-wide">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:10px;margin-bottom:10px;">
            <div>
              <h3 style="margin:0;">🖼️ 創作人一站式作品展示牆：${esc(p.display_name)}</h3>
              <div class="btc-chips" style="margin-top:6px;">${roles}</div>
            </div>
            <button type="button" class="btn btn-sm" id="btc-m-close">關閉</button>
          </div>
          ${(p.alias_names || []).length ? `<div class="btc-meta">🏷️ 涵蓋別名：${esc((p.alias_names || []).join("、"))}</div>` : ""}
          ${colState.publicMode ? '<div class="btc-public-banner" style="margin-top:8px;">🛡️ 目前為公開展示模式，僅顯示可公開簽名與公開實拍圖。</div>' : ""}
          <div class="btc-wall-sec">
            <h4>📚 ① 商業著作／插畫（${data.commercial_count || 0} 本）</h4>
            ${comHtml}
          </div>
          <div class="btc-wall-sec">
            <h4>🎨 ② 同人社團與作品（${(data.doujin_circles || []).length} 社團・${data.doujin_count || 0} 本）</h4>
            ${cirChips ? `<div class="btc-chips" style="margin-bottom:6px;">${cirChips}</div>` : ""}
            ${djHtml}
          </div>
          <div class="btc-wall-sec">
            <h4>✍️ ③ 簽名收藏（${data.signature_count || 0} 件）</h4>
            ${sigHtml}
          </div>
        </div>
      `);
    } catch (err) {
      toast("開啟創作人展示牆失敗：" + err.message, true);
    }
  }

  function openPersonModal(person) {
    const isEdit = !!(person && person.person_id);
    const existingRoles = new Set(person ? (person.roles || []) : []);
    const customRoles = Array.from(existingRoles).filter(r => !BUILTIN_ROLES.includes(r));
    const links = (person && person.links) || {};

    const roleChecks = BUILTIN_ROLES.map(r => `
      <label style="display:inline-flex;align-items:center;gap:5px;padding:4px 9px;border-radius:8px;border:1px solid var(--border-strong);background:var(--surface-inset);cursor:pointer;font-size:0.82rem;">
        <input type="checkbox" class="btc-role-chk" value="${esc(r)}" ${existingRoles.has(r) ? "checked" : ""} />
        ${esc(r)}
      </label>
    `).join("");

    showModal(`
      <div class="btc-modal">
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:12px;">
          <h3 style="margin:0;">${isEdit ? "✏️ 編輯創作人主檔" : "➕ 新增創作人主檔"}</h3>
          <button type="button" class="btn btn-sm" id="btc-m-close">關閉</button>
        </div>
        <div class="btc-form-grid">
          <div class="btc-field">
            <label>主要顯示名稱 *</label>
            <input type="text" id="btc-pf-name" value="${esc(person ? person.display_name : "")}" placeholder="例：某知名繪師 / 聲優名" />
          </div>
          <div class="btc-field">
            <label>所屬社團／事務所／團體</label>
            <input type="text" id="btc-pf-aff" value="${esc(person ? person.affiliation : "")}" placeholder="例：社團名或經紀事務所" />
          </div>
        </div>
        <div class="btc-field" style="margin-top:10px;">
          <label>多重身分（可複選 10 大內建身分）</label>
          <div style="display:flex;flex-wrap:wrap;gap:6px;">${roleChecks}</div>
        </div>
        <div class="btc-form-grid" style="margin-top:10px;">
          <div class="btc-field">
            <label>自訂身分（以逗號分隔，選填）</label>
            <input type="text" id="btc-pf-custom-roles" value="${esc(customRoles.join(", "))}" placeholder="例：原畫師, 演出" />
          </div>
          <div class="btc-field">
            <label>筆名／別名／同人名（逗號分隔）</label>
            <input type="text" id="btc-pf-aliases" value="${esc(person ? (person.alias_names || []).join(", ") : "")}" placeholder="例：舊筆名, 外文拼寫" />
          </div>
        </div>
        <div class="btc-form-grid" style="margin-top:10px;">
          <div class="btc-field"><label>Pixiv 連結</label><input type="text" id="btc-pf-pixiv" value="${esc(links.pixiv || "")}" /></div>
          <div class="btc-field"><label>X (Twitter) 連結</label><input type="text" id="btc-pf-x" value="${esc(links.x || "")}" /></div>
          <div class="btc-field"><label>YouTube 連結</label><input type="text" id="btc-pf-yt" value="${esc(links.youtube || "")}" /></div>
          <div class="btc-field"><label>官方網站</label><input type="text" id="btc-pf-site" value="${esc(links.site || "")}" /></div>
        </div>
        <div class="btc-field" style="margin-top:10px;">
          <label>備註</label>
          <textarea id="btc-pf-note" rows="2">${esc(person ? person.note : "")}</textarea>
        </div>
        <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:14px;">
          <button type="button" class="btn" id="btc-m-cancel">取消</button>
          <button type="button" class="btn btn-primary" id="btc-pf-save">💾 儲存創作人</button>
        </div>
      </div>
    `);

    document.getElementById("btc-m-cancel").addEventListener("click", closeModal);
    document.getElementById("btc-pf-save").addEventListener("click", async () => {
      const display_name = document.getElementById("btc-pf-name").value.trim();
      if (!display_name) { toast("請輸入主要顯示名稱", true); return; }
      const roles = Array.from(document.querySelectorAll(".btc-role-chk:checked")).map(el => el.value);
      const customRaw = document.getElementById("btc-pf-custom-roles").value;
      customRaw.split(/[,，、\n]/).map(s => s.trim()).filter(Boolean).forEach(r => { if (!roles.includes(r)) roles.push(r); });
      const aliases = document.getElementById("btc-pf-aliases").value
        .split(/[,，、\n]/).map(s => s.trim()).filter(Boolean);
      const payload = {
        person_id: isEdit ? person.person_id : "",
        display_name,
        roles,
        aliases,
        affiliation: document.getElementById("btc-pf-aff").value.trim(),
        links: {
          pixiv: document.getElementById("btc-pf-pixiv").value.trim(),
          x: document.getElementById("btc-pf-x").value.trim(),
          youtube: document.getElementById("btc-pf-yt").value.trim(),
          site: document.getElementById("btc-pf-site").value.trim(),
        },
        note: document.getElementById("btc-pf-note").value.trim(),
      };
      try {
        await reqJson("/api/persons", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        });
        closeModal();
        toast(`✅ 已儲存創作人：${display_name}`);
        await loadAll();
      } catch (err) {
        toast("儲存失敗：" + err.message, true);
      }
    });
  }

  async function openDraftsModal() {
    try {
      const data = await reqJson("/api/persons/suggest_drafts");
      colState.drafts = data.drafts || [];
      const rows = colState.drafts.length
        ? colState.drafts.map((d, idx) => `
            <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;padding:8px 10px;border-bottom:1px solid var(--border);flex-wrap:wrap;">
              <div>
                <strong>${esc(d.display_name)}</strong>
                ${(d.roles || []).map(r => `<span class="btc-chip btc-chip-role">${esc(r)}</span>`).join(" ")}
                <div class="btc-meta">書庫出現 ${d.source_count || 0} 次${d.affiliation ? " ・ 社團：" + esc(d.affiliation) : ""}</div>
              </div>
              <button type="button" class="btn btn-sm btn-success" data-draft-idx="${idx}">✅ 確認收錄</button>
            </div>
          `).join("")
        : '<div class="btc-empty">書庫與社團中的創作者皆已收錄，目前沒有新的建議初稿！</div>';

      showModal(`
        <div class="btc-modal btc-modal-wide">
          <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;">
            <h3 style="margin:0;">✨ 書庫創作人建議初稿（僅建議，絕不自動合併）</h3>
            <button type="button" class="btn btn-sm" id="btc-m-close">關閉</button>
          </div>
          <div class="btc-meta" style="margin-bottom:10px;">
            系統自現有書單（作者／繪師）與同人社團彙整尚未建立主檔的創作者；請手動確認要收錄的人物，避免同名異人誤合併。
          </div>
          <div id="btc-drafts-list" style="max-height:55vh;overflow-y:auto;border:1px solid var(--border);border-radius:10px;">${rows}</div>
        </div>
      `);

      const listEl = document.getElementById("btc-drafts-list");
      listEl.addEventListener("click", async (e) => {
        const btn = e.target.closest("button[data-draft-idx]");
        if (!btn) return;
        const d = colState.drafts[Number(btn.dataset.draftIdx)];
        if (!d) return;
        btn.disabled = true;
        try {
          await reqJson("/api/persons", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              display_name: d.display_name,
              roles: d.roles || [],
              affiliation: d.affiliation || "",
            }),
          });
          btn.textContent = "已收錄";
          toast(`✅ 已收錄創作人：${d.display_name}`);
          await loadPersons();
          if (colState.subTab === "persons") renderCurrentBody();
        } catch (err) {
          btn.disabled = false;
          toast("收錄失敗：" + err.message, true);
        }
      });
    } catch (err) {
      toast("掃描建議初稿失敗：" + err.message, true);
    }
  }

  function openMergeModal() {
    if (colState.persons.length < 2) {
      toast("至少需要 2 位創作人才能執行合併", true);
      return;
    }
    const opts = colState.persons.map(p => `<option value="${esc(p.person_id)}">${esc(p.display_name)} (${esc((p.roles || []).join("/") || "未分類")})</option>`).join("");
    showModal(`
      <div class="btc-modal">
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:12px;">
          <h3 style="margin:0;">🔗 合併兩位創作人（同一人不同筆名）</h3>
          <button type="button" class="btn btn-sm" id="btc-m-close">關閉</button>
        </div>
        <div class="btc-meta" style="margin-bottom:10px;">
          被吸收者的顯示名稱將轉為保留者的別名，並自動整併多重身分、社團關聯與簽名紀錄。
        </div>
        <div class="btc-form-grid">
          <div class="btc-field"><label>保留的主檔（主名）</label><select id="btc-mg-keep">${opts}</select></div>
          <div class="btc-field"><label>被吸收的次檔（將併入別名）</label><select id="btc-mg-absorb">${opts}</select></div>
        </div>
        <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:14px;">
          <button type="button" class="btn" id="btc-m-cancel">取消</button>
          <button type="button" class="btn btn-warn" id="btc-mg-run">🔗 確認合併</button>
        </div>
      </div>
    `);
    document.getElementById("btc-m-cancel").addEventListener("click", closeModal);
    document.getElementById("btc-mg-run").addEventListener("click", async () => {
      const keep_person_id = document.getElementById("btc-mg-keep").value;
      const absorb_person_id = document.getElementById("btc-mg-absorb").value;
      if (keep_person_id === absorb_person_id) {
        toast("請選擇兩位不同的創作人", true);
        return;
      }
      try {
        await reqJson("/api/persons/merge", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ keep_person_id, absorb_person_id }),
        });
        closeModal();
        toast("✅ 已完成創作人合併");
        await loadAll();
      } catch (err) {
        toast("合併失敗：" + err.message, true);
      }
    });
  }

  function openSplitModal(person) {
    const aliasOpts = (person.alias_names || []).map(a => `<option value="${esc(a)}">${esc(a)}</option>`).join("");
    showModal(`
      <div class="btc-modal">
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:12px;">
          <h3 style="margin:0;">✂️ 拆分同名別名為獨立創作人</h3>
          <button type="button" class="btn btn-sm" id="btc-m-close">關閉</button>
        </div>
        <div class="btc-meta" style="margin-bottom:10px;">從「${esc(person.display_name)}」拆出誤併的別名成為獨立人物主檔。</div>
        <div class="btc-form-grid">
          <div class="btc-field"><label>欲拆出的別名</label><select id="btc-sp-alias">${aliasOpts}</select></div>
          <div class="btc-field"><label>新創作人顯示名稱（留空沿用別名）</label><input type="text" id="btc-sp-newname" placeholder="選填" /></div>
        </div>
        <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:14px;">
          <button type="button" class="btn" id="btc-m-cancel">取消</button>
          <button type="button" class="btn btn-primary" id="btc-sp-run">✂️ 確認拆分</button>
        </div>
      </div>
    `);
    document.getElementById("btc-m-cancel").addEventListener("click", closeModal);
    document.getElementById("btc-sp-run").addEventListener("click", async () => {
      const alias_name = document.getElementById("btc-sp-alias").value;
      const new_display_name = document.getElementById("btc-sp-newname").value.trim();
      try {
        await reqJson("/api/persons/split", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ person_id: person.person_id, alias_name, new_display_name }),
        });
        closeModal();
        toast("✅ 已拆分為獨立創作人");
        await loadAll();
      } catch (err) {
        toast("拆分失敗：" + err.message, true);
      }
    });
  }

  // ==================== ✍️ Sub-Tab 2: 簽名收藏館 ====================

  function renderSignaturesView(container) {
    const roleOpts = ['<option value="">全部簽名者身分</option>']
      .concat(BUILTIN_ROLES.map(r => `<option value="${esc(r)}" ${colState.sigRole === r ? "selected" : ""}>${esc(r)}</option>`))
      .join("");
    const typeOpts = ['<option value="">全部物品類型</option>']
      .concat(BUILTIN_ITEM_TYPES.map(t => `<option value="${esc(t)}" ${colState.sigItemType === t ? "selected" : ""}>${esc(t)}</option>`))
      .join("");

    const visOpts = colState.publicMode
      ? '<option value="public" selected>🌐 僅可公開（公開展示模式）</option>'
      : `
          <option value="" ${colState.sigVisibility === "" ? "selected" : ""}>全部隱私狀態</option>
          <option value="public" ${colState.sigVisibility === "public" ? "selected" : ""}>🌐 可公開</option>
          <option value="private" ${colState.sigVisibility === "private" ? "selected" : ""}>🔒 不可公開</option>
        `;

    const summaryText = colState.publicMode
      ? `🌐 可公開簽名：<strong>${colState.publicCount}</strong> 件（私密紀錄已隱藏）`
      : `🌐 可公開：<strong>${colState.publicCount}</strong> 件 ｜ 🔒 不可公開：<strong>${colState.privateCount}</strong> 件`;

    const cardsHtml = colState.signatures.length
      ? colState.signatures.map(s => {
          const isPriv = s.visibility === "private";
          const visChip = isPriv
            ? '<span class="btc-chip btc-chip-priv">🔒 不可公開</span>'
            : '<span class="btc-chip btc-chip-pub">🌐 可公開</span>';
          const signersHtml = (s.signers || []).map(sn => {
            const clickAttr = sn.person_id ? `data-open-pid="${esc(sn.person_id)}" style="cursor:pointer;"` : "";
            return `<span class="btc-chip btc-chip-role" ${clickAttr}>👤 ${esc(sn.signer_name)}${sn.role_at_event ? "（" + esc(sn.role_at_event) + "）" : ""}</span>`;
          }).join("");
          const dedHtml = (!colState.publicMode && s.has_dedication)
            ? `<div class="btc-meta">🏷️ 上款署名：${esc(s.dedication_text || "（有上款）")}</div>`
            : "";
          const imgsHtml = (s.media_keys || []).length
            ? `<div class="btc-thumb-row">${(s.media_keys || []).map(mk =>
                `<img class="btc-thumb" src="${mediaUrl(s.visibility, mk)}" alt="簽名實拍圖" onclick="window.open(this.src,'_blank')" />`
              ).join("")}</div>`
            : "";
          const toggleBtn = colState.publicMode
            ? ""
            : `<button type="button" class="btn btn-sm" data-sact="toggle_vis" data-id="${esc(s.signature_id)}">${isPriv ? "🌐 轉公開" : "🔒 轉私密"}</button>`;
          return `
            <div class="btc-card">
              <div class="btc-card-head">
                <div class="btc-title">✍️ ${esc(s.item_title)}</div>
                ${visChip}
              </div>
              <div class="btc-chips">
                <span class="btc-chip">${esc(s.item_type || "書籍")}</span>
                <span class="btc-chip">${esc(s.sign_style || "親筆簽名")}</span>
                ${s.acquire_method ? `<span class="btc-chip">${esc(s.acquire_method)}</span>` : ""}
              </div>
              <div class="btc-chips">${signersHtml || '<span class="btc-chip">未指定簽名者</span>'}</div>
              ${dedHtml}
              <div class="btc-meta">
                ${s.event_name ? "🎪 活動：" + esc(s.event_name) + "<br>" : ""}
                ${s.acquired_at ? "📅 取得日：" + esc(s.acquired_at) + " " : ""}${s.location ? "📦 保存：" + esc(s.location) : ""}
                ${s.condition ? "<br>🛡️ 品況：" + esc(s.condition) : ""}
                ${s.note ? "<br>📝 " + esc(s.note) : ""}
              </div>
              ${imgsHtml}
              <div class="btc-actions">
                <button type="button" class="btn btn-sm" data-sact="edit" data-id="${esc(s.signature_id)}">✏️ 編輯</button>
                ${toggleBtn}
                <button type="button" class="btn btn-sm btn-danger" data-sact="del" data-id="${esc(s.signature_id)}">🗑️</button>
              </div>
            </div>
          `;
        }).join("")
      : `<div class="btc-empty">目前條件下尚無簽名收藏紀錄。可點擊「➕ 新增簽名收藏」或「📚 一鍵轉換既有簽名書」開始建檔！</div>`;

    container.innerHTML = `
      <div class="card">
        <div class="toolbar" style="justify-content:space-between;">
          <div class="toolbar">
            <input type="text" id="btc-sig-q" placeholder="搜尋物品、簽名者、活動、備註..." value="${esc(colState.sigQuery)}" style="min-width:200px;" />
            <select id="btc-sig-vis" ${colState.publicMode ? "disabled" : ""}>${visOpts}</select>
            <select id="btc-sig-role">${roleOpts}</select>
            <select id="btc-sig-type">${typeOpts}</select>
            <button type="button" class="btn btn-sm btn-primary" id="btc-sig-search">🔍 篩選</button>
          </div>
          <div class="toolbar">
            <button type="button" class="btn btn-sm btn-success" id="btc-sig-add">➕ 新增簽名收藏</button>
            <button type="button" class="btn btn-sm btn-accent" id="btc-sig-convert">📚 一鍵轉換既有簽名書</button>
            <button type="button" class="btn btn-sm btn-primary" id="btc-sig-sync">☁️ 分流同步至試算表</button>
          </div>
        </div>
        <div class="btc-meta" style="margin-top:8px;">
          ${summaryText} ・ 同步時「🌐 可公開」寫入公開分頁 <code>簽名收藏</code>、「🔒 不可公開」寫入隱藏鎖定分頁 <code>_簽名收藏_私密</code>。
        </div>
      </div>
      <div class="btc-grid" id="btc-sigs-grid">${cardsHtml}</div>
    `;

    const doFilter = async () => {
      colState.sigQuery = document.getElementById("btc-sig-q").value.trim();
      colState.sigVisibility = colState.publicMode ? "" : document.getElementById("btc-sig-vis").value;
      colState.sigRole = document.getElementById("btc-sig-role").value;
      colState.sigItemType = document.getElementById("btc-sig-type").value;
      await loadSignatures();
      renderCurrentBody();
    };
    document.getElementById("btc-sig-search").addEventListener("click", doFilter);
    document.getElementById("btc-sig-q").addEventListener("keydown", (e) => { if (e.key === "Enter") doFilter(); });
    document.getElementById("btc-sig-vis").addEventListener("change", doFilter);
    document.getElementById("btc-sig-role").addEventListener("change", doFilter);
    document.getElementById("btc-sig-type").addEventListener("change", doFilter);
    document.getElementById("btc-sig-add").addEventListener("click", () => openSignatureModal(null));

    document.getElementById("btc-sig-convert").addEventListener("click", async () => {
      try {
        const res = await reqJson("/api/signatures/convert_from_books", { method: "POST" });
        toast(`✅ 已轉換 ${res.created || 0} 本簽名書（略過已連動 ${res.skipped || 0} 本）`);
        await loadAll();
      } catch (err) {
        toast("轉換失敗：" + err.message, true);
      }
    });

    document.getElementById("btc-sig-sync").addEventListener("click", async () => {
      const btn = document.getElementById("btc-sig-sync");
      btn.disabled = true;
      try {
        const res = await reqJson("/api/signatures/sync_cloud", { method: "POST" });
        toast(`☁️ 同步完成：公開 ${res.public_synced} 筆、私密 ${res.private_synced} 筆、創作人 ${res.persons_synced} 位`);
      } catch (err) {
        toast("雲端同步失敗：" + err.message, true);
      } finally {
        btn.disabled = false;
      }
    });

    const grid = document.getElementById("btc-sigs-grid");
    grid.addEventListener("click", async (e) => {
      const pidChip = e.target.closest("[data-open-pid]");
      if (pidChip) {
        await openPersonWall(pidChip.dataset.openPid);
        return;
      }
      const btn = e.target.closest("button[data-sact]");
      if (!btn) return;
      const act = btn.dataset.sact;
      const sid = btn.dataset.id;
      const sig = colState.signatures.find(x => x.signature_id === sid);
      if (!sig) return;

      if (act === "edit") {
        openSignatureModal(sig);
      } else if (act === "toggle_vis") {
        const nextVis = sig.visibility === "private" ? "public" : "private";
        try {
          const res = await reqJson("/api/signatures", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ ...sig, visibility: nextVis }),
          });
          const movedTxt = res.moved_media ? `（已同步搬移 ${res.moved_media} 張實拍圖至隔離目錄）` : "";
          toast(`✅ 已切換為 ${nextVis === "public" ? "🌐 可公開" : "🔒 不可公開"}${movedTxt}`);
          await loadAll();
        } catch (err) {
          toast("切換隱私狀態失敗：" + err.message, true);
        }
      } else if (act === "del") {
        if (!confirm(`確定刪除簽名收藏「${sig.item_title}」？（本機將保留可逆還原快照）`)) return;
        try {
          await reqJson(`/api/signatures/${encodeURIComponent(sid)}`, { method: "DELETE" });
          toast(`已刪除簽名收藏：${sig.item_title}`);
          await loadAll();
        } catch (err) {
          toast("刪除失敗：" + err.message, true);
        }
      }
    });
  }

  function openSignatureModal(sig) {
    const isEdit = !!(sig && sig.signature_id);
    const vis = colState.publicMode ? "public" : ((sig && sig.visibility) || "public");
    colState.editingMediaKeys = Array.from((sig && sig.media_keys) || []);
    colState.editingMediaZone = vis === "private" ? "collection_private" : "collection_public";

    const typeOpts = BUILTIN_ITEM_TYPES.map(t => `<option value="${esc(t)}" ${(sig && sig.item_type === t) ? "selected" : ""}>${esc(t)}</option>`).join("");
    const styleOpts = BUILTIN_SIGN_STYLES.map(st => `<option value="${esc(st)}" ${(sig && sig.sign_style === st) ? "selected" : ""}>${esc(st)}</option>`).join("");
    const acqOpts = ['<option value="">（選填）</option>']
      .concat(ACQUIRE_METHODS.map(m => `<option value="${esc(m)}" ${(sig && sig.acquire_method === m) ? "selected" : ""}>${esc(m)}</option>`))
      .join("");
    const personListOpts = colState.persons.map(p => `<option value="${esc(p.display_name)}"></option>`).join("");

    showModal(`
      <div class="btc-modal btc-modal-wide">
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:12px;">
          <h3 style="margin:0;">${isEdit ? "✏️ 編輯簽名收藏" : "➕ 新增簽名收藏"}</h3>
          <button type="button" class="btn btn-sm" id="btc-m-close">關閉</button>
        </div>
        <datalist id="btc-person-datalist">${personListOpts}</datalist>

        <div style="display:flex;gap:14px;align-items:center;flex-wrap:wrap;padding:10px 12px;border-radius:10px;background:var(--surface-inset);border:1px solid var(--border);margin-bottom:12px;">
          <strong style="font-size:0.86rem;">隱私分流等級：</strong>
          <label style="display:inline-flex;align-items:center;gap:5px;cursor:pointer;font-weight:700;">
            <input type="radio" name="btc-sf-vis" value="public" ${vis === "public" ? "checked" : ""} /> 🌐 可公開（一般展示／公開分頁）
          </label>
          <label style="display:inline-flex;align-items:center;gap:5px;cursor:pointer;font-weight:700;${colState.publicMode ? "opacity:0.45;" : ""}">
            <input type="radio" name="btc-sf-vis" value="private" ${vis === "private" ? "checked" : ""} ${colState.publicMode ? "disabled" : ""} /> 🔒 不可公開（上款／抽選限定／隱藏鎖定分頁）
          </label>
        </div>

        <div class="btc-form-grid">
          <div class="btc-field">
            <label>簽名物品名稱 *</label>
            <input type="text" id="btc-sf-title" value="${esc(sig ? sig.item_title : "")}" placeholder="例：畫集簽名本 / 複製原畫色紙" />
          </div>
          <div class="btc-field">
            <label>物品類型</label>
            <select id="btc-sf-type">${typeOpts}</select>
          </div>
          <div class="btc-field">
            <label>簽名形式</label>
            <select id="btc-sf-style">${styleOpts}</select>
          </div>
        </div>

        <div style="margin-top:12px;padding:10px 12px;border-radius:10px;background:var(--surface-inset);border:1px solid var(--border);">
          <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;">
            <strong style="font-size:0.85rem;">👥 簽名者清單（支援多人聯簽，自動關聯創作人主檔）</strong>
            <button type="button" class="btn btn-sm" id="btc-sf-add-signer">➕ 新增聯簽者</button>
          </div>
          <div id="btc-sf-signers"></div>
        </div>

        <div class="btc-form-grid" style="margin-top:10px;">
          <div class="btc-field">
            <label>取得管道</label>
            <select id="btc-sf-acq">${acqOpts}</select>
          </div>
          <div class="btc-field">
            <label>活動名稱／通路</label>
            <input type="text" id="btc-sf-event" value="${esc(sig ? sig.event_name : "")}" placeholder="例：2026 漫博簽名會 / 抽選" />
          </div>
          <div class="btc-field">
            <label>取得日期</label>
            <input type="text" id="btc-sf-date" value="${esc(sig ? sig.acquired_at : "")}" placeholder="YYYY-MM-DD" />
          </div>
          <div class="btc-field">
            <label>保存位置</label>
            <input type="text" id="btc-sf-loc" value="${esc(sig ? sig.location : "")}" placeholder="例：防潮箱1-2層" />
          </div>
          <div class="btc-field">
            <label>品況與保護方式</label>
            <input type="text" id="btc-sf-cond" value="${esc(sig ? sig.condition : "")}" placeholder="例：UV壓克力框 / 未拆" />
          </div>
          <div class="btc-field">
            <label>附屬證明（中選通知／保證書）</label>
            <input type="text" id="btc-sf-proof" value="${esc(sig ? sig.proof_note : "")}" />
          </div>
          <div class="btc-field">
            <label>購入價（TWD，選填）</label>
            <input type="number" id="btc-sf-price" value="${sig ? (sig.purchase_price || 0) : 0}" min="0" />
          </div>
          <div class="btc-field">
            <label>估值（TWD，選填）</label>
            <input type="number" id="btc-sf-val" value="${sig ? (sig.estimated_value || 0) : 0}" min="0" />
          </div>
        </div>

        <div style="margin-top:10px;display:flex;align-items:center;gap:10px;flex-wrap:wrap;">
          <label style="display:inline-flex;align-items:center;gap:6px;font-weight:700;font-size:0.85rem;cursor:pointer;">
            <input type="checkbox" id="btc-sf-has-ded" ${(sig && sig.has_dedication) ? "checked" : ""} /> 含上款（To 署名，建議將此簽名設為 🔒 不可公開）
          </label>
          <input type="text" id="btc-sf-ded" value="${esc(sig ? sig.dedication_text : "")}" placeholder="上款備註（公開模式自動隱藏）" style="flex:1;min-width:200px;" />
        </div>

        <div class="btc-field" style="margin-top:10px;">
          <label>實拍圖（依隱私等級自動存入 collection_public/ 或 collection_private/）</label>
          <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;">
            <input type="file" id="btc-sf-file" accept="image/*" />
            <button type="button" class="btn btn-sm" id="btc-sf-upload">📤 上傳實拍圖</button>
          </div>
          <div id="btc-sf-media-preview" class="btc-thumb-row"></div>
        </div>

        <div class="btc-field" style="margin-top:10px;">
          <label>備註</label>
          <textarea id="btc-sf-note" rows="2">${esc(sig ? sig.note : "")}</textarea>
        </div>

        <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:14px;">
          <button type="button" class="btn" id="btc-m-cancel">取消</button>
          <button type="button" class="btn btn-primary" id="btc-sf-save">💾 儲存簽名收藏</button>
        </div>
      </div>
    `);

    const signersBox = document.getElementById("btc-sf-signers");
    const addSignerRow = (sn) => {
      const row = document.createElement("div");
      row.className = "btc-signer-row";
      const roleVal = (sn && sn.role_at_event) || "繪師";
      const roleDatalist = BUILTIN_ROLES.map(r => `<option value="${esc(r)}"></option>`).join("");
      row.innerHTML = `
        <input type="text" class="btc-sn-name" list="btc-person-datalist" placeholder="簽名者姓名（支援自動提示）" value="${esc((sn && sn.signer_name) || "")}" style="flex:1;min-width:180px;" />
        <input type="text" class="btc-sn-role" list="btc-role-dl" placeholder="身分（如 聲優、繪師）" value="${esc(roleVal)}" style="width:150px;" />
        <datalist id="btc-role-dl">${roleDatalist}</datalist>
        <button type="button" class="btn btn-sm btn-danger btc-sn-rm">✕</button>
      `;
      row.querySelector(".btc-sn-rm").addEventListener("click", () => row.remove());
      signersBox.appendChild(row);
    };

    const initSigners = (sig && sig.signers && sig.signers.length) ? sig.signers : [{ signer_name: "", role_at_event: "繪師" }];
    initSigners.forEach(addSignerRow);
    document.getElementById("btc-sf-add-signer").addEventListener("click", () => addSignerRow({}));

    const renderMediaPreview = () => {
      const box = document.getElementById("btc-sf-media-preview");
      if (!box) return;
      const curVis = (document.querySelector('input[name="btc-sf-vis"]:checked') || {}).value || "public";
      const zoneForPreview = isEdit ? colState.editingMediaZone : (curVis === "private" ? "collection_private" : "collection_public");
      box.innerHTML = colState.editingMediaKeys.map((mk, idx) => `
        <div style="position:relative;display:inline-block;">
          <img class="btc-thumb" src="/api/media/${zoneForPreview}/${encodeURIComponent(mk)}${pmParam(false)}" alt="實拍圖" />
          <button type="button" data-rm-mk="${idx}" style="position:absolute;top:-6px;right:-6px;border-radius:999px;border:none;background:#dc2626;color:#fff;width:20px;height:20px;cursor:pointer;font-size:11px;">✕</button>
        </div>
      `).join("");
      box.querySelectorAll("button[data-rm-mk]").forEach(b => {
        b.addEventListener("click", () => {
          colState.editingMediaKeys.splice(Number(b.dataset.rmMk), 1);
          renderMediaPreview();
        });
      });
    };
    renderMediaPreview();

    document.getElementById("btc-sf-upload").addEventListener("click", async () => {
      const fi = document.getElementById("btc-sf-file");
      if (!fi || !fi.files || !fi.files[0]) { toast("請先選擇要上傳的實拍圖檔案", true); return; }
      const curVis = (document.querySelector('input[name="btc-sf-vis"]:checked') || {}).value || "public";
      const zone = curVis === "private" ? "collection_private" : "collection_public";
      const fd = new FormData();
      fd.append("zone", zone);
      fd.append("file", fi.files[0]);
      try {
        const res = await reqJson("/api/media/upload", { method: "POST", body: fd });
        if (res.media_key) {
          colState.editingMediaKeys.push(res.media_key);
          colState.editingMediaZone = zone;
          fi.value = "";
          renderMediaPreview();
          toast("✅ 實拍圖已上傳至安全隔離圖庫");
        }
      } catch (err) {
        toast("上傳實拍圖失敗：" + err.message, true);
      }
    });

    document.getElementById("btc-m-cancel").addEventListener("click", closeModal);
    document.getElementById("btc-sf-save").addEventListener("click", async () => {
      const item_title = document.getElementById("btc-sf-title").value.trim();
      if (!item_title) { toast("請輸入簽名物品名稱", true); return; }
      const chosenVis = colState.publicMode
        ? "public"
        : ((document.querySelector('input[name="btc-sf-vis"]:checked') || {}).value || "public");
      const signers = Array.from(signersBox.querySelectorAll(".btc-signer-row")).map(r => ({
        signer_name: r.querySelector(".btc-sn-name").value.trim(),
        role_at_event: r.querySelector(".btc-sn-role").value.trim(),
      })).filter(x => x.signer_name);

      const payload = {
        signature_id: isEdit ? sig.signature_id : "",
        visibility: chosenVis,
        item_title,
        item_type: document.getElementById("btc-sf-type").value,
        linked_record_id: isEdit ? (sig.linked_record_id || "") : "",
        sign_style: document.getElementById("btc-sf-style").value,
        has_dedication: document.getElementById("btc-sf-has-ded").checked,
        dedication_text: document.getElementById("btc-sf-ded").value.trim(),
        acquire_method: document.getElementById("btc-sf-acq").value,
        event_name: document.getElementById("btc-sf-event").value.trim(),
        acquired_at: document.getElementById("btc-sf-date").value.trim(),
        location: document.getElementById("btc-sf-loc").value.trim(),
        condition: document.getElementById("btc-sf-cond").value.trim(),
        proof_note: document.getElementById("btc-sf-proof").value.trim(),
        purchase_price: Number(document.getElementById("btc-sf-price").value || 0),
        estimated_value: Number(document.getElementById("btc-sf-val").value || 0),
        note: document.getElementById("btc-sf-note").value.trim(),
        media_keys: colState.editingMediaKeys,
        signers,
      };
      try {
        const res = await reqJson("/api/signatures", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        });
        closeModal();
        const mv = res.moved_media ? `（已搬移 ${res.moved_media} 張圖）` : "";
        toast(`✅ 已儲存簽名收藏：${item_title}${mv}`);
        await loadAll();
      } catch (err) {
        toast("儲存失敗：" + err.message, true);
      }
    });
  }

  // ==================== Modal Host Helpers ====================

  function showModal(innerHtml) {
    const host = document.getElementById("btc-modal-host");
    if (!host) return;
    host.innerHTML = `<div class="btc-modal-backdrop" id="btc-backdrop">${innerHtml}</div>`;
    const bd = document.getElementById("btc-backdrop");
    bd.addEventListener("click", (e) => { if (e.target === bd) closeModal(); });
    const cls = document.getElementById("btc-m-close");
    if (cls) cls.addEventListener("click", closeModal);
  }

  function closeModal() {
    const host = document.getElementById("btc-modal-host");
    if (host) host.innerHTML = "";
  }

  window.BTCollectionHub = {
    loadAll,
    switchSubTab,
    setPublicMode,
    openPersonWall,
  };
})();
