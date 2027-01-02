// BookTracker GitHub Pages Interactive Showcase & Sandbox (100% De-identified Fictional Demo Data)
(function () {
  "use strict";

  const STORAGE_KEY = "bt_pages_demo_state_v1";
  const THEME_STYLE_KEY = "bt_pages_theme_style_v1";
  const THEME_MODE_KEY = "bt_pages_theme_mode_v1";

  function esc(s) {
    return String(s == null ? "" : s)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
  }

  function makeSvgCover(title, sub, c1, c2, badge) {
    const t = String(title || "").slice(0, 12);
    const s = String(sub || "").slice(0, 14);
    const b = String(badge || "");
    const svg =
      "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 240 360'>" +
      "<defs><linearGradient id='g' x1='0' y1='0' x2='1' y2='1'>" +
      "<stop offset='0%' stop-color='" + c1 + "'/><stop offset='100%' stop-color='" + c2 + "'/></linearGradient></defs>" +
      "<rect width='240' height='360' rx='14' fill='url(#g)'/>" +
      "<circle cx='195' cy='68' r='64' fill='rgba(255,255,255,0.12)'/>" +
      "<circle cx='42' cy='305' r='82' fill='rgba(255,255,255,0.09)'/>" +
      "<rect x='18' y='22' width='204' height='316' rx='10' fill='none' stroke='rgba(255,255,255,0.35)' stroke-width='1.5'/>" +
      (b ? "<rect x='28' y='34' width='86' height='26' rx='13' fill='rgba(15,23,42,0.55)'/><text x='71' y='51' text-anchor='middle' fill='#fff' font-size='12' font-weight='700' font-family='sans-serif'>" + esc(b) + "</text>" : "") +
      "<text x='120' y='175' text-anchor='middle' fill='#ffffff' font-size='22' font-weight='800' font-family='sans-serif'>" + esc(t) + "</text>" +
      "<text x='120' y='212' text-anchor='middle' fill='rgba(255,255,255,0.88)' font-size='13' font-family='sans-serif'>" + esc(s) + "</text>" +
      "<text x='120' y='318' text-anchor='middle' fill='rgba(255,255,255,0.68)' font-size='11' font-family='sans-serif'>BOOKTRACKER DEMO</text>" +
      "</svg>";
    return "data:image/svg+xml;charset=utf-8," + encodeURIComponent(svg);
  }

  function makeSvgBanner(c1, c2, label) {
    const svg =
      "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 600 180'>" +
      "<defs><linearGradient id='bg' x1='0' y1='0' x2='1' y2='1'>" +
      "<stop offset='0%' stop-color='" + c1 + "'/><stop offset='100%' stop-color='" + c2 + "'/></linearGradient></defs>" +
      "<rect width='600' height='180' fill='url(#bg)'/>" +
      "<circle cx='510' cy='38' r='88' fill='rgba(255,255,255,0.14)'/>" +
      "<circle cx='96' cy='150' r='72' fill='rgba(255,255,255,0.10)'/>" +
      "<text x='575' y='162' text-anchor='end' fill='rgba(255,255,255,0.6)' font-size='16' font-weight='700' font-family='sans-serif'>" + esc(label) + "</text>" +
      "</svg>";
    return "data:image/svg+xml;charset=utf-8," + encodeURIComponent(svg);
  }

  function buildInitialData() {
    const now = new Date();
    const ym = now.getFullYear() + "-" + String(now.getMonth() + 1).padStart(2, "0");
    const nextD = new Date(now.getFullYear(), now.getMonth() + 1, 12);
    const nextYm = nextD.getFullYear() + "-" + String(nextD.getMonth() + 1).padStart(2, "0");
    const prevD = new Date(now.getFullYear(), now.getMonth() - 1, 18);
    const prevYm = prevD.getFullYear() + "-" + String(prevD.getMonth() + 1).padStart(2, "0");

    return {
      owned: [
        { id: "b1", series: "星海圖書館紀事", title: "星海圖書館紀事 (01)", vol: 1, cat: "novel", media: "physical", publisher: "示範角川", author: "星野蒼", illustrator: "月見白", price: 260, buy_date: ym + "-03", finished_date: ym + "-06", read_status: "read", rating: 4.5, signed: false, completed: false, sensitive: false, note: "世界觀鋪陳非常迷人！", cover: makeSvgCover("星海圖書館", "Vol. 01 輕小說", "#1d4ed8", "#1e1b4b", "輕小說") },
        { id: "b2", series: "星海圖書館紀事", title: "星海圖書館紀事 (02)", vol: 2, cat: "novel", media: "dual", publisher: "示範角川", author: "星野蒼", illustrator: "月見白", price: 260, buy_date: ym + "-08", finished_date: ym + "-11", read_status: "read", rating: 5.0, signed: true, completed: false, sensitive: false, note: "書展限定親簽版入手！", cover: makeSvgCover("星海圖書館", "Vol. 02 親簽特裝", "#2563eb", "#312e81", "✍️ 簽名") },
        { id: "b3", series: "星海圖書館紀事", title: "星海圖書館紀事 (04)", vol: 4, cat: "novel", media: "physical", publisher: "示範角川", author: "星野蒼", illustrator: "月見白", price: 280, buy_date: ym + "-15", finished_date: "", read_status: "reading", rating: 4.0, signed: false, completed: false, sensitive: false, note: "第 3 集尚待補收（可測斷集提醒）", cover: makeSvgCover("星海圖書館", "Vol. 04 輕小說", "#3b82f6", "#1e293b", "輕小說") },
        { id: "b4", series: "霧都紅茶偵探社", title: "霧都紅茶偵探社 (01)", vol: 1, cat: "manga", media: "physical", publisher: "示範東立", author: "雨宮鈴", illustrator: "雨宮鈴", price: 140, buy_date: ym + "-05", finished_date: ym + "-06", read_status: "read", rating: 4.5, signed: false, completed: false, sensitive: false, note: "畫風清透、推理節奏明快", cover: makeSvgCover("霧都紅茶偵探", "Vol. 01 漫畫", "#0f766e", "#134e4a", "漫畫") },
        { id: "b5", series: "霧都紅茶偵探社", title: "霧都紅茶偵探社 (02)", vol: 2, cat: "manga", media: "physical", publisher: "示範東立", author: "雨宮鈴", illustrator: "雨宮鈴", price: 140, buy_date: ym + "-12", finished_date: ym + "-14", read_status: "read", rating: 5.0, signed: false, completed: true, sensitive: false, note: "精彩完結篇！", cover: makeSvgCover("霧都紅茶偵探", "Vol. 02 完結篇", "#14b8a6", "#115e59", "🏁 完結") },
        { id: "b6", series: "黃昏列車物語", title: "黃昏列車物語 (01)", vol: 1, cat: "manga", media: "ebook", publisher: "示範青文", author: "風早悠", illustrator: "風早悠", price: 120, buy_date: ym + "-19", finished_date: "", read_status: "unread", rating: 0, signed: false, completed: false, sensitive: false, note: "電子書特價入手", cover: makeSvgCover("黃昏列車物語", "Vol. 01 電子書", "#9a3412", "#431407", "📱 電子") },
        { id: "b7", series: "夏夜花火畫集", title: "夏夜花火插畫合集【C109】", vol: 1, cat: "doujin", media: "physical", publisher: "夏夜工坊", circle: "夏夜工坊", author: "月見白", illustrator: "月見白", price: 420, buy_date: ym + "-22", finished_date: ym + "-23", read_status: "read", rating: 5.0, signed: true, completed: false, sensitive: true, note: "會場購入附親簽色紙", cover: makeSvgCover("夏夜花火畫集", "同人全彩畫集", "#be185d", "#4c1d95", "🎨 同人") },
        { id: "b8", series: "冬日咖啡館雜記", title: "冬日咖啡館雜記 (全)", vol: 1, cat: "doujin", media: "physical", publisher: "白貓喫茶社", circle: "白貓喫茶社", author: "小森茶", illustrator: "小森茶", price: 320, buy_date: prevYm + "-18", finished_date: ym + "-02", read_status: "read", rating: 4.5, signed: false, completed: true, sensitive: true, note: "療癒系同人短篇集", cover: makeSvgCover("冬日咖啡館", "同人誌 (全)", "#7c2d12", "#451a03", "🎨 同人") }
      ],
      wishlist: [
        { id: "w1", series: "星海圖書館紀事", title: "星海圖書館紀事 (03)", cat: "novel", media: "physical", publisher: "示範角川", author: "星野蒼", illustrator: "月見白", price: 260, publish_date: ym + "-01", bucket: "released", cover: makeSvgCover("星海圖書館", "Vol. 03 補缺集", "#1d4ed8", "#312e81", "已發售") },
        { id: "w2", series: "星海圖書館紀事", title: "星海圖書館紀事 (05) 首刷限定版", cat: "novel", media: "physical", publisher: "示範角川", author: "星野蒼", illustrator: "月見白", price: 480, publish_date: ym + "-26", bucket: "month", cover: makeSvgCover("星海圖書館", "Vol. 05 限定版", "#4f46e5", "#1e1b4b", "本月預購") },
        { id: "w3", series: "黃昏列車物語", title: "黃昏列車物語 (02)", cat: "manga", media: "ebook", publisher: "示範青文", author: "風早悠", illustrator: "風早悠", price: 120, publish_date: ym + "-28", bucket: "month", cover: makeSvgCover("黃昏列車物語", "Vol. 02 電子版", "#c2410c", "#431407", "📱 電子") },
        { id: "w4", series: "白銀工坊的鍊金師", title: "白銀工坊的鍊金師 (01) 特裝版", cat: "novel", media: "physical", publisher: "示範東立", author: "星野蒼", illustrator: "月見白", price: 520, publish_date: nextYm + "-12", bucket: "future", cover: makeSvgCover("白銀工坊", "Vol. 01 未來預購", "#0369a1", "#0c4a6e", "未來預購") },
        { id: "w5", series: "蒼穹航路誌", title: "蒼穹航路誌 (03)", cat: "manga", media: "ebook", publisher: "示範尖端", author: "雨宮鈴", illustrator: "雨宮鈴", price: 135, publish_date: nextYm + "-19", bucket: "future", cover: makeSvgCover("蒼穹航路誌", "Vol. 03 未來預購", "#047857", "#064e3b", "📱 電子") }
      ],
      creators: [
        { id: "c1", name: "月見白", roles: ["繪師", "同人作家"], fav: true, favGroup: "本命繪師", supporting: true, platforms: ["Fanbox", "Fantia", "Patreon"], links: ["X", "Pixiv", "Fanbox", "Fantia", "Booth"], circles: ["夏夜工坊"], booksCount: 4, sigsCount: 2, banner: makeSvgBanner("#be185d", "#312e81", "TSUKIMI SHIRO"), avatar: makeSvgCover("月見白", "繪師", "#ec4899", "#4f46e5", "") },
        { id: "c2", name: "星野蒼", roles: ["輕小說作者"], fav: true, favGroup: "必追作者", supporting: false, platforms: [], links: ["X", "官網"], circles: [], booksCount: 3, sigsCount: 1, banner: makeSvgBanner("#1d4ed8", "#0f172a", "HOSHINO AO"), avatar: makeSvgCover("星野蒼", "作者", "#3b82f6", "#1e3a8a", "") },
        { id: "c3", name: "雨宮鈴", roles: ["漫畫家"], fav: false, favGroup: "", supporting: true, platforms: ["Fanbox"], links: ["X", "Pixiv", "Fanbox"], circles: [], booksCount: 2, sigsCount: 1, banner: makeSvgBanner("#0f766e", "#1e293b", "AMAMIYA SUZU"), avatar: makeSvgCover("雨宮鈴", "漫畫家", "#14b8a6", "#115e59", "") }
      ],
      signatures: [
        { id: "s1", title: "星海圖書館紀事 (02) 台北書展親簽本", signer: "星野蒼 × 月見白", event: "國際動漫節簽名會", date: ym + "-08", visibility: "public" },
        { id: "s2", title: "夏夜花火插畫合集 親簽色紙（附屬名）", signer: "月見白", event: "夏季同人販售會", date: ym + "-22", visibility: "private" },
        { id: "s3", title: "霧都紅茶偵探社 複製原畫親簽版", signer: "雨宮鈴", event: "紀念特展", date: prevYm + "-10", visibility: "public" }
      ],
      demoNewbooks: [
        { title: "星海圖書館紀事 (05) 首刷限定版", publisher: "示範角川", publish_date: ym + "-26", is_vip: true, is_tracked: true },
        { title: "白銀工坊的鍊金師 (01) 特裝版", publisher: "示範東立", publish_date: nextYm + "-12", is_vip: true, is_tracked: false },
        { title: "蒼穹航路誌 (03)", publisher: "示範尖端", publish_date: nextYm + "-19", is_vip: false, is_tracked: true },
        { title: "青空咖啡館日常 (01)", publisher: "示範青文", publish_date: ym + "-10", is_vip: false, is_tracked: false }
      ]
    };
  }

  let data = null;
  function loadDemoData() {
    try {
      const raw = localStorage.getItem(STORAGE_KEY);
      if (raw) {
        const p = JSON.parse(raw);
        if (p && Array.isArray(p.owned) && Array.isArray(p.wishlist)) return p;
      }
    } catch (_) {}
    return buildInitialData();
  }
  function saveDemoData() {
    try { localStorage.setItem(STORAGE_KEY, JSON.stringify(data)); } catch (_) {}
  }

  const ui = {
    tab: "shelf",
    shelfMode: "series",
    shelfStyle: "grid",
    shelfMinimal: false,
    safeBlur: false,
    shelfCat: "all",
    shelfSignedOnly: false,
    shelfCompletedOnly: false,
    shelfQuery: "",
    wlView: "kanban",
    wlMedia: "all",
    publicMode: false,
    sponsorStyle: "royal",
    calMode: "bought",
    calYear: new Date().getFullYear(),
    calMonth: new Date().getMonth(),
    tgView: "home",
    tgWeekDays: 30,
    tgWlFilter: "all",
    tgWlSort: "pub_asc",
    tgNbScope: "all",
    tgNbTime: "future",
    tgNbSort: "pub_asc"
  };

  function showToast(msg) {
    const el = document.getElementById("demo-toast");
    if (!el) return;
    el.textContent = msg;
    el.classList.add("show");
    clearTimeout(showToast._t);
    showToast._t = setTimeout(function () { el.classList.remove("show"); }, 2400);
  }

  function openModal(title, html) {
    const m = document.getElementById("demo-modal");
    const t = document.getElementById("demo-modal-title");
    const b = document.getElementById("demo-modal-body");
    if (!m || !t || !b) return;
    t.textContent = title;
    b.innerHTML = html;
    m.classList.add("open");
  }
  function closeModal() {
    document.getElementById("demo-modal")?.classList.remove("open");
  }

  function applyTheme(styleVal, modeVal) {
    const st = styleVal || localStorage.getItem(THEME_STYLE_KEY) || "soft_mist";
    const md = modeVal || localStorage.getItem(THEME_MODE_KEY) || "light";
    document.documentElement.setAttribute("data-style", st);
    document.documentElement.setAttribute("data-theme", md);
    try {
      localStorage.setItem(THEME_STYLE_KEY, st);
      localStorage.setItem(THEME_MODE_KEY, md);
    } catch (_) {}
    const sel = document.getElementById("site-theme-style");
    if (sel) sel.value = st;
    const btn = document.getElementById("btn-site-mode");
    if (btn) btn.textContent = md === "dark" ? "☀️ 淺色" : "🌙 深色";
  }

  function renderHeroPreview() {
    const kOwn = document.getElementById("hero-kpi-owned");
    const kWl = document.getElementById("hero-kpi-wl");
    const kSig = document.getElementById("hero-kpi-sig");
    if (kOwn) kOwn.textContent = String(data.owned.length);
    if (kWl) kWl.textContent = String(data.wishlist.length);
    if (kSig) kSig.textContent = String(data.owned.filter(function (x) { return x.signed; }).length + data.signatures.length);
    const shelf = document.getElementById("hero-mini-shelf");
    if (shelf) {
      shelf.innerHTML = data.owned.slice(0, 4).map(function (b) {
        return "<div class='mini-cov'><img src='" + b.cover + "' alt='" + esc(b.title) + "' /></div>";
      }).join("");
    }
  }

  function renderShelfTab(host) {
    const q = ui.shelfQuery.trim().toLowerCase();
    const list = data.owned.filter(function (b) {
      if (ui.shelfCat !== "all" && b.cat !== ui.shelfCat) return false;
      if (ui.shelfSignedOnly && !b.signed) return false;
      if (ui.shelfCompletedOnly && !b.completed) return false;
      if (q && !(b.title + " " + b.author + " " + b.publisher + " " + (b.circle || "")).toLowerCase().includes(q)) return false;
      return true;
    });

    let toolbar =
      "<div class='sb-toolbar'>" +
      "<input type='text' id='sb-shelf-q' class='inp' style='min-width:200px;flex:1;' placeholder='🔍 搜尋書名、作者、出版社或社團...' value='" + esc(ui.shelfQuery) + "' />" +
      "<button type='button' class='btn btn-sm " + (ui.shelfMode === "series" ? "btn-primary" : "") + "' data-smode='series'>📦 套書</button>" +
      "<button type='button' class='btn btn-sm " + (ui.shelfMode === "single" ? "btn-primary" : "") + "' data-smode='single'>📖 單冊</button>" +
      "<button type='button' class='btn btn-sm " + (ui.shelfStyle === "wood" ? "btn-warn" : "") + "' id='sb-btn-wood'>🪵 實木書櫃：" + (ui.shelfStyle === "wood" ? "開" : "關") + "</button>" +
      "<button type='button' class='btn btn-sm " + (ui.shelfMinimal ? "btn-primary" : "") + "' id='sb-btn-min'>✨ 極簡純書封</button>" +
      "<button type='button' class='btn btn-sm " + (ui.safeBlur ? "btn-warn" : "") + "' id='sb-btn-blur'>🙈 防窺模糊：" + (ui.safeBlur ? "開" : "關") + "</button>" +
      "</div>" +
      "<div class='sb-toolbar'>" +
      [["all", "全部"], ["novel", "📖 輕小說"], ["manga", "📚 漫畫"], ["doujin", "🎨 同人誌"]].map(function (c) {
        return "<button type='button' class='chip " + (ui.shelfCat === c[0] ? "on" : "") + "' data-scat='" + c[0] + "'>" + c[1] + "</button>";
      }).join("") +
      "<button type='button' class='chip " + (ui.shelfSignedOnly ? "on" : "") + "' id='sb-chk-sig'>✍️ 只看簽名本</button>" +
      "<button type='button' class='chip " + (ui.shelfCompletedOnly ? "on" : "") + "' id='sb-chk-done'>🏁 只看完結</button>" +
      "</div>";

    const gridCls = "demo-shelf-grid" + (ui.shelfStyle === "wood" ? " wood-mode" : "") + (ui.shelfMinimal ? " minimal-mode" : "");
    let cardsHtml = "";

    if (!list.length) {
      cardsHtml = "<div style='text-align:center;color:var(--muted);padding:40px;'>目前條件下沒有示範書籍，可點上方清除篩選。</div>";
    } else if (ui.shelfMode === "series") {
      const map = {};
      list.forEach(function (b) {
        if (!map[b.series]) map[b.series] = [];
        map[b.series].push(b);
      });
      cardsHtml = "<div class='" + gridCls + "'>" + Object.keys(map).map(function (sn) {
        const arr = map[sn].slice().sort(function (a, b) { return a.vol - b.vol; });
        const rep = arr[0];
        const vols = arr.map(function (x) { return x.vol; });
        const maxV = Math.max.apply(null, vols);
        const missing = [];
        if (rep.cat !== "doujin" && maxV >= 2) {
          for (let v = 1; v < maxV; v++) if (vols.indexOf(v) < 0) missing.push(v);
        }
        const hasSigned = arr.some(function (x) { return x.signed; });
        const hasDone = arr.some(function (x) { return x.completed; });
        const sens = arr.some(function (x) { return x.sensitive; });
        return "<div class='book-card" + (sens ? " is-sensitive" : "") + (ui.safeBlur ? " safe-blur" : "") + "' data-open-series='" + esc(sn) + "'>" +
          "<div class='book-cov'><img src='" + rep.cover + "' alt='" + esc(sn) + "' />" +
          "<div class='blur-badge'>🙈 防窺模糊保護</div>" +
          "<div class='cov-tl'><span class='mini-tag'>共 " + arr.length + " 冊</span>" + (missing.length ? "<span class='mini-tag warn'>⚠️ 缺第 " + missing.join(",") + " 集</span>" : "") + "</div>" +
          "<div class='cov-br'>" + (hasDone ? "<span class='mini-tag ok'>🏁 完結</span>" : "") + (hasSigned ? "<span class='mini-tag gold'>✍️ 簽名</span>" : "") + "</div>" +
          "</div><div class='book-meta'><div class='book-title'>" + esc(sn) + "</div><div class='book-sub'>" + esc(rep.publisher) + " · 點擊展開集數</div></div></div>";
      }).join("") + "</div>";
    } else {
      cardsHtml = "<div class='" + gridCls + "'>" + list.map(function (b) {
        const mediaLbl = b.media === "dual" ? "📦+📱 雙版" : (b.media === "ebook" ? "📱 電子" : "📦 實體");
        return "<div class='book-card" + (b.sensitive ? " is-sensitive" : "") + (ui.safeBlur ? " safe-blur" : "") + "' data-open-book='" + esc(b.id) + "'>" +
          "<div class='book-cov'><img src='" + b.cover + "' alt='" + esc(b.title) + "' />" +
          "<div class='blur-badge'>🙈 防窺模糊保護</div>" +
          "<div class='cov-tl'><span class='mini-tag'>" + mediaLbl + "</span></div>" +
          (b.rating > 0 ? "<div class='cov-tr'><span class='mini-tag gold'>★ " + b.rating.toFixed(1) + "</span></div>" : "") +
          "<div class='cov-br'>" + (b.completed ? "<span class='mini-tag ok'>🏁 完結</span>" : "") + (b.signed ? "<span class='mini-tag gold'>✍️ 簽名</span>" : "") + "</div>" +
          "</div><div class='book-meta'><div class='book-title'>" + esc(b.title) + "</div><div class='book-sub'>" + esc(b.publisher + " · " + b.buy_date) + "</div></div></div>";
      }).join("") + "</div>";
    }

    host.innerHTML = toolbar + cardsHtml;
    host.querySelector("#sb-shelf-q")?.addEventListener("input", function (e) { ui.shelfQuery = e.target.value; renderSandbox(); });
    host.querySelectorAll("[data-smode]").forEach(function (btn) {
      btn.onclick = function () { ui.shelfMode = btn.dataset.smode; renderSandbox(); };
    });
    host.querySelector("#sb-btn-wood").onclick = function () { ui.shelfStyle = ui.shelfStyle === "wood" ? "grid" : "wood"; renderSandbox(); };
    host.querySelector("#sb-btn-min").onclick = function () { ui.shelfMinimal = !ui.shelfMinimal; renderSandbox(); };
    host.querySelector("#sb-btn-blur").onclick = function () { ui.safeBlur = !ui.safeBlur; renderSandbox(); };
    host.querySelectorAll("[data-scat]").forEach(function (c) {
      c.onclick = function () { ui.shelfCat = c.dataset.scat; renderSandbox(); };
    });
    host.querySelector("#sb-chk-sig").onclick = function () { ui.shelfSignedOnly = !ui.shelfSignedOnly; renderSandbox(); };
    host.querySelector("#sb-chk-done").onclick = function () { ui.shelfCompletedOnly = !ui.shelfCompletedOnly; renderSandbox(); };
    host.querySelectorAll("[data-open-series]").forEach(function (el) {
      el.onclick = function () { openSeriesDrawer(el.dataset.openSeries); };
    });
    host.querySelectorAll("[data-open-book]").forEach(function (el) {
      el.onclick = function () { openBookEditor(el.dataset.openBook); };
    });
  }

  function openSeriesDrawer(seriesName) {
    const arr = data.owned.filter(function (b) { return b.series === seriesName; }).sort(function (a, b) { return a.vol - b.vol; });
    const html = arr.map(function (b) {
      return "<div class='wl-item' style='cursor:pointer;' data-edit-b='" + esc(b.id) + "'>" +
        "<img class='wl-thumb' src='" + b.cover + "' alt='' />" +
        "<div style='flex:1;'><div style='font-weight:800;'>" + esc(b.title) + (b.signed ? " ✍️" : "") + (b.completed ? " 🏁" : "") + "</div>" +
        "<div style='font-size:0.78rem;color:var(--muted);'>" + esc(b.publisher + " · 入手 " + b.buy_date + (b.rating ? (" · ★" + b.rating.toFixed(1)) : "")) + "</div>" +
        (b.note ? "<div style='font-size:0.78rem;margin-top:3px;'>📝 " + esc(b.note) + "</div>" : "") +
        "</div><span class='btn btn-sm'>✏️ 編輯</span></div>";
    }).join("");
    openModal("📦 系列抽屜：" + seriesName + "（共 " + arr.length + " 冊）", html);
    document.getElementById("demo-modal-body")?.querySelectorAll("[data-edit-b]").forEach(function (el) {
      el.onclick = function () { openBookEditor(el.dataset.editB); };
    });
  }

  function openBookEditor(bookId) {
    const b = data.owned.find(function (x) { return x.id === bookId; });
    if (!b) return;
    const html =
      "<div style='display:flex;gap:12px;margin-bottom:12px;'>" +
      "<img src='" + b.cover + "' style='width:84px;height:122px;border-radius:8px;object-fit:cover;' alt='' />" +
      "<div style='flex:1;'><div style='font-weight:900;font-size:1rem;'>" + esc(b.title) + "</div>" +
      "<div style='font-size:0.82rem;color:var(--muted);margin-top:4px;'>作者：" + esc(b.author) + "｜繪師：" + esc(b.illustrator) + "<br/>出版社：" + esc(b.publisher) + "｜入手日：" + esc(b.buy_date) + "</div></div></div>" +
      "<div style='display:grid;grid-template-columns:1fr 1fr;gap:10px;margin-bottom:10px;'>" +
      "<label style='font-size:0.82rem;font-weight:700;'>⭐ 個人半星評分<select id='ed-rating' class='sel' style='width:100%;margin-top:4px;'>" +
      [0, 0.5, 1, 1.5, 2, 2.5, 3, 3.5, 4, 4.5, 5].map(function (v) {
        return "<option value='" + v + "'" + (Number(b.rating) === v ? " selected" : "") + ">" + (v === 0 ? "尚未評分" : ("★ " + v.toFixed(1))) + "</option>";
      }).join("") + "</select></label>" +
      "<label style='font-size:0.82rem;font-weight:700;'>📖 閱讀進度<select id='ed-read' class='sel' style='width:100%;margin-top:4px;'>" +
      [["unread", "📕 未看"], ["reading", "📖 閱讀中"], ["read", "✅ 已讀（自動寫完讀日）"]].map(function (p) {
        return "<option value='" + p[0] + "'" + (b.read_status === p[0] ? " selected" : "") + ">" + p[1] + "</option>";
      }).join("") + "</select></label></div>" +
      "<div style='display:flex;gap:14px;margin-bottom:10px;font-size:0.84rem;'>" +
      "<label><input type='checkbox' id='ed-signed'" + (b.signed ? " checked" : "") + " /> ✍️ 簽名書（Y 欄確認）</label>" +
      "<label><input type='checkbox' id='ed-done'" + (b.completed ? " checked" : "") + " /> 🏁 完結卷（Z 欄）</label></div>" +
      "<label style='font-size:0.82rem;font-weight:700;display:block;margin-bottom:12px;'>📝 獨立閱讀心得<textarea id='ed-note' class='inp' rows='3' style='width:100%;margin-top:4px;'>" + esc(b.note || "") + "</textarea></label>" +
      "<button type='button' id='ed-save-btn' class='btn btn-primary' style='width:100%;'>💾 儲存試玩變更</button>";
    openModal("✏️ 單書即時編輯（示範沙盒）", html);
    document.getElementById("ed-save-btn").onclick = function () {
      b.rating = parseFloat(document.getElementById("ed-rating").value) || 0;
      b.read_status = document.getElementById("ed-read").value;
      if (b.read_status === "read" && !b.finished_date) {
        const d = new Date();
        b.finished_date = d.getFullYear() + "-" + String(d.getMonth() + 1).padStart(2, "0") + "-" + String(d.getDate()).padStart(2, "0");
      }
      b.signed = document.getElementById("ed-signed").checked;
      b.completed = document.getElementById("ed-done").checked;
      b.note = document.getElementById("ed-note").value.trim();
      saveDemoData();
      closeModal();
      renderHeroPreview();
      renderSandbox();
      showToast("✅ 已更新《" + b.title + "》的示範評分與屬性！");
    };
  }

  function renderWishlistTab(host) {
    const items = data.wishlist.filter(function (w) {
      if (ui.wlMedia !== "all" && w.media !== ui.wlMedia) return false;
      return true;
    });
    const tb =
      "<div class='sb-toolbar'>" +
      [["all", "📚 全部待購"], ["physical", "📦 實體待購"], ["ebook", "📱 電子待購"]].map(function (m) {
        return "<button type='button' class='chip " + (ui.wlMedia === m[0] ? "on" : "") + "' data-wlm='" + m[0] + "'>" + m[1] + "</button>";
      }).join("") +
      "<div style='margin-left:auto;display:flex;gap:6px;'>" +
      "<button type='button' class='btn btn-sm " + (ui.wlView === "kanban" ? "btn-primary" : "") + "' data-wlv='kanban'>🗂️ 狀態看板</button>" +
      "<button type='button' class='btn btn-sm " + (ui.wlView === "list" ? "btn-primary" : "") + "' data-wlv='list'>📋 清單模式</button>" +
      "</div></div>";

    function cardHtml(w) {
      return "<div class='wl-item'>" +
        "<img class='wl-thumb' src='" + w.cover + "' alt='' />" +
        "<div style='flex:1;min-width:0;'>" +
        "<div style='font-weight:800;font-size:0.84rem;'>" + esc(w.title) + "</div>" +
        "<div style='font-size:0.74rem;color:var(--muted);margin-top:2px;'>" + (w.media === "ebook" ? "📱 電子" : "📦 實體") + " · " + esc(w.publisher) + " · " + esc(w.publish_date) + " · NT$" + w.price + "</div>" +
        "<button type='button' class='btn btn-sm btn-ok' style='margin-top:6px;' data-buy-w='" + esc(w.id) + "'>✅ 一鍵轉入已購買</button>" +
        "</div></div>";
    }

    let body = "";
    if (!items.length) {
      body = "<div style='text-align:center;padding:36px;color:var(--muted);'>此待購篩選已清空！可點上方「🔄 重置示範資料」還原。</div>";
    } else if (ui.wlView === "kanban") {
      const cols = [
        ["released", "✅ 已發售待買"],
        ["month", "🗓️ 本月即將發售"],
        ["future", "⏳ 未來預購"]
      ];
      body = "<div class='kanban-grid'>" + cols.map(function (c) {
        const sub = items.filter(function (x) { return x.bucket === c[0]; });
        return "<div class='kanban-col'><h4><span>" + c[1] + "</span><span class='pill'>" + sub.length + "</span></h4>" +
          (sub.length ? sub.map(cardHtml).join("") : "<div style='font-size:0.78rem;color:var(--muted);padding:12px 0;'>目前無項目</div>") + "</div>";
      }).join("") + "</div>";
    } else {
      body = "<div style='display:grid;grid-template-columns:repeat(auto-fill,minmax(320px,1fr));gap:10px;'>" + items.map(cardHtml).join("") + "</div>";
    }

    host.innerHTML = tb + body;
    host.querySelectorAll("[data-wlm]").forEach(function (b) { b.onclick = function () { ui.wlMedia = b.dataset.wlm; renderSandbox(); }; });
    host.querySelectorAll("[data-wlv]").forEach(function (b) { b.onclick = function () { ui.wlView = b.dataset.wlv; renderSandbox(); }; });
    host.querySelectorAll("[data-buy-w]").forEach(function (btn) {
      btn.onclick = function () {
        const idx = data.wishlist.findIndex(function (x) { return x.id === btn.dataset.buyW; });
        if (idx < 0) return;
        const item = data.wishlist.splice(idx, 1)[0];
        const d = new Date();
        const todayIso = d.getFullYear() + "-" + String(d.getMonth() + 1).padStart(2, "0") + "-" + String(d.getDate()).padStart(2, "0");
        const mVol = item.title.match(/\((\d+)\)/);
        data.owned.unshift({
          id: "b_" + Date.now(), series: item.series, title: item.title, vol: mVol ? parseInt(mVol[1], 10) : 1,
          cat: item.cat, media: item.media, publisher: item.publisher, author: item.author, illustrator: item.illustrator,
          price: item.price, buy_date: todayIso, finished_date: "", read_status: "unread", rating: 0,
          signed: false, completed: false, sensitive: false, note: "從待購看板一鍵轉入已購買！", cover: item.cover
        });
        saveDemoData();
        renderHeroPreview();
        renderSandbox();
        showToast("🎉 已將《" + item.title + "》轉入示範書櫃與今日入手月曆！");
      };
    });
  }

  function renderCreatorsTab(host) {
    const tb =
      "<div class='sb-toolbar'>" +
      "<button type='button' class='btn btn-sm " + (ui.publicMode ? "btn-ok" : "") + "' id='sb-pub-mode'>🛡️ 公開展示模式：" + (ui.publicMode ? "開啟（已隱藏私密簽名）" : "關閉（顯示全部）") + "</button>" +
      "<select id='sb-sp-style' class='sel' title='切換贊助中徽章顯示樣式'>" +
      "<option value='royal'" + (ui.sponsorStyle === "royal" ? " selected" : "") + ">👑 贊助樣式：尊榮金框</option>" +
      "<option value='pill'" + (ui.sponsorStyle === "pill" ? " selected" : "") + ">💎 贊助樣式：精簡徽章</option>" +
      "<option value='icons'" + (ui.sponsorStyle === "icons" ? " selected" : "") + ">🌈 贊助樣式：多平台圖標</option>" +
      "</select></div>";

    const crHtml = "<div class='creator-grid'>" + data.creators.map(function (c) {
      let spBadge = "";
      if (c.supporting) {
        if (ui.sponsorStyle === "royal") spBadge = "<span class='sp-royal'>👑 贊助中 · " + c.platforms.length + " 平台</span>";
        else if (ui.sponsorStyle === "pill") spBadge = "<span class='sp-pill'>💎 贊助中</span>";
        else spBadge = c.platforms.map(function (p) { return "<span class='sp-pill'>💖 " + esc(p) + "</span>"; }).join(" ");
      }
      return "<div class='cr-card'>" +
        "<div class='cr-banner'><img src='" + c.banner + "' alt='' /></div>" +
        "<div class='cr-body'>" +
        "<div class='cr-top'><img class='cr-avatar' src='" + c.avatar + "' alt='' />" +
        "<div style='flex:1;'><div class='cr-name'>" + esc(c.name) + "</div><div style='font-size:0.75rem;color:var(--muted);'>" + esc(c.roles.join(" · ")) + "</div></div>" +
        "<button type='button' class='btn btn-sm' data-fav-c='" + esc(c.id) + "'>" + (c.fav ? "❤️ 最愛" : "🤍 收藏") + "</button></div>" +
        "<div class='cr-pills'>" + (c.favGroup ? "<span class='pill'>🏷️ " + esc(c.favGroup) + "</span>" : "") + spBadge +
        "<span class='pill'>📚 " + c.booksCount + " 冊</span><span class='pill'>✍️ " + c.sigsCount + " 簽名</span></div>" +
        "<div class='cr-pills'>" + c.links.map(function (lk) { return "<span class='chip' style='cursor:default;'>🔗 " + esc(lk) + "</span>"; }).join("") + "</div>" +
        "</div></div>";
    }).join("") + "</div>";

    const visSigs = data.signatures.filter(function (s) { return !ui.publicMode || s.visibility !== "private"; });
    const sigHtml =
      "<h4 style='margin:18px 0 10px;'>✍️ 簽名收藏館（目前顯示 " + visSigs.length + " / 共 " + data.signatures.length + " 件）</h4>" +
      "<div style='display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:10px;'>" +
      visSigs.map(function (s) {
        const isPriv = s.visibility === "private";
        return "<div class='card' style='padding:12px;'>" +
          "<div style='display:flex;justify-content:space-between;gap:6px;'><strong>" + esc(s.title) + "</strong>" +
          "<span class='pill'>" + (isPriv ? "🔒 私密" : "🌐 公開") + "</span></div>" +
          "<div style='font-size:0.78rem;color:var(--muted);margin-top:4px;'>簽名者：" + esc(s.signer) + " · " + esc(s.event) + " (" + esc(s.date) + ")</div></div>";
      }).join("") + "</div>";

    host.innerHTML = tb + crHtml + sigHtml;
    host.querySelector("#sb-pub-mode").onclick = function () {
      ui.publicMode = !ui.publicMode;
      renderSandbox();
      showToast(ui.publicMode ? "🛡️ 已開啟公開展示模式：私密簽名已實體隱藏！" : "🔓 已切換回個人完整管理模式");
    };
    host.querySelector("#sb-sp-style").onchange = function (e) { ui.sponsorStyle = e.target.value; renderSandbox(); };
    host.querySelectorAll("[data-fav-c]").forEach(function (btn) {
      btn.onclick = function () {
        const c = data.creators.find(function (x) { return x.id === btn.dataset.favC; });
        if (c) { c.fav = !c.fav; saveDemoData(); renderSandbox(); }
      };
    });
  }

  function renderCalendarTab(host) {
    const yr = ui.calYear;
    const mo = ui.calMonth;
    const ym = yr + "-" + String(mo + 1).padStart(2, "0");
    const firstDow = new Date(yr, mo, 1).getDay();
    const daysInMonth = new Date(yr, mo + 1, 0).getDate();
    const byDay = {};
    const src = ui.calMode === "release" ? data.wishlist : data.owned;
    let total = 0;
    let spend = 0;
    src.forEach(function (b) {
      const dStr = ui.calMode === "release" ? b.publish_date : (ui.calMode === "bought" ? b.buy_date : b.finished_date);
      if (dStr && dStr.slice(0, 7) === ym) {
        const dd = parseInt(dStr.slice(8, 10), 10);
        if (dd >= 1 && dd <= daysInMonth) {
          if (!byDay[dd]) byDay[dd] = [];
          byDay[dd].push(b);
          total++;
          spend += Number(b.price || 0);
        }
      }
    });

    const tb =
      "<div class='sb-toolbar'>" +
      [["release", "🗓️ 未來發售"], ["bought", "🛍️ 入手書封"], ["finished", "📖 完讀書封"]].map(function (m) {
        return "<button type='button' class='chip " + (ui.calMode === m[0] ? "on" : "") + "' data-cmode='" + m[0] + "'>" + m[1] + "</button>";
      }).join("") +
      "<div style='margin-left:auto;display:flex;align-items:center;gap:8px;'>" +
      "<button type='button' class='btn btn-sm' id='sb-cal-prev'>◀ 上月</button>" +
      "<strong>" + yr + " 年 " + (mo + 1) + " 月（" + total + " 冊 · NT$" + spend.toLocaleString("zh-TW") + "）</strong>" +
      "<button type='button' class='btn btn-sm' id='sb-cal-next'>下月 ▶</button></div></div>";

    let grid = "<div class='cal-grid'>" + ["日", "一", "二", "三", "四", "五", "六"].map(function (w) {
      return "<div class='cal-hd'>週" + w + "</div>";
    }).join("");
    for (let i = 0; i < firstDow; i++) grid += "<div class='cal-cell' style='opacity:.35;'></div>";
    for (let d = 1; d <= daysInMonth; d++) {
      const arr = byDay[d] || [];
      grid += "<div class='cal-cell" + (arr.length ? " has-books" : "") + "'" + (arr.length ? (" data-cal-day='" + d + "'") : "") + ">" +
        "<div style='display:flex;justify-content:space-between;font-size:0.74rem;'><strong>" + d + "</strong>" +
        (arr.length ? "<span style='color:var(--primary);font-weight:800;'>" + arr.length + " 冊</span>" : "") + "</div>" +
        "<div class='cal-thumbs'>" + arr.slice(0, 3).map(function (b) { return "<img src='" + b.cover + "' title='" + esc(b.title) + "' alt='' />"; }).join("") + "</div></div>";
    }
    grid += "</div>";

    host.innerHTML = tb + grid;
    host.querySelectorAll("[data-cmode]").forEach(function (b) { b.onclick = function () { ui.calMode = b.dataset.cmode; renderSandbox(); }; });
    host.querySelector("#sb-cal-prev").onclick = function () {
      const nd = new Date(ui.calYear, ui.calMonth - 1, 1);
      ui.calYear = nd.getFullYear(); ui.calMonth = nd.getMonth(); renderSandbox();
    };
    host.querySelector("#sb-cal-next").onclick = function () {
      const nd = new Date(ui.calYear, ui.calMonth + 1, 1);
      ui.calYear = nd.getFullYear(); ui.calMonth = nd.getMonth(); renderSandbox();
    };
    host.querySelectorAll("[data-cal-day]").forEach(function (cell) {
      cell.onclick = function () {
        const dd = parseInt(cell.dataset.calDay, 10);
        const arr = byDay[dd] || [];
        const iso = ym + "-" + String(dd).padStart(2, "0");
        openModal("📅 " + iso + " 書單明細（" + arr.length + " 冊）", arr.map(function (b) {
          return "<div class='wl-item'><img class='wl-thumb' src='" + b.cover + "' alt='' /><div><strong>" + esc(b.title) + "</strong><div style='font-size:0.78rem;color:var(--muted);'>" + esc(b.publisher + " · NT$" + b.price) + "</div></div></div>";
        }).join(""));
      };
    });
  }

  function renderTelegramTab(host) {
    let text = "";
    let kb = [];
    const todayIso = (function () {
      const d = new Date();
      return d.getFullYear() + "-" + String(d.getMonth() + 1).padStart(2, "0") + "-" + String(d.getDate()).padStart(2, "0");
    })();

    if (ui.tgView === "home") {
      text = "📚 BookTracker 追書小幫手選單（模擬器）\n點下方原生按鈕體驗原地切換選單，個人與群組聊天室 100% 相容！\n\n💡 正式版支援：電腦開機拍照解碼條碼 ⇄ 關機 5 秒自動交棒 24H 雲端接手。";
      kb = [
        [{ t: "📅 近期發售新書", a: "week" }, { t: "🛒 待購清單總覽", a: "wl" }],
        [{ t: "🆕 新書清單總覽", a: "new" }, { t: "📊 書庫統計總覽", a: "stats" }],
        [{ t: "✍️ 簽名書清單", a: "sig" }, { t: "🧩 斷集缺卷清單", a: "gap" }]
      ];
    } else if (ui.tgView === "week") {
      const end = new Date(Date.now() + ui.tgWeekDays * 86400000);
      const endIso = end.getFullYear() + "-" + String(end.getMonth() + 1).padStart(2, "0") + "-" + String(end.getDate()).padStart(2, "0");
      const hits = data.wishlist.filter(function (w) { return w.publish_date >= todayIso && w.publish_date <= endIso; });
      const lbl = ui.tgWeekDays === 365 ? "全部未來" : (ui.tgWeekDays + " 天內");
      text = "📅 近期發售（" + lbl + "・共 " + hits.length + " 本）\n" + (hits.length ? hits.map(function (w, i) { return (i + 1) + ". " + w.publish_date + " 《" + w.title + "》"; }).join("\n") : "此天數區間內暫無待購發售，可點下方拉長天數！");
      kb = [
        [7, 14, 30, 60, 365].map(function (d) { return { t: (ui.tgWeekDays === d ? "• " : "") + (d === 365 ? "全部" : (d + "天")), a: "wk:" + d }; }),
        [{ t: "🆕 改看新書清單總覽（可切未來預購）", a: "new" }],
        [{ t: "🏠 返回主選單", a: "home" }]
      ];
    } else if (ui.tgView === "wl") {
      let arr = data.wishlist.slice();
      if (ui.tgWlFilter === "phys") arr = arr.filter(function (x) { return x.media === "physical"; });
      else if (ui.tgWlFilter === "eb") arr = arr.filter(function (x) { return x.media === "ebook"; });
      else if (ui.tgWlFilter === "unrel") arr = arr.filter(function (x) { return x.publish_date > todayIso; });
      arr.sort(function (a, b) { return ui.tgWlSort === "pub_desc" ? b.publish_date.localeCompare(a.publish_date) : a.publish_date.localeCompare(b.publish_date); });
      const sortLbl = ui.tgWlSort === "pub_desc" ? "📅 出版 新→舊" : "📅 出版 舊→新";
      text = "🛒 待購清單（共 " + arr.length + " 本）\n排序：" + sortLbl + "\n" + (arr.map(function (w, i) { return (i + 1) + ". 《" + w.title + "》（" + w.publish_date + "）"; }).join("\n") || "無符合項目");
      kb = [
        [{ t: (ui.tgWlFilter === "all" ? "• " : "") + "📚 全部", a: "wlf:all" }, { t: (ui.tgWlFilter === "phys" ? "• " : "") + "📦 實體", a: "wlf:phys" }, { t: (ui.tgWlFilter === "eb" ? "• " : "") + "📱 電子", a: "wlf:eb" }, { t: (ui.tgWlFilter === "unrel" ? "• " : "") + "⏳ 未發售", a: "wlf:unrel" }],
        [{ t: "🔄 " + sortLbl + " ▸", a: "wls" }, { t: "🏠 返回主選單", a: "home" }]
      ];
    } else if (ui.tgView === "new") {
      let arr = data.demoNewbooks.slice();
      if (ui.tgNbScope === "vip") arr = arr.filter(function (x) { return x.is_vip; });
      else if (ui.tgNbScope === "focus") arr = arr.filter(function (x) { return x.is_vip || x.is_tracked; });
      if (ui.tgNbTime === "future") arr = arr.filter(function (x) { return x.publish_date > todayIso; });
      arr.sort(function (a, b) { return ui.tgNbSort === "pub_desc" ? b.publish_date.localeCompare(a.publish_date) : a.publish_date.localeCompare(b.publish_date); });
      const tLbl = ui.tgNbTime === "future" ? "⏳ 未來未發售" : "📅 全部時間";
      const sLbl = ui.tgNbSort === "pub_desc" ? "📅 出版 新→舊" : "📅 出版 舊→新";
      text = "🆕 新書清單｜" + tLbl + "（共 " + arr.length + " 本）\n排序：" + sLbl + "\n" + (arr.map(function (b, i) { return (i + 1) + ". " + (b.is_vip ? "👑" : (b.is_tracked ? "⭐" : "•")) + "《" + b.title + "》（" + b.publish_date + "）"; }).join("\n") || "無符合項目");
      kb = [
        [{ t: (ui.tgNbScope === "all" ? "• " : "") + "🆕 全部", a: "nbs:all" }, { t: (ui.tgNbScope === "focus" ? "• " : "") + "👑 關注+追蹤", a: "nbs:focus" }, { t: (ui.tgNbScope === "vip" ? "• " : "") + "👑 VIP", a: "nbs:vip" }],
        [{ t: tLbl + " ▸", a: "nbt" }, { t: "🔄 " + sLbl + " ▸", a: "nbo" }],
        [{ t: "🏠 返回主選單", a: "home" }]
      ];
    } else if (ui.tgView === "stats") {
      const spend = data.owned.reduce(function (acc, b) { return acc + Number(b.price || 0); }, 0);
      const sigN = data.owned.filter(function (b) { return b.signed; }).length;
      text = "📊 BookTracker 書庫統計總覽\n• ✅ 已購買藏書：" + data.owned.length + " 本\n• 🛒 待購買清單：" + data.wishlist.length + " 本\n• ✍️ 簽名書（嚴格只認 Y 欄）：" + sigN + " 本\n• 💰 累計已購金額：NT$ " + spend.toLocaleString("zh-TW");
      kb = [[{ t: "🛒 看待購清單", a: "wl" }, { t: "🏠 返回主選單", a: "home" }]];
    } else if (ui.tgView === "sig") {
      const sArr = data.owned.filter(function (b) { return b.signed; });
      text = "✍️ 簽名書清單（共 " + sArr.length + " 本）\n" + sArr.map(function (b, i) { return (i + 1) + ". ✅《" + b.title + "》（" + b.author + "）"; }).join("\n");
      kb = [[{ t: "🏠 返回主選單", a: "home" }]];
    } else {
      text = "🧩 斷集缺卷清單（共 1 組系列）\n1. 星海圖書館紀事：缺第 3 集\n\n💡 回到「🛒 待購買清單」把第 3 集一鍵轉入已購買後，斷集就會消失！";
      kb = [[{ t: "🏠 返回主選單", a: "home" }]];
    }

    host.innerHTML =
      "<div class='tg-sim-wrap'>" +
      "<div class='tg-sim-head'><span>✈️ @BookTracker_DemoBot</span><span style='font-size:0.75rem;opacity:.9;'>🔁 自動接力模式</span></div>" +
      "<div class='tg-sim-chat'>" +
      "<div class='tg-bubble'>" + esc(text) + "</div>" +
      "<div class='tg-kb'>" + kb.map(function (row) {
        return "<div class='tg-kb-row'>" + row.map(function (btn) {
          return "<button type='button' class='tg-kb-btn' data-tga='" + esc(btn.a) + "'>" + esc(btn.t) + "</button>";
        }).join("") + "</div>";
      }).join("") + "</div></div></div>";

    host.querySelectorAll("[data-tga]").forEach(function (btn) {
      btn.onclick = function () {
        const a = btn.dataset.tga;
        if (a.indexOf("wk:") === 0) { ui.tgView = "week"; ui.tgWeekDays = parseInt(a.slice(3), 10); }
        else if (a.indexOf("wlf:") === 0) { ui.tgView = "wl"; ui.tgWlFilter = a.slice(4); }
        else if (a === "wls") { ui.tgView = "wl"; ui.tgWlSort = ui.tgWlSort === "pub_asc" ? "pub_desc" : "pub_asc"; }
        else if (a.indexOf("nbs:") === 0) { ui.tgView = "new"; ui.tgNbScope = a.slice(4); }
        else if (a === "nbt") { ui.tgView = "new"; ui.tgNbTime = ui.tgNbTime === "future" ? "all" : "future"; }
        else if (a === "nbo") { ui.tgView = "new"; ui.tgNbSort = ui.tgNbSort === "pub_asc" ? "pub_desc" : "pub_asc"; }
        else { ui.tgView = a; }
        renderSandbox();
      };
    });
  }

  function renderSandbox() {
    document.querySelectorAll(".sb-tab").forEach(function (t) {
      t.classList.toggle("active", t.dataset.sbTab === ui.tab);
    });
    const host = document.getElementById("sandbox-body");
    if (!host) return;
    if (ui.tab === "shelf") renderShelfTab(host);
    else if (ui.tab === "wishlist") renderWishlistTab(host);
    else if (ui.tab === "creators") renderCreatorsTab(host);
    else if (ui.tab === "calendar") renderCalendarTab(host);
    else renderTelegramTab(host);
  }

  async function hydrateLatestGitHubRelease() {
    try {
      const resp = await fetch("https://api.github.com/repos/haruhi9420/BookTracker/releases/latest", {
        headers: { Accept: "application/vnd.github+json" }
      });
      if (!resp.ok) return;
      const j = await resp.json();
      const tag = String(j.tag_name || "").trim();
      const assets = Array.isArray(j.assets) ? j.assets : [];
      const zipAsset = assets.find(function (a) { return /\.zip$/i.test(String(a.name || "")); });
      const dlUrl = (zipAsset && zipAsset.browser_download_url) || j.html_url || "";
      if (tag) {
        const pill = document.getElementById("site-ver-pill");
        if (pill) pill.textContent = tag;
        const heroBtn = document.getElementById("hero-dl-btn");
        if (heroBtn) {
          heroBtn.textContent = "⬇️ 下載 Windows 正式版（" + tag + "）";
          if (dlUrl) heroBtn.href = dlUrl;
        }
        const navBtn = document.getElementById("nav-dl-btn");
        if (navBtn && dlUrl) navBtn.href = dlUrl;
      }
    } catch (_) {}
  }

  function init() {
    data = loadDemoData();
    applyTheme();

    document.getElementById("site-theme-style")?.addEventListener("change", function (e) {
      applyTheme(e.target.value, document.documentElement.getAttribute("data-theme"));
    });
    document.getElementById("btn-site-mode")?.addEventListener("click", function () {
      const cur = document.documentElement.getAttribute("data-theme") || "light";
      applyTheme(document.documentElement.getAttribute("data-style"), cur === "dark" ? "light" : "dark");
    });
    document.querySelectorAll(".sb-tab").forEach(function (btn) {
      btn.onclick = function () { ui.tab = btn.dataset.sbTab; renderSandbox(); };
    });
    document.getElementById("btn-sb-reset")?.addEventListener("click", function () {
      data = buildInitialData();
      saveDemoData();
      renderHeroPreview();
      renderSandbox();
      showToast("🔄 已重置全部虛構示範書庫資料！");
    });
    document.getElementById("btn-sb-fs")?.addEventListener("click", function () {
      const shell = document.getElementById("sandbox-shell");
      const btn = document.getElementById("btn-sb-fs");
      if (!shell) return;
      const on = shell.classList.toggle("is-fullscreen");
      if (btn) btn.textContent = on ? "✕ 退出全螢幕" : "⛶ 展開全螢幕";
    });
    document.getElementById("demo-modal-close")?.addEventListener("click", closeModal);
    document.getElementById("demo-modal")?.addEventListener("click", function (e) {
      if (e.target && e.target.id === "demo-modal") closeModal();
    });

    renderHeroPreview();
    renderSandbox();
    hydrateLatestGitHubRelease();
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();
