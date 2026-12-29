// =========================================================================
// BookTracker Mobile v5.0.5 — views/more.js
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

function renderMobileCalTab() {
  const host = document.getElementById("mmore-body");
  if (!host) return;
  const today = _mTodayStr();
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

  let html = "<div style='font-weight:800;font-size:.82rem;margin:6px 2px;'>📅 即將發售待購（" + upcoming.length + "）</div>";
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
