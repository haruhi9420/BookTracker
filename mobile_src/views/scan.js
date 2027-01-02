// =========================================================================
// BookTracker Mobile v5.0.22 — views/scan.js
// 條碼掃描（ZXing WASM + BarcodeDetector）、台灣 IP 雙源直查 + GAS 查書、
// 候選比對與一鍵入庫表單
// =========================================================================

let _lastCandidates = [];
let _lastSearchQuery = "";
let _lastMatchedItems = [];

function normalizeIsbnMob(v) {
  return String(v || "").replace(/[^0-9Xx]/g, "").toUpperCase();
}

function isValidIsbn13(s) {
  if (!/^(978|979)\d{10}$/.test(s)) return false;
  let sum = 0;
  for (let i = 0; i < 12; i++) sum += parseInt(s[i], 10) * (i % 2 === 0 ? 1 : 3);
  return ((10 - (sum % 10)) % 10) === parseInt(s[12], 10);
}

function pickBestIsbn(rawList) {
  const cands = (rawList || []).map(function (x) { return normalizeIsbnMob(x); }).filter(Boolean);
  for (let i = 0; i < cands.length; i++) if (isValidIsbn13(cands[i])) return cands[i];
  for (let j = 0; j < cands.length; j++) if (/^(978|979)\d{10}$/.test(cands[j])) return cands[j];
  for (let k = 0; k < cands.length; k++) if (/^\d{10,13}$/.test(cands[k])) return cands[k];
  return cands[0] || "";
}

async function onPhotoPicked(ev, targetTab) {
  const inputEl = (ev && ev.target) ? ev.target : ev;
  const file = inputEl && inputEl.files && inputEl.files[0];
  if (!file) return;
  setStatus("📷 正在辨識照片中的書籍條碼…", "info");
  const found = [];
  try {
    if (typeof BarcodeDetector !== "undefined") {
      try {
        const bmp = await createImageBitmap(file);
        const det = new BarcodeDetector({ formats: ["ean_13", "ean_8", "code_128", "upc_a", "qr_code"] });
        const res = await det.detect(bmp);
        (res || []).forEach(function (r) { if (r && r.rawValue) found.push(r.rawValue); });
        if (bmp && bmp.close) bmp.close();
      } catch (_) {}
    }
    if (!found.length && window.ZXingWASM && typeof window.ZXingWASM.readBarcodesFromImageFile === "function") {
      try {
        const zres = await window.ZXingWASM.readBarcodesFromImageFile(file, {
          tryHarder: true,
          formats: ["EAN-13", "EAN-8", "Code128", "UPC-A"]
        });
        (zres || []).forEach(function (r) { if (r && r.text) found.push(r.text); });
      } catch (_) {}
    }
  } catch (err) {
    setStatus("條碼辨識失敗：" + err, "err");
  } finally {
    if (inputEl) inputEl.value = "";
  }
  const best = pickBestIsbn(found);
  if (best) {
    if (targetTab === "pur") {
      const pInp = document.getElementById("mpur-q");
      if (pInp) pInp.value = best;
      resetPurLimitAndRender();
      showToast("✅ 已掃描條碼篩選書架：" + best);
      return;
    }
    if (targetTab === "wl") {
      const wInp = document.getElementById("mwl-q");
      if (wInp) wInp.value = best;
      renderMobileWishlists();
      showToast("✅ 已掃描條碼篩選待購：" + best);
      return;
    }
    const inp = document.getElementById("q");
    if (inp) inp.value = best;
    setStatus("✅ 掃描成功：" + best + "，正在比對書庫…", "ok");
    doSearch();
  } else {
    setStatus("⚠️ 照片中未偵測到清晰條碼，請靠近對焦重拍或手動輸入 ISBN / 書名。", "err");
  }
}

