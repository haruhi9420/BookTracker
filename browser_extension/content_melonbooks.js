/**
 * BookTracker 同人追書伴侶 — Melonbooks（哈密瓜書店）Content Script
 * 支援：商品詳情頁（含 R18）、社團頁、通常注文履歴／DL購入履歴一鍵匯入、關注社團／作者匯入
 */
(function () {
  if (window.__btMelonInit) return;
  window.__btMelonInit = true;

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
  function cleanCircleName(raw) {
    let s = String(raw || "").replace(/[\u00a0\u3000]+/g, " ").replace(/\s+/g, " ").trim();
    for (let i = 0; i < 3; i++) {
      const nxt = s
        .replace(/\s*[(（\[]\s*(?:作品[数數]|登録[数數]|商品[数數]|該当)\s*[:：]?\s*\d+\s*(?:件|冊|点|作品)?\s*[)）\]]\s*$/i, "")
        .replace(/\s*[(（\[]\s*\d+\s*(?:作品|件|冊|点)\s*[)）\]]\s*$/i, "")
        .replace(/\s*作品[数數]\s*[:：]\s*\d+\s*$/i, "")
        .trim();
      if (nxt === s) break;
      s = nxt;
    }
    return s;
  }
  function isCommercialImprintName(raw) {
    const s = cleanCircleName(raw);
    if (!s) return false;
    return /(?:文庫(?:[A-Za-z0-9Ｊ・\-\s]*)$|コミックス|\bCOMICS?\b|(?:ノベルズ|ノベルス|ノベル)$|^MFC(?:\s|$|・)|(?:キューン|フォワード|ピクシブ)シリーズ$|カドカワBOOKS|MFブックス|PASH!ブックス|メロンブックス|melonbooks|とらのあな|toranoana|KADOKAWA|角川書店|富士見書房|SBクリエイティブ|講談社|集英社|小学館|芳文社|一迅社|秋田書店|白泉社|双葉社|竹書房|ワニマガジン|WANIMAGAZINE|コアマガジン|ジーオーティー|キルタイムコミュニケーション|文苑堂|茜新社|三和出版|富士美出版|エンジェル出版|フランス書院|スクウェア・エニックス|オーバーラップ|ホビージャパン)/i.test(s);
  }
  function cleanMelonCoverUrl(rawUrl) {
    let u = String(rawUrl || "").trim();
    if (!u) return "";
    if (u.startsWith("//")) u = "https:" + u;
    if (/(?:now_printing|noimage|no_image|18ban|adult_alert|caution)/i.test(u)) return "";
    try {
      const parsed = new URL(u, location.origin);
      if (parsed.hostname.includes("melonbooks") && parsed.pathname.includes("resize_image.php")) {
        const imgParam = parsed.searchParams.get("image");
        if (imgParam) {
          // 剝除 &c=1（18禁警示遮罩圖參數）與 &aa=1，還原真實無遮罩封面
          return `https://${parsed.hostname}${parsed.pathname}?image=${encodeURIComponent(imgParam)}`;
        }
      }
      return parsed.href;
    } catch (_) {
      return u;
    }
  }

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
    const sigHtml = (match && match.any_owned_alert)
      ? `<span class="bt-ext-pill sig">${esc(match.any_owned_reason)}</span>`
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
      <div style="margin-top:4px;font-size:12px;color:#cbd5e1;">
        ${originDesc} ｜ 作者：${esc(authors.join(" / ") || "未標示")} ${releaseDate ? `｜ 發行日：${esc(releaseDate)}` : ""} ${price ? `｜ ¥${price}` : ""}
      </div>
      <div class="bt-ext-actions">
        <button type="button" class="bt-ext-btn green" data-dest="purchased">✅ 一鍵收錄「已購買」</button>
        <button type="button" class="bt-ext-btn blue" data-dest="physical">📦 加入「實體待購」</button>
        <button type="button" class="bt-ext-btn teal" data-dest="ebook">📱 加入「電子待購」</button>
        ${(circleName && !isCommercial) ? `<button type="button" class="bt-ext-btn amber" data-act="save-circle">📌 收錄社團↔作者</button>` : ""}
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
        const res = await api("/api/doujin/circles", "POST", { circle_name: circleName, authors, melon_circle_id: melonCircleId });
        msgEl.textContent = (res && res.ok) ? "✅ 已收錄社團↔作者對應表！" : `❌ ${(res && res.error) || "失敗"}`;
        cBtn.disabled = false;
      });
    }

    const anchor = document.querySelector(".item-header") || titleEl.parentElement;
    if (anchor) anchor.insertAdjacentElement("afterend", banner);
  }

  // ==================== 2. 社團頁 (/circle/index.php) ====================
  async function handleCirclePage() {
    const cidMatch = location.search.match(/circle_id=(\d+)/);
    const melonCircleId = cidMatch ? cidMatch[1] : "";
    const h1 = document.querySelector("h1.page-header.exception") || document.querySelector("h1.page-header");
    const circleName = cleanCircleName(textOf(h1));
    if (!circleName) return;

    const authors = [];
    let pixivUrl = "";
    let twitterUrl = "";
    let siteUrl = "";
    document.querySelectorAll("table tr").forEach((tr) => {
      const th = textOf(tr.querySelector("th"));
      const tdEl = tr.querySelector("td");
      const td = textOf(tdEl);
      if (th.includes("ペンネーム") || th.includes("作家")) {
        td.split(/[,、/\n]+/).forEach((x) => { const s = x.trim(); if (s && s !== "-" && !authors.includes(s)) authors.push(s); });
      }
      if (tdEl) {
        tdEl.querySelectorAll("a[href]").forEach((a) => {
          const h = a.href || "";
          if (h.includes("pixiv.net") && !pixivUrl) pixivUrl = h;
          else if ((h.includes("twitter.com") || h.includes("x.com")) && !twitterUrl) twitterUrl = h;
          else if (th.includes("ホームページ") && h.startsWith("http") && !siteUrl) siteUrl = h;
        });
      }
    });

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
    api("/api/doujin/works/ingest", "POST", { source: "manual_browse", circles: [circleObj], works });

    const cMatch = await api("/api/doujin/match", "POST", { circle_name: circleName, melon_circle_id: melonCircleId, authors });
    const banner = document.createElement("div");
    banner.className = "bt-ext-banner" + (cMatch && cMatch.any_owned_alert ? " st-sig" : "");
    banner.innerHTML = `
      <div class="bt-ext-row">
        <span class="bt-ext-title">📚 BookTracker 社團偵測：${esc(circleName)}</span>
        ${(cMatch && cMatch.creator_owned_count > 0)
          ? `<span class="bt-ext-pill sig">✍️ 已收藏此社團／作者作品共 ${cMatch.creator_owned_count} 本</span>`
          : `<span class="bt-ext-pill new">尚無此社團已購紀錄</span>`}
        <span style="font-size:12px;color:#93c5fd;">本頁已自動同步 ${works.length} 筆作品至本機目錄</span>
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
      // 向下相容尚未重啟之本機 BookTracker：自動改查 /api/sheet/cached 並於前端比對
      useLegacyFallback = true;
      const cached = await api("/api/sheet/cached", "GET");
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
      const res = await api("/api/doujin/circles", "POST", { circles });
      msg.textContent = (res && res.ok) ? `✅ 已同步（新增 ${res.added}・更新 ${res.updated}）` : `❌ ${(res && res.error) || "失敗"}`;
      btn.disabled = false;
    });
    const listWrap = document.querySelector(".circle-list") || items[0].parentElement;
    if (listWrap) listWrap.insertAdjacentElement("beforebegin", banner);
  }

  const p = location.pathname;
  if (p.includes("/detail/detail.php")) handleDetailPage();
  else if (p.includes("/circle/index.php")) handleCirclePage();
  else if (p.includes("/mypage/history.php") || p.includes("/mypage/dl_history.php")) handleHistoryPage();
  else if (p.includes("/mypage/favorite_circle.php") || p.includes("/mypage/favorite_author.php")) handleFavoritesPage();
})();
