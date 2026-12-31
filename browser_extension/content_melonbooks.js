/**
 * BookTracker 同人追書伴侶 — Melonbooks（哈密瓜書店）Content Script
 * 支援：商品詳情頁（含 R18）、社團頁、通常注文履歴／DL購入履歴一鍵匯入、關注社團／作者匯入
 */
(function () {
  if (window.__btMelonInit) return;
  window.__btMelonInit = true;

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
  const cleanAuthorName = BT.cleanAuthorName || ((raw) => String(raw || "").trim());
  const isCommercialImprintName = BT.isCommercialImprintName || (() => false);
  const cleanMelonCoverUrl = BT.cleanMelonCoverUrl || ((u) => String(u || "").trim());

  function parseDetailDoc(doc) {
    let circleName = "";
    let melonCircleId = "";
    let publisher = "";
    let labelName = "";
    const authors = [];
    let releaseDate = parseDateJp(textOf(doc.querySelector(".product-info__release-date")));
    let eventName = "";
    let genre = "";
    const bodyTxt = textOf(doc.body);
    const title = textOf(doc.querySelector(".item-header h1.page-header") || doc.querySelector("h1.page-header"));
    let isEbook = title.includes("【電子") || bodyTxt.includes("電子書籍");

    // 嚴格看連結路徑：只有 circle_id= 才是同人社團，maker_id= 是商業出版社！
    const headerLink = doc.querySelector(".item-header p.author-name a[href]");
    if (headerLink) {
      const href = String(headerLink.getAttribute("href") || "");
      const txt = cleanCircleName(textOf(headerLink));
      if (href.includes("circle_id=")) {
        circleName = txt;
        const cm = href.match(/circle_id=(\d+)/);
        if (cm) melonCircleId = cm[1];
      } else if (href.includes("maker_id=")) {
        publisher = txt;
      }
    }

    doc.querySelectorAll(".table-wrapper table tr").forEach((tr) => {
      const th = textOf(tr.querySelector("th"));
      const tdEl = tr.querySelector("td");
      const td = textOf(tdEl);
      if (!th || !td) return;
      if (th.includes("サークル名")) {
        const a = tdEl && tdEl.querySelector('a[href*="circle_id="]');
        circleName = cleanCircleName(textOf(a) || td);
        if (a && !melonCircleId) {
          const cm = String(a.getAttribute("href") || "").match(/circle_id=(\d+)/);
          if (cm) melonCircleId = cm[1];
        }
      } else if (th.includes("出版社")) {
        const a = tdEl && tdEl.querySelector("a");
        publisher = cleanCircleName(textOf(a) || td);
      } else if (th.includes("レーベル")) {
        const a = tdEl && tdEl.querySelector('a[href*="label_id="], a[href*="maker_id="], a');
        labelName = cleanCircleName(textOf(a) || td);
      } else if (th.includes("作家名")) {
        const links = tdEl ? [...tdEl.querySelectorAll("a")].map(textOf).filter(Boolean) : [];
        (links.length ? links : td.split(/[,、/\n]+/)).forEach((a) => {
          const x = a.trim();
          if (x && !authors.includes(x)) authors.push(x);
        });
      } else if (th.includes("発行日") && !releaseDate) releaseDate = parseDateJp(td);
      else if (th.includes("イベント")) eventName = td;
      else if (th.includes("ジャンル")) genre = td;
      else if (th.includes("版型") || th.includes("メディア") || th.includes("作品種別")) {
        if (td.includes("電子") || td.includes("DL") || td.includes("PDF")) isEbook = true;
      }
    });

    const isCommercial = (!circleName && Boolean(publisher || labelName)) || isCommercialImprintName(circleName);
    const finalPub = publisher || (isCommercial ? (labelName || circleName) : "");
    const imgEl = doc.querySelector(".item-img .slider figure.slick-slide a img")
      || doc.querySelector(".item-img img")
      || doc.querySelector('meta[property="og:image"]');
    const rawCover = imgEl ? (imgEl.getAttribute("src") || imgEl.getAttribute("content") || "") : "";
    const coverUrl = cleanMelonCoverUrl(rawCover);
    const price = parseYen(textOf(doc.querySelector(".price .price--value")));

    return {
      title,
      circle_name: isCommercial ? "" : circleName,
      melon_circle_id: isCommercial ? "" : melonCircleId,
      publisher: finalPub,
      label_name: labelName,
      is_commercial: isCommercial,
      authors,
      release_date: releaseDate,
      event_name: eventName,
      genre,
      is_ebook: isEbook,
      price,
      cover_url: coverUrl,
    };
  }

  // ==================== 1. 商品詳情頁 (/detail/detail.php) ====================
  async function handleDetailPage() {
    const titleEl = document.querySelector(".item-header h1.page-header") || document.querySelector("h1.page-header");
    const title = textOf(titleEl);
    if (!title) return;

    const pidMatch = location.search.match(/product_id=(\d+)/);
    const productId = pidMatch ? pidMatch[1] : "";
    const meta = parseDetailDoc(document);
    const circleName = meta.circle_name;
    const melonCircleId = meta.melon_circle_id;
    const publisher = meta.publisher;
    const isCommercial = meta.is_commercial;
    const authors = meta.authors;
    const releaseDate = meta.release_date;
    const isEbook = location.href.includes("category_id=79") || meta.is_ebook;
    const price = meta.price;
    const coverUrl = meta.cover_url;

    const item = {
      store: "Melonbooks",
      product_id: productId,
      title,
      circle_name: circleName,
      melon_circle_id: melonCircleId,
      publisher,
      is_commercial: isCommercial,
      authors,
      price,
      release_date: releaseDate,
      event_name: meta.event_name,
      genre: meta.genre,
      is_ebook: isEbook,
      url: location.href.split("#")[0],
      cover_url: coverUrl,
    };

    const match = await api("/api/doujin/match", "POST", item);
    // 僅真正的同人社團（非商業出版社）才寫入社團對應快取
    if (!isCommercial) {
      api("/api/doujin/works/ingest", "POST", {
        source: "manual_browse",
        circles: circleName ? [{ circle_name: circleName, authors, melon_circle_id: melonCircleId }] : [],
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

    const originDesc = isCommercial
      ? `出版社（商業誌）：<strong>${esc(publisher || "未標示")}</strong>`
      : `社團（同人誌）：<strong>${esc(circleName || "未標示")}</strong>`;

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
        ${originDesc} ｜ 作者：${esc(authors.join(" / ") || "未標示")} ${releaseDate ? `｜ 發行日：${esc(releaseDate)}` : ""} ${price ? `｜ ¥${price}` : ""}
      </div>
      <div class="bt-ext-actions">
        <button type="button" class="bt-ext-btn green" data-dest="purchased">✅ 已購</button>
        <button type="button" class="bt-ext-btn blue" data-dest="physical">📦 實體待購</button>
        <button type="button" class="bt-ext-btn teal subtle" data-dest="ebook">📱 電子待購</button>
        ${(circleName && !isCommercial)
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
          melon_circle_id: melonCircleId,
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

    const anchor = document.querySelector(".item-header") || titleEl.parentElement;
    if (anchor) anchor.insertAdjacentElement("afterend", banner);
  }

  // ==================== 2. 社團頁 (/circle/index.php) ====================
  function extractSingleCirclePageData() {
    const cidMatch = location.search.match(/circle_id=(\d+)/);
    const melonCircleId = cidMatch ? cidMatch[1] : "";
    const h1 = document.querySelector("h1.page-header.exception") || document.querySelector("h1.page-header");
    const circleName = cleanCircleName(textOf(h1));
    if (!circleName) return null;

    const authors = [];
    let pixivUrl = "";
    let twitterUrl = "";
    let siteUrl = "";
    // 嚴格限定在 #circle-profile 表格內抓取（避免誤抓 .item-share 的 twitter.com/intent/tweet 分享鈕）
    const profileRows = document.querySelectorAll("#circle-profile table tr, .table-wrapper table tr");
    profileRows.forEach((tr) => {
      const th = textOf(tr.querySelector("th"));
      const tdEl = tr.querySelector("td");
      const td = textOf(tdEl);
      if (!th) return;
      if (th.includes("ペンネーム") || th.includes("作家")) {
        const rawList = td.split(/[,、/\n]+/);
        rawList.forEach((x) => {
          const s = cleanAuthorName(x);
          if (s && !authors.includes(s)) authors.push(s);
        });
      }
      if (tdEl) {
        tdEl.querySelectorAll("a[href]").forEach((a) => {
          const h = String(a.href || "").trim();
          if (!h || h.includes("/intent/tweet") || h.includes("sharer.php")) return;
          if (h.includes("pixiv.net") && !pixivUrl) pixivUrl = h;
          else if ((h.includes("twitter.com") || h.includes("x.com")) && !twitterUrl) twitterUrl = h;
          else if ((th.includes("ホームページ") || th.includes("HP")) && h.startsWith("http") && !siteUrl) siteUrl = h;
        });
      }
    });

    // 若社團資料表未寫ペンネーム，備援從本頁作品卡片的作家連結反推
    if (!authors.length) {
      document.querySelectorAll('#circle-works a[href*="text_type=author"], .item-list a[href*="text_type=author"]').forEach((a) => {
        const s = cleanAuthorName(textOf(a));
        if (s && !authors.includes(s) && authors.length < 6) authors.push(s);
      });
    }

    const cards = [...document.querySelectorAll('.item-list.covor-list li[class*="product_"], .item-list li')];
    const works = [];
    const cardEls = [];
    cards.forEach((li) => {
      const a = li.querySelector('a[href*="product_id="]');
      if (!a) return;
      const pm = String(a.getAttribute("href") || "").match(/product_id=(\d+)/);
      const pid = pm ? pm[1] : "";
      const t = textOf(li.querySelector(".item-name, .product_title, p.title")) || textOf(a);
      if (!t) return;
      const img = li.querySelector("img");
      works.push({
        store: "melonbooks",
        product_id: pid,
        title: t,
        circle_name: circleName,
        melon_circle_id: melonCircleId,
        authors,
        url: pid ? `https://www.melonbooks.co.jp/detail/detail.php?product_id=${pid}` : a.href,
        cover_url: img ? cleanMelonCoverUrl(img.getAttribute("data-src") || img.getAttribute("src") || "") : "",
      });
      cardEls.push(li);
    });

    const circleObj = {
      circle_name: circleName,
      authors,
      melon_circle_id: melonCircleId,
      pixiv_url: pixivUrl,
      twitter_url: twitterUrl,
      site_url: siteUrl,
      last_crawled_at: new Date().toISOString().slice(0, 16).replace("T", " "),
    };
    return { h1, circleObj, works, cardEls };
  }

  async function handleCirclePage() {
    const parsed = extractSingleCirclePageData();
    if (!parsed) return;
    const { h1, circleObj, works, cardEls } = parsed;
    const { circle_name: circleName, melon_circle_id: melonCircleId, authors } = circleObj;

    // 背景自動收錄（後端已有 20 秒防抖自動同步回試算表）
    if (!isCommercialImprintName(circleName)) {
      api("/api/doujin/works/ingest", "POST", { source: "manual_browse", circles: [circleObj], works });
    }

    const cMatch = await api("/api/doujin/match", "POST", { circle_name: circleName, melon_circle_id: melonCircleId, authors });
    let matchedCfg = (cMatch && cMatch.matched_circle) || null;
    let isRegistered = Boolean(matchedCfg);
    let notifyOn = Boolean(matchedCfg && matchedCfg.notify_new_releases);

    const banner = document.createElement("div");
    banner.className = "bt-ext-banner" + (cMatch && cMatch.any_owned_alert ? " st-sig" : (isRegistered ? " st-owned" : ""));
    const displayAuthors = (matchedCfg && Array.isArray(matchedCfg.authors) && matchedCfg.authors.length)
      ? matchedCfg.authors
      : authors;
    const regBadgeHtml = () => isRegistered
      ? `<span class="bt-ext-pill owned" data-role="reg-badge">✅ 已收錄於同人社團</span>`
      : `<span class="bt-ext-pill new" data-role="reg-badge">🆕 尚未收錄</span>`;
    const notifyBtnText = () => notifyOn ? "🔔 新刊通知：開" : "🔕 新刊通知：關";

    banner.innerHTML = `
      <div class="bt-ext-row">
        <span class="bt-ext-title">📚 BookTracker 社團偵測：${esc(circleName)}</span>
        ${regBadgeHtml()}
        ${(cMatch && cMatch.creator_owned_count > 0)
          ? `<span class="bt-ext-pill sig">✍️ 已收藏此社團／作者作品共 ${cMatch.creator_owned_count} 本</span>`
          : `<span class="bt-ext-pill new">尚無此社團已購紀錄</span>`}
        <span style="font-size:12px;color:#93c5fd;">本頁作品 ${works.length} 筆</span>
      </div>
      <div style="margin-top:4px;font-size:12px;color:#cbd5e1;" data-role="circle-meta-line">
        繪師／作者：<strong>${esc(displayAuthors.join(" / ") || "未標示")}</strong>
        ${melonCircleId ? ` ｜ 哈密瓜 ID：${esc(melonCircleId)}` : ""}
        ${circleObj.pixiv_url ? ` ｜ Pixiv ✓` : ""}
        ${circleObj.twitter_url ? ` ｜ X ✓` : ""}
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
            <label>Pixiv 網址</label>
            <input type="text" class="bt-ext-input" data-f="pixiv_url" value="${esc((matchedCfg && matchedCfg.pixiv_url) || circleObj.pixiv_url || "")}" />
          </div>
          <div class="bt-ext-field">
            <label>X (Twitter) 網址</label>
            <input type="text" class="bt-ext-input" data-f="twitter_url" value="${esc((matchedCfg && matchedCfg.twitter_url) || circleObj.twitter_url || "")}" />
          </div>
          <div class="bt-ext-field">
            <label>社團官網</label>
            <input type="text" class="bt-ext-input" data-f="site_url" value="${esc((matchedCfg && matchedCfg.site_url) || circleObj.site_url || "")}" />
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
        melon_circle_id: melonCircleId,
        pixiv_url: editBox.querySelector('[data-f="pixiv_url"]').value.trim(),
        twitter_url: editBox.querySelector('[data-f="twitter_url"]').value.trim(),
        site_url: editBox.querySelector('[data-f="site_url"]').value.trim(),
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
          metaLine.innerHTML = `繪師／作者：<strong>${esc(editedAuthors.join(" / ") || "未標示")}</strong>${melonCircleId ? ` ｜ 哈密瓜 ID：${esc(melonCircleId)}` : ""}`;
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
        melon_circle_id: melonCircleId,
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

    const itemPageAnchor = document.querySelector(".item-page");
    if (itemPageAnchor) itemPageAnchor.insertAdjacentElement("afterend", banner);
    else if (h1) h1.insertAdjacentElement("afterend", banner);

    if (works.length) {
      await matchAndRenderOptionACards(works, cardEls);
    }
  }

  // ==================== 2.1 v5.0.2 方案 A：多本列表頁共用批次唯讀比對與小字標記 ====================
  function extractMelonAuthorExtIdsFromCard(cardEl) {
    const out = [];
    const seen = new Set();
    cardEl.querySelectorAll('a[href*="text_type=author"], a[href*="author_id="]').forEach((a) => {
      const href = String(a.getAttribute("href") || "");
      const label = cleanAuthorName(a.getAttribute("title") || textOf(a));
      let extId = "";
      const mId = href.match(/author_id=(\d+)/i);
      if (mId) {
        extId = "id:" + mId[1];
      } else {
        try {
          const u = new URL(href, location.origin);
          const nm = (u.searchParams.get("name") || "").trim();
          if (nm) extId = "name:" + nm.toLowerCase();
        } catch (_) {}
      }
      if (!extId && label) extId = "name:" + label.toLowerCase();
      if (extId && !seen.has(extId)) {
        seen.add(extId);
        out.push({ platform: "melonbooks", external_id: extId, display_label: label, profile_url: a.href || "" });
      }
    });
    return out;
  }

  function renderOptionACardSlot(cardEl, r, isCommercial) {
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

  async function matchAndRenderOptionACards(items, cardEls) {
    const CHUNK = 100;
    for (let start = 0; start < items.length; start += CHUNK) {
      const subItems = items.slice(start, start + CHUNK);
      const subCards = cardEls.slice(start, start + CHUNK);
      const batch = await api("/api/doujin/match", "POST", { items: subItems });
      if (batch && batch.ok && Array.isArray(batch.results)) {
        batch.results.forEach((r, idx) => {
          const el = subCards[idx];
          const it = subItems[idx];
          if (el && r) renderOptionACardSlot(el, r, Boolean(it && it.is_commercial));
        });
      }
    }
  }

  function scanUnmatchedMelonListCards() {
    const candidates = [
      ...document.querySelectorAll('.item-list li[class*="product_"], .item-list > li, .product-list > li, ul.item-grid > li, div.product-item'),
    ];
    const items = [];
    const cardEls = [];
    candidates.forEach((el) => {
      if (el.getAttribute("data-bt-matched") === "1") return;
      const a = el.querySelector('a[href*="product_id="]');
      if (!a) return;
      const pm = String(a.getAttribute("href") || "").match(/product_id=(\d+)/);
      const pid = pm ? pm[1] : "";
      if (!pid) return;
      el.setAttribute("data-bt-matched", "1");

      const title = textOf(el.querySelector(".item-name, .product_title, p.title, .product-name")) || textOf(a);
      const cirA = el.querySelector('a[href*="circle_id="], .item-circle a, .circle-name a');
      let melonCircleId = "";
      let circleName = "";
      if (cirA) {
        const cm = String(cirA.getAttribute("href") || "").match(/circle_id=(\d+)/i);
        if (cm) melonCircleId = cm[1];
        circleName = cleanCircleName(cirA.getAttribute("title") || textOf(cirA));
      } else {
        const cirEl = el.querySelector(".item-circle, .circle-name");
        if (cirEl) circleName = cleanCircleName(textOf(cirEl));
      }
      const isCommercial = Boolean(circleName && isCommercialImprintName(circleName));

      const authExtIds = extractMelonAuthorExtIdsFromCard(el);
      const authors = [];
      authExtIds.forEach((ex) => {
        if (ex.display_label) {
          ex.display_label.split(/[,、/]+/).forEach((part) => {
            const s = cleanAuthorName(part);
            if (s && !authors.includes(s)) authors.push(s);
          });
        }
      });
      if (!authors.length) {
        const auEl = el.querySelector(".item-author, .author-name");
        if (auEl) {
          textOf(auEl).split(/[,、/]+/).forEach((part) => {
            const s = cleanAuthorName(part);
            if (s && !authors.includes(s)) authors.push(s);
          });
        }
      }

      items.push({
        store: "melonbooks",
        product_id: pid,
        title: title || "",
        circle_name: isCommercial ? "" : circleName,
        melon_circle_id: isCommercial ? "" : melonCircleId,
        is_commercial: isCommercial,
        authors,
        author_external_ids: authExtIds,
        url: `https://www.melonbooks.co.jp/detail/detail.php?product_id=${pid}`,
      });
      cardEls.push(el);
    });
    return { items, cardEls };
  }

  async function handleListGridPage() {
    // 排除結帳／購物車等付款表單路徑
    if (/\/(cart|shopping|order|entry|login)/i.test(location.pathname)) return;

    // 若目前位於哈密瓜繪師專屬頁（text_type=author），同步將繪師頁面外部 ID 綁定至既有人物主檔
    try {
      const sp = new URLSearchParams(location.search);
      if ((sp.get("text_type") || "").toLowerCase() === "author" && sp.get("name")) {
        const auName = cleanAuthorName(sp.get("name") || "");
        if (auName) {
          api("/api/persons/external_ids", "POST", {
            artist_name: auName,
            platform: "melonbooks",
            external_id: "name:" + auName.toLowerCase(),
            profile_url: location.href.split("#")[0],
            display_label: auName,
            auto_create_person: false,
          });
        }
      }
    } catch (_) {}

    const runScan = async () => {
      const { items, cardEls } = scanUnmatchedMelonListCards();
      if (items.length) {
        await matchAndRenderOptionACards(items, cardEls);
      }
    };
    await runScan();

    // 輕量 300ms 防抖觀察動態載入卡片（不重複查已標記元素）
    let obsTimer = null;
    const obs = new MutationObserver(() => {
      if (obsTimer) clearTimeout(obsTimer);
      obsTimer = setTimeout(() => { runScan(); }, 300);
    });
    obs.observe(document.body, { childList: true, subtree: true });
  }

  // ==================== 2.5 社團總覽／搜尋頁 (/products/circle.php) ====================
  function extractDirectoryCircles(includePopular) {
    const mainCircles = [];
    const popularCircles = [];
    const seenMain = new Set();
    let skippedCommercial = 0;

    function parseAnchor(a) {
      const href = String(a.getAttribute("href") || "");
      const cm = href.match(/circle_id=(\d+)/i);
      if (!cm) return null;
      const cid = cm[1];
      // 優先取 <span class="title"><a ...><span>社團名</span><span class="num">（33,546）</span></a></span>
      const nameSpan = a.querySelector("span:not(.num)");
      const rawName = (nameSpan ? textOf(nameSpan) : "") || a.getAttribute("title") || textOf(a);
      const name = cleanCircleName(rawName);
      if (!name) return null;
      if (isCommercialImprintName(name)) {
        skippedCommercial += 1;
        return null;
      }
      return { circle_name: name, melon_circle_id: cid };
    }

    const mainLinks = [...document.querySelectorAll('ul.calender_list a[href*="circle_id="]')];
    const sourceLinks = mainLinks.length
      ? mainLinks
      : [...document.querySelectorAll('#contents a[href*="/circle/index.php?circle_id="]')].filter((a) => !a.closest("ul.popular_genre_block"));

    sourceLinks.forEach((a) => {
      const c = parseAnchor(a);
      if (!c || seenMain.has(c.melon_circle_id)) return;
      seenMain.add(c.melon_circle_id);
      mainCircles.push(c);
    });

    const seenPop = new Set(seenMain);
    document.querySelectorAll('ul.popular_genre_block a[href*="circle_id="]').forEach((a) => {
      const c = parseAnchor(a);
      if (!c || seenPop.has(c.melon_circle_id)) return;
      seenPop.add(c.melon_circle_id);
      popularCircles.push(c);
    });

    const merged = includePopular ? [...mainCircles, ...popularCircles] : mainCircles;
    return { mainCircles, popularCircles, merged, skippedCommercial };
  }

  function handleCircleDirectoryPage() {
    const pagenoMatch = location.search.match(/[?&]pageno=(\d+)/i);
    const pageNo = pagenoMatch ? parseInt(pagenoMatch[1], 10) : 1;
    const initData = extractDirectoryCircles(pageNo <= 1);
    if (!initData.mainCircles.length && !initData.popularCircles.length) return;

    const banner = document.createElement("div");
    banner.className = "bt-ext-banner st-wl";
    const popCheckDefault = pageNo <= 1 && initData.popularCircles.length > 0;

    const renderSummaryCount = (incPop) => {
      const cnt = initData.mainCircles.length + (incPop ? initData.popularCircles.length : 0);
      return cnt;
    };

    banner.innerHTML = `
      <div class="bt-ext-row">
        <span class="bt-ext-title">📚 BookTracker 社團目錄批次收錄（第 ${pageNo} 頁）</span>
        <span class="bt-ext-pill wl" data-role="dir-count">本頁主清單 ${initData.mainCircles.length} 個社團</span>
        ${initData.skippedCommercial > 0 ? `<span class="bt-ext-pill new">🛡️ 已自動濾除 ${initData.skippedCommercial} 個商業社／官方</span>` : ""}
      </div>
      <div class="bt-ext-actions" style="align-items:center;">
        <button type="button" class="bt-ext-btn green" id="bt-melon-batch-circles">
          📥 一鍵批次收錄本頁全部 ${renderSummaryCount(popCheckDefault)} 個社團（立即同步試算表）
        </button>
        ${initData.popularCircles.length > 0 ? `
          <label style="display:inline-flex;align-items:center;gap:5px;font-size:12px;color:#cbd5e1;cursor:pointer;margin-left:4px;">
            <input type="checkbox" id="bt-melon-inc-popular" ${popCheckDefault ? "checked" : ""} />
            連同上方「最近人気のサークル」（+${initData.popularCircles.length} 個）
          </label>
        ` : ""}
        <span class="bt-ext-msg" style="font-size:12px;color:#fde68a;">（僅讀取當前畫面清單，0 額外網頁請求，收完直接整批寫回試算表）</span>
      </div>
    `;

    const incPopCb = banner.querySelector("#bt-melon-inc-popular");
    const batchBtn = banner.querySelector("#bt-melon-batch-circles");
    const msgEl = banner.querySelector(".bt-ext-msg");

    if (incPopCb) {
      incPopCb.addEventListener("change", () => {
        const n = renderSummaryCount(incPopCb.checked);
        batchBtn.textContent = `📥 一鍵批次收錄本頁全部 ${n} 個社團（立即同步試算表）`;
      });
    }

    batchBtn.addEventListener("click", async () => {
      const incPop = Boolean(incPopCb && incPopCb.checked);
      const { merged } = extractDirectoryCircles(incPop);
      if (!merged.length) {
        msgEl.textContent = "⚠️ 本頁沒有可收錄的同人社團";
        return;
      }
      batchBtn.disabled = true;
      msgEl.textContent = `⏳ 正在批次收錄 ${merged.length} 個社團並排入背景同步試算表...`;
      const res = await api("/api/doujin/works/ingest", "POST", {
        source: "manual_browse",
        sync_sheet_now: true,
        async_sync: true,
        circles: merged,
        works: [],
      });
      if (res && res.ok) {
        const syncNote = res.sheet_synced
          ? "☁️ 已同步試算表"
          : (res.queued_for_sync
            ? "☁️ 已排入寫入閘道背景同步"
            : (res.sheet_sync_error ? `⚠️ 試算表同步失敗：${res.sheet_sync_error}` : "已存本機"));
        msgEl.textContent = `✅ 完成！新增 ${res.circles_added || 0} 個・更新 ${res.circles_updated || 0} 個（社團庫共 ${res.total_circles || merged.length} 個｜${syncNote}）`;
        banner.className = "bt-ext-banner st-owned";
      } else {
        msgEl.textContent = `❌ ${(res && res.error) || "收錄失敗，請確認本機 BookTracker 已開啟"}`;
      }
      batchBtn.disabled = false;
    });

    const anchor = document.querySelector("div.main-section.top-recent.green_belt")
      || document.querySelector("ul.calender_list")
      || document.querySelector("div.search-page");
    if (anchor) anchor.insertAdjacentElement("beforebegin", banner);
  }

  // ==================== 3. 購買紀錄頁 (/mypage/history.php & /mypage/dl_history.php) ====================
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
      // 向下相容尚未重啟之本機 BookTracker：自動改查 /api/sheet/cached_state 並於前端比對
      useLegacyFallback = true;
      const cached = await api("/api/sheet/cached_state", "GET");
      if (cached && cached.ok && cached.state) {
        const wantPidSet = new Set(filteredCancelled.map((x) => x.product_id).filter(Boolean));
        const wantTitles = new Set(filteredCancelled.map((x) => _normSimple(x.title)).filter(Boolean));
        [["purchased", "purchased"], ["physical", "wishlist"], ["ebook", "ebook_wishlist"]].forEach(([stype, field]) => {
          (cached.state[field] || []).forEach((r) => {
            const u = String(r["連結"] || "");
            const pm = u.match(/product_id=(\d+)/);
            const rPid = pm ? pm[1] : "";
            if (rPid && validPidSet.has(rPid)) return;
            const st = String(r["書店來源"] || "").toLowerCase();
            const isMelon = u.toLowerCase().includes("melonbooks") || st.includes("melon") || st.includes("哈密瓜");
            const hit = (rPid && wantPidSet.has(rPid)) || (isMelon && wantTitles.has(_normSimple(r["書名"])));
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
        <button type="button" class="bt-ext-btn" style="background:#dc2626;color:#fff;border-color:#f87171;" id="bt-melon-purge-cancelled">
          🗑️ 一鍵從書單剔除這 ${matched.length} 筆誤匯取消書
        </button>
        <span class="bt-purge-msg" style="font-size:12px;color:#fde68a;">（刪除前會自動寫入 BookTracker「♻️ 操作還原中心」可供救回）</span>
      </div>
    `;
    banner.appendChild(box);

    box.querySelector("#bt-melon-purge-cancelled").addEventListener("click", async (e) => {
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

  function handleHistoryPage() {
    const isDl = location.pathname.includes("dl_history");
    const blocks = [...document.querySelectorAll(".history-detail")];
    if (!blocks.length) return;

    const orders = [];
    const cancelledItems = [];
    let skippedCancelled = 0;
    blocks.forEach((blk) => {
      const hdrEl = blk.querySelector(".history-detail__table, .history-header, thead");
      const hdrTxt = textOf(hdrEl || blk.querySelector("tr"));
      const orderDate = parseDateJp(hdrTxt);
      let orderCancelled = false;
      if (hdrEl) {
        hdrEl.querySelectorAll("tr").forEach((tr) => {
          const th = textOf(tr.querySelector("th"));
          const td = textOf(tr.querySelector("td"));
          if ((th.includes("状況") || th.includes("ステータス") || th.includes("状態")) && isCancelledStatus(td)) {
            orderCancelled = true;
          }
        });
        if (!orderCancelled && isCancelledStatus(hdrTxt)) {
          orderCancelled = true;
        }
      }
      blk.querySelectorAll(".history-detail__product").forEach((prod) => {
        const infoRows = [...prod.querySelectorAll(".history-detail__product-info table tr, tr")];
        let pid = "";
        let title = "";
        let circle = "";
        let publisher = "";
        let isCommercial = false;
        let price = "";
        let url = "";
        let itemCancelled = orderCancelled;
        const linkEl = prod.querySelector('a[href*="product_id="]');
        if (linkEl) {
          url = linkEl.href;
          const pm = url.match(/product_id=(\d+)/);
          if (pm) pid = pm[1];
          if (!title) title = textOf(linkEl);
        }
        infoRows.forEach((tr) => {
          const th = textOf(tr.querySelector("th"));
          const tdEl = tr.querySelector("td");
          const td = textOf(tdEl);
          if (th.includes("商品番号") && !pid) pid = td.replace(/[^\d]/g, "");
          else if (th.includes("商品名") && td) title = td;
          else if ((th.includes("サークル") || th.includes("レーベル") || th.includes("出版社")) && td) {
            const aHref = String((tdEl && tdEl.querySelector("a") && tdEl.querySelector("a").getAttribute("href")) || "");
            const cleanVal = cleanCircleName(td);
            if ((th.includes("サークル") || aHref.includes("circle_id=")) && !isCommercialImprintName(cleanVal)) {
              circle = cleanVal;
            } else {
              publisher = cleanVal;
              isCommercial = true;
            }
          } else if (th.includes("価格") && td) price = parseYen(td);
          else if ((th.includes("入荷状況") || th.includes("発送状況") || th.includes("注文状況") || th.includes("ステータス") || th.includes("状態")) && isCancelledStatus(td)) {
            itemCancelled = true;
          }
        });
        if (!itemCancelled) {
          const stBadge = prod.querySelector(".status, .cancel, .is-cancel, [class*='status'], [class*='cancel']");
          if (stBadge && isCancelledStatus(textOf(stBadge))) itemCancelled = true;
        }
        const itemUrl = url || (pid ? `https://www.melonbooks.co.jp/detail/detail.php?product_id=${pid}` : "");
        if (itemCancelled) {
          if (title || pid) {
            skippedCancelled += 1;
            cancelledItems.push({
              store: isDl ? "Melonbooks(電子)" : "Melonbooks",
              product_id: pid,
              title,
              circle_name: circle,
              url: itemUrl,
            });
          }
          return;
        }
        const img = prod.querySelector("img.lazyload_product, img");
        const cover = img ? cleanMelonCoverUrl(img.getAttribute("data-src") || img.getAttribute("src") || "") : "";
        if (title) {
          orders.push({
            store: isDl ? "Melonbooks(電子)" : "Melonbooks",
            product_id: pid,
            title,
            circle_name: isCommercial ? "" : circle,
            publisher,
            is_commercial: isCommercial,
            authors: [],
            price,
            order_date: orderDate,
            is_ebook: isDl,
            url: itemUrl,
            cover_url: cover,
          });
        }
      });
    });

    if (!orders.length && !skippedCancelled) return;
    const validPidSet = new Set(orders.map((o) => o.product_id).filter(Boolean));
    const banner = document.createElement("div");
    banner.className = "bt-ext-banner st-wl";
    const skipBadge = skippedCancelled > 0
      ? `<span class="bt-ext-pill" style="background:rgba(239,68,68,0.22);color:#fca5a5;border:1px solid rgba(239,68,68,0.45);">🚫 已自動排除 ${skippedCancelled} 本取消／キャンセル</span>`
      : "";
    if (!orders.length) {
      banner.innerHTML = `
        <div class="bt-ext-row">
          <span class="bt-ext-title">📚 BookTracker 購買履歴偵測</span>
          ${skipBadge}
          <span style="font-size:12px;color:#cbd5e1;">本頁無有效未取消書籍需匯入</span>
        </div>
      `;
      blocks[0].insertAdjacentElement("beforebegin", banner);
      detectAndOfferPurgeCancelled(banner, cancelledItems, validPidSet);
      return;
    }
    banner.innerHTML = `
      <div class="bt-ext-row">
        <span class="bt-ext-title">📚 BookTracker 購買履歴偵測</span>
        <span class="bt-ext-pill wl">本頁共解析到 ${orders.length} 本有效已購書籍</span>
        ${skipBadge}
      </div>
      <div class="bt-ext-actions">
        <button type="button" class="bt-ext-btn green" id="bt-melon-import-hist">📥 一鍵匯入本頁 ${orders.length} 本至「已購買清單(新)」</button>
        <span class="bt-ext-msg" style="font-size:12px;color:#fde68a;align-self:center;">（自動排除取消單、去重、寫入 T 社團欄並保存永久封面）</span>
      </div>
    `;
    banner.querySelector("#bt-melon-import-hist").addEventListener("click", async (e) => {
      const btn = e.currentTarget;
      const msg = banner.querySelector(".bt-ext-msg");
      btn.disabled = true;
      // v4.4.0：用目前登入且開 R18 的瀏覽器逐筆溫和補抓詳情頁（補齊作家名、精準區分社團 vs 商業出版社、無遮罩封面）
      const parser = new DOMParser();
      for (let i = 0; i < orders.length; i++) {
        const o = orders[i];
        if (!o.url) continue;
        msg.textContent = `⏳ 正在補抓詳情（作家名・社團/出版社・無遮罩封面） ${i + 1}/${orders.length}...`;
        try {
          const resp = await fetch(o.url, { credentials: "include" });
          if (resp.ok) {
            const html = await resp.text();
            const doc = parser.parseFromString(html, "text/html");
            const dMeta = parseDetailDoc(doc);
            o.is_commercial = dMeta.is_commercial;
            o.circle_name = dMeta.circle_name;
            o.melon_circle_id = dMeta.melon_circle_id;
            if (dMeta.publisher) o.publisher = dMeta.publisher;
            if (dMeta.authors && dMeta.authors.length) o.authors = dMeta.authors;
            if (dMeta.release_date) o.release_date = dMeta.release_date;
            if (dMeta.cover_url) o.cover_url = dMeta.cover_url;
          }
        } catch (_) {}
        await new Promise((r) => setTimeout(r, 150));
      }
      msg.textContent = "⏳ 正在寫入 BookTracker 與 Google 試算表...";
      const res = await api("/api/doujin/import_orders", "POST", { destination: "purchased", items: orders });
      msg.textContent = (res && res.ok)
        ? `✅ 匯入完成！新增 ${res.added} 本（略過已存在 ${res.skipped} 本・已補齊作家名與無遮罩封面）`
        : `❌ 匯入失敗：${(res && res.error) || "請確認本機 BookTracker 已開啟"}`;
      btn.disabled = false;
    });
    blocks[0].insertAdjacentElement("beforebegin", banner);
    detectAndOfferPurgeCancelled(banner, cancelledItems, validPidSet);
  }

  // ==================== 4. 關注社團／作者頁 (/mypage/favorite_circle.php & favorite_author.php) ====================
  function handleFavoritesPage() {
    const items = [...document.querySelectorAll(".circle-list .circle-content, .circle-content")];
    if (!items.length) return;
    const isAuthor = location.pathname.includes("favorite_author");
    const circles = [];
    items.forEach((el) => {
      const a = el.querySelector('a[href*="circle_id="], a');
      const name = cleanCircleName(textOf(a) || textOf(el));
      if (!name || isCommercialImprintName(name)) return;
      const cm = a ? String(a.getAttribute("href") || "").match(/circle_id=(\d+)/) : null;
      if (isAuthor) {
        circles.push({ circle_name: name, authors: [name] });
      } else {
        circles.push({ circle_name: name, melon_circle_id: cm ? cm[1] : "" });
      }
    });
    if (!circles.length) return;
    const banner = document.createElement("div");
    banner.className = "bt-ext-banner";
    banner.innerHTML = `
      <div class="bt-ext-row">
        <span class="bt-ext-title">📚 BookTracker 關注名單同步</span>
        <span class="bt-ext-pill new">本頁偵測到 ${circles.length} 個${isAuthor ? "關注作者" : "關注社團"}</span>
        <button type="button" class="bt-ext-btn amber" id="bt-melon-import-fav">📌 一鍵同步至 BookTracker 社團表</button>
        <span class="bt-ext-msg" style="font-size:12px;color:#fde68a;"></span>
      </div>
    `;
    banner.querySelector("#bt-melon-import-fav").addEventListener("click", async (e) => {
      const btn = e.currentTarget;
      const msg = banner.querySelector(".bt-ext-msg");
      btn.disabled = true;
      msg.textContent = "⏳ 正在同步社團名單至試算表...";
      const res = await api("/api/doujin/circles", "POST", { circles, sync_sheet_now: true });
      msg.textContent = (res && res.ok)
        ? `✅ 已同步（新增 ${res.added}・更新 ${res.updated}${res.sheet_synced ? "・☁️ 已寫回試算表" : ""}）`
        : `❌ ${(res && res.error) || "失敗"}`;
      btn.disabled = false;
    });
    const listWrap = document.querySelector(".circle-list") || items[0].parentElement;
    if (listWrap) listWrap.insertAdjacentElement("beforebegin", banner);
  }

  // ==================== 5. 供 Popup 一鍵呼叫：收錄目前分頁社團 ====================
  chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
    if (!msg || msg.type !== "capture_current_page_circles") return;
    (async () => {
      try {
        const pathNow = location.pathname;
        if (pathNow.includes("/circle/index.php")) {
          const parsed = extractSingleCirclePageData();
          if (!parsed) {
            sendResponse({ ok: false, error: "無法解析本頁社團資訊" });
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
            summary: `社團《${parsed.circleObj.circle_name}》`,
            error: (res && res.error) || "",
          });
          return;
        }
        if (pathNow.includes("/products/circle.php")) {
          const { merged } = extractDirectoryCircles(true);
          if (!merged.length) {
            sendResponse({ ok: false, error: "本頁找不到可收錄的同人社團連結" });
            return;
          }
          const res = await api("/api/doujin/works/ingest", "POST", {
            source: "manual_browse",
            sync_sheet_now: true,
            circles: merged,
            works: [],
          });
          sendResponse({
            ok: Boolean(res && res.ok),
            mode: "directory_batch",
            count: merged.length,
            added: (res && res.circles_added) || 0,
            updated: (res && res.circles_updated) || 0,
            total_circles: (res && res.total_circles) || 0,
            sheet_synced: Boolean(res && res.sheet_synced),
            summary: `社團目錄頁共 ${merged.length} 個社團`,
            error: (res && res.error) || "",
          });
          return;
        }
        if (pathNow.includes("/detail/detail.php")) {
          const meta = parseDetailDoc(document);
          if (!meta.circle_name || meta.is_commercial) {
            sendResponse({ ok: false, error: meta.is_commercial ? "此商品為商業誌（非同人社團）" : "本頁未標示同人社團" });
            return;
          }
          const res = await api("/api/doujin/circles", "POST", {
            circle_name: meta.circle_name,
            authors: meta.authors || [],
            melon_circle_id: meta.melon_circle_id || "",
            sync_sheet_now: true,
          });
          sendResponse({
            ok: Boolean(res && res.ok),
            mode: "product_circle",
            count: 1,
            added: (res && res.added) || 0,
            updated: (res && res.updated) || 0,
            total_circles: (res && res.total_circles) || 0,
            sheet_synced: Boolean(res && res.sheet_synced),
            summary: `社團《${meta.circle_name}》`,
            error: (res && res.error) || "",
          });
          return;
        }
        // 其他哈密瓜頁面（如搜尋結果／關注名單）：掃描頁面中所有 circle_id 連結
        const { merged } = extractDirectoryCircles(true);
        if (!merged.length) {
          sendResponse({ ok: false, error: "目前哈密瓜頁面找不到社團連結，請切到社團頁或社團總覽頁（circle.php）" });
          return;
        }
        const res = await api("/api/doujin/works/ingest", "POST", {
          source: "manual_browse",
          sync_sheet_now: true,
          circles: merged,
          works: [],
        });
        sendResponse({
          ok: Boolean(res && res.ok),
          mode: "page_circles",
          count: merged.length,
          added: (res && res.circles_added) || 0,
          updated: (res && res.circles_updated) || 0,
          total_circles: (res && res.total_circles) || 0,
          sheet_synced: Boolean(res && res.sheet_synced),
          summary: `本頁共 ${merged.length} 個社團`,
          error: (res && res.error) || "",
        });
      } catch (err) {
        sendResponse({ ok: false, error: String(err && err.message || err) });
      }
    })();
    return true;
  });

  const p = location.pathname;
  if (p.includes("/detail/detail.php")) handleDetailPage();
  else if (p.includes("/circle/index.php")) handleCirclePage();
  else if (p.includes("/products/circle.php")) handleCircleDirectoryPage();
  else if (p.includes("/mypage/history.php") || p.includes("/mypage/dl_history.php")) handleHistoryPage();
  else if (p.includes("/mypage/favorite_circle.php") || p.includes("/mypage/favorite_author.php")) handleFavoritesPage();
  else handleListGridPage();
})();
