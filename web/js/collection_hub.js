/**
 * BookTracker v5.1.16 — 👤 創作人共通樞紐（海報圖卡牆全面跟隨 11 套主題深淺配色＋最愛分群＋多平台贊助＋12 平台彩標）＋ ✍️ 簽名收藏館前端模組
 * -------------------------------------------------------------------------------------------------------------
 * - 零編譯原生 ES6，12 大平台與 3 款贊助徽章規則直接讀取 /api/rules/manifest（單一真相源）。
 * - 頭像與背景橫幅上傳統一收容至 data/media/creators/（/api/media/creators/<key>），未設定時自動帶代表作書封。
 * - 內建全域「🛡️ 公開展示模式」與防窺模糊連動，嚴格隔離私密實拍圖與敏感封面。
 */
(function () {
  "use strict";

  const BUILTIN_ROLES = [
    "作者", "漫畫家", "繪師", "聲優", "作畫監督",
    "作曲者", "歌手", "偶像明星", "Vtuber", "Youtuber"
  ];
  const BUILTIN_ITEM_TYPES = [
    "書籍", "色紙", "海報", "拍立得", "簽名照", "CD・唱片", "周邊", "其他"
  ];
  const BUILTIN_SIGN_STYLES = [
    "親筆簽名", "親筆簽繪", "印刷簽", "複製簽", "其他"
  ];
  const ACQUIRE_METHODS = [
    "簽名會", "抽選", "通販", "展場", "二手購入", "贈品", "其他"
  ];

  const FALLBACK_PLATFORMS = [
    { key: "pixiv", label: "Pixiv", color: "#0096FA", primary: true, support_eligible: false },
    { key: "x", label: "X", color: "#18181B", border: "rgba(255,255,255,0.28)", primary: true, support_eligible: false },
    { key: "fanbox", label: "FANBOX", color: "#D97706", primary: true, support_eligible: true },
    { key: "patreon", label: "Patreon", color: "#E63946", primary: true, support_eligible: true },
    { key: "fantia", label: "Fantia", color: "#059669", primary: true, support_eligible: true },
    { key: "fanza", label: "FANZA", color: "#BE123C", primary: true, support_eligible: true },
    { key: "dlsite", label: "DLsite", color: "#1D4ED8", primary: false, support_eligible: true },
    { key: "booth", label: "BOOTH", color: "#F43F5E", primary: false, support_eligible: true },
    { key: "skeb", label: "Skeb", color: "#0F766E", primary: false, support_eligible: true },
    { key: "discord", label: "Discord", color: "#5865F2", primary: false, support_eligible: true },
    { key: "youtube", label: "YouTube", color: "#DC2626", primary: false, support_eligible: true },
    { key: "site", label: "官網", color: "#475569", primary: false, support_eligible: false },
  ];

  const PLAT_ICONS = {
    pixiv: `<svg width="11" height="11" viewBox="0 0 24 24" fill="currentColor"><path d="M5 4h7.5a6.5 6.5 0 0 1 0 13H9v4H5V4zm4 4v5h3.5a2.5 2.5 0 0 0 0-5H9z"/></svg>`,
    x: `<svg width="10" height="10" viewBox="0 0 24 24" fill="currentColor"><path d="M18.2 2H21l-6.6 7.5L22 22h-6l-4.7-6.2L5.8 22H3l7-8L2 2h6.1l4.2 5.6L18.2 2z"/></svg>`,
    fanbox: `<svg width="11" height="11" viewBox="0 0 24 24" fill="currentColor"><path d="M4 6l8-3 8 3v12l-8 3-8-3V6zm8 1.5L7 9.4v5.2l5 1.9 5-1.9V9.4l-5-1.9z"/></svg>`,
    patreon: `<svg width="11" height="11" viewBox="0 0 24 24" fill="currentColor"><rect x="4" y="4" width="4" height="16" rx="1"/><circle cx="15" cy="10" r="6"/></svg>`,
    fantia: `<svg width="11" height="11" viewBox="0 0 24 24" fill="currentColor"><path d="M12 2l2.9 6.2 6.8.9-5 4.7 1.3 6.7L12 17.3 6 20.5l1.3-6.7-5-4.7 6.8-.9L12 2z"/></svg>`,
    fanza: `<svg width="11" height="11" viewBox="0 0 24 24" fill="currentColor"><path d="M5 4h14v4H9v3h8v4H9v5H5V4z"/></svg>`,
    dlsite: `<svg width="11" height="11" viewBox="0 0 24 24" fill="currentColor"><path d="M4 5h7a7 7 0 0 1 0 14H4V5zm4 4v6h3a3 3 0 0 0 0-6H8z"/></svg>`,
    booth: `<svg width="11" height="11" viewBox="0 0 24 24" fill="currentColor"><path d="M4 9l2-5h12l2 5v10a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V9zm4 3v5h8v-5H8z"/></svg>`,
    skeb: `<svg width="11" height="11" viewBox="0 0 24 24" fill="currentColor"><path d="M3 17.2V21h3.8L18.9 8.9l-3.8-3.8L3 17.2zM20.7 7a1 1 0 0 0 0-1.4l-2.3-2.3a1 1 0 0 0-1.4 0l-1.8 1.8 3.8 3.8L20.7 7z"/></svg>`,
    discord: `<svg width="11" height="11" viewBox="0 0 24 24" fill="currentColor"><path d="M20 5.5A17 17 0 0 0 15.8 4l-.6 1.2a15 15 0 0 0-6.4 0L8.2 4A17 17 0 0 0 4 5.5C1.8 8.8 1.2 12 1.5 15.2A17 17 0 0 0 6.7 18l1.1-1.7a11 11 0 0 1-1.8-.9l.4-.3a12 12 0 0 0 11.2 0l.4.3c-.6.4-1.2.7-1.8.9l1.1 1.7a17 17 0 0 0 5.2-2.8c.4-3.7-.6-7-2.5-9.7zM9 13.5a1.5 1.5 0 1 1 0-3 1.5 1.5 0 0 1 0 3zm6 0a1.5 1.5 0 1 1 0-3 1.5 1.5 0 0 1 0 3z"/></svg>`,
    youtube: `<svg width="11" height="11" viewBox="0 0 24 24" fill="currentColor"><path d="M22 12c0-3-.3-4.7-1-5.4-.7-.8-2.3-1-9-1s-8.3.2-9 1c-.7.7-1 2.4-1 5.4s.3 4.7 1 5.4c.7.8 2.3 1 9 1s8.3-.2 9-1c.7-.7 1-2.4 1-5.4zM10 15V9l5.5 3L10 15z"/></svg>`,
    site: `<svg width="11" height="11" viewBox="0 0 24 24" fill="currentColor"><path d="M12 2a10 10 0 1 0 0 20 10 10 0 0 0 0-20zm7 9h-3a14 14 0 0 0-1.4-5.2A8 8 0 0 1 19 11zm-7-7c1 1.4 1.8 3.9 2 7h-4c.2-3.1 1-5.6 2-7zM5 13h3c.2 2 .7 3.8 1.4 5.2A8 8 0 0 1 5 13z"/></svg>`,
  };

  const SUP_BADGE_META = {
    royal: {
      cls: "btc-sup-pill btc-sup-royal",
      label: "✦ 冰藍星鑽",
      icon: `<svg width="11" height="11" viewBox="0 0 24 24" fill="currentColor"><path d="M12 2l3.2 6.5 7.2 1-5.2 5.1 1.2 7.2L12 18.4 5.6 21.8l1.2-7.2L1.6 9.5l7.2-1L12 2z"/></svg>`,
    },
    violet: {
      cls: "btc-sup-pill btc-sup-violet",
      label: "👑 皇冠紫粉",
      icon: `<svg width="11" height="11" viewBox="0 0 24 24" fill="currentColor"><path d="M3 18h18v2H3v-2zm0-2L5 7l4.5 4L12 5l2.5 6L19 7l2 9H3z"/></svg>`,
    },
    emerald: {
      cls: "btc-sup-pill btc-sup-emerald",
      label: "🛡️ 翠綠徽盾",
      icon: `<svg width="11" height="11" viewBox="0 0 24 24" fill="currentColor"><path d="M12 2L4 5v6.1c0 5.1 3.4 9.8 8 10.9 4.6-1.1 8-5.8 8-10.9V5l-8-3zm-1 14l-3.5-3.5 1.4-1.4L11 13.2l4.6-4.6 1.4 1.4L11 16z"/></svg>`,
    },
  };

  function getPlatformList() {
    const m = window.__btRulesManifest && window.__btRulesManifest.creators && window.__btRulesManifest.creators.platforms;
    return (Array.isArray(m) && m.length) ? m : FALLBACK_PLATFORMS;
  }

  function getPlatformMap() {
    const map = {};
    getPlatformList().forEach(p => { map[p.key] = p; });
    return map;
  }

  function getDefaultFavGroups() {
    const m = window.__btRulesManifest && window.__btRulesManifest.creators && window.__btRulesManifest.creators.default_favorite_groups;
    return (Array.isArray(m) && m.length) ? m : ["🌟 本命必收", "🎨 畫風神級", "📚 長期追更", "💎 珍藏大師"];
  }

  function creatorMediaUrl(val) {
    const v = String(val || "").trim();
    if (!v) return "";
    if (/^https?:\/\//i.test(v) || v.startsWith("/")) return v;
    return `/api/media/creators/${encodeURIComponent(v)}`;
  }

  const colState = {
    initialized: false,
    publicMode: false,
    subTab: "persons", // "persons" | "signatures"
    persons: [],
    ignoredCount: 0,
    favoriteGroups: [],
    sponsorBadgeStyle: "royal", // "royal" | "violet" | "emerald"
    signatures: [],
    publicCount: 0,
    privateCount: 0,
    personQuery: "",
    personRole: "",
    personSort: "fav_works_desc", // "fav_works_desc" | "works_desc" | "sig_desc" | "name_asc"
    personQuick: "all",           // "all" | "favorite" | "supporting" | "signed" | "doujin" | "crossover"
    personFavGroup: "all",
    personView: "poster",         // "poster"（預設海報圖卡牆）| "compact"
    personShowLimit: 120,
    sigShowLimit: 80,
    sigVisibility: "",
    sigRole: "",
    sigItemType: "",
    sigQuery: "",
    drafts: [],
    editingMediaKeys: [],
    editingMediaZone: "collection_public",
  };

  function esc(str) {
    return String(str == null ? "" : str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function toast(msg, isErr) {
    if (typeof window.showToast === "function") {
      window.showToast(msg, !!isErr);
    } else {
      console.log(isErr ? "[ERR]" : "[OK]", msg);
    }
  }

  async function reqJson(url, opts) {
    const res = await fetch(url, opts || {});
    const data = await res.json().catch(() => ({ ok: false, error: "伺服器回應非 JSON" }));
    if (!res.ok || data.ok === false) {
      throw new Error(data.error || ("HTTP " + res.status));
    }
    return data;
  }

  function pmParam(hasQuery) {
    if (!colState.publicMode) return "";
    return (hasQuery ? "&" : "?") + "public_mode=1";
  }

  function mediaUrl(visibility, mediaKey) {
    const zone = visibility === "private" ? "collection_private" : "collection_public";
    return `/api/media/${zone}/${encodeURIComponent(mediaKey)}` + pmParam(false);
  }

  function injectStyles() {
    if (document.getElementById("bt-collection-styles")) return;
    const st = document.createElement("style");
    st.id = "bt-collection-styles";
    st.textContent = `
      .btc-shell { display: flex; flex-direction: column; gap: 14px; }
      .btc-topbar {
        display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between;
        gap: 12px; padding: 14px 18px; border-radius: var(--radius, 14px);
        background: var(--panel); border: 1px solid var(--border); box-shadow: var(--shadow-card);
      }
      .btc-subtabs { display: flex; gap: 8px; flex-wrap: wrap; }
      .btc-subtab-btn {
        padding: 8px 15px; border-radius: 10px; border: 1px solid var(--border-strong);
        background: var(--surface-inset); color: var(--text-2); font-weight: 700;
        font-size: 0.88rem; cursor: pointer; transition: all 0.14s ease;
      }
      .btc-subtab-btn:hover { border-color: var(--primary); color: var(--text); }
      .btc-subtab-btn.active {
        background: var(--primary); color: var(--primary-fg, #fff); border-color: var(--primary);
      }
      .btc-public-toggle {
        display: inline-flex; align-items: center; gap: 8px; padding: 7px 14px;
        border-radius: 999px; border: 2px solid var(--border-strong);
        background: var(--surface-inset); color: var(--text); font-weight: 700;
        font-size: 0.85rem; cursor: pointer; user-select: none;
      }
      .btc-public-toggle.on {
        border-color: #16a34a; background: rgba(22, 163, 74, 0.16); color: var(--text);
      }
      .btc-public-banner {
        padding: 10px 14px; border-radius: 10px; border: 1px solid #16a34a;
        background: rgba(22, 163, 74, 0.13); color: var(--text); font-size: 0.85rem;
        font-weight: 600; display: flex; align-items: center; justify-content: space-between; gap: 10px;
      }
      .btc-grid {
        display: grid; grid-template-columns: repeat(auto-fill, minmax(340px, 1fr)); gap: 14px;
      }
      .btc-poster-card {
        position: relative; overflow: hidden; border-radius: 14px; min-height: 118px;
        border: 1.5px solid var(--border-strong); background: var(--panel-solid);
        box-shadow: var(--shadow-card); cursor: pointer;
        transition: transform 0.16s ease, box-shadow 0.18s ease, border-color 0.18s ease;
        display: flex; flex-direction: column; justify-content: space-between;
      }
      .btc-poster-card:hover {
        transform: translateY(-2px); border-color: var(--primary);
        box-shadow: var(--shadow-hover, 0 12px 26px rgba(0,0,0,0.28));
      }
      .btc-poster-card.is-fav {
        border-color: color-mix(in srgb, #f59e0b 82%, var(--primary));
        box-shadow: 0 0 0 1px rgba(245, 158, 11, 0.3), 0 8px 20px rgba(245, 158, 11, 0.18);
      }
      .btc-poster-bg {
        position: absolute; inset: 0; background-size: cover; background-position: center;
        transform: scale(1.04); transition: filter 0.2s ease, transform 0.25s ease;
      }
      .btc-poster-bg.is-fallback {
        background: linear-gradient(135deg,
          color-mix(in srgb, var(--primary) 24%, var(--panel-solid)) 0%,
          var(--panel-2) 56%,
          var(--surface-inset) 100%);
      }
      .btc-poster-card:hover .btc-poster-bg { transform: scale(1.09); }
      .btc-poster-scrim {
        position: absolute; inset: 0;
        background: linear-gradient(95deg,
          color-mix(in srgb, var(--panel-solid) 94%, transparent) 0%,
          color-mix(in srgb, var(--panel-solid) 82%, transparent) 52%,
          color-mix(in srgb, var(--panel-solid) 42%, transparent) 100%);
      }
      .btc-poster-card.is-fav .btc-poster-scrim {
        background: linear-gradient(95deg,
          color-mix(in srgb, var(--panel-solid) 90%, #f59e0b 10%) 0%,
          color-mix(in srgb, var(--panel-solid) 78%, #f59e0b 10%) 52%,
          color-mix(in srgb, var(--panel-solid) 44%, #f59e0b 10%) 100%);
      }
      html[data-theme="light"] .btc-poster-scrim {
        background: linear-gradient(95deg,
          color-mix(in srgb, var(--panel-solid) 96%, transparent) 0%,
          color-mix(in srgb, var(--panel-solid) 88%, transparent) 54%,
          color-mix(in srgb, var(--panel-solid) 48%, transparent) 100%);
      }
      html[data-theme="light"] .btc-poster-card.is-fav .btc-poster-scrim {
        background: linear-gradient(95deg,
          color-mix(in srgb, var(--panel-solid) 92%, #f59e0b 8%) 0%,
          color-mix(in srgb, var(--panel-solid) 84%, #f59e0b 8%) 54%,
          color-mix(in srgb, var(--panel-solid) 50%, #f59e0b 8%) 100%);
      }
      .btc-safe-blur { filter: blur(16px) brightness(0.76) !important; }
      html[data-theme="light"] .btc-safe-blur { filter: blur(16px) opacity(0.55) !important; }
      .btc-poster-inner {
        position: relative; z-index: 2; display: flex; align-items: center; gap: 13px;
        padding: 13px 44px 10px 13px;
      }
      .btc-poster-avatar {
        width: 68px; height: 68px; border-radius: 12px; overflow: hidden; flex-shrink: 0;
        border: 2px solid color-mix(in srgb, var(--panel-solid) 55%, var(--border-strong));
        box-shadow: 0 4px 12px rgba(0,0,0,0.22);
        background: linear-gradient(135deg, var(--primary), var(--accent, var(--primary)));
        display: flex; align-items: center; justify-content: center; color: var(--primary-fg, #ffffff);
        font-size: 1.45rem; font-weight: 800; position: relative;
      }
      .btc-poster-avatar img { width: 100%; height: 100%; object-fit: cover; display: block; }
      .btc-poster-body { min-width: 0; flex: 1; display: flex; flex-direction: column; gap: 5px; }
      .btc-poster-badges { display: flex; flex-wrap: wrap; align-items: center; gap: 5px; }
      .btc-poster-name {
        font-size: 1.08rem; font-weight: 800; color: var(--text); line-height: 1.25;
        text-shadow: 0 1px 3px rgba(0,0,0,0.35); word-break: break-word;
      }
      html[data-theme="light"] .btc-poster-name { text-shadow: none; }
      .btc-poster-role { font-size: 0.74rem; font-weight: 600; color: var(--text-2); margin-left: 5px; }
      .btc-poster-sub { font-size: 0.76rem; color: var(--text-2); line-height: 1.35; }
      .btc-poster-foot {
        position: relative; z-index: 2; display: flex; align-items: center; justify-content: space-between;
        gap: 6px; padding: 6px 12px 9px; border-top: 1px solid var(--border);
        background: color-mix(in srgb, var(--surface-inset) 86%, transparent);
        backdrop-filter: blur(4px);
      }
      .btc-poster-foot-meta {
        font-size: 0.73rem; color: var(--muted); overflow: hidden; text-overflow: ellipsis;
        white-space: nowrap; max-width: 52%;
      }
      .btc-poster-foot .btn { font-size: 0.74rem; padding: 3px 8px; }
      .btc-heart-btn {
        position: absolute; top: 9px; right: 9px; z-index: 4; width: 30px; height: 30px;
        border-radius: 999px; border: 1px solid var(--border-strong);
        background: color-mix(in srgb, var(--panel-solid) 86%, transparent);
        color: var(--text); backdrop-filter: blur(5px);
        display: inline-flex; align-items: center; justify-content: center; font-size: 0.9rem;
        cursor: pointer; transition: transform 0.14s ease, background 0.14s ease, border-color 0.14s ease;
      }
      .btc-heart-btn:hover { transform: scale(1.1); background: var(--panel-solid); border-color: var(--primary); }
      .btc-heart-btn.active { background: rgba(245,158,11,0.22); border-color: rgba(245,158,11,0.92); }
      .btc-plat-more {
        display: inline-flex; align-items: center; padding: 2px 7px; border-radius: 6px;
        font-size: 0.72rem; font-weight: 700;
        background: var(--surface-inset); color: var(--text); border: 1px solid var(--border-strong);
      }
      .btc-fav-pill {
        display: inline-flex; align-items: center; gap: 3px; padding: 2px 8px; border-radius: 999px;
        font-size: 0.73rem; font-weight: 800; background: var(--fav-grad, linear-gradient(135deg, #f59e0b, #fbbf24));
        color: var(--fav-fg, #1f1300); box-shadow: 0 2px 8px rgba(245,158,11,0.35); white-space: nowrap;
      }
      .btc-sup-pill {
        display: inline-flex; align-items: center; gap: 4px; padding: 2px 8px; border-radius: 999px;
        font-size: 0.73rem; font-weight: 800; color: #ffffff; border: 1px solid rgba(255,255,255,0.35);
        white-space: nowrap; box-shadow: 0 2px 8px rgba(0,0,0,0.28);
      }
      .btc-sup-royal { background: var(--sup-royal, linear-gradient(135deg, #1d4ed8, #06b6d4)); }
      .btc-sup-violet { background: var(--sup-violet, linear-gradient(135deg, #7c3aed, #db2777)); }
      .btc-sup-emerald { background: var(--sup-emerald, linear-gradient(135deg, #0d9488, #10b981)); }
      .btc-sup-dot {
        display: inline-flex; align-items: center; justify-content: center; width: 17px; height: 17px;
        border-radius: 5px; color: #ffffff; border: 1px solid rgba(255,255,255,0.45);
        text-decoration: none; cursor: pointer;
      }
      .btc-plat-pill {
        display: inline-flex; align-items: center; gap: 4px; padding: 2px 7px; border-radius: 6px;
        font-size: 0.72rem; font-weight: 700; color: #ffffff; text-decoration: none;
        box-shadow: 0 2px 6px rgba(0,0,0,0.28); white-space: nowrap; transition: filter 0.12s ease;
      }
      .btc-plat-pill:hover { filter: brightness(1.12); color: #ffffff; }
      .btc-card {
        background: var(--panel); border: 1px solid var(--border); border-radius: 12px;
        padding: 14px 16px; display: flex; flex-direction: column; gap: 8px;
        box-shadow: var(--shadow-card);
      }
      .btc-card-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 8px; }
      .btc-title { font-size: 1.02rem; font-weight: 800; color: var(--text); word-break: break-word; }
      .btc-meta { font-size: 0.82rem; color: var(--muted); line-height: 1.45; }
      .btc-chips { display: flex; flex-wrap: wrap; gap: 5px; }
      .btc-chip {
        display: inline-flex; align-items: center; gap: 4px; padding: 2px 9px;
        border-radius: 999px; font-size: 0.76rem; font-weight: 700;
        background: var(--surface-inset); color: var(--text-2); border: 1px solid var(--border-strong);
      }
      .btc-chip-pub {
        background: rgba(22, 163, 74, 0.16); color: var(--text); border-color: rgba(22, 163, 74, 0.55);
      }
      .btc-chip-priv {
        background: rgba(217, 119, 6, 0.18); color: var(--text); border-color: rgba(217, 119, 6, 0.6);
      }
      .btc-chip-role {
        background: rgba(59, 130, 246, 0.16); color: var(--text); border-color: rgba(59, 130, 246, 0.45);
      }
      .btc-stat-bar {
        display: flex; flex-wrap: wrap; gap: 6px; padding: 6px 8px; border-radius: 8px;
        background: var(--surface-inset); border: 1px solid var(--border); font-size: 0.78rem;
        font-weight: 700; color: var(--text-2);
      }
      .btc-thumb-row { display: flex; gap: 8px; flex-wrap: wrap; margin-top: 4px; }
      .btc-thumb {
        width: 72px; height: 72px; object-fit: cover; border-radius: 8px;
        border: 1px solid var(--border-strong); cursor: zoom-in; background: var(--surface-inset);
      }
      .btc-actions { display: flex; flex-wrap: wrap; gap: 6px; margin-top: auto; padding-top: 6px; border-top: 1px solid var(--border); }
      .btc-modal-backdrop {
        position: fixed; inset: 0; z-index: 950; background: rgba(0, 0, 0, 0.62);
        display: flex; align-items: center; justify-content: center; padding: 18px;
      }
      .btc-modal {
        width: min(760px, 96vw); max-height: 88vh; overflow-y: auto;
        background: var(--panel-solid, var(--panel)); color: var(--text);
        border: 1px solid var(--border-strong); border-radius: 14px; padding: 18px 20px;
        box-shadow: 0 20px 50px rgba(0, 0, 0, 0.45);
      }
      .btc-modal-wide { width: min(980px, 96vw); }
      .btc-form-grid {
        display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 10px;
      }
      .btc-field { display: flex; flex-direction: column; gap: 4px; }
      .btc-field label { font-size: 0.8rem; font-weight: 700; color: var(--text-2); }
      .btc-wall-sec {
        margin-top: 12px; padding: 12px; border-radius: 10px;
        background: var(--surface-inset); border: 1px solid var(--border);
      }
      .btc-wall-sec h4 { margin: 0 0 8px 0; font-size: 0.94rem; color: var(--text); }
      .btc-signer-row { display: flex; gap: 8px; align-items: center; margin-bottom: 6px; flex-wrap: wrap; }
      .btc-empty {
        text-align: center; padding: 32px 16px; color: var(--muted); font-size: 0.9rem;
        border: 1px dashed var(--border-strong); border-radius: 12px; background: var(--surface-inset);
      }
      .bt-creator-link {
        display: inline-flex; align-items: center; gap: 2px; padding: 0 5px; margin: 1px 2px 1px 0;
        border-radius: 6px; border: 1px solid transparent; background: transparent;
        color: var(--link, #60a5fa); font: inherit; font-weight: 700; cursor: pointer;
        text-decoration: underline dotted; text-underline-offset: 2px; transition: all 0.12s ease;
      }
      .bt-creator-link:hover {
        background: rgba(59, 130, 246, 0.16); border-color: rgba(59, 130, 246, 0.45);
        text-decoration: none;
      }
    `;
    document.head.appendChild(st);
  }

  function ensureShell() {
    const root = document.getElementById("bt-collection-root");
    if (!root) return null;
    injectStyles();
    if (!colState.initialized) {
      colState.initialized = true;
      root.innerHTML = `
        <div class="btc-shell">
          <div class="btc-topbar">
            <div class="btc-subtabs">
              <button type="button" class="btc-subtab-btn active" id="btc-tab-persons">👤 創作人共通樞紐</button>
              <button type="button" class="btc-subtab-btn" id="btc-tab-signatures">✍️ 簽名收藏館</button>
            </div>
            <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
              <button type="button" id="btc-btn-public-mode" class="btc-public-toggle" title="開啟後立即隱藏所有不可公開簽名、私密計數與私密實拍圖，安全展示收藏給親友">
                <span id="btc-pm-icon">🔓</span>
                <span id="btc-pm-label">公開展示模式：關閉</span>
              </button>
              <button type="button" id="btc-btn-refresh" class="btn btn-sm">🔄 重新載入</button>
            </div>
          </div>
          <div id="btc-public-banner" class="btc-public-banner" style="display:none;">
            <span>🛡️ <strong>公開展示模式已啟動</strong> — 目前已全面隔離「🔒 不可公開」簽名紀錄、私密筆數與私密實拍圖區，可安心截圖或向朋友展示收藏！</span>
            <button type="button" class="btn btn-sm" id="btc-btn-exit-pm">退出公開模式</button>
          </div>
          <div id="btc-body"></div>
        </div>
        <div id="btc-modal-host"></div>
      `;

      document.getElementById("btc-tab-persons").addEventListener("click", () => switchSubTab("persons"));
      document.getElementById("btc-tab-signatures").addEventListener("click", () => switchSubTab("signatures"));
      document.getElementById("btc-btn-public-mode").addEventListener("click", () => setPublicMode(!colState.publicMode));
      document.getElementById("btc-btn-exit-pm").addEventListener("click", () => setPublicMode(false));
      document.getElementById("btc-btn-refresh").addEventListener("click", () => loadAll());
    }
    updateTopBarUI();
    return root;
  }

  function updateTopBarUI() {
    const btnPer = document.getElementById("btc-tab-persons");
    const btnSig = document.getElementById("btc-tab-signatures");
    if (btnPer) btnPer.classList.toggle("active", colState.subTab === "persons");
    if (btnSig) btnSig.classList.toggle("active", colState.subTab === "signatures");

    const pmBtn = document.getElementById("btc-btn-public-mode");
    const pmIcon = document.getElementById("btc-pm-icon");
    const pmLabel = document.getElementById("btc-pm-label");
    const banner = document.getElementById("btc-public-banner");
    if (pmBtn) pmBtn.classList.toggle("on", colState.publicMode);
    if (pmIcon) pmIcon.textContent = colState.publicMode ? "🛡️" : "🔓";
    if (pmLabel) pmLabel.textContent = colState.publicMode ? "公開展示模式：開啟中" : "公開展示模式：關閉";
    if (banner) banner.style.display = colState.publicMode ? "flex" : "none";
  }

  function switchSubTab(sub) {
    colState.subTab = sub === "signatures" ? "signatures" : "persons";
    updateTopBarUI();
    renderCurrentBody();
  }

  function setPublicMode(on) {
    colState.publicMode = !!on;
    if (colState.publicMode && colState.sigVisibility === "private") {
      colState.sigVisibility = "";
    }
    updateTopBarUI();
    loadAll();
    toast(colState.publicMode ? "🛡️ 已開啟公開展示模式（私密簽名與圖庫已全面隔離）" : "🔓 已關閉公開展示模式");
  }

  async function loadPersons() {
    const qs = new URLSearchParams();
    if (colState.personQuery) qs.set("q", colState.personQuery);
    if (colState.personRole) qs.set("role", colState.personRole);
    if (colState.publicMode) qs.set("public_mode", "1");
    const qstr = qs.toString();
    const data = await reqJson("/api/persons" + (qstr ? "?" + qstr : ""));
    colState.persons = data.persons || [];
    colState.ignoredCount = Number(data.ignored_count || 0);
    colState.favoriteGroups = Array.isArray(data.favorite_groups) ? data.favorite_groups : [];
    if (data.sponsor_badge_style) colState.sponsorBadgeStyle = data.sponsor_badge_style;
  }

  async function loadSignatures() {
    const qs = new URLSearchParams();
    if (colState.publicMode) {
      qs.set("public_mode", "1");
    } else if (colState.sigVisibility) {
      qs.set("visibility", colState.sigVisibility);
    }
    if (colState.sigRole) qs.set("role", colState.sigRole);
    if (colState.sigItemType) qs.set("item_type", colState.sigItemType);
    if (colState.sigQuery) qs.set("q", colState.sigQuery);
    const qstr = qs.toString();
    const data = await reqJson("/api/signatures" + (qstr ? "?" + qstr : ""));
    colState.signatures = data.signatures || [];
    colState.publicCount = data.public_count || 0;
    colState.privateCount = data.private_count || 0;
  }

  function _captureAnchor(rowKey) {
    return typeof window.captureScrollAnchor === "function"
      ? window.captureScrollAnchor(rowKey || "")
      : { scrollY: window.scrollY, rowKey: String(rowKey || "") };
  }

  function _restoreAnchor(anchor) {
    if (!anchor) return;
    if (typeof window.restoreScrollAnchor === "function") {
      window.restoreScrollAnchor(anchor);
    } else {
      requestAnimationFrame(() => window.scrollTo({ top: anchor.scrollY || 0, behavior: "instant" }));
    }
  }

  async function loadAll(anchor) {
    if (!ensureShell()) return;
    try {
      await Promise.all([loadPersons(), loadSignatures()]);
      renderCurrentBody();
      if (anchor) _restoreAnchor(anchor);
    } catch (err) {
      toast("載入創作人與簽名館失敗：" + err.message, true);
    }
  }

  function renderCurrentBody() {
    const body = document.getElementById("btc-body");
    if (!body) return;
    if (colState.subTab === "persons") {
      renderPersonsView(body);
    } else {
      renderSignaturesView(body);
    }
  }

  // ==================== 👤 Sub-Tab 1: 創作人共通樞紐 ====================

  function _getFilteredSortedPersons() {
    let list = colState.persons.slice();
    if (colState.personQuick === "favorite") {
      list = list.filter(p => Boolean(p.is_favorite));
      if (colState.personFavGroup && colState.personFavGroup !== "all") {
        list = list.filter(p => String(p.favorite_group || "") === colState.personFavGroup);
      }
    } else if (colState.personQuick === "supporting") {
      list = list.filter(p => Boolean(p.is_supporting));
    } else if (colState.personQuick === "signed") {
      list = list.filter(p => (p.signature_count || 0) > 0);
    } else if (colState.personQuick === "doujin") {
      list = list.filter(p => (p.doujin_count || 0) > 0 || (p.circle_count || 0) > 0);
    } else if (colState.personQuick === "crossover") {
      list = list.filter(p => (p.commercial_count || 0) > 0 && ((p.doujin_count || 0) > 0 || (p.circle_count || 0) > 0));
    }
    if (colState.personSort === "sig_desc") {
      list.sort((a, b) => (b.signature_count || 0) - (a.signature_count || 0) || (b.total_works || 0) - (a.total_works || 0));
    } else if (colState.personSort === "name_asc") {
      list.sort((a, b) => String(a.display_name || "").localeCompare(String(b.display_name || ""), "zh-Hant-TW"));
    } else if (colState.personSort === "works_desc") {
      list.sort((a, b) => (b.total_works || 0) - (a.total_works || 0) || (b.signature_count || 0) - (a.signature_count || 0));
    } else {
      // 預設：❤️ 最愛與 ✦ 贊助中置頂，再依作品總數排序
      list.sort((a, b) => {
        const wa = (a.is_favorite ? 2 : 0) + (a.is_supporting ? 1 : 0);
        const wb = (b.is_favorite ? 2 : 0) + (b.is_supporting ? 1 : 0);
        return (wb - wa) || ((b.total_works || 0) - (a.total_works || 0)) || ((b.signature_count || 0) - (a.signature_count || 0));
      });
    }
    return list;
  }

  function _renderPlatformBadgesHtml(linksObj, maxCount) {
    const plats = getPlatformList();
    const links = linksObj || {};
    const active = [];
    plats.forEach((pl) => {
      const url = pl.key === "x" ? (links.x || links.twitter || "") : (links[pl.key] || "");
      if (url && String(url).trim()) active.push({ pl, url: String(url).trim() });
    });
    const shown = active.slice(0, maxCount || 4);
    const html = shown.map(({ pl, url }) => {
      const bd = pl.border ? `border:1px solid ${pl.border};` : "";
      return `<a class="btc-plat-pill" href="${esc(url)}" target="_blank" rel="noopener noreferrer" onclick="event.stopPropagation();" style="background:${pl.color};${bd}" title="開啟 ${esc(pl.label)} 頁面 ↗">${PLAT_ICONS[pl.key] || ""}<span>${esc(pl.label)}</span></a>`;
    }).join("");
    const extra = active.length > shown.length
      ? `<span class="btc-plat-more">+${active.length - shown.length}</span>`
      : "";
    return html + extra;
  }

  function _renderSponsorBadgeHtml(p) {
    if (!p.is_supporting) return "";
    const meta = SUP_BADGE_META[colState.sponsorBadgeStyle] || SUP_BADGE_META.royal;
    const pmap = getPlatformMap();
    const links = p.links || {};
    const splats = Array.isArray(p.support_platforms) ? p.support_platforms : [];
    const dotsHtml = splats.map((pk) => {
      const pl = pmap[pk];
      if (!pl) return "";
      const url = pk === "x" ? (links.x || links.twitter || "") : (links[pk] || "");
      const icon = PLAT_ICONS[pk] || "";
      if (url) {
        return `<a class="btc-sup-dot" href="${esc(url)}" target="_blank" rel="noopener noreferrer" onclick="event.stopPropagation();" style="background:${pl.color};" title="前往贊助平台：${esc(pl.label)} ↗">${icon}</a>`;
      }
      return `<span class="btc-sup-dot" onclick="event.stopPropagation();window.showToast && window.showToast('尚未填寫 ${esc(pl.label)} 網址，請點 ✏️ 編輯補上連結');" style="background:${pl.color};" title="贊助平台：${esc(pl.label)}（尚未填網址）">${icon}</span>`;
    }).join("");
    const tipNames = splats.map((k) => (pmap[k] ? pmap[k].label : k)).join(" / ");
    return `<span class="${meta.cls}" onclick="event.stopPropagation();" title="贊助中${tipNames ? "：" + esc(tipNames) : ""}">${meta.icon}<span>贊助中</span>${dotsHtml}</span>`;
  }

  function _isSafeBlurOn() {
    return colState.publicMode || document.body.classList.contains("bt-safe-blur");
  }

  function renderPersonsView(container) {
    const roleOpts = ['<option value="">全部身分（10 大內建＋自訂）</option>']
      .concat(BUILTIN_ROLES.map(r => `<option value="${esc(r)}" ${colState.personRole === r ? "selected" : ""}>${esc(r)}</option>`))
      .join("");

    const filtered = _getFilteredSortedPersons();
    const visible = filtered.slice(0, colState.personShowLimit);
    const hasMore = filtered.length > visible.length;
    const favCnt = colState.persons.filter(p => p.is_favorite).length;
    const supCnt = colState.persons.filter(p => p.is_supporting).length;
    const safeBlur = _isSafeBlurOn();

    const cardsHtml = visible.length
      ? visible.map(p => {
          const splitBtn = (p.alias_names || []).length
            ? `<button type="button" class="btn btn-sm" data-act="split" data-id="${esc(p.person_id)}" title="將誤合併的別名拆分為另一位獨立創作人">✂️ 拆分</button>`
            : "";
          if (colState.personView === "compact") {
            const roles = (p.roles || []).map(r => `<span class="btc-chip btc-chip-role">${esc(r)}</span>`).join("");
            const favChip = p.is_favorite ? `<span class="btc-fav-pill">❤️ ${esc(p.favorite_group || "最愛")}</span>` : "";
            const supChip = _renderSponsorBadgeHtml(p);
            const platHtml = _renderPlatformBadgesHtml(p.links, 4);
            const aliases = (p.alias_names || []).length ? `<div class="btc-meta">🏷️ 別名：${esc((p.alias_names || []).join("、"))}</div>` : "";
            const aff = p.affiliation ? `<div class="btc-meta">🏢 所屬／社團：${esc(p.affiliation)}</div>` : "";
            return `
              <div class="btc-card" data-row-anchor="person:${esc(p.person_id)}" style="${p.is_favorite ? "border-color:rgba(251,191,36,0.75);" : ""}">
                <div class="btc-card-head">
                  <div class="btc-title">👤 ${esc(p.display_name)}</div>
                  <div style="display:flex;gap:4px;align-items:center;">
                    <button type="button" class="btn btn-sm" data-act="toggle_fav" data-id="${esc(p.person_id)}" title="加入／取消最愛">${p.is_favorite ? "❤️" : "🤍"}</button>
                    <span class="btc-chip">總計 ${p.total_works || 0}</span>
                  </div>
                </div>
                <div class="btc-chips">${favChip}${supChip}${platHtml}${roles || '<span class="btc-chip">未指定身分</span>'}</div>
                <div class="btc-stat-bar">
                  <span>📚 商業 ${p.commercial_count || 0} 本</span>
                  <span>｜🎨 同人 ${p.doujin_count || 0} 本</span>
                  <span>｜✍️ 簽名 ${p.signature_count || 0} 件</span>
                </div>
                ${aliases}${aff}
                ${p.note ? `<div class="btc-meta">📝 ${esc(p.note)}</div>` : ""}
                <div class="btc-actions">
                  <button type="button" class="btn btn-sm btn-primary" data-act="wall" data-id="${esc(p.person_id)}">🖼️ 作品牆</button>
                  <button type="button" class="btn btn-sm" data-act="edit" data-id="${esc(p.person_id)}">✏️ 編輯</button>
                  ${splitBtn}
                  <button type="button" class="btn btn-sm btn-warn" data-act="remove_ignore" data-id="${esc(p.person_id)}">🚫 排除</button>
                  <button type="button" class="btn btn-sm btn-danger" data-act="del" data-id="${esc(p.person_id)}">🗑️</button>
                </div>
              </div>
            `;
          }

          // 預設：海報圖卡牆（比照寬版漸層橫幅＋圓角頭像＋平台彩標＋最愛暖金框＋獨立贊助徽章）
          const customAv = creatorMediaUrl(p.avatar_media);
          const customBn = creatorMediaUrl(p.banner_media);
          const repUrl = p.rep_cover_url || "";
          const avUrl = customAv || repUrl;
          const bnUrl = customBn || repUrl;
          const blurImg = safeBlur && !customBn && p.rep_cover_is_doujin;
          const blurAv = safeBlur && !customAv && p.rep_cover_is_doujin;
          const bgStyle = bnUrl ? `background-image:url('${esc(bnUrl)}');` : "";
          const bgCls = `btc-poster-bg${bnUrl ? "" : " is-fallback"}${blurImg ? " btc-safe-blur" : ""}`;
          const initials = String(p.display_name || "？").trim().slice(0, 1);
          const favPill = p.is_favorite ? `<span class="btc-fav-pill">❤️ ${esc(p.favorite_group || "我的最愛")}</span>` : "";
          const supPill = _renderSponsorBadgeHtml(p);
          const platPills = _renderPlatformBadgesHtml(p.links, 3);
          const roleTxt = (p.roles || []).slice(0, 2).join("・");
          const dtTxt = p.latest_date || String(p.updated_at || "").slice(0, 10);
          return `
            <div class="btc-poster-card ${p.is_favorite ? "is-fav" : ""}" data-row-anchor="person:${esc(p.person_id)}" data-card-wall="${esc(p.person_id)}">
              <div class="${bgCls}" ${bgStyle ? `style="${bgStyle}"` : ""}></div>
              <div class="btc-poster-scrim"></div>
              <button type="button" class="btc-heart-btn ${p.is_favorite ? "active" : ""}" data-act="toggle_fav" data-id="${esc(p.person_id)}" title="${p.is_favorite ? "取消我的最愛" : "加入我的最愛"}">${p.is_favorite ? "❤️" : "🤍"}</button>
              <div class="btc-poster-inner">
                <div class="btc-poster-avatar">
                  ${avUrl ? `<img src="${esc(avUrl)}" alt="" loading="lazy" class="${blurAv ? "btc-safe-blur" : ""}" onerror="this.style.display='none'" />` : esc(initials)}
                </div>
                <div class="btc-poster-body">
                  <div class="btc-poster-badges">
                    ${favPill}${supPill}${platPills}
                  </div>
                  <div class="btc-poster-name">${esc(p.display_name)}${roleTxt ? `<span class="btc-poster-role">${esc(roleTxt)}</span>` : ""}</div>
                  <div class="btc-poster-sub">
                    ${dtTxt ? `<span style="opacity:0.82;">${esc(dtTxt)}</span> · ` : ""}📚 商業 ${p.commercial_count || 0} ｜ 🎨 同人 ${p.doujin_count || 0}${p.signature_count ? ` ｜ ✍️ 簽名 ${p.signature_count}` : ""}
                  </div>
                </div>
              </div>
              <div class="btc-poster-foot">
                <span class="btc-poster-foot-meta">
                  ${p.affiliation ? `🏢 ${esc(p.affiliation)}` : ((p.alias_names || []).length ? `🏷️ ${esc((p.alias_names || []).slice(0, 2).join("、"))}` : `總計 ${p.total_works || 0} 件`)}
                </span>
                <div style="display:flex;gap:4px;flex-wrap:wrap;">
                  <button type="button" class="btn btn-sm" data-act="edit" data-id="${esc(p.person_id)}" title="編輯平台連結、最愛分群、贊助平台與頭像橫幅">✏️ 編輯</button>
                  ${splitBtn}
                  <button type="button" class="btn btn-sm btn-warn" data-act="remove_ignore" data-id="${esc(p.person_id)}" title="加入排除名單">🚫</button>
                  <button type="button" class="btn btn-sm btn-danger" data-act="del" data-id="${esc(p.person_id)}" title="刪除主檔">🗑️</button>
                </div>
              </div>
            </div>
          `;
        }).join("")
      : `<div class="btc-empty">尚未建立符合條件的創作人主檔。可點擊上方「📥 同步／匯入全書庫作者與繪師」一鍵依名稱整合匯入！</div>`;

    const favGroupList = [...new Set(colState.persons.filter(p => p.is_favorite && p.favorite_group).map(p => p.favorite_group))];
    const favSubBar = colState.personQuick === "favorite"
      ? `<div class="toolbar-sub" style="border-top:1px dashed var(--border);padding-top:8px;margin-top:6px;">
          <span style="font-size:0.79rem;color:var(--muted);font-weight:700;">❤️ 最愛分群：</span>
          <button type="button" class="quick-jump-pill ${colState.personFavGroup === "all" ? "active" : ""}" data-fgrp="all">全部最愛 (${favCnt})</button>
          ${favGroupList.map(g => {
            const c = colState.persons.filter(p => p.is_favorite && p.favorite_group === g).length;
            return `<button type="button" class="quick-jump-pill ${colState.personFavGroup === g ? "active" : ""}" data-fgrp="${esc(g)}">${esc(g)} (${c})</button>`;
          }).join("")}
          <button type="button" class="btn btn-sm btn-accent" id="btc-per-sync-vip" style="margin-left:auto;" title="一鍵把目前所有最愛創作者加入每日新書 VIP 特別關注名單">⭐ 一鍵同步最愛至 VIP 關注</button>
        </div>`
      : "";

    container.innerHTML = `
      <div class="card">
        <div class="toolbar" style="justify-content:space-between;">
          <div class="toolbar">
            <input type="text" id="btc-per-q" placeholder="搜尋創作人姓名、別名或所屬..." value="${esc(colState.personQuery)}" style="min-width:200px;" />
            <select id="btc-per-role">${roleOpts}</select>
            <select id="btc-per-sort">
              <option value="fav_works_desc" ${colState.personSort === "fav_works_desc" ? "selected" : ""}>排序：❤️ 最愛／贊助置頂</option>
              <option value="works_desc" ${colState.personSort === "works_desc" ? "selected" : ""}>排序：作品總數高 → 低</option>
              <option value="sig_desc" ${colState.personSort === "sig_desc" ? "selected" : ""}>排序：簽名收藏高 → 低</option>
              <option value="name_asc" ${colState.personSort === "name_asc" ? "selected" : ""}>排序：姓名 A → Z</option>
            </select>
            <button type="button" class="btn btn-sm btn-primary" id="btc-per-search">🔍 搜尋</button>
          </div>
          <div class="toolbar">
            <select id="btc-sup-style-sel" title="切換「贊助中」專屬徽章風格（自動同步至手機端）" style="font-size:0.8rem;">
              <option value="royal" ${colState.sponsorBadgeStyle === "royal" ? "selected" : ""}>贊助徽章：✦ 冰藍星鑽</option>
              <option value="violet" ${colState.sponsorBadgeStyle === "violet" ? "selected" : ""}>贊助徽章：👑 皇冠紫粉</option>
              <option value="emerald" ${colState.sponsorBadgeStyle === "emerald" ? "selected" : ""}>贊助徽章：🛡️ 翠綠徽盾</option>
            </select>
            <button type="button" class="btn btn-sm ${colState.personView === "poster" ? "btn-primary" : ""}" id="btc-view-poster" title="橫向海報圖卡牆（預設）">🃏 圖卡</button>
            <button type="button" class="btn btn-sm ${colState.personView === "compact" ? "btn-primary" : ""}" id="btc-view-compact" title="精簡資訊卡片">📋 精簡</button>
            <button type="button" class="btn btn-sm btn-success" id="btc-per-sync-all">📥 同步／匯入全書庫</button>
            <button type="button" class="btn btn-sm btn-accent" id="btc-per-drafts">✨ 初稿</button>
            <button type="button" class="btn btn-sm" id="btc-per-add">➕ 新增</button>
            <button type="button" class="btn btn-sm" id="btc-per-merge">🔗 合併</button>
            <button type="button" class="btn btn-sm" id="btc-per-ignored">🚫 排除 (${colState.ignoredCount})</button>
          </div>
        </div>
        <div class="toolbar-sub">
          <span style="font-size:0.8rem;color:var(--muted);font-weight:700;">快速篩選：</span>
          <button type="button" class="quick-jump-pill ${colState.personQuick === "all" ? "active" : ""}" data-pquick="all">全部 (${colState.persons.length})</button>
          <button type="button" class="quick-jump-pill ${colState.personQuick === "favorite" ? "active" : ""}" data-pquick="favorite">❤️ 我的最愛 (${favCnt})</button>
          <button type="button" class="quick-jump-pill ${colState.personQuick === "supporting" ? "active" : ""}" data-pquick="supporting">✦ 贊助中 (${supCnt})</button>
          <button type="button" class="quick-jump-pill ${colState.personQuick === "signed" ? "active" : ""}" data-pquick="signed">✍️ 有簽名</button>
          <button type="button" class="quick-jump-pill ${colState.personQuick === "doujin" ? "active" : ""}" data-pquick="doujin">🎨 同人</button>
          <button type="button" class="quick-jump-pill ${colState.personQuick === "crossover" ? "active" : ""}" data-pquick="crossover">⭐ 商業＋同人</button>
          <span class="btc-meta" style="margin-left:auto;">
            顯示 <strong>${visible.length}</strong> / 符合 <strong>${filtered.length}</strong> 位（點擊徽章直開平台・點擊圖卡進作品牆）
          </span>
        </div>
        ${favSubBar}
      </div>
      <div class="btc-grid" id="btc-persons-grid">${cardsHtml}</div>
      ${hasMore ? `<div style="text-align:center;margin-top:12px;"><button type="button" class="btn btn-sm" id="btc-per-more">➕ 載入更多創作人（尚餘 ${filtered.length - visible.length} 位・往下滾自動展開）</button></div>` : ""}
    `;

    document.getElementById("btc-per-search").addEventListener("click", async () => {
      colState.personQuery = document.getElementById("btc-per-q").value.trim();
      colState.personRole = document.getElementById("btc-per-role").value;
      colState.personShowLimit = 120;
      await loadPersons();
      renderCurrentBody();
    });
    document.getElementById("btc-per-q").addEventListener("keydown", (e) => {
      if (e.key === "Enter") document.getElementById("btc-per-search").click();
    });
    document.getElementById("btc-per-role").addEventListener("change", () => {
      document.getElementById("btc-per-search").click();
    });
    document.getElementById("btc-per-sort").addEventListener("change", (e) => {
      colState.personSort = e.target.value;
      renderCurrentBody();
    });
    document.getElementById("btc-view-poster").addEventListener("click", () => {
      colState.personView = "poster";
      renderCurrentBody();
    });
    document.getElementById("btc-view-compact").addEventListener("click", () => {
      colState.personView = "compact";
      renderCurrentBody();
    });
    document.getElementById("btc-sup-style-sel").addEventListener("change", async (e) => {
      const style = e.target.value || "royal";
      colState.sponsorBadgeStyle = style;
      renderCurrentBody();
      try {
        await reqJson("/api/persons/sponsor_badge_style", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ style }),
        });
        toast("✅ 已切換贊助中徽章風格（已排程同步至雲端與手機端）");
      } catch (err) {
        toast("儲存徽章風格失敗：" + err.message, true);
      }
    });
    container.querySelectorAll("button[data-pquick]").forEach(b => {
      b.addEventListener("click", () => {
        colState.personQuick = b.dataset.pquick;
        colState.personFavGroup = "all";
        colState.personShowLimit = 120;
        renderCurrentBody();
      });
    });
    container.querySelectorAll("button[data-fgrp]").forEach(b => {
      b.addEventListener("click", () => {
        colState.personFavGroup = b.dataset.fgrp;
        colState.personShowLimit = 120;
        renderCurrentBody();
      });
    });
    const syncVipBtn = document.getElementById("btc-per-sync-vip");
    if (syncVipBtn) {
      syncVipBtn.addEventListener("click", async () => {
        syncVipBtn.disabled = true;
        try {
          const res = await reqJson("/api/persons/sync_favorites_vip", { method: "POST" });
          toast(`⭐ 已將 ${res.favorite_count} 位最愛創作者同步至每日新書 VIP 關注（新增作者 +${res.added_authors}、繪師 +${res.added_illustrators}）！`);
        } catch (err) {
          toast("同步 VIP 關注失敗：" + err.message, true);
        } finally {
          syncVipBtn.disabled = false;
        }
      });
    }
    const moreBtn = document.getElementById("btc-per-more");
    if (moreBtn) {
      const loadMorePersons = () => {
        colState.personShowLimit += 120;
        renderCurrentBody();
      };
      moreBtn.addEventListener("click", loadMorePersons);
      if (typeof window.setupAutoLoadObserver === "function") {
        window.setupAutoLoadObserver("collection_persons", moreBtn, loadMorePersons);
      }
    } else if (typeof window.setupAutoLoadObserver === "function") {
      window.setupAutoLoadObserver("collection_persons", null, () => {});
    }

    document.getElementById("btc-per-sync-all").addEventListener("click", async () => {
      const btn = document.getElementById("btc-per-sync-all");
      btn.disabled = true;
      try {
        const res = await reqJson("/api/persons/sync_from_library", { method: "POST" });
        toast(`✅ 匯入整合完成：新增 ${res.created} 位、補齊 ${res.updated} 位（略過排除 ${res.skipped_ignored} 項，共 ${res.total_persons} 位）`);
        await loadAll();
      } catch (err) {
        toast("同步匯入失敗：" + err.message, true);
      } finally {
        btn.disabled = false;
      }
    });
    document.getElementById("btc-per-add").addEventListener("click", () => openPersonModal(null));
    document.getElementById("btc-per-drafts").addEventListener("click", () => openDraftsModal());
    document.getElementById("btc-per-merge").addEventListener("click", () => openMergeModal());
    document.getElementById("btc-per-ignored").addEventListener("click", () => openIgnoredModal());

    const grid = document.getElementById("btc-persons-grid");
    grid.addEventListener("click", async (e) => {
      if (e.target.closest("a[href]")) return;
      const btn = e.target.closest("button[data-act]");
      if (!btn) {
        if (e.target.closest(".btc-poster-foot")) return;
        const card = e.target.closest("[data-card-wall]");
        if (card) await openPersonWall(card.dataset.cardWall);
        return;
      }
      e.stopPropagation();
      const act = btn.dataset.act;
      const pid = btn.dataset.id;
      const person = colState.persons.find(x => x.person_id === pid);
      if (act === "toggle_fav" && person) {
        const anchor = _captureAnchor("person:" + pid);
        const nextFav = !person.is_favorite;
        const nextGrp = nextFav ? (person.favorite_group || getDefaultFavGroups()[0] || "🌟 本命必收") : "";
        try {
          const res = await reqJson(`/api/persons/${encodeURIComponent(pid)}/flags`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ is_favorite: nextFav, favorite_group: nextGrp }),
          });
          Object.assign(person, res.person || { is_favorite: nextFav, favorite_group: nextGrp });
          if (Array.isArray(res.favorite_groups)) colState.favoriteGroups = res.favorite_groups;
          toast(nextFav ? `❤️ 已將「${person.display_name}」加入最愛（${nextGrp}）` : `已取消「${person.display_name}」最愛標記`);
          renderCurrentBody();
          _restoreAnchor(anchor);
        } catch (err) {
          toast("更新最愛狀態失敗：" + err.message, true);
        }
        return;
      }
      if (act === "wall") {
        await openPersonWall(pid);
      } else if (act === "edit" && person) {
        openPersonModal(person, _captureAnchor("person:" + pid));
      } else if (act === "split" && person) {
        openSplitModal(person, _captureAnchor("person:" + pid));
      } else if (act === "remove_ignore" && person) {
        if (!confirm(`確定將「${person.display_name}」移出創作人樞紐並加入「排除名單」？\n（日後同步試算表不會再自動匯入此名稱；隨時可於「🚫 排除名單」還原）`)) return;
        const anchor = _captureAnchor("");
        try {
          await reqJson(`/api/persons/${encodeURIComponent(pid)}?ignore=1`, { method: "DELETE" });
          toast(`🚫 已移出並加入排除名單：${person.display_name}`);
          if (typeof window.refreshRulesManifest === "function") await window.refreshRulesManifest();
          await loadAll(anchor);
        } catch (err) {
          toast("排除失敗：" + err.message, true);
        }
      } else if (act === "del" && person) {
        if (!confirm(`確定刪除創作人「${person.display_name}」主檔？（不會刪除書籍或簽名；若不要下次同步再自動匯入，請改點「🚫 排除」）`)) return;
        const anchor = _captureAnchor("");
        try {
          await reqJson(`/api/persons/${encodeURIComponent(pid)}`, { method: "DELETE" });
          toast(`已刪除創作人：${person.display_name}`);
          await loadAll(anchor);
        } catch (err) {
          toast("刪除失敗：" + err.message, true);
        }
      }
    });
  }

  function renderPersonWallModal(data) {
    const p = data.person || {};
    const isVirtual = Boolean(data.is_virtual || !p.person_id);
    const roles = (p.roles || []).map(r => `<span class="btc-chip btc-chip-role">${esc(r)}</span>`).join("");
    const linksObj = p.links || {};
    const linkBtns = [];
    if (p.is_favorite) linkBtns.push(`<span class="btc-fav-pill">❤️ ${esc(p.favorite_group || "我的最愛")}</span>`);
    if (p.is_supporting) linkBtns.push(_renderSponsorBadgeHtml(p));
    getPlatformList().forEach((pl) => {
      const u = pl.key === "x" ? (linksObj.x || linksObj.twitter || "") : (linksObj[pl.key] || "");
      if (u) {
        const bd = pl.border ? `border:1px solid ${pl.border};` : "";
        linkBtns.push(`<a class="btc-plat-pill" href="${esc(u)}" target="_blank" rel="noopener noreferrer" style="background:${pl.color};${bd}">${PLAT_ICONS[pl.key] || ""}<span>${esc(pl.label)} ↗</span></a>`);
      }
    });
    (p.external_ids || []).forEach(ex => {
      const pl = ex.platform === "melonbooks" ? "🍈 哈密瓜繪師頁" : (ex.platform === "toranoana" ? "🐯 虎之穴繪師頁" : esc(ex.platform));
      if (ex.profile_url) linkBtns.push(`<a class="btc-chip" href="${esc(ex.profile_url)}" target="_blank" rel="noopener">${pl} ↗</a>`);
      else linkBtns.push(`<span class="btc-chip">${pl}:${esc(ex.external_id)}</span>`);
    });

    const comHtml = (data.commercial_books || []).length
      ? (data.commercial_books || []).map(b => `
          <div style="padding:6px 0;border-bottom:1px solid var(--border);display:flex;justify-content:space-between;gap:8px;flex-wrap:wrap;">
            <div><strong>${esc(b.title)}</strong> <span class="btc-chip">${esc(b.sheet_label)}</span> <span class="btc-chip">${esc(b.matched_as)}</span>${b.signed_book ? ' <span class="btc-chip btc-chip-pub">✍️ 簽名書</span>' : ""}</div>
            <div class="btc-meta">${esc(b.publisher || "")} ${b.media_type ? "・" + esc(b.media_type) : ""}</div>
          </div>`).join("")
      : '<div class="btc-meta">尚無關聯商業書籍。</div>';

    const cirChips = (data.doujin_circles || []).map(c => `<span class="btc-chip">🎨 ${esc(c.circle_name)}</span>`).join("");
    const djHtml = (data.doujin_books || []).length
      ? (data.doujin_books || []).map(b => `
          <div style="padding:6px 0;border-bottom:1px solid var(--border);display:flex;justify-content:space-between;gap:8px;flex-wrap:wrap;">
            <div><strong>${esc(b.title)}</strong> <span class="btc-chip">${esc(b.circle || "")}</span>${b.signed_book ? ' <span class="btc-chip btc-chip-pub">✍️ 簽名書</span>' : ""}</div>
            <div class="btc-meta">${esc(b.sheet_label)}</div>
          </div>`).join("")
      : '<div class="btc-meta">尚無關聯同人作品。</div>';

    const sigHtml = (data.signatures || []).length
      ? (data.signatures || []).map(s => {
          const visChip = s.visibility === "private"
            ? '<span class="btc-chip btc-chip-priv">🔒 不可公開</span>'
            : '<span class="btc-chip btc-chip-pub">🌐 可公開</span>';
          const imgs = (s.media_keys || []).map(mk =>
            `<img class="btc-thumb" src="${mediaUrl(s.visibility, mk)}" alt="簽名實拍圖" onclick="window.open(this.src,'_blank')" />`
          ).join("");
          const coverFallbackHtml = (!imgs && s.linked_book_cover_url)
            ? `<div class="btc-thumb-row" style="align-items:center;gap:10px;">
                 <img class="btc-thumb" src="${esc(s.linked_book_cover_url)}" alt="原書封面預覽" referrerpolicy="no-referrer" onclick="window.open(this.src,'_blank')" />
                 <span class="btc-chip">📘 原書封面預覽（待補實拍）</span>
               </div>`
            : "";
          return `
            <div style="padding:8px 0;border-bottom:1px solid var(--border);">
              <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                <strong>✍️ ${esc(s.item_title)}</strong>
                ${visChip}
                <span class="btc-chip">${esc(s.item_type)}</span>
                <span class="btc-chip">${esc(s.sign_style)}</span>
              </div>
              <div class="btc-meta" style="margin-top:4px;">
                ${s.event_name ? "活動：" + esc(s.event_name) + " ・ " : ""}${s.acquired_at || ""}${s.location ? " ・ 保存：" + esc(s.location) : ""}
              </div>
              ${imgs ? `<div class="btc-thumb-row">${imgs}</div>` : coverFallbackHtml}
            </div>`;
        }).join("")
      : '<div class="btc-meta">尚無關聯簽名收藏（或已於公開展示模式中隱藏）。</div>';

    const quickSaveBtn = isVirtual
      ? `<button type="button" class="btn btn-sm btn-success" id="btc-wall-quick-create">➕ 立即建檔收錄至樞紐</button>`
      : `<button type="button" class="btn btn-sm" id="btc-wall-edit-person">✏️ 編輯主檔</button>`;

    showModal(`
      <div class="btc-modal btc-modal-wide">
        <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:10px;margin-bottom:10px;flex-wrap:wrap;">
          <div>
            <h3 style="margin:0;">🖼️ 創作人一站式作品展示牆：${esc(p.display_name)}</h3>
            <div class="btc-chips" style="margin-top:6px;">
              ${roles || (isVirtual ? '<span class="btc-chip">尚未建立正式主檔（即時跨書庫彙整）</span>' : "")}
              ${linkBtns.join("")}
            </div>
          </div>
          <div style="display:flex;gap:6px;flex-wrap:wrap;">
            ${quickSaveBtn}
            <button type="button" class="btn btn-sm" id="btc-m-close">關閉</button>
          </div>
        </div>
        ${(p.alias_names || []).length ? `<div class="btc-meta">🏷️ 涵蓋別名：${esc((p.alias_names || []).join("、"))}</div>` : ""}
        ${colState.publicMode ? '<div class="btc-public-banner" style="margin-top:8px;">🛡️ 目前為公開展示模式，僅顯示可公開簽名與公開實拍圖。</div>' : ""}
        <div class="btc-wall-sec">
          <h4>📚 ① 商業著作／插畫（${data.commercial_count || 0} 本）</h4>
          ${comHtml}
        </div>
        <div class="btc-wall-sec">
          <h4>🎨 ② 同人社團與作品（${(data.doujin_circles || []).length} 社團・${data.doujin_count || 0} 本）</h4>
          ${cirChips ? `<div class="btc-chips" style="margin-bottom:6px;">${cirChips}</div>` : ""}
          ${djHtml}
        </div>
        <div class="btc-wall-sec">
          <h4>✍️ ③ 簽名收藏（${data.signature_count || 0} 件）</h4>
          ${sigHtml}
        </div>
      </div>
    `);

    const qcBtn = document.getElementById("btc-wall-quick-create");
    if (qcBtn) {
      qcBtn.addEventListener("click", async () => {
        try {
          const inferredRoles = [];
          if ((data.doujin_count || 0) > 0 || (data.doujin_circles || []).length > 0) inferredRoles.push("繪師");
          if ((data.commercial_count || 0) > 0) inferredRoles.push("作者");
          const saved = await reqJson("/api/persons", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              display_name: p.display_name,
              roles: inferredRoles.length ? inferredRoles : ["作者"],
              affiliation: (data.doujin_circles || []).map(c => c.circle_name).slice(0, 3).join(" / "),
            }),
          });
          toast(`✅ 已收錄創作人：${p.display_name}`);
          await loadAll();
          if (saved.person && saved.person.person_id) {
            await openPersonWall(saved.person.person_id);
          }
        } catch (err) {
          toast("建檔失敗：" + err.message, true);
        }
      });
    }
    const edBtn = document.getElementById("btc-wall-edit-person");
    if (edBtn) {
      edBtn.addEventListener("click", () => openPersonModal(p, _captureAnchor(p.person_id ? ("person:" + p.person_id) : "")));
    }
  }

  async function openPersonWall(personId) {
    try {
      const data = await reqJson(`/api/persons/${encodeURIComponent(personId)}` + pmParam(false));
      renderPersonWallModal(data);
    } catch (err) {
      toast("開啟創作人展示牆失敗：" + err.message, true);
    }
  }

  async function openCreatorWallByName(rawName) {
    const name = String(rawName || "").trim();
    if (!name) return;
    // 自動切換到「👤 創作人與簽名館」主分頁
    const navBtn = document.querySelector('.tab-btn[data-tab="collection"]');
    if (navBtn && !navBtn.classList.contains("active")) {
      navBtn.click();
    }
    ensureShell();
    colState.subTab = "persons";
    updateTopBarUI();
    try {
      const qs = new URLSearchParams({ name });
      if (colState.publicMode) qs.set("public_mode", "1");
      const data = await reqJson("/api/persons/by_name?" + qs.toString());
      renderPersonWallModal(data);
    } catch (err) {
      toast("開啟創作人展示牆失敗：" + err.message, true);
    }
  }

  function openPersonModal(person, savedAnchor) {
    const isEdit = !!(person && person.person_id);
    const anchor = savedAnchor || _captureAnchor(isEdit ? ("person:" + person.person_id) : "");
    const existingRoles = new Set(person ? (person.roles || []) : []);
    const customRoles = Array.from(existingRoles).filter(r => !BUILTIN_ROLES.includes(r));
    const links = (person && person.links) || {};
    const plats = getPlatformList();
    const primaryPlats = plats.filter(pl => pl.primary);
    const morePlats = plats.filter(pl => !pl.primary);
    const supEligible = plats.filter(pl => pl.support_eligible);
    const curSupPlats = new Set((person && person.support_platforms) || []);
    const favGroupOpts = [...new Set([...getDefaultFavGroups(), ...(colState.favoriteGroups || [])])];

    const roleChecks = BUILTIN_ROLES.map(r => `
      <label style="display:inline-flex;align-items:center;gap:5px;padding:4px 9px;border-radius:8px;border:1px solid var(--border-strong);background:var(--surface-inset);cursor:pointer;font-size:0.82rem;">
        <input type="checkbox" class="btc-role-chk" value="${esc(r)}" ${existingRoles.has(r) ? "checked" : ""} />
        ${esc(r)}
      </label>
    `).join("");

    const supChecks = supEligible.map(pl => `
      <label style="display:inline-flex;align-items:center;gap:5px;padding:4px 8px;border-radius:8px;border:1px solid var(--border-strong);background:var(--surface-inset);cursor:pointer;font-size:0.78rem;">
        <input type="checkbox" class="btc-sup-plat-chk" value="${esc(pl.key)}" ${curSupPlats.has(pl.key) ? "checked" : ""} />
        <span style="display:inline-flex;align-items:center;gap:3px;padding:1px 6px;border-radius:5px;background:${pl.color};color:#fff;font-weight:700;">${PLAT_ICONS[pl.key] || ""}${esc(pl.label)}</span>
      </label>
    `).join("");

    const renderLinkInputs = (arr) => arr.map(pl => {
      const val = pl.key === "x" ? (links.x || links.twitter || "") : (links[pl.key] || "");
      return `<div class="btc-field"><label>${esc(pl.label)} 連結</label><input type="text" class="btc-pf-link" data-plat="${esc(pl.key)}" value="${esc(val)}" placeholder="https://..." /></div>`;
    }).join("");

    const hasMoreLinkVal = morePlats.some(pl => Boolean(links[pl.key]));

    showModal(`
      <div class="btc-modal" style="max-width:740px;">
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:12px;">
          <h3 style="margin:0;">${isEdit ? "✏️ 編輯創作人主檔（海報圖卡・最愛分群・贊助與 12 平台）" : "➕ 新增創作人主檔"}</h3>
          <button type="button" class="btn btn-sm" id="btc-m-close">關閉</button>
        </div>
        <div class="btc-form-grid">
          <div class="btc-field">
            <label>主要顯示名稱 *</label>
            <input type="text" id="btc-pf-name" value="${esc(person ? person.display_name : "")}" placeholder="例：某知名繪師 / 聲優名" />
          </div>
          <div class="btc-field">
            <label>所屬社團／事務所／團體</label>
            <input type="text" id="btc-pf-aff" value="${esc(person ? person.affiliation : "")}" placeholder="例：社團名或經紀事務所" />
          </div>
        </div>

        <!-- ❤️ 我的最愛分群 ＋ 獨立 ✦ 贊助中多平台標記 -->
        <div style="margin-top:10px;padding:10px 12px;border-radius:10px;border:1px solid var(--border-strong);background:var(--surface-inset);display:flex;flex-direction:column;gap:8px;">
          <div style="display:flex;flex-wrap:wrap;align-items:center;gap:12px;">
            <label style="display:inline-flex;align-items:center;gap:6px;font-weight:700;cursor:pointer;">
              <input type="checkbox" id="btc-pf-fav" ${person && person.is_favorite ? "checked" : ""} />
              ❤️ 加入「我的最愛」（海報圖卡亮暖金框＋置頂）
            </label>
            <input type="text" id="btc-pf-fav-grp" list="btc-fav-grp-list" value="${esc(person ? (person.favorite_group || "") : "")}" placeholder="最愛分群（例：🌟 本命必收）" style="min-width:190px;flex:1;" />
            <datalist id="btc-fav-grp-list">${favGroupOpts.map(g => `<option value="${esc(g)}"></option>`).join("")}</datalist>
          </div>
          <div style="border-top:1px dashed var(--border);padding-top:8px;">
            <label style="display:inline-flex;align-items:center;gap:6px;font-weight:700;cursor:pointer;margin-bottom:6px;">
              <input type="checkbox" id="btc-pf-sup" ${person && person.is_supporting ? "checked" : ""} />
              ✦ 標記為「贊助中」（可複選多個贊助平台，圖卡自動以小圖標顯示並可點擊直達）
            </label>
            <div style="display:flex;flex-wrap:wrap;gap:6px;">${supChecks}</div>
          </div>
        </div>

        <!-- 🖼️ 自訂頭像與背景橫幅（存於統一素材區 data/media/creators/；留空自動抓代表作書封） -->
        <div style="margin-top:10px;padding:10px 12px;border-radius:10px;border:1px solid var(--border);background:var(--surface-inset);">
          <div style="font-size:0.82rem;font-weight:700;margin-bottom:6px;">🖼️ 海報圖卡自訂圖片（留空則自動取該老師代表作書封；上傳檔案統一存於 <code>data/media/creators/</code>）</div>
          <div class="btc-form-grid">
            <div class="btc-field">
              <label>頭像圖（Avatar 網址或已上傳鍵）</label>
              <div style="display:flex;gap:6px;">
                <input type="text" id="btc-pf-avatar" value="${esc(person ? (person.avatar_media || "") : "")}" placeholder="留空＝自動代表書封" style="flex:1;" />
                ${isEdit ? `<label class="btn btn-sm" style="cursor:pointer;white-space:nowrap;">📤 上傳<input type="file" id="btc-up-avatar" accept="image/*" style="display:none;" /></label>` : ""}
              </div>
            </div>
            <div class="btc-field">
              <label>背景橫幅（Banner 網址或已上傳鍵）</label>
              <div style="display:flex;gap:6px;">
                <input type="text" id="btc-pf-banner" value="${esc(person ? (person.banner_media || "") : "")}" placeholder="留空＝自動代表書封" style="flex:1;" />
                ${isEdit ? `<label class="btn btn-sm" style="cursor:pointer;white-space:nowrap;">📤 上傳<input type="file" id="btc-up-banner" accept="image/*" style="display:none;" /></label>` : ""}
              </div>
            </div>
          </div>
        </div>

        <div class="btc-field" style="margin-top:10px;">
          <label>多重身分（可複選 10 大內建身分）</label>
          <div style="display:flex;flex-wrap:wrap;gap:6px;">${roleChecks}</div>
        </div>
        <div class="btc-form-grid" style="margin-top:10px;">
          <div class="btc-field">
            <label>自訂身分（以逗號分隔，選填）</label>
            <input type="text" id="btc-pf-custom-roles" value="${esc(customRoles.join(", "))}" placeholder="例：原畫師, 演出" />
          </div>
          <div class="btc-field">
            <label>筆名／別名／同人名（逗號分隔）</label>
            <input type="text" id="btc-pf-aliases" value="${esc(person ? (person.alias_names || []).join(", ") : "")}" placeholder="例：舊筆名, 外文拼寫" />
          </div>
        </div>

        <!-- 🏷️ 12 大創作者平台連結（統一存於既有 links_json） -->
        <div style="margin-top:10px;">
          <div style="font-size:0.82rem;font-weight:700;margin-bottom:6px;">🏷️ 常用平台連結（填寫後海報圖卡自動顯示對應品牌色徽章，點擊開新分頁）</div>
          <div class="btc-form-grid">${renderLinkInputs(primaryPlats)}</div>
          <details ${hasMoreLinkVal ? "open" : ""} style="margin-top:8px;">
            <summary style="cursor:pointer;font-size:0.8rem;font-weight:700;color:var(--link);">➕ 展開更多平台（DLsite・BOOTH・Skeb・Discord・YouTube・官網）</summary>
            <div class="btc-form-grid" style="margin-top:8px;">${renderLinkInputs(morePlats)}</div>
          </details>
        </div>

        <div class="btc-field" style="margin-top:10px;">
          <label>備註</label>
          <textarea id="btc-pf-note" rows="2">${esc(person ? person.note : "")}</textarea>
        </div>
        <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:14px;">
          <button type="button" class="btn" id="btc-m-cancel">取消</button>
          <button type="button" class="btn btn-primary" id="btc-pf-save">💾 儲存創作人</button>
        </div>
      </div>
    `);

    if (isEdit) {
      const bindUpload = (inputId, slot, targetFieldId) => {
        const inp = document.getElementById(inputId);
        if (!inp) return;
        inp.addEventListener("change", async () => {
          const f = inp.files && inp.files[0];
          if (!f) return;
          const fd = new FormData();
          fd.append("file", f);
          fd.append("slot", slot);
          try {
            const res = await fetch(`/api/persons/${encodeURIComponent(person.person_id)}/media`, { method: "POST", body: fd });
            const d = await res.json();
            if (!res.ok || d.ok === false) throw new Error(d.error || "上傳失敗");
            document.getElementById(targetFieldId).value = d.media_key || "";
            toast(`✅ 已上傳${slot === "avatar" ? "頭像" : "背景橫幅"}至統一素材庫！`);
          } catch (err) {
            toast("上傳圖片失敗：" + err.message, true);
          }
        });
      };
      bindUpload("btc-up-avatar", "avatar", "btc-pf-avatar");
      bindUpload("btc-up-banner", "banner", "btc-pf-banner");
    }

    const supToggle = document.getElementById("btc-pf-sup");
    if (supToggle) {
      document.querySelectorAll(".btc-sup-plat-chk").forEach(chk => {
        chk.addEventListener("change", () => {
          if (chk.checked) supToggle.checked = true;
        });
      });
      supToggle.addEventListener("change", () => {
        if (!supToggle.checked) {
          document.querySelectorAll(".btc-sup-plat-chk").forEach(chk => { chk.checked = false; });
        }
      });
    }

    document.getElementById("btc-m-cancel").addEventListener("click", closeModal);
    document.getElementById("btc-pf-save").addEventListener("click", async () => {
      const display_name = document.getElementById("btc-pf-name").value.trim();
      if (!display_name) { toast("請輸入主要顯示名稱", true); return; }
      const roles = Array.from(document.querySelectorAll(".btc-role-chk:checked")).map(el => el.value);
      const customRaw = document.getElementById("btc-pf-custom-roles").value;
      customRaw.split(/[,，、\n]/).map(s => s.trim()).filter(Boolean).forEach(r => { if (!roles.includes(r)) roles.push(r); });
      const aliases = document.getElementById("btc-pf-aliases").value
        .split(/[,，、\n]/).map(s => s.trim()).filter(Boolean);
      const nextLinks = {};
      document.querySelectorAll(".btc-pf-link").forEach(inp => {
        const k = inp.dataset.plat;
        const v = inp.value.trim();
        if (k && v) nextLinks[k] = v;
      });
      const is_favorite = Boolean(document.getElementById("btc-pf-fav")?.checked);
      const favorite_group = is_favorite ? (document.getElementById("btc-pf-fav-grp")?.value || "").trim() : "";
      const supPlatsChecked = Array.from(document.querySelectorAll(".btc-sup-plat-chk:checked")).map(el => el.value);
      const is_supporting = Boolean(document.getElementById("btc-pf-sup")?.checked);
      const payload = {
        person_id: isEdit ? person.person_id : "",
        display_name,
        roles,
        aliases,
        affiliation: document.getElementById("btc-pf-aff").value.trim(),
        links: nextLinks,
        is_favorite,
        favorite_group,
        is_supporting,
        support_platforms: is_supporting ? supPlatsChecked : [],
        avatar_media: (document.getElementById("btc-pf-avatar")?.value || "").trim(),
        banner_media: (document.getElementById("btc-pf-banner")?.value || "").trim(),
        note: document.getElementById("btc-pf-note").value.trim(),
      };
      try {
        await reqJson("/api/persons", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        });
        closeModal();
        toast(`✅ 已儲存創作人：${display_name}`);
        await loadAll(anchor);
      } catch (err) {
        toast("儲存失敗：" + err.message, true);
      }
    });
  }

  async function openDraftsModal() {
    try {
      const data = await reqJson("/api/persons/suggest_drafts");
      colState.drafts = data.drafts || [];
      const rows = colState.drafts.length
        ? colState.drafts.map((d, idx) => `
            <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;padding:8px 10px;border-bottom:1px solid var(--border);flex-wrap:wrap;">
              <div>
                <strong>${esc(d.display_name)}</strong>
                ${(d.roles || []).map(r => `<span class="btc-chip btc-chip-role">${esc(r)}</span>`).join(" ")}
                <div class="btc-meta">書庫作品 ${d.book_count || 0} 本（商業 ${d.commercial_count || 0} / 同人 ${d.doujin_count || 0}）${d.affiliation ? " ・ 社團：" + esc(d.affiliation) : ""}</div>
              </div>
              <div style="display:flex;gap:6px;">
                <button type="button" class="btn btn-sm btn-success" data-draft-idx="${idx}" data-dact="add">✅ 收錄</button>
                <button type="button" class="btn btn-sm btn-warn" data-draft-idx="${idx}" data-dact="ignore" title="加入排除名單，日後不再建議與自動匯入">🚫 排除</button>
              </div>
            </div>
          `).join("")
        : '<div class="btc-empty">書庫與社團中的創作者皆已收錄（或已列入排除名單），目前沒有未建檔初稿！</div>';

      showModal(`
        <div class="btc-modal btc-modal-wide">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:8px;flex-wrap:wrap;">
            <h3 style="margin:0;">✨ 未建檔創作人清單（共 ${colState.drafts.length} 位）</h3>
            <div style="display:flex;gap:6px;">
              ${colState.drafts.length ? '<button type="button" class="btn btn-sm btn-success" id="btc-drafts-import-all">📥 一鍵全部匯入</button>' : ""}
              <button type="button" class="btn btn-sm" id="btc-m-close">關閉</button>
            </div>
          </div>
          <div class="btc-meta" style="margin-bottom:10px;">
            已依正規化名稱整合全書庫（不限 100 筆）；可一鍵全部匯入，或先將非創作者／雜訊名稱按「🚫 排除」後再匯入。
          </div>
          <div id="btc-drafts-list" style="max-height:55vh;overflow-y:auto;border:1px solid var(--border);border-radius:10px;">${rows}</div>
        </div>
      `);

      const impAllBtn = document.getElementById("btc-drafts-import-all");
      if (impAllBtn) {
        impAllBtn.addEventListener("click", async () => {
          impAllBtn.disabled = true;
          try {
            const res = await reqJson("/api/persons/sync_from_library", { method: "POST" });
            closeModal();
            toast(`✅ 已一鍵匯入 ${res.created} 位創作人（補齊 ${res.updated} 位）`);
            await loadAll();
          } catch (err) {
            impAllBtn.disabled = false;
            toast("批次匯入失敗：" + err.message, true);
          }
        });
      }

      const listEl = document.getElementById("btc-drafts-list");
      listEl.addEventListener("click", async (e) => {
        const btn = e.target.closest("button[data-draft-idx]");
        if (!btn) return;
        const d = colState.drafts[Number(btn.dataset.draftIdx)];
        const dact = btn.dataset.dact;
        if (!d) return;
        btn.disabled = true;
        try {
          if (dact === "ignore") {
            await reqJson("/api/persons/ignored", {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ name: d.display_name, reason: "初稿清單手動排除" }),
            });
            if (typeof window.refreshRulesManifest === "function") window.refreshRulesManifest();
            btn.textContent = "已排除";
            toast(`🚫 已排除：${d.display_name}`);
          } else {
            await reqJson("/api/persons", {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({
                display_name: d.display_name,
                roles: d.roles || [],
                affiliation: d.affiliation || "",
                links: d.links || {},
              }),
            });
            btn.textContent = "已收錄";
            toast(`✅ 已收錄創作人：${d.display_name}`);
          }
          await loadPersons();
          if (colState.subTab === "persons") renderCurrentBody();
        } catch (err) {
          btn.disabled = false;
          toast("操作失敗：" + err.message, true);
        }
      });
    } catch (err) {
      toast("掃描建議初稿失敗：" + err.message, true);
    }
  }

  async function openIgnoredModal() {
    try {
      const data = await reqJson("/api/persons/ignored");
      const items = data.ignored || [];
      const rowsHtml = items.length
        ? items.map(it => `
            <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;padding:8px 10px;border-bottom:1px solid var(--border);flex-wrap:wrap;">
              <div>
                <strong>${esc(it.name)}</strong>
                <div class="btc-meta">${esc(it.reason || "手動排除")} ・ ${esc(it.decided_at || "")}</div>
              </div>
              <button type="button" class="btn btn-sm btn-primary" data-unignore="${esc(it.name_key)}">↩️ 還原允許匯入</button>
            </div>
          `).join("")
        : '<div class="btc-empty">目前排除名單為空。當您對非創作者或不想追蹤的項目點擊「🚫 排除」時，該名稱會顯示於此。</div>';

      showModal(`
        <div class="btc-modal">
          <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;">
            <h3 style="margin:0;">🚫 自動匯入排除名單（${items.length} 項）</h3>
            <button type="button" class="btn btn-sm" id="btc-m-close">關閉</button>
          </div>
          <div class="btc-meta" style="margin-bottom:10px;">
            名單內的名稱在「同步試算表自動匯入」與「手動全庫匯入」時都會自動跳過；點右側「↩️ 還原」即可恢復匯入。
          </div>
          <div id="btc-ignored-list" style="max-height:52vh;overflow-y:auto;border:1px solid var(--border);border-radius:10px;">${rowsHtml}</div>
        </div>
      `);

      document.getElementById("btc-ignored-list").addEventListener("click", async (e) => {
        const btn = e.target.closest("button[data-unignore]");
        if (!btn) return;
        const nk = btn.dataset.unignore;
        btn.disabled = true;
        try {
          await reqJson(`/api/persons/ignored/${encodeURIComponent(nk)}`, { method: "DELETE" });
          toast("↩️ 已自排除名單移除");
          if (typeof window.refreshRulesManifest === "function") await window.refreshRulesManifest();
          await loadPersons();
          renderCurrentBody();
          openIgnoredModal();
        } catch (err) {
          btn.disabled = false;
          toast("還原失敗：" + err.message, true);
        }
      });
    } catch (err) {
      toast("讀取排除名單失敗：" + err.message, true);
    }
  }

  function openMergeModal() {
    if (colState.persons.length < 2) {
      toast("至少需要 2 位創作人才能執行合併", true);
      return;
    }
    const opts = colState.persons.map(p => `<option value="${esc(p.person_id)}">${esc(p.display_name)} (${esc((p.roles || []).join("/") || "未分類")})</option>`).join("");
    showModal(`
      <div class="btc-modal">
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:12px;">
          <h3 style="margin:0;">🔗 合併兩位創作人（同一人不同筆名）</h3>
          <button type="button" class="btn btn-sm" id="btc-m-close">關閉</button>
        </div>
        <div class="btc-meta" style="margin-bottom:10px;">
          被吸收者的顯示名稱將轉為保留者的別名，並自動整併多重身分、社團關聯與簽名紀錄。
        </div>
        <div class="btc-form-grid">
          <div class="btc-field"><label>保留的主檔（主名）</label><select id="btc-mg-keep">${opts}</select></div>
          <div class="btc-field"><label>被吸收的次檔（將併入別名）</label><select id="btc-mg-absorb">${opts}</select></div>
        </div>
        <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:14px;">
          <button type="button" class="btn" id="btc-m-cancel">取消</button>
          <button type="button" class="btn btn-warn" id="btc-mg-run">🔗 確認合併</button>
        </div>
      </div>
    `);
    document.getElementById("btc-m-cancel").addEventListener("click", closeModal);
    document.getElementById("btc-mg-run").addEventListener("click", async () => {
      const keep_person_id = document.getElementById("btc-mg-keep").value;
      const absorb_person_id = document.getElementById("btc-mg-absorb").value;
      if (keep_person_id === absorb_person_id) {
        toast("請選擇兩位不同的創作人", true);
        return;
      }
      const anchor = _captureAnchor("person:" + keep_person_id);
      try {
        await reqJson("/api/persons/merge", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ keep_person_id, absorb_person_id }),
        });
        closeModal();
        toast("✅ 已完成創作人合併");
        await loadAll(anchor);
      } catch (err) {
        toast("合併失敗：" + err.message, true);
      }
    });
  }

  function openSplitModal(person, savedAnchor) {
    const anchor = savedAnchor || _captureAnchor("person:" + person.person_id);
    const aliasOpts = (person.alias_names || []).map(a => `<option value="${esc(a)}">${esc(a)}</option>`).join("");
    showModal(`
      <div class="btc-modal">
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:12px;">
          <h3 style="margin:0;">✂️ 拆分同名別名為獨立創作人</h3>
          <button type="button" class="btn btn-sm" id="btc-m-close">關閉</button>
        </div>
        <div class="btc-meta" style="margin-bottom:10px;">從「${esc(person.display_name)}」拆出非相同創作者的別名成為獨立人物主檔。</div>
        <div class="btc-form-grid">
          <div class="btc-field"><label>欲拆出的別名</label><select id="btc-sp-alias">${aliasOpts}</select></div>
          <div class="btc-field"><label>新創作人顯示名稱（留空沿用別名）</label><input type="text" id="btc-sp-newname" placeholder="選填" /></div>
        </div>
        <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:14px;">
          <button type="button" class="btn" id="btc-m-cancel">取消</button>
          <button type="button" class="btn btn-primary" id="btc-sp-run">✂️ 確認拆分</button>
        </div>
      </div>
    `);
    document.getElementById("btc-m-cancel").addEventListener("click", closeModal);
    document.getElementById("btc-sp-run").addEventListener("click", async () => {
      const alias_name = document.getElementById("btc-sp-alias").value;
      const new_display_name = document.getElementById("btc-sp-newname").value.trim();
      try {
        await reqJson("/api/persons/split", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ person_id: person.person_id, alias_name, new_display_name }),
        });
        closeModal();
        toast("✅ 已拆分為獨立創作人");
        await loadAll(anchor);
      } catch (err) {
        toast("拆分失敗：" + err.message, true);
      }
    });
  }

  // ==================== ✍️ Sub-Tab 2: 簽名收藏館 ====================

  function renderSignaturesView(container) {
    const roleOpts = ['<option value="">全部簽名者身分</option>']
      .concat(BUILTIN_ROLES.map(r => `<option value="${esc(r)}" ${colState.sigRole === r ? "selected" : ""}>${esc(r)}</option>`))
      .join("");
    const typeOpts = ['<option value="">全部物品類型</option>']
      .concat(BUILTIN_ITEM_TYPES.map(t => `<option value="${esc(t)}" ${colState.sigItemType === t ? "selected" : ""}>${esc(t)}</option>`))
      .join("");

    const visOpts = colState.publicMode
      ? '<option value="public" selected>🌐 僅可公開（公開展示模式）</option>'
      : `
          <option value="" ${colState.sigVisibility === "" ? "selected" : ""}>全部隱私狀態</option>
          <option value="public" ${colState.sigVisibility === "public" ? "selected" : ""}>🌐 可公開</option>
          <option value="private" ${colState.sigVisibility === "private" ? "selected" : ""}>🔒 不可公開</option>
        `;

    const summaryText = colState.publicMode
      ? `🌐 可公開簽名：<strong>${colState.publicCount}</strong> 件（私密紀錄已隱藏）`
      : `🌐 可公開：<strong>${colState.publicCount}</strong> 件 ｜ 🔒 不可公開：<strong>${colState.privateCount}</strong> 件`;

    const visibleSigs = colState.signatures.slice(0, colState.sigShowLimit || 80);
    const hasMoreSigs = colState.signatures.length > visibleSigs.length;
    const cardsHtml = visibleSigs.length
      ? visibleSigs.map(s => {
          const isPriv = s.visibility === "private";
          const visChip = isPriv
            ? '<span class="btc-chip btc-chip-priv">🔒 不可公開</span>'
            : '<span class="btc-chip btc-chip-pub">🌐 可公開</span>';
          const signersHtml = (s.signers || []).map(sn => {
            const clickAttr = sn.person_id
              ? `data-open-pid="${esc(sn.person_id)}" style="cursor:pointer;"`
              : `data-open-name="${esc(sn.signer_name)}" style="cursor:pointer;"`;
            return `<span class="btc-chip btc-chip-role" ${clickAttr} title="點擊查看此創作人的一站式作品與簽名牆">👤 ${esc(sn.signer_name)}${sn.role_at_event ? "（" + esc(sn.role_at_event) + "）" : ""}</span>`;
          }).join("");
          const dedHtml = (!colState.publicMode && s.has_dedication)
            ? `<div class="btc-meta">🏷️ 上款署名：${esc(s.dedication_text || "（有上款）")}</div>`
            : "";
          const hasRealPhoto = (s.media_keys || []).length > 0;
          const imgsHtml = hasRealPhoto
            ? `<div class="btc-thumb-row">${(s.media_keys || []).map(mk =>
                `<img class="btc-thumb" src="${mediaUrl(s.visibility, mk)}" alt="簽名實拍圖" onclick="window.open(this.src,'_blank')" />`
              ).join("")}</div>`
            : (s.linked_book_cover_url
                ? `<div class="btc-thumb-row" style="align-items:center;gap:10px;">
                     <img class="btc-thumb" src="${esc(s.linked_book_cover_url)}" alt="原書封面預覽" referrerpolicy="no-referrer" onclick="window.open(this.src,'_blank')" />
                     <div style="display:flex;flex-direction:column;gap:4px;align-items:flex-start;">
                       <span class="btc-chip">📘 原書封面預覽（待補實拍）</span>
                       <span class="btc-meta">補上傳實體照片後自動切換</span>
                     </div>
                   </div>`
                : "");
          const toggleBtn = colState.publicMode
            ? ""
            : `<button type="button" class="btn btn-sm" data-sact="toggle_vis" data-id="${esc(s.signature_id)}">${isPriv ? "🌐 轉公開" : "🔒 轉私密"}</button>`;
          return `
            <div class="btc-card" data-row-anchor="sig:${esc(s.signature_id)}">
              <div class="btc-card-head">
                <div class="btc-title">✍️ ${esc(s.item_title)}</div>
                ${visChip}
              </div>
              <div class="btc-chips">
                <span class="btc-chip">${esc(s.item_type || "書籍")}</span>
                <span class="btc-chip">${esc(s.sign_style || "親筆簽名")}</span>
                ${s.acquire_method ? `<span class="btc-chip">${esc(s.acquire_method)}</span>` : ""}
              </div>
              <div class="btc-chips">${signersHtml || '<span class="btc-chip">未指定簽名者</span>'}</div>
              ${dedHtml}
              <div class="btc-meta">
                ${s.event_name ? "🎪 活動：" + esc(s.event_name) + "<br>" : ""}
                ${s.acquired_at ? "📅 取得日：" + esc(s.acquired_at) + " " : ""}${s.location ? "📦 保存：" + esc(s.location) : ""}
                ${s.condition ? "<br>🛡️ 品況：" + esc(s.condition) : ""}
                ${s.note ? "<br>📝 " + esc(s.note) : ""}
              </div>
              ${imgsHtml}
              <div class="btc-actions">
                <button type="button" class="btn btn-sm" data-sact="edit" data-id="${esc(s.signature_id)}">✏️ 編輯</button>
                ${toggleBtn}
                <button type="button" class="btn btn-sm btn-danger" data-sact="del" data-id="${esc(s.signature_id)}">🗑️</button>
              </div>
            </div>
          `;
        }).join("")
      : `<div class="btc-empty">目前條件下尚無簽名收藏紀錄。可點擊「➕ 新增簽名收藏」或「📚 一鍵轉換既有簽名書」開始建檔！</div>`;

    container.innerHTML = `
      <div class="card">
        <div class="toolbar" style="justify-content:space-between;">
          <div class="toolbar">
            <input type="text" id="btc-sig-q" placeholder="搜尋物品、簽名者、活動、備註..." value="${esc(colState.sigQuery)}" style="min-width:200px;" />
            <select id="btc-sig-vis" ${colState.publicMode ? "disabled" : ""}>${visOpts}</select>
            <select id="btc-sig-role">${roleOpts}</select>
            <select id="btc-sig-type">${typeOpts}</select>
            <button type="button" class="btn btn-sm btn-primary" id="btc-sig-search">🔍 篩選</button>
          </div>
          <div class="toolbar">
            <button type="button" class="btn btn-sm btn-success" id="btc-sig-add">➕ 新增簽名收藏</button>
            <button type="button" class="btn btn-sm btn-accent" id="btc-sig-convert">📚 一鍵轉換既有簽名書</button>
            <button type="button" class="btn btn-sm btn-primary" id="btc-sig-sync">☁️ 分流同步至試算表</button>
          </div>
        </div>
        <div class="btc-meta" style="margin-top:8px;">
          ${summaryText} ・ 同步時「🌐 可公開」寫入公開分頁 <code>簽名收藏</code>、「🔒 不可公開」寫入隱藏鎖定分頁 <code>_簽名收藏_私密</code>。
        </div>
      </div>
      <div class="btc-grid" id="btc-sigs-grid">${cardsHtml}</div>
      ${hasMoreSigs ? `<div style="text-align:center;margin-top:12px;"><button type="button" class="btn btn-sm" id="btc-sig-more">➕ 載入更多簽名收藏（尚餘 ${colState.signatures.length - visibleSigs.length} 件・往下滾自動展開）</button></div>` : ""}
    `;

    const sigMoreBtn = document.getElementById("btc-sig-more");
    if (sigMoreBtn) {
      const loadMoreSigs = () => {
        colState.sigShowLimit = (colState.sigShowLimit || 80) + 80;
        renderCurrentBody();
      };
      sigMoreBtn.addEventListener("click", loadMoreSigs);
      if (typeof window.setupAutoLoadObserver === "function") {
        window.setupAutoLoadObserver("collection_signatures", sigMoreBtn, loadMoreSigs);
      }
    } else if (typeof window.setupAutoLoadObserver === "function") {
      window.setupAutoLoadObserver("collection_signatures", null, () => {});
    }

    const doFilter = async () => {
      colState.sigQuery = document.getElementById("btc-sig-q").value.trim();
      colState.sigVisibility = colState.publicMode ? "" : document.getElementById("btc-sig-vis").value;
      colState.sigRole = document.getElementById("btc-sig-role").value;
      colState.sigItemType = document.getElementById("btc-sig-type").value;
      colState.sigShowLimit = 80;
      await loadSignatures();
      renderCurrentBody();
    };
    document.getElementById("btc-sig-search").addEventListener("click", doFilter);
    document.getElementById("btc-sig-q").addEventListener("keydown", (e) => { if (e.key === "Enter") doFilter(); });
    document.getElementById("btc-sig-vis").addEventListener("change", doFilter);
    document.getElementById("btc-sig-role").addEventListener("change", doFilter);
    document.getElementById("btc-sig-type").addEventListener("change", doFilter);
    document.getElementById("btc-sig-add").addEventListener("click", () => openSignatureModal(null));

    document.getElementById("btc-sig-convert").addEventListener("click", async () => {
      try {
        const res = await reqJson("/api/signatures/convert_from_books", { method: "POST" });
        toast(`✅ 已轉換 ${res.created || 0} 本簽名書（略過已連動 ${res.skipped || 0} 本）`);
        await loadAll();
      } catch (err) {
        toast("轉換失敗：" + err.message, true);
      }
    });

    document.getElementById("btc-sig-sync").addEventListener("click", async () => {
      const btn = document.getElementById("btc-sig-sync");
      btn.disabled = true;
      try {
        const res = await reqJson("/api/signatures/sync_cloud", { method: "POST" });
        toast(`☁️ 同步完成：公開 ${res.public_synced} 筆、私密 ${res.private_synced} 筆、創作人 ${res.persons_synced} 位`);
      } catch (err) {
        toast("雲端同步失敗：" + err.message, true);
      } finally {
        btn.disabled = false;
      }
    });

    const grid = document.getElementById("btc-sigs-grid");
    grid.addEventListener("click", async (e) => {
      const pidChip = e.target.closest("[data-open-pid]");
      if (pidChip) {
        await openPersonWall(pidChip.dataset.openPid);
        return;
      }
      const nameChip = e.target.closest("[data-open-name]");
      if (nameChip) {
        await openCreatorWallByName(nameChip.dataset.openName);
        return;
      }
      const btn = e.target.closest("button[data-sact]");
      if (!btn) return;
      const act = btn.dataset.sact;
      const sid = btn.dataset.id;
      const sig = colState.signatures.find(x => x.signature_id === sid);
      if (!sig) return;

      if (act === "edit") {
        openSignatureModal(sig, _captureAnchor("sig:" + sid));
      } else if (act === "toggle_vis") {
        const nextVis = sig.visibility === "private" ? "public" : "private";
        const anchor = _captureAnchor("sig:" + sid);
        try {
          const res = await reqJson("/api/signatures", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ ...sig, visibility: nextVis }),
          });
          const movedTxt = res.moved_media ? `（已同步搬移 ${res.moved_media} 張實拍圖至隔離目錄）` : "";
          toast(`✅ 已切換為 ${nextVis === "public" ? "🌐 可公開" : "🔒 不可公開"}${movedTxt}`);
          await loadAll(anchor);
        } catch (err) {
          toast("切換隱私狀態失敗：" + err.message, true);
        }
      } else if (act === "del") {
        if (!confirm(`確定刪除簽名收藏「${sig.item_title}」？（本機將保留可逆還原快照）`)) return;
        const anchor = _captureAnchor("");
        try {
          await reqJson(`/api/signatures/${encodeURIComponent(sid)}`, { method: "DELETE" });
          toast(`已刪除簽名收藏：${sig.item_title}`);
          await loadAll(anchor);
        } catch (err) {
          toast("刪除失敗：" + err.message, true);
        }
      }
    });
  }

  function openSignatureModal(sig, savedAnchor) {
    const isEdit = !!(sig && sig.signature_id);
    const anchor = savedAnchor || _captureAnchor(isEdit ? ("sig:" + sig.signature_id) : "");
    const vis = colState.publicMode ? "public" : ((sig && sig.visibility) || "public");
    colState.editingMediaKeys = Array.from((sig && sig.media_keys) || []);
    colState.editingMediaZone = vis === "private" ? "collection_private" : "collection_public";

    const typeOpts = BUILTIN_ITEM_TYPES.map(t => `<option value="${esc(t)}" ${(sig && sig.item_type === t) ? "selected" : ""}>${esc(t)}</option>`).join("");
    const styleOpts = BUILTIN_SIGN_STYLES.map(st => `<option value="${esc(st)}" ${(sig && sig.sign_style === st) ? "selected" : ""}>${esc(st)}</option>`).join("");
    const acqOpts = ['<option value="">（選填）</option>']
      .concat(ACQUIRE_METHODS.map(m => `<option value="${esc(m)}" ${(sig && sig.acquire_method === m) ? "selected" : ""}>${esc(m)}</option>`))
      .join("");
    const personListOpts = colState.persons.map(p => `<option value="${esc(p.display_name)}"></option>`).join("");

    showModal(`
      <div class="btc-modal btc-modal-wide">
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:12px;">
          <h3 style="margin:0;">${isEdit ? "✏️ 編輯簽名收藏" : "➕ 新增簽名收藏"}</h3>
          <button type="button" class="btn btn-sm" id="btc-m-close">關閉</button>
        </div>
        <datalist id="btc-person-datalist">${personListOpts}</datalist>

        <div style="display:flex;gap:14px;align-items:center;flex-wrap:wrap;padding:10px 12px;border-radius:10px;background:var(--surface-inset);border:1px solid var(--border);margin-bottom:12px;">
          <strong style="font-size:0.86rem;">隱私分流等級：</strong>
          <label style="display:inline-flex;align-items:center;gap:5px;cursor:pointer;font-weight:700;">
            <input type="radio" name="btc-sf-vis" value="public" ${vis === "public" ? "checked" : ""} /> 🌐 可公開（一般展示／公開分頁）
          </label>
          <label style="display:inline-flex;align-items:center;gap:5px;cursor:pointer;font-weight:700;${colState.publicMode ? "opacity:0.45;" : ""}">
            <input type="radio" name="btc-sf-vis" value="private" ${vis === "private" ? "checked" : ""} ${colState.publicMode ? "disabled" : ""} /> 🔒 不可公開（上款／抽選限定／隱藏鎖定分頁）
          </label>
        </div>

        <div class="btc-form-grid">
          <div class="btc-field">
            <label>簽名物品名稱 *</label>
            <input type="text" id="btc-sf-title" value="${esc(sig ? sig.item_title : "")}" placeholder="例：畫集簽名本 / 複製原畫色紙" />
          </div>
          <div class="btc-field">
            <label>物品類型</label>
            <select id="btc-sf-type">${typeOpts}</select>
          </div>
          <div class="btc-field">
            <label>簽名形式</label>
            <select id="btc-sf-style">${styleOpts}</select>
          </div>
        </div>

        <div style="margin-top:12px;padding:10px 12px;border-radius:10px;background:var(--surface-inset);border:1px solid var(--border);">
          <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;">
            <strong style="font-size:0.85rem;">👥 簽名者清單（支援多人聯簽，自動關聯創作人主檔）</strong>
            <button type="button" class="btn btn-sm" id="btc-sf-add-signer">➕ 新增聯簽者</button>
          </div>
          <div id="btc-sf-signers"></div>
        </div>

        <div class="btc-form-grid" style="margin-top:10px;">
          <div class="btc-field">
            <label>取得管道</label>
            <select id="btc-sf-acq">${acqOpts}</select>
          </div>
          <div class="btc-field">
            <label>活動名稱／通路</label>
            <input type="text" id="btc-sf-event" value="${esc(sig ? sig.event_name : "")}" placeholder="例：2026 漫博簽名會 / 抽選" />
          </div>
          <div class="btc-field">
            <label>取得日期</label>
            <input type="text" id="btc-sf-date" value="${esc(sig ? sig.acquired_at : "")}" placeholder="YYYY-MM-DD" />
          </div>
          <div class="btc-field">
            <label>保存位置</label>
            <input type="text" id="btc-sf-loc" value="${esc(sig ? sig.location : "")}" placeholder="例：防潮箱1-2層" />
          </div>
          <div class="btc-field">
            <label>品況與保護方式</label>
            <input type="text" id="btc-sf-cond" value="${esc(sig ? sig.condition : "")}" placeholder="例：UV壓克力框 / 未拆" />
          </div>
          <div class="btc-field">
            <label>附屬證明（中選通知／保證書）</label>
            <input type="text" id="btc-sf-proof" value="${esc(sig ? sig.proof_note : "")}" />
          </div>
          <div class="btc-field">
            <label>購入價（TWD，選填）</label>
            <input type="number" id="btc-sf-price" value="${sig ? (sig.purchase_price || 0) : 0}" min="0" />
          </div>
          <div class="btc-field">
            <label>估值（TWD，選填）</label>
            <input type="number" id="btc-sf-val" value="${sig ? (sig.estimated_value || 0) : 0}" min="0" />
          </div>
        </div>

        <div style="margin-top:10px;display:flex;align-items:center;gap:10px;flex-wrap:wrap;">
          <label style="display:inline-flex;align-items:center;gap:6px;font-weight:700;font-size:0.85rem;cursor:pointer;">
            <input type="checkbox" id="btc-sf-has-ded" ${(sig && sig.has_dedication) ? "checked" : ""} /> 含上款（To 署名，建議將此簽名設為 🔒 不可公開）
          </label>
          <input type="text" id="btc-sf-ded" value="${esc(sig ? sig.dedication_text : "")}" placeholder="上款備註（公開模式自動隱藏）" style="flex:1;min-width:200px;" />
        </div>

        <div class="btc-field" style="margin-top:10px;">
          <label>實拍圖（依隱私等級自動存入 collection_public/ 或 collection_private/）</label>
          <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;">
            <input type="file" id="btc-sf-file" accept="image/*" />
            <button type="button" class="btn btn-sm" id="btc-sf-upload">📤 上傳實拍圖</button>
          </div>
          <div id="btc-sf-media-preview" class="btc-thumb-row"></div>
        </div>

        <div class="btc-field" style="margin-top:10px;">
          <label>備註</label>
          <textarea id="btc-sf-note" rows="2">${esc(sig ? sig.note : "")}</textarea>
        </div>

        <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:14px;">
          <button type="button" class="btn" id="btc-m-cancel">取消</button>
          <button type="button" class="btn btn-primary" id="btc-sf-save">💾 儲存簽名收藏</button>
        </div>
      </div>
    `);

    const signersBox = document.getElementById("btc-sf-signers");
    const addSignerRow = (sn) => {
      const row = document.createElement("div");
      row.className = "btc-signer-row";
      const roleVal = (sn && sn.role_at_event) || "繪師";
      const roleDatalist = BUILTIN_ROLES.map(r => `<option value="${esc(r)}"></option>`).join("");
      row.innerHTML = `
        <input type="text" class="btc-sn-name" list="btc-person-datalist" placeholder="簽名者姓名（支援自動提示）" value="${esc((sn && sn.signer_name) || "")}" style="flex:1;min-width:180px;" />
        <input type="text" class="btc-sn-role" list="btc-role-dl" placeholder="身分（如 聲優、繪師）" value="${esc(roleVal)}" style="width:150px;" />
        <datalist id="btc-role-dl">${roleDatalist}</datalist>
        <button type="button" class="btn btn-sm btn-danger btc-sn-rm">✕</button>
      `;
      row.querySelector(".btc-sn-rm").addEventListener("click", () => row.remove());
      signersBox.appendChild(row);
    };

    const initSigners = (sig && sig.signers && sig.signers.length) ? sig.signers : [{ signer_name: "", role_at_event: "繪師" }];
    initSigners.forEach(addSignerRow);
    document.getElementById("btc-sf-add-signer").addEventListener("click", () => addSignerRow({}));

    const renderMediaPreview = () => {
      const box = document.getElementById("btc-sf-media-preview");
      if (!box) return;
      const curVis = (document.querySelector('input[name="btc-sf-vis"]:checked') || {}).value || "public";
      const zoneForPreview = isEdit ? colState.editingMediaZone : (curVis === "private" ? "collection_private" : "collection_public");
      box.innerHTML = colState.editingMediaKeys.map((mk, idx) => `
        <div style="position:relative;display:inline-block;">
          <img class="btc-thumb" src="/api/media/${zoneForPreview}/${encodeURIComponent(mk)}${pmParam(false)}" alt="實拍圖" />
          <button type="button" data-rm-mk="${idx}" style="position:absolute;top:-6px;right:-6px;border-radius:999px;border:none;background:#dc2626;color:#fff;width:20px;height:20px;cursor:pointer;font-size:11px;">✕</button>
        </div>
      `).join("");
      box.querySelectorAll("button[data-rm-mk]").forEach(b => {
        b.addEventListener("click", () => {
          colState.editingMediaKeys.splice(Number(b.dataset.rmMk), 1);
          renderMediaPreview();
        });
      });
    };
    renderMediaPreview();

    document.getElementById("btc-sf-upload").addEventListener("click", async () => {
      const fi = document.getElementById("btc-sf-file");
      if (!fi || !fi.files || !fi.files[0]) { toast("請先選擇要上傳的實拍圖檔案", true); return; }
      const curVis = (document.querySelector('input[name="btc-sf-vis"]:checked') || {}).value || "public";
      const zone = curVis === "private" ? "collection_private" : "collection_public";
      const fd = new FormData();
      fd.append("zone", zone);
      fd.append("file", fi.files[0]);
      try {
        const res = await reqJson("/api/media/upload", { method: "POST", body: fd });
        if (res.media_key) {
          colState.editingMediaKeys.push(res.media_key);
          colState.editingMediaZone = zone;
          fi.value = "";
          renderMediaPreview();
          toast("✅ 實拍圖已上傳至安全隔離圖庫");
        }
      } catch (err) {
        toast("上傳實拍圖失敗：" + err.message, true);
      }
    });

    document.getElementById("btc-m-cancel").addEventListener("click", closeModal);
    document.getElementById("btc-sf-save").addEventListener("click", async () => {
      const item_title = document.getElementById("btc-sf-title").value.trim();
      if (!item_title) { toast("請輸入簽名物品名稱", true); return; }
      const chosenVis = colState.publicMode
        ? "public"
        : ((document.querySelector('input[name="btc-sf-vis"]:checked') || {}).value || "public");
      const signers = Array.from(signersBox.querySelectorAll(".btc-signer-row")).map(r => ({
        signer_name: r.querySelector(".btc-sn-name").value.trim(),
        role_at_event: r.querySelector(".btc-sn-role").value.trim(),
      })).filter(x => x.signer_name);

      const payload = {
        signature_id: isEdit ? sig.signature_id : "",
        visibility: chosenVis,
        item_title,
        item_type: document.getElementById("btc-sf-type").value,
        linked_record_id: isEdit ? (sig.linked_record_id || "") : "",
        sign_style: document.getElementById("btc-sf-style").value,
        has_dedication: document.getElementById("btc-sf-has-ded").checked,
        dedication_text: document.getElementById("btc-sf-ded").value.trim(),
        acquire_method: document.getElementById("btc-sf-acq").value,
        event_name: document.getElementById("btc-sf-event").value.trim(),
        acquired_at: document.getElementById("btc-sf-date").value.trim(),
        location: document.getElementById("btc-sf-loc").value.trim(),
        condition: document.getElementById("btc-sf-cond").value.trim(),
        proof_note: document.getElementById("btc-sf-proof").value.trim(),
        purchase_price: Number(document.getElementById("btc-sf-price").value || 0),
        estimated_value: Number(document.getElementById("btc-sf-val").value || 0),
        note: document.getElementById("btc-sf-note").value.trim(),
        media_keys: colState.editingMediaKeys,
        signers,
      };
      try {
        const res = await reqJson("/api/signatures", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        });
        closeModal();
        const mv = res.moved_media ? `（已搬移 ${res.moved_media} 張圖）` : "";
        toast(`✅ 已儲存簽名收藏：${item_title}${mv}`);
        await loadAll(anchor);
      } catch (err) {
        toast("儲存失敗：" + err.message, true);
      }
    });
  }

  // ==================== Modal Host Helpers ====================

  function showModal(innerHtml) {
    const host = document.getElementById("btc-modal-host");
    if (!host) return;
    host.innerHTML = `<div class="btc-modal-backdrop" id="btc-backdrop">${innerHtml}</div>`;
    const bd = document.getElementById("btc-backdrop");
    bd.addEventListener("click", (e) => { if (e.target === bd) closeModal(); });
    const cls = document.getElementById("btc-m-close");
    if (cls) cls.addEventListener("click", closeModal);
  }

  function closeModal() {
    const host = document.getElementById("btc-modal-host");
    if (host) host.innerHTML = "";
  }

  injectStyles();

  window.BTCollectionHub = {
    loadAll,
    switchSubTab,
    setPublicMode,
    openPersonWall,
    openCreatorWallByName,
  };
  window.openCreatorWallByName = openCreatorWallByName;
})();
