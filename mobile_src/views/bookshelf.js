// =========================================================================
// BookTracker Mobile v5.0.24 — views/bookshelf.js
// 行動書架（套書／單冊／書櫃 3 視圖、安全模式模糊、封面快取列、
// 系列集數 Bottom Sheet、自訂系列封面、單筆編輯與刪除）
// =========================================================================

let _mpurActiveSeries = null;
let _mShelfSignedOnly = false;
let _mShelfCompletedOnly = false;
let _mShelfSort = "date:desc";

function _findLiveMobileRow(sheetType, bookKey) {
  const arr = sheetType === "physical" ? (_wlData.physical || []) : (sheetType === "ebook" ? (_wlData.ebook || []) : (_purData || []));
  for (let i = 0; i < arr.length; i++) {
    const it = arr[i];
    if (it && (it.book_key === bookKey || it.title === bookKey || (it.record_id && it.record_id === bookKey))) return it;
  }
  return null;
}

function resetPurLimitAndRender() {
  _purLimit = 90;
  renderMobilePurchased();
}

function setMobileShelfMode(v) {
  _shelfMode = v || "series";
  try { localStorage.setItem(SHELF_MODE_KEY, _shelfMode); } catch (_) {}
  renderMobilePurchased();
}

function setMobilePurKind(k) {
  _purKind = k || "all";
  resetPurLimitAndRender();
}

function setMobileShelfCat(c) {
  _mShelfCat = c || "all";
  resetPurLimitAndRender();
}

function toggleMobileSafeMode() {
  _mSafeMode = !_mSafeMode;
  try { localStorage.setItem("bt_mobile_safe_blur_v1", _mSafeMode ? "1" : "0"); } catch (_) {}
  showToast(_mSafeMode ? "🙈 已開啟安全防窺模糊模式" : "👁️ 已關閉安全防窺模糊模式");
  renderMobilePurchased();
}

function enableMobileCoversQuick() {
  _showCovers = !_showCovers;
  try { localStorage.setItem(COV_SHOW_KEY, _showCovers ? "1" : "0"); } catch (_) {}
  renderMobilePurchased();
}

function toggleMobileShelfStyleProp(prop, reopenDrawer) {
  if (prop === "style") {
    _mShelfStyle = (_mShelfStyle === "wood") ? "grid" : "wood";
    try { localStorage.setItem("bt_mob_shelf_style_v1", _mShelfStyle); } catch (_) {}
  } else if (prop === "density") {
    _mShelfDensity = (_mShelfDensity === "minimal") ? "full" : "minimal";
    try { localStorage.setItem("bt_mob_shelf_density_v1", _mShelfDensity); } catch (_) {}
  } else if (prop === "fit") {
    _mShelfCoverFit = (_mShelfCoverFit === "fit") ? "cover" : "fit";
    try { localStorage.setItem("bt_mob_shelf_fit_v1", _mShelfCoverFit); } catch (_) {}
  }
  renderMobilePurchased();
  if (reopenDrawer) openMobileShelfStyleSheet();
}

function setMobileShelfSort(val) {
  _mShelfSort = val || "date:desc";
  const sel = document.getElementById("mpur-sort");
  if (sel) sel.value = _mShelfSort;
  resetPurLimitAndRender();
  openMobileFilterSheet();
}

function setMobilePurKindFromSheet(k) {
  _purKind = k || "all";
  const sel = document.getElementById("mpur-kind");
  if (sel) sel.value = _purKind;
  resetPurLimitAndRender();
  openMobileFilterSheet();
}