function localLookup(q) {
  const raw = String(q || "").trim();
  const qIsbn = normalizeIsbnMob(raw);
  const isIsbnLike = /^(978|979)\d{10}$/.test(qIsbn) || /^\d{10}$/.test(qIsbn);
  const hits = [];
  function scanArr(arr, bucket, label) {
    for (let i = 0; i < (arr || []).length; i++) {
      const it = arr[i];
      if (!it) continue;
      let matched = false;
      if (isIsbnLike && it.isbn && normalizeIsbnMob(it.isbn) === qIsbn) {
        matched = true;
      } else if (!isIsbnLike) {
        const hay = [it.title, it.series_name, it.author, it.illustrator, it.circle, it.isbn, it.publisher].join(" ");
        if (localFuzzyHit(raw, hay, it.isbn)) matched = true;
      }
      if (matched) hits.push({ bucket: bucket, bucketLabel: label, item: it });
    }
  }
  scanArr(_purData, "purchased", "已購書庫");
  scanArr(_wlData.physical, "physical", "實體待購");
  scanArr(_wlData.ebook, "ebook", "電子待購");
  return hits;
}

function doSearch() {
  const inp = document.getElementById("q");
  const q = String(inp ? inp.value : "").trim();
  if (!q) {
    showToast("請輸入 ISBN、東立書號或書名關鍵字");
    return;
  }
  _lastSearchQuery = q;
  _lastCandidates = [];
  const hits = localLookup(q);
  _lastMatchedItems = hits;
  const box = document.getElementById("out");
  if (!box) return;

  const autoExt = !(document.getElementById("chk-auto-ext") && !document.getElementById("chk-auto-ext").checked);
  if (hits.length > 0) {
    setStatus("📚 書庫比對完成：找到 " + hits.length + " 筆相關紀錄", "ok");
    renderRes(q, hits, null, null);
  } else if (autoExt) {
    setStatus("🔍 本機書庫尚未收錄「" + q + "」，正在連線 7 大書源查詢…", "info");
    box.innerHTML = "<div class='card'><div class='meta' style='text-align:center;padding:12px 0;'>⏳ 正在查詢誠品／openBD／金石堂／讀冊／國圖／東立…</div></div>";
    doOnlineLookup(q);
  } else {
    setStatus("ℹ️ 本機書庫無此書（已關閉自動連網反查）", "info");
    renderRes(q, [], [], []);
  }
}

