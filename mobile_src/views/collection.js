// =========================================================================
// BookTracker Mobile v5.0.24 — views/collection.js
// 全新「✨ 收藏」分頁（v5.0.15 海報圖卡牆＋最愛分群＋多平台贊助中＋12 大平台彩標）：
//   1. 👤 創作人關聯（海報圖卡牆：商業書／同人誌／社團／最愛分群／獨立贊助徽章／12 平台連結）
//   2. ✍️ 簽名收藏（2B 精緻文字＋徽章畫廊 + 2A 單創作者自選實拍圖本機快取）
//   3. 點擊創作者膠囊開啟 Creator Relation Bottom Sheet（openCreatorSheet）
// =========================================================================

const _M_PLATFORMS_FALLBACK = [
  { key: "pixiv", label: "Pixiv", color: "#0096FA" },
  { key: "x", label: "X", color: "#18181B" },
  { key: "fanbox", label: "FANBOX", color: "#D97706" },
  { key: "patreon", label: "Patreon", color: "#E63946" },
  { key: "fantia", label: "Fantia", color: "#059669" },
  { key: "fanza", label: "FANZA", color: "#BE123C" },
  { key: "dlsite", label: "DLsite", color: "#1D4ED8" },
  { key: "booth", label: "BOOTH", color: "#F43F5E" },
  { key: "skeb", label: "Skeb", color: "#0F766E" },
  { key: "discord", label: "Discord", color: "#5865F2" },
  { key: "youtube", label: "YouTube", color: "#DC2626" },
  { key: "site", label: "官網", color: "#475569" }
];
const _M_PLAT_ICONS = {
  pixiv: "P", x: "𝕏", fanbox: "F", patreon: "P", fantia: "★",
  fanza: "F", dlsite: "D", booth: "B", skeb: "S", discord: "D", youtube: "▶", site: "🌐"
};

function _getMobPlatforms() {
  const m = _rulesManifest && _rulesManifest.creators && _rulesManifest.creators.platforms;
  return (Array.isArray(m) && m.length) ? m : _M_PLATFORMS_FALLBACK;
}

function _normCreatorKeyMob(s) {
  return String(s || "").trim().toLowerCase().replace(/[\s\u3000・･\-_()（）【】\[\]]+/g, "");
}

let _mColLimit = 80;

function setMobileColSub(sub) {
  _colSub = sub || "creators";
  _colFilter = "all";
  _mColLimit = 80;
  const bCr = document.getElementById("mcol-sub-creators");
  const bSg = document.getElementById("mcol-sub-sigs");
  const bCi = document.getElementById("mcol-sub-circles");
  if (bCr) bCr.classList.toggle("on", _colSub === "creators");
  if (bSg) bSg.classList.toggle("on", _colSub === "signatures");
  if (bCi) bCi.classList.toggle("on", _colSub === "circles");
  renderMobileCollection();
}

function openMobileCircleSheet(circleName) {
  const cn = String(circleName || "").trim();
  if (!cn) return;
  const nk = _normCreatorKeyMob(cn);
  const owned = (_purData || []).filter(function (b) {
    return b && (_normCreatorKeyMob(b.circle) === nk || _normCreatorKeyMob(b.publisher) === nk);
  });
  const wl = (_wlData.physical || []).concat(_wlData.ebook || []).filter(function (b) {
    return b && (_normCreatorKeyMob(b.circle) === nk || _normCreatorKeyMob(b.publisher) === nk);
  });
  let body = "<div class='meta' style='margin-bottom:8px;'>已購 " + owned.length + " 本 · 待購 " + wl.length + " 本</div>";
  if (owned.length) {
    body += "<div class='flbl'>📚 已收同人作品</div>" + owned.slice(0, 60).map(function (b) {
      return "<div class='item' style='cursor:pointer;' onclick=\"openEditBookSheet('purchased','" + escAttr(b.book_key || b.title) + "')\">" +
        "<strong style='font-size:.84rem;'>" + esc(formatMobileDisplayTitle(b).text) + "</strong>" +
        "<div class='meta'>" + esc([normalizeMobileIsoDate(b.date) || b.date, b.location, isMobileSignedBook(b) ? "✍️ 簽名本" : ""].filter(Boolean).join(" · ")) + "</div></div>";
    }).join("");
  }
  if (wl.length) {
    body += "<div class='flbl' style='margin-top:10px;'>🛒 待購同人作品</div>" + wl.slice(0, 30).map(function (b) {
      return "<div class='item'><strong style='font-size:.84rem;'>" + esc(formatMobileDisplayTitle(b).text) + "</strong></div>";
    }).join("");
  }
  if (!owned.length && !wl.length) body += "<div class='meta'>目前尚無關聯書籍紀錄。</div>";
  openSheet("🎪 社團：" + cn, body);
}

