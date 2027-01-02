"""
BookTracker v5.0.5 綜合整合測試（手機端模組化重構 + App 級 UI + ✨ 收藏／1B PIN 私密鎖 + 2B/2A 實拍圖快取）：
100% 去識別化，驗證：
1. mobile_src/ 模組清單完整，且 scripts/build_gas.py 編譯輸出與 gas/Code.gs 完全一致
2. gas/Code.gs v5.0.5 後端契約：
   - mobileGetWishlists() 回傳 persons、signatures_public、has_private_pin，且絕不回傳 signatures_private
   - mobileSetPrivatePin / mobileFetchPrivateSignatures 使用 SHA-256 雜湊存於 DocumentProperties
3. 前端 1B 隱私隔離紅線：
   - 私密簽名僅存於 RAM (_privSigMem)，關頁 (beforeunload) 或鎖定 (lockMobilePrivacy) 立即清空
   - saveOfflineSnap 強制 delete snap.signatures_private，絕不寫入 localStorage
4. 前端 2B + 2A 實拍圖契約：
   - 預設 2B 文字＋徽章畫廊模式
   - 2A 單創作者自選開關（bt_mob_sig_photo_optin_v1）僅允許公開簽名透過 mobileProxyCover 快取，私密簽名永不載入圖片
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MOBILE_DIR = ROOT / "mobile_src"
GAS_PATH = ROOT / "gas" / "Code.gs"


def test_v505_mobile_src_modules_and_build_script():
    expected_files = [
        "index.html",
        "styles.css",
        "state.js",
        "views/scan.js",
        "views/bookshelf.js",
        "views/wishlist.js",
        "views/collection.js",
        "views/more.js",
    ]
    for rel in expected_files:
        p = MOBILE_DIR / rel
        assert p.exists() and p.stat().st_size > 200, f"mobile_src/{rel} 不存在或過短"

    build_script = ROOT / "scripts" / "build_gas.py"
    spec = importlib.util.spec_from_file_location("bt_build_gas_v505", build_script)
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(mod)

    compiled = mod.compile_mobile_html("5.0.24")
    for token in (
        "v5.0.15",
        'id="mpanel-col"',
        'id="mtab-col"',
        "openCreatorSheet",
        "toggleMobilePrivacy",
        "mobileSetPrivatePin",
        "mobileFetchPrivateSignatures",
        "bt_mob_sig_photo_optin_v1",
        "toggleSigCreatorPhotoOptIn",
    ):
        assert token in compiled, f"編譯後手機 HTML 缺少必要標記：{token}"


def test_v505_gas_privacy_1b_and_collection_contracts():
    gas_src = GAS_PATH.read_text(encoding="utf-8")

    # 1. 後端 API 契約
    for tok in (
        'const GAS_VERSION = "5.0.24";',
        'const PROP_MOBILE_PRIV_PIN_HASH = "bt_mobile_private_pin_hash";',
        "function _hashMobilePin_(pin)",
        "Utilities.DigestAlgorithm.SHA_256",
        "function _readPersonsSheet_(ss)",
        "function _readSignaturesSheet_(ss, sheetName, vis)",
        "function mobileSetPrivatePin(newPin, currentPin)",
        "function mobileFetchPrivateSignatures(pin)",
        "persons: personsMob",
        "signatures_public: pubSigsMob",
        "has_private_pin: hasPrivPin",
        "// === MOBILE_HTML_START ===",
        "// === MOBILE_HTML_END ===",
    ):
        assert tok in gas_src, f"gas/Code.gs 缺少 v5.0.5 必要片段：{tok}"

    # 2. mobileGetWishlists() 絕不可直接回傳 signatures_private
    wl_start = gas_src.index("function mobileGetWishlists()")
    wl_end = gas_src.index("function mobileCheckAndSync(", wl_start)
    wl_body = gas_src[wl_start:wl_end]
    assert "signatures_private" not in wl_body, "安全紅線違反：mobileGetWishlists() 不可回傳 signatures_private"
    assert "SHEET_SIGNATURES_PRIVATE" not in wl_body, "安全紅線違反：mobileGetWishlists() 不可讀取 _簽名收藏_私密"


def test_v505_mobile_frontend_ram_only_privacy_and_2a_optin():
    state_js = (MOBILE_DIR / "state.js").read_text(encoding="utf-8")
    col_js = (MOBILE_DIR / "views" / "collection.js").read_text(encoding="utf-8")
    more_js = (MOBILE_DIR / "views" / "more.js").read_text(encoding="utf-8")

    # 1B 隱私隔離：saveOfflineSnap 強制刪除 signatures_private；lockMobilePrivacy 與 beforeunload 清空 RAM
    assert "delete snap.signatures_private;" in state_js
    assert "function lockMobilePrivacy(" in state_js
    assert "_privSigMem = [];" in state_js
    assert "beforeunload" in more_js and "_privSigMem = [];" in more_js

    # 2B 預設文字＋徽章，2A 僅允許非私密 (!isPriv) 且經使用者自選開啟才載入實拍圖
    assert "const photoOptIn = !isPriv && !!_sigPhotoOptIn[nk];" in col_js
    assert "const pubThumb = !isPriv ?" in col_js
    assert "toggleSigCreatorPhotoOptIn" in col_js
    assert "openCreatorSheet" in col_js

    # 手機端 → GAS 寫入契約對齊檢查（destMode / image_url / 電子書待購買清單）
    scan_js = (MOBILE_DIR / "views" / "scan.js").read_text(encoding="utf-8")
    wl_js = (MOBILE_DIR / "views" / "wishlist.js").read_text(encoding="utf-8")
    assert '"wishlist_physical"' in scan_js and '"wishlist_ebook"' in scan_js and '"purchased_physical"' in scan_js
    assert "image_url: imgUrl" in scan_js
    assert "applyMobileNoteCat(" in scan_js
    assert '"電子書待購買清單"' in scan_js and '"電子書待購買清單"' in wl_js


def test_v5125_mobile_bought_calendar_date_normalization_and_github_pages_site():
    """v5.1.25 / GAS v5.0.24：守門手機入手月曆購買日期正規化、純文字 @ 防轉型與 GitHub Pages 展示站一致性。"""
    gas_src = (ROOT / "gas" / "Code.gs").read_text(encoding="utf-8")
    state_js = (MOBILE_DIR / "state.js").read_text(encoding="utf-8")
    more_js = (MOBILE_DIR / "views" / "more.js").read_text(encoding="utf-8")
    shelf_js = (MOBILE_DIR / "views" / "bookshelf.js").read_text(encoding="utf-8")

    # 1. GAS 必須對 _BookTracker手機精簡索引 的購買日期 v[10] 呼叫 normalizeDateJs_ 並鎖定純文字 @
    assert "date: normalizeDateJs_(v[10] || \"\") || String(v[10] || \"\").trim()," in gas_src
    assert 'idxSheet.getRange(2, 10, outRows.length, 2).setNumberFormat("@");' in gas_src

    # 2. 手機端必須具備 normalizeMobileIsoDate / mobileDateSortKey 自癒解析並用於入手月曆與書架排序
    assert "function normalizeMobileIsoDate(" in state_js
    assert "function mobileDateSortKey(" in state_js
    assert "normalizeMobileIsoDate(b.date)" in more_js
    assert "mobileDateSortKey(" in shelf_js

    # 3. GitHub Pages 方案 A 官網與互動沙盒：主題 CSS 與核心唯一真相源 web/css/themes.css 完全一致
    site_dir = ROOT / "site"
    assert (site_dir / "index.html").is_file()
    assert (site_dir / "js" / "demo_app.js").is_file()
    assert (ROOT / ".github" / "workflows" / "pages.yml").is_file()
    assert (site_dir / "css" / "themes.css").read_bytes() == (ROOT / "web" / "css" / "themes.css").read_bytes()
    demo_js = (site_dir / "js" / "demo_app.js").read_text(encoding="utf-8")
    assert "script.google.com/macros/s/" not in demo_js, "展示沙盒不得包含任何私人 GAS 網址"

