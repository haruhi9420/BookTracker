// =========================================================================
// BookTracker Mobile v5.0.12 — views/more.js
// 「📊 更多」分頁：發售月曆／斷集偵測 + 消費統計／追蹤系列 + App 啟動初始化
// =========================================================================

function setMobileMoreSub(sub) {
  _moreSub = sub || "cal";
  const bCal = document.getElementById("mmore-sub-cal");
  const bSt = document.getElementById("mmore-sub-stats");
  if (bCal) bCal.classList.toggle("on", _moreSub === "cal");
  if (bSt) bSt.classList.toggle("on", _moreSub === "stats");
  renderMobileMore();
}

function renderMobileMore() {
  if (_moreSub === "cal") renderMobileCalTab();
  else renderMobileStats();
}

function openSingleCalModal(b) {
  if (!b) return;
  const base = (_offlineSnap && _offlineSnap.webapp_url) || "";
  const url = base ? (base + "?action=ics&title=" + encodeURIComponent(b.title || "") + "&date=" + encodeURIComponent(b.publish_date || "")) : "";
  openSheet("📅 加入行事曆", "<div class='meta' style='margin-bottom:10px;'>" + esc(b.title || "") + "（" + esc(b.publish_date || "") + "）</div>" +
    (url ? "<a class='btn btn-pri' style='width:100%;text-decoration:none;display:block;text-align:center;' href='" + escAttr(url) + "' target='_blank'>📥 下載 .ics 行事曆檔</a>" : "<div class='meta'>請先同步雲端網址</div>"));
}

function exportMobileIcsScope(scope) {
  const base = (_offlineSnap && _offlineSnap.webapp_url) || "";
  if (!base) return showToast("尚未取得雲端 Web App 網址", true);
  const items = (_wlData.physical || []).concat(_wlData.ebook || []).filter(function (b) {
    return b && b.publish_date && (scope !== "mrel-special" || /限定|特裝|首刷/.test(String(b.edition || b.title || "")));
  }).slice(0, 30);
  window.open(base + "?action=ics_batch&items=" + encodeURIComponent(JSON.stringify(items)), "_blank");
}

function setMobileCalMode(m) {
  _mCalMode = m || "release";
  renderMobileCalTab();
}

function shiftMobileCalMonth(delta) {
  const today = _mTodayStr();
  const baseYm = _mCalYm || today.slice(0, 7);
  const parts = baseYm.split("-").map(Number);
  const d = new Date(parts[0], (parts[1] || 1) - 1 + delta, 1);
  _mCalYm = d.getFullYear() + "-" + ("0" + (d.getMonth() + 1)).slice(-2);
  renderMobileCalTab();
}

function _mobCalBookBucket(b, mode) {
  if (mode !== "release") return "purchased";
  return (b && b._calBucket) || (getBookAttrs(b).isEbook ? "ebook" : "physical");
}

