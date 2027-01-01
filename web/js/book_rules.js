/* AUTO-GENERATED FROM core/rules/title.py — 請勿手改，修改規則請改 core/rules/title.py 後執行 python scripts/build_gas.py */
(function (global) {
  "use strict";
  const BT_BOOK_RULES_CFG = {
    "display_policy": "explicit_column_only",
    "signed_detect_regex": "(?:直筆\\s*サイン(?:入り?)?|サイン本|サイン入り|親筆簽名|簽名本|簽名書|簽名版)",
    "signed_exclude_regex": "(?:複製|印刷)\\s*(?:サイン入り?|サイン本|サイン|簽名本|簽名書|簽名版|簽名)|サイン本(?:抽選|応募)(?:付|付き|券|対象)?|サイン会応募用(?:商品)?|応募用(?:商品)?|当選者用|抽選",
    "signed_strip_regex": "\\s*(?:【\\s*(?:直筆\\s*サイン(?:入り?)?|サイン本|サイン入り|親筆簽名|簽名本|簽名書|簽名版)\\s*】|[\\(（\\[『「]\\s*(?:直筆\\s*サイン(?:入り?)?|サイン本|サイン入り|親筆簽名|簽名本|簽名書|簽名版)\\s*[\\)）\\]』」])\\s*",
    "signed_compound_strip_regex": "\\s*【([^】]{1,48}?)(?:[\\+\\＋・･/／\\s\\-－]*)(?:直筆\\s*サイン(?:入り?)?|サイン本|サイン入り|親筆簽名|簽名本|簽名書|簽名版)(?:[\\+\\＋・･/／\\s\\-－]*([^】]{0,24}?))】\\s*",
    "signed_bare_start_regex": "^(?:直筆\\s*サイン(?:入り?)?|サイン本|サイン入り|親筆簽名|簽名本|簽名書|簽名版)[\\s\\u3000・･/／\\-－:：]*",
    "signed_bare_end_regex": "[\\s\\u3000・･/／\\-－:：]*(?:直筆\\s*サイン(?:入り?)?|サイン本|サイン入り|親筆簽名|簽名本|簽名書|簽名版)$",
    "signed_bare_before_vol_regex": "\\s*(?:直筆\\s*サイン(?:入り?)?|サイン本)\\s*(?=\\d+[巻卷])",
    "final_volume_regex": "(?:\\(\\s*\\d+\\s*\\)\\s*完|\\(\\s*\\d+\\s*完\\s*\\)|\\d+\\s*完(?:\\s|$|【|\\[|\\()|\\(\\s*完\\s*\\)|【\\s*完\\s*】|\\[\\s*完\\s*\\]|\\(\\s*全\\s*\\)|【\\s*全\\s*】|\\[\\s*全\\s*\\]|全[一1][冊册卷]|\\bEND\\b|完結|最終卷|最終回)"
  };

  const _BT_SIGNED_EX_RE = new RegExp(BT_BOOK_RULES_CFG.signed_exclude_regex, "gi");
  const _BT_SIGNED_DET_RE = new RegExp(BT_BOOK_RULES_CFG.signed_detect_regex, "i");
  const _BT_SIGNED_STRIP_RE = new RegExp(BT_BOOK_RULES_CFG.signed_strip_regex, "gi");
  const _BT_SIGNED_COMP_RE = new RegExp(BT_BOOK_RULES_CFG.signed_compound_strip_regex, "gi");
  const _BT_SIGNED_START_RE = new RegExp(BT_BOOK_RULES_CFG.signed_bare_start_regex, "i");
  const _BT_SIGNED_END_RE = new RegExp(BT_BOOK_RULES_CFG.signed_bare_end_regex, "i");
  const _BT_SIGNED_BVOL_RE = new RegExp(BT_BOOK_RULES_CFG.signed_bare_before_vol_regex, "gi");
  const _BT_FINAL_VOL_RE = new RegExp(BT_BOOK_RULES_CFG.final_volume_regex, "i");

  function _btNormalizeSignedVal(v) {
    if (v === true) return "是";
    const s = String(v == null ? "" : v).normalize("NFKC").trim().toLowerCase();
    if (s === "是" || s === "true" || s === "1" || s === "yes" || s === "y" || s === "signed" || s === "簽名" || s === "簽名書" || s === "簽名本" || s === "已簽名" || s === "直筆簽名") {
      return "是";
    }
    return "";
  }

  function _btNormalizeCompletedVal(v) {
    if (v === true) return "是";
    const s = String(v == null ? "" : v).normalize("NFKC").trim().toLowerCase();
    if (s === "是" || s === "true" || s === "1" || s === "yes" || s === "y" || s === "完結" || s === "完" || s === "全" || s === "completed") {
      return "是";
    }
    return "";
  }

  function btIsConfirmedSigned(row) {
    if (!row || typeof row !== "object") return false;
    const colV = row["簽名書"] !== undefined ? row["簽名書"] : row.signed_book;
    if (_btNormalizeSignedVal(colV) === "是") return true;
    if (row._tags && row._tags.is_signed === true) return true;
    return false;
  }

  function btIsConfirmedCompleted(rowOrTitle) {
    let raw = "";
    if (rowOrTitle && typeof rowOrTitle === "object") {
      const colV = rowOrTitle["完結"] !== undefined ? rowOrTitle["完結"] : rowOrTitle.completed_book;
      if (_btNormalizeCompletedVal(colV) === "是") return true;
      if (rowOrTitle._tags && rowOrTitle._tags.is_completed === true) return true;
      raw = String(rowOrTitle["書名"] || rowOrTitle.title || "").trim();
    } else {
      raw = String(rowOrTitle || "").trim();
    }
    if (!raw) return false;
    return _BT_FINAL_VOL_RE.test(raw.normalize("NFKC"));
  }

  function btDetectSignedTitle(rawTitle) {
    const raw = String(rawTitle || "").normalize("NFKC").trim();
    if (!raw) return false;
    return _BT_SIGNED_DET_RE.test(raw.replace(_BT_SIGNED_EX_RE, " "));
  }

  function btExtractSignedCleanup(rawTitle) {
    const raw = String(rawTitle || "").trim();
    if (!raw || !btDetectSignedTitle(raw)) {
      return { is_signed: false, clean_title: raw, event_note: "" };
    }
    let cleaned = raw.replace(_BT_SIGNED_STRIP_RE, " ");
    const eventParts = [];
    cleaned = cleaned.replace(_BT_SIGNED_COMP_RE, function (whole, pre, post) {
      if (new RegExp(BT_BOOK_RULES_CFG.signed_exclude_regex, "i").test(whole)) return whole;
      const trimRe = /^[\s+＋・･/／\-－\u3000]+|[\s+＋・･/／\-－\u3000]+$/g;
      const p1 = String(pre || "").replace(trimRe, "");
      const p2 = String(post || "").replace(trimRe, "");
      const joined = [p1, p2].filter(Boolean).join(" ").trim();
      if (joined && eventParts.indexOf(joined) < 0) eventParts.push(joined);
      return " ";
    });
    if (btDetectSignedTitle(cleaned)) {
      cleaned = cleaned.replace(_BT_SIGNED_START_RE, "");
      cleaned = cleaned.replace(_BT_SIGNED_END_RE, "");
      cleaned = cleaned.replace(_BT_SIGNED_BVOL_RE, " ");
    }
    cleaned = cleaned.replace(/([】』」])\s+/g, "$1").replace(/\s{2,}/g, " ").trim();
    return {
      is_signed: true,
      clean_title: cleaned || raw,
      event_note: eventParts.join(" / "),
    };
  }

  function btStripSignedMarkers(rawTitle) {
    return btExtractSignedCleanup(rawTitle).clean_title;
  }

  function btPadVolumeLabel(volRaw, padZero) {
    const s = String(volRaw || "").trim();
    if (!s || s === "全" || !padZero) return s;
    const m = s.match(/^(\d+)(\.\d+)?(.*)$/);
    if (m) {
      const num = parseInt(m[1], 10);
      const pfx = (num >= 1 && num <= 9) ? ("0" + num) : String(num);
      return pfx + (m[2] || "") + (m[3] || "");
    }
    return s;
  }

  function btBuildNormalizedTitle(seriesName, volRaw, edition, origTitle, fmt, keepSuffix) {
    const series = String(seriesName || "").trim();
    if (!series) return String(origTitle || "").trim();
    const vClean = String(volRaw || "").trim();
    let core = series;
    if (vClean) {
      if (fmt === "space_paren_pad") {
        core = series + " (" + btPadVolumeLabel(vClean, true) + ")";
      } else if (fmt === "tight_paren_pad") {
        core = series + "(" + btPadVolumeLabel(vClean, true) + ")";
      } else if (fmt === "space_pad") {
        core = series + " " + btPadVolumeLabel(vClean, true);
      } else {
        core = series + " " + btPadVolumeLabel(vClean, false);
      }
    }
    if (keepSuffix) {
      const parts = [];
      const ed = String(edition || "").trim();
      if (ed && ed !== "普通版") parts.push(ed);
      if (/[（(\[]\s*完\s*[）)\]]|\s完\s*$/.test(String(origTitle || ""))) {
        if (parts.indexOf("完") < 0) parts.push("完");
      }
      if (parts.length) core = core + " " + parts.join(" ");
    }
    return core.trim();
  }

  global.BTBookRules = {
    CONFIG: BT_BOOK_RULES_CFG,
    displayPolicy: BT_BOOK_RULES_CFG.display_policy,
    normalizeSignedVal: _btNormalizeSignedVal,
    normalizeCompletedVal: _btNormalizeCompletedVal,
    isConfirmedSigned: btIsConfirmedSigned,
    isConfirmedCompleted: btIsConfirmedCompleted,
    detectSignedTitle: btDetectSignedTitle,
    extractSignedCleanup: btExtractSignedCleanup,
    stripSignedMarkers: btStripSignedMarkers,
    padVolumeLabel: btPadVolumeLabel,
    buildNormalizedTitle: btBuildNormalizedTitle,
  };
})(typeof window !== "undefined" ? window : globalThis);
