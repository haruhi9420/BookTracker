"""
BookTracker 統一主題生成 ＋ Mobile Source -> gas/Code.gs 編譯腳本（v5.1.16+）。

職責（單一真相源同步）：
1. 由唯一配色真相源 `core/rules/themes.py` 自動產出：
   - 桌機統一配色檔 `web/css/themes.css`
   - 手機端 `mobile_src/styles.css` 內的 /* === THEMES_START === */ ... /* === THEMES_END === */ 區段
2. 將模組化的 `mobile_src/`（index.html + styles.css + state.js + views/*.js）
   自動編譯並寫入 `gas/Code.gs` 內的 `buildMobileScannerHtml_()` 區段：
   // === MOBILE_HTML_START === ... // === MOBILE_HTML_END ===

用法：
  python scripts/build_gas.py          # 同步主題 CSS 並編譯寫回 gas/Code.gs
  python scripts/build_gas.py --check  # 僅檢查 web/css/themes.css、mobile_src/styles.css 與 gas/Code.gs 是否 100% 同步
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.rules.themes import render_desktop_themes_css, render_mobile_themes_css
from core.rules.title import render_book_rules_js

MOBILE_DIR = ROOT / "mobile_src"
MOBILE_CSS_PATH = MOBILE_DIR / "styles.css"
MOBILE_STATE_JS_PATH = MOBILE_DIR / "state.js"
DESKTOP_THEMES_CSS_PATH = ROOT / "web" / "css" / "themes.css"
DESKTOP_BOOK_RULES_JS_PATH = ROOT / "web" / "js" / "book_rules.js"
GAS_PATH = ROOT / "gas" / "Code.gs"

JS_ORDER = [
    "state.js",
    "views/scan.js",
    "views/bookshelf.js",
    "views/wishlist.js",
    "views/collection.js",
    "views/more.js",
]

START_MARKER = "// === MOBILE_HTML_START ==="
END_MARKER = "// === MOBILE_HTML_END ==="
THEMES_START_MARKER = "/* === THEMES_START === */"
THEMES_END_MARKER = "/* === THEMES_END === */"
BOOK_RULES_START_MARKER = "// === BOOK_RULES_START ==="
BOOK_RULES_END_MARKER = "// === BOOK_RULES_END ==="


def render_updated_mobile_css(css_text: str) -> str:
    """以 core/rules/themes.py 唯一真相源更新 mobile_src/styles.css 內的 THEMES 區段。"""
    if THEMES_START_MARKER not in css_text or THEMES_END_MARKER not in css_text:
        raise RuntimeError(f"mobile_src/styles.css 缺少標記 {THEMES_START_MARKER} 或 {THEMES_END_MARKER}")
    block = f"{THEMES_START_MARKER}\n{render_mobile_themes_css()}\n{THEMES_END_MARKER}"
    pattern = re.compile(re.escape(THEMES_START_MARKER) + r"[\s\S]*?" + re.escape(THEMES_END_MARKER))
    updated, count = pattern.subn(lambda _: block, css_text, count=1)
    if count != 1:
        raise RuntimeError("替換 mobile_src/styles.css THEMES 區段失敗")
    return updated


def render_updated_mobile_state_js(state_js_text: str) -> str:
    """以 core/rules/title.py 唯一真相源更新 mobile_src/state.js 內的 BOOK_RULES 區段。"""
    if BOOK_RULES_START_MARKER not in state_js_text or BOOK_RULES_END_MARKER not in state_js_text:
        raise RuntimeError(f"mobile_src/state.js 缺少標記 {BOOK_RULES_START_MARKER} 或 {BOOK_RULES_END_MARKER}")
    block = f"{BOOK_RULES_START_MARKER}\n{render_book_rules_js(target='mobile')}\n{BOOK_RULES_END_MARKER}"
    pattern = re.compile(re.escape(BOOK_RULES_START_MARKER) + r"[\s\S]*?" + re.escape(BOOK_RULES_END_MARKER))
    updated, count = pattern.subn(lambda _: block, state_js_text, count=1)
    if count != 1:
        raise RuntimeError("替換 mobile_src/state.js BOOK_RULES 區段失敗")
    return updated


def _read_gas_version(gas_text: str) -> str:
    m = re.search(r'const\s+GAS_VERSION\s*=\s*"([^"]+)"\s*;', gas_text)
    if not m:
        raise RuntimeError("無法在 gas/Code.gs 中找到 GAS_VERSION 定義")
    return m.group(1).strip()


def compile_mobile_html(
    gas_version: str,
    *,
    css_override: str | None = None,
    state_js_override: str | None = None,
) -> str:
    html_tpl = (MOBILE_DIR / "index.html").read_text(encoding="utf-8")
    css_src = (css_override if css_override is not None else MOBILE_CSS_PATH.read_text(encoding="utf-8")).strip()

    js_parts: list[str] = []
    for rel in JS_ORDER:
        p = MOBILE_DIR / rel
        if not p.exists():
            raise FileNotFoundError(f"缺少手機端模組：{p}")
        if rel == "state.js" and state_js_override is not None:
            js_parts.append(state_js_override.strip())
        else:
            js_parts.append(p.read_text(encoding="utf-8").strip())
    combined_js = "\n\n".join(js_parts)

    safe_js = combined_js.replace("</script>", "<\\/script>")

    return (
        html_tpl
        .replace("__GAS_VERSION__", gas_version)
        .replace("/* __MOBILE_CSS__ */", css_src)
        .replace("/* __MOBILE_JS__ */", safe_js)
    )


def build_gas_html_block(
    gas_version: str,
    *,
    css_override: str | None = None,
    state_js_override: str | None = None,
) -> str:
    html = compile_mobile_html(gas_version, css_override=css_override, state_js_override=state_js_override)
    lines = html.splitlines()
    encoded_lines = [
        "    " + json.dumps(line + ("\n" if idx < len(lines) - 1 else ""), ensure_ascii=False)
        for idx, line in enumerate(lines)
    ]
    return (
        f"  {START_MARKER}\n"
        "  return [\n"
        + ",\n".join(encoded_lines)
        + "\n  ].join(\"\");\n"
        f"  {END_MARKER}"
    )


def render_updated_gas(
    gas_text: str,
    *,
    css_override: str | None = None,
    state_js_override: str | None = None,
) -> str:
    if START_MARKER not in gas_text or END_MARKER not in gas_text:
        raise RuntimeError(
            f"gas/Code.gs 缺少編譯標記 {START_MARKER} 或 {END_MARKER}"
        )
    gas_version = _read_gas_version(gas_text)
    block = build_gas_html_block(gas_version, css_override=css_override, state_js_override=state_js_override)
    pattern = re.compile(
        r"[ \t]*" + re.escape(START_MARKER) + r"[\s\S]*?" + re.escape(END_MARKER)
    )
    updated, count = pattern.subn(lambda _: block, gas_text, count=1)
    if count != 1:
        raise RuntimeError("替換 MOBILE_HTML 區塊失敗")
    return updated


def main() -> int:
    check_only = "--check" in sys.argv[1:]
    expected_desktop_css = render_desktop_themes_css()
    cur_desktop_css = DESKTOP_THEMES_CSS_PATH.read_text(encoding="utf-8") if DESKTOP_THEMES_CSS_PATH.exists() else ""

    expected_desktop_rules_js = render_book_rules_js(target="desktop")
    cur_desktop_rules_js = DESKTOP_BOOK_RULES_JS_PATH.read_text(encoding="utf-8") if DESKTOP_BOOK_RULES_JS_PATH.exists() else ""

    cur_mobile_css = MOBILE_CSS_PATH.read_text(encoding="utf-8")
    expected_mobile_css = render_updated_mobile_css(cur_mobile_css)

    cur_mobile_state_js = MOBILE_STATE_JS_PATH.read_text(encoding="utf-8")
    expected_mobile_state_js = render_updated_mobile_state_js(cur_mobile_state_js)

    gas_text = GAS_PATH.read_text(encoding="utf-8")
    updated_gas = render_updated_gas(
        gas_text,
        css_override=expected_mobile_css,
        state_js_override=expected_mobile_state_js,
    )

    if check_only:
        diffs = []
        if cur_desktop_css != expected_desktop_css:
            diffs.append("web/css/themes.css")
        if cur_desktop_rules_js != expected_desktop_rules_js:
            diffs.append("web/js/book_rules.js")
        if cur_mobile_css != expected_mobile_css:
            diffs.append("mobile_src/styles.css")
        if cur_mobile_state_js != expected_mobile_state_js:
            diffs.append("mobile_src/state.js")
        if updated_gas != gas_text:
            diffs.append("gas/Code.gs")
        if not diffs:
            print("[OK] core/rules/themes.py、core/rules/title.py、web/css/themes.css、web/js/book_rules.js、mobile_src 與 gas/Code.gs 100% 同步")
            return 0
        print(f"[DIFF] 以下檔案與單一真相源不同步：{diffs}，請執行：python scripts/build_gas.py", file=sys.stderr)
        return 1

    DESKTOP_THEMES_CSS_PATH.parent.mkdir(parents=True, exist_ok=True)
    DESKTOP_BOOK_RULES_JS_PATH.parent.mkdir(parents=True, exist_ok=True)
    if cur_desktop_css != expected_desktop_css:
        DESKTOP_THEMES_CSS_PATH.write_text(expected_desktop_css, encoding="utf-8", newline="\n")
        print(f"[BUILD] 已由 core/rules/themes.py 產出 {DESKTOP_THEMES_CSS_PATH}")
    if cur_desktop_rules_js != expected_desktop_rules_js:
        DESKTOP_BOOK_RULES_JS_PATH.write_text(expected_desktop_rules_js, encoding="utf-8", newline="\n")
        print(f"[BUILD] 已由 core/rules/title.py 產出 {DESKTOP_BOOK_RULES_JS_PATH}")
    if cur_mobile_css != expected_mobile_css:
        MOBILE_CSS_PATH.write_text(expected_mobile_css, encoding="utf-8", newline="\n")
        print(f"[BUILD] 已由 core/rules/themes.py 同步 {MOBILE_CSS_PATH}")
    if cur_mobile_state_js != expected_mobile_state_js:
        MOBILE_STATE_JS_PATH.write_text(expected_mobile_state_js, encoding="utf-8", newline="\n")
        print(f"[BUILD] 已由 core/rules/title.py 同步 {MOBILE_STATE_JS_PATH}")
    if updated_gas != gas_text:
        GAS_PATH.write_text(updated_gas, encoding="utf-8", newline="\n")
        print(f"[BUILD] 已編譯 mobile_src/ 寫入 {GAS_PATH}（v{_read_gas_version(gas_text)}）")
    else:
        print(f"[OK] {GAS_PATH} 已是最新編譯結果（v{_read_gas_version(gas_text)}）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
