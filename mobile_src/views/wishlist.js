// =========================================================================
// BookTracker Mobile v5.0.22 — views/wishlist.js
// 待購清單（實體／電子切換、已發售／未發售篩選、雙幣別購物籃批次結帳）
// =========================================================================

let _mwlSortAsc = true;
let _mwlLimit = 80;

function setMobileWlKind(k) {
  _wlKind = k || "physical";
  _mwlLimit = 80;
  renderMobileWishlists();
}

function setMobileRelMode(m) {
  _wlRelMode = m || "released";
  _mwlLimit = 80;
  renderMobileWishlists();
}

function toggleMobileWlSortDir() {
  _mwlSortAsc = !_mwlSortAsc;
  renderMobileWishlists();
}

function renderMobileWishlists() {
  const host = document.getElementById("mwl-list");
  if (!host) return;

  const bPhys = document.getElementById("mwl-tab-phys");
  const bEb = document.getElementById("mwl-tab-eb");
  if (bPhys) {
    bPhys.classList.toggle("on", _wlKind === "physical");
    bPhys.textContent = "📦 實體待購 (" + ((_wlData.physical || []).length) + ")";
  }
  if (bEb) {
    bEb.classList.toggle("on", _wlKind === "ebook");
    bEb.textContent = "📱 電子待購 (" + ((_wlData.ebook || []).length) + ")";
  }
  ["released", "unreleased", "all"].forEach(function (rm) {
    const rb = document.getElementById("mwl-rel-" + rm);
    if (rb) rb.className = "btn btn-sm " + (_wlRelMode === rm ? "btn-pri" : "btn-gray");
  });

  const rawList = (_wlKind === "ebook" ? _wlData.ebook : _wlData.physical) || [];
  const kw = String((document.getElementById("mwl-q") || {}).value || "").trim();
  const today = _mTodayStr();

  const list = rawList.filter(function (it) {
    const dt = String(it.publish_date || "").slice(0, 10);
    if (_wlRelMode === "released" && dt && dt > today) return false;
    if (_wlRelMode === "unreleased" && (!dt || dt <= today)) return false;
    if (kw) {
      const hay = [it.title, it.series_name, it.author, it.illustrator, it.circle, it.publisher, it.isbn].join(" ");
      if (!localFuzzyHit(kw, hay, it.isbn)) return false;
    }
    return true;
  });

  list.sort(function (a, b) {
    const da = String(a.publish_date || "9999-12-31");
    const db = String(b.publish_date || "9999-12-31");
    const cmp = da.localeCompare(db) || String(a.title || "").localeCompare(String(b.title || ""), "zh-Hant");
    return _mwlSortAsc ? cmp : -cmp;
  });

  const sumBar = document.getElementById("mwl-summary");
  if (sumBar) {
    sumBar.innerHTML = "<div class='row' style='justify-content:space-between;align-items:center;'>" +
      "<span>顯示 " + list.length + " 筆待購書</span>" +
      "<button type='button' class='btn btn-gray btn-sm' onclick='toggleMobileWlSortDir()'>" + (_mwlSortAsc ? "🔼 日期近→遠" : "🔽 日期遠→近") + "</button></div>";
  }

  if (!list.length) {
    host.innerHTML = "<div class='card meta' style='text-align:center;padding:22px 12px;'>目前沒有符合條件的待購書目。</div>";
    setupMobileAutoLoad("mob_wishlist", null, function () {});
    updateBasketBar();
    return;
  }

  const visWl = list.slice(0, _mwlLimit);
  let wlHtml = visWl.map(function (it, idx) {
    const key = _wlKind + "::" + (it.book_key || it.title);
    const checked = !!_basketMap[key];
    const dt = String(it.publish_date || "").slice(0, 10);
    const isFuture = dt && dt > today;
    const disp = formatMobileDisplayTitle(it);
    const pills = [renderCreatorPillsMob(it.author, "✍️"), renderCreatorPillsMob(it.illustrator, "🎨"), renderCreatorPillsMob(it.circle, "🎪")].filter(Boolean).join(" ");
    const moveTarget = _wlKind === "physical" ? "ebook" : "physical";
    const moveLabel = _wlKind === "physical" ? "轉電子" : "轉實體";
    const covId = "mwl-cov-" + idx;
    const sens = _mSafeMode && isMobileSensitive(it, classifyMobileCat(it, getBookAttrs(it)));
    const thumbHtml = "<div class='m-wl-thumb" + (sens ? " blur" : "") + "'>" +
      ((_showCovers && it.cover_url) ? "<img id='" + covId + "' alt='' />" : "") +
      "<span>📘</span></div>";

    return "<div class='card' style='padding:10px 11px;" + (checked ? "border-color:var(--m-pri);background:var(--m-psoft);" : "") + "'>" +
      "<div class='row' style='align-items:flex-start;gap:8px;'>" +
      "<label class='m-chk-hit'><input type='checkbox' " + (checked ? "checked" : "") + " onchange=\"toggleBasketItem('" + escAttr(_wlKind) + "','" + escAttr(it.book_key || it.title) + "')\" /></label>" +
      thumbHtml +
      "<div style='flex:1;min-width:0;'>" +
      "<div style='font-weight:800;font-size:.88rem;line-height:1.3;word-break:break-word;'>" + esc(disp.text) + "</div>" +
      "<div class='meta' style='margin-top:3px;'>" +
      (dt ? ("<span class='tag'>" + esc(dt) + (isFuture ? " 未發售" : " 已發售") + "</span> ") : "") +
      [it.publisher, it.sale_price || it.list_price ? fmtMobilePrice(it, it.sale_price || it.list_price) : ""].filter(Boolean).map(esc).join(" · ") +
      "</div>" +
      (pills ? "<div style='margin-top:5px;display:flex;flex-wrap:wrap;gap:4px;'>" + pills + "</div>" : "") +
      "<div class='row' style='margin-top:8px;gap:6px;'>" +
      "<button type='button' class='btn btn-gray btn-sm' style='min-height:34px;' onclick=\"moveWishlistItemMob('" + escAttr(_wlKind) + "','" + escAttr(moveTarget) + "','" + escAttr(it.book_key || it.title) + "')\">⇄ " + moveLabel + "</button>" +
      "<button type='button' class='btn btn-gray btn-sm' style='min-height:34px;' onclick=\"openEditBookSheet('" + escAttr(_wlKind) + "','" + escAttr(it.book_key || it.title) + "')\">✏️ 編輯</button>" +
      "</div></div></div></div>";
  }).join("");
  if (list.length > _mwlLimit) {
    wlHtml += "<button type='button' id='mwl-more-btn' class='btn btn-gray' style='width:100%;margin-top:8px;' onclick='_mwlLimit+=80;renderMobileWishlists()'>➕ 往下滑自動展開待購（剩餘 " + (list.length - _mwlLimit) + "）</button>";
  }
  host.innerHTML = wlHtml;
  setupMobileAutoLoad("mob_wishlist", document.getElementById("mwl-more-btn"), function () {
    _mwlLimit += 80;
    renderMobileWishlists();
  });

  if (_showCovers) {
    visWl.forEach(function (it, idx) {
      if (!it || !it.cover_url) return;
      const img = document.getElementById("mwl-cov-" + idx);
      if (img) loadCoverIntoImg(img, it.cover_url, "wl_" + (it.record_id || it.book_key || it.title));
    });
  }

  updateBasketBar();
}