function _renderMobCalBookCard(b, mode, dateStr, idxKey) {
  const disp = formatMobileDisplayTitle(b);
  const attrs = getBookAttrs(b);
  const sens = _mSafeMode && isMobileSensitive(b, classifyMobileCat(b, attrs));
  const bucket = _mobCalBookBucket(b, mode);
  const key = b.book_key || b.title || "";
  const badges = [];
  if (dateStr) badges.push("<span class='tag'>" + esc(dateStr) + "</span>");
  if (disp.isSigned) badges.push("<span class='tag badge-warn'>✍️ 簽名</span>");
  if (isMobileCompletedBook(b)) badges.push("<span class='tag badge-ok'>🏁 完結</span>");
  if (b.rating) badges.push("<span class='tag badge-info'>" + esc(fmtHalfStarMob(b.rating)) + "</span>");
  const priceTxt = (b.sale_price || b.list_price) ? fmtMobilePrice(b, b.sale_price || b.list_price) : "";
  const meta = [b.publisher, b.circle ? ("🎪" + b.circle) : "", b.location ? ("🗄️" + b.location) : "", priceTxt].filter(Boolean).map(esc).join(" · ");
  const pills = [renderCreatorPillsMob(b.author, "✍️"), renderCreatorPillsMob(b.illustrator, "🎨"), renderCreatorPillsMob(b.circle, "🎪")].filter(Boolean).join(" ");
  const thumbHtml = _showCovers
    ? "<div class='m-wl-thumb" + (sens ? " blur" : "") + "'>" +
      (b.cover_url ? "<img data-cal-src='" + escAttr(b.cover_url) + "' data-cal-ck='" + escAttr("bk_" + (b.record_id || key)) + "' referrerpolicy='no-referrer' loading='lazy' alt='' />" : "") +
      "<span>📘</span></div>"
    : "";
  const icsBtn = (mode === "release" && b.publish_date)
    ? "<button type='button' class='btn btn-gray btn-sm' onclick=\"openSingleCalModal({title:'" + escAttr(b.title || "") + "',publish_date:'" + escAttr(String(b.publish_date || "").slice(0, 10)) + "'})\">📅</button>"
    : "";
  return "<div class='card' style='padding:10px 11px;'>" +
    "<div class='row' style='justify-content:space-between;align-items:flex-start;gap:9px;'>" +
    thumbHtml +
    "<div style='min-width:0;flex:1;'>" +
    (badges.length ? "<div style='display:flex;flex-wrap:wrap;gap:4px;margin-bottom:4px;'>" + badges.join("") + "</div>" : "") +
    "<div style='font-weight:800;font-size:.88rem;line-height:1.3;word-break:break-word;'>" + esc(disp.text) + "</div>" +
    (meta ? "<div class='meta' style='margin-top:3px;'>" + meta + "</div>" : "") +
    (b.reading_note ? "<div class='meta' style='margin-top:3px;color:var(--m-txt2);'>📝 " + esc(b.reading_note) + "</div>" : "") +
    (pills ? "<div style='margin-top:5px;display:flex;flex-wrap:wrap;gap:4px;'>" + pills + "</div>" : "") +
    "</div>" +
    "<div style='display:flex;flex-direction:column;gap:5px;flex-shrink:0;'>" +
    "<button type='button' class='btn btn-gray btn-sm' onclick=\"openEditBookSheet('" + escAttr(bucket) + "','" + escAttr(key) + "')\">✏️</button>" +
    icsBtn +
    "</div></div></div>";
}

function _hydrateMobCalImages(rootEl) {
  if (!rootEl || !_showCovers) return;
  rootEl.querySelectorAll("img[data-cal-src]").forEach(function (imgEl) {
    const u = imgEl.getAttribute("data-cal-src");
    const ck = imgEl.getAttribute("data-cal-ck") || u;
    if (u) loadCoverIntoImg(imgEl, u, ck);
  });
}

function openMobileCalDaySheet(isoDate) {
  const entry = (_mCalDayCache || {})[isoDate];
  const arr = (entry && entry.items) || [];
  const mode = (entry && entry.mode) || _mCalMode || "bought";
  const modeLbl = mode === "release" ? "🗓️ 發售待購" : (mode === "finished" ? "📖 完讀書單" : "🛍️ 入手書單");
  if (!arr.length) {
    openSheet(modeLbl + "｜" + isoDate, "<div class='meta' style='text-align:center;padding:16px 0;'>當日無書籍紀錄</div>");
    return;
  }
  const body = arr.map(function (b, i) {
    return _renderMobCalBookCard(b, mode, "", "day_" + i);
  }).join("");
  openSheet(modeLbl + "｜" + isoDate + "（" + arr.length + " 冊）", body);
  _hydrateMobCalImages(document.getElementById("m-sheet-body"));
}