function openMobileFilterSheet() {
  const kinds = [["all", "📚 全部載體"], ["physical", "📦 實體書"], ["ebook", "📱 電子書"], ["dual", "📦+📱 雙版本"], ["lent", "🤝 借出中"]];
  const sorts = [
    ["date:desc", "📅 購買日（新→舊）"],
    ["date:asc", "📅 購買日（舊→新）"],
    ["rating:desc", "⭐ 評分（高→低）"],
    ["title:asc", "🔤 書名（A→Z）"],
    ["publisher:asc", "🏢 出版社"]
  ];
  openSheet("🎛️ 書架篩選與排序",
    "<label class='flbl'>載體篩選</label>" +
    "<div class='m-sheet-grid'>" +
      kinds.map(function (p) {
        return "<button type='button' class='m-sheet-btn" + (_purKind === p[0] ? " on" : "") + "' onclick=\"setMobilePurKindFromSheet('" + p[0] + "')\">" + p[1] + "</button>";
      }).join("") +
    "</div>" +
    "<label class='flbl'>排序方式</label>" +
    "<div class='m-sheet-grid'>" +
      sorts.map(function (p) {
        return "<button type='button' class='m-sheet-btn" + (_mShelfSort === p[0] ? " on" : "") + "' onclick=\"setMobileShelfSort('" + p[0] + "')\">" + p[1] + "</button>";
      }).join("") +
    "</div>" +
    "<button type='button' class='btn btn-pri' style='width:100%;min-height:44px;' onclick='closeSheet()'>✅ 完成套用</button>"
  );
}

function openMobileShelfStyleSheet() {
  openSheet("🎨 書架質感與防窺設定",
    "<label class='flbl'>書架質感風格（同步電腦端）</label>" +
    "<div class='m-sheet-grid'>" +
      "<button type='button' class='m-sheet-btn" + (_mShelfStyle !== "wood" ? " on" : "") + "' onclick=\"if(_mShelfStyle==='wood')toggleMobileShelfStyleProp('style',true)\">🧱 現代格線</button>" +
      "<button type='button' class='m-sheet-btn" + (_mShelfStyle === "wood" ? " on" : "") + "' onclick=\"if(_mShelfStyle!=='wood')toggleMobileShelfStyleProp('style',true)\">🪵 實木書櫃</button>" +
    "</div>" +
    "<label class='flbl'>卡片資訊密度</label>" +
    "<div class='m-sheet-grid'>" +
      "<button type='button' class='m-sheet-btn" + (_mShelfDensity !== "minimal" ? " on" : "") + "' onclick=\"if(_mShelfDensity==='minimal')toggleMobileShelfStyleProp('density',true)\">📋 完整資訊</button>" +
      "<button type='button' class='m-sheet-btn" + (_mShelfDensity === "minimal" ? " on" : "") + "' onclick=\"if(_mShelfDensity!=='minimal')toggleMobileShelfStyleProp('density',true)\">✨ 極簡純書封</button>" +
    "</div>" +
    "<label class='flbl'>封面比例與防窺保護</label>" +
    "<div class='m-sheet-grid'>" +
      "<button type='button' class='m-sheet-btn" + (_mShelfCoverFit !== "fit" ? " on" : "") + "' onclick=\"if(_mShelfCoverFit==='fit')toggleMobileShelfStyleProp('fit',true)\">🖼️ 滿版整齊</button>" +
      "<button type='button' class='m-sheet-btn" + (_mShelfCoverFit === "fit" ? " on" : "") + "' onclick=\"if(_mShelfCoverFit!=='fit')toggleMobileShelfStyleProp('fit',true)\">📐 完整不裁切</button>" +
      "<button type='button' class='m-sheet-btn" + (_mSafeMode ? " on" : "") + "' onclick='toggleMobileSafeMode();openMobileShelfStyleSheet();'>" + (_mSafeMode ? "🙈 防窺模糊：開" : "👁️ 防窺模糊：關") + "</button>" +
      "<button type='button' class='m-sheet-btn" + (!_showCovers ? " on" : "") + "' onclick='enableMobileCoversQuick();openMobileShelfStyleSheet();'>" + (_showCovers ? "🖼️ 封面顯示：開" : "🚫 封面顯示：關") + "</button>" +
    "</div>" +
    "<button type='button' class='btn btn-pri' style='width:100%;min-height:44px;' onclick='closeSheet()'>✅ 完成</button>"
  );
}