async function fetchMobileDirectSources(q) {
  const raw = String(q || "").trim();
  const cleanIsbn = normalizeIsbnMob(raw);
  const isIsbn = /^(978|979)\d{10}$/.test(cleanIsbn) || /^\d{10}$/.test(cleanIsbn);
  const out = { candidates: [], diag: [] };

  try {
    const esUrl = "https://holmes.eslite.com/v1/search?q=" + encodeURIComponent(isIsbn ? cleanIsbn : raw) + "&page_size=8&page_no=1";
    const ctrl1 = typeof AbortController !== "undefined" ? new AbortController() : null;
    const t1 = ctrl1 ? setTimeout(function () { try { ctrl1.abort(); } catch (_) {} }, 5500) : null;
    const r1 = await fetch(esUrl, { signal: ctrl1 ? ctrl1.signal : undefined });
    if (t1) clearTimeout(t1);
    if (r1.ok) {
      const j1 = await r1.json();
      const prods = (j1 && (j1.results || j1.products)) || [];
      let cnt1 = 0;
      prods.forEach(function (p) {
        const title = String(p.name || "").trim();
        if (!title) return;
        const isbn = normalizeIsbnMob(p.isbn13 || p.isbn10 || p.isbn || p.ean || "");
        if (isIsbn && isbn && isbn !== cleanIsbn) return;
        let pubDate = "";
        const rawDt = String(p.publish_time || p.manufacturer_date || p.release_date || "");
        const mUs = rawDt.match(/^(\d{1,2})\/(\d{1,2})\/(\d{4})/);
        if (mUs) pubDate = mUs[3] + "-" + ("0" + mUs[1]).slice(-2) + "-" + ("0" + mUs[2]).slice(-2);
        else if (/^\d{4}-\d{2}-\d{2}/.test(rawDt)) pubDate = rawDt.slice(0, 10);
        let img = String(p.product_photo_url || "");
        if (img && img.indexOf("http") !== 0) img = "https://s.eslite.com" + img;
        const auVal = Array.isArray(p.authors) ? p.authors.join(" / ") : String(p.author || p.authors || "").trim();
        const pubVal = Array.isArray(p.manufacturers) ? (p.manufacturers[0] || "") : String(p.manufacturer || p.manufacturers || p.supplier || "").trim();
        const pidVal = p.id || p.eslite_sn || "";
        out.candidates.push({
          title: title,
          author: auVal,
          illustrator: Array.isArray(p.painter) ? p.painter.join(" / ") : String(p.painter || "").trim(),
          publisher: String(pubVal).trim(),
          publish_date: pubDate,
          list_price: Number(p.mprice || p.retail_price || p.price || p.final_price || 0) || 0,
          sale_price: Number(p.final_price || p.price || 0) || 0,
          isbn: isbn || (isIsbn ? cleanIsbn : ""),
          image_url: img,
          url: pidVal ? ("https://www.eslite.com/product/" + pidVal) : "",
          store: "誠品(手機直連)"
        });
        cnt1++;
      });
      out.diag.push({ source: "誠品(手機直連)", ok: true, count: cnt1 });
    } else {
      out.diag.push({ source: "誠品(手機直連)", ok: false, count: 0, note: "HTTP " + r1.status });
    }
  } catch (e1) {
    out.diag.push({ source: "誠品(手機直連)", ok: false, count: 0, note: (e1 && e1.name === "AbortError") ? "逾時" : "CORS/網路" });
  }

  if (isIsbn && cleanIsbn.indexOf("9784") === 0) {
    try {
      const obUrl = "https://api.openbd.jp/v1/get?isbn=" + encodeURIComponent(cleanIsbn);
      const r2 = await fetch(obUrl);
      if (r2.ok) {
        const j2 = await r2.json();
        const item2 = Array.isArray(j2) && j2[0] && j2[0].summary ? j2[0].summary : null;
        if (item2 && item2.title) {
          let pd2 = String(item2.pubdate || "");
          if (/^\d{8}$/.test(pd2)) pd2 = pd2.slice(0, 4) + "-" + pd2.slice(4, 6) + "-" + pd2.slice(6, 8);
          else if (/^\d{6}$/.test(pd2)) pd2 = pd2.slice(0, 4) + "-" + pd2.slice(4, 6);
          out.candidates.push({
            title: String(item2.title || "").trim(),
            author: String(item2.author || "").trim(),
            illustrator: "",
            publisher: String(item2.publisher || "").trim(),
            publish_date: pd2,
            list_price: 0,
            sale_price: 0,
            isbn: cleanIsbn,
            image_url: String(item2.cover || "").trim(),
            url: "",
            store: "openBD(手機直連)"
          });
          out.diag.push({ source: "openBD(手機直連)", ok: true, count: 1 });
        } else {
          out.diag.push({ source: "openBD(手機直連)", ok: true, count: 0 });
        }
      }
    } catch (_) {
      out.diag.push({ source: "openBD(手機直連)", ok: false, count: 0, note: "網路異常" });
    }
  }
  return out;
}

function _mergeMobileCands(directList, gasList) {
  const out = [];
  const seen = {};
  function pushOne(c) {
    if (!c || !c.title) return;
    const key = (normalizeIsbnMob(c.isbn) || "") + "|" + String(c.title).toLowerCase().replace(/\s+/g, "") + "|" + String(c.store || "");
    if (seen[key]) return;
    seen[key] = true;
    out.push(c);
  }
  (directList || []).forEach(pushOne);
  (gasList || []).forEach(pushOne);
  return out;
}

function _fmtMobileDiag(diagArr) {
  if (!Array.isArray(diagArr) || !diagArr.length) return "";
  return diagArr.map(function (d) {
    const name = esc(d.source || d.name || "來源");
    if (d.count > 0) return "<span style='color:#16a34a;font-weight:700;'>✓ " + name + "(" + d.count + ")</span>";
    if (d.ok === false || d.error || d.note) return "<span style='color:var(--m-muted);'>✗ " + name + (d.note ? ":" + esc(d.note) : "") + "</span>";
    return "<span style='color:var(--m-muted);'>· " + name + "(0)</span>";
  }).join(" ");
}