function _renderMobileCoverCalendarHtml(mode) {
  const today = _mTodayStr();
  const ym = _mCalYm || today.slice(0, 7);
  const parts = ym.split("-").map(Number);
  const yr = parts[0], mo = parts[1];
  const firstDow = new Date(yr, mo - 1, 1).getDay();
  const daysInMonth = new Date(yr, mo, 0).getDate();
  const byDay = {};
  const monthItems = [];
  let sumNtd = 0;
  let sumJpy = 0;
  const srcList = (mode === "release")
    ? (_wlData.physical || []).map(function (x) { return Object.assign({ _calBucket: "physical" }, x); })
        .concat((_wlData.ebook || []).map(function (x) { return Object.assign({ _calBucket: "ebook" }, x); }))
    : (_purData || []);
  srcList.forEach(function (b) {
    if (!b) return;
    let dStr = "";
    if (mode === "release") dStr = String(b.publish_date || "").slice(0, 10);
    else if (mode === "bought") dStr = String(b.date || "").slice(0, 10);
    else dStr = parseMobileFinishedDate(b.note || "");
    if (dStr && dStr.slice(0, 7) === ym) {
      const dd = parseInt(dStr.slice(8, 10), 10);
      if (dd >= 1 && dd <= daysInMonth) {
        if (!byDay[dd]) byDay[dd] = [];
        byDay[dd].push(b);
        monthItems.push({ dStr: dStr, book: b });
        const p = Number(b.sale_price || b.list_price || 0) || 0;
        if (isJpyBookMob(b)) sumJpy += p;
        else sumNtd += p;
      }
    }
  });
  let totalInMonth = monthItems.length;
  const nextDayCache = {};

  let html = "<div class='card' style='padding:10px;'>" +
    "<div class='row' style='justify-content:space-between;margin-bottom:4px;'>" +
    "<button type='button' class='btn btn-gray btn-sm' style='min-height:38px;min-width:44px;' onclick='shiftMobileCalMonth(-1)'>◀</button>" +
    "<div style='text-align:center;'>" +
    "<strong style='font-size:.9rem;'>" + yr + " 年 " + mo + " 月（" + totalInMonth + " 冊）</strong>" +
    ((sumNtd > 0 || sumJpy > 0) ? "<div class='meta' style='margin-top:1px;'>" + esc(fmtDualCurrencyMob(sumNtd, sumJpy)) + "</div>" : "") +
    "</div>" +
    "<button type='button' class='btn btn-gray btn-sm' style='min-height:38px;min-width:44px;' onclick='shiftMobileCalMonth(1)'>▶</button>" +
    "</div>" +
    "<div class='meta' style='text-align:center;margin-bottom:6px;font-size:.71rem;'>👆 點任一有書的日期格即可展開當日完整書名清單</div>" +
    "<div class='mcal-grid'>" +
    ["日", "一", "二", "三", "四", "五", "六"].map(function (w) { return "<div class='mcal-hd'>" + w + "</div>"; }).join("");
  for (let b = 0; b < firstDow; b++) html += "<div></div>";
  for (let d = 1; d <= daysInMonth; d++) {
    const iso = ym + "-" + ("0" + d).slice(-2);
    const arr = byDay[d] || [];
    if (arr.length) nextDayCache[iso] = { mode: mode, items: arr };
    let rep = arr[0];
    if (arr.length > 1) {
      for (let k = 0; k < arr.length; k++) { if (arr[k].cover_url) { rep = arr[k]; break; } }
    }
    let inner = "<div class='mcal-day'>" + d + "</div>";
    if (rep && rep.cover_url && _showCovers) {
      const sens = _mSafeMode && isMobileSensitive(rep, classifyMobileCat(rep, getBookAttrs(rep)));
      inner += "<div class='mcal-thumb-wrap" + (sens ? " blur" : "") + "'>" +
        "<img class='mcal-thumb' data-cal-src='" + escAttr(rep.cover_url) + "' data-cal-ck='" + escAttr("bk_" + (rep.record_id || rep.book_key || rep.title)) + "' referrerpolicy='no-referrer' loading='lazy' alt='' />" +
        "<span>📘</span></div>";
    } else if (arr.length) {
      inner += "<div class='mcal-cnt'>📘" + arr.length + "</div>";
    }
    if (arr.length > 1) inner += "<div class='mcal-cnt'>+" + (arr.length - 1) + "</div>";
    const clickAttr = arr.length ? (" onclick=\"openMobileCalDaySheet('" + iso + "')\"") : "";
    html += "<div class='mcal-cell" + (arr.length ? " has-books" : "") + (iso === today ? " today" : "") + "'" + clickAttr + ">" + inner + "</div>";
  }
  html += "</div></div>";
  _mCalDayCache = nextDayCache;
  return { html: html, monthItems: monthItems, yr: yr, mo: mo, sumNtd: sumNtd, sumJpy: sumJpy };
}