function refreshMobileShelfCovBar() {
  const bar = document.getElementById("mpur-cov-bar");
  if (!bar) return;
  const activeCnt = (_purKind !== "all" ? 1 : 0) + (_mShelfSort !== "date:desc" ? 1 : 0);
  const styleTag = _mShelfStyle === "wood" ? "🪵 實木" : "🎨 風格";
  bar.innerHTML =
    "<span style='font-weight:700;'>已購共 " + (_purData || []).length + " 冊" + (_mSafeMode ? " · 🙈防窺" : "") + "</span>" +
    "<div style='display:flex;gap:6px;'>" +
    "<button type='button' class='btn btn-sm " + (activeCnt ? "btn-pri" : "btn-gray") + "' style='min-height:36px;padding:6px 11px;' onclick='openMobileFilterSheet()'>🎛️ 篩選排序" + (activeCnt ? " (" + activeCnt + ")" : "") + "</button>" +
    "<button type='button' class='btn btn-sm btn-gray' style='min-height:36px;padding:6px 11px;' onclick='openMobileShelfStyleSheet()'>" + styleTag + "</button>" +
    "</div>";
}

function getMobileCustomCatList() {
  const out = [];
  const seen = {};
  (_customShelfCats || []).forEach(function (c) {
    const nm = typeof c === "string" ? c : (c && c.name);
    if (nm && !seen[nm]) { seen[nm] = true; out.push(nm); }
  });
  return out;
}

