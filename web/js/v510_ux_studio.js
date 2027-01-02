/**
 * BookTracker v5.1.11 — 精品個人圖書館前端體驗模組（web/js/v510_ux_studio.js）
 * =========================================================================
 * 職責：
 *   1. 6 主頁 ＋ 右上角 4 快捷圖示統一導覽路由（向下相容既有一切內部跳轉）
 *   2. 📚 我的藏書（書架牆 ⇄ 單冊 ⇄ 清單明細 ⇄ 實體書櫃地圖）雙向篩選同步 ＋ 🎨 書架風格選單
 *      （現代格線 ⇄ 🪵 實木書櫃層板、資訊完整 ⇄ ✨ 極簡純粹書封、滿版 Cover ⇄ 📐 完整 Fit）
 *   3. 🛒 待購買清單「📋 列表 ⇄ 🗂️ 狀態看板（已發售／本月預購／未來預購／斷集待補）」
 *   4. 📅 多功能書封月曆（未來發售日曆 ⇄ 🛍️ 入手書封牆 ⇄ 📖 完讀書封牆）
 *   5. 👤 創作人與收藏館 4 子分頁整合（創作人樞紐｜簽名收藏館｜同人社團庫｜🏆 年度藏書展覽海報卡＋PNG 匯出）
 *   6. ⚙️ 設定與資料中心 4 子分頁收整（視覺與書架風格｜追書規則與通知｜雲端與外掛｜資料維護與備份）
 *      ＋ 🔫 全站常駐掃碼／手動入庫快速工作台
 */