function doOnlineLookup(q) {
  const query = String(q || _lastSearchQuery || "").trim();
  if (!query) return;
  _lastSearchQuery = query;
  setStatus("🌐 正在平行查詢手機直連與雲端書源…", "info");

  const cleanQIsbn = normalizeIsbnMob(query);
  const qIsbnArg = (/^(978|979)\d{10}$/.test(cleanQIsbn) || /^\d{10}$/.test(cleanQIsbn)) ? cleanQIsbn : "";
  const directPromise = fetchMobileDirectSources(query).catch(function () { return { candidates: [], diag: [] }; });
  const gasPromise = new Promise(function (resolve) {
    google.script.run
      .withSuccessHandler(function (res) { resolve(res || {}); })
      .withFailureHandler(function (err) { resolve({ ok: false, error: String(err), candidates: [], diagnostics: [] }); })
      .mobileSearchOnline(query, qIsbnArg);
  });

  Promise.all([directPromise, gasPromise]).then(function (pair) {
    const direct = pair[0] || { candidates: [], diag: [] };
    const gasRes = pair[1] || {};
    const merged = _mergeMobileCands(direct.candidates, gasRes.candidates || []);
    const allDiag = (direct.diag || []).concat(Array.isArray(gasRes.diagnostics) ? gasRes.diagnostics : []);
    _lastCandidates = merged;
    if (merged.length > 0) setStatus("✅ 找到 " + merged.length + " 筆線上書目候選，請確認後入庫", "ok");
    else setStatus("ℹ️ 查無線上書目，可改用博客來網頁查詢或手動建檔", "info");
    renderRes(query, _lastMatchedItems, merged, allDiag);
  });
}

function renderEntryCard(hit, idx) {
  const it = hit.item || {};
  const badgeCls = hit.bucket === "purchased" ? "badge-ok" : (hit.bucket === "ebook" ? "badge-info" : "badge-warn");
  const disp = formatMobileDisplayTitle(it);
  const pills = [renderCreatorPillsMob(it.author, "✍️"), renderCreatorPillsMob(it.illustrator, "🎨"), renderCreatorPillsMob(it.circle, "🎪")].filter(Boolean).join(" ");
  const metaParts = [];
  if (it.publisher) metaParts.push(esc(it.publisher));
  if (it.publish_date) metaParts.push(esc(it.publish_date));
  if (it.isbn) metaParts.push("ISBN " + esc(it.isbn));
  if (it.sale_price || it.list_price) metaParts.push(fmtMobilePrice(it, it.sale_price || it.list_price));

  let actions = "";
  if (hit.bucket === "physical" || hit.bucket === "ebook") {
    actions += "<button type='button' class='btn btn-pri btn-sm' onclick='markBoughtLocal(" + idx + ")'>✅ 標記已買</button>";
  }
  actions += "<button type='button' class='btn btn-gray btn-sm' onclick=\"openEditBookSheet('" + escAttr(hit.bucket) + "','" + escAttr(it.book_key || it.title) + "')\">✏️ 編輯</button>";

  return "<div class='card'>" +
    "<div style='display:flex;gap:6px;flex-wrap:wrap;margin-bottom:4px;'>" +
    "<span class='tag " + badgeCls + "'>" + esc(hit.bucketLabel) + "</span>" +
    (disp.isSigned ? "<span class='tag'>✍️ 簽名</span>" : "") +
    (isMobileCompletedBook(it) ? "<span class='tag'>🏁 完結</span>" : "") +
    "</div>" +
    "<div style='font-weight:800;font-size:.95rem;word-break:break-word;'>" + esc(disp.text) + "</div>" +
    (metaParts.length ? "<div class='meta' style='margin-top:3px;'>" + metaParts.join(" · ") + "</div>" : "") +
    (pills ? "<div style='margin-top:6px;display:flex;flex-wrap:wrap;gap:4px;'>" + pills + "</div>" : "") +
    "<div class='row' style='margin-top:8px;'>" + actions + "</div>" +
    "</div>";
}