function renderMobilePurchased() {
  const host = document.getElementById("mpur-list");
  if (!host) return;
  refreshMobileShelfCovBar();

  const safeBtn = document.getElementById("mshelf-safe");
  if (safeBtn) safeBtn.className = "btn btn-sm " + (_mSafeMode ? "btn-amber" : "btn-gray");

  ["series", "single", "loc"].forEach(function (m) {
    const b = document.getElementById("mshelf-m-" + m);
    if (b) b.classList.toggle("on", _shelfMode === m);
  });

  const catBar = document.getElementById("mcat-bar");
  if (catBar) {
    const base = [["all", "全部"], ["manga", "商業漫畫"], ["novel", "輕小說"], ["doujin", "同人誌"]];
    getMobileCustomCatList().forEach(function (nm) { base.push([nm, nm]); });
    const catHtml = base.map(function (p) {
      return "<button type='button' class='chip " + (_mShelfCat === p[0] ? "on" : "") + "' onclick=\"setMobileShelfCat('" + escAttr(p[0]) + "')\">" + esc(p[1]) + "</button>";
    }).join("");
    const flagHtml =
      "<button type='button' class='chip " + (_mShelfSignedOnly ? "on" : "") + "' onclick='_mShelfSignedOnly=!_mShelfSignedOnly;resetPurLimitAndRender();'>✍️ 簽名本</button>" +
      "<button type='button' class='chip " + (_mShelfCompletedOnly ? "on" : "") + "' onclick='_mShelfCompletedOnly=!_mShelfCompletedOnly;resetPurLimitAndRender();'>🏁 完結</button>";
    catBar.innerHTML = catHtml + flagHtml;
  }

  const kw = String((document.getElementById("mpur-q") || {}).value || "").trim();
  const sortVal = _mShelfSort || String((document.getElementById("mpur-sort") || {}).value || "date:desc");

  let filtered = (_purData || []).filter(function (it) {
    const attrs = getBookAttrs(it);
    if (_purKind === "physical" && !attrs.isPhys) return false;
    if (_purKind === "ebook" && !attrs.isEbook) return false;
    if (_purKind === "dual" && !attrs.isDual) return false;
    if (_purKind === "lent" && !attrs.loan) return false;
    const cat = classifyMobileCat(it, attrs);
    if (_mShelfCat !== "all" && cat !== _mShelfCat) return false;
    if (_mShelfSignedOnly && !isMobileSignedBook(it)) return false;
    if (_mShelfCompletedOnly && !isMobileCompletedBook(it)) return false;
    if (kw) {
      const hay = [it.title, it.series_name, it.author, it.illustrator, it.circle, it.publisher, it.location, it.isbn].join(" ");
      if (!localFuzzyHit(kw, hay, it.isbn)) return false;
    }
    return true;
  });

  filtered.sort(function (a, b) {
    if (sortVal === "date:asc") return mobileDateSortKey(a.date).localeCompare(mobileDateSortKey(b.date));
    if (sortVal === "title:asc") return String(a.title || "").localeCompare(String(b.title || ""), "zh-Hant");
    if (sortVal === "publisher:asc") return String(a.publisher || "").localeCompare(String(b.publisher || ""), "zh-Hant");
    if (sortVal === "rating:desc") return (Number(b.rating) || 0) - (Number(a.rating) || 0);
    return mobileDateSortKey(b.date).localeCompare(mobileDateSortKey(a.date));
  });

  if (!filtered.length) {
    host.innerHTML = "<div class='card meta' style='text-align:center;padding:22px 12px;'>書架目前沒有符合條件的書籍。</div>";
    return;
  }

  if (_shelfMode === "series") {
    const groups = {};
    const order = [];
    filtered.forEach(function (it) {
      const sn = seriesNameOf(it) || "未分類";
      if (!groups[sn]) { groups[sn] = []; order.push(sn); }
      groups[sn].push(it);
    });
    order.sort(function (a, b) { return groups[b].length - groups[a].length || a.localeCompare(b, "zh-Hant"); });

    const gridCls = "shelf-grid" + (_mShelfStyle === "wood" ? " wood-mode" : "") + (_mShelfDensity === "minimal" ? " minimal-mode" : "") + (_mShelfCoverFit === "fit" ? " fit-mode" : "");
    let html = "<div class='" + gridCls + "'>";
    order.slice(0, _purLimit).forEach(function (sn) {
      const list = groups[sn];
      const rep = list[0];
      const rawOv = _seriesCovOv && _seriesCovOv[sn];
      let covUrl = typeof rawOv === "string" ? rawOv : (rawOv && rawOv.cover_url ? String(rawOv.cover_url) : "");
      if (!covUrl) {
        for (let k = 0; k < list.length; k++) { if (list[k].cover_url) { covUrl = list[k].cover_url; break; } }
      }
      const sens = _mSafeMode && isMobileSensitive(rep, classifyMobileCat(rep, getBookAttrs(rep)));
      const hasSigned = list.some(function (x) { return isMobileSignedBook(x); });
      const hasDone = list.some(function (x) { return isMobileCompletedBook(x); });
      let maxRating = 0;
      list.forEach(function (x) { const rv = parseFloat(x.rating) || 0; if (rv > maxRating) maxRating = rv; });
      const rateTag = maxRating > 0 ? "<span class='shelf-rating-tl'>" + fmtHalfStarMob(maxRating) + "</span>" : "";
      const brBadges = (hasSigned ? "<span>✍️</span>" : "") + (hasDone ? "<span>🏁</span>" : "");
      let covBox = "";
      if (_showCovers) {
        const imgTag = covUrl
          ? "<img referrerpolicy='no-referrer' loading='lazy' data-src='" + escAttr(covUrl) + "' alt='' onload=\"this.classList.add('loaded')\" />"
          : "";
        covBox = "<div class='shelf-cov" + (sens ? " blur" : "") + "'>" +
          "<div class='no-cov'><span class='ph-ico'>📘</span><span class='ph-t'>" + esc(sn) + "</span></div>" +
          imgTag +
          rateTag +
          "<span class='shelf-cnt'>" + list.length + " 冊</span>" +
          (brBadges ? "<div class='shelf-bdg-br'>" + brBadges + "</div>" : "") +
          "</div>";
      }
      html += "<div class='shelf-card' onclick=\"openSeriesDrawer('" + escAttr(sn) + "')\">" +
        covBox +
        "<div class='shelf-info'>" +
        "<div class='shelf-t'>" + esc(sn) + "</div>" +
        "<div class='shelf-sub'>" + list.length + " 冊" + (rep.publisher ? " · " + esc(rep.publisher) : "") + "</div>" +
        "</div></div>";
    });
    html += "</div>";
    if (order.length > _purLimit) {
      html += "<button type='button' id='mpur-more-btn' class='btn btn-gray' style='width:100%;margin-top:8px;' onclick='_purLimit+=90;renderMobilePurchased()'>➕ 往下滑自動展開系列（剩餘 " + (order.length - _purLimit) + "）</button>";
    }
    host.innerHTML = html;
    setupMobileAutoLoad("mob_bookshelf", document.getElementById("mpur-more-btn"), function () {
      _purLimit += 90;
      renderMobilePurchased();
    });

    if (_showCovers) {
      host.querySelectorAll("img[data-src]").forEach(function (imgEl) {
        const u = imgEl.getAttribute("data-src");
        if (u) loadCoverIntoImg(imgEl, u);
      });
    }
    return;
  }

  if (_shelfMode === "loc") {
    setupMobileAutoLoad("mob_bookshelf", null, function () {});
    const locs = {};
    filtered.forEach(function (it) {
      const loc = String(it.location || "未設定書櫃位置").trim();
      if (!locs[loc]) locs[loc] = [];
      locs[loc].push(it);
    });
    const keys = Object.keys(locs).sort(function (a, b) { return locs[b].length - locs[a].length; });
    host.innerHTML = keys.map(function (loc) {
      const arr = locs[loc];
      return "<div class='card'>" +
        "<div class='row' style='justify-content:space-between;'><strong>🗄️ " + esc(loc) + "</strong><span class='tag'>" + arr.length + " 冊</span></div>" +
        "<div class='meta' style='margin-top:6px;line-height:1.6;'>" +
        arr.slice(0, 8).map(function (x) { return esc(formatMobileDisplayTitle(x).text); }).join("、") +
        (arr.length > 8 ? " …等" : "") +
        "</div></div>";
    }).join("");
    return;
  }

  const singleSlice = filtered.slice(0, _purLimit);
  let sHtml = singleSlice.map(function (it, idx) {
    const disp = formatMobileDisplayTitle(it);
    const pills = [renderCreatorPillsMob(it.author, "✍️"), renderCreatorPillsMob(it.illustrator, "🎨"), renderCreatorPillsMob(it.circle, "🎪")].filter(Boolean).join(" ");
    const sens = _mSafeMode && isMobileSensitive(it, classifyMobileCat(it, getBookAttrs(it)));
    const covId = "msingle-cov-" + idx;
    const thumbHtml = _showCovers
      ? "<div class='m-wl-thumb" + (sens ? " blur" : "") + "'>" +
        (it.cover_url ? "<img id='" + covId + "' referrerpolicy='no-referrer' loading='lazy' alt='' />" : "") +
        "<span>📘</span></div>"
      : "";
    return "<div class='card'>" +
      "<div class='row' style='justify-content:space-between;align-items:flex-start;gap:9px;'>" +
      thumbHtml +
      "<div style='min-width:0;flex:1;'>" +
      "<div style='font-weight:800;font-size:.9rem;word-break:break-word;'>" + esc(disp.text) + "</div>" +
      "<div class='meta' style='margin-top:3px;'>" +
      [it.publisher, it.publish_date, it.rating ? fmtHalfStarMob(it.rating) : "", it.location ? ("🗄️" + it.location) : "", it.sale_price ? fmtMobilePrice(it, it.sale_price) : ""].filter(Boolean).map(esc).join(" · ") +
      "</div>" +
      (it.reading_note ? "<div class='meta' style='margin-top:3px;color:var(--m-txt2);'>📝 " + esc(it.reading_note) + "</div>" : "") +
      (pills ? "<div style='margin-top:5px;display:flex;flex-wrap:wrap;gap:4px;'>" + pills + "</div>" : "") +
      "</div>" +
      "<button type='button' class='btn btn-gray btn-sm' onclick=\"openEditBookSheet('purchased','" + escAttr(it.book_key || it.title) + "')\">✏️</button>" +
      "</div></div>";
  }).join("");
  if (filtered.length > _purLimit) {
    sHtml += "<button type='button' id='mpur-more-btn' class='btn btn-gray' style='width:100%;margin-top:8px;' onclick='_purLimit+=90;renderMobilePurchased()'>➕ 往下滑自動展開單冊（剩餘 " + (filtered.length - _purLimit) + "）</button>";
  }
  host.innerHTML = sHtml;
  setupMobileAutoLoad("mob_bookshelf", document.getElementById("mpur-more-btn"), function () {
    _purLimit += 90;
    renderMobilePurchased();
  });

  if (_showCovers) {
    singleSlice.forEach(function (it, idx) {
      if (!it || !it.cover_url) return;
      const img = document.getElementById("msingle-cov-" + idx);
      if (img) loadCoverIntoImg(img, it.cover_url, "bk_" + (it.record_id || it.book_key || it.title));
    });
  }
}

