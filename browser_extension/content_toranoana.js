/**
 * BookTracker 同人追書伴侶 — Toranoana（虎之穴，含 R18 與一般站點）Content Script
 * 支援：商品詳情頁（/item/<id>/）、社團頁（/cot/circle/<id>/）、My Page 購買紀錄一鍵匯入
 */
(function () {
  if (window.__btToraInit) return;
  window.__btToraInit = true;

  function api(path, method, body) {
    return new Promise((resolve) => {
      chrome.runtime.sendMessage({ type: "api_call", path, method, body }, (res) => {
        resolve(res || { ok: false, error: "擴充套件無回應" });
      });
    });
  }
  function notifyActivity() {
    try { chrome.runtime.sendMessage({ type: "store_activity" }); } catch (_) {}
  }
  notifyActivity();

  function esc(s) {
    return String(s || "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  }
  function textOf(el) {
    return el ? String(el.textContent || "").replace(/\s+/g, " ").trim() : "";
  }
  function parseYen(raw) {
    const m = String(raw || "").replace(/,/g, "").match(/(\d{2,6})/);
    return m ? parseInt(m[1], 10) : "";
  }
  function parseDateJp(raw) {
    const m = String(raw || "").match(/(20\d{2}|19\d{2})[\/\-年](\d{1,2})[\/\-月](\d{1,2})/);
    if (!m) return "";
    return `${m[1]}-${String(m[2]).padStart(2, "0")}-${String(m[3]).padStart(2, "0")}`;
  }
  function isCancelledStatus(raw) {
    return /(?:キャンセル|注文取消|取消済|取消し|取り消し|返品|無効)/i.test(String(raw || ""));
  }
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
        circleName = (a && a.getAttribute("data-view-circle-name")) || textOf(a) || td;
        toraCircleId = (a && a.getAttribute("data-view-circle-id")) || "";
        if (!toraCircleId && a) {
          const cm = String(a.getAttribute("href") || "").match(/\/cot\/circle\/(\d+)/);
          if (cm) toraCircleId = cm[1];
        }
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

    const item = {
      store: isEbook ? "虎之穴(電子)" : "虎之穴",
      product_id: productId,
      title,
      circle_name: circleName,
      tora_circle_id: toraCircleId,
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
    api("/api/doujin/works/ingest", "POST", {
      circles: circleName ? [{ circle_name: circleName, authors, tora_circle_id: toraCircleId }] : [],
      works: [item],
    });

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
    const sigHtml = (match && match.any_owned_alert)
      ? `<span class="bt-ext-pill sig">${esc(match.any_owned_reason)}</span>`
      : "";

    banner.className = cls;
    banner.innerHTML = `
      <div class="bt-ext-row">
        <span class="bt-ext-title">📚 BookTracker</span>
        ${statusBadge}
        ${sigHtml}
      </div>
      <div style="margin-top:4px;font-size:12px;color:#cbd5e1;">
        社團：<strong>${esc(circleName || "未標示")}</strong> ｜ 作家：${esc(authors.join(" / ") || "未標示")} ${releaseDate ? `｜ 發行日：${esc(releaseDate)}` : ""} ${price ? `｜ ¥${price}` : ""}
      </div>
      <div class="bt-ext-actions">
        <button type="button" class="bt-ext-btn green" data-dest="purchased">✅ 一鍵收錄「已購買」</button>
        <button type="button" class="bt-ext-btn blue" data-dest="physical">📦 加入「實體待購」</button>
        <button type="button" class="bt-ext-btn teal" data-dest="ebook">📱 加入「電子待購」</button>
        ${circleName ? `<button type="button" class="bt-ext-btn amber" data-act="save-circle">📌 收錄社團↔作者</button>` : ""}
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
        const res = await api("/api/doujin/circles", "POST", { circle_name: circleName, authors, tora_circle_id: toraCircleId });
        msgEl.textContent = (res && res.ok) ? "✅ 已收錄社團↔作者對應表！" : `❌ ${(res && res.error) || "失敗"}`;
        cBtn.disabled = false;
      });
    }

    const anchor = document.querySelector(".product-detail-desc") || titleEl.parentElement;
    if (anchor) anchor.insertAdjacentElement("beforebegin", banner);
  }

  // ==================== 2. 社團頁 (/cot/circle/<id>/) ====================
  async function handleCirclePage() {
    const cm = location.pathname.match(/\/cot\/circle\/(\d+)/);
    const toraCircleId = cm ? cm[1] : "";
    const h1 = document.querySelector("h1.p-heading-01") || document.querySelector("h1");
    const circleName = textOf(h1).replace(/\s*の商品一覧.*$/, "").trim();
    if (!circleName) return;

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
    api("/api/doujin/works/ingest", "POST", {
      circles: [{
        circle_name: circleName,
        authors,
        tora_circle_id: toraCircleId,
        last_crawled_at: new Date().toISOString().slice(0, 16).replace("T", " "),
      }],
      works,
    });

    const cMatch = await api("/api/doujin/match", "POST", { circle_name: circleName, tora_circle_id: toraCircleId, authors });
    const banner = document.createElement("div");
    banner.className = "bt-ext-banner" + (cMatch && cMatch.any_owned_alert ? " st-sig" : "");
    banner.innerHTML = `
      <div class="bt-ext-row">
        <span class="bt-ext-title">📚 BookTracker 虎之穴社團：${esc(circleName)}</span>
        ${(cMatch && cMatch.creator_owned_count > 0)
          ? `<span class="bt-ext-pill sig">✍️ 已收藏此社團／作者作品共 ${cMatch.creator_owned_count} 本</span>`
          : `<span class="bt-ext-pill new">尚無此社團已購紀錄</span>`}
        <span style="font-size:12px;color:#93c5fd;">本頁已自動同步 ${works.length} 筆作品</span>
      </div>
    `;
    if (h1) h1.insertAdjacentElement("afterend", banner);

    if (works.length) {
      const batch = await api("/api/doujin/match", "POST", { items: works.slice(0, 60) });
      if (batch && batch.ok && Array.isArray(batch.results)) {
        batch.results.forEach((r, i) => {
          const li = cardEls[i];
          if (!li || !r) return;
          if (r.status === "purchased") {
            li.insertAdjacentHTML("beforeend", `<span class="bt-ext-mini-tag owned">✅ 已購</span>`);
          } else if (r.status === "wishlist") {
            li.insertAdjacentHTML("beforeend", `<span class="bt-ext-mini-tag wl">🛒 待購</span>`);
          }
        });
      }
    }
  }

  // ==================== 3. 虎之穴 My Page 購買紀錄頁 (/mypage/...) ====================
  function handleMyPageHistory() {
    const links = [...document.querySelectorAll('a[href*="/item/"]')];
    const seen = new Set();
    const orders = [];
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
      if (cancelled) {
        skippedCancelled += 1;
        return;
      }
      const circleEl = row ? row.querySelector('a[href*="/cot/circle/"]') : null;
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
  }

  const p = location.pathname;
  if (/\/item\/\d+/.test(p)) handleDetailPage();
  else if (/\/cot\/circle\/\d+/.test(p)) handleCirclePage();
  else if (p.includes("/mypage/")) handleMyPageHistory();
})();