function setMobileColFilter(f) {
  _colFilter = f || "all";
  _colFavGroup = "all";
  _mColLimit = 80;
  renderMobileCollection();
}

function setMobileColFavGroup(fg) {
  _colFavGroup = fg || "all";
  _mColLimit = 80;
  renderMobileCollection();
}

function _getAllVisibleSignaturesMob() {
  const list = [];
  (_pubSigsData || []).forEach(function (s) {
    if (s) list.push(Object.assign({ visibility: "public" }, s));
  });
  if (_privUnlocked && Array.isArray(_privSigMem)) {
    _privSigMem.forEach(function (s) {
      if (s) list.push(Object.assign({ visibility: "private" }, s));
    });
  }
  return list;
}

function _buildCreatorIndexMob() {
  const map = {};
  const aliasToKey = {};

  function ensureCreator(name) {
    const clean = String(name || "").trim();
    if (!clean) return null;
    if (typeof isCreatorRoleNoiseMob === "function" && isCreatorRoleNoiseMob(clean)) return null;
    if (typeof isIgnoredCreatorMob === "function" && isIgnoredCreatorMob(clean)) return null;
    const nk = _normCreatorKeyMob(clean);
    if (!nk) return null;
    const targetKey = aliasToKey[nk] || nk;
    if (!map[targetKey]) {
      map[targetKey] = {
        key: targetKey, name: clean, roles: [], aliases: [], circles: [],
        commercial: [], doujin: [], wishlist: [], signatures: [],
        links: {}, is_favorite: false, favorite_group: "",
        is_supporting: false, support_platforms: [],
        avatar_media: "", banner_media: "", rep_cover: "", rep_is_doujin: false, latest_date: ""
      };
    }
    aliasToKey[nk] = targetKey;
    return map[targetKey];
  }

  (_personsData || []).forEach(function (p) {
    if (!p || !p.display_name) return;
    const rec = ensureCreator(p.display_name);
    if (!rec) return;
    (p.roles || []).forEach(function (r) { if (r && rec.roles.indexOf(r) < 0) rec.roles.push(r); });
    (p.aliases || []).forEach(function (al) {
      const a = String(al || "").trim();
      if (!a) return;
      if (rec.aliases.indexOf(a) < 0) rec.aliases.push(a);
      const ank = _normCreatorKeyMob(a);
      if (ank) aliasToKey[ank] = rec.key;
    });
    if (p.links && typeof p.links === "object") rec.links = Object.assign({}, rec.links, p.links);
    if (p.is_favorite) rec.is_favorite = true;
    if (p.favorite_group) rec.favorite_group = String(p.favorite_group).trim();
    if (p.is_supporting) rec.is_supporting = true;
    if (Array.isArray(p.support_platforms) && p.support_platforms.length) rec.support_platforms = p.support_platforms.slice();
    if (p.avatar_media && /^https?:\/\//i.test(p.avatar_media)) rec.avatar_media = p.avatar_media;
    if (p.banner_media && /^https?:\/\//i.test(p.banner_media)) rec.banner_media = p.banner_media;
  });

  (_circlesData || []).forEach(function (c) {
    if (!c || !c.circle_name) return;
    const cname = String(c.circle_name).trim();
    const authors = Array.isArray(c.authors) ? c.authors : splitCreatorNamesMob(c.authors);
    authors.forEach(function (a) {
      const rec = ensureCreator(a);
      if (rec && rec.circles.indexOf(cname) < 0) rec.circles.push(cname);
    });
  });

  (_purData || []).forEach(function (b) {
    if (!b) return;
    const isDj = classifyMobileCat(b, getBookAttrs(b)) === "doujin" || !!b.circle;
    const names = splitCreatorNamesMob(b.author).concat(splitCreatorNamesMob(b.illustrator));
    const cov = String(b.cover_url || "").trim();
    const dt = normalizeMobileIsoDate(b.date);
    const seenBook = {};
    names.forEach(function (nm) {
      const rec = ensureCreator(nm);
      if (!rec || seenBook[rec.key]) return;
      seenBook[rec.key] = true;
      if (isDj) rec.doujin.push(b);
      else rec.commercial.push(b);
      if (dt && dt > rec.latest_date) rec.latest_date = dt;
      if (cov && (!rec.rep_cover || (!isDj && rec.rep_is_doujin))) {
        rec.rep_cover = cov;
        rec.rep_is_doujin = isDj;
      }
      if (b.circle && rec.circles.indexOf(b.circle) < 0) rec.circles.push(b.circle);
    });
  });

  (_wlData.physical || []).concat(_wlData.ebook || []).forEach(function (b) {
    if (!b) return;
    const names = splitCreatorNamesMob(b.author).concat(splitCreatorNamesMob(b.illustrator));
    const seenBook = {};
    names.forEach(function (nm) {
      const rec = ensureCreator(nm);
      if (!rec || seenBook[rec.key]) return;
      seenBook[rec.key] = true;
      rec.wishlist.push(b);
    });
  });

  _getAllVisibleSignaturesMob().forEach(function (s) {
    const names = splitCreatorNamesMob(s.signer);
    const seenSig = {};
    names.forEach(function (nm) {
      const rec = ensureCreator(nm);
      if (!rec || seenSig[rec.key]) return;
      seenSig[rec.key] = true;
      rec.signatures.push(s);
    });
  });

  return { map: map, aliasToKey: aliasToKey };
}

function toggleSigCreatorPhotoOptIn(signerName) {
  const nk = _normCreatorKeyMob(signerName);
  if (!nk) return;
  if (_sigPhotoOptIn[nk]) {
    delete _sigPhotoOptIn[nk];
    showToast("已關閉「" + signerName + "」的實拍圖快取顯示");
  } else {
    _sigPhotoOptIn[nk] = true;
    showToast("📸 已為「" + signerName + "」開啟公開簽名實拍圖快取");
  }
  try { localStorage.setItem(SIG_PHOTO_OPTIN_KEY, JSON.stringify(_sigPhotoOptIn)); } catch (_) {}
  renderMobileCollection();
}

function _findLinkedBookMob(linkedBookId) {
  const rid = String(linkedBookId || "").trim();
  if (!rid) return null;
  for (let i = 0; i < (_purData || []).length; i++) {
    const b = _purData[i];
    if (b && String(b.record_id || "").trim() === rid) return b;
  }
  return null;
}

function _findLinkedBookCoverMob(linkedBookId) {
  const b = _findLinkedBookMob(linkedBookId);
  return (b && b.cover_url) ? String(b.cover_url).trim() : "";
}

function _renderSignatureCardMob(s) {
  const isPriv = s.visibility === "private";
  const nk = _normCreatorKeyMob(s.signer);
  const photoOptIn = !isPriv && !!_sigPhotoOptIn[nk];
  const pubThumb = !isPriv ? String(s.thumb_url || s.photo_url || "").trim() : "";
  const linkedBookCover = (!pubThumb && _showCovers && s.linked_book_id)
    ? _findLinkedBookCoverMob(s.linked_book_id)
    : "";

  const badges = [];
  if (isPriv) badges.push("<span class='tag' style='background:rgba(217,119,6,.18);color:#d97706;'>🔒 私密</span>");
  if (s.item_type) badges.push("<span class='tag'>" + esc(s.item_type) + "</span>");
  if (s.sig_type) badges.push("<span class='tag'>" + esc(s.sig_type) + "</span>");
  if (s.dedication) badges.push("<span class='tag'>上款：" + esc(s.dedication) + "</span>");
  if (linkedBookCover) badges.push("<span class='tag badge-info'>📘 原書封面預覽</span>");

  const meta = [s.acquire_date, s.event_name, s.channel, s.storage_loc, s.condition].filter(Boolean).map(esc).join(" · ");
  const signerPills = renderCreatorPillsMob(s.signer, "✍️");

  let photoBlock = "";
  if (!isPriv && pubThumb) {
    if (photoOptIn) {
      photoBlock = "<div style='margin-top:8px;'>" +
        "<img data-sig-src='" + escAttr(pubThumb) + "' referrerpolicy='no-referrer' style='width:100%;max-height:180px;object-fit:contain;border-radius:10px;border:1px solid var(--m-border);' />" +
        "<div style='text-align:right;margin-top:4px;'><button type='button' class='btn btn-gray btn-sm' onclick=\"toggleSigCreatorPhotoOptIn('" + escAttr(s.signer || "") + "')\">🙈 隱藏實拍圖</button></div></div>";
    } else {
      photoBlock = "<div style='margin-top:7px;'><button type='button' class='btn btn-gray btn-sm' onclick=\"toggleSigCreatorPhotoOptIn('" + escAttr(s.signer || "") + "')\">📸 載入此創作者實拍圖</button></div>";
    }
  } else if (linkedBookCover) {
    const lb = _findLinkedBookMob(s.linked_book_id);
    const lbSens = _mSafeMode && lb && isMobileSensitive(lb, classifyMobileCat(lb, getBookAttrs(lb)));
    photoBlock = "<div class='row' style='margin-top:8px;gap:10px;align-items:center;'>" +
      "<div class='m-wl-thumb" + (lbSens ? " blur" : "") + "' style='width:50px;height:72px;'>" +
      "<img data-sig-src='" + escAttr(linkedBookCover) + "' referrerpolicy='no-referrer' alt='' />" +
      "<span>📘</span></div>" +
      "<div class='meta' style='flex:1;'>📘 原書封面預覽（待補實拍照片；日後於電腦端補上傳實拍後自動切換）</div>" +
      "</div>";
  }

  return "<div class='sig-card" + (isPriv ? " priv" : "") + "'>" +
    "<div style='display:flex;gap:5px;flex-wrap:wrap;margin-bottom:5px;'>" + badges.join("") + "</div>" +
    "<div style='font-weight:800;font-size:.94rem;word-break:break-word;'>" + esc(s.item_title || "未命名簽名品") + "</div>" +
    (signerPills ? "<div style='margin-top:5px;display:flex;flex-wrap:wrap;gap:4px;'>" + signerPills + "</div>" : "") +
    (meta ? "<div class='meta' style='margin-top:5px;'>" + meta + "</div>" : "") +
    (s.note ? "<div class='meta' style='margin-top:4px;font-style:italic;'>📝 " + esc(s.note) + "</div>" : "") +
    photoBlock +
    "</div>";
}

function renderMobileCollection() {
  const host = document.getElementById("mcol-list");
  const chipsEl = document.getElementById("mcol-filter-bar");
  const sumEl = document.getElementById("mcol-summary");
  if (!host) return;
  updatePrivacyUiBadges();

  const kw = String((document.getElementById("mcol-q") || {}).value || "").trim();

  if (_colSub === "creators") {
    const idxObj = _buildCreatorIndexMob();
    const allCreators = Object.keys(idxObj.map).map(function (k) { return idxObj.map[k]; });
    const favCnt = allCreators.filter(function (c) { return c.is_favorite; }).length;
    const supCnt = allCreators.filter(function (c) { return c.is_supporting; }).length;

    if (chipsEl) {
      let fHtml = [
        ["all", "全部 (" + allCreators.length + ")"],
        ["favorite", "❤️ 最愛 (" + favCnt + ")"],
        ["supporting", "✦ 贊助中 (" + supCnt + ")"],
        ["signed", "✍️ 有簽名"],
        ["cross", "🌐 商業＋同人"]
      ].map(function (p) {
        return "<button type='button' class='chip " + (_colFilter === p[0] ? "on" : "") + "' onclick=\"setMobileColFilter('" + p[0] + "')\">" + p[1] + "</button>";
      }).join("");
      if (_colFilter === "favorite") {
        const fgMap = {};
        allCreators.forEach(function (c) { if (c.is_favorite && c.favorite_group) fgMap[c.favorite_group] = (fgMap[c.favorite_group] || 0) + 1; });
        const fgs = Object.keys(fgMap);
        if (fgs.length) {
          fHtml += "<div style='width:100%;display:flex;gap:5px;overflow-x:auto;padding-top:4px;'>" +
            "<button type='button' class='chip " + (_colFavGroup === "all" ? "on" : "") + "' onclick=\"setMobileColFavGroup('all')\">全部最愛</button>" +
            fgs.map(function (fg) {
              return "<button type='button' class='chip " + (_colFavGroup === fg ? "on" : "") + "' onclick=\"setMobileColFavGroup('" + escAttr(fg) + "')\">" + esc(fg) + " (" + fgMap[fg] + ")</button>";
            }).join("") + "</div>";
        }
      }
      chipsEl.innerHTML = fHtml;
    }

    let arr = allCreators.filter(function (c) {
      if (_colFilter === "favorite") {
        if (!c.is_favorite) return false;
        if (_colFavGroup !== "all" && c.favorite_group !== _colFavGroup) return false;
      }
      if (_colFilter === "supporting" && !c.is_supporting) return false;
      if (_colFilter === "signed" && !c.signatures.length) return false;
      if (_colFilter === "cross" && !(c.commercial.length > 0 && (c.doujin.length > 0 || c.circles.length > 0))) return false;
      if (kw) {
        const hay = [c.name, c.favorite_group].concat(c.aliases, c.circles, c.roles).join(" ");
        if (!localFuzzyHit(kw, hay, "")) return false;
      }
      return true;
    });

    arr.sort(function (a, b) {
      const wa = (a.is_favorite ? 2 : 0) + (a.is_supporting ? 1 : 0);
      const wb = (b.is_favorite ? 2 : 0) + (b.is_supporting ? 1 : 0);
      if (wb !== wa) return wb - wa;
      const sa = a.signatures.length * 10 + a.commercial.length + a.doujin.length;
      const sb = b.signatures.length * 10 + b.commercial.length + b.doujin.length;
      return sb - sa || a.name.localeCompare(b.name, "zh-Hant");
    });

    if (sumEl) {
      sumEl.textContent = "共 " + arr.length + " 位創作者" + (_privUnlocked ? "（已合併 " + _privSigMem.length + " 筆私密簽名）" : "（🛡️ 公開模式）");
    }

    if (!arr.length) {
      host.innerHTML = "<div class='card meta' style='text-align:center;padding:22px 12px;'>找不到符合條件的創作者紀錄。</div>";
      setupMobileAutoLoad("mob_collection", null, function () {});
      return;
    }

    const plats = _getMobPlatforms();
    const platMap = {};
    plats.forEach(function (pl) { platMap[pl.key] = pl; });
    const supCls = _mSponsorBadgeStyle === "violet" ? "msup-violet" : (_mSponsorBadgeStyle === "emerald" ? "msup-emerald" : "msup-royal");
    const supIco = _mSponsorBadgeStyle === "violet" ? "👑" : (_mSponsorBadgeStyle === "emerald" ? "🛡️" : "✦");

    let cHtml = arr.slice(0, _mColLimit).map(function (c) {
      const avUrl = c.avatar_media || (_showCovers ? c.rep_cover : "");
      const bnUrl = c.banner_media || (_showCovers ? c.rep_cover : "");
      const blur = (_mSafeMode || !_privUnlocked) && c.rep_is_doujin && !c.banner_media;
      const bgStyle = bnUrl ? "background-image:url('" + escAttr(bnUrl) + "');" : "";
      const bgCls = "mposter-bg" + (bnUrl ? "" : " fallback") + (blur ? " mposter-blur" : "");

      const tags = [];
      if (c.is_favorite) {
        tags.push("<span class='mfav-pill'>❤️ " + esc(c.favorite_group || "最愛") + "</span>");
      }
      if (c.is_supporting) {
        const dots = (c.support_platforms || []).map(function (pk) {
          const pl = platMap[pk];
          if (!pl) return "";
          const u = pk === "x" ? (c.links.x || c.links.twitter || "") : (c.links[pk] || "");
          const ic = _M_PLAT_ICONS[pk] || "•";
          if (u) {
            return "<a class='msup-dot' href='" + escAttr(u) + "' target='_blank' rel='noopener' onclick='event.stopPropagation()' style='background:" + pl.color + ";'>" + ic + "</a>";
          }
          return "<span class='msup-dot' style='background:" + pl.color + ";'>" + ic + "</span>";
        }).join("");
        tags.push("<span class='msup-pill " + supCls + "' onclick='event.stopPropagation()'>" + supIco + " 贊助中" + dots + "</span>");
      }
      let pCnt = 0;
      plats.forEach(function (pl) {
        const u = pl.key === "x" ? (c.links.x || c.links.twitter || "") : (c.links[pl.key] || "");
        if (u && pCnt < 2) {
          pCnt++;
          tags.push("<a class='mplat-pill' href='" + escAttr(u) + "' target='_blank' rel='noopener' onclick='event.stopPropagation()' style='background:" + pl.color + ";'>" + esc(pl.label) + " ↗</a>");
        }
      });

      const stats = [];
      if (c.commercial.length) stats.push("📘 商業 " + c.commercial.length);
      if (c.doujin.length) stats.push("🎨 同人 " + c.doujin.length);
      if (c.signatures.length) stats.push("✍️ 簽名 " + c.signatures.length);
      if (c.wishlist.length) stats.push("🛒 待購 " + c.wishlist.length);

      return "<div class='mposter" + (c.is_favorite ? " fav" : "") + "' onclick=\"openCreatorSheet('" + escAttr(c.name) + "')\">" +
        "<div class='" + bgCls + "'" + (bgStyle ? " style=\"" + bgStyle + "\"" : "") + "></div>" +
        "<div class='mposter-scrim'></div>" +
        "<div class='mposter-in'>" +
          "<div class='mposter-av'>" +
            (avUrl ? "<img data-sig-src='" + escAttr(avUrl) + "' referrerpolicy='no-referrer' loading='lazy' class='" + (blur ? "mposter-blur" : "") + "' onerror=\"this.style.display='none'\" />" : esc(String(c.name || "？").slice(0, 1))) +
          "</div>" +
          "<div class='mposter-bd'>" +
            (tags.length ? "<div class='mposter-tags'>" + tags.join("") + "</div>" : "") +
            "<div class='mposter-nm'>" + esc(c.name) + (c.roles.length ? " <span style='font-size:.7rem;opacity:.82;font-weight:600;'>" + esc(c.roles.slice(0, 2).join("・")) + "</span>" : "") + "</div>" +
            "<div class='mposter-sub'>" + (c.latest_date ? esc(c.latest_date) + " · " : "") + (stats.join(" ｜ ") || "查看作品 ›") + "</div>" +
          "</div>" +
        "</div></div>";
    }).join("");
    if (arr.length > _mColLimit) {
      cHtml += "<button type='button' id='mcol-more-btn' class='btn btn-gray' style='width:100%;margin-top:8px;' onclick='_mColLimit+=80;renderMobileCollection()'>➕ 往下滑自動展開創作者（剩餘 " + (arr.length - _mColLimit) + "）</button>";
    }
    host.innerHTML = cHtml;
    host.querySelectorAll("img[data-sig-src]").forEach(function (img) {
      const u = img.getAttribute("data-sig-src");
      if (u && typeof loadCoverIntoImg === "function") loadCoverIntoImg(img, u);
    });
    setupMobileAutoLoad("mob_collection", document.getElementById("mcol-more-btn"), function () {
      _mColLimit += 80;
      renderMobileCollection();
    });
    return;
  }

  if (_colSub === "circles") {
    if (chipsEl) {
      chipsEl.innerHTML = [["all", "全部社團"], ["owned", "📚 有已購作品"], ["notify", "🔔 新刊白名單"]].map(function (p) {
        return "<button type='button' class='chip " + (_colFilter === p[0] ? "on" : "") + "' onclick=\"setMobileColFilter('" + p[0] + "')\">" + p[1] + "</button>";
      }).join("");
    }
    const ownedByCircle = {};
    (_purData || []).forEach(function (b) {
      if (!b || !b.circle) return;
      const ck = _normCreatorKeyMob(b.circle);
      if (!ck) return;
      ownedByCircle[ck] = (ownedByCircle[ck] || 0) + 1;
    });
    const seenC = {};
    const cList = [];
    (_circlesData || []).forEach(function (c) {
      const nm = String((c && c.circle_name) || "").trim();
      if (!nm) return;
      const ck = _normCreatorKeyMob(nm);
      if (seenC[ck]) return;
      seenC[ck] = true;
      const auths = Array.isArray(c.authors) ? c.authors : splitCreatorNamesMob(c.authors);
      cList.push({ name: nm, authors: auths, owned: ownedByCircle[ck] || 0, notify: !!c.notify_new_releases });
    });
    (_purData || []).forEach(function (b) {
      if (!b || !b.circle) return;
      const nm = String(b.circle).trim();
      const ck = _normCreatorKeyMob(nm);
      if (!ck || seenC[ck]) return;
      seenC[ck] = true;
      cList.push({ name: nm, authors: splitCreatorNamesMob(b.illustrator || b.author), owned: ownedByCircle[ck] || 0, notify: false });
    });
    const filteredC = cList.filter(function (c) {
      if (_colFilter === "owned" && c.owned <= 0) return false;
      if (_colFilter === "notify" && !c.notify) return false;
      if (kw) {
        const hay = [c.name].concat(c.authors).join(" ");
        if (!localFuzzyHit(kw, hay, "")) return false;
      }
      return true;
    }).sort(function (a, b) {
      return b.owned - a.owned || a.name.localeCompare(b.name, "zh-Hant");
    });
    if (sumEl) {
      const totalOwnedDj = filteredC.reduce(function (acc, c) { return acc + c.owned; }, 0);
      sumEl.textContent = "共 " + filteredC.length + " 個同人社團 · 關聯已購 " + totalOwnedDj + " 冊";
    }
    if (!filteredC.length) {
      host.innerHTML = "<div class='card meta' style='text-align:center;padding:22px 12px;'>找不到符合條件的同人社團。</div>";
      setupMobileAutoLoad("mob_collection", null, function () {});
      return;
    }
    let cirHtml = filteredC.slice(0, _mColLimit).map(function (c) {
      const badges = [];
      badges.push("<span class='tag'>📚 已購 " + c.owned + " 冊</span>");
      if (c.notify) badges.push("<span class='tag badge-info'>🔔 新刊偵測</span>");
      return "<div class='card' style='cursor:pointer;' onclick=\"openMobileCircleSheet('" + escAttr(c.name) + "')\">" +
        "<div class='row' style='justify-content:space-between;'><strong>🎪 " + esc(c.name) + "</strong><span class='meta'>查看作品 ›</span></div>" +
        (c.authors.length ? "<div class='meta' style='margin-top:3px;'>🎨 關聯繪師：" + esc(c.authors.slice(0, 4).join("、")) + "</div>" : "") +
        "<div style='display:flex;gap:5px;flex-wrap:wrap;margin-top:7px;'>" + badges.join("") + "</div></div>";
    }).join("");
    if (filteredC.length > _mColLimit) {
      cirHtml += "<button type='button' id='mcol-more-btn' class='btn btn-gray' style='width:100%;margin-top:8px;' onclick='_mColLimit+=80;renderMobileCollection()'>➕ 往下滑自動展開社團（剩餘 " + (filteredC.length - _mColLimit) + "）</button>";
    }
    host.innerHTML = cirHtml;
    setupMobileAutoLoad("mob_collection", document.getElementById("mcol-more-btn"), function () {
      _mColLimit += 80;
      renderMobileCollection();
    });
    return;
  }

  // ✍️ 簽名收藏子頁
  if (chipsEl) {
    const fList = [["all", "全部簽名"], ["親筆簽名", "親筆簽名"], ["簽繪", "簽繪"], ["書籍", "書籍"], ["色紙", "色紙"]];
    if (_privUnlocked) fList.push(["private", "🔒 僅私密"]);
    chipsEl.innerHTML = fList.map(function (p) {
      return "<button type='button' class='chip " + (_colFilter === p[0] ? "on" : "") + "' onclick=\"setMobileColFilter('" + escAttr(p[0]) + "')\">" + p[1] + "</button>";
    }).join("");
  }

  const sigs = _getAllVisibleSignaturesMob().filter(function (s) {
    if (_colFilter === "private" && s.visibility !== "private") return false;
    if (_colFilter !== "all" && _colFilter !== "private") {
      if (((s.sig_type || "") + " " + (s.item_type || "")).indexOf(_colFilter) < 0) return false;
    }
    if (kw) {
      const hay = [s.item_title, s.signer, s.signer_role, s.event_name, s.channel, s.note, s.dedication].join(" ");
      if (!localFuzzyHit(kw, hay, "")) return false;
    }
    return true;
  });

  if (sumEl) {
    sumEl.textContent = "顯示 " + sigs.length + " 筆簽名" + (_privUnlocked ? "（含私密 " + _privSigMem.length + " 筆，僅存記憶體）" : "（🛡️ 公開模式，點右側按鈕可輸入 PIN 解鎖私密）");
  }

  if (!sigs.length) {
    host.innerHTML = "<div class='card meta' style='text-align:center;padding:22px 12px;'>" +
      (_privUnlocked ? "目前沒有符合條件的簽名收藏紀錄。" : "目前沒有公開簽名紀錄；若要查看私密簽名，請點「🛡️ 公開」輸入 PIN 碼解鎖。") + "</div>";
    setupMobileAutoLoad("mob_collection", null, function () {});
    return;
  }

  let sigHtml = sigs.slice(0, _mColLimit).map(function (s) { return _renderSignatureCardMob(s); }).join("");
  if (sigs.length > _mColLimit) {
    sigHtml += "<button type='button' id='mcol-more-btn' class='btn btn-gray' style='width:100%;margin-top:8px;' onclick='_mColLimit+=80;renderMobileCollection()'>➕ 往下滑自動展開簽名（剩餘 " + (sigs.length - _mColLimit) + "）</button>";
  }
  host.innerHTML = sigHtml;
  setupMobileAutoLoad("mob_collection", document.getElementById("mcol-more-btn"), function () {
    _mColLimit += 80;
    renderMobileCollection();
  });
  host.querySelectorAll("img[data-sig-src]").forEach(function (imgEl) {
    const u = imgEl.getAttribute("data-sig-src");
    if (u) loadCoverIntoImg(imgEl, u);
  });
}

function openCreatorSheet(creatorName) {
  const clean = String(creatorName || "").trim();
  if (!clean) return;
  const idxObj = _buildCreatorIndexMob();
  const nk = _normCreatorKeyMob(clean);
  const c = idxObj.map[idxObj.aliasToKey[nk] || nk];
  if (!c) {
    openSheet("👤 " + clean, "<div class='meta' style='padding:14px 0;text-align:center;'>目前書庫與簽名收藏中查無此創作者的關聯紀錄。</div>");
    return;
  }

  let body = "";
  if (c.roles.length || c.aliases.length || c.circles.length) {
    body += "<div class='card' style='padding:10px 12px;'>";
    if (c.roles.length) body += "<div style='margin-bottom:4px;display:flex;gap:4px;flex-wrap:wrap;'>" + c.roles.map(function (r) { return "<span class='tag'>" + esc(r) + "</span>"; }).join("") + "</div>";
    if (c.aliases.length) body += "<div class='meta'>別名：" + esc(c.aliases.join("、")) + "</div>";
    if (c.circles.length) body += "<div class='meta' style='margin-top:3px;'>🎪 關聯社團：" + esc(c.circles.join("、")) + "</div>";
    body += "</div>";
  }

  body += "<div class='stat-grid' style='margin-bottom:12px;'>" +
    "<div class='stat-tile'><div class='stat-val'>" + c.commercial.length + "</div><div class='stat-lbl'>📘 商業書</div></div>" +
    "<div class='stat-tile'><div class='stat-val'>" + c.doujin.length + "</div><div class='stat-lbl'>🎨 同人誌</div></div>" +
    "<div class='stat-tile'><div class='stat-val'>" + c.signatures.length + "</div><div class='stat-lbl'>✍️ 簽名收藏</div></div>" +
    "</div>";

  if (c.signatures.length) {
    body += "<div style='font-weight:800;font-size:.82rem;margin:8px 2px;'>✍️ 簽名收藏（" + c.signatures.length + "）</div>";
    c.signatures.forEach(function (s) { body += _renderSignatureCardMob(s); });
  } else if (!_privUnlocked && _hasPrivatePin) {
    body += "<div class='card' style='padding:9px 12px;'><div class='row' style='justify-content:space-between;align-items:center;'>" +
      "<span class='meta'>尚無公開簽名（可解鎖私密檢查是否收過）</span>" +
      "<button type='button' class='btn btn-amber btn-sm' onclick='toggleMobilePrivacy()'>🔓 PIN 解鎖</button></div></div>";
  }

  if (c.commercial.length) {
    body += "<div style='font-weight:800;font-size:.82rem;margin:8px 2px;'>📘 已購商業書（" + c.commercial.length + "）</div><div class='card' style='padding:8px 12px;'>" +
      c.commercial.slice(0, 25).map(function (b) {
        return "<div style='padding:5px 0;border-bottom:1px solid var(--m-border);font-size:.82rem;'>" + esc(formatMobileDisplayTitle(b).text) +
          (b.publisher ? " <span class='meta'>(" + esc(b.publisher) + ")</span>" : "") + "</div>";
      }).join("") + "</div>";
  }

  if (c.doujin.length) {
    body += "<div style='font-weight:800;font-size:.82rem;margin:8px 2px;'>🎨 已購同人誌（" + c.doujin.length + "）</div><div class='card' style='padding:8px 12px;'>" +
      c.doujin.slice(0, 25).map(function (b) {
        return "<div style='padding:5px 0;border-bottom:1px solid var(--m-border);font-size:.82rem;'>" + esc(formatMobileDisplayTitle(b).text) +
          (b.circle ? " <span class='meta'>[" + esc(b.circle) + "]</span>" : "") + "</div>";
      }).join("") + "</div>";
  }

  if (c.wishlist.length) {
    body += "<div style='font-weight:800;font-size:.82rem;margin:8px 2px;'>🛒 待購清單（" + c.wishlist.length + "）</div><div class='card' style='padding:8px 12px;'>" +
      c.wishlist.slice(0, 15).map(function (b) {
        return "<div style='padding:5px 0;border-bottom:1px solid var(--m-border);font-size:.82rem;'>" + esc(formatMobileDisplayTitle(b).text) + "</div>";
      }).join("") + "</div>";
  }

  openSheet("👤 " + c.name, body);
  const sb = document.getElementById("m-sheet-body");
  if (sb) {
    sb.querySelectorAll("img[data-sig-src]").forEach(function (imgEl) {
      const u = imgEl.getAttribute("data-sig-src");
      if (u) loadCoverIntoImg(imgEl, u);
    });
  }
}