function toggleMobileDrawerSort() {
  _drawerSort = (_drawerSort === "asc") ? "desc" : "asc";
  try { localStorage.setItem(DRAWER_SORT_KEY, _drawerSort); } catch (_) {}
  if (_mpurActiveSeries) openSeriesDrawer(_mpurActiveSeries);
}

function openSeriesDrawer(seriesName) {
  _mpurActiveSeries = seriesName;
  const items = (_purData || []).filter(function (it) { return seriesNameOf(it) === seriesName; });
  items.sort(function (a, b) {
    const diff = parseVolNumStrict(a) - parseVolNumStrict(b) || String(a.title || "").localeCompare(String(b.title || ""), "zh-Hant");
    return _drawerSort === "asc" ? diff : -diff;
  });

  let body = "<div class='row' style='justify-content:space-between;align-items:center;margin-bottom:10px;'>" +
    "<span class='tag'>共 " + items.length + " 冊</span>" +
    "<button type='button' class='btn btn-gray btn-sm' onclick='toggleMobileDrawerSort()'>" + (_drawerSort === "asc" ? "🔼 集數小→大" : "🔽 集數大→小") + "</button></div>";

  items.forEach(function (it) {
    const disp = formatMobileDisplayTitle(it);
    const pills = [renderCreatorPillsMob(it.author, "✍️"), renderCreatorPillsMob(it.illustrator, "🎨"), renderCreatorPillsMob(it.circle, "🎪")].filter(Boolean).join(" ");
    body += "<div class='card' style='padding:10px;'>" +
      "<div class='row' style='justify-content:space-between;align-items:flex-start;'>" +
      "<div style='min-width:0;flex:1;'>" +
      "<div style='font-weight:800;font-size:.88rem;'>" + esc(disp.text) + "</div>" +
      "<div class='meta' style='margin-top:2px;'>" +
      [it.edition, it.publish_date, it.media_type, it.read_status].filter(Boolean).map(esc).join(" · ") +
      "</div>" +
      (pills ? "<div style='margin-top:5px;display:flex;flex-wrap:wrap;gap:4px;'>" + pills + "</div>" : "") +
      "</div>" +
      "<div class='row' style='gap:4px;'>" +
      (it.cover_url ? "<button type='button' class='btn btn-gray btn-sm' title='設為系列封面' onclick=\"setMobileSeriesCover('" + escAttr(seriesName) + "','" + escAttr(it.cover_url) + "')\">⭐</button>" : "") +
      "<button type='button' class='btn btn-gray btn-sm' onclick=\"openEditBookSheet('purchased','" + escAttr(it.book_key || it.title) + "')\">✏️</button>" +
      "</div></div></div>";
  });
  openSheet("📘 " + seriesName, body);
}

