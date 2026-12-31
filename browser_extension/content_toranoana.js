/**
 * BookTracker 同人追書伴侶 — Toranoana（虎之穴，含 R18 與一般站點）Content Script
 * 支援：商品詳情頁（/item/<id>/）、社團頁（/cot/circle/<id>/）、My Page 購買紀錄一鍵匯入
 */
(function () {
  if (window.__btToraInit) return;
  window.__btToraInit = true;

  const BT = window.BTCommon || {};
  const api = BT.api || ((path, method, body) => new Promise((resolve) => {
    chrome.runtime.sendMessage({ type: "api_call", path, method, body }, (res) => {
      resolve(res || { ok: false, error: "擴充套件無回應" });
    });
  }));
  const notifyActivity = BT.notifyActivity || (() => {
    try { chrome.runtime.sendMessage({ type: "store_activity" }); } catch (_) {}
  });
  notifyActivity();

  const esc = BT.esc || ((s) => String(s || "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c])));
  const textOf = BT.textOf || ((el) => (el ? String(el.textContent || "").replace(/\s+/g, " ").trim() : ""));
  const parseYen = BT.parseYen || ((raw) => { const m = String(raw || "").replace(/,/g, "").match(/(\d{2,6})/); return m ? parseInt(m[1], 10) : ""; });
  const parseDateJp = BT.parseDateJp || ((raw) => { const m = String(raw || "").match(/(20\d{2}|19\d{2})[\/\-年](\d{1,2})[\/\-月](\d{1,2})/); return m ? `${m[1]}-${String(m[2]).padStart(2, "0")}-${String(m[3]).padStart(2, "0")}` : ""; });
  const isCancelledStatus = BT.isCancelledStatus || ((raw) => /(?:キャンセル|注文取消|取消済|取消し|取り消し|返品|無効)/i.test(String(raw || "")));
  const cleanCircleName = BT.cleanCircleName || ((raw) => String(raw || "").trim());
  const isCommercialImprintName = BT.isCommercialImprintName || (() => false);
  function pickRealToraImg(container) {
    const imgs = container ? [...container.querySelectorAll("img")] : [];
    for (const img of imgs) {
      const src = img.getAttribute("data-lazy") || img.getAttribute("data-src") || img.getAttribute("src") || "";
      if (src && !src.includes("cdn-contents.toranoana.jp") && (src.includes("ecdnimg.toranoana.jp") || src.startsWith("http"))) {
        return src;
      }
    }
    const og = document.querySelector('meta[property="og:image"]');
    const ogUrl = og ? (og.getAttribute("content") || "") : "";
    return ogUrl && !ogUrl.includes("cdn-contents.toranoana.jp") ? ogUrl : "";
  }

  // ==================== 1. 商品詳情頁 (/item/<id>/) ====================
  async function handleDetailPage() {
    const titleEl = document.querySelector(".product-detail-desc h1.product-detail-desc-title") || document.querySelector("h1.product-detail-desc-title");
    const title = textOf(titleEl);
    if (!title) return;

    const pm = location.pathname.match(/\/item\/(\d+)/);
    const productId = pm ? pm[1] : "";
    const priceEl = document.querySelector(".pricearea li.pricearea__price.js-price-area") || document.querySelector(".pricearea__price");
    const price = priceEl ? (parseYen(priceEl.getAttribute("data-price") || textOf(priceEl))) : "";
    const coverUrl = pickRealToraImg(document.querySelector(".product-detail-image-main-item") || document.body);

    let circleName = "";
    let toraCircleId = "";
    let publisher = "";
    const authors = [];
    let releaseDate = "";
    let eventName = "";
    let genre = "";
    const isEbook = location.pathname.includes("/digi/");

    document.querySelectorAll("table.product-detail-spec-table tr").forEach((tr) => {
      const cells = tr.querySelectorAll("th, td");
      if (cells.length < 2) return;
      const th = textOf(cells[0]);
      const tdEl = cells[1];
      const td = textOf(tdEl);
      if (th.includes("サークル")) {
        const a = tdEl.querySelector('a[href*="/cot/circle/"]');
        circleName = cleanCircleName((a && a.getAttribute("data-view-circle-name")) || textOf(a) || td);
        toraCircleId = (a && a.getAttribute("data-view-circle-id")) || "";
        if (!toraCircleId && a) {
          const cm = String(a.getAttribute("href") || "").match(/\/cot\/circle\/(\d+)/);
          if (cm) toraCircleId = cm[1];
        }
      } else if (th.includes("出版社") || th.includes("メーカー") || th.includes("レーベル")) {
        const a = tdEl.querySelector("a");
        if (!publisher) publisher = cleanCircleName(textOf(a) || td);
      } else if (th.includes("作家")) {
        const links = [...tdEl.querySelectorAll('a[name="spec-actor"], a')].map(textOf).filter(Boolean);
        (links.length ? links : td.split(/[,、/\n]+/)).forEach((x) => {
          const s = x.trim();
          if (s && !authors.includes(s)) authors.push(s);
        });
      } else if (th.includes("発行日")) {
        releaseDate = parseDateJp(td);
      } else if (th.includes("初出イベント") || th.includes("イベント")) {
        eventName = td;
      } else if (th.includes("ジャンル")) {
        genre = td;
      }
    });

    const isCommercial = (!circleName && Boolean(publisher)) || isCommercialImprintName(circleName);
    const finalPub = publisher || (isCommercial ? circleName : "");
    const item = {
      store: isEbook ? "虎之穴(電子)" : "虎之穴",
      product_id: productId,
      title,
      circle_name: isCommercial ? "" : circleName,
      tora_circle_id: isCommercial ? "" : toraCircleId,
      publisher: finalPub,
      is_commercial: isCommercial,
      authors,
      price,
      release_date: releaseDate,
      event_name: eventName,
      genre,
      is_ebook: isEbook,
      url: location.href.split("#")[0],
      cover_url: coverUrl,
    };

    const match = await api("/api/doujin/match", "POST", item);
    if (!isCommercial) {
      api("/api/doujin/works/ingest", "POST", {
        source: "manual_browse",
        circles: circleName ? [{ circle_name: circleName, authors, tora_circle_id: toraCircleId }] : [],
        works: [item],
      });
    }

    const banner = document.createElement("div");
    let cls = "bt-ext-banner";
    let statusBadge = `<span class="bt-ext-pill new">📖 書庫尚無此書</span>`;
    if (!match || !match.ok) {
      statusBadge = `<span class="bt-ext-pill new">⚠️ 未連線本機 BookTracker</span>`;
    } else if (match.status === "purchased") {
      cls += " st-owned";
      statusBadge = `<span class="bt-ext-pill owned">✅ 書庫已購買</span>`;
    } else if (match.status === "wishlist") {
      cls += " st-wl";
      statusBadge = `<span class="bt-ext-pill wl">🛒 已在待購清單</span>`;
    } else if (match.any_owned_alert) {
      cls += " st-sig";
    }
    const scope = (match && match.match_scope) || "none";
    const aTitles = (match && match.artist_sample_titles) || [];
    const cTitles = (match && match.circle_sample_titles) || [];
    const sigTipLines = [];
    if (aTitles.length) sigTipLines.push("🎨 繪師已收：" + aTitles.slice(0, 5).join(" / "));
    if (cTitles.length) sigTipLines.push("🏢 社團已收：" + cTitles.slice(0, 5).join(" / "));
    const sigTip = sigTipLines.join("\n");
    let sigStyle = "";
    if (scope === "both") {
      sigStyle = "background:#dc2626;color:#fff;border:1px solid #fca5a5;";
    } else if (scope === "artist_only") {
      sigStyle = "background:#ea580c;color:#fff;border:1px solid #fdba74;";
    } else if (scope === "circle_only") {
      sigStyle = "background:#0284c7;color:#fff;border:1px solid #7dd3fc;";
    }
    const sigHtml = (match && match.any_owned_alert)
      ? `<span class="bt-ext-pill sig" style="${sigStyle}" title="${esc(sigTip)}">${esc(match.any_owned_reason)}</span>`
      : "";
    const sigDetailRow = (match && match.any_owned_alert && (aTitles.length || cTitles.length))
      ? `<div style="margin-top:4px;font-size:11.5px;color:#fef3c7;line-height:1.45;">
          ${aTitles.length ? `<div>🎨 <strong>繪師已收紀錄（${match.artist_owned_count || 0} 本・簽名 ${match.artist_signed_count || 0} 件）</strong>：${esc(aTitles.slice(0, 3).join(" ／ "))}</div>` : ""}
          ${cTitles.length ? `<div>🏢 <strong>社團已收紀錄（${match.circle_owned_count || 0} 本・簽名 ${match.circle_signed_count || 0} 本）</strong>：${esc(cTitles.slice(0, 3).join(" ／ "))}</div>` : ""}
        </div>`
      : "";
    const commOwnedCnt = Number((match && match.commercial_owned_count) || 0);
    const commHtml = commOwnedCnt > 0
      ? `<span class="bt-ext-pill owned" title="${esc((match.sample_commercial_titles || []).join(' / '))}">📚 已收商業作 ${commOwnedCnt} 本</span>`
      : "";

    banner.className = cls;
    banner.innerHTML = `
      <div class="bt-ext-row">
        <span class="bt-ext-title">📚 BookTracker</span>
        ${statusBadge}
        ${sigHtml}
        ${commHtml}
      </div>
      ${sigDetailRow}
      <div style="margin-top:4px;font-size:12px;color:#cbd5e1;">
        社團：<strong>${esc(circleName || "未標示")}</strong> ｜ 作家：${esc(authors.join(" / ") || "未標示")} ${releaseDate ? `｜ 發行日：${esc(releaseDate)}` : ""} ${price ? `｜ ¥${price}` : ""}
      </div>
      <div class="bt-ext-actions">
        <button type="button" class="bt-ext-btn green" data-dest="purchased">✅ 已購</button>
        <button type="button" class="bt-ext-btn blue" data-dest="physical">📦 實體待購</button>
        <button type="button" class="bt-ext-btn teal subtle" data-dest="ebook">📱 電子待購</button>
        ${circleName
          ? ((match && match.matched_circle)
            ? `<button type="button" class="bt-ext-btn slate subtle" data-act="save-circle" title="已收錄於同人社團（點擊可更新關聯）">✓ 社團已收錄</button>`
            : `<button type="button" class="bt-ext-btn amber" data-act="save-circle">📌 收錄社團</button>`)
          : ""}
        <span class="bt-ext-msg" style="font-size:12px;color:#fde68a;align-self:center;"></span>
      </div>
    `;

    banner.querySelectorAll("button[data-dest]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        btn.disabled = true;
        const msgEl = banner.querySelector(".bt-ext-msg");
        msgEl.textContent = "⏳ 寫入 BookTracker 中...";
        const dest = btn.dataset.dest;
        const res = await api("/api/doujin/import_orders", "POST", { destination: dest, items: [{ ...item, is_ebook: dest === "ebook" ? true : item.is_ebook }] });
        msgEl.textContent = (res && res.ok)
          ? `✅ 完成（新增 ${res.added}・略過重複 ${res.skipped}）`
          : `❌ ${(res && res.error) || "寫入失敗"}`;
        btn.disabled = false;
      });
    });

    const cBtn = banner.querySelector('button[data-act="save-circle"]');
    if (cBtn) {
      cBtn.addEventListener("click", async () => {
        cBtn.disabled = true;
        const msgEl = banner.querySelector(".bt-ext-msg");
        msgEl.textContent = "⏳ 正在收錄社團並同步試算表...";
        const res = await api("/api/doujin/circles", "POST", {
          circle_name: circleName,
          authors,
          tora_circle_id: toraCircleId,
          sync_sheet_now: true,
        });
        if (res && res.ok) {
          cBtn.className = "bt-ext-btn slate subtle";
          cBtn.textContent = "✓ 社團已收錄";
          msgEl.textContent = res.sheet_synced
            ? "✅ 已收錄社團↔作者並立即同步試算表！"
            : "✅ 已收錄本機社團表（尚未連線試算表或待同步）";
        } else {
          msgEl.textContent = `❌ ${(res && res.error) || "失敗"}`;
        }
        cBtn.disabled = false;
      });
    }

    const anchor = document.querySelector(".product-detail-desc") || titleEl.parentElement;
    if (anchor) anchor.insertAdjacentElement("beforebegin", banner);
  }

  // ==================== 2. 社團頁 (/cot/circle/<id>/) ====================
  function extractToraSingleCircleData() {
    const cm = location.pathname.match(/\/cot\/circle\/(\d+)/);
    const toraCircleId = cm ? cm[1] : "";
    const h1 = document.querySelector("h1.p-heading-01") || document.querySelector("h1");
    const circleName = cleanCircleName(textOf(h1).replace(/\s*の商品一覧.*$/, "").trim());
    if (!circleName) return null;

    const cards = [...document.querySelectorAll("ul.product-list-container > li.product-list-item.catalog-item-card")];
    const works = [];
    const cardEls = [];
    const authorsSet = new Set();

    cards.forEach((li) => {
      const a = li.querySelector('a[href*="/item/"]');
      if (!a) return;
      const pm = String(a.getAttribute("href") || "").match(/\/item\/(\d+)/);
      const pid = pm ? pm[1] : "";
      const title = textOf(li.querySelector(".product-list-title, h3")) || textOf(a);
      if (!title) return;
      const itemAuthors = [...li.querySelectorAll('a[name="product-list-actor"]')].map(textOf).filter(Boolean);
      itemAuthors.forEach((x) => authorsSet.add(x));
      works.push({
        store: "toranoana",
        product_id: pid,
        title,
        circle_name: circleName,
        tora_circle_id: toraCircleId,
        authors: itemAuthors,
        is_r18: Boolean(li.querySelector(".catalogMark18")),
        url: a.href,
        cover_url: pickRealToraImg(li),
      });
      cardEls.push(li);
    });

    const authors = [...authorsSet];
    const circleObj = {
      circle_name: circleName,
      authors,
      tora_circle_id: toraCircleId,
      last_crawled_at: new Date().toISOString().slice(0, 16).replace("T", " "),
    };
    return { h1, circleObj, works, cardEls };
  }

  async function handleCirclePage() {
    const parsed = extractToraSingleCircleData();
    if (!parsed) return;
    const { h1, circleObj, works, cardEls } = parsed;
    const { circle_name: circleName, tora_circle_id: toraCircleId, authors } = circleObj;

    if (!isCommercialImprintName(circleName)) {
      api("/api/doujin/works/ingest", "POST", {
        source: "manual_browse",
        circles: [circleObj],
        works,
      });
    }

    const cMatch = await api("/api/doujin/match", "POST", { circle_name: circleName, tora_circle_id: toraCircleId, authors });
    let matchedCfg = (cMatch && cMatch.matched_circle) || null;
    let isRegistered = Boolean(matchedCfg);
    let notifyOn = Boolean(matchedCfg && matchedCfg.notify_new_releases);
    const displayAuthors = (matchedCfg && Array.isArray(matchedCfg.authors) && matchedCfg.authors.length)
      ? matchedCfg.authors
      : authors;
    const notifyBtnText = () => notifyOn ? "🔔 新刊通知：開" : "🔕 新刊通知：關";

    const banner = document.createElement("div");
    banner.className = "bt-ext-banner" + (cMatch && cMatch.any_owned_alert ? " st-sig" : (isRegistered ? " st-owned" : ""));
    banner.innerHTML = `
      <div class="bt-ext-row">
        <span class="bt-ext-title">📚 BookTracker 虎之穴社團：${esc(circleName)}</span>
        ${isRegistered
          ? `<span class="bt-ext-pill owned" data-role="reg-badge">✅ 已收錄於同人社團</span>`
          : `<span class="bt-ext-pill new" data-role="reg-badge">🆕 尚未收錄</span>`}
        ${(cMatch && cMatch.creator_owned_count > 0)
          ? `<span class="bt-ext-pill sig">✍️ 已收藏此社團／作者作品共 ${cMatch.creator_owned_count} 本</span>`
          : `<span class="bt-ext-pill new">尚無此社團已購紀錄</span>`}
        <span style="font-size:12px;color:#93c5fd;">本頁作品 ${works.length} 筆</span>
      </div>
      <div style="margin-top:4px;font-size:12px;color:#cbd5e1;" data-role="circle-meta-line">
        繪師／作家：<strong>${esc(displayAuthors.join(" / ") || "未標示")}</strong>
        ${toraCircleId ? ` ｜ 虎之穴 ID：${esc(toraCircleId)}` : ""}
      </div>
      <div class="bt-ext-actions">
        <button type="button" class="bt-ext-btn green" data-act="save-circle-now">${isRegistered ? "🔄 更新社團" : "📌 收錄社團"}</button>
        <button type="button" class="bt-ext-btn purple subtle" data-act="toggle-edit">✏️ 編輯</button>
        <button type="button" class="bt-ext-btn ${notifyOn ? "amber" : "slate subtle"}" data-act="toggle-notify">${notifyBtnText()}</button>
        <span class="bt-ext-msg" style="font-size:12px;color:#fde68a;align-self:center;"></span>
      </div>
      <div class="bt-ext-edit-box" data-role="edit-box">
        <div class="bt-ext-edit-grid">
          <div class="bt-ext-field">
            <label>社團名稱</label>
            <input type="text" class="bt-ext-input" data-f="circle_name" value="${esc(circleName)}" />
          </div>
          <div class="bt-ext-field">
            <label>關聯繪師／作者（多位請用逗號分隔）</label>
            <input type="text" class="bt-ext-input" data-f="authors" value="${esc(displayAuthors.join(", "))}" placeholder="例：繪師A, 筆名B" />
          </div>
          <div class="bt-ext-field">
            <label>備註</label>
            <input type="text" class="bt-ext-input" data-f="note" value="${esc((matchedCfg && matchedCfg.note) || "")}" />
          </div>
        </div>
        <div class="bt-ext-actions">
          <button type="button" class="bt-ext-btn green" data-act="commit-edit">💾 儲存並同步</button>
          <button type="button" class="bt-ext-btn slate" data-act="cancel-edit">取消</button>
        </div>
      </div>
    `;

    const msgEl = banner.querySelector(".bt-ext-msg");
    const editBox = banner.querySelector('[data-role="edit-box"]');
    const markRegistered = () => {
      isRegistered = true;
      const b = banner.querySelector('[data-role="reg-badge"]');
      if (b) { b.className = "bt-ext-pill owned"; b.textContent = "✅ 已收錄於同人社團"; }
      const sBtn = banner.querySelector('[data-act="save-circle-now"]');
      if (sBtn) sBtn.textContent = "🔄 更新社團";
      if (!banner.classList.contains("st-sig")) banner.classList.add("st-owned");
    };

    banner.querySelector('[data-act="save-circle-now"]').addEventListener("click", async (e) => {
      const btn = e.currentTarget;
      btn.disabled = true;
      msgEl.textContent = "⏳ 正在寫入本機並排入背景同步試算表...";
      const res = await api("/api/doujin/circles", "POST", { ...circleObj, sync_sheet_now: true, async_sync: true });
      if (res && res.ok) {
        markRegistered();
        msgEl.textContent = res.sheet_synced
          ? `✅ 已收錄並立即同步試算表！（總計 ${res.total_circles || ""} 個社團）`
          : (res.queued_for_sync
            ? `✅ 已秒收錄本機並排入背景同步試算表！（總計 ${res.total_circles || ""} 個社團）`
            : "✅ 已收錄本機社團表（若需同步雲端請確認 GAS 連線）");
      } else {
        msgEl.textContent = `❌ ${(res && res.error) || "收錄失敗"}`;
      }
      btn.disabled = false;
    });

    banner.querySelector('[data-act="toggle-edit"]').addEventListener("click", () => {
      editBox.classList.toggle("open");
    });
    banner.querySelector('[data-act="cancel-edit"]').addEventListener("click", () => {
      editBox.classList.remove("open");
    });
    banner.querySelector('[data-act="commit-edit"]').addEventListener("click", async (e) => {
      const btn = e.currentTarget;
      const editedName = cleanCircleName(editBox.querySelector('[data-f="circle_name"]').value);
      if (!editedName) {
        msgEl.textContent = "⚠️ 社團名稱不可為空";
        return;
      }
      const editedAuthors = editBox.querySelector('[data-f="authors"]').value
        .split(/[,、/]+/)
        .map((x) => x.trim())
        .filter(Boolean);
      const payload = {
        id: (matchedCfg && matchedCfg.id) || "",
        circle_name: editedName,
        authors: editedAuthors,
        tora_circle_id: toraCircleId,
        note: editBox.querySelector('[data-f="note"]').value.trim(),
        manual_edit: true,
        sync_sheet_now: true,
      };
      btn.disabled = true;
      msgEl.textContent = "⏳ 正在儲存修改並同步試算表...";
      const res = await api("/api/doujin/circles", "POST", payload);
      if (res && res.ok) {
        markRegistered();
        editBox.classList.remove("open");
        const metaLine = banner.querySelector('[data-role="circle-meta-line"]');
        if (metaLine) {
          metaLine.innerHTML = `繪師／作家：<strong>${esc(editedAuthors.join(" / ") || "未標示")}</strong>${toraCircleId ? ` ｜ 虎之穴 ID：${esc(toraCircleId)}` : ""}`;
        }
        msgEl.textContent = res.sheet_synced
          ? "✅ 已儲存修改並立即同步試算表「同人社團」分頁！"
          : "✅ 已儲存本機社團設定";
      } else {
        msgEl.textContent = `❌ ${(res && res.error) || "儲存失敗"}`;
      }
      btn.disabled = false;
    });

    banner.querySelector('[data-act="toggle-notify"]').addEventListener("click", async (e) => {
      const btn = e.currentTarget;
      const nextState = !notifyOn;
      btn.disabled = true;
      msgEl.textContent = nextState ? "⏳ 開啟新刊通知並同步試算表..." : "⏳ 關閉新刊通知並同步試算表...";
      const res = await api("/api/doujin/circles", "POST", {
        action: "toggle_notify",
        id: (matchedCfg && matchedCfg.id) || "",
        circle_name: circleName,
        authors: displayAuthors,
        tora_circle_id: toraCircleId,
        notify_new_releases: nextState,
        sync_sheet_now: true,
      });
      if (res && res.ok) {
        notifyOn = nextState;
        markRegistered();
        btn.textContent = notifyBtnText();
        btn.className = "bt-ext-btn " + (notifyOn ? "amber" : "slate");
        msgEl.textContent = (notifyOn ? "🔔 已開啟此社團背景新刊偵測" : "🔕 已關閉此社團背景新刊偵測") + (res.sheet_synced ? "（已同步試算表）" : "");
      } else {
        msgEl.textContent = `❌ ${(res && res.error) || "切換失敗"}`;
      }
      btn.disabled = false;
    });

    if (h1) h1.insertAdjacentElement("afterend", banner);

    if (works.length) {
      await matchAndRenderToraOptionACards(works, cardEls);
    }
  }

  // ==================== 3. 虎之穴 My Page 購買紀錄頁 (/mypage/...) ====================
  function _normSimple(s) {
    return String(s || "").normalize("NFKC").toLowerCase().replace(/[\s　\-－_~～!！?？:：()（）\[\]【】「」『』/／・.。、,，]+/g, "");
  }

  async function detectAndOfferPurgeCancelled(banner, cancelledItems, validPidSet) {
    const filteredCancelled = cancelledItems.filter((it) => !(it.product_id && validPidSet.has(it.product_id)));
    if (!filteredCancelled.length) return;
    const validPids = [...validPidSet];

    let matched = [];
    let useLegacyFallback = false;
    const chk = await api("/api/doujin/purge_cancelled", "POST", {
      items: filteredCancelled,
      valid_product_ids: validPids,
      check_only: true,
    });
    if (chk && chk.ok && Array.isArray(chk.matched)) {
      matched = chk.matched;
    } else {
      useLegacyFallback = true;
      const cached = await api("/api/sheet/cached_state", "GET");
      if (cached && cached.ok && cached.state) {
        const wantPidSet = new Set(filteredCancelled.map((x) => x.product_id).filter(Boolean));
        const wantTitles = new Set(filteredCancelled.map((x) => _normSimple(x.title)).filter(Boolean));
        [["purchased", "purchased"], ["physical", "wishlist"], ["ebook", "ebook_wishlist"]].forEach(([stype, field]) => {
          (cached.state[field] || []).forEach((r) => {
            const u = String(r["連結"] || "");
            const pm = u.match(/\/item\/(\d+)/);
            const rPid = pm ? pm[1] : "";
            if (rPid && validPidSet.has(rPid)) return;
            const st = String(r["書店來源"] || "").toLowerCase();
            const isTora = u.toLowerCase().includes("toranoana") || st.includes("tora") || st.includes("虎");
            const hit = (rPid && wantPidSet.has(rPid)) || (isTora && wantTitles.has(_normSimple(r["書名"])));
            if (hit) {
              matched.push({
                sheet_type: stype,
                row_num: Number(r["_row"] || 0),
                record_id: String(r["系統ID"] || ""),
                book_key: String(r["辨識鍵"] || r["書名"] || ""),
                title: String(r["書名"] || ""),
                isbn: String(r["ISBN"] || ""),
                orig_date: String(r[stype === "purchased" ? "購買日期" : "出版日"] || ""),
                orig_price: r["優惠價"] ?? "",
                orig_note: String(r["備註"] || ""),
              });
            }
          });
        });
      }
    }

    if (!matched.length) return;
    const previewTitles = matched.slice(0, 4).map((m) => `《${m.title}》`).join("、") + (matched.length > 4 ? ` 等 ${matched.length} 本` : "");
    const box = document.createElement("div");
    box.style.cssText = "margin-top:8px;padding:8px 10px;border-radius:8px;border:1px solid rgba(248,113,113,0.65);background:rgba(127,29,29,0.35);";
    box.innerHTML = `
      <div style="font-size:12px;color:#fecaca;font-weight:700;margin-bottom:6px;">
        ⚠️ 偵測到其中 <strong>${matched.length} 本取消（キャンセル）商品</strong> 先前已存在於你的書單內：${esc(previewTitles)}
      </div>
      <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;">
        <button type="button" class="bt-ext-btn" style="background:#dc2626;color:#fff;border-color:#f87171;" id="bt-tora-purge-cancelled">
          🗑️ 一鍵從書單剔除這 ${matched.length} 筆誤匯取消書
        </button>
        <span class="bt-purge-msg" style="font-size:12px;color:#fde68a;">（刪除前會自動寫入 BookTracker「♻️ 操作還原中心」可供救回）</span>
      </div>
    `;
    banner.appendChild(box);

    box.querySelector("#bt-tora-purge-cancelled").addEventListener("click", async (e) => {
      const listTxt = matched.map((m, i) => `${i + 1}. ${m.title}`).join("\n");
      if (!window.confirm(`確定要從 Google 試算表與本機書單剔除以下 ${matched.length} 筆取消（キャンセル）書籍嗎？\n\n${listTxt}\n\n（系統會自動於 BookTracker 還原中心保留 23 欄還原點）`)) {
        return;
      }
      const btn = e.currentTarget;
      const msg = box.querySelector(".bt-purge-msg");
      btn.disabled = true;
      msg.textContent = "⏳ 正在從試算表與本機書單精準剔除...";
      let deleted = 0;
      let errMsg = "";
      if (!useLegacyFallback) {
        const res = await api("/api/doujin/purge_cancelled", "POST", {
          items: filteredCancelled,
          valid_product_ids: validPids,
          check_only: false,
        });
        if (res && res.ok) deleted = Number(res.deleted || 0);
        else errMsg = (res && res.error) || "剔除失敗";
      } else {
        for (const m of matched) {
          const r = await api("/api/sheet/delete_book", "POST", {
            sheet_type: m.sheet_type,
            book_key: m.book_key,
            title: m.title,
            isbn: m.isbn,
            row_num: m.row_num,
            orig_date: m.orig_date,
            orig_price: m.orig_price,
            orig_note: m.orig_note,
          });
          if (r && r.ok) deleted += 1;
          else if (!errMsg) errMsg = (r && r.error) || "部分刪除失敗";
        }
      }
      if (!errMsg) {
        box.style.borderColor = "rgba(74,222,128,0.6)";
        box.style.background = "rgba(20,83,45,0.35)";
        box.innerHTML = `<div style="font-size:12px;color:#bbf7d0;font-weight:700;">✅ 已從書單精準剔除 ${deleted} 筆取消（キャンセル）書籍！（可隨時至 BookTracker「♻️ 操作還原中心」檢視或救回）</div>`;
      } else {
        msg.textContent = `❌ ${errMsg}（已成功剔除 ${deleted} 筆）`;
        btn.disabled = false;
      }
    });
  }

  function handleMyPageHistory() {
    const links = [...document.querySelectorAll('a[href*="/item/"]')];
    const seen = new Set();
    const orders = [];
    const cancelledItems = [];
    let skippedCancelled = 0;
    links.forEach((a) => {
      const pm = String(a.getAttribute("href") || "").match(/\/item\/(\d+)/);
      const pid = pm ? pm[1] : "";
      const t = textOf(a);
      if (!pid || !t || t.length < 2 || seen.has(pid)) return;
      seen.add(pid);
      const row = a.closest("tr, li, .order-item, .mypage-item, div");
      const rowTxt = textOf(row);
      const rowWithoutTitle = rowTxt.replace(t, "");
      const orderBox = a.closest(".order-box, .order-detail, .history-box, section, table");
      const statusEl = (row && row.querySelector(".status, .order-status, .cancel, [class*='status'], [class*='cancel']"))
        || (orderBox && orderBox.querySelector(".order-status, .status-label, [class*='order-status']"));
      let cancelled = Boolean(statusEl && isCancelledStatus(textOf(statusEl))) || isCancelledStatus(rowWithoutTitle);
      if (!cancelled && orderBox) {
        orderBox.querySelectorAll("tr").forEach((tr) => {
          const th = textOf(tr.querySelector("th"));
          const td = textOf(tr.querySelector("td"));
          if ((th.includes("状況") || th.includes("ステータス") || th.includes("状態")) && isCancelledStatus(td)) {
            cancelled = true;
          }
        });
      }
      const circleEl = row ? row.querySelector('a[href*="/cot/circle/"]') : null;
      if (cancelled) {
        skippedCancelled += 1;
        cancelledItems.push({
          store: "虎之穴",
          product_id: pid,
          title: t,
          circle_name: textOf(circleEl),
          url: a.href,
        });
        return;
      }
      orders.push({
        store: "虎之穴",
        product_id: pid,
        title: t,
        circle_name: textOf(circleEl),
        price: parseYen(rowTxt),
        order_date: parseDateJp(rowTxt),
        url: a.href,
        cover_url: pickRealToraImg(row),
      });
    });
    if (!orders.length && !skippedCancelled) return;
    const validPidSet = new Set(orders.map((o) => o.product_id).filter(Boolean));
    const banner = document.createElement("div");
    banner.className = "bt-ext-banner st-wl";
    const skipBadge = skippedCancelled > 0
      ? `<span class="bt-ext-pill" style="background:rgba(239,68,68,0.22);color:#fca5a5;border:1px solid rgba(239,68,68,0.45);">🚫 已自動排除 ${skippedCancelled} 本取消／キャンセル</span>`
      : "";
    const main = document.querySelector("main, #contents, .mypage-main") || document.body;
    if (!orders.length) {
      banner.innerHTML = `
        <div class="bt-ext-row">
          <span class="bt-ext-title">📚 BookTracker 虎之穴購買紀錄偵測</span>
          ${skipBadge}
          <span style="font-size:12px;color:#cbd5e1;">本頁無有效未取消書籍需匯入</span>
        </div>
      `;
      main.insertAdjacentElement("afterbegin", banner);
      detectAndOfferPurgeCancelled(banner, cancelledItems, validPidSet);
      return;
    }
    banner.innerHTML = `
      <div class="bt-ext-row">
        <span class="bt-ext-title">📚 BookTracker 虎之穴購買紀錄偵測</span>
        <span class="bt-ext-pill wl">本頁共解析到 ${orders.length} 本有效已購書籍</span>
        ${skipBadge}
      </div>
      <div class="bt-ext-actions">
        <button type="button" class="bt-ext-btn green" id="bt-tora-import-hist">📥 一鍵匯入本頁 ${orders.length} 本至「已購買清單(新)」</button>
        <span class="bt-ext-msg" style="font-size:12px;color:#fde68a;align-self:center;">（自動排除取消單、去重並同步社團與封面）</span>
      </div>
    `;
    banner.querySelector("#bt-tora-import-hist").addEventListener("click", async (e) => {
      const btn = e.currentTarget;
      const msg = banner.querySelector(".bt-ext-msg");
      btn.disabled = true;
      msg.textContent = "⏳ 正在匯入至 BookTracker...";
      const res = await api("/api/doujin/import_orders", "POST", { destination: "purchased", items: orders });
      msg.textContent = (res && res.ok)
        ? `✅ 匯入完成！新增 ${res.added} 本（略過重複 ${res.skipped} 本）`
        : `❌ ${(res && res.error) || "失敗"}`;
      btn.disabled = false;
    });
    main.insertAdjacentElement("afterbegin", banner);
    detectAndOfferPurgeCancelled(banner, cancelledItems, validPidSet);
  }

  // ==================== 4. 供 Popup 一鍵呼叫：收錄目前分頁社團 ====================
  chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
    if (!msg || msg.type !== "capture_current_page_circles") return;
    (async () => {
      try {
        const pathNow = location.pathname;
        if (/\/cot\/circle\/\d+/.test(pathNow)) {
          const parsed = extractToraSingleCircleData();
          if (!parsed) {
            sendResponse({ ok: false, error: "無法解析本頁虎之穴社團資訊" });
            return;
          }
          const res = await api("/api/doujin/circles", "POST", { ...parsed.circleObj, sync_sheet_now: true });
          sendResponse({
            ok: Boolean(res && res.ok),
            mode: "single_circle",
            count: 1,
            added: (res && res.added) || 0,
            updated: (res && res.updated) || 0,
            total_circles: (res && res.total_circles) || 0,
            sheet_synced: Boolean(res && res.sheet_synced),
            summary: `虎之穴社團《${parsed.circleObj.circle_name}》`,
            error: (res && res.error) || "",
          });
          return;
        }
        // 商品詳情頁或任何含社團連結的列表頁：收集所有 /cot/circle/<id> 社團
        const seen = new Set();
        const circles = [];
        document.querySelectorAll('a[href*="/cot/circle/"]').forEach((a) => {
          const cm = String(a.getAttribute("href") || "").match(/\/cot\/circle\/(\d+)/);
          const cid = cm ? cm[1] : (a.getAttribute("data-view-circle-id") || "");
          const name = cleanCircleName(a.getAttribute("data-view-circle-name") || textOf(a));
          if (!cid || !name || seen.has(cid) || isCommercialImprintName(name)) return;
          seen.add(cid);
          circles.push({ circle_name: name, tora_circle_id: cid });
        });
        if (!circles.length) {
          sendResponse({ ok: false, error: "本頁找不到虎之穴社團資訊，請切到社團頁或同人商品頁" });
          return;
        }
        const res = await api("/api/doujin/works/ingest", "POST", {
          source: "manual_browse",
          sync_sheet_now: true,
          circles,
          works: [],
        });
        sendResponse({
          ok: Boolean(res && res.ok),
          mode: circles.length === 1 ? "single_circle" : "page_circles",
          count: circles.length,
          added: (res && res.circles_added) || 0,
          updated: (res && res.circles_updated) || 0,
          total_circles: (res && res.total_circles) || 0,
          sheet_synced: Boolean(res && res.sheet_synced),
          summary: circles.length === 1 ? `虎之穴社團《${circles[0].circle_name}》` : `本頁共 ${circles.length} 個虎之穴社團`,
          error: (res && res.error) || "",
        });
      } catch (err) {
        sendResponse({ ok: false, error: String(err && err.message || err) });
      }
    })();
    return true;
  });

  // ==================== 2.5 v5.0.2 方案 A：虎之穴多本列表頁／繪師頁批次小字標記 ====================
  function extractToraAuthorExtIdsFromCard(cardEl) {
    const out = [];
    const seen = new Set();
    cardEl.querySelectorAll('a[name="product-list-actor"], a[href*="/cot/author/"], a[href*="/author/"]').forEach((a) => {
      const href = String(a.getAttribute("href") || "");
      const label = cleanAuthorName(a.getAttribute("title") || textOf(a));
      let extId = "";
      const mId = href.match(/\/author\/([^/?#]+)/i);
      if (mId) extId = "id:" + decodeURIComponent(mId[1]);
      else if (label) extId = "name:" + label.toLowerCase();
      if (extId && !seen.has(extId)) {
        seen.add(extId);
        out.push({ platform: "toranoana", external_id: extId, display_label: label, profile_url: a.href || "" });
      }
    });
    return out;
  }

  function renderOptionAToraCardSlot(cardEl, r, isCommercial) {
    if (!cardEl || !r) return;
    const oldSlot = cardEl.querySelector(":scope > .bt-card-slot");
    if (oldSlot) oldSlot.remove();

    const pills = [];
    const aCnt = Number(r.artist_owned_count || 0);
    const aSig = Number(r.artist_signed_count || 0);
    const cCnt = isCommercial ? 0 : Number(r.circle_owned_count || 0);
    const cSig = isCommercial ? 0 : Number(r.circle_signed_count || 0);
    const aTitles = (r.artist_sample_titles || []).slice(0, 5);
    const cTitles = (r.circle_sample_titles || []).slice(0, 5);

    if (r.status === "purchased") {
      pills.push(`<span class="bt-c-pill owned" title="書庫已購買本書">✅ 已購</span>`);
    } else if (r.status === "wishlist") {
      pills.push(`<span class="bt-c-pill wl" title="本書已在待購清單">🛒 待購</span>`);
    }
    if (aCnt > 0 || aSig > 0) {
      const tip = `🎨 本頁繪師已收 ${aCnt} 本（含簽名 ${aSig} 件）` + (aTitles.length ? `\n${aTitles.join("\n")}` : "");
      if (aSig > 0) {
        pills.push(`<span class="bt-c-pill artist-sig" title="${esc(tip)}">繪:${aCnt || aSig} ✍${aSig}</span>`);
      } else {
        pills.push(`<span class="bt-c-pill artist" title="${esc(tip)}">繪:${aCnt}</span>`);
      }
    }
    if (cCnt > 0) {
      const tip = `🏢 此社團已收 ${cCnt} 本` + (cSig > 0 ? `（含簽名 ${cSig} 本）` : "") + (cTitles.length ? `\n${cTitles.join("\n")}` : "");
      pills.push(`<span class="bt-c-pill circle" title="${esc(tip)}">社:${cCnt}</span>`);
    }
    if (!pills.length) return;
    cardEl.insertAdjacentHTML("beforeend", `<div class="bt-card-slot">${pills.join("")}</div>`);
  }

  async function matchAndRenderToraOptionACards(items, cardEls) {
    const CHUNK = 100;
    for (let start = 0; start < items.length; start += CHUNK) {
      const subItems = items.slice(start, start + CHUNK);
      const subCards = cardEls.slice(start, start + CHUNK);
      const batch = await api("/api/doujin/match", "POST", { items: subItems });
      if (batch && batch.ok && Array.isArray(batch.results)) {
        batch.results.forEach((r, idx) => {
          const el = subCards[idx];
          const it = subItems[idx];
          if (el && r) renderOptionAToraCardSlot(el, r, Boolean(it && it.is_commercial));
        });
      }
    }
  }

  function scanUnmatchedToraListCards() {
    const candidates = [
      ...document.querySelectorAll("ul.product-list-container > li.product-list-item, li.catalog-item-card, .product-list-item"),
    ];
    const items = [];
    const cardEls = [];
    candidates.forEach((el) => {
      if (el.getAttribute("data-bt-matched") === "1") return;
      const a = el.querySelector('a[href*="/item/"]');
      if (!a) return;
      const pm = String(a.getAttribute("href") || "").match(/\/item\/(\d+)/);
      const pid = pm ? pm[1] : "";
      if (!pid) return;
      el.setAttribute("data-bt-matched", "1");

      const title = textOf(el.querySelector(".product-list-title, h3")) || textOf(a);
      const cirA = el.querySelector('a[href*="/cot/circle/"], a[name="product-list-circle"]');
      let toraCircleId = "";
      let circleName = "";
      if (cirA) {
        const cm = String(cirA.getAttribute("href") || "").match(/\/cot\/circle\/(\d+)/);
        if (cm) toraCircleId = cm[1];
        circleName = cleanCircleName(cirA.getAttribute("data-view-circle-name") || textOf(cirA));
      }
      const isCommercial = Boolean(circleName && isCommercialImprintName(circleName));
      const authExtIds = extractToraAuthorExtIdsFromCard(el);
      const authors = [];
      authExtIds.forEach((ex) => {
        if (ex.display_label && !authors.includes(ex.display_label)) authors.push(ex.display_label);
      });

      items.push({
        store: "toranoana",
        product_id: pid,
        title: title || "",
        circle_name: isCommercial ? "" : circleName,
        tora_circle_id: isCommercial ? "" : toraCircleId,
        is_commercial: isCommercial,
        authors,
        author_external_ids: authExtIds,
        url: a.href,
      });
      cardEls.push(el);
    });
    return { items, cardEls };
  }

  async function handleToraListGridPage() {
    if (/\/(cart|order|checkout|login|register)/i.test(location.pathname)) return;
    // 若位於虎之穴繪師頁 (/cot/author/...)，自動綁定外部站點 ID
    const mAu = location.pathname.match(/\/cot\/author\/([^/?#]+)/i);
    if (mAu) {
      const h1 = document.querySelector("h1.p-heading-01") || document.querySelector("h1");
      const auName = cleanAuthorName(textOf(h1).replace(/\s*の商品一覧.*$/, "").trim());
      const extId = "id:" + decodeURIComponent(mAu[1]);
      if (auName) {
        api("/api/persons/external_ids", "POST", {
          artist_name: auName,
          platform: "toranoana",
          external_id: extId,
          profile_url: location.href.split("#")[0],
          display_label: auName,
          auto_create_person: false,
        });
      }
    }

    const runScan = async () => {
      const { items, cardEls } = scanUnmatchedToraListCards();
      if (items.length) {
        await matchAndRenderToraOptionACards(items, cardEls);
      }
    };
    await runScan();

    let obsTimer = null;
    const obs = new MutationObserver(() => {
      if (obsTimer) clearTimeout(obsTimer);
      obsTimer = setTimeout(() => { runScan(); }, 300);
    });
    obs.observe(document.body, { childList: true, subtree: true });
  }

  const p = location.pathname;
  if (/\/item\/\d+/.test(p)) handleDetailPage();
  else if (/\/cot\/circle\/\d+/.test(p)) handleCirclePage();
  else if (p.includes("/mypage/")) handleMyPageHistory();
  else handleToraListGridPage();
})();