function renderMobileCalTab() {
  const host = document.getElementById("mmore-body");
  if (!host) return;
  const today = _mTodayStr();
  let html = "<div class='seg-bar'>" +
    "<button type='button' class='seg-btn" + (_mCalMode === "release" ? " on" : "") + "' onclick=\"setMobileCalMode('release')\">🗓️ 未來發售</button>" +
    "<button type='button' class='seg-btn" + (_mCalMode === "bought" ? " on" : "") + "' onclick=\"setMobileCalMode('bought')\">🛍️ 入手書封</button>" +
    "<button type='button' class='seg-btn" + (_mCalMode === "finished" ? " on" : "") + "' onclick=\"setMobileCalMode('finished')\">📖 完讀書封</button>" +
    "</div>";
  const calObj = _renderMobileCoverCalendarHtml(_mCalMode);
  html += calObj.html;

  if (_mCalMode !== "release") {
    const modeLbl = _mCalMode === "finished" ? "📖 本月完讀書單明細" : "🛍️ 本月入手書單明細";
    const mItems = calObj.monthItems.slice().sort(function (a, b) {
      return b.dStr.localeCompare(a.dStr) || String(a.book.title || "").localeCompare(String(b.book.title || ""), "zh-Hant");
    });
    const spendSub = (calObj.sumNtd > 0 || calObj.sumJpy > 0) ? (" · " + fmtDualCurrencyMob(calObj.sumNtd, calObj.sumJpy)) : "";
    html += "<div style='font-weight:800;font-size:.82rem;margin:6px 2px;'>" + modeLbl + "（" + calObj.yr + "/" + calObj.mo + " 共 " + mItems.length + " 冊" + esc(spendSub) + "）</div>";
    if (!mItems.length) {
      html += "<div class='card meta' style='text-align:center;padding:18px 12px;'>本月尚無" + (_mCalMode === "finished" ? "完讀" : "入手") + "紀錄，點上方 ◀ ▶ 可切換其他月份。</div>";
    } else {
      html += mItems.slice(0, 100).map(function (it, idx) {
        return _renderMobCalBookCard(it.book, _mCalMode, it.dStr, "m_" + idx);
      }).join("");
    }
    host.innerHTML = html;
    _hydrateMobCalImages(host);
    return;
  }

  const upcoming = (_wlData.physical || []).concat(_wlData.ebook || []).filter(function (b) {
    const d = String(b.publish_date || "").slice(0, 10);
    return d && d >= today;
  }).sort(function (a, b) {
    return String(a.publish_date || "").localeCompare(String(b.publish_date || ""));
  });

  const serVols = {};
  (_purData || []).forEach(function (b) {
    if (!b || classifyMobileCat(b, getBookAttrs(b)) === "doujin" || b.circle) return;
    const sn = seriesNameOf(b);
    if (!sn) return;
    const st = (_seriesStatuses && _seriesStatuses[sn]) || "";
    if (st === "暫緩" || st === "棄坑" || st === "paused" || st === "dropped") return;
    const n = parseVolNumStrict(b);
    if (n > 0 && n <= 200 && Math.floor(n) === n) {
      if (!serVols[sn]) serVols[sn] = {};
      serVols[sn][n] = true;
    }
  });

  const gaps = [];
  Object.keys(serVols).forEach(function (sn) {
    const nums = Object.keys(serVols[sn]).map(Number).sort(function (a, b) { return a - b; });
    if (nums.length < 2) return;
    const maxV = nums[nums.length - 1];
    const missing = [];
    for (let v = 1; v < maxV; v++) if (!serVols[sn][v]) missing.push(v);
    if (missing.length > 0 && missing.length <= 15) gaps.push({ series: sn, missing: missing, maxV: maxV });
  });
  gaps.sort(function (a, b) { return a.missing.length - b.missing.length; });

  html += "<div style='font-weight:800;font-size:.82rem;margin:6px 2px;'>📅 即將發售待購（" + upcoming.length + "）</div>";
  if (!upcoming.length) {
    html += "<div class='card meta' style='text-align:center;'>近期尚無預定發售的待購書籍</div>";
  } else {
    html += upcoming.slice(0, 30).map(function (b) {
      return "<div class='card' style='padding:10px 12px;'>" +
        "<div class='row' style='justify-content:space-between;'><span class='tag'>" + esc(String(b.publish_date).slice(0, 10)) + "</span>" +
        "<span class='meta'>" + esc(b.publisher || "") + "</span></div>" +
        "<div style='font-weight:800;font-size:.88rem;margin-top:4px;'>" + esc(formatMobileDisplayTitle(b).text) + "</div></div>";
    }).join("");
  }

  html += "<div style='font-weight:800;font-size:.82rem;margin:10px 2px 6px;'>🧩 疑似缺集提醒（" + gaps.length + " 系列）</div>";
  if (!gaps.length) {
    html += "<div class='card meta' style='text-align:center;'>太棒了！目前商業書架沒有偵測到集數斷層。</div>";
  } else {
    html += gaps.slice(0, 30).map(function (g) {
      return "<div class='card' style='padding:10px 12px;cursor:pointer;' onclick=\"openSeriesDrawer('" + escAttr(g.series) + "')\">" +
        "<div style='font-weight:800;font-size:.88rem;'>" + esc(g.series) + "</div>" +
        "<div class='meta' style='margin-top:3px;'>缺第 " + esc(g.missing.join("、")) + " 集（目前收到第 " + g.maxV + " 集）</div></div>";
    }).join("");
  }

  host.innerHTML = html;
  _hydrateMobCalImages(host);
}

