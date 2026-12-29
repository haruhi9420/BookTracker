"""使用本機無頭 Chrome / Edge V8 引擎驗證 BookTracker 所有 JavaScript 語法（免安裝 Node.js）。"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

BOOKTRACKER_ROOT = Path(__file__).resolve().parents[4]


def find_browser() -> Path:
    candidates = [
        Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
        Path(r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"),
        Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
        Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"),
    ]
    for c in candidates:
        if c.exists():
            return c
    raise FileNotFoundError("找不到 Chrome 或 Edge 執行檔，無法執行 V8 語法驗證")


def collect_js_targets() -> dict[str, str]:
    targets: dict[str, str] = {}

    # 1. browser_extension/*.js
    ext_dir = BOOKTRACKER_ROOT / "browser_extension"
    if ext_dir.exists():
        manifest_path = ext_dir / "manifest.json"
        if manifest_path.exists():
            mf = json.loads(manifest_path.read_text(encoding="utf-8"))
            print(f"OK: browser_extension/manifest.json (version={mf.get('version')})")
        for p in sorted(ext_dir.glob("*.js")):
            targets[f"browser_extension/{p.name}"] = p.read_text(encoding="utf-8")

    # 2. web/js/*.js
    web_js_dir = BOOKTRACKER_ROOT / "web" / "js"
    if web_js_dir.exists():
        for p in sorted(web_js_dir.glob("*.js")):
            targets[f"web/js/{p.name}"] = p.read_text(encoding="utf-8")

    # 3. gas/Code.gs (Apps Script is standard V8 JS)
    gas_path = BOOKTRACKER_ROOT / "gas" / "Code.gs"
    if gas_path.exists():
        targets["gas/Code.gs"] = gas_path.read_text(encoding="utf-8")

    # 4. web/index.html 內嵌 <script> 區塊
    index_path = BOOKTRACKER_ROOT / "web" / "index.html"
    if index_path.exists():
        html_src = index_path.read_text(encoding="utf-8")
        scripts = re.findall(r"<script(?![^>]*\bsrc=)[^>]*>([\s\S]*?)</script>", html_src, re.I)
        for idx, block in enumerate(scripts, start=1):
            if block.strip():
                targets[f"web/index.html#script-{idx}"] = block

    # 5. mobile_src/**/*.js（單檔＋合併作用域檢查，確保無重複 let/const 宣告）
    mobile_dir = BOOKTRACKER_ROOT / "mobile_src"
    if mobile_dir.exists():
        combined_parts = []
        for rel in ("state.js", "views/scan.js", "views/bookshelf.js", "views/wishlist.js", "views/collection.js", "views/more.js"):
            mp = mobile_dir / rel
            if mp.exists():
                src = mp.read_text(encoding="utf-8")
                targets[f"mobile_src/{rel}"] = src
                combined_parts.append(src)
        if combined_parts:
            targets["mobile_src/<combined>"] = "\n\n".join(combined_parts)

    return targets


def main() -> int:
    browser = find_browser()
    targets = collect_js_targets()
    if not targets:
        print("WARN: 沒有找到可檢查的 JS 目標")
        return 0

    data_json = json.dumps(targets, ensure_ascii=False).replace("</", "<\\/")
    html = (
        '<!doctype html><html><head><meta charset="utf-8"></head>'
        '<body><pre id="out"></pre><script>\n'
        f"const files = {data_json};\n"
        "const results = [];\n"
        "for (const [name, src] of Object.entries(files)) {\n"
        "  try { new Function(src); results.push('OK:' + name); }\n"
        "  catch (e) { results.push('ERR:' + name + ':' + e.message); }\n"
        "}\n"
        "document.getElementById('out').textContent = results.join('\\n');\n"
        "</script></body></html>"
    )

    with tempfile.NamedTemporaryFile("w", suffix=".html", encoding="utf-8", delete=False) as tf:
        tf.write(html)
        tf_path = Path(tf.name)

    try:
        out = subprocess.check_output(
            [str(browser), "--headless=new", "--disable-gpu", "--dump-dom", tf_path.as_uri()],
            text=True,
            encoding="utf-8",
            stderr=subprocess.DEVNULL,
            timeout=45,
        )
    finally:
        tf_path.unlink(missing_ok=True)

    m = re.search(r'<pre id="out">([\s\S]*?)</pre>', out)
    if not m:
        print("ERR: 無法取得 V8 驗證結果")
        return 1

    lines = [ln.strip() for ln in m.group(1).splitlines() if ln.strip()]
    has_err = False
    for ln in lines:
        print(ln)
        if ln.startswith("ERR:"):
            has_err = True
    return 1 if has_err else 0


if __name__ == "__main__":
    sys.exit(main())