function renderRes(query, hits, cands, diagArr) {
  const box = document.getElementById("out");
  if (!box) return;
  let html = "";
  const bklUrl = "https://search.books.com.tw/search/query/key/" + encodeURIComponent(query) + "/cat/all";

  if (hits && hits.length) {
    html += "<div class='row' style='justify-content:space-between;align-items:center;margin:6px 2px;'>" +
      "<strong style='font-size:.82rem;'>📚 純查表單（0 消耗）命中（" + hits.length + "）</strong>" +
      "<button type='button' class='btn btn-gray btn-sm' onclick=\"doOnlineLookup('" + escAttr(query) + "')\">🌐 連網搜尋 7 大書庫並核對錄入</button></div>";
    for (let i = 0; i < Math.min(hits.length, 30); i++) html += renderEntryCard(hits[i], i);
  }

  if (cands !== null) {
    html += "<div class='row' style='justify-content:space-between;align-items:center;margin:8px 2px;'>" +
      "<strong style='font-size:.82rem;'>🌐 線上書源候選（" + cands.length + "）</strong>" +
      "<a class='btn btn-gray btn-sm' href='" + escAttr(bklUrl) + "' target='_blank' rel='noopener' style='text-decoration:none;'>🔗 博客來查詢</a></div>";
    if (diagArr && diagArr.length) {
      html += "<div class='card' style='padding:8px 10px;font-size:.72rem;line-height:1.6;'>" + _fmtMobileDiag(diagArr) + "</div>";
    }
    if (cands.length > 0) {
      html += "<div class='chips' style='margin-bottom:8px;'>";
      cands.slice(0, 8).forEach(function (c, idx) {
        html += "<button type='button' class='chip " + (idx === 0 ? "on" : "") + "' id='cand-chip-" + idx + "' onclick='applyCand(" + idx + ")'>" +
          esc((c.store || "來源") + "：" + String(c.title || "").slice(0, 14)) + "</button>";
      });
      html += "</div><div id='online-form-wrap'></div>";
    } else {
      const gUrl = "https://www.google.com/search?q=" + encodeURIComponent(query);
      html += "<div class='card' style='text-align:center;'>" +
        "<div class='meta' style='margin-bottom:10px;'>查無直接命中的線上書目，可直接開啟博客來或 Google 確認書名，或手動建立書目。</div>" +
        "<div class='row' style='justify-content:center;'>" +
        "<a class='btn btn-pri btn-sm' href='" + escAttr(bklUrl) + "' target='_blank' rel='noopener' style='text-decoration:none;'>🔗 開啟博客來搜尋</a>" +
        "<a class='btn btn-blue btn-sm' href='" + escAttr(gUrl) + "' target='_blank' rel='noopener' style='text-decoration:none;'>🔎 用 Google 搜尋此條碼／書名</a>" +
        "<button type='button' class='btn btn-gray btn-sm' onclick=\"openManualWithQuery('" + escAttr(query) + "')\">✍️ 直接手動錄入（保留此條碼／書名・免等連網）</button>" +
        "</div></div>";
    }
  }

  box.innerHTML = html;
  if (cands && cands.length > 0) fillOnlineForm(cands[0], 0);
}

function applyCand(idx) {
  const c = _lastCandidates[idx];
  if (!c) return;
  for (let i = 0; i < _lastCandidates.length; i++) {
    const el = document.getElementById("cand-chip-" + i);
    if (el) el.classList.toggle("on", i === idx);
  }
  fillOnlineForm(c, idx);
}