function toggleBasketItem(bucket, bookKey) {
  const sy = window.scrollY || 0;
  const key = bucket + "::" + bookKey;
  if (_basketMap[key]) delete _basketMap[key];
  else {
    const it = _findLiveMobileRow(bucket, bookKey);
    if (it) _basketMap[key] = { sheet: bucket, item: it };
  }
  renderMobileWishlists();
  if (sy > 0) requestAnimationFrame(function () { window.scrollTo(0, sy); });
}

function clearBasket() {
  _basketMap = {};
  renderMobileWishlists();
}

function updateBasketBar() {
  const bar = document.getElementById("m-basket-bar");
  const txt = document.getElementById("m-basket-txt");
  if (!bar || !txt) return;
  const keys = Object.keys(_basketMap);
  if (!keys.length) {
    bar.classList.remove("show");
    return;
  }
  let sumNtd = 0;
  let sumJpy = 0;
  keys.forEach(function (k) {
    const it = _basketMap[k].item || {};
    const p = Number(it.sale_price || it.list_price || 0) || 0;
    if (isJpyBookMob(it)) sumJpy += p;
    else sumNtd += p;
  });
  txt.textContent = "🛒 已選 " + keys.length + " 本 · " + fmtDualCurrencyMob(sumNtd,sumJpy);
  bar.classList.add("show");
}

function checkoutBasket() {
  const keys = Object.keys(_basketMap);
  if (!keys.length) return;
  const items = keys.map(function (k) {
    const rec = _basketMap[k];
    const it = rec.item || {};
    return {
      sheet: rec.sheet === "ebook" ? "電子書待購買清單" : "待購買清單",
      book_key: it.book_key || it.title,
      title: it.title || "",
      isbn: it.isbn || ""
    };
  });
  showToast("☁️ 正在批次結帳 " + items.length + " 本書籍…");
  google.script.run
    .withSuccessHandler(function (res) {
      if (res && res.ok) {
        _basketMap = {};
        updateBasketBar();
        showToast("✅ 已批次轉移 " + items.length + " 本至已購書庫！");
        syncOfflineCache(true);
      } else showToast("❌ 批次轉移失敗：" + ((res && res.error) || "未知錯誤"), true);
    })
    .withFailureHandler(function (err) { showToast("❌ 批次轉移失敗：" + err, true); })
    .mobileBatchTransferPurchased(items);
}

function moveWishlistItemMob(fromSheet, toSheet, bookKey) {
  const it = _findLiveMobileRow(fromSheet, bookKey);
  if (!it) return;
  showToast("☁️ 正在搬移至" + (toSheet === "ebook" ? "電子待購" : "實體待購") + "…");
  google.script.run
    .withSuccessHandler(function (res) {
      if (res && res.ok) { showToast("✅ 已搬移完成"); syncOfflineCache(true); }
      else showToast("❌ 搬移失敗：" + ((res && res.error) || "未知錯誤"), true);
    })
    .withFailureHandler(function (err) { showToast("❌ 搬移失敗：" + err, true); })
    .mobileMoveWishlist(fromSheet, toSheet, { record_id: it.record_id || "", book_key: it.book_key || "", title: it.title || "", isbn: it.isbn || "" });
}