function setMobileSeriesCover(seriesName, coverUrl) {
  _seriesCovOv[seriesName] = coverUrl;
  try { localStorage.setItem("bt_mob_series_cov_v1", JSON.stringify(_seriesCovOv)); } catch (_) {}
  showToast("⭐ 已設為「" + seriesName + "」代表封面");
  renderMobilePurchased();
}

function openEditBookSheet(sheetType, bookKey) {
  const it = _findLiveMobileRow(sheetType, bookKey);
  if (!it) return showToast("找不到該書籍資料，請先同步雲端", true);
  const curCat = parseMobileNoteCat(it.note) || "";
  const curFin = parseMobileFinishedDate(it.note) || "";
  const curRate = parseFloat(it.rating) || 0;
  const rateOpts = ["<option value=''>未評分</option>"];
  for (let rv = 5.0; rv >= 0.5; rv -= 0.5) {
    const rStr = Number.isInteger(rv) ? String(rv) : rv.toFixed(1);
    const sel = (Math.abs(curRate - rv) < 0.01) ? " selected" : "";
    rateOpts.push("<option value='" + rStr + "'" + sel + ">★ " + rStr + "</option>");
  }
  const catOpts = [
    "<option value=''" + (!curCat ? " selected" : "") + ">自動分類</option>",
    "<option value='manga'" + (curCat === "manga" ? " selected" : "") + ">商業漫畫</option>",
    "<option value='novel'" + (curCat === "novel" ? " selected" : "") + ">輕小說</option>",
    "<option value='doujin'" + (curCat === "doujin" ? " selected" : "") + ">同人誌</option>"
  ];
  getMobileCustomCatList().forEach(function (nm) {
    catOpts.push("<option value='" + escAttr(nm) + "'" + (curCat === nm ? " selected" : "") + ">" + esc(nm) + "</option>");
  });
  const body =
    "<label class='flbl'>書名</label><input id='ed-title' value='" + escAttr(it.title || "") + "' />" +
    "<div class='row'>" +
    "<div style='flex:1;'><label class='flbl'>作者</label><input id='ed-author' value='" + escAttr(it.author || "") + "' /></div>" +
    "<div style='flex:1;'><label class='flbl'>繪師</label><input id='ed-illustrator' value='" + escAttr(it.illustrator || "") + "' /></div>" +
    "</div>" +
    "<div class='row'>" +
    "<div style='flex:1;'><label class='flbl'>書櫃位置</label><input id='ed-loc' value='" + escAttr(it.location || "") + "' /></div>" +
    "<div style='flex:1;'><label class='flbl'>閱讀進度</label><select id='ed-read'>" +
    ["", "未看", "閱讀中", "已讀"].map(function (v) { return "<option value='" + v + "'" + (String(it.read_status || "") === v ? " selected" : "") + ">" + (v || "未設定") + "</option>"; }).join("") +
    "</select></div>" +
    "</div>" +
    "<div class='row'>" +
    "<div style='flex:1;'><label class='flbl'>⭐ 個人評分（半星）</label><select id='ed-rating'>" + rateOpts.join("") + "</select></div>" +
    "<div style='flex:1;'><label class='flbl'>📖 完讀日期</label><input id='ed-fin' type='date' value='" + escAttr(curFin) + "' /></div>" +
    "</div>" +
    "<div class='row'>" +
    "<div style='flex:1;'><label class='flbl'>社團</label><input id='ed-circle' value='" + escAttr(it.circle || "") + "' /></div>" +
    "<div style='flex:1;'><label class='flbl'>書架分類</label><select id='ed-cat'>" + catOpts.join("") + "</select></div>" +
    "</div>" +
    "<label class='flbl'>📝 閱讀心得（獨立欄位 AC）</label><textarea id='ed-rnote' rows='2' placeholder='記錄一句話心得或書摘...'>" + esc(it.reading_note || "") + "</textarea>" +
    "<label class='flbl'>備註</label><input id='ed-note' value='" + escAttr(it.note || "") + "' />" +
    "<div class='row' style='gap:14px;margin:4px 0 8px;flex-wrap:wrap;'>" +
    (function () {
      const confirmed = isMobileSignedBook(it);
      const autoHint = !confirmed && btDetectSignedTitle(it.title || "");
      return "<label style='font-size:.82rem;font-weight:700;display:flex;align-items:center;gap:4px;'><input type='checkbox' id='ed-signed'" + ((confirmed || autoHint) ? " checked" : "") + " style='width:16px;height:16px;margin:0;' /> ✍️ 簽名本" + (autoHint ? " <span style='font-size:.7rem;color:var(--m-pri);font-weight:700;'>（依書名預勾，存檔後生效）</span>" : "") + "</label>";
    })() +
    "<label style='font-size:.82rem;font-weight:700;display:flex;align-items:center;gap:4px;'><input type='checkbox' id='ed-completed'" + (isMobileCompletedBook(it) ? " checked" : "") + " style='width:16px;height:16px;margin:0;' /> 🏁 完結卷</label>" +
    "</div>" +
    "<div class='row' style='margin-top:8px;'>" +
    "<button type='button' class='btn btn-pri' style='flex:2;' onclick=\"saveEditBookSheet('" + escAttr(sheetType) + "','" + escAttr(bookKey) + "')\">💾 儲存變更至雲端 29 欄</button>" +
    "<button type='button' class='btn btn-red' style='flex:1;' onclick=\"deleteBookFromModal('" + escAttr(sheetType) + "','" + escAttr(bookKey) + "')\">🗑️ 刪除</button>" +
    "</div>";
  openSheet("✏️ 編輯書籍資訊", body);
}