function fillOnlineForm(c) {
  const wrap = document.getElementById("online-form-wrap");
  if (!wrap) return;
  const book = c || {};
  const sens = _mSafeMode && isMobileSensitive(book, classifyMobileCat(book, getBookAttrs(book)));
  const covHtml = book.image_url
    ? "<div class='m-wl-thumb" + (sens ? " blur" : "") + "' style='width:60px;height:86px;border-radius:8px;'>" +
      "<img id='mscan-preview-cov' referrerpolicy='no-referrer' alt='' /><span>📘</span></div>"
    : "";
  const catOpts = ["<option value=''>自動分類</option>", "<option value='manga'>商業漫畫</option>", "<option value='novel'>輕小說</option>", "<option value='doujin'>同人誌</option>"];
  (_customShelfCats || []).forEach(function (cc) {
    const nm = typeof cc === "string" ? cc : (cc && cc.name);
    if (nm) catOpts.push("<option value='" + escAttr(nm) + "'>" + esc(nm) + "</option>");
  });

  wrap.innerHTML = "<div class='card'>" +
    "<div class='row' style='align-items:flex-start;margin-bottom:8px;'>" + covHtml +
    "<div style='flex:1;min-width:0;'><span class='tag'>" + esc(book.store || "手動建檔") + "</span>" +
    "<div class='meta' style='margin-top:4px;'>確認欄位無誤後，一鍵加入已購或待購清單</div></div></div>" +
    "<label class='flbl'>書名 *</label><input id='add-title' value='" + escAttr(book.title || "") + "' />" +
    "<div class='row'>" +
    "<div style='flex:1;'><label class='flbl'>作者</label><input id='add-author' value='" + escAttr(book.author || "") + "' /></div>" +
    "<div style='flex:1;'><label class='flbl'>繪師</label><input id='add-illustrator' value='" + escAttr(book.illustrator || "") + "' /></div>" +
    "</div>" +
    "<div style='text-align:right;margin:-4px 0 6px;'><button type='button' class='btn btn-gray btn-sm' onclick='swapMobFields()'>⇄ 互換作者／繪師</button></div>" +
    "<div class='row'>" +
    "<div style='flex:1;'><label class='flbl'>出版社／社團</label><input id='add-pub' value='" + escAttr(book.publisher || "") + "' /></div>" +
    "<div style='flex:1;'><label class='flbl'>ISBN</label><input id='add-isbn' value='" + escAttr(book.isbn || "") + "' /></div>" +
    "</div>" +
    "<div class='row'>" +
    "<div style='flex:1;'><label class='flbl'>出版日</label><input id='add-date' value='" + escAttr(book.publish_date || "") + "' placeholder='YYYY-MM-DD' /></div>" +
    "<div style='flex:1;'><label class='flbl'>定價</label><input id='add-listp' type='number' value='" + escAttr(book.list_price || "") + "' /></div>" +
    "<div style='flex:1;'><label class='flbl'>售價</label><input id='add-salep' type='number' value='" + escAttr(book.sale_price || book.list_price || "") + "' /></div>" +
    "</div>" +
    "<div class='row'>" +
    "<div style='flex:1;'><label class='flbl'>版本</label><input id='add-ed' value='" + escAttr(book.edition || "普通版") + "' /></div>" +
    "<div style='flex:1;'><label class='flbl'>書架分類</label><select id='add-cat'>" + catOpts.join("") + "</select></div>" +
    "</div>" +
    "<div class='row' style='gap:14px;margin:4px 0 10px;'>" +
    "<label style='font-size:.82rem;font-weight:700;display:flex;align-items:center;gap:4px;'><input type='checkbox' id='add-signed' style='width:16px;height:16px;margin:0;' /> ✍️ 簽名本</label>" +
    "<label style='font-size:.82rem;font-weight:700;display:flex;align-items:center;gap:4px;'><input type='checkbox' id='add-completed' style='width:16px;height:16px;margin:0;' /> 🏁 完結卷</label>" +
    "</div>" +
    "<input type='hidden' id='add-img' value='" + escAttr(book.image_url || "") + "' />" +
    "<input type='hidden' id='add-url' value='" + escAttr(book.url || "") + "' />" +
    "<input type='hidden' id='add-store' value='" + escAttr(book.store || "手機入庫") + "' />" +
    "<div class='row'>" +
    "<button type='button' class='btn btn-pri' style='flex:1;' onclick=\"quickCommit('purchased')\">✅ 加入已購</button>" +
    "<button type='button' class='btn btn-blue' style='flex:1;' onclick=\"quickCommit('physical')\">🛒 實體待購</button>" +
    "<button type='button' class='btn btn-teal' style='flex:1;' onclick=\"quickCommit('ebook')\">📱 電子待購</button>" +
    "</div></div>";
  if (book.image_url) {
    const pvImg = document.getElementById("mscan-preview-cov");
    if (pvImg) loadCoverIntoImg(pvImg, book.image_url, "scan_" + (book.isbn || book.title || book.image_url));
  }
}

function swapMobFields() {
  const a = document.getElementById("add-author");
  const b = document.getElementById("add-illustrator");
  if (!a || !b) return;
  const tmp = a.value;
  a.value = b.value;
  b.value = tmp;
  showToast("已互換作者與繪師欄位");
}

