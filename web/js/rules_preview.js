/**
 * BookTracker 統一規則引擎即時試算與檢視器（web/js/rules_preview.js，v4.14.0）
 */
(function () {
  if (window.__btRulesPreviewInit) return;
  window.__btRulesPreviewInit = true;

  function _esc(s) {
    return String(s || "").replace(/[&<>"']/g, (c) => ({
      "&": "&amp;",
      "<": "&lt;",
      ">": "&gt;",
      '"': "&quot;",
      "'": "&#39;",
    }[c]));
  }

  function mountRulesPreview() {
    const tabSettings = document.getElementById("tab-settings");
    if (!tabSettings || document.getElementById("bt-v414-rules-preview-card")) return;

    const card = document.createElement("div");
    card.id = "bt-v414-rules-preview-card";
    card.className = "card";
    card.style.marginTop = "14px";
    card.innerHTML = `
      <div style="display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:8px;margin-bottom:10px;">
        <h3 style="margin:0;font-size:1.02rem;">📐 統一規則引擎即時試算器（RuleEngine Manifest 預覽）</h3>
        <span id="rp-manifest-hash" class="badge" style="font-size:0.78rem;">載入中...</span>
      </div>
      <div class="toolbar" style="margin-bottom:10px;flex-wrap:wrap;gap:8px;">
        <input type="text" id="rp-in-title" placeholder="輸入書名（例：星光物語 外傳 (01) 首刷限定版）" style="min-width:260px;flex:1;" />
        <input type="text" id="rp-in-pub" placeholder="出版社（例：東立 / 青文）" style="width:150px;" />
        <input type="text" id="rp-in-circle" placeholder="社團（可留空）" style="width:150px;" />
        <input type="text" id="rp-in-author" placeholder="作者／繪師" style="width:150px;" />
        <button type="button" id="btn-rp-eval" class="btn btn-sm btn-primary">🧪 立即試算規則</button>
      </div>
      <div id="rp-eval-output" style="display:none;padding:10px 12px;border-radius:10px;border:1px solid var(--border);background:var(--panel-2);font-size:0.84rem;line-height:1.6;"></div>
    `;
    tabSettings.appendChild(card);

    fetch("/api/rules/manifest")
      .then((r) => r.json())
      .then((d) => {
        const hEl = document.getElementById("rp-manifest-hash");
        if (hEl && d && d.ok) {
          hEl.textContent = `Manifest #${d.manifest_hash || "—"}`;
        }
      })
      .catch(() => {});

    const runEval = async () => {
      const outEl = document.getElementById("rp-eval-output");
      if (!outEl) return;
      outEl.style.display = "block";
      outEl.textContent = "⏳ 試算中...";
      try {
        const resp = await fetch("/api/rules/evaluate", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            title: document.getElementById("rp-in-title").value.trim(),
            publisher: document.getElementById("rp-in-pub").value.trim(),
            circle: document.getElementById("rp-in-circle").value.trim(),
            author: document.getElementById("rp-in-author").value.trim(),
          }),
        });
        const data = await resp.json();
        if (!data.ok) throw new Error(data.error || "試算失敗");
        const r = data.result || {};
        const t = r.title || {};
        outEl.innerHTML = `
          <div><strong>系列名：</strong>${_esc(t.series_name || "—")} ｜ <strong>集數：</strong>${_esc(t.volume_label || "—")} ｜ <strong>版本：</strong>${_esc(t.edition || "普通版")} ｜ <strong>完結卷：</strong>${t.is_final_volume ? "✅ 是" : "否"}</div>
          <div><strong>外傳／衍生判定：</strong>${_esc(r.relation_label || "本篇")}（<code>${_esc(r.relation_type || "main")}</code>） ｜ <strong>判定類型：</strong>${r.is_doujin ? "🎨 同人社團" : (r.is_commercial_imprint ? "🏢 商業書系歸位" : "📚 一般商業書")}</div>
          <div><strong>作者：</strong>${_esc(r.author || "—")} ｜ <strong>繪師：</strong>${_esc(r.illustrator || "—")} ｜ <strong>預定分流：</strong><strong>${r.target_sheet === "ebook" ? "📱 電子書待購" : "📦 實體書待購"}</strong>（${_esc(r.target_source || "")}）</div>
        `;
      } catch (err) {
        outEl.innerHTML = `<span style="color:#ef4444;">❌ ${_esc(err.message)}</span>`;
      }
    };

    document.getElementById("btn-rp-eval").addEventListener("click", runEval);
  }

  window.BTRulesPreview = { mountRulesPreview };

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", mountRulesPreview);
  } else {
    mountRulesPreview();
  }
})();
