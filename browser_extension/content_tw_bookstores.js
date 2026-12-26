/**
 * BookTracker 追書伴侶 — 台灣三大書店整合腳本（v4.11.0）
 * 支援站點（均依 2026-12 實測 DOM ＋ JSON-LD 結構精準解析）：
 *  1. 博客來（books.com.tw）：新書頁／分類頁一鍵送入每日新書 ＋ 商品頁即時查重／一鍵入庫
 *  2. 誠品線上（eslite.com）：商品頁即時查重（含 Vue SPA 非同步等待、防舊 SSR JSON-LD 與路由監控）＋ 一鍵入庫
 *  3. 金石堂（kingstone.com.tw）：商品頁即時查重 ＋ 一鍵入庫
 */
(function () {
  "use strict";

  const HOST = location.hostname.toLowerCase();
  const BAR_ID = "bt-tw-store-bar";

  function api(path, method = "GET", body = null) {
    return new Promise((resolve) => {
      try {
        chrome.runtime.sendMessage({ type: "api_call", path, method, body }, (res) => {
          if (chrome.runtime.lastError) {
            resolve({ ok: false, error: chrome.runtime.lastError.message });
            return;
          }
          resolve(res || { ok: false, error: "無回應" });
        });
      } catch (e) {
        resolve({ ok: false, error: String(e) });
      }
    });
  }

  function esc(s) {
    return String(s || "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  }

  function cleanText(s) {
    return String(s || "").replace(/\s+/g, " ").trim();
  }

  function normalizeDateStr(raw) {
    const m = String(raw || "").match(/(20\d{2})[-/年](\d{1,2})[-/月](\d{1,2})/);
    if (!m) return "";
    return `${m[1]}-${String(m[2]).padStart(2, "0")}-${String(m[3]).padStart(2, "0")}`;
  }

  function normalizeIsbnStr(raw) {
    const d = String(raw || "").replace(/[^0-9Xx]/g, "").toUpperCase();
    return (d.length === 13 || d.length === 10) ? d : "";
  }

  function parseJsonLdBlocks() {
    const out = [];
    document.querySelectorAll('script[type="application/ld+json"]').forEach((sc) => {
      try {
        const parsed = JSON.parse(sc.textContent || "");
        if (Array.isArray(parsed)) out.push(...parsed);
        else if (parsed && typeof parsed === "object") out.push(parsed);
      } catch (_) {}
    });
    return out;
  }

  function cleanPublisher(raw) {
    let p = cleanText(raw);
    for (const suf of ["股份有限公司", "出版社有限公司", "出版有限公司", "有限公司", "文化事業", "出版事業"]) {
      if (p.endsWith(suf) && p.length > suf.length) p = p.slice(0, -suf.length).trim();
    }
    return p;
  }

  function detectCategoryFromHints(text) {
    const s = String(text || "");
    if (/輕小說|文庫|小說/.test(s)) return "輕小說";
    if (/漫畫|圖文書|畫集|畫冊/.test(s)) return "漫畫";
    return "";
  }

  function parsePricePairFromText(text) {
    const s = String(text || "").replace(/\s+/g, "");
    const listM = s.match(/定價[^\d]{0,6}(\d{2,5})元/);
    const saleM = s.match(/(?:折|特價|優惠價)[^\d元]{0,6}(\d{2,5})元/);
    const discM = s.match(/(\d{2})折/);
    let sale = saleM ? parseInt(saleM[1], 10) : null;
    let list = listM ? parseInt(listM[1], 10) : null;
    if (sale === null) {
      const nums = Array.from(s.matchAll(/(\d{2,5})元/g)).map((m) => parseInt(m[1], 10));
      if (nums.length) {
        sale = nums[nums.length - 1];
        if (nums.length >= 2 && list === null) list = Math.max(...nums);
      }
    }
    if (list === null && sale && discM) {
      const disc = parseInt(discM[1], 10);
      if (disc >= 50 && disc <= 99) list = Math.round(sale / (disc / 100));
    }
    return { list_price: list, sale_price: sale };
  }

  function unwrapBooksCoverUrl(raw) {
    const s = String(raw || "").trim();
    if (!s || s.startsWith("data:")) return "";
    const m = s.match(/i=(https?:\/\/[^&]+)/);
    if (m) return `https://im2.book.com.tw/image/getImage?i=${m[1]}`;
    return s.split("?")[0];
  }

  // ==================== 1. 博客來（books.com.tw）解析器 ====================
  function parseBooksProductPage() {
    if (!/\/products\/[A-Za-z0-9]+/.test(location.pathname)) return null;
    const ldBlocks = parseJsonLdBlocks();
    const bookLd = ldBlocks.find((x) => x && (x["@type"] === "Book" || x["@type"] === "Product")) || {};
    const titleEl = document.querySelector(".mod.type02_p002 h1");
    const title = cleanText((titleEl && titleEl.textContent) || bookLd.name || (document.querySelector('meta[property="og:title"]')?.content || "").replace(/^博客來-/, ""));
    if (!title) return null;

    let author = "";
    let illustrator = "";
    let publisher = "";
    let publishDate = "";
    document.querySelectorAll(".type02_p003 ul li").forEach((li) => {
      const txt = cleanText(li.textContent);
      if (!author && txt.startsWith("作者：")) {
        author = cleanText(txt.replace(/^作者：/, "").replace(/追蹤作者.*/, "").replace(/新功能介紹.*/, ""));
      } else if (!illustrator && (txt.startsWith("繪者：") || txt.startsWith("插畫：") || txt.startsWith("繪師："))) {
        illustrator = cleanText(txt.replace(/^(?:繪者|插畫|繪師)：/, "").replace(/追蹤作者.*/, "").replace(/新功能介紹.*/, ""));
      } else if (!publisher && txt.startsWith("出版社：")) {
        const sp = li.querySelector("a span") || li.querySelector("a");
        publisher = cleanPublisher((sp && sp.textContent) || txt.replace(/^出版社：/, "").replace(/訂閱出版社新書快訊.*/, ""));
      } else if (!publishDate && txt.startsWith("出版日期：")) {
        publishDate = normalizeDateStr(txt);
      }
    });
    if (!author && Array.isArray(bookLd.author) && bookLd.author[0]) author = cleanText(bookLd.author[0].name || "");
    if (!publisher && Array.isArray(bookLd.publisher) && bookLd.publisher[0]) publisher = cleanPublisher(bookLd.publisher[0].name || "");
    if (!publishDate && bookLd.datePublished) publishDate = normalizeDateStr(bookLd.datePublished);

    let isbn = "";
    document.querySelectorAll(".mod_b.type02_m058 .bd ul li").forEach((li) => {
      const m = cleanText(li.textContent).match(/ISBN[：:\s]*([0-9Xx-]{10,17})/);
      if (m && !isbn) isbn = normalizeIsbnStr(m[1]);
    });
    if (!isbn) {
      const ldIsbn = bookLd.isbn || (bookLd.workExample && bookLd.workExample.isbn) || (bookLd.workExample && bookLd.workExample.workExample && bookLd.workExample.workExample.isbn);
      isbn = normalizeIsbnStr(ldIsbn);
    }
    if (!isbn) {
      const md = document.querySelector('meta[name="description"]')?.content || "";
      const m = md.match(/ISBN[：:\s]*([0-9Xx-]{10,17})/);
      if (m) isbn = normalizeIsbnStr(m[1]);
    }

    let listPrice = null;
    let salePrice = null;
    document.querySelectorAll(".cnt_prod002 .prod_cont_b ul.price li, ul.price li").forEach((li) => {
      const t = cleanText(li.textContent);
      if (t.includes("定價")) {
        const em = li.querySelector("em");
        const n = parseInt((em ? em.textContent : t).replace(/[^\d]/g, ""), 10);
        if (!isNaN(n) && n > 0) listPrice = n;
      }
      const spEl = li.querySelector("strong.price01 b, strong.price01");
      if (spEl) {
        const n = parseInt(spEl.textContent.replace(/[^\d]/g, ""), 10);
        if (!isNaN(n) && n > 0) salePrice = n;
      }
    });
    if (salePrice === null) {
      const ldPrice = bookLd.workExample?.workExample?.potentialAction?.expectsAcceptanceOf?.price;
      if (ldPrice) salePrice = parseInt(String(ldPrice), 10) || null;
    }

    const covEl = document.querySelector(".cnt_prod_img001 img.cover") || document.querySelector("img.cover");
    const imageUrl = unwrapBooksCoverUrl((covEl && (covEl.getAttribute("data-original") || covEl.src)) || document.querySelector('meta[property="og:image"]')?.content || "");
    const breadTxt = cleanText(document.querySelector("ul#breadcrumb-trail")?.textContent || "");
    const isEbook = /\/products\/E05/i.test(location.pathname) || /電子書/.test(breadTxt.split(">")[0] || "") || /電子書/.test(title);
    const category = detectCategoryFromHints(breadTxt + " " + title);

    return {
      store: "博客來",
      title,
      author,
      illustrator,
      publisher,
      publish_date: publishDate,
      isbn,
      list_price: listPrice,
      sale_price: salePrice,
      image_url: imageUrl,
      url: location.href.split("?")[0],
      is_ebook: isEbook,
      category,
    };
  }

  function parseBooksListPage() {
    const items = [];
    const seen = new Set();
    const urlCat = /nbtopm_15|topm_15|輕小說/i.test(location.href + " " + document.title)
      ? "輕小說"
      : (/nbtopm_16|topm_16|漫畫/i.test(location.href + " " + document.title) ? "漫畫" : "");

    const cards = document.querySelectorAll("div.mod.type02_m012 div.item, div.item, li.item, div.table-td");
    cards.forEach((card) => {
      const a = (
        card.querySelector("div.msg h4 a[href*='/products/']")
        || card.querySelector("h4 a[href*='/products/']")
        || card.querySelector("h3 a[href*='/products/']")
        || Array.from(card.querySelectorAll("a[href*='/products/']")).find((el) => cleanText(el.getAttribute("title") || el.textContent).length >= 2)
      );
      if (!a) return;
      const title = cleanText(a.getAttribute("title") || a.textContent);
      if (!title || title.length < 2) return;
      let href = String(a.getAttribute("href") || "").trim();
      if (href.startsWith("//")) href = "https:" + href;
      else if (href.startsWith("/")) href = "https://www.books.com.tw" + href;
      href = href.split("?")[0];
      if (!href.includes("/products/") || seen.has(href)) return;

      const isEbook = /\/products\/E05/i.test(href) || title.includes("電子書");
      let author = "";
      let publisher = "";
      let publishDate = "";
      const infoLi = card.querySelector("li.info");
      if (infoLi) {
        const authA = infoLi.querySelector("a[href*='adv_author'], a");
        if (authA) author = cleanText(authA.textContent);
        const span = infoLi.querySelector("span");
        const spanTxt = cleanText(span ? span.textContent : infoLi.textContent);
        const pubA = span ? span.querySelector("a") : null;
        if (pubA) {
          publisher = cleanPublisher(pubA.textContent);
        } else {
          const pm = spanTxt.match(/出版社[：:\s]*([^,，\s]+)/);
          if (pm) publisher = cleanPublisher(pm[1]);
        }
        publishDate = normalizeDateStr(spanTxt);
      }
      if (!author) {
        const msgLi = card.querySelector("ul.msg li:not(.price_a)");
        if (msgLi) author = cleanText(msgLi.textContent.replace(/^作者[：:\s]*/, ""));
      }
      if (!publishDate) publishDate = normalizeDateStr(card.textContent);

      const priceEl = card.querySelector(".price_box li.set2, ul.price li.set2, ul.msg li.price_a, .price");
      const prices = parsePricePairFromText(priceEl ? priceEl.textContent : card.textContent);
      const imgEl = card.querySelector("img.cover") || card.querySelector("img");
      const imageUrl = unwrapBooksCoverUrl(imgEl ? (imgEl.getAttribute("data-original") || imgEl.getAttribute("data-src") || imgEl.getAttribute("src") || "") : "");

      seen.add(href);
      items.push({
        store: "博客來",
        title,
        author,
        publisher,
        publish_date: publishDate,
        list_price: prices.list_price,
        sale_price: prices.sale_price,
        image_url: imageUrl,
        url: href,
        is_ebook: isEbook,
        category: urlCat || detectCategoryFromHints(title),
      });
    });
    return items;
  }

  // ==================== 2. 誠品線上（eslite.com）商品頁解析器 ====================
  function parseEsliteProductPage() {
    const prodIdM = location.pathname.match(/\/product\/(\d+)/);
    if (!prodIdM) return null;
    const prodId = prodIdM[1];
    const ldBlocks = parseJsonLdBlocks();
    const rawProdLd = ldBlocks.find((x) => x && (x["@type"] === "Product" || (Array.isArray(x["@type"]) && x["@type"].includes("Product")))) || {};
    const breadLd = ldBlocks.find((x) => x && x["@type"] === "BreadcrumbList") || {};

    // Vue SPA 站內切換時，head 內的 SSR JSON-LD／og:image 可能是前一頁殘留，先比對商品 ID 再決定是否採信
    const ldBlob = JSON.stringify(rawProdLd || "");
    const ldMatchesCurrent = Boolean(rawProdLd && rawProdLd.name && (ldBlob.includes(prodId) || !document.querySelector(".product-information h1")));
    const prodLd = ldMatchesCurrent ? rawProdLd : {};

    const h1 = document.querySelector(".product-information h1")
      || document.querySelector("main h1")
      || document.querySelector("h1");
    const h1Text = cleanText(h1 ? h1.textContent : "");
    // 排除尚未載入完成時的空標題或純網站名稱
    const validH1 = (h1Text && h1Text !== "誠品線上" && h1Text !== "eslite") ? h1Text : "";
    const title = validH1 || cleanText(prodLd.name || "");
    if (!title) return null;

    const author = cleanText(document.querySelector('a[data-test-id="author-link"]')?.textContent || "");
    const esSpecAll = cleanText(document.querySelector(".product-information, .books-publication")?.textContent || "");
    const mEsIl = esSpecAll.match(/(?:繪者|插畫|繪師)\s*[：:／/]\s*([^\s/／|｜,，]{1,30})/);
    const illustrator = mEsIl ? cleanText(mEsIl[1]) : "";
    const publisher = cleanPublisher(document.querySelector('a[data-test-id="supplier-link"]')?.textContent || (prodLd.brand && prodLd.brand.name) || "");
    const publishDate = normalizeDateStr(document.querySelector(".books-publication .publicDate")?.textContent || "");

    let isbn = "";
    const specTxt = document.querySelector("#content-998")?.textContent || document.querySelector(".product-specification, .product-detail-content")?.textContent || "";
    const isbnDomM = specTxt.match(/ISBN\s*13\s*[\/／:：]\s*([0-9Xx-]{10,17})/i) || specTxt.match(/ISBN\s*[\/／:：]\s*([0-9Xx-]{10,17})/i);
    if (isbnDomM) isbn = normalizeIsbnStr(isbnDomM[1]);
    if (!isbn && ldMatchesCurrent) {
      isbn = normalizeIsbnStr(prodLd.gtin13 || prodLd.isbn || "");
    }

    const listRaw = document.querySelector(".product-price .pre-product-price")?.textContent || "";
    const saleRaw = document.querySelector(".product-price .item-price")?.textContent || "";
    const listPrice = parseInt(listRaw.replace(/[^\d]/g, ""), 10) || null;
    const salePrice = parseInt(saleRaw.replace(/[^\d]/g, ""), 10) || (prodLd.offers && parseInt(String(prodLd.offers.price || ""), 10)) || null;

    const liveImgEl = document.querySelector(".product-information img.object-contain, .product-slider img, main img.object-contain");
    const liveImgSrc = liveImgEl && liveImgEl.src && !liveImgEl.src.startsWith("data:") ? liveImgEl.src : "";
    const imageUrl = String(
      liveImgSrc
      || (ldMatchesCurrent ? (document.querySelector('link#imagePreload[rel="preload"][as="image"]')?.getAttribute("href") || document.querySelector('meta[property="og:image"]')?.content || (Array.isArray(prodLd.image) ? prodLd.image[0] : prodLd.image) || "") : "")
      || document.querySelector("img.object-contain")?.src
      || ""
    ).trim();

    const breadTxt = cleanText(
      document.querySelector('nav[aria-label="breadcrumb"]')?.textContent
      || (ldMatchesCurrent && Array.isArray(breadLd.itemListElement) ? breadLd.itemListElement.map((x) => x.name).join(" ") : "")
    );
    const activeEbookBlock = document.querySelector(".product-ebook-schema .product-ebook-price-item.green-price-block:not(.disabled)");
    const isEbook = /\/product\/1007/.test(location.pathname) || Boolean(activeEbookBlock) || /電子書/.test(title);
    const category = detectCategoryFromHints(breadTxt + " " + title);

    return {
      store: "誠品線上",
      title,
      author,
      illustrator,
      publisher,
      publish_date: publishDate,
      isbn,
      list_price: listPrice,
      sale_price: salePrice,
      image_url: imageUrl,
      url: location.href.split("?")[0],
      is_ebook: isEbook,
      category,
    };
  }

  // ==================== 3. 金石堂（kingstone.com.tw）商品頁解析器 ====================
  function parseKingstoneProductPage() {
    if (!/\/basic\/\d+/.test(location.pathname)) return null;
    const ldBlocks = parseJsonLdBlocks();
    const prodLd = ldBlocks.find((x) => {
      if (!x) return false;
      const t = x["@type"];
      return t === "Book" || t === "Product" || (Array.isArray(t) && (t.includes("Book") || t.includes("Product")));
    }) || {};

    let title = "";
    const h1 = document.querySelector("h1.pdname_basic");
    if (h1) {
      const clone = h1.cloneNode(true);
      clone.querySelectorAll(".expressDelivery, .badge, span.tag").forEach((el) => el.remove());
      title = cleanText(clone.textContent);
    }
    if (!title) title = cleanText(prodLd.name || "");
    if (!title) return null;

    let author = "";
    let illustrator = "";
    let publisher = "";
    let publishDate = "";
    document.querySelectorAll("ul.basiccol.followarea li.basicunit").forEach((li) => {
      const lbl = cleanText(li.querySelector("span.title_basic")?.textContent || "");
      const txt = cleanText(li.textContent);
      if (!author && lbl.includes("作者")) {
        author = cleanText(li.querySelector("a")?.textContent || txt.replace(/^作者[：:\s]*/, ""));
      } else if (!illustrator && (lbl.includes("繪者") || lbl.includes("插畫") || lbl.includes("繪師"))) {
        illustrator = cleanText(li.querySelector("a")?.textContent || txt.replace(/^(?:繪者|插畫|繪師)[：:\s]*/, ""));
      } else if (!publisher && lbl.includes("出版社")) {
        publisher = cleanPublisher(li.querySelector("a")?.textContent || txt.replace(/^出版社[：:\s]*/, ""));
      } else if (!publishDate && lbl.includes("出版日")) {
        publishDate = normalizeDateStr(txt);
      }
    });
    if (!author && prodLd.author) author = cleanText(Array.isArray(prodLd.author) ? (prodLd.author[0]?.name || "") : (prodLd.author.name || ""));
    if (!publisher && prodLd.publisher) publisher = cleanPublisher(prodLd.publisher.name || (prodLd.brand && prodLd.brand.name) || "");
    if (!publishDate && prodLd.datePublished) publishDate = normalizeDateStr(prodLd.datePublished);

    let isbn = normalizeIsbnStr(prodLd.isbn || prodLd.gtin13 || "");
    if (!isbn) {
      const ths = document.querySelectorAll("#detaildataid li.table_th");
      ths.forEach((th) => {
        if (!isbn && /ISBN/i.test(th.textContent || "")) {
          const td = th.nextElementSibling;
          if (td) isbn = normalizeIsbnStr(td.textContent);
        }
      });
    }

    const listRaw = document.querySelector(".basicunit.price1 s b.sty00")?.textContent || "";
    const saleEl = document.querySelector(".basicunit.price1 b.sty2[data-price]") || document.querySelector(".basicunit.price1 b.sty2");
    const saleRaw = saleEl ? (saleEl.getAttribute("data-price") || saleEl.textContent || "") : "";
    const listPrice = parseInt(listRaw.replace(/[^\d]/g, ""), 10) || null;
    const salePrice = parseInt(saleRaw.replace(/[^\d]/g, ""), 10) || (prodLd.offers && parseInt(String(prodLd.offers.price || ""), 10)) || null;

    let imageUrl = "";
    const picImg = document.querySelector(".sliderGalleryBox ul.my-gallery li.embla__slide picture img:not(.imgFrame)");
    if (picImg && picImg.src) imageUrl = picImg.src;
    else if (Array.isArray(prodLd.image) && prodLd.image[0]) imageUrl = String(prodLd.image[0]);
    else if (typeof prodLd.image === "string") imageUrl = prodLd.image;
    else imageUrl = document.querySelector('meta[property="og:image"]')?.content || "";

    const verNow = cleanText(document.querySelector(".basicarea.version .versionbox.versionNow")?.textContent || "");
    const breadTxt = cleanText(document.querySelector(".basic-category-breadcrumb")?.textContent || "");
    const isEbook = /\/basic\/2800000/.test(location.pathname) || /電子書/.test(verNow) || /電子書/.test(title);
    const category = detectCategoryFromHints(breadTxt + " " + title);

    return {
      store: "金石堂",
      title,
      author,
      illustrator,
      publisher,
      publish_date: publishDate,
      isbn,
      list_price: listPrice,
      sale_price: salePrice,
      image_url: imageUrl,
      url: location.href.split("?")[0],
      is_ebook: isEbook,
      category,
    };
  }

  // ==================== 浮動輔助面板渲染 ====================
  function ensureBar() {
    let el = document.getElementById(BAR_ID);
    if (!el) {
      el = document.createElement("div");
      el.id = BAR_ID;
      el.style.cssText = [
        "position:fixed",
        "right:16px",
        "bottom:16px",
        "z-index:2147483640",
        "max-width:410px",
        "min-width:270px",
        "background:rgba(17,16,15,0.95)",
        "color:#f5f2eb",
        "border:1.5px solid rgba(217,164,65,0.55)",
        "border-radius:14px",
        "padding:12px 14px",
        "box-shadow:0 12px 34px rgba(0,0,0,0.48)",
        "font-family:'Microsoft JhengHei','Segoe UI',system-ui,sans-serif",
        "font-size:12.5px",
        "line-height:1.45",
        "backdrop-filter:blur(10px)",
      ].join(";");
      document.body.appendChild(el);
    }
    return el;
  }

  function removeBar() {
    const el = document.getElementById(BAR_ID);
    if (el) el.remove();
  }

  async function renderProductHelper(book) {
    const bar = ensureBar();
    bar.innerHTML = `<div style="font-weight:800;color:#e8c06a;">📚 BookTracker 連線比對中...</div><div style="font-size:11.5px;color:#a39b8f;margin-top:3px;">${esc(book.store)}｜${esc(book.title.slice(0, 34))}</div>`;

    const m = await api("/api/books/ext_match", "POST", {
      title: book.title,
      isbn: book.isbn,
      url: book.url,
      store: book.store,
      publisher: book.publisher,
      author: book.author || "",
      illustrator: book.illustrator || "",
    });
    if (!m || !m.ok) {
      bar.innerHTML = `
        <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">
          <strong style="color:#fca5a5;">🔴 BookTracker 本機未連線</strong>
          <button type="button" id="bt-tw-close" style="background:transparent;border:none;color:#a39b8f;cursor:pointer;font-size:14px;">✕</button>
        </div>
        <div style="font-size:11.5px;color:#cbd5e1;margin-top:4px;">請確認 BookTracker.exe 已啟動即可於 ${esc(book.store)} 即時查重與一鍵入庫。</div>
      `;
      document.getElementById("bt-tw-close")?.addEventListener("click", removeBar);
      return;
    }

    const st = m.status || "none";
    const ser = m.series_summary || {};
    let headHtml = "";
    let detailHtml = "";
    if (st === "purchased") {
      const hit = (m.matched_purchased && m.matched_purchased[0]) || {};
      const parts = [];
      if (hit.volume) parts.push(`第 ${hit.volume} 集`);
      if (hit.media_type) parts.push(hit.media_type === "實體+電子" ? "📦+📱 雙版本" : (hit.media_type === "電子書" ? "📱 電子書" : "📦 實體書"));
      if (hit.location) parts.push(`🗄️ ${hit.location}`);
      if (hit.purchased_date) parts.push(`購入 ${hit.purchased_date}`);
      headHtml = `<strong style="color:#4ade80;font-size:13.5px;">✅ 已購買（已收錄於藏書）</strong>`;
      detailHtml = `<div style="margin-top:4px;color:#e2e8f0;">${esc(hit.title || book.title)}</div>`
        + (parts.length ? `<div style="margin-top:3px;font-size:11.5px;color:#bbf7d0;">${esc(parts.join(" ｜ "))}</div>` : "");
      bar.style.borderColor = "rgba(34,197,94,0.75)";
    } else if (st === "wishlist") {
      const hit = (m.matched_wishlist && m.matched_wishlist[0]) || {};
      headHtml = `<strong style="color:#fbbf24;font-size:13.5px;">📋 已在待購買清單</strong>`;
      detailHtml = `<div style="margin-top:4px;color:#fef3c7;">${esc(hit.sheet || "待購買清單")}｜${esc(hit.title || book.title)}</div>`;
      bar.style.borderColor = "rgba(245,158,11,0.78)";
    } else {
      headHtml = `<strong style="color:#e8c06a;font-size:13.5px;">🆕 尚未收錄（${book.is_ebook ? "📱 電子書" : "📦 實體書"}）</strong>`;
      detailHtml = `<div style="margin-top:3px;font-size:11.5px;color:#cbd5e1;">${esc(book.publisher || "未標出版社")}${book.isbn ? ` ｜ ISBN ${esc(book.isbn)}` : ""}${book.sale_price ? ` ｜ $${book.sale_price}` : ""}</div>`;
      bar.style.borderColor = "rgba(217,164,65,0.6)";
    }

    const serLine = (ser.owned_count > 0 || ser.wishlist_count > 0)
      ? `<div style="margin-top:5px;padding:4px 8px;border-radius:7px;background:rgba(217,164,65,0.14);color:#fde68a;font-size:11.5px;">⭐ 同系列「${esc(ser.series_name)}」：已購 ${ser.owned_count} 冊${ser.vol_range ? `（${esc(ser.vol_range)}）` : ""}${ser.wishlist_count ? `・待購 ${ser.wishlist_count} 冊` : ""}</div>`
      : "";
    const linkedCircles = Array.isArray(m.linked_circles) ? m.linked_circles : [];
    const circleLine = linkedCircles.length
      ? `<div style="margin-top:5px;padding:4px 8px;border-radius:7px;background:rgba(236,72,153,0.18);border:1px solid rgba(244,114,182,0.4);color:#fbcfe8;font-size:11.5px;">🎨 該繪師／作者關聯同人社團：<strong>${linkedCircles.map((c) => esc(c.circle_name)).join("、")}</strong></div>`
      : "";

    const btnStyle = (bg, fg) => `flex:1;padding:6px 8px;border-radius:8px;border:none;background:${bg};color:${fg};font-weight:800;font-size:12px;cursor:pointer;`;
    bar.innerHTML = `
      <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">
        <div>${headHtml}</div>
        <button type="button" id="bt-tw-close" style="background:transparent;border:none;color:#a39b8f;cursor:pointer;font-size:14px;">✕</button>
      </div>
      ${detailHtml}
      ${serLine}
      ${circleLine}
      <div id="bt-tw-msg" style="font-size:11.5px;color:#93c5fd;margin-top:5px;display:none;"></div>
      <div style="display:flex;gap:6px;margin-top:9px;">
        ${st !== "wishlist" ? `<button type="button" id="bt-tw-add-wl" style="${btnStyle("#d9a441", "#1a1408")}">➕ 加入待購買</button>` : ""}
        <button type="button" id="bt-tw-add-pur" style="${btnStyle("#16a34a", "#ffffff")}">✅ 標記已購買</button>
      </div>
    `;

    document.getElementById("bt-tw-close")?.addEventListener("click", removeBar);
    const bindAdd = (btnId, dest) => {
      const btn = document.getElementById(btnId);
      if (!btn) return;
      btn.addEventListener("click", async () => {
        const msg = document.getElementById("bt-tw-msg");
        btn.disabled = true;
        const origTxt = btn.textContent;
        btn.textContent = "⏳ 寫入中...";
        const res = await api("/api/books/ext_quick_add", "POST", { ...book, destination: dest });
        if (res && res.ok) {
          if (msg) {
            msg.style.display = "block";
            msg.style.color = "#86efac";
            msg.textContent = `✅ 已寫入「${res.destination}」！`;
          }
          setTimeout(() => renderProductHelper(book), 600);
        } else {
          btn.disabled = false;
          btn.textContent = origTxt;
          if (msg) {
            msg.style.display = "block";
            msg.style.color = "#fca5a5";
            msg.textContent = `❌ 寫入失敗：${(res && res.error) || "未知錯誤"}`;
          }
        }
      });
    };
    bindAdd("bt-tw-add-wl", "wishlist_auto");
    bindAdd("bt-tw-add-pur", "purchased");
  }

  function renderBooksListHelper() {
    const items = parseBooksListPage();
    if (!items.length) {
      removeBar();
      return;
    }
    const bar = ensureBar();
    bar.style.borderColor = "rgba(217,164,65,0.68)";
    const physCnt = items.filter((x) => !x.is_ebook).length;
    bar.innerHTML = `
      <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">
        <strong style="color:#e8c06a;font-size:13px;">📚 BookTracker｜博客來新書偵測</strong>
        <button type="button" id="bt-tw-close" style="background:transparent;border:none;color:#a39b8f;cursor:pointer;font-size:14px;">✕</button>
      </div>
      <div style="font-size:11.5px;color:#cbd5e1;margin-top:4px;">
        本頁已偵測到 <strong>${physCnt}</strong> 本實體書籍（總計 ${items.length} 筆），可直接送入「每日新書勾選」自動去重與追蹤比對！
      </div>
      <div id="bt-tw-list-msg" style="font-size:11.5px;margin-top:5px;display:none;"></div>
      <button type="button" id="bt-tw-send-nb" style="width:100%;margin-top:8px;padding:7px 10px;border-radius:8px;border:none;background:#d9a441;color:#1a1408;font-weight:900;font-size:12.5px;cursor:pointer;">📥 送入 BookTracker 每日新書</button>
    `;
    document.getElementById("bt-tw-close")?.addEventListener("click", removeBar);
    document.getElementById("bt-tw-send-nb")?.addEventListener("click", async () => {
      const btn = document.getElementById("bt-tw-send-nb");
      const msg = document.getElementById("bt-tw-list-msg");
      const freshItems = parseBooksListPage();
      btn.disabled = true;
      btn.textContent = "⏳ 正在送入並去重...";
      const res = await api("/api/books/ingest_store_newbooks", "POST", {
        store: "博客來",
        store_id: "books",
        items: freshItems,
      });
      btn.disabled = false;
      btn.textContent = "📥 再次送入本頁新書";
      if (msg) {
        msg.style.display = "block";
        if (res && res.ok) {
          msg.style.color = "#86efac";
          msg.textContent = `✅ 已送入 ${res.received || freshItems.length} 筆（淨新增 ${res.added || 0} 本，每日新書總計 ${res.total_books || 0} 本）！`;
        } else {
          msg.style.color = "#fca5a5";
          msg.textContent = `❌ 送入失敗：${(res && res.error) || "請確認 BookTracker.exe 已開啟"}`;
        }
      }
    });
  }

  let _lastHref = "";
  let _esliteScanToken = 0;
  let _lastEsliteTitle = "";
  let _esliteDomObserver = null;

  function stopEsliteObserver() {
    if (_esliteDomObserver) {
      try { _esliteDomObserver.disconnect(); } catch (_) {}
      _esliteDomObserver = null;
    }
  }

  function waitAndRenderEsliteProduct(targetHref) {
    stopEsliteObserver();
    const token = ++_esliteScanToken;
    const prevTitle = _lastEsliteTitle;
    const startedAt = Date.now();
    let renderedTitle = "";
    let renderedIsbn = "";
    let attempts = 0;

    function tryParseAndRender() {
      if (token !== _esliteScanToken || location.href !== targetHref) {
        stopEsliteObserver();
        return true;
      }
      attempts++;
      const elapsed = Date.now() - startedAt;
      const prod = parseEsliteProductPage();
      if (prod && prod.title) {
        // 若從商品 A 切至商品 B，前 2.2 秒先等 Vue 把舊標題替換掉，避免誤查舊商品
        if (prevTitle && prod.title === prevTitle && elapsed < 2200) {
          return false;
        }
        const needInitial = !renderedTitle;
        const gotBetterIsbn = Boolean(prod.isbn && prod.isbn !== renderedIsbn);
        if (needInitial || gotBetterIsbn) {
          renderedTitle = prod.title;
          renderedIsbn = prod.isbn || "";
          _lastEsliteTitle = prod.title;
          renderProductHelper(prod);
        }
        // 若已取得完整 ISBN 或已等超過 3.5 秒即可停止觀察
        if (prod.isbn || elapsed >= 3500) {
          stopEsliteObserver();
          return true;
        }
        return false;
      }
      if (attempts >= 28 || elapsed >= 14000) {
        stopEsliteObserver();
        return true;
      }
      return false;
    }

    // 1. 立即嘗試一次（SSR 首載可瞬間命中）
    if (tryParseAndRender()) return;

    // 2. 綁定輕量 MutationObserver：Vue 一掛載完商品標題／規格立刻響應（免苦等固定秒數）
    let mutTimer = null;
    try {
      _esliteDomObserver = new MutationObserver(() => {
        if (mutTimer) return;
        mutTimer = setTimeout(() => {
          mutTimer = null;
          tryParseAndRender();
        }, 220);
      });
      if (document.body) {
        _esliteDomObserver.observe(document.body, { childList: true, subtree: true });
      }
    } catch (_) {}

    // 3. 搭配保險輪詢（涵蓋非 body 異動與規格區延遲載入），最長監測 14 秒
    const poll = () => {
      if (token !== _esliteScanToken || location.href !== targetHref) {
        stopEsliteObserver();
        return;
      }
      if (!tryParseAndRender()) {
        setTimeout(poll, attempts < 8 ? 350 : 650);
      }
    };
    setTimeout(poll, 350);
  }

  function scanCurrentPage() {
    const curHref = location.href;
    if (curHref === _lastHref) return;
    _lastHref = curHref;

    if (HOST.includes("books.com.tw")) {
      const prod = parseBooksProductPage();
      if (prod) { renderProductHelper(prod); return; }
      if (/\/web\/books_(?:nb)?topm_|\/web\/sys_|search/i.test(location.href)) {
        renderBooksListHelper();
        return;
      }
      removeBar();
      return;
    }
    if (HOST.includes("eslite.com")) {
      if (/\/product\/\d+/.test(location.pathname)) {
        waitAndRenderEsliteProduct(curHref);
      } else {
        ++_esliteScanToken;
        _lastEsliteTitle = "";
        stopEsliteObserver();
        removeBar();
      }
      return;
    }
    if (HOST.includes("kingstone.com.tw")) {
      const prod = parseKingstoneProductPage();
      if (prod) renderProductHelper(prod);
      else removeBar();
    }
  }

  setTimeout(scanCurrentPage, 250);
  window.addEventListener("popstate", () => setTimeout(scanCurrentPage, 120));
  document.addEventListener("click", () => {
    setTimeout(() => {
      if (location.href !== _lastHref) scanCurrentPage();
    }, 180);
  }, true);
  // 支援 SPA 路由切換（特別是誠品線上 Vue Router pushState）
  setInterval(() => {
    if (location.href !== _lastHref) scanCurrentPage();
  }, 450);
})();