function quickCommit(target) {
  const title = String((document.getElementById("add-title") || {}).value || "").trim();
  if (!title) return showToast("書名為必填欄位", true);
  const modeMap = {
    purchased: "purchased_physical",
    physical: "wishlist_physical",
    ebook: "wishlist_ebook"
  };
  const destMode = modeMap[target] || target || "purchased_physical";
  const selCat = String((document.getElementById("add-cat") || {}).value || "").trim();
  const imgUrl = String((document.getElementById("add-img") || {}).value || "").trim();
  const payload = {
    title: title,
    author: String((document.getElementById("add-author") || {}).value || "").trim(),
    illustrator: String((document.getElementById("add-illustrator") || {}).value || "").trim(),
    publisher: String((document.getElementById("add-pub") || {}).value || "").trim(),
    isbn: normalizeIsbnMob((document.getElementById("add-isbn") || {}).value || ""),
    publish_date: String((document.getElementById("add-date") || {}).value || "").trim(),
    list_price: Number((document.getElementById("add-listp") || {}).value || 0) || 0,
    sale_price: Number((document.getElementById("add-salep") || {}).value || 0) || 0,
    edition: String((document.getElementById("add-ed") || {}).value || "普通版").trim(),
    note: applyMobileNoteCat("", selCat),
    signed_book: !!(document.getElementById("add-signed") && document.getElementById("add-signed").checked),
    completed_book: !!(document.getElementById("add-completed") && document.getElementById("add-completed").checked),
    image_url: imgUrl,
    cover_url: imgUrl,
    url: String((document.getElementById("add-url") || {}).value || "").trim(),
    store: String((document.getElementById("add-store") || {}).value || "手機入庫").trim(),
    media_type: destMode === "wishlist_ebook" || destMode === "purchased_ebook" ? "電子書" : "實體書"
  };
  setStatus("☁️ 正在寫入雲端試算表…", "info");
  google.script.run
    .withSuccessHandler(function (res) {
      if (res && res.ok) {
        showToast("✅ 已成功加入" + (destMode.indexOf("purchased") === 0 ? "已購書庫" : (destMode === "wishlist_ebook" ? "電子待購" : "實體待購")));
        setStatus("✅ 入庫完成，正在同步最新雲端索引…", "ok");
        syncOfflineCache(true);
      } else {
        setStatus("❌ 入庫失敗：" + ((res && res.error) || "未知錯誤"), "err");
      }
    })
    .withFailureHandler(function (err) { setStatus("❌ 雲端寫入失敗：" + err, "err"); })
    .mobileQuickAddBook(payload, destMode);
}

function markBoughtLocal(idx) {
  const hit = _lastMatchedItems[idx];
  if (!hit || !hit.item) return;
  const it = hit.item;
  setStatus("☁️ 正在轉移至已購書庫…", "info");
  google.script.run
    .withSuccessHandler(function (res) {
      if (res && res.ok) {
        showToast("✅ 已移至已購書庫！");
        syncOfflineCache(true);
      } else {
        setStatus("❌ 轉移失敗：" + ((res && res.error) || "未知錯誤"), "err");
      }
    })
    .withFailureHandler(function (err) { setStatus("❌ 轉移失敗：" + err, "err"); })
    .mobileBatchTransferPurchased([{
      sheet: hit.bucket === "ebook" ? "電子書待購買清單" : "待購買清單",
      book_key: it.book_key || it.title,
      title: it.title,
      isbn: it.isbn || ""
    }]);
}

function openManualForm() {
  openManualWithQuery("");
}

function openManualWithQuery(q) {
  const box = document.getElementById("out");
  if (!box) return;
  const raw = String(q || "").trim();
  const cleanIsbn = normalizeIsbnMob(raw);
  const isIsbn = /^(978|979)\d{10}$/.test(cleanIsbn) || /^\d{10}$/.test(cleanIsbn);
  box.innerHTML = "<div id='online-form-wrap'></div>";
  fillOnlineForm({ title: isIsbn ? "" : raw, isbn: isIsbn ? cleanIsbn : "", store: "手動建檔" });
}