(function () {
  "use strict";

  const studio = {
    libView: "series",          // "series" | "single" | "list" | "cabinet"
    wlView: "table",            // "table" | "board"
    calMode: "release",         // "release" | "bought" | "finished"
    statsSub: "calendar",       // "calendar" | "dashboard" | "all"
    settingsSub: "appearance",  // "appearance" | "rules" | "connect" | "maintenance" | "all"
    colOuterSub: "hub",         // "hub" (persons/signatures inside collection_hub) | "doujin" | "exhibition"
    exhibitionYear: String(new Date().getFullYear()),
    shelfStyle: "grid",         // "grid" | "wood"
    cardDensity: "full",        // "full" | "minimal"
    coverFit: "cover",          // "cover" | "fit"
    wlBoardLimits: { released: 60, thisMonth: 60, future: 60, gaps: 40 },
  };

  function esc(s) {
    return String(s == null ? "" : s)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
  }

  function toast(msg, isErr) {
    if (typeof window.showToast === "function") window.showToast(msg, !!isErr);
  }

  function todayStr() {
    const d = new Date();
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  }

  function _getFinishedDateRegex() {
    const raw = window.BT_RULES_MANIFEST && window.BT_RULES_MANIFEST.note_tags && window.BT_RULES_MANIFEST.note_tags.finished_date_regex;
    if (raw) {
      try { return new RegExp(String(raw)); } catch (_) {}
    }
    return /\[完讀[:：]\s*(\d{4}-\d{2}-\d{2})\s*\]/;
  }

  function parseFinishedDateJs(note) {
    const m = String(note || "").match(_getFinishedDateRegex());
    return m ? m[1] : "";
  }

  function isPublicDisplayOn() {
    return Boolean(window.BTCollectionHub && typeof window.BTCollectionHub.isPublicMode === "function" && window.BTCollectionHub.isPublicMode());
  }

  function isDesktopSafeBlurActive() {
    return isPublicDisplayOn() || Boolean(window.state && window.state.shelfSafeMode);
  }

  function isRowSensitiveDesktop(r) {
    if (!r) return false;
    const attrs = typeof window.extractRowAttrsJs === "function" ? window.extractRowAttrsJs(r) : {};
    const cat = typeof window.classifyBookShelfCategory === "function" ? window.classifyBookShelfCategory(r, attrs) : "";
    if (typeof window.isBookSensitive === "function") return Boolean(window.isBookSensitive(r, attrs, cat));
    return cat === "doujin";
  }

  function formatRowTitleDesktop(r) {
    if (!r) return { text: "", isSigned: false };
    if (typeof window.formatDoujinDisplayTitleJs === "function") {
      return window.formatDoujinDisplayTitleJs(r);
    }
    return { text: String(r["書名"] || ""), isSigned: String(r["簽名書"] || "") === "是" };
  }

  function isCreatorExcludedByManifest(cleanName) {
    const c = String(cleanName || "").trim();
    if (!c || c.length < 2) return true;
    const cr = window.BT_RULES_MANIFEST && window.BT_RULES_MANIFEST.creators;
    if (cr) {
      const roles = Array.isArray(cr.role_tokens) ? cr.role_tokens : [];
      const ig = Array.isArray(cr.ignored_persons) ? cr.ignored_persons : [];
      if (roles.includes(c) || ig.includes(c)) return true;
    }
    return /^(不詳|未知)$/.test(c);
  }

  // ==================== 1. 書架視覺風格（實木層板 / 極簡密度 / Fit 比例） ====================
  function loadShelfPrefsFromConfig() {
    const sp = (window.state && window.state.config && window.state.config.shelf_prefs) || {};
    studio.shelfStyle = sp.shelf_style === "wood" ? "wood" : (localStorage.getItem("bt_shelf_style_v510") || "grid");
    studio.cardDensity = sp.card_density === "minimal" ? "minimal" : (localStorage.getItem("bt_shelf_density_v510") || "full");
    studio.coverFit = sp.cover_fit === "fit" ? "fit" : (localStorage.getItem("bt_shelf_fit_v510") || "cover");
    applyShelfStyleClasses();
  }

  function applyShelfStyleClasses() {
    const grid = document.getElementById("shelf-wall-grid") || document.getElementById("bookshelf-grid");
    if (grid) {
      grid.classList.toggle("shelf-wood-mode", studio.shelfStyle === "wood");
      grid.classList.toggle("shelf-minimal-mode", studio.cardDensity === "minimal");
      grid.classList.toggle("shelf-fit-mode", studio.coverFit === "fit");
    }
    const lblStyle = document.getElementById("btn-shelf-style-label");
    if (lblStyle) {
      const tag = studio.shelfStyle === "wood" ? "🪵 實木" : "🧱 格線";
      const den = studio.cardDensity === "minimal" ? "・極簡" : "";
      const fit = studio.coverFit === "fit" ? "・完整圖" : "";
      lblStyle.textContent = `🎨 ${tag}${den}${fit} ▾`;
    }
    const mapBtns = {
      "ss-opt-grid": studio.shelfStyle === "grid",
      "ss-opt-wood": studio.shelfStyle === "wood",
      "ss-opt-full": studio.cardDensity === "full",
      "ss-opt-minimal": studio.cardDensity === "minimal",
      "ss-opt-cover": studio.coverFit === "cover",
      "ss-opt-fit": studio.coverFit === "fit",
    };
    Object.keys(mapBtns).forEach(id => {
      const el = document.getElementById(id);
      if (el) el.classList.toggle("active", mapBtns[id]);
    });
    const cfgStyle = document.getElementById("cfg-shelf-style");
    if (cfgStyle) cfgStyle.value = studio.shelfStyle;
    const cfgDen = document.getElementById("cfg-shelf-density");
    if (cfgDen) cfgDen.value = studio.cardDensity;
    const cfgFit = document.getElementById("cfg-shelf-fit");
    if (cfgFit) cfgFit.value = studio.coverFit;
  }

  async function setShelfStylePref(patch, silent) {
    if (patch.shelf_style) {
      studio.shelfStyle = patch.shelf_style;
      try { localStorage.setItem("bt_shelf_style_v510", studio.shelfStyle); } catch (_) {}
    }
    if (patch.card_density) {
      studio.cardDensity = patch.card_density;
      try { localStorage.setItem("bt_shelf_density_v510", studio.cardDensity); } catch (_) {}
    }
    if (patch.cover_fit) {
      studio.coverFit = patch.cover_fit;
      try { localStorage.setItem("bt_shelf_fit_v510", studio.coverFit); } catch (_) {}
    }
    applyShelfStyleClasses();
    if (window.state && window.state.config) {
      window.state.config.shelf_prefs = Object.assign({}, window.state.config.shelf_prefs || {}, {
        shelf_style: studio.shelfStyle,
        card_density: studio.cardDensity,
        cover_fit: studio.coverFit,
      });
    }
    try {
      await fetch("/api/config", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          shelf_prefs: {
            shelf_style: studio.shelfStyle,
            card_density: studio.cardDensity,
            cover_fit: studio.coverFit,
          },
        }),
      });
      if (!silent) toast("🎨 已套用書架視覺風格並同步備份設定");
    } catch (_) {}
  }

  function toggleShelfStylePopover(forceClose) {
    const pop = document.getElementById("shelf-style-popover");
    if (!pop) return;
    if (forceClose === true) { pop.classList.remove("open"); return; }
    pop.classList.toggle("open");
  }

  // ==================== 2. 📚 我的藏書（書架牆 ⇄ 清單明細 雙向篩選同步） ====================
  function syncFiltersShelfToPurchased() {
    if (!window.state) return;
    const st = window.state;
    // 分類同步
    st.purchasedCatFilter = st.shelfCategory || "all";
    document.querySelectorAll(".pur-cat-pill").forEach(p => {
      const on = (p.dataset.cat || "all") === st.purchasedCatFilter;
      p.classList.toggle("active-all", on);
    });
    // 簽名／完結同步
    st.purchasedSignedOnly = Boolean(st.shelfSignedOnly);
    st.purchasedCompletedOnly = Boolean(st.shelfCompletedOnly);
    document.getElementById("btn-pur-signed-only")?.classList.toggle("active-released", st.purchasedSignedOnly);
    document.getElementById("btn-pur-completed-only")?.classList.toggle("active-released", st.purchasedCompletedOnly);
    // 搜尋字同步
    const sQ = document.getElementById("shelf-search")?.value || "";
    const pInp = document.getElementById("purchased-search");
    if (pInp && pInp.value !== sQ) pInp.value = sQ;
    // 閱讀進度同步
    const sRead = document.getElementById("shelf-filter-read")?.value || "all";
    st.purchasedReadFilter = sRead;
    document.querySelectorAll(".pur-read-pill").forEach(p => {
      p.classList.toggle("active-all", (p.dataset.read || "all") === sRead);
    });
    // 載體同步
    const sMed = document.getElementById("shelf-filter-media")?.value || "all";
    st.activePurchasedTab = sMed;
    ["physical", "ebook", "dual", "all", "lent"].forEach(k => {
      document.getElementById("subtab-pur-" + k)?.classList.toggle("active", k === sMed);
    });
  }

  function syncFiltersPurchasedToShelf() {
    if (!window.state) return;
    const st = window.state;
    st.shelfCategory = st.purchasedCatFilter || "all";
    document.querySelectorAll(".shelf-cat-tab").forEach(b => {
      b.classList.toggle("active", (b.dataset.cat || "all") === st.shelfCategory);
    });
    st.shelfSignedOnly = Boolean(st.purchasedSignedOnly);
    st.shelfCompletedOnly = Boolean(st.purchasedCompletedOnly);
    const sBtn = document.getElementById("btn-shelf-signed-only");
    if (sBtn) sBtn.classList.toggle("btn-warn", st.shelfSignedOnly);
    const cBtn = document.getElementById("btn-shelf-completed-only");
    if (cBtn) cBtn.classList.toggle("btn-warn", st.shelfCompletedOnly);
    const pQ = document.getElementById("purchased-search")?.value || "";
    const sInp = document.getElementById("shelf-search");
    if (sInp && sInp.value !== pQ) sInp.value = pQ;
    const sReadEl = document.getElementById("shelf-filter-read");
    if (sReadEl) sReadEl.value = st.purchasedReadFilter || "all";
    const sMedEl = document.getElementById("shelf-filter-media");
    if (sMedEl && ["all", "physical", "ebook", "dual", "lent"].includes(st.activePurchasedTab)) {
      sMedEl.value = st.activePurchasedTab;
    }
  }

  function activateTopTabButton(tabName) {
    document.querySelectorAll(".tab-btn").forEach(b => {
      b.classList.toggle("active", b.dataset.tab === tabName);
    });
  }

  function switchLibraryView(view) {
    const v = view || "series";
    studio.libView = v;
    const nbBar = document.getElementById("newbooks-action-bar");
    if (nbBar) nbBar.style.display = "none";

    document.querySelectorAll(".tab-panel").forEach(p => p.classList.remove("active"));
    activateTopTabButton("bookshelf");

    if (v === "list") {
      syncFiltersShelfToPurchased();
      document.getElementById("tab-purchased")?.classList.add("active");
      if (typeof window.renderPurchasedTable === "function") window.renderPurchasedTable(true);
    } else {
      syncFiltersPurchasedToShelf();
      document.getElementById("tab-bookshelf")?.classList.add("active");
      if (typeof window.setBookshelfMode === "function") {
        window.setBookshelfMode(v);
      } else if (typeof window.renderBookshelfWall === "function") {
        window.renderBookshelfWall(true);
      }
      applyShelfStyleClasses();
    }
    document.querySelectorAll("[data-lib-view]").forEach(btn => {
      btn.classList.toggle("active", btn.dataset.libView === v);
    });
  }

  // ==================== 3. 🛒 待購買清單狀態看板（Board View） ====================
  function switchWishlistView(mode) {
    studio.wlView = (mode === "board") ? "board" : "table";
    document.getElementById("btn-wl-view-table")?.classList.toggle("active", studio.wlView === "table");
    document.getElementById("btn-wl-view-board")?.classList.toggle("active", studio.wlView === "board");
    const tblWrap = document.getElementById("wishlist-table-wrap");
    const brdWrap = document.getElementById("wishlist-board-wrap");
    if (tblWrap) tblWrap.style.display = studio.wlView === "table" ? "block" : "none";
    if (brdWrap) brdWrap.style.display = studio.wlView === "board" ? "block" : "none";
    if (studio.wlView === "board") renderWishlistBoard();
  }

  function renderWishlistBoard() {
    const host = document.getElementById("wishlist-board-wrap");
    if (!host || !window.state) return;
    const st = window.state.sheetState || {};
    const sub = window.state.activeWishlistTab || "physical";
    const kw = (document.getElementById("wishlist-search")?.value || "").trim().toLowerCase();
    const srcRows = (sub === "ebook")
      ? (st.ebook_wishlist || []).map(r => ({ r, stype: "ebook" }))
      : (st.wishlist || []).map(r => ({ r, stype: "physical" }));
    const filtered = srcRows.filter(({ r }) => {
      if (!kw) return true;
      const hay = `${r["書名"] || ""} ${r["作者"] || ""} ${r["出版社"] || ""} ${r["ISBN"] || ""}`.toLowerCase();
      return hay.includes(kw);
    });

    const td = todayStr();
    const ymNow = td.slice(0, 7);
    const cols = {
      released: [],
      thisMonth: [],
      future: [],
    };
    filtered.forEach(item => {
      const pd = String(item.r["出版日"] || "").trim().slice(0, 10);
      if (pd && pd <= td) cols.released.push(item);
      else if (pd && pd.slice(0, 7) === ymNow) cols.thisMonth.push(item);
      else cols.future.push(item);
    });
    const gaps = Array.isArray(window.state.allGaps) ? window.state.allGaps : [];

    const safeBlurOn = isDesktopSafeBlurActive();
    const renderCards = (colKey, arr, emptyTxt) => {
      if (!arr.length) return `<div style="padding:14px;text-align:center;font-size:0.78rem;color:var(--muted);">${emptyTxt}</div>`;
      const lim = (studio.wlBoardLimits && studio.wlBoardLimits[colKey]) || 60;
      const cardsHtml = arr.slice(0, lim).map(({ r, stype }) => {
        const disp = formatRowTitleDesktop(r);
        const title = disp.text || String(r["書名"] || "");
        const pub = String(r["出版社"] || "");
        const pd = String(r["出版日"] || "").slice(0, 10);
        const price = r["優惠價"] || r["定價"] || "";
        const priceLbl = price ? (typeof window.fmtBookPriceJs === "function" ? window.fmtBookPriceJs(r, price) : ("$" + price)) : "";
        const bk = String(r["辨識鍵"] || r["書名"] || "");
        const rid = String(r["系統ID"] || "");
        const ed = String(r["版本"] || "普通版");
        const cov = r._cover_url || "";
        const blurStyle = (safeBlurOn && isRowSensitiveDesktop(r)) ? "filter:blur(9px) brightness(0.75);" : "";
        return `
          <div class="kanban-card" data-row-anchor="wlboard:${esc(rid || bk)}" onclick="openEditBookModal('${esc(stype)}','${esc(rid || bk).replace(/'/g, "\\'")}')">
            ${cov ? `<img class="kanban-thumb" style="${blurStyle}" src="${esc(cov)}" loading="lazy" alt="" onerror="this.style.display='none'" />` : ""}
            <div style="flex:1;min-width:0;">
              <div style="font-weight:800;font-size:0.81rem;line-height:1.3;word-break:break-word;">${disp.isSigned ? "✍️ " : ""}${esc(title)}</div>
              <div style="font-size:0.73rem;color:var(--muted);margin-top:3px;">
                ${[pub, ed !== "普通版" ? ed : "", pd ? "📅 " + pd : "", priceLbl].filter(Boolean).map(esc).join(" · ")}
              </div>
            </div>
          </div>
        `;
      }).join("");
      const moreHtml = arr.length > lim
        ? `<div style="text-align:center;padding:6px;"><button type="button" class="btn btn-sm" data-wlboard-more="${colKey}">➕ 往下滾動展開（尚餘 ${arr.length - lim} 本）</button></div>`
        : "";
      return cardsHtml + moreHtml;
    };

    const gLim = (studio.wlBoardLimits && studio.wlBoardLimits.gaps) || 40;
    const gapsHtml = !gaps.length
      ? `<div style="padding:14px;text-align:center;font-size:0.78rem;color:var(--muted);">🎉 目前沒有偵測到商業書缺集</div>`
      : gaps.slice(0, gLim).map(g => {
          const sn = String(g.series_name || "");
          const pub = String(g.publisher || "");
          const miss = (g.missing_vols || g.missing_volumes || []).slice(0, 8);
          return `
            <div class="kanban-card" style="flex-direction:column;gap:5px;">
              <div style="font-weight:800;font-size:0.81rem;">${esc(sn)}</div>
              <div style="font-size:0.72rem;color:var(--muted);">${esc(pub)} · 最高第 ${esc(g.max_vol || g.max_volume || "")} 集</div>
              <div style="display:flex;flex-wrap:wrap;gap:4px;">
                ${miss.map(v => `<button type="button" class="badge badge-red" style="cursor:pointer;border:none;" onclick="event.stopPropagation();openGapFillModal('${esc(sn).replace(/'/g, "\\'")}','${esc(v)}','${esc(pub).replace(/'/g, "\\'")}')">缺第 ${esc(v)} 集</button>`).join("")}
              </div>
            </div>
          `;
        }).join("") + (gaps.length > gLim
          ? `<div style="text-align:center;padding:6px;"><button type="button" class="btn btn-sm" data-wlboard-more="gaps">➕ 往下滾動展開（尚餘 ${gaps.length - gLim} 個系列）</button></div>`
          : "");

    host.innerHTML = `
      <div class="kanban-board">
        <div class="kanban-col">
          <div class="kanban-col-hd"><span>✅ 已發售待買</span><span class="badge badge-green">${cols.released.length}</span></div>
          <div class="kanban-col-body" data-wlboard-col="released">${renderCards("released", cols.released, "目前沒有已發售待買書籍")}</div>
        </div>
        <div class="kanban-col">
          <div class="kanban-col-hd"><span>🗓️ 本月即將發售</span><span class="badge badge-amber">${cols.thisMonth.length}</span></div>
          <div class="kanban-col-body" data-wlboard-col="thisMonth">${renderCards("thisMonth", cols.thisMonth, "本月無待發售預購書籍")}</div>
        </div>
        <div class="kanban-col">
          <div class="kanban-col-hd"><span>⏳ 未來預購／未定</span><span class="badge badge-blue">${cols.future.length}</span></div>
          <div class="kanban-col-body" data-wlboard-col="future">${renderCards("future", cols.future, "無未來預購書籍")}</div>
        </div>
        <div class="kanban-col">
          <div class="kanban-col-hd"><span>🧩 斷集待補</span><span class="badge badge-red">${gaps.length}</span></div>
          <div class="kanban-col-body" data-wlboard-col="gaps">${gapsHtml}</div>
        </div>
      </div>
    `;

    ["released", "thisMonth", "future", "gaps"].forEach(colKey => {
      const colBody = host.querySelector(`[data-wlboard-col="${colKey}"]`);
      const moreBtn = host.querySelector(`[data-wlboard-more="${colKey}"]`);
      if (moreBtn) {
        const loadMoreCol = () => {
          const prevScroll = colBody ? colBody.scrollTop : 0;
          studio.wlBoardLimits[colKey] = (studio.wlBoardLimits[colKey] || 60) + 60;
          renderWishlistBoard();
          const newBody = host.querySelector(`[data-wlboard-col="${colKey}"]`);
          if (newBody) newBody.scrollTop = prevScroll;
        };
        moreBtn.onclick = loadMoreCol;
        if (typeof window.setupAutoLoadObserver === "function") {
          window.setupAutoLoadObserver("wl_board_" + colKey, moreBtn, loadMoreCol, colBody || null);
        }
      } else if (typeof window.setupAutoLoadObserver === "function") {
        window.setupAutoLoadObserver("wl_board_" + colKey, null, () => {});
      }
    });
  }

  // ==================== 4. 📅 多功能書封月曆（未來發售 / 入手書封 / 完讀書封） ====================
  function setCalendarMode(mode) {
    studio.calMode = (mode === "bought" || mode === "finished") ? mode : "release";
    ["release", "bought", "finished"].forEach(m => {
      document.getElementById("btn-cal-mode-" + m)?.classList.toggle("active", studio.calMode === m);
    });
    const mineLbl = document.getElementById("chk-cal-mine-only")?.closest("label");
    if (mineLbl) mineLbl.style.display = studio.calMode === "release" ? "inline-flex" : "none";
    renderCurrentCalendar();
  }

  function openCalendarDayModal(isoDate) {
    const dayMap = studio._calDayMap || {};
    const list = dayMap[isoDate] || [];
    const modal = document.getElementById("selected-preview-modal");
    const listEl = document.getElementById("sp-list");
    if (!modal || !listEl) return;
    const modeTitle = studio.calMode === "finished" ? "📖 完讀書單" : "🛍️ 入手書單";
    const safeBlurOn = isDesktopSafeBlurActive();
    modal.querySelector("h3").textContent = `${modeTitle}｜${isoDate}（共 ${list.length} 冊）`;
    listEl.innerHTML = list.map((r, i) => {
      const disp = formatRowTitleDesktop(r);
      const t = disp.text || String(r["書名"] || "");
      const key = String(r["系統ID"] || r["辨識鍵"] || r["書名"] || "");
      const cov = r._cover_url || "";
      const blurStyle = (safeBlurOn && isRowSensitiveDesktop(r)) ? "filter:blur(9px) brightness(0.75);" : "";
      const price = r["優惠價"] || r["定價"] || "";
      const priceLbl = price ? (typeof window.fmtBookPriceJs === "function" ? window.fmtBookPriceJs(r, price) : ("$" + price)) : "";
      const rating = Number(r["個人評分"] || 0);
      const badges = [
        disp.isSigned ? "<span class='badge badge-amber'>✍️ 簽名</span>" : "",
        String(r["完結"] || "") === "是" ? "<span class='badge badge-green'>🏁 完結</span>" : "",
        rating > 0 ? `<span class='badge badge-blue'>★ ${rating}</span>` : "",
      ].filter(Boolean).join(" ");
      const meta = [r["出版社"], r["社團"] ? `🎪 ${r["社團"]}` : "", r["作者"], priceLbl].filter(Boolean).map(esc).join(" · ");
      const rNote = String(r["閱讀心得"] || "").trim();
      return `
        <div class="conflict-item" style="display:flex;gap:10px;align-items:flex-start;cursor:pointer;" onclick="document.getElementById('selected-preview-modal').classList.remove('open');openEditBookModal('purchased','${esc(key).replace(/'/g, "\\'")}')">
          ${cov ? `<img src="${esc(cov)}" style="width:44px;height:62px;object-fit:cover;border-radius:6px;flex-shrink:0;${blurStyle}" loading="lazy" alt="" />` : ""}
          <div style="flex:1;min-width:0;">
            <div style="font-weight:800;font-size:0.88rem;">${i + 1}. ${esc(t)} ${badges}</div>
            ${meta ? `<div style="font-size:0.78rem;color:var(--muted);margin-top:3px;">${meta}</div>` : ""}
            ${rNote ? `<div style="font-size:0.77rem;color:var(--text-secondary);margin-top:3px;">📝 ${esc(rNote)}</div>` : ""}
          </div>
          <span class="badge" style="flex-shrink:0;">✏️ 編輯</span>
        </div>
      `;
    }).join("") || `<div style="color:var(--muted);padding:12px;">當日無紀錄</div>`;
    modal.classList.add("open");
  }

  function _ensureCalMonthListHost(grid) {
    let box = document.getElementById("bt-cal-month-list");
    if (!box && grid && grid.parentNode) {
      box = document.createElement("div");
      box.id = "bt-cal-month-list";
      box.style.marginTop = "14px";
      grid.parentNode.insertBefore(box, grid.nextSibling);
    }
    return box;
  }

  function renderCurrentCalendar() {
    const grid = document.getElementById("release-calendar");
    const monthBox = _ensureCalMonthListHost(grid);
    if (studio.calMode === "release") {
      if (monthBox) monthBox.style.display = "none";
      if (typeof window._origRenderReleaseCalendar === "function") {
        window._origRenderReleaseCalendar();
      }
      return;
    }
    const lbl = document.getElementById("cal-month-label");
    if (!grid || !window.state) return;
    const yr = window.state.calYear || new Date().getFullYear();
    const mo = (window.state.calMonth != null) ? window.state.calMonth : new Date().getMonth();
    const ym = `${yr}-${String(mo + 1).padStart(2, "0")}`;
    const firstDow = new Date(yr, mo, 1).getDay();
    const daysInMonth = new Date(yr, mo + 1, 0).getDate();
    const td = todayStr();
    const safeBlurOn = isDesktopSafeBlurActive();

    const rows = (window.state.sheetState && window.state.sheetState.purchased) || [];
    const byDay = new Map();
    const dayMapObj = {};
    const monthItems = [];
    let totalInMonth = 0;
    let undatedBoughtCnt = 0;
    let sumNtd = 0;
    let sumJpy = 0;
    const _normIsoDesk = (raw) => {
      const s = String(raw || "").trim();
      const m = s.match(/^(\d{4})[-\/](\d{1,2})[-\/](\d{1,2})/);
      return m ? `${m[1]}-${m[2].padStart(2, "0")}-${m[3].padStart(2, "0")}` : "";
    };
    rows.forEach(r => {
      const dStr = studio.calMode === "bought"
        ? _normIsoDesk(r["購買日期"])
        : _normIsoDesk(parseFinishedDateJs(r["備註"] || ""));
      if (studio.calMode === "bought" && !dStr) undatedBoughtCnt++;
      if (dStr && dStr.slice(0, 7) === ym) {
        const dd = parseInt(dStr.slice(8, 10), 10);
        if (dd >= 1 && dd <= daysInMonth) {
          if (!byDay.has(dd)) byDay.set(dd, []);
          byDay.get(dd).push(r);
          monthItems.push({ dStr, r });
          totalInMonth++;
          const p = Number(r["優惠價"] || r["定價"] || 0) || 0;
          const isJpy = /¥|JPY|melonbooks|toranoana|哈密瓜|虎之穴/i.test(`${r["書店來源"] || ""} ${r["連結"] || ""} ${r["備註"] || ""} ${r["社團"] || ""}`);
          if (isJpy) sumJpy += p; else sumNtd += p;
        }
      }
    });

    const modeTitle = studio.calMode === "bought" ? "🛍️ 入手書封" : "📖 完讀書封";
    const spendParts = [];
    if (sumNtd > 0) spendParts.push(`NT$${Math.round(sumNtd).toLocaleString("zh-TW")}`);
    if (sumJpy > 0) spendParts.push(`¥${Math.round(sumJpy).toLocaleString("zh-TW")}`);
    const spendSuffix = spendParts.length ? ` · ${spendParts.join(" + ")}` : "";
    if (lbl) lbl.textContent = `${yr} 年 ${mo + 1} 月（${modeTitle} ${totalInMonth} 冊${spendSuffix}）`;

    const headers = ["日", "一", "二", "三", "四", "五", "六"]
      .map(w => `<div class="cal-head">週${w}</div>`).join("");
    let cells = "";
    for (let i = 0; i < firstDow; i++) cells += `<div class="cal-cell" style="opacity:0.35;"></div>`;
    for (let d = 1; d <= daysInMonth; d++) {
      const iso = `${ym}-${String(d).padStart(2, "0")}`;
      const list = byDay.get(d) || [];
      if (list.length) dayMapObj[iso] = list;
      const thumbs = list.slice(0, 4).map(r => {
        const disp = formatRowTitleDesktop(r);
        const t = disp.text || String(r["書名"] || "");
        const key = String(r["系統ID"] || r["辨識鍵"] || r["書名"] || "");
        const cov = r._cover_url || "";
        const blurStyle = (safeBlurOn && isRowSensitiveDesktop(r)) ? "filter:blur(8px) brightness(0.75);" : "";
        return cov
          ? `<img class="cal-cov-thumb" style="${blurStyle}" src="${esc(cov)}" title="${esc(t)}" loading="lazy" onclick="openEditBookModal('purchased','${esc(key).replace(/'/g, "\\'")}')" />`
          : `<button type="button" class="cal-cov-ph" title="${esc(t)}" onclick="openEditBookModal('purchased','${esc(key).replace(/'/g, "\\'")}')">${esc(t.slice(0, 8))}</button>`;
      }).join("");
      const extra = list.length > 4
        ? `<button type="button" class="badge badge-blue" style="font-size:0.66rem;border:none;cursor:pointer;" onclick="window.BTUxStudio.openCalendarDayModal('${iso}')" title="點此展開當日全部 ${list.length} 本書單">+${list.length - 4}</button>`
        : "";
      cells += `
        <div class="cal-cell ${iso === td ? "is-today" : ""}" style="min-height:108px;">
          <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:4px;">
            <strong style="font-size:0.78rem;">${d}</strong>
            ${list.length ? `<button type="button" style="font-size:0.68rem;color:var(--primary);font-weight:800;background:none;border:none;padding:0;cursor:pointer;" onclick="window.BTUxStudio.openCalendarDayModal('${iso}')" title="點此檢視當日完整書單">${list.length} 冊 ▾</button>` : ""}
          </div>
          <div class="cal-cov-mosaic">${thumbs}${extra}</div>
        </div>
      `;
    }
    studio._calDayMap = dayMapObj;
    grid.innerHTML = headers + cells;

    if (monthBox) {
      monthBox.style.display = "block";
      monthItems.sort((a, b) => b.dStr.localeCompare(a.dStr) || String(a.r["書名"] || "").localeCompare(String(b.r["書名"] || ""), "zh-Hant"));
      const mListHtml = !monthItems.length
        ? `<div style="font-size:0.82rem;color:var(--muted);padding:10px 0;">本月尚無${studio.calMode === "bought" ? "入手" : "完讀"}紀錄。</div>`
        : `<div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(280px,1fr));gap:8px;max-height:360px;overflow-y:auto;padding-right:4px;">` +
          monthItems.map(({ dStr, r }) => {
            const disp = formatRowTitleDesktop(r);
            const t = disp.text || String(r["書名"] || "");
            const key = String(r["系統ID"] || r["辨識鍵"] || r["書名"] || "");
            const cov = r._cover_url || "";
            const blurStyle = (safeBlurOn && isRowSensitiveDesktop(r)) ? "filter:blur(8px) brightness(0.75);" : "";
            const price = r["優惠價"] || r["定價"] || "";
            const priceLbl = price ? (typeof window.fmtBookPriceJs === "function" ? window.fmtBookPriceJs(r, price) : ("$" + price)) : "";
            const rating = Number(r["個人評分"] || 0);
            const meta = [dStr, r["出版社"], r["社團"] ? `🎪 ${r["社團"]}` : "", priceLbl, rating > 0 ? `★${rating}` : ""].filter(Boolean).map(esc).join(" · ");
            return `
              <div class="kanban-card" onclick="openEditBookModal('purchased','${esc(key).replace(/'/g, "\\'")}')">
                ${cov ? `<img class="kanban-thumb" style="${blurStyle}" src="${esc(cov)}" loading="lazy" alt="" onerror="this.style.display='none'" />` : ""}
                <div style="flex:1;min-width:0;">
                  <div style="font-weight:800;font-size:0.81rem;line-height:1.3;word-break:break-word;">${disp.isSigned ? "✍️ " : ""}${String(r["完結"] || "") === "是" ? "🏁 " : ""}${esc(t)}</div>
                  <div style="font-size:0.73rem;color:var(--muted);margin-top:3px;">${meta}</div>
                </div>
              </div>
            `;
          }).join("") + `</div>`;
      const undatedNote = (studio.calMode === "bought" && undatedBoughtCnt > 0)
        ? `<div style="font-size:0.75rem;color:var(--muted);margin-top:8px;">ℹ️ 另有 ${undatedBoughtCnt} 冊未填具體購買日期（如舊表匯入），皆完整保留於「📚 我的藏書」中。</div>`
        : "";
      monthBox.innerHTML = `
        <div style="border-top:1px solid var(--border);padding-top:10px;">
          <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;flex-wrap:wrap;gap:6px;">
            <strong style="font-size:0.86rem;">${modeTitle}・本月書單明細（共 ${monthItems.length} 冊${spendSuffix}）</strong>
            <span style="font-size:0.75rem;color:var(--muted);">點擊日期冊數可展開單日清單；點擊任一書籍卡片可直接編輯</span>
          </div>
          ${mListHtml}
          ${undatedNote}
        </div>
      `;
    }
  }

  // ==================== 5. 🏆 年度藏書展覽海報卡（整合於 👤 創作人與收藏館） ====================
  function computeAnnualExhibitionData(yearStr) {
    const pubMode = isPublicDisplayOn();
    const pur = (window.state && window.state.sheetState && window.state.sheetState.purchased) || [];
    const yr = String(yearStr || new Date().getFullYear());
    const yearsSet = new Set([String(new Date().getFullYear())]);
    pur.forEach(r => {
      const y = String(r["購買日期"] || "").slice(0, 4);
      if (/^\d{4}$/.test(y)) yearsSet.add(y);
    });
    const inYear = pur.filter(r => String(r["購買日期"] || "").slice(0, 4) === yr);
    let ntd = 0, jpy = 0, signedCnt = 0, finishedCnt = 0, ratedSum = 0, ratedCnt = 0;
    const creatorMap = new Map();
    const pubMap = new Map();
    const covers = [];
    inYear.forEach(r => {
      const attrs = typeof window.extractRowAttrsJs === "function" ? window.extractRowAttrsJs(r) : {};
      const cat = typeof window.classifyBookShelfCategory === "function" ? window.classifyBookShelfCategory(r, attrs) : "manga";
      const sens = typeof window.isBookSensitive === "function" ? window.isBookSensitive(r, attrs, cat) : (cat === "doujin");
      const price = Number(r["優惠價"] || r["定價"] || 0) || 0;
      const isJpy = /¥|JPY|melonbooks|toranoana|哈密瓜|虎之穴/i.test(`${r["書店來源"] || ""} ${r["連結"] || ""} ${r["備註"] || ""}`);
      if (isJpy) jpy += price; else ntd += price;
      if (attrs.is_signed) signedCnt++;
      if (attrs.read_status === "read" || parseFinishedDateJs(r["備註"] || "").slice(0, 4) === yr) finishedCnt++;
      if (attrs.rating > 0) { ratedSum += Number(attrs.rating); ratedCnt++; }
      const pub = String(r["出版社"] || "").trim();
      if (pub) pubMap.set(pub, (pubMap.get(pub) || 0) + 1);
      const cRaw = [r["作者"], r["繪師"]].filter(Boolean).join("/");
      cRaw.split(/[,，、\/／|｜]+/).forEach(nm => {
        const clean = nm.trim();
        if (clean && !isCreatorExcludedByManifest(clean)) {
          creatorMap.set(clean, (creatorMap.get(clean) || 0) + 1);
        }
      });
      if (r._cover_url && (!pubMode || !sens)) {
        covers.push({ url: r._cover_url, title: String(r["書名"] || "") });
      }
    });
    const topCreators = Array.from(creatorMap.entries()).sort((a, b) => b[1] - a[1]).slice(0, 3);
    const topPubs = Array.from(pubMap.entries()).sort((a, b) => b[1] - a[1]).slice(0, 3);
    return {
      year: yr,
      years: Array.from(yearsSet).sort().reverse(),
      pubMode,
      count: inYear.length,
      ntd,
      jpy,
      signedCnt,
      finishedCnt,
      avgRating: ratedCnt ? (ratedSum / ratedCnt).toFixed(2) : "—",
      topCreators,
      topPubs,
      covers: covers.slice(0, 18),
    };
  }

  function renderExhibitionPoster() {
    const host = document.getElementById("bt-exhibition-panel");
    if (!host) return;
    const d = computeAnnualExhibitionData(studio.exhibitionYear);
    const spendParts = [];
    if (d.ntd > 0) spendParts.push(`NT$${Math.round(d.ntd).toLocaleString("zh-TW")}`);
    if (d.jpy > 0) spendParts.push(`¥${Math.round(d.jpy).toLocaleString("zh-TW")}`);
    const spendText = spendParts.join(" + ") || "NT$0";
    const yearOpts = d.years.map(y => `<option value="${y}" ${y === d.year ? "selected" : ""}>${y} 年度</option>`).join("");
    const mosaicHtml = d.covers.length
      ? d.covers.map(c => `<img src="${esc(c.url)}" title="${esc(c.title)}" loading="lazy" alt="" />`).join("")
      : `<div style="grid-column:1/-1;text-align:center;padding:24px;color:var(--muted);">此年度尚無可展示封面（${d.pubMode ? "已啟用🛡️公開展示模式自動過濾敏感書封" : "可先補齊封面"}）</div>`;

    host.innerHTML = `
      <div class="card" style="padding:18px 20px;">
        <div style="display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:10px;margin-bottom:14px;">
          <div>
            <h2 style="margin:0;">🏆 ${esc(d.year)} 年度藏書展覽海報卡（Year in Books）</h2>
            <div style="font-size:0.8rem;color:var(--muted);margin-top:2px;">
              ${d.pubMode ? "🛡️ 公開展示模式已開啟：已自動隱藏私密簽名與限制級／同人敏感書封，可放心截圖分享。" : "💡 提示：若要對外分享海報，建議先開啟上方「🛡️ 公開展示模式」自動保護私密與敏感書封。"}
            </div>
          </div>
          <div class="toolbar" style="gap:8px;">
            <select id="exh-year-sel" onchange="window.BTUxStudio.setExhibitionYear(this.value)">${yearOpts}</select>
            <button type="button" class="btn btn-primary btn-sm" onclick="window.BTUxStudio.exportExhibitionPng()">📸 下載質感海報 PNG</button>
          </div>
        </div>
        <div class="exh-poster">
          <div class="exh-poster-hd">
            <div>
              <div style="font-size:0.74rem;letter-spacing:0.12em;text-transform:uppercase;opacity:0.75;">BOOKTRACKER COLLECTION EXHIBITION</div>
              <div style="font-size:1.55rem;font-weight:900;margin-top:2px;">${esc(d.year)} 藏書年度回顧</div>
            </div>
            <span class="badge badge-amber" style="font-size:0.78rem;">${d.pubMode ? "🛡️ 公開分享版" : "📚 完整典藏版"}</span>
          </div>
          <div class="exh-kpi-row">
            <div class="exh-kpi"><div class="v">${d.count}</div><div class="l">年度入手冊數</div></div>
            <div class="exh-kpi"><div class="v">${d.finishedCnt}</div><div class="l">年度完讀冊數</div></div>
            <div class="exh-kpi"><div class="v">${d.signedCnt}</div><div class="l">✍️ 簽名書入手</div></div>
            <div class="exh-kpi"><div class="v">★ ${esc(d.avgRating)}</div><div class="l">平均個人評分</div></div>
            <div class="exh-kpi" style="grid-column:span 2;"><div class="v" style="font-size:1.15rem;">${esc(spendText)}</div><div class="l">年度藏書投入</div></div>
          </div>
          <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:12px;margin:14px 0;">
            <div class="exh-rank-box">
              <div style="font-size:0.78rem;font-weight:800;color:var(--primary);margin-bottom:6px;">👑 年度最常收藏創作者 Top 3</div>
              ${d.topCreators.length ? d.topCreators.map((x, i) => `<div class="exh-rank-row"><span>#${i + 1} ${esc(x[0])}</span><strong>${x[1]} 冊</strong></div>`).join("") : `<div style="font-size:0.78rem;color:var(--muted);">尚無資料</div>`}
            </div>
            <div class="exh-rank-box">
              <div style="font-size:0.78rem;font-weight:800;color:var(--primary);margin-bottom:6px;">🏢 年度主力出版社 Top 3</div>
              ${d.topPubs.length ? d.topPubs.map((x, i) => `<div class="exh-rank-row"><span>#${i + 1} ${esc(x[0])}</span><strong>${x[1]} 冊</strong></div>`).join("") : `<div style="font-size:0.78rem;color:var(--muted);">尚無資料</div>`}
            </div>
          </div>
          <div style="font-size:0.78rem;font-weight:800;margin-bottom:8px;opacity:0.85;">🖼️ 年度藏書書封精選牆</div>
          <div class="exh-mosaic">${mosaicHtml}</div>
        </div>
      </div>
    `;
  }

  async function exportExhibitionPng() {
    const d = computeAnnualExhibitionData(studio.exhibitionYear);
    const W = 1080, H = 1350;
    const cv = document.createElement("canvas");
    cv.width = W; cv.height = H;
    const ctx = cv.getContext("2d");
    const grad = ctx.createLinearGradient(0, 0, W, H);
    grad.addColorStop(0, "#151311");
    grad.addColorStop(1, "#241d15");
    ctx.fillStyle = grad;
    ctx.fillRect(0, 0, W, H);

    ctx.strokeStyle = "rgba(217,164,65,0.45)";
    ctx.lineWidth = 3;
    ctx.strokeRect(28, 28, W - 56, H - 56);

    ctx.fillStyle = "#d9a441";
    ctx.font = "700 22px 'Microsoft JhengHei', sans-serif";
    ctx.fillText("BOOKTRACKER ANNUAL EXHIBITION", 64, 92);

    ctx.fillStyle = "#f5f2eb";
    ctx.font = "900 54px 'Microsoft JhengHei', sans-serif";
    ctx.fillText(`${d.year} 年度藏書回顧`, 64, 158);

    const spendParts = [];
    if (d.ntd > 0) spendParts.push(`NT$${Math.round(d.ntd).toLocaleString("zh-TW")}`);
    if (d.jpy > 0) spendParts.push(`¥${Math.round(d.jpy).toLocaleString("zh-TW")}`);
    const kpis = [
      ["入手冊數", `${d.count} 冊`],
      ["完讀冊數", `${d.finishedCnt} 冊`],
      ["簽名書", `${d.signedCnt} 冊`],
      ["平均評分", `★ ${d.avgRating}`],
    ];
    kpis.forEach((k, i) => {
      const x = 64 + i * 242;
      ctx.fillStyle = "rgba(255,255,255,0.06)";
      ctx.fillRect(x, 195, 224, 112);
      ctx.fillStyle = "#d9a441";
      ctx.font = "900 38px 'Microsoft JhengHei', sans-serif";
      ctx.fillText(k[1], x + 20, 255);
      ctx.fillStyle = "#a39b8f";
      ctx.font = "700 18px 'Microsoft JhengHei', sans-serif";
      ctx.fillText(k[0], x + 20, 290);
    });

    ctx.fillStyle = "#e8c06a";
    ctx.font = "800 24px 'Microsoft JhengHei', sans-serif";
    ctx.fillText(`年度投入：${spendParts.join(" + ") || "NT$0"}`, 64, 355);

    const topLine = d.topCreators.map((x, i) => `#${i + 1} ${x[0]}(${x[1]})`).join("  ｜  ") || "尚無資料";
    ctx.fillStyle = "#d6cfc3";
    ctx.font = "700 20px 'Microsoft JhengHei', sans-serif";
    ctx.fillText(`👑 Top 創作者：${topLine}`, 64, 396);

    // 繪製最多 15 張本機封面（3 排 × 5 張）
    const loadImg = (url) => new Promise(res => {
      const im = new Image();
      im.crossOrigin = "anonymous";
      im.onload = () => res(im);
      im.onerror = () => res(null);
      im.src = url;
    });
    const imgs = await Promise.all(d.covers.slice(0, 15).map(c => loadImg(c.url)));
    let drawn = 0;
    imgs.forEach((im, idx) => {
      const col = idx % 5;
      const row = Math.floor(idx / 5);
      const cw = 176, ch = 252;
      const x = 64 + col * 194;
      const y = 436 + row * 272;
      ctx.fillStyle = "rgba(255,255,255,0.05)";
      ctx.fillRect(x, y, cw, ch);
      if (im) {
        ctx.drawImage(im, x, y, cw, ch);
        drawn++;
      }
    });

    ctx.fillStyle = "#a39b8f";
    ctx.font = "600 18px 'Microsoft JhengHei', sans-serif";
    ctx.fillText(`BookTracker v5.1.6 · ${d.pubMode ? "公開展示安全版" : "個人典藏版"} · 共收錄 ${drawn} 張封面`, 64, H - 56);

    const a = document.createElement("a");
    a.href = cv.toDataURL("image/png");
    a.download = `BookTracker_${d.year}_藏書回顧海報.png`;
    a.click();
    toast("📸 已匯出年度藏書展覽海報 PNG！");
  }

  // ==================== 6. 👤 創作人與收藏館 4 子分頁統一外殼 ====================
  function switchCollectionOuter(sub) {
    studio.colOuterSub = sub || "hub";
    const nbBar = document.getElementById("newbooks-action-bar");
    if (nbBar) nbBar.style.display = "none";
    document.querySelectorAll(".tab-panel").forEach(p => p.classList.remove("active"));
    activateTopTabButton("collection");

    const colPanel = document.getElementById("tab-collection");
    const djPanel = document.getElementById("tab-doujin");
    const hubRoot = document.getElementById("bt-collection-root");
    const exhPanel = document.getElementById("bt-exhibition-panel");

    if (sub === "doujin") {
      if (djPanel) djPanel.classList.add("active");
      if (typeof window.loadDoujinOverview === "function") window.loadDoujinOverview();
    } else if (sub === "exhibition") {
      if (colPanel) colPanel.classList.add("active");
      if (hubRoot) hubRoot.style.display = "none";
      if (exhPanel) { exhPanel.style.display = "block"; renderExhibitionPoster(); }
    } else {
      if (colPanel) colPanel.classList.add("active");
      if (hubRoot) hubRoot.style.display = "block";
      if (exhPanel) exhPanel.style.display = "none";
      if (window.BTCollectionHub && typeof window.BTCollectionHub.load === "function") {
        window.BTCollectionHub.load();
      }
    }
    document.querySelectorAll("[data-col-outer]").forEach(btn => {
      btn.classList.toggle("active", btn.dataset.colOuter === sub);
    });
  }

  // ==================== 7. ⚙️ 設定與資料中心 4 子分頁（v5.1.18 精簡重組）＋ 📈 統計與月曆 2 子分頁 ====================
  const SETTINGS_GROUPS = {
    appearance: new Set(["cfg-sec-appearance", "cfg-sec-v4", "cfg-sec-barcode", "cfg-sec-beta"]),
    rules: new Set(["cfg-sec-routing", "cfg-sec-rules", "cfg-sec-notif", "cfg-sec-weights"]),
    connect: new Set(["cfg-sec-gas", "cfg-sec-scrapers", "cfg-sec-discord", "cfg-ext-card"]),
    maintenance: new Set(["cfg-sec-sched", "cfg-sec-share", "bt-v414-sync-backup-card", "cfg-sec-sheet-maint"]),
  };

  function switchSettingsSubtab(sub) {
    studio.settingsSub = sub || "appearance";
    document.querySelectorAll("[data-settings-sub]").forEach(b => {
      b.classList.toggle("active", b.dataset.settingsSub === studio.settingsSub);
    });
    const sec = document.getElementById("tab-settings");
    if (!sec) return;
    const allIds = new Set([...SETTINGS_GROUPS.appearance, ...SETTINGS_GROUPS.rules, ...SETTINGS_GROUPS.connect, ...SETTINGS_GROUPS.maintenance]);
    allIds.forEach(cid => {
      const el = document.getElementById(cid);
      if (!el) return;
      if (studio.settingsSub === "all") {
        el.style.display = "";
      } else {
        el.style.display = SETTINGS_GROUPS[studio.settingsSub]?.has(cid) ? "" : "none";
      }
    });
    // 同步篩選快速定位膠囊，僅顯示當前子分頁所屬卡片（全部展開時全顯），徹底消除選項雜亂感
    sec.querySelectorAll(".quick-jump-bar .quick-jump-pill").forEach(pill => {
      const oc = pill.getAttribute("onclick") || "";
      const m = oc.match(/jumpToSec\('([^']+)'\)/);
      if (!m) return;
      const cid = m[1];
      if (studio.settingsSub === "all") {
        pill.style.display = "";
      } else {
        pill.style.display = SETTINGS_GROUPS[studio.settingsSub]?.has(cid) ? "" : "none";
      }
    });
    if (studio.settingsSub === "maintenance" || studio.settingsSub === "all") {
      mountSheetMaintenanceIntoSettings();
    }
  }

  function mountSheetMaintenanceIntoSettings() {
    const slot = document.getElementById("cfg-sheet-maint-slot");
    const sheetSec = document.getElementById("tab-sheet");
    if (!slot || !sheetSec || slot.dataset.mounted === "1") return;
    // 將原表單管理頁的「試算表狀態」與「統一補齊中心」兩張卡移入資料維護子分頁，保留原所有 DOM ID！
    const cards = Array.from(sheetSec.querySelectorAll(":scope > .card"));
    cards.slice(1).forEach(card => slot.appendChild(card));
    slot.dataset.mounted = "1";
    if (typeof window.syncSheetIfChangedSilent === "function") window.syncSheetIfChangedSilent();
    if (typeof window.loadCoverFailureLedger === "function") window.loadCoverFailureLedger();
  }

  function openQuickScanDrawer() {
    const modal = document.getElementById("quick-scan-modal");
    const body = document.getElementById("quick-scan-modal-body");
    const sheetSec = document.getElementById("tab-sheet");
    if (!modal || !body) {
      if (typeof window.openManualBookModal === "function") window.openManualBookModal();
      return;
    }
    if (sheetSec && body.dataset.mounted !== "1") {
      const barcodeCard = sheetSec.querySelector(":scope > .card");
      if (barcodeCard) {
        body.appendChild(barcodeCard);
        body.dataset.mounted = "1";
      }
    }
    modal.classList.add("open");
    if (typeof window.loadBarcodeStatus === "function") window.loadBarcodeStatus();
  }

  const STATS_GROUPS = {
    calendar: new Set(["stats-calendar-sec", "stats-upcoming-sec", "stats-gaps-sec"]),
    dashboard: new Set(["stats-budget-sec", "yearly-recap-card"]),
  };

  function switchStatsSubtab(sub) {
    studio.statsSub = sub || "calendar";
    document.querySelectorAll("[data-stats-sub]").forEach(b => {
      b.classList.toggle("active", b.dataset.statsSub === studio.statsSub);
    });
    const allIds = new Set([...STATS_GROUPS.calendar, ...STATS_GROUPS.dashboard]);
    allIds.forEach(cid => {
      const el = document.getElementById(cid);
      if (!el) return;
      if (studio.statsSub === "all") el.style.display = "";
      else el.style.display = STATS_GROUPS[studio.statsSub]?.has(cid) ? "" : "none";
    });
    if (studio.statsSub === "calendar" || studio.statsSub === "all") {
      renderCurrentCalendar();
    }
  }

  // 包裝全域 jumpToSec，點擊快跳鈕時自動切到該卡片所屬的子分頁！
  function installJumpToSecWrapper() {
    if (typeof window.jumpToSec !== "function" || window.jumpToSec._v510Wrapped) return;
    const orig = window.jumpToSec;
    const wrapped = function (id) {
      Object.keys(SETTINGS_GROUPS).forEach(g => {
        if (SETTINGS_GROUPS[g].has(id)) switchSettingsSubtab(g);
      });
      Object.keys(STATS_GROUPS).forEach(g => {
        if (STATS_GROUPS[g].has(id)) switchStatsSubtab(g);
      });
      return orig(id);
    };
    wrapped._v510Wrapped = true;
    window.jumpToSec = wrapped;
  }

  function installCalendarWrapper() {
    if (typeof window.renderReleaseCalendar === "function" && !window._origRenderReleaseCalendar) {
      window._origRenderReleaseCalendar = window.renderReleaseCalendar;
      window.renderReleaseCalendar = function () {
        if (studio.calMode === "release") return window._origRenderReleaseCalendar();
        return renderCurrentCalendar();
      };
    }
  }

  function init() {
    installJumpToSecWrapper();
    installCalendarWrapper();
    loadShelfPrefsFromConfig();
    switchSettingsSubtab("appearance");
    switchStatsSubtab("calendar");

    // 關閉書架風格彈出選單（點擊空白處）
    document.addEventListener("click", (ev) => {
      const wrap = document.getElementById("shelf-style-dd-wrap");
      if (wrap && !wrap.contains(ev.target)) toggleShelfStylePopover(true);
    });

    // 若使用者從原快捷鍵或程式跳轉至 tab-doujin / tab-purchased / tab-sheet，也自動套用新外殼
    document.querySelectorAll(".tab-btn").forEach(btn => {
      btn.addEventListener("click", () => {
        const t = btn.dataset.tab;
        if (t === "bookshelf") {
          studio.libView = window.state?.shelfMode || "series";
          document.querySelectorAll("[data-lib-view]").forEach(b => b.classList.toggle("active", b.dataset.libView === studio.libView));
          applyShelfStyleClasses();
        } else if (t === "collection") {
          switchCollectionOuter("hub");
        } else if (t === "settings") {
          switchSettingsSubtab(studio.settingsSub || "appearance");
        } else if (t === "stats") {
          switchStatsSubtab(studio.statsSub || "calendar");
        }
      });
    });

    // 當 #eb-read-status 切換為「已讀」且完讀日期為空時，自動填入今天日期
    const ebRead = document.getElementById("eb-read-status");
    if (ebRead) {
      ebRead.addEventListener("change", () => {
        const finInp = document.getElementById("eb-finished-date");
        if (ebRead.value === "read" && finInp && !finInp.value) {
          finInp.value = todayStr();
        }
      });
    }
  }

  window.BTUxStudio = {
    init,
    loadShelfPrefsFromConfig,
    applyShelfStyleClasses,
    setShelfStylePref,
    toggleShelfStylePopover,
    switchLibraryView,
    switchWishlistView,
    renderWishlistBoard,
    setCalendarMode,
    renderCurrentCalendar,
    openCalendarDayModal,
    switchCollectionOuter,
    renderExhibitionPoster,
    exportExhibitionPng,
    setExhibitionYear(y) { studio.exhibitionYear = String(y); renderExhibitionPoster(); },
    switchSettingsSubtab,
    switchStatsSubtab,
    openQuickScanDrawer,
    parseFinishedDateJs,
  };

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    setTimeout(init, 0);
  }
})();
