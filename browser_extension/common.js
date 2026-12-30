/**
 * BookTracker 追書伴侶 — 共用規則與工具層（browser_extension/common.js）
 * 由 manifest.json 在各書店 Content Script 之前優先注入，提供：
 *  1. 透過 background.js 佇列呼叫本機 API 與回報擴充套件事件至 /api/logs/ingest
 *  2. 同步本機 /api/rules/manifest 規則（商業書系白名單與正則、社團尾端計數清理、筆名假名括號清理）
 *  3. 共用 DOM/HTML/日期/日幣解析與轉義工具，消除跨商店重複常數
 */
(function () {
  if (window.BTCommon) return;

  const FALLBACK_COMMERCIAL_RE = /(?:文庫(?:[A-Za-z0-9Ｊ・\-\s]*)$|コミックス|\bCOMICS?\b|(?:ノベルズ|ノベルス|ノベル)$|^MFC(?:\s|$|・)|(?:キューン|フォワード|ピクシブ)シリーズ$|カドカワBOOKS|MFブックス|PASH!ブックス|ツギクルブックス|電撃の新文芸|サーガフォレスト|モンスター文庫|メロンブックス|melonbooks|とらのあな|toranoana|KADOKAWA|角川書店|富士見書房|SBクリエイティブ|講談社|集英社|小学館|芳文社|一迅社|秋田書店|白泉社|双葉社|竹書房|ワニマガジン|WANIMAGAZINE|コアマガジン|ジーオーティー|キルタイムコミュニケーション|文苑堂|茜新社|三和出版|富士美出版|エンジェル出版|フランス書院|スクウェア・エニックス|オーバーラップ|ホビージャパン)/i;

  let _cachedManifest = null;
  let _compiledImprintRegexes = null;
  let _exactCommercialKeys = null;
  let _creatorRoleLabelSet = null;
  let _creatorRolePrefixRe = null;

  function normalizeDoujinKey(raw) {
    return cleanCircleName(raw)
      .normalize("NFKC")
      .toLowerCase()
      .replace(/[\s\u3000・·\-－_＿:：~～!！?？,，.。()（）\[\]【】「」『』/／\\]+/g, "");
  }

  function _applyManifest(manifest) {
    if (!manifest || typeof manifest !== "object") return;
    _cachedManifest = manifest;
    const d = manifest.doujin || {};
    const rxList = [];
    if (Array.isArray(d.commercial_imprint_regexes)) {
      d.commercial_imprint_regexes.forEach((pat) => {
        try {
          if (pat) rxList.push(new RegExp(String(pat), "i"));
        } catch (_) {}
      });
    }
    _compiledImprintRegexes = rxList.length ? rxList : null;

    const exactSet = new Set();
    const addList = (arr) => {
      if (!Array.isArray(arr)) return;
      arr.forEach((x) => {
        const k = normalizeDoujinKey(x);
        if (k) exactSet.add(k);
      });
    };
    addList(d.commercial_brands);
    addList(d.commercial_imprint_overrides);
    _exactCommercialKeys = exactSet.size ? exactSet : null;

    // v5.0.14：同步消費 /api/rules/manifest creators 職稱雜訊規則
    const cr = manifest.creators || {};
    if (Array.isArray(cr.role_labels) && cr.role_labels.length) {
      const rSet = new Set();
      cr.role_labels.forEach((lbl) => {
        const k = normalizeDoujinKey(lbl);
        if (k) rSet.add(k);
      });
      _creatorRoleLabelSet = rSet.size ? rSet : null;
    }
    if (cr.role_prefix_regex) {
      try {
        _creatorRolePrefixRe = new RegExp(String(cr.role_prefix_regex), "i");
      } catch (_) {
        _creatorRolePrefixRe = null;
      }
    }
  }

  function refreshManifest() {
    try {
      if (typeof chrome !== "undefined" && chrome.storage && chrome.storage.local) {
        chrome.storage.local.get(["bt_rules_manifest"], (res) => {
          if (res && res.bt_rules_manifest) {
            _applyManifest(res.bt_rules_manifest);
          }
        });
      }
      if (typeof chrome !== "undefined" && chrome.runtime && chrome.runtime.sendMessage) {
        chrome.runtime.sendMessage({ type: "get_rules_manifest" }, (res) => {
          if (res && res.ok && res.manifest) {
            _applyManifest(res.manifest);
          }
        });
      }
    } catch (_) {}
  }

  function api(path, method, body) {
    return new Promise((resolve) => {
      try {
        chrome.runtime.sendMessage({ type: "api_call", path, method, body }, (res) => {
          resolve(res || { ok: false, error: "擴充套件無回應" });
        });
      } catch (err) {
        resolve({ ok: false, error: String(err && err.message || err) });
      }
    });
  }

  function notifyActivity() {
    try { chrome.runtime.sendMessage({ type: "store_activity" }); } catch (_) {}
  }

  function reportLog(level, action, message, details) {
    try {
      chrome.runtime.sendMessage({
        type: "report_log",
        level: String(level || "INFO").toUpperCase(),
        action: String(action || "extension.event"),
        message: String(message || ""),
        details: String(details || ""),
      });
    } catch (_) {}
  }

  function esc(s) {
    return String(s || "").replace(/[&<>"']/g, (c) => ({
      "&": "&amp;",
      "<": "&lt;",
      ">": "&gt;",
      '"': "&quot;",
      "'": "&#39;",
    }[c]));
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
        .replace(/\s*[(（\[]\s*(?:作品[数數]|登録[数數]|商品[数數]|該当)\s*[:：]?\s*\d[\d,]*\s*(?:件|冊|点|作品)?\s*[)）\]]\s*$/i, "")
        .replace(/\s*[(（\[]\s*\d[\d,]*\s*(?:作品|件|冊|点)?\s*[)）\]]\s*$/i, "")
        .replace(/\s*作品[数數]\s*[:：]\s*\d[\d,]*\s*$/i, "")
        .trim();
      if (nxt === s) break;
      s = nxt;
    }
    return s;
  }

  function cleanAuthorName(raw) {
    let s = String(raw || "").replace(/[\u00a0\u3000]+/g, " ").replace(/\s+/g, " ").trim();
    s = s.replace(/\s*[（(][ァ-ヶー・･\u3040-\u309f\s　]+[）)]\s*$/, "").trim();
    if (_creatorRolePrefixRe) {
      for (let i = 0; i < 3; i++) {
        const nxt = s.replace(_creatorRolePrefixRe, "").trim();
        if (nxt === s) break;
        s = nxt;
      }
    }
    s = s.replace(/^[\s：:()（）\[\]【】]+|[\s：:()（）\[\]【】]+$/g, "").trim();
    if (!s || s === "-" || s === "―" || s === "－") return "";
    if (_creatorRoleLabelSet && _creatorRoleLabelSet.has(normalizeDoujinKey(s))) return "";
    return s;
  }

  function isCommercialImprintName(raw) {
    const s = cleanCircleName(raw);
    if (!s) return false;
    const k = normalizeDoujinKey(s);
    if (_exactCommercialKeys && _exactCommercialKeys.has(k)) {
      return true;
    }
    if (_compiledImprintRegexes) {
      return _compiledImprintRegexes.some((rx) => rx.test(s));
    }
    return FALLBACK_COMMERCIAL_RE.test(s);
  }

  function cleanMelonCoverUrl(rawUrl) {
    let u = String(rawUrl || "").trim();
    if (!u) return "";
    if (u.startsWith("//")) u = "https:" + u;
    if (/(?:now_printing|noimage|no_image|18ban|adult_alert|caution)/i.test(u)) return "";
    try {
      const parsed = new URL(u, typeof location !== "undefined" ? location.origin : "https://www.melonbooks.co.jp");
      if (parsed.hostname.includes("melonbooks") && parsed.pathname.includes("resize_image.php")) {
        const imgParam = parsed.searchParams.get("image");
        if (imgParam) {
          return `https://${parsed.hostname}${parsed.pathname}?image=${encodeURIComponent(imgParam)}`;
        }
      }
      return parsed.href;
    } catch (_) {
      return u;
    }
  }

  window.BTCommon = {
    api,
    notifyActivity,
    reportLog,
    refreshManifest,
    getManifest: () => _cachedManifest,
    esc,
    textOf,
    parseYen,
    parseDateJp,
    isCancelledStatus,
    cleanCircleName,
    cleanAuthorName,
    normalizeDoujinKey,
    isCommercialImprintName,
    cleanMelonCoverUrl,
  };

  refreshManifest();
})();