function saveEditBookSheet(sheetType, bookKey) {
  const it = _findLiveMobileRow(sheetType, bookKey);
  if (!it) return;
  const rawNote = String((document.getElementById("ed-note") || {}).value || "").trim();
  const selCat = String((document.getElementById("ed-cat") || {}).value || "").trim();
  const selRead = String((document.getElementById("ed-read") || {}).value || "").trim();
  let finDate = String((document.getElementById("ed-fin") || {}).value || "").trim();
  if (selRead === "已讀" && !finDate) finDate = _mTodayStr();
  let finalNote = applyMobileNoteCat(rawNote, selCat);
  finalNote = applyMobileFinishedDate(finalNote, finDate);
  const updates = {
    title: String((document.getElementById("ed-title") || {}).value || "").trim(),
    author: String((document.getElementById("ed-author") || {}).value || "").trim(),
    illustrator: String((document.getElementById("ed-illustrator") || {}).value || "").trim(),
    location: String((document.getElementById("ed-loc") || {}).value || "").trim(),
    read_status: selRead,
    rating: String((document.getElementById("ed-rating") || {}).value || "").trim(),
    circle: String((document.getElementById("ed-circle") || {}).value || "").trim(),
    note: finalNote,
    reading_note: String((document.getElementById("ed-rnote") || {}).value || "").trim(),
    signed_book: (document.getElementById("ed-signed") && document.getElementById("ed-signed").checked) ? "是" : "",
    completed_book: (document.getElementById("ed-completed") && document.getElementById("ed-completed").checked) ? "是" : ""
  };
  showToast("☁️ 正在儲存變更…");
  google.script.run
    .withSuccessHandler(function (res) {
      if (res && res.ok) { closeSheet(); showToast("✅ 已儲存書籍更新"); syncOfflineCache(true); }
      else showToast("❌ 儲存失敗：" + ((res && res.error) || "未知錯誤"), true);
    })
    .withFailureHandler(function (err) { showToast("❌ 儲存失敗：" + err, true); })
    .mobileUpdateBook(sheetType, { record_id: it.record_id || "", book_key: it.book_key || "", orig_title: it.title || "", orig_isbn: it.isbn || "" }, updates);
}

function deleteBookFromModal(sheetType, bookKey) {
  return deleteBookSheet(sheetType, bookKey);
}

function deleteBookSheet(sheetType, bookKey) {
  const it = _findLiveMobileRow(sheetType, bookKey);
  if (!it) return;
  if (!confirm("確定要從雲端刪除「" + (it.title || "") + "」嗎？（系統會自動寫入雲端回滾紀錄）")) return;
  showToast("☁️ 正在安全刪除…");
  google.script.run
    .withSuccessHandler(function (res) {
      if (res && res.ok) { closeSheet(); showToast("🗑️ 已安全刪除並保留回滾備份"); syncOfflineCache(true); }
      else showToast("❌ 刪除失敗：" + ((res && res.error) || "未知錯誤"), true);
    })
    .withFailureHandler(function (err) { showToast("❌ 刪除失敗：" + err, true); })
    .mobileDeleteBook(sheetType, { record_id: it.record_id || "", book_key: it.book_key || "", title: it.title || "", isbn: it.isbn || "" });
}
