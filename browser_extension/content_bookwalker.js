/**
 * BookTracker 追書伴侶 — BOOK☆WALKER（台灣漫讀 www/member.bookwalker.com.tw ＋ 日版 bookwalker.jp）Content Script
 * 實機驗證支援五大頁面：
 *   1. 閱讀書櫃（/bookcase/available_book_list*）：單書條列一鍵匯入已購電子書（支援單書/系列提示切換，自動避開租書）
 *   2. 訂單紀錄（member.bookwalker.com.tw/order/list*）：自動展開付款完成訂單明細匯入（帶精準購買日與實付價，排除取消／租書）
 *   3. 願望清單（/member/wishlist*）：一鍵匯入至「📱 電子書待購買清單」
 *   4. 新書搜尋＆專館區塊（/search*、/block/*）：支援 4 種顯示模式，一鍵同步電子新書至 BookTracker「每日新書」
 *   5. 商品詳情頁（/product/<ID>）：即時提示已購／待購狀態，一鍵收錄已購（電子書）或加入電子待購
 */
(function () {
  if (window.__btBwInit) return;
  window.__btBwInit = true;

  function api(path, method, body) {
    return new Promise((resolve) => {
      chrome.runtime.sendMessage({ type: "api_call", path, method, body }, (res) => {
        resolve(res || { ok: false, error: "擴充套件無回應" });
      });
    });
  }
  function esc(s) {
    return String(s || "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  }
  function textOf(el) {
    return el ? String(el.textContent || "").replace(/\s+/g, " ").trim() : "";
  }
  function parsePrice(raw) {
    const m = String(raw || "").replace(/,/g, "").match(/(\d{1,6})/);
    return m ? parseInt(m[1], 10) : "";
  }
  function parseDateTw(raw) {
    const m = String(raw || "").match(/(20\d{2}|19\d{2})[\/\-年](\d{1,2})[\/\-月](\d{1,2})/);
    if (!m) return "";
    return `${m[1]}-${String(m[2]).padStart(2, "0")}-${String(m[3]).padStart(2, "0")}`;
  }
  function bwCoverFromId(pid) {
    return pid ? `https://taiwan-image.bookwalker.com.tw/product/${pid}/${pid}_1.jpg` : "";
  }
  function isTrialOrCancel(txt) {
    return /(?:免費試閱|試閱版|試し読み|キャンセル|已取消|交易失敗|未付款|租書|租閱)/i.test(String(txt || ""));
  }

  // ==================== 1. 閱讀書櫃 (/bookcase/available_book_list*) ====================
  function handleBookcasePage() {
    const p = location.pathname;
    const qs = new URLSearchParams(location.search);
    const isRentTab = p.includes("/rent");
    const isSeriesView = qs.get("sd") === "1" && !qs.get("s");
    const isListView = qs.get("d") === "1" || Boolean(document.querySelector("ul.readerBookList.listType"));

    const anchor = document.querySelector("ul.readerBookList") || document.querySelector(".readerSet, .rwdBookcaseSec, main");
    if (!anchor) return;

    const banner = document.createElement("div");
    banner.className = "bt-ext-banner st-wl";

    if (isRentTab) {
      banner.innerHTML = `
        <div class="bt-ext-row">
          <span class="bt-ext-title">📘 BookTracker BOOK☆WALKER 書櫃</span>
          <span class="bt-ext-pill new">目前位於「租書」分頁，為免誤匯租閱書已停用匯入</span>
          <a class="bt-ext-btn blue" href="/bookcase/available_book_list/buy?sd=0&d=1">📋 切至「買斷已購・單書條列」匯入</a>
        </div>
      `;
      anchor.insertAdjacentElement("beforebegin", banner);
      return;
    }

    const items = [];
    const seen = new Set();
    document.querySelectorAll("ul.readerBookList > li").forEach((li) => {
      const a = li.querySelector('.readerBookBorder > a[href*="/browserViewer/"], a[href*="/product/"]');
      if (!a) return;
      const href = String(a.getAttribute("href") || "");
      const mId = href.match(/\/(?:browserViewer|product)\/(\d+)/);
      const pid = mId ? mId[1] : "";
      const infoLi = li.querySelector('ul.readerBookMoreMenu li[data-product_name]');
      const title = (infoLi && infoLi.getAttribute("data-product_name"))
        || textOf(li.querySelector(".readerBookListType > .readerBookName"))
        || "";
      if (!title || isTrialOrCancel(title)) return;
      const key = pid || title;
      if (seen.has(key)) return;
      seen.add(key);
      const author = (infoLi && infoLi.getAttribute("data-author"))
        || textOf(li.querySelector(".readerBookListType > .readerBookAuthor"))
        || "";
      const publisher = (infoLi && infoLi.getAttribute("data-vendor")) || "";
      const publishDate = parseDateTw((infoLi && infoLi.getAttribute("data-publish_at")) || "");
      const buyDate = parseDateTw((infoLi && infoLi.getAttribute("data-buy_at")) || "");
      const imgEl = li.querySelector(".readerBookBorder img.readerBookPic");
      const cover = (infoLi && infoLi.getAttribute("data-product_image"))
        || (imgEl && imgEl.getAttribute("src"))
        || bwCoverFromId(pid);
      items.push({
        store: "BOOK☆WALKER",
        product_id: pid,
        title,
        author,
        publisher,
        publish_date: publishDate,
        order_date: buyDate,
        is_ebook: true,
        url: pid ? `https://www.bookwalker.com.tw/product/${pid}` : "",
        cover_url: cover,
      });
    });

    if (!items.length || isSeriesView || !isListView) {
      banner.innerHTML = `
        <div class="bt-ext-row">
          <span class="bt-ext-title">📘 BookTracker BOOK☆WALKER 閱讀書櫃</span>
          <span class="bt-ext-pill new">${isSeriesView ? "目前為「系列折疊」顯示" : "目前為「圖片式」顯示（書名未展開於頁面）"}</span>
        </div>
        <div class="bt-ext-actions">
          <a class="bt-ext-btn green" href="/bookcase/available_book_list/buy?sd=0&d=1">📋 一鍵切換至「買斷・單書條列」以便整頁匯入</a>
          <a class="bt-ext-btn blue" href="https://member.bookwalker.com.tw/order/list/">🧾 或前往「訂單紀錄」匯入（含購買日與實付價）</a>
        </div>
      `;
      anchor.insertAdjacentElement("beforebegin", banner);
      return;
    }

    banner.innerHTML = `
      <div class="bt-ext-row">
        <span class="bt-ext-title">📘 BookTracker BOOK☆WALKER 閱讀書櫃偵測</span>
        <span class="bt-ext-pill owned">📱 本頁已解析 ${items.length} 本買斷電子書</span>
      </div>
      <div class="bt-ext-actions">
        <button type="button" class="bt-ext-btn green" id="bt-bw-import-case">📥 一鍵匯入本頁 ${items.length} 本至「已購買清單(新)（電子書）」</button>
        <span class="bt-ext-msg" style="font-size:12px;color:#fde68a;align-self:center;">（自動去重、標記📱電子書並存永久 WebP 封面；換頁後可續按）</span>
      </div>
    `;
    banner.querySelector("#bt-bw-import-case").addEventListener("click", async (e) => {
      const btn = e.currentTarget;
      const msg = banner.querySelector(".bt-ext-msg");
      btn.disabled = true;
      msg.textContent = "⏳ 正在匯入至 BookTracker 與試算表...";
      const res = await api("/api/doujin/import_orders", "POST", {
        source_kind: "bookwalker",
        destination: "purchased",
        items,
      });
      msg.textContent = (res && res.ok)
        ? `✅ 匯入完成！新增 ${res.added} 本電子書${res.upgraded_dual ? `、升級 ${res.upgraded_dual} 本為「📦+📱 實體+電子」雙版本` : ""}（略過已登錄 ${res.skipped} 本）`
        : `❌ 匯入失敗：${(res && res.error) || "請確認本機 BookTracker 已啟動"}`;
      btn.disabled = false;
    });
    anchor.insertAdjacentElement("beforebegin", banner);
  }

  // ==================== 2. 訂單紀錄 (member.bookwalker.com.tw/order/list*) ====================
  function handleOrderListPage() {
    const orderEls = [...document.querySelectorAll(".buyList.rwdTable")];
    if (!orderEls.length) return;

    const validOrders = [];
    let skippedCancelled = 0;
    orderEls.forEach((el) => {
      const statusTxt = textOf(el.querySelector(".tableList > li:nth-child(3) .tbWrap p")) || textOf(el.querySelector(".tableList"));
      const dateTxt = textOf(el.querySelector(".tableList > li:nth-child(2)")) || textOf(el.querySelector(".tableList"));
      const btn = el.querySelector(".buyDetailBtn[data-id]");
      const orderId = btn ? btn.getAttribute("data-id") : "";
      if (!orderId) return;
      if (isTrialOrCancel(statusTxt) || (statusTxt && !statusTxt.includes("完成") && !statusTxt.includes("已付款") && !statusTxt.includes("成功"))) {
        skippedCancelled += 1;
        return;
      }
      validOrders.push({ orderId, orderDate: parseDateTw(dateTxt), el });
    });

    const banner = document.createElement("div");
    banner.className = "bt-ext-banner st-wl";
    const skipHtml = skippedCancelled > 0
      ? `<span class="bt-ext-pill" style="background:rgba(239,68,68,0.22);color:#fca5a5;border:1px solid rgba(239,68,68,0.45);">🚫 已排除 ${skippedCancelled} 筆取消／未付款訂單</span>`
      : "";
    banner.innerHTML = `
      <div class="bt-ext-row">
        <span class="bt-ext-title">📘 BookTracker BOOK☆WALKER 訂單紀錄偵測</span>
        <span class="bt-ext-pill owned">本頁共有 ${validOrders.length} 筆付款完成訂單</span>
        ${skipHtml}
      </div>
      <div class="bt-ext-actions">
        <button type="button" class="bt-ext-btn green" id="bt-bw-import-orders">📥 自動展開明細並匯入本頁 ${validOrders.length} 筆訂單電子書</button>
        <span class="bt-ext-msg" style="font-size:12px;color:#fde68a;align-self:center;">（自動讀取各單明細、帶入購買日與實付價，自動排除租書與取消單）</span>
      </div>
    `;

    banner.querySelector("#bt-bw-import-orders").addEventListener("click", async (e) => {
      const btn = e.currentTarget;
      const msg = banner.querySelector(".bt-ext-msg");
      if (!validOrders.length) return;
      btn.disabled = true;
      const items = [];
      const seen = new Set();
      let skippedRent = 0;
      for (let i = 0; i < validOrders.length; i++) {
        const od = validOrders[i];
        msg.textContent = `⏳ 正在讀取訂單明細 (${i + 1}/${validOrders.length})...`;
        try {
          const r = await fetch(`/order/detail/${encodeURIComponent(od.orderId)}?_=${Date.now()}`, { credentials: "include" });
          if (!r.ok) continue;
          const html = await r.text();
          const doc = new DOMParser().parseFromString(html, "text/html");
          doc.querySelectorAll("ul.buyDetailList > li, li").forEach((li) => {
            const nameEl = li.querySelector(".buyDetail b span.pro-name, span.pro-name");
            const title = textOf(nameEl);
            if (!title) return;
            const tagTxt = textOf(li.querySelector(".buyDetail span.buyTag, span.buyTag"));
            if (isTrialOrCancel(tagTxt) || isTrialOrCancel(title)) {
              skippedRent += 1;
              return;
            }
            const a = li.querySelector('a[href*="/product/"]');
            const href = a ? a.getAttribute("href") || "" : "";
            const pm = href.match(/\/product\/(\d+)/);
            const pid = pm ? pm[1] : "";
            const key = pid || title;
            if (seen.has(key)) return;
            seen.add(key);
            const ps = [...li.querySelectorAll(":scope > p")];
            const priceTxt = ps[1] ? textOf(ps[1]) : textOf(li);
            items.push({
              store: "BOOK☆WALKER",
              product_id: pid,
              title,
              price: parsePrice(priceTxt),
              order_date: od.orderDate,
              is_ebook: true,
              url: pid ? `https://www.bookwalker.com.tw/product/${pid}` : href,
              cover_url: bwCoverFromId(pid),
            });
          });
        } catch (_) {}
      }
      if (!items.length) {
        msg.textContent = `ℹ️ 本頁沒有可匯入的買斷電子書（略過租書／試閱 ${skippedRent} 筆）`;
        btn.disabled = false;
        return;
      }
      msg.textContent = `⏳ 共解析 ${items.length} 本電子書，正在寫入 BookTracker...`;
      const res = await api("/api/doujin/import_orders", "POST", {
        source_kind: "bookwalker",
        destination: "purchased",
        items,
      });
      msg.textContent = (res && res.ok)
        ? `✅ 匯入完成！新增 ${res.added} 本電子書${res.upgraded_dual ? `、升級 ${res.upgraded_dual} 本為「📦+📱 實體+電子」雙版本` : ""}（略過已登錄 ${res.skipped} 本${skippedRent ? `・排除租書 ${skippedRent} 本` : ""}）`
        : `❌ 匯入失敗：${(res && res.error) || "請確認本機 BookTracker 已啟動"}`;
      btn.disabled = false;
    });

    orderEls[0].insertAdjacentElement("beforebegin", banner);
  }

  // ==================== 3. 願望清單 (/member/wishlist*) ====================
  function handleWishlistPage() {
    const links = [...document.querySelectorAll('a[href*="/product/"]')];
    const seen = new Set();
    const items = [];
    links.forEach((a) => {
      const m = String(a.getAttribute("href") || "").match(/\/product\/(\d+)/);
      const pid = m ? m[1] : "";
      if (!pid || seen.has(pid)) return;
      const card = a.closest("li, tr, .book_package, .bwbook_package, .bookdesc, .wishlist-item, div");
      const title = textOf(card && card.querySelector("h4.bookname, h2, h3, .bookname, .pro-name")) || textOf(a);
      if (!title || title.length < 2) return;
      seen.add(pid);
      const author = textOf(card && card.querySelector("h5.booknamesub, .writer_data, .author"));
      const priceEl = card && card.querySelector(".bprice-current, .bprice, .price");
      const img = card && card.querySelector("img");
      items.push({
        store: "BOOK☆WALKER",
        product_id: pid,
        title,
        author,
        price: parsePrice(textOf(priceEl)),
        is_ebook: true,
        url: `https://www.bookwalker.com.tw/product/${pid}`,
        cover_url: (img && (img.getAttribute("data-src") || img.getAttribute("src"))) || bwCoverFromId(pid),
      });
    });
    if (!items.length) return;
    const anchor = document.querySelector("#bw_search, main, .bw_main2, .container") || document.body;
    const banner = document.createElement("div");
    banner.className = "bt-ext-banner st-wl";
    banner.innerHTML = `
      <div class="bt-ext-row">
        <span class="bt-ext-title">📘 BookTracker BOOK☆WALKER 願望清單</span>
        <span class="bt-ext-pill wl">本頁共解析 ${items.length} 本電子書</span>
      </div>
      <div class="bt-ext-actions">
        <button type="button" class="bt-ext-btn teal" id="bt-bw-import-wl">📱 一鍵匯入本頁 ${items.length} 本至「電子書待購買清單」</button>
        <span class="bt-ext-msg" style="font-size:12px;color:#fde68a;align-self:center;"></span>
      </div>
    `;
    banner.querySelector("#bt-bw-import-wl").addEventListener("click", async (e) => {
      const btn = e.currentTarget;
      const msg = banner.querySelector(".bt-ext-msg");
      btn.disabled = true;
      msg.textContent = "⏳ 寫入「電子書待購買清單」中...";
      const res = await api("/api/doujin/import_orders", "POST", {
        source_kind: "bookwalker",
        destination: "ebook",
        items,
      });
      msg.textContent = (res && res.ok)
        ? `✅ 完成！新增 ${res.added} 本至電子書待購（略過重複 ${res.skipped} 本）`
        : `❌ ${(res && res.error) || "寫入失敗"}`;
      btn.disabled = false;
    });
    anchor.insertAdjacentElement("afterbegin", banner);
  }

  // ==================== 4. 新書搜尋＆專館區塊 (/search* & /block/*) ====================
  function handleSearchOrBlockPage() {
    const qs = new URLSearchParams(location.search);
    const isSeriesMode = qs.get("series_display") === "1";
    const mParam = qs.get("m") || "";
    const defaultCat = (mParam === "2" || location.pathname.includes("/block/3")) ? "漫畫" : "輕小說";

    const items = [];
    const seen = new Set();

    // 支援 4 種實機驗證模式：詳細 (.bookdesc.clearfix)、簡單單書 (.book_package)、簡單系列 (.bwbook_package)
    const detailCards = [...document.querySelectorAll(".bookdesc.clearfix")];
    if (detailCards.length) {
      detailCards.forEach((card) => {
        const a = card.querySelector('.bookdata > h2 a[href*="/product/"], .bookcover a[href*="/product/"]');
        if (!a) return;
        const m = String(a.getAttribute("href") || "").match(/\/product\/(\d+)/);
        const pid = m ? m[1] : "";
        const title = textOf(card.querySelector(".bookdata > h2 a")) || textOf(a);
        if (!pid || !title || seen.has(pid)) return;
        seen.add(pid);
        const authors = [...card.querySelectorAll(".writerinfo ul.writer_data > li")].map(textOf).join(" / ");
        const curP = parsePrice(textOf(card.querySelector(".writerinfo .bprice-current")));
        const origP = parsePrice(textOf(card.querySelector(".writerinfo del.bprice-origin")));
        const img = card.querySelector(".bookcover img");
        const badges = [...card.querySelectorAll(".lablename img, .bwlablename img")].map((im) => im.getAttribute("alt") || im.getAttribute("title") || "").filter(Boolean);
        items.push({
          title,
          author: authors,
          list_price: origP || curP,
          sale_price: curP || origP,
          category: defaultCat,
          badges,
          url: `https://www.bookwalker.com.tw/product/${pid}`,
          image_url: (img && (img.getAttribute("data-src") || img.getAttribute("src"))) || bwCoverFromId(pid),
        });
      });
    } else {
      const simpleCards = [...document.querySelectorAll(".book_package .bookitem, .bwbook_package .bwbookitem")];
      simpleCards.forEach((card) => {
        const a = card.querySelector('a[href*="/product/"]');
        if (!a) return;
        const m = String(a.getAttribute("href") || "").match(/\/product\/(\d+)/);
        const pid = m ? m[1] : "";
        const title = textOf(card.querySelector("h4.bookname"));
        if (!pid || !title || seen.has(pid)) return;
        seen.add(pid);
        const author = textOf(card.querySelector("h5.booknamesub"));
        const curP = parsePrice(textOf(card.querySelector("h5.bprice span.bprice-current")));
        const origP = parsePrice(textOf(card.querySelector("h5.bprice del.bprice-origin")));
        const img = card.querySelector(".bookcover img, .bwbookcover img");
        const badges = [...card.querySelectorAll(".lablename img, .bwlablename img")].map((im) => im.getAttribute("alt") || im.getAttribute("title") || "").filter(Boolean);
        items.push({
          title,
          author,
          list_price: origP || curP,
          sale_price: curP || origP,
          category: defaultCat,
          badges,
          url: `https://www.bookwalker.com.tw/product/${pid}`,
          image_url: (img && (img.getAttribute("data-src") || img.getAttribute("src"))) || bwCoverFromId(pid),
        });
      });
    }

    const toolbarBox = document.querySelector("#bw_search .bw_main2 > .listbox:first-of-type") || document.querySelector(".bw_main2");
    if (!toolbarBox) return;

    const singleUrlObj = new URL(location.href);
    singleUrlObj.searchParams.delete("series_display");

    const banner = document.createElement("div");
    banner.className = "bt-ext-banner st-wl";
    banner.innerHTML = `
      <div class="bt-ext-row">
        <span class="bt-ext-title">📘 BookTracker BOOK☆WALKER 電子新書同步</span>
        <span class="bt-ext-pill owned">📱 本頁抓到 ${items.length} 本單冊電子新書（${esc(defaultCat)}）</span>
        ${isSeriesMode ? `<span class="bt-ext-pill new">目前為系列折疊模式，多冊系列需切「單本顯示」才能同步最新集數</span>` : ""}
      </div>
      <div class="bt-ext-actions">
        ${items.length ? `<button type="button" class="bt-ext-btn teal" id="bt-bw-sync-newbooks">📘 同步本頁 ${items.length} 本至 BookTracker「每日新書」</button>` : ""}
        ${isSeriesMode ? `<a class="bt-ext-btn blue" href="${esc(singleUrlObj.toString())}">📄 切為「單本顯示」抓全量新書</a>` : ""}
        <span class="bt-ext-msg" style="font-size:12px;color:#fde68a;align-self:center;"></span>
      </div>
    `;
    const syncBtn = banner.querySelector("#bt-bw-sync-newbooks");
    if (syncBtn) {
      syncBtn.addEventListener("click", async () => {
        syncBtn.disabled = true;
        const msg = banner.querySelector(".bt-ext-msg");
        msg.textContent = "⏳ 正在送往 BookTracker 每日新書並與實體書源交叉比對...";
        const res = await api("/api/books/ingest_ebook_newbooks", "POST", { items });
        msg.textContent = (res && res.ok)
          ? `✅ 同步完成！新增 ${res.added} 本電子新刊，為 ${res.matched_existing} 本現有新書標上「📱 已有電子書」！`
          : `❌ ${(res && res.error) || "同步失敗"}`;
        syncBtn.disabled = false;
      });
    }
    toolbarBox.insertAdjacentElement("afterend", banner);
  }

  // ==================== 5. 商品詳情頁 (/product/<ID>) ====================
  async function handleProductPage() {
    const titleEl = document.querySelector("h1.product-basic-info-name") || document.querySelector("h1");
    const title = textOf(titleEl);
    if (!title) return;
    const pm = location.pathname.match(/\/product\/(\d+)/);
    const pid = pm ? pm[1] : "";

    let author = "";
    let publisher = "";
    let releaseDate = "";
    document.querySelectorAll("ul.product-basic-info-list > li.product-basic-info-item").forEach((li) => {
      const k = textOf(li.querySelector("span.product-basic-info-item-title"));
      const vals = [...li.querySelectorAll("a.product-basic-info-item-link")].map(textOf).filter(Boolean);
      if (k.includes("作者") && vals.length) author = vals.join(" / ");
      else if (k.includes("出版社") && vals.length) publisher = vals[0];
    });
    document.querySelectorAll("ul.product-detail-info-list > li.product-detail-info-item").forEach((li) => {
      const k = textOf(li.querySelector("h2.product-detail-info-item-title"));
      const v = textOf(li.querySelector("p.product-detail-info-item-value"));
      if (k.includes("發售日") && v) releaseDate = parseDateTw(v);
    });
    const price = parsePrice(textOf(document.querySelector(".product-action .product-price .product-price-value")));
    const imgEl = document.querySelector(".product-image .product-image-container > img");
    const coverUrl = (imgEl && imgEl.getAttribute("src")) || bwCoverFromId(pid);

    const item = {
      store: "BOOK☆WALKER",
      product_id: pid,
      title,
      author,
      publisher,
      price,
      release_date: releaseDate,
      is_ebook: true,
      url: location.href.split("#")[0].split("?")[0],
      cover_url: coverUrl,
    };

    const match = await api("/api/doujin/match", "POST", { title, url: item.url, store: "BOOK☆WALKER", product_id: pid });
    const banner = document.createElement("div");
    let cls = "bt-ext-banner";
    let statusBadge = `<span class="bt-ext-pill new">📖 書庫尚無此電子書</span>`;
    if (!match || !match.ok) statusBadge = `<span class="bt-ext-pill new">⚠️ 未連線本機 BookTracker</span>`;
    else if (match.status === "purchased") { cls += " st-owned"; statusBadge = `<span class="bt-ext-pill owned">✅ 書庫已購買</span>`; }
    else if (match.status === "wishlist") { cls += " st-wl"; statusBadge = `<span class="bt-ext-pill wl">🛒 已在待購清單</span>`; }

    banner.className = cls;
    banner.innerHTML = `
      <div class="bt-ext-row">
        <span class="bt-ext-title">📘 BookTracker（📱 電子書）</span>
        ${statusBadge}
      </div>
      <div style="margin-top:4px;font-size:12px;color:#cbd5e1;">
        出版社：<strong>${esc(publisher || "未標示")}</strong> ｜ 作者：${esc(author || "未標示")} ${releaseDate ? `｜ 發售日：${esc(releaseDate)}` : ""} ${price ? `｜ NT$${price}` : ""}
      </div>
      <div class="bt-ext-actions">
        <button type="button" class="bt-ext-btn green" data-dest="purchased">✅ 一鍵收錄「已購買（電子書）」</button>
        <button type="button" class="bt-ext-btn teal" data-dest="ebook">📱 加入「電子書待購」</button>
        <span class="bt-ext-msg" style="font-size:12px;color:#fde68a;align-self:center;"></span>
      </div>
    `;
    banner.querySelectorAll("button[data-dest]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        btn.disabled = true;
        const msg = banner.querySelector(".bt-ext-msg");
        msg.textContent = "⏳ 寫入 BookTracker 中...";
        const res = await api("/api/doujin/import_orders", "POST", {
          source_kind: "bookwalker",
          destination: btn.dataset.dest,
          items: [item],
        });
        msg.textContent = (res && res.ok)
          ? `✅ 完成（新增 ${res.added}・略過重複 ${res.skipped}）`
          : `❌ ${(res && res.error) || "失敗"}`;
        btn.disabled = false;
      });
    });

    const anchor = document.querySelector(".product-basic-info-header") || titleEl.parentElement;
    if (anchor) anchor.insertAdjacentElement("beforebegin", banner);
  }

  const host = location.hostname;
  const path = location.pathname;
  if (host.includes("member.bookwalker.com.tw") && path.includes("/order/list")) {
    handleOrderListPage();
  } else if (path.includes("/bookcase/available_book_list")) {
    handleBookcasePage();
  } else if (path.includes("/member/wishlist")) {
    handleWishlistPage();
  } else if (path.startsWith("/product/")) {
    handleProductPage();
  } else if (path.startsWith("/search") || path.startsWith("/block/")) {
    handleSearchOrBlockPage();
  }
})();
