"""
BookTracker Mobile Source -> gas/Code.gs 編譯腳本（v5.0.5+）。

將模組化的 mobile_src/（index.html + styles.css + state.js + views/*.js）
自動編譯並寫入 gas/Code.gs 內的 buildMobileScannerHtml_() 區段：
  // === MOBILE_HTML_START ===
  ...
  // === MOBILE_HTML_END ===

用法：
  python scripts/build_gas.py          # 編譯並寫回 gas/Code.gs
  python scripts/build_gas.py --check  # 僅檢查 gas/Code.gs 是否與 mobile_src/ 同步（不同步回傳 exit 1）
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MOBILE_DIR = ROOT / "mobile_src"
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


def _read_gas_version(gas_text: str) -> str:
    m = re.search(r'const\s+GAS_VERSION\s*=\s*"([^"]+)"\s*;', gas_text)
    if not m:
        raise RuntimeError("無法在 gas/Code.gs 中找到 GAS_VERSION 定義")
    return m.group(1).strip()


def compile_mobile_html(gas_version: str) -> str:
    html_tpl = (MOBILE_DIR / "index.html").read_text(encoding="utf-8")
    css_src = (MOBILE_DIR / "styles.css").read_text(encoding="utf-8").strip()

    js_parts: list[str] = []
    for rel in JS_ORDER:
        p = MOBILE_DIR / rel
        if not p.exists():
            raise FileNotFoundError(f"缺少手機端模組：{p}")
        js_parts.append(p.read_text(encoding="utf-8").strip())
    combined_js = "\n\n".join(js_parts)

    # 防止內嵌腳本意外提早關閉 <script> 標籤
    safe_js = combined_js.replace("</script>", "<\\/script>")

    compiled = (
        html_tpl
        .replace("__GAS_VERSION__", gas_version)
        .replace("/* __MOBILE_CSS__ */", css_src)
        .replace("/* __MOBILE_JS__ */", safe_js)
    )
    return compiled


def build_gas_html_block(gas_version: str) -> str:
    html = compile_mobile_html(gas_version)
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


def render_updated_gas(gas_text: str) -> str:
    if START_MARKER not in gas_text or END_MARKER not in gas_text:
        raise RuntimeError(
            f"gas/Code.gs 缺少編譯標記 {START_MARKER} 或 {END_MARKER}"
        )
    gas_version = _read_gas_version(gas_text)
    block = build_gas_html_block(gas_version)
    pattern = re.compile(
        r"[ \t]*" + re.escape(START_MARKER) + r"[\s\S]*?" + re.escape(END_MARKER)
    )
    updated, count = pattern.subn(lambda _: block, gas_text, count=1)
    if count != 1:
        raise RuntimeError("替換 MOBILE_HTML 區塊失敗")
    return updated


def main() -> int:
    check_only = "--check" in sys.argv[1:]
    gas_text = GAS_PATH.read_text(encoding="utf-8")
    updated = render_updated_gas(gas_text)

    if check_only:
        if updated == gas_text:
            print("[OK] gas/Code.gs 與 mobile_src/ 完全同步")
            return 0
        print("[DIFF] gas/Code.gs 與 mobile_src/ 不同步，請執行：python scripts/build_gas.py", file=sys.stderr)
        return 1

    if updated != gas_text:
        GAS_PATH.write_text(updated, encoding="utf-8", newline="\n")
        print(f"[BUILD] 已編譯 mobile_src/ 寫入 {GAS_PATH}（v{_read_gas_version(gas_text)}）")
    else:
        print(f"[OK] {GAS_PATH} 已是最新編譯結果（v{_read_gas_version(gas_text)}）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