async function renderMobileStats() {
  const host = document.getElementById("mmore-body");
  if (!host) return;
  let sumNtd = 0;
  let sumJpy = 0;
  (_purData || []).forEach(function (b) {
    const p = Number(b.sale_price || b.list_price || 0) || 0;
    if (isJpyBookMob(b)) sumJpy += p;
    else sumNtd += p;
  });

  const sigCount = (_pubSigsData || []).length + (_privUnlocked ? _privSigMem.length : 0);

  let html = "<div class='stat-grid' style='margin-bottom:12px;'>" +
    "<div class='stat-tile'><div class='stat-val'>" + (_purData || []).length + "</div><div class='stat-lbl'>🖼️ 已購總冊數</div></div>" +
    "<div class='stat-tile'><div class='stat-val'>" + ((_wlData.physical || []).length + (_wlData.ebook || []).length) + "</div><div class='stat-lbl'>🛒 待購總冊數</div></div>" +
    "<div class='stat-tile'><div class='stat-val'>" + sigCount + "</div><div class='stat-lbl'>✍️ 簽名收藏</div></div></div>";

  html += "<div class='card'>" +
    "<div style='font-weight:800;font-size:.88rem;margin-bottom:6px;'>💰 累計藏書花費</div>" +
    "<div style='font-size:1.15rem;font-weight:900;color:var(--m-accent);'>" + esc(fmtDualCurrencyMob(sumNtd,sumJpy)) + "</div>" +
    "<div class='meta' style='margin-top:4px;'>創作人主檔：" + (_personsData || []).length + " 位 · 同人社團：" + (_circlesData || []).length + " 個</div></div>";

  html += "<div style='font-weight:800;font-size:.82rem;margin:10px 2px 6px;'>⭐ 追蹤系列清單（" + (_trackedData || []).length + "）</div>";
  if (!(_trackedData || []).length) {
    html += "<div class='card meta' style='text-align:center;'>目前尚無追蹤系列紀錄</div>";
  } else {
    html += (_trackedData || []).slice(0, 60).map(function (t) {
      return "<div class='card' style='padding:10px 12px;'>" +
        "<div class='row' style='justify-content:space-between;'><div style='font-weight:800;font-size:.88rem;'>" + esc(t.series_name || "") + "</div>" +
        "<span class='tag'>" + (t.enabled ? "追蹤中" : "已停用") + "</span></div>" +
        "<div class='meta' style='margin-top:3px;'>已買 " + (t.bought_count || 0) + " · 待買 " + (t.wishlist_count || 0) + (t.max_vol ? " · 最高 " + esc(t.max_vol) : "") + "</div></div>";
    }).join("");
  }
  host.innerHTML = html;
  _hydrateMobCalImages(host);
}

// =========================================================================
// App 啟動初始化
// =========================================================================
(function bootstrapMobileApp() {
  try {
    const savedCovOv = JSON.parse(localStorage.getItem("bt_mob_series_cov_v1") || "{}") || {};
    _seriesCovOv = Object.assign({}, _seriesCovOv, savedCovOv);
  } catch (_) {}

  if (window.ZXingWASM && typeof window.ZXingWASM.prepareZXingModule === "function") {
    try {
      window.ZXingWASM.prepareZXingModule({
        overrides: { locateFile: function (p) { return "https://cdn.jsdelivr.net/npm/zxing-wasm@2.2.4/dist/reader/" + p; } }
      });
    } catch (_) {}
  }

  const qInp = document.getElementById("q");
  if (qInp) {
    qInp.addEventListener("keydown", function (ev) {
      if (ev.key === "Enter") { ev.preventDefault(); doSearch(); }
    });
  }

  window.addEventListener("beforeunload", function () {
    _privUnlocked = false;
    _privSigMem = [];
  });

  loadOfflineCache();
  updatePrivacyUiBadges();
  switchMobileTab("scan");
  syncOfflineCache(false);
})();
