// =========================================================================
// BookTracker Mobile v5.0.5 — views/wishlist.js
// 待購清單（實體／電子切換、已發售／未發售篩選、雙幣別購物籃批次結帳）
// =========================================================================

let _mwlSortAsc = true;

function setMobileWlKind(k) {
  _wlKind = k || "physical";
  renderMobileWishlists();
}

function setMobileRelMode(m) {
  _wlRelMode = m || "released";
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
    updateBasketBar();
    return;
  }

  host.innerHTML = list.slice(0, 120).map(function (it) {
    const key = _wlKind + "::" + (it.book_key || it.title);
    const checked = !!_basketMap[key];
    const dt = String(it.publish_date || "").slice(0, 10);
    const isFuture = dt && dt > today;
    const disp = formatMobileDisplayTitle(it);
    const pills = [renderCreatorPillsMob(it.author, "✍️"), renderCreatorPillsMob(it.illustrator, "🎨"), renderCreatorPillsMob(it.circle, "🎪")].filter(Boolean).join(" ");
    const moveTarget = _wlKind === "physical" ? "ebook" : "physical";
    const moveLabel = _wlKind === "physical" ? "轉電子" : "轉實體";

    return "<div class='card' style='padding:11px 12px;" + (checked ? "border-color:var(--m-accent);" : "") + "'>" +
      "<div class='row' style='align-items:flex-start;'>" +
      "<input type='checkbox' " + (checked ? "checked" : "") + " style='width:20px;height:20px;margin:2px 4px 0 0;flex-shrink:0;' onchange=\"toggleBasketItem('" + escAttr(_wlKind) + "','" + escAttr(it.book_key || it.title) + "')\" />" +
      "<div style='flex:1;min-width:0;'>" +
      "<div style='font-weight:800;font-size:.9rem;word-break:break-word;'>" + esc(disp.text) + "</div>" +
      "<div class='meta' style='margin-top:3px;'>" +
      (dt ? ("<span class='tag'>" + esc(dt) + (isFuture ? " 未發售" : " 已發售") + "</span> ") : "") +
      [it.publisher, it.sale_price || it.list_price ? fmtMobilePrice(it, it.sale_price || it.list_price) : ""].filter(Boolean).map(esc).join(" · ") +
      "</div>" +
      (pills ? "<div style='margin-top:5px;display:flex;flex-wrap:wrap;gap:4px;'>" + pills + "</div>" : "") +
      "<div class='row' style='margin-top:8px;'>" +
      "<button type='button' class='btn btn-gray btn-sm' onclick=\"moveWishlistItemMob('" + escAttr(_wlKind) + "','" + escAttr(moveTarget) + "','" + escAttr(it.book_key || it.title) + "')\">⇄ " + moveLabel + "</button>" +
      "<button type='button' class='btn btn-gray btn-sm' onclick=\"openEditBookSheet('" + escAttr(_wlKind) + "','" + escAttr(it.book_key || it.title) + "')\">✏️ 編輯</button>" +
      "</div></div></div></div>";
  }).join("");

  updateBasketBar();
}

function toggleBasketItem(bucket, bookKey) {
  const key = bucket + "::" + bookKey;
  if (_basketMap[key]) delete _basketMap[key];
  else {
    const it = _findLiveMobileRow(bucket, bookKey);
    if (it) _basketMap[key] = { sheet: bucket, item: it };
  }
  renderMobileWishlists();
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
