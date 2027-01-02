"""
BookTracker 靜態架構守門測試（tests/test_architecture_guards.py，v4.14.0）：
1. AST 未定義變數（NameError）掃描：守門 app.py、routes/*.py、core/*.py，徹底杜絕類似 fresh_cloud 未定義變數回歸！
2. 雲端寫入閘道單向守門：禁止 routes/*.py 繞過 CloudWriteGateway 直接呼叫 gas.add_books / update_book / delete_books 等寫入方法。
3. 規則單一真相源守門：禁止 routes/*.py 重複硬寫商業書系正則常數。
4. 全元件版號對齊守門（規則 #9）：APP_VERSION、web/index.html、browser_extension/manifest.json、gas/Code.gs 與 REQUIRED_GAS_VERSION 一致。
5. /api/books/preflight 回歸測試：驗證修復 fresh_cloud NameError 後寫入前檢查正常運作並雙向合併同人社團。
"""

from __future__ import annotations

import ast
import builtins
import json
from pathlib import Path
import re

import app as app_mod
import core.config as cfg_mod
import core.logger as log_mod
import core.paths as paths_mod

ROOT = Path(__file__).resolve().parents[1]


def _scan_undefined_runtime_names(py_file: Path) -> list[tuple[int, str]]:
    """以 AST 靜態檢查 Python 檔案函式內是否存在未定義執行期變數（排除 type annotations）。"""
    src = py_file.read_text(encoding="utf-8")
    tree = ast.parse(src, filename=str(py_file))
    bi = set(dir(builtins))
    # 忽略純型別註解常見識別字（檔案皆使用 from __future__ import annotations）
    type_hint_names = {"Optional", "Tuple", "List", "Dict", "Set", "Any", "Iterable", "Callable", "Union", "Sequence"}

    def collect_defs(node: ast.AST) -> set[str]:
        defs: set[str] = set()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for a in node.args.posonlyargs + node.args.args + node.args.kwonlyargs:
                defs.add(a.arg)
            if node.args.vararg:
                defs.add(node.args.vararg.arg)
            if node.args.kwarg:
                defs.add(node.args.kwarg.arg)
        for ch in ast.iter_child_nodes(node):
            if isinstance(ch, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                defs.add(ch.name)
                continue
            if isinstance(ch, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp, ast.Lambda)):
                continue
            if isinstance(ch, ast.Name) and isinstance(ch.ctx, ast.Store):
                defs.add(ch.id)
            elif isinstance(ch, ast.Import):
                for al in ch.names:
                    defs.add((al.asname or al.name).split(".")[0])
            elif isinstance(ch, ast.ImportFrom):
                for al in ch.names:
                    defs.add(al.asname or al.name)
            elif isinstance(ch, ast.ExceptHandler) and ch.name:
                defs.add(ch.name)
            defs |= collect_defs(ch)
        return defs

    def collect_comp_targets(comp_node: ast.AST) -> set[str]:
        t: set[str] = set()
        for sub in ast.walk(comp_node):
            if isinstance(sub, ast.comprehension):
                for x in ast.walk(sub.target):
                    if isinstance(x, ast.Name):
                        t.add(x.id)
            elif isinstance(sub, ast.Lambda):
                for a in sub.args.args:
                    t.add(a.arg)
        return t

    errs: list[tuple[int, str]] = []

    def visit_scope(node: ast.AST, outer: set[str]) -> None:
        known = outer | collect_defs(node) | bi | type_hint_names

        def scan(n: ast.AST) -> None:
            for field_name, ch in ast.iter_fields(n):
                if field_name in ("annotation", "returns"):
                    continue
                children = ch if isinstance(ch, list) else ([ch] if isinstance(ch, ast.AST) else [])
                for item in children:
                    if not isinstance(item, ast.AST):
                        continue
                    if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                        visit_scope(item, known)
                    elif isinstance(item, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
                        comp_known = known | collect_comp_targets(item)
                        for x in ast.walk(item):
                            if isinstance(x, ast.Name) and isinstance(x.ctx, ast.Load) and x.id not in comp_known:
                                errs.append((x.lineno, x.id))
                    elif isinstance(item, ast.Lambda):
                        lam_known = known | {a.arg for a in item.args.args}
                        for x in ast.walk(item.body):
                            if isinstance(x, ast.Name) and isinstance(x.ctx, ast.Load) and x.id not in lam_known:
                                errs.append((x.lineno, x.id))
                    elif isinstance(item, ast.Name) and isinstance(item.ctx, ast.Load):
                        if item.id not in known:
                            errs.append((item.lineno, item.id))
                    else:
                        scan(item)

        scan(node)

    visit_scope(tree, set())
    return sorted(set(errs))


def test_guard_no_undefined_variables_in_app_and_routes():
    targets = [ROOT / "app.py"] + sorted((ROOT / "routes").glob("*.py"))
    failures = {}
    for fp in targets:
        bad = _scan_undefined_runtime_names(fp)
        if bad:
            failures[str(fp.relative_to(ROOT))] = bad
    assert not failures, f"偵測到未定義變數（NameError 風險）：{failures}"


def test_guard_routes_no_direct_gas_sheet_mutations():
    """守門（v5.0.8 全面封口）：禁止任何 routes/*.py 繞過 CloudWriteGateway 直呼雲端寫入方法。"""
    forbidden_calls = (
        ".add_books(",
        ".replace_wishlist(",
        ".transfer_purchased(",
        ".revert_purchased(",
        ".update_book(",
        ".batch_update_books(",
        ".delete_books(",
        ".batch_delete_books(",
        ".batch_normalize_and_delete(",
        ".restore_rows(",
        ".move_wishlist_target(",
        ".batch_move_wishlist(",
        ".merge_purchased(",
        ".sync_tracked_series(",
        ".sync_doujin_circles(",
        ".sync_hidden_table(",
        ".save_settings_backup(",
        ".update_cover_urls(",
        ".reset_purchased_media(",
    )
    for fp in sorted((ROOT / "routes").glob("*.py")):
        src = fp.read_text(encoding="utf-8")
        for pat in forbidden_calls:
            assert pat not in src, f"{fp.name} 違反單向寫入閘道紅線，禁止直呼 {pat}"


def test_guard_heavy_write_actions_and_gas_single_sheet_protection():
    """守門（v5.0.8）：所有重型批次／整表寫入必納入 _HEAVY_WRITE_ACTIONS（120s 且逾時停重試防疊鎖），且 GAS syncHiddenTable_ 僅保護單頁不重掃全表。"""
    import core.gas_client as gc_mod

    required_heavy = {
        "init_sheets",
        "replace_wishlist",
        "merge_purchased",
        "refresh_and_fix_sheets",
        "add_books",
        "sync_tracked_series",
        "sync_doujin_circles",
        "apply_sync_batch",
        "sync_hidden_table",
        "batch_normalize_and_delete",
        "batch_delete_books",
        "batch_update_books",
        "reset_purchased_media",
        "drive_backup_finalize",
    }
    missing = sorted(required_heavy - set(gc_mod._HEAVY_WRITE_ACTIONS))
    assert not missing, f"core/gas_client.py _HEAVY_WRITE_ACTIONS 漏列重型寫入：{missing}"

    gas_src = (ROOT / "gas" / "Code.gs").read_text(encoding="utf-8")
    assert "function ensureSingleSheetProtected_(sh)" in gas_src
    s_idx = gas_src.index("function syncHiddenTable_(")
    s_end = gas_src.index("function getOrCreateBackupFolder_(", s_idx)
    sync_hidden_body = gas_src[s_idx:s_end]
    assert "ensureSingleSheetProtected_(sh)" in sync_hidden_body
    assert "setSheetProtection_(true)" not in sync_hidden_body, "syncHiddenTable_ 禁止重掃全表 setSheetProtection_(true)"


def test_guard_all_component_versions_aligned():
    assert app_mod.APP_VERSION == "5.1.24"
    assert app_mod.REQUIRED_GAS_VERSION == "5.0.23"

    html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    assert f"v{app_mod.APP_VERSION}" in html
    assert "28 欄" not in html, "web/index.html 仍有未更新的舊「28 欄」文案，請同步改為 29 欄！"

    manifest = json.loads((ROOT / "browser_extension" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["version"] == "5.0.7"

    gas_src = (ROOT / "gas" / "Code.gs").read_text(encoding="utf-8")
    assert f'const GAS_VERSION = "{app_mod.REQUIRED_GAS_VERSION}";' in gas_src
    # 紅線 #9 硬守門：gas/Code.gs 頂部標頭註解與 mobile_src/* 頂部註解必與 GAS_VERSION 完全同步
    gas_head = "\n".join(gas_src.splitlines()[:8])
    assert f"v{app_mod.REQUIRED_GAS_VERSION}" in gas_head, (
        f"gas/Code.gs 頂部標頭註解未同步更新為 v{app_mod.REQUIRED_GAS_VERSION}！"
    )
    for rel in (
        "mobile_src/styles.css",
        "mobile_src/state.js",
        "mobile_src/views/bookshelf.js",
        "mobile_src/views/wishlist.js",
        "mobile_src/views/collection.js",
        "mobile_src/views/scan.js",
        "mobile_src/views/more.js",
    ):
        m_head = "\n".join((ROOT / rel).read_text(encoding="utf-8").splitlines()[:5])
        assert f"v{app_mod.REQUIRED_GAS_VERSION}" in m_head, (
            f"{rel} 頂部版本註解未同步更新為 v{app_mod.REQUIRED_GAS_VERSION}！"
        )
    assert re.search(r"const COL_WORK_GROUP\s*=\s*27;", gas_src)
    assert re.search(r"const COL_READING_NOTE\s*=\s*28;", gas_src)


def test_guard_mobile_src_synced_with_gas_code_gs():
    """守門（v5.0.5+ / v5.1.17 雙真相源）：確保 core/rules/themes.py、core/rules/title.py、web/css/themes.css、web/js/book_rules.js、mobile_src/ 與 gas/Code.gs 100% 同步。"""
    import importlib.util

    build_script = ROOT / "scripts" / "build_gas.py"
    assert build_script.exists(), "缺少 scripts/build_gas.py"
    spec = importlib.util.spec_from_file_location("bt_build_gas", build_script)
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(mod)

    desktop_css = (ROOT / "web" / "css" / "themes.css").read_text(encoding="utf-8")
    assert desktop_css == mod.render_desktop_themes_css(), "web/css/themes.css 與 core/rules/themes.py 不同步，請執行 python scripts/build_gas.py"

    desktop_rules_js = (ROOT / "web" / "js" / "book_rules.js").read_text(encoding="utf-8")
    assert desktop_rules_js == mod.render_book_rules_js(target="desktop"), "web/js/book_rules.js 與 core/rules/title.py 不同步，請執行 python scripts/build_gas.py"

    mob_css = (ROOT / "mobile_src" / "styles.css").read_text(encoding="utf-8")
    assert mob_css == mod.render_updated_mobile_css(mob_css), "mobile_src/styles.css 與 core/rules/themes.py 不同步，請執行 python scripts/build_gas.py"

    mob_state = (ROOT / "mobile_src" / "state.js").read_text(encoding="utf-8")
    assert mob_state == mod.render_updated_mobile_state_js(mob_state), "mobile_src/state.js 與 core/rules/title.py 不同步，請執行 python scripts/build_gas.py"

    gas_text = (ROOT / "gas" / "Code.gs").read_text(encoding="utf-8")
    rebuilt = mod.render_updated_gas(gas_text)
    assert rebuilt == gas_text, "gas/Code.gs 與 mobile_src/ 不同步，請執行 python scripts/build_gas.py"


def test_preflight_books_no_fresh_cloud_nameerror_and_merges_circles(tmp_path, monkeypatch):
    """回歸測試：/api/books/preflight 不得再拋出 NameError: fresh_cloud，且正常檢查衝突與合併社團。"""
    monkeypatch.setattr(paths_mod, "get_app_root", lambda: tmp_path)
    monkeypatch.setattr(paths_mod, "get_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr(paths_mod, "get_logs_dir", lambda: tmp_path / "logs")
    monkeypatch.setattr(cfg_mod, "get_config_path", lambda: tmp_path / "config.json")
    monkeypatch.setattr(app_mod, "get_app_root", lambda: tmp_path)
    monkeypatch.setattr(app_mod, "get_logs_dir", lambda: tmp_path / "logs")
    monkeypatch.setattr(log_mod, "_GLOBAL_LOGGER", log_mod.ActionLogger(logs_dir=tmp_path / "logs"))

    cfg_mod.save_config({"gas_url": "https://script.google.com/macros/s/demo/exec"})

    class _FakePreflightGas:
        def is_configured(self):
            return True

        def get_state(self):
            return {
                "version": app_mod.REQUIRED_GAS_VERSION,
                "revision": 12,
                "wishlist": [],
                "ebook_wishlist": [],
                "purchased": [
                    {
                        "書名": "測試勇者物語 (01)",
                        "ISBN": "9789570000012",
                        "辨識鍵": "測試勇者物語::1",
                        "系統ID": "rec_pf_01",
                    }
                ],
                "tracked": [],
                "doujin_circles": [
                    {
                        "circle_name": "星屑測試社",
                        "authors": ["測試畫師"],
                        "notify_new_releases": True,
                    }
                ],
            }

    monkeypatch.setattr(app_mod, "GasClient", lambda url, tok="": _FakePreflightGas())

    client = app_mod.create_app().test_client()
    r = client.post(
        "/api/books/preflight",
        json={
            "books": [
                {"title": "測試勇者物語 (01)", "isbn": "9789570000012", "publisher": "東立"},
                {"title": "全新冒險故事 (01)", "isbn": "9789570000098", "publisher": "台灣角川"},
            ]
        },
    )
    assert r.status_code == 200
    body = r.get_json()
    assert body["ok"] is True
    assert len(body["conflicts"]) == 1
    assert len(body["safe_books"]) == 1

    # 同步驗證雲端同人社團已合併進本機設定／SQLite
    circles = cfg_mod.load_config().get("doujin_circles") or []
    assert any(c.get("circle_name") == "星屑測試社" for c in circles)


# ==================== 紅線 #10：跨層契約名詞零缺漏與資料字典雙向守門 ====================

def test_guard_gas_client_and_code_gs_actions_match_and_documented():
    """守門：core/gas_client.py 所有 _post action 與 gas/Code.gs doPost 100% 雙向對齊，且全部登記於 04_資料字典表.md。"""
    gas_src = (ROOT / "gas" / "Code.gs").read_text(encoding="utf-8")
    client_src = (ROOT / "core" / "gas_client.py").read_text(encoding="utf-8")
    dict_src = (ROOT / "docs" / "architecture" / "04_資料字典表.md").read_text(encoding="utf-8")

    client_actions = set(re.findall(r'self\._post\(\s*"([a-zA-Z0-9_]+)"', client_src))
    gas_actions = set(re.findall(r'action\s*===\s*"([a-zA-Z0-9_]+)"', gas_src))

    assert client_actions == gas_actions, (
        f"GAS action 契約不一致！client獨有={sorted(client_actions - gas_actions)}，"
        f"Code.gs獨有={sorted(gas_actions - client_actions)}"
    )
    undocumented = sorted(a for a in client_actions if f"`{a}`" not in dict_src)
    assert not undocumented, f"以下 GAS action 未登記於 docs/architecture/04_資料字典表.md：{undocumented}"


def test_guard_outbox_enqueue_uses_canonical_op_key():
    """守門：所有送入 sync_engine 的 Outbox 操作必使用標準鍵名 'op'（嚴禁 'op_type'），且值須為 GAS 支援之標準 op。"""
    gas_src = (ROOT / "gas" / "Code.gs").read_text(encoding="utf-8")
    gas_ops_pairs = re.findall(r'k\s*===\s*"([a-z_]+)"|kind\s*===\s*"([a-z_]+)"', gas_src)
    valid_ops = {x for pair in gas_ops_pairs for x in pair if x}
    assert {"update", "patch", "batch_patch", "upsert", "delete", "move", "transfer", "revert"} <= valid_ops

    violations = []
    scan_files = [ROOT / "app.py"] + sorted((ROOT / "routes").glob("*.py"))
    for fp in scan_files:
        src = fp.read_text(encoding="utf-8")
        # 檢查直接 enqueue({...}) 與 _enqueue_cloud_ops([...]) 內的操作字典
        for m in re.finditer(r'(?:enqueue|_enqueue_cloud_ops)\(\s*(?:\[\s*)?\{([\s\S]{0,450}?)\}', src):
            blk = m.group(1)
            ln = src[:m.start()].count("\n") + 1
            op_m = re.search(r'"op"\s*:\s*"([^"]+)"', blk)
            opt_m = re.search(r'"op_type"\s*:\s*"([^"]+)"', blk)
            if opt_m and not op_m:
                violations.append(f"{fp.relative_to(ROOT)}:{ln} 誤用 'op_type'（必須用標準鍵 'op'）")
            elif op_m and op_m.group(1) not in valid_ops:
                violations.append(f"{fp.relative_to(ROOT)}:{ln} 不支援的 op='{op_m.group(1)}'")
    assert not violations, f"偵測到 Outbox op 契約違規：{violations}"


def test_guard_updates_dict_keys_match_gas_apply_updates_and_dictionary():
    """守門：app.py 與 routes/*.py 送出的 updates 英文鍵必須 100% 存在於 GAS applyUpdatesToRow_ 並登記於資料字典表。"""
    gas_src = (ROOT / "gas" / "Code.gs").read_text(encoding="utf-8")
    dict_src = (ROOT / "docs" / "architecture" / "04_資料字典表.md").read_text(encoding="utf-8")

    m_upd = re.search(r"function applyUpdatesToRow_\(row, u, isWishlist\) \{([\s\S]*?)^\}", gas_src, re.M)
    assert m_upd is not None
    gas_upd_keys = set(re.findall(r"\bu\.([a-zA-Z0-9_]+)", m_upd.group(1)))

    # 1. 所有 GAS 支援鍵都必須登記在資料字典表
    undoc_upd = sorted(k for k in gas_upd_keys if f"`{k}`" not in dict_src)
    assert not undoc_upd, f"以下 GAS updates 鍵未登記於 04_資料字典表.md：{undoc_upd}"

    # 2. app.py 與 routes/*.py 所有 updates 字典鍵都必須存在於 GAS applyUpdatesToRow_
    bad_keys = {}
    for fp in [ROOT / "app.py"] + sorted((ROOT / "routes").glob("*.py")):
        src = fp.read_text(encoding="utf-8")
        for m in re.finditer(r'"updates"\s*:\s*\{([^}]{1,500})\}', src):
            ln = src[:m.start()].count("\n") + 1
            for km in re.finditer(r'"([a-zA-Z0-9_]+)"\s*:', m.group(1)):
                k = km.group(1)
                if k not in gas_upd_keys:
                    bad_keys.setdefault(k, []).append(f"{fp.relative_to(ROOT)}:{ln}")
        for m in re.finditer(r'updates\[\s*"([a-zA-Z0-9_]+)"\s*\]', src):
            k = m.group(1)
            if k not in gas_upd_keys:
                ln = src[:m.start()].count("\n") + 1
                bad_keys.setdefault(k, []).append(f"{fp.relative_to(ROOT)}:{ln}")
    assert not bad_keys, f"偵測到 GAS applyUpdatesToRow_ 不支援的 updates 鍵：{bad_keys}"


def test_guard_frontend_and_extension_api_routes_exist():
    """守門：前端 web/index.html、web/js/*.js 與 browser_extension/*.js 呼叫的 /api/* 路徑必須真實存在於 Flask 路由中。"""
    flask_routes = set()
    for fp in [ROOT / "app.py"] + sorted((ROOT / "routes").glob("*.py")):
        src = fp.read_text(encoding="utf-8")
        for m in re.finditer(r'\.route\(\s*"(/api/[^"]+)"', src):
            flask_routes.add(re.sub(r"<[^>]+>", "<VAR>", m.group(1)))

    missing = {}
    js_files = [ROOT / "web" / "index.html"] + sorted((ROOT / "web" / "js").glob("*.js")) + sorted((ROOT / "browser_extension").glob("*.js"))
    for fp in js_files:
        src = fp.read_text(encoding="utf-8")
        for m in re.finditer(r'["\'`](/api/[a-zA-Z0-9_/\-\$\{\}]+)', src):
            raw = m.group(1).split("?")[0].rstrip("/")
            # 過濾尾端附帶動態 query 範本字串如 /api/fx/bot_jpy${force ? ...}
            raw = re.sub(r"\$\{[^}]*$", "", raw)
            norm = re.sub(r"\$\{[^}]+\}", "<VAR>", raw)
            if norm in flask_routes:
                continue
            if any(norm.startswith(r.split("<VAR>")[0]) and "<VAR>" in r for r in flask_routes):
                continue
            missing.setdefault(norm, []).append(fp.name)
    assert not missing, f"前端／擴充套件呼叫了不存在的 API 路徑：{missing}"


def test_guard_data_dictionary_completeness():
    """守門：所有 SQLite 資料表、GAS 分頁常數、config.json 鍵與 routes/*.py 端點皆必須 100% 登記於 04_資料字典表.md。"""
    dict_src = (ROOT / "docs" / "architecture" / "04_資料字典表.md").read_text(encoding="utf-8")

    # 1. SQLite 資料表
    mig_src = (ROOT / "core" / "db" / "migrations.py").read_text(encoding="utf-8")
    sql_tables = sorted(set(re.findall(r"CREATE TABLE IF NOT EXISTS\s+([a-zA-Z0-9_]+)", mig_src)))
    miss_sql = [t for t in sql_tables if f"`{t}`" not in dict_src]
    assert not miss_sql, f"SQLite 資料表未登記於 04_資料字典表.md：{miss_sql}"

    # 2. GAS 工作表常數（含所有公開與隱藏分頁）
    gas_src = (ROOT / "gas" / "Code.gs").read_text(encoding="utf-8")
    gas_sheets = sorted(set(re.findall(r'const SHEET_[A-Z0-9_]+\s*=\s*"([^"]+)"', gas_src)))
    miss_sheets = [s for s in gas_sheets if f"`{s}`" not in dict_src]
    assert not miss_sheets, f"GAS 分頁名稱未與 04_資料字典表.md 一致：{miss_sheets}"

    # 3. config.json 全部頂層鍵
    miss_cfg = [k for k in sorted(cfg_mod.DEFAULT_CONFIG.keys()) if f"`{k}`" not in dict_src]
    assert not miss_cfg, f"config.json 鍵名未登記於 04_資料字典表.md：{miss_cfg}"

    # 4. routes/*.py 全部 REST 端點
    miss_routes = []
    for fp in sorted((ROOT / "routes").glob("*.py")):
        src = fp.read_text(encoding="utf-8")
        for m in re.finditer(r'\.route\(\s*"(/api/[^"]+)"', src):
            path = m.group(1)
            if path not in dict_src:
                miss_routes.append(f"{fp.name}: {path}")
    assert not miss_routes, f"routes/*.py 端點未登記於 04_資料字典表.md：{miss_routes}"


# ==================== 7 大變動連動節點自動化守門（Ripple-Effect Guards） ====================

def test_guard_share_zip_excludes_all_secrets_and_legacy_config(tmp_path):
    """節點 B/E 守門：乾淨分享包嚴格排除 config.json、config.legacy.json、data/（含私密圖庫）、logs/ 與 exports/。"""
    import zipfile
    from core.analytics import build_clean_share_zip

    fake_root = tmp_path / "app"
    fake_root.mkdir()
    (fake_root / "README.md").write_text("demo", encoding="utf-8")
    (fake_root / "config.json").write_text('{"gas_token":"secret"}', encoding="utf-8")
    (fake_root / "config.legacy.json").write_text('{"gas_token":"old_secret"}', encoding="utf-8")
    (fake_root / "config.json.bak").write_text('{"gas_token":"bak"}', encoding="utf-8")
    (fake_root / "data" / "media" / "collection_private").mkdir(parents=True)
    (fake_root / "data" / "media" / "collection_private" / "priv.webp").write_bytes(b"secret")
    (fake_root / "logs").mkdir()
    (fake_root / "logs" / "activity.log").write_text("log", encoding="utf-8")

    out_zip = tmp_path / "share.zip"
    build_clean_share_zip(fake_root, out_zip)
    with zipfile.ZipFile(out_zip, "r") as zf:
        names = zf.namelist()
    assert any(n.endswith("README.md") for n in names)
    for forbidden in ("config.json", "config.legacy.json", "config.json.bak", "collection_private", "activity.log"):
        assert not any(forbidden in n for n in names), f"乾淨分享包外洩敏感檔：{forbidden} in {names}"


def test_guard_excel_export_headers_match_gas_29_cols(tmp_path):
    """節點 A 守門（v5.1.0 升級 29 欄含 AC 閱讀心得）：離線 Excel 匯出表頭必須與 gas/Code.gs 100% 一致。"""
    import openpyxl
    from core.analytics import export_sheets_to_xlsx

    gas_src = (ROOT / "gas" / "Code.gs").read_text(encoding="utf-8")

    def _extract_js_arr(const_name: str) -> list[str]:
        m = re.search(rf"const {const_name}\s*=\s*\[([\s\S]*?)\];", gas_src)
        assert m, f"找不到 {const_name}"
        return re.findall(r'"([^"]+)"', m.group(1))

    gas_wl = _extract_js_arr("WISHLIST_HEADERS")
    gas_pur = _extract_js_arr("PURCHASED_HEADERS")
    gas_trk = _extract_js_arr("TRACKED_HEADERS")
    gas_dj = _extract_js_arr("DOUJIN_CIRCLES_HEADERS")
    assert len(gas_wl) == 29 and gas_wl[-1] == "閱讀心得"
    assert len(gas_pur) == 29 and gas_pur[-1] == "閱讀心得"

    out_xlsx = tmp_path / "export.xlsx"
    export_sheets_to_xlsx(
        {"wishlist": [], "ebook_wishlist": [], "purchased": [], "tracked": [], "doujin_circles": []},
        out_xlsx,
    )
    wb = openpyxl.load_workbook(out_xlsx)
    assert [c.value for c in wb["待購買清單"][1]] == gas_wl
    assert [c.value for c in wb["電子書待購買清單"][1]] == gas_wl
    assert [c.value for c in wb["已購買清單(新)"][1]] == gas_pur
    assert [c.value for c in wb["追蹤系列"][1]] == gas_trk
    assert [c.value for c in wb["同人社團"][1]] == gas_dj


def test_guard_mutating_routes_in_version_gate():
    """節點 C 守門：所有會寫入雲端試算表的系列關係中心、收藏館與校對同步路由皆必須納入 _SHEET_MUTATING_PATHS。"""
    app_src = (ROOT / "app.py").read_text(encoding="utf-8")
    for path in (
        "/api/series/merge_dual",
        "/api/series/group",
        "/api/series/decide",
        "/api/signatures/sync_cloud",
        "/api/sheet/enrich_all",
        "/api/migration/creator_audit/commit",
    ):
        assert f'"{path}"' in app_src, f"雲端寫入路由 {path} 未納入 _SHEET_MUTATING_PATHS 安全閘門！"


def test_guard_no_duplicate_flask_routes():
    """v5.0.3 路由守門：實際 Flask url_map 嚴禁存在重複 (rule, method) 造成路由互相遮蔽（Route Shadowing）。"""
    flask_app = app_mod.create_app()
    seen: dict[tuple[str, str], str] = {}
    duplicates = []
    for rule in flask_app.url_map.iter_rules():
        for m in sorted(rule.methods or ()):
            if m in ("HEAD", "OPTIONS"):
                continue
            key = (rule.rule, m)
            if key in seen:
                duplicates.append(f"{m} {rule.rule}: {seen[key]} vs {rule.endpoint}")
            else:
                seen[key] = rule.endpoint
    assert not duplicates, f"偵測到重複 Flask 路由遮蔽碰撞：{duplicates}"


def test_guard_no_legacy_jobs_dict_bypass():
    """v5.0.3 背景任務統一守門：禁止 app.py 或其他模組私建全域 JOBS 字典或繞過 routes/jobs.py 定義 /api/jobs/*。"""
    app_src = (ROOT / "app.py").read_text(encoding="utf-8")
    assert not re.search(r"^\s*JOBS\s*(?::[^=]+)?=\s*\{\}", app_src, re.M), "app.py 禁止私建全域 JOBS 字典，必須統一使用 core/job_manager.py！"
    assert not re.search(r'\.route\(\s*"/api/jobs', app_src), "app.py 禁止重複註冊 /api/jobs/*，必須統一走 routes/jobs.py！"
    for fp in sorted((ROOT / "routes").glob("*.py")):
        if fp.name == "jobs.py":
            continue
        src = fp.read_text(encoding="utf-8")
        assert not re.search(r'\.route\(\s*"/api/jobs', src), f"{fp.name} 禁止重複定義 /api/jobs/* 路由！"


def test_guard_quick_jump_bars_cover_all_cards():
    """節點 G 守門：#tab-settings 與 #tab-stats 的所有靜態與動態主卡片必有對應 .quick-jump-bar 快跳按鈕，且不指向空 ID。"""
    html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    js_all = "\n".join(p.read_text(encoding="utf-8") for p in sorted((ROOT / "web" / "js").glob("*.js")))

    for tab_id in ("tab-settings", "tab-stats"):
        m_sec = re.search(rf'<section id="{tab_id}"[^>]*>([\s\S]*?)</section>', html)
        assert m_sec, f"找不到 <section id='{tab_id}'>"
        sec_html = m_sec.group(1)

        # 擷取所有 quick-jump 目標 ID
        jump_ids = re.findall(r"jumpToSec\('([^']+)'\)", sec_html)
        assert jump_ids, f"{tab_id} 缺少 quick-jump-bar 按鈕"

        # 擷取此分頁內靜態 <div class="card" id="...">（排除非卡片表單元素）
        static_card_ids = re.findall(r'<div[^>]*class="[^"]*\bcard\b[^"]*"[^>]*id="([^"]+)"|<div[^>]*id="([^"]+)"[^>]*class="[^"]*\bcard\b[^"]*"', sec_html)
        all_card_ids = {a or b for a, b in static_card_ids if (a or b)}

        # 擷取 web/js/*.js 動態掛載至此 tab 的主卡片 ID
        for m_js in re.finditer(rf'getElementById\("{tab_id}"\)[\s\S]{{0,350}}?card\.id\s*=\s*"([^"]+)"', js_all):
            all_card_ids.add(m_js.group(1))

        # 每個 jump ID 都必須對應到實際存在的靜態或動態元素 ID
        all_dom_ids = set(re.findall(r'id="([^"]+)"', sec_html)) | all_card_ids
        dangling = [jid for jid in jump_ids if jid not in all_dom_ids]
        assert not dangling, f"{tab_id} 快速導航列指向不存在的元素 ID：{dangling}"

        # 每個主卡片（含動態掛載卡片）都必須在快速導航列有對應快跳鈕
        uncovered = sorted(cid for cid in all_card_ids if cid not in jump_ids)
        assert not uncovered, f"{tab_id} 有主卡片未加入快速導航列（.quick-jump-bar）：{uncovered}"


def test_guard_no_dead_ms_helpers_and_valid_series_hub_jump_targets():
    """v5.0.11 守門：禁止呼叫已移除的舊別名精靈函式（_ms* / msWizard），且系列關係中心跳轉函式必指向真實 DOM ID bt-v415-series-hub-card。"""
    html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    js_all = "\n".join(p.read_text(encoding="utf-8") for p in sorted((ROOT / "web" / "js").glob("*.js")))
    combined = html + "\n" + js_all

    for dead_tok in ("_msFuzzyMatch(", "msWizard", "openMergeSeriesWizard(", "switchMsTab(", "sec-series-hub", "cfg-sec-series-hub"):
        assert dead_tok not in combined, f"前端殘留已廢棄或無效符號：{dead_tok}"

    assert 'card.id = "bt-v415-series-hub-card"' in js_all
    for fn_name in ("jumpToSeriesHubFromTracked", "jumpToSeriesHubFromNormalize"):
        m = re.search(rf"window\.{fn_name}\s*=\s*\([^)]*\)\s*=>\s*\{{([\s\S]{{0,1200}}?)\n\s*\}};", html)
        assert m, f"找不到 {fn_name}"
        assert "bt-v415-series-hub-card" in m.group(1), f"{fn_name} 未指向真實系列關係中心卡片 bt-v415-series-hub-card"


def test_guard_app_py_no_unapproved_direct_gas_writes_or_bare_threads():
    """
    v5.0.12 永久封口守門（方案三）：
    1. app.py 與 routes/*.py 嚴禁出現任何裸 threading.Thread(，且 create_app() 內嚴禁出現 threading.Timer(。
    2. app.py 嚴禁新增背景直呼 GAS 寫入（sync_mobile_newbooks / sync_hidden_table 須為 0；
       save_settings_backup / update_cover_urls / sync_tracked_series 嚴格鎖定於核准之手動維護／舊版回退白名單）。
    3. 04_資料字典表.md 須登錄全部 CloudWriteGateway 通道名稱。
    """
    app_src = (ROOT / "app.py").read_text(encoding="utf-8")

    # 1. 全路由層零裸 threading.Thread(
    bare_threads_app = re.findall(r"threading\.Thread\s*\(", app_src)
    assert not bare_threads_app, f"app.py 嚴禁出現裸 threading.Thread(（請統一交由 core/job_manager.py）：共 {len(bare_threads_app)} 處"

    for fp in sorted((ROOT / "routes").glob("*.py")):
        rsrc = fp.read_text(encoding="utf-8")
        assert not re.search(r"threading\.(Thread|Timer)\s*\(", rsrc), (
            f"routes/{fp.name} 嚴禁出現裸 threading.Thread/Timer("
        )

    # create_app() 函式體內不得偷開 threading.Timer(（僅允許檔案尾端 main() 啟動延遲排程）
    main_idx = app_src.index("\ndef main(")
    create_app_body = app_src[:main_idx]
    assert not re.search(r"threading\.Timer\s*\(", create_app_body), (
        "app.py create_app() 內嚴禁私開 threading.Timer(，請一律經由 CloudWriteGateway 或 JobManager！"
    )

    # 2. 嚴格鎖定 app.py 內允許直呼 GAS 背景寫入方法的上限（禁止再新增任何繞道）
    assert len(re.findall(r"\.sync_mobile_newbooks\s*\(", app_src)) == 0, (
        "app.py 禁止直呼 sync_mobile_newbooks()，請一律使用 sync_engine.enqueue_mobile_newbooks()"
    )
    assert len(re.findall(r"\.sync_hidden_table\s*\(", app_src)) == 0, (
        "app.py 禁止直呼 sync_hidden_table()，請一律使用 CloudWriteGateway hidden_table 通道"
    )
    # v5.1.7 紅線 #1 零繞道：app.py 嚴禁直呼任一閘道收口之 GAS 寫入方法，全面經由 CloudWriteGateway！
    assert len(re.findall(r"\.update_cover_urls\s*\(", app_src)) == 0, (
        "app.py 禁止直呼 update_cover_urls()，請一律使用 sync_engine.enqueue_cover_urls() + flush_channel_now('cover_urls')"
    )
    assert len(re.findall(r"\.save_settings_backup\s*\(", app_src)) == 0, (
        "app.py 禁止直呼 save_settings_backup()，請一律使用 sync_engine.enqueue_settings_backup() + flush_channel_now('settings_backup')"
    )
    assert len(re.findall(r"\.sync_doujin_circles\s*\(", app_src)) == 0, (
        "app.py 禁止直呼 sync_doujin_circles()，請一律使用 CloudWriteGateway doujin_circles 通道"
    )
    assert len(re.findall(r"\.sync_tracked_series\s*\(", app_src)) == 0, (
        "app.py 禁止直呼 sync_tracked_series()，請一律使用 sync_engine.enqueue_tracked_series() + flush_channel_now('tracked_series')"
    )

    # 3. 驗證 04_資料字典表.md 已登錄最新 CloudWriteGateway 通道名稱
    dict_src = (ROOT / "docs" / "architecture" / "04_資料字典表.md").read_text(encoding="utf-8")
    for ch in ("settings_backup", "tracked_series", "doujin_circles", "hidden_table", "cover_urls", "mobile_newbooks"):
        assert f"`{ch}`" in dict_src, f"04_資料字典表.md 漏登錄 CloudWriteGateway 通道：`{ch}`"


def test_guard_mobile_css_and_markup_contract():
    """
    v5.0.13 守門：確保手機端（mobile_src/）書架封面卡片與全站共用樣式 100% 契約對齊，
    徹底杜絕封面原圖撐爆格線、購物籃彈不出、簽名卡橫擠或遺失 CSS 變數。
    """
    css = (ROOT / "mobile_src" / "styles.css").read_text(encoding="utf-8")
    shelf_js = (ROOT / "mobile_src" / "views" / "bookshelf.js").read_text(encoding="utf-8")

    # 1. 書架三欄網格必須使用 minmax(0,1fr) 防爆寬，且封面 img 必被限制為 cover 滿版
    assert "repeat(3,minmax(0,1fr))" in css, "mobile_src/styles.css .shelf-grid 必須使用 repeat(3,minmax(0,1fr)) 防止圖片撐爆螢幕！"
    assert ".shelf-cov img{" in css and "object-fit:cover" in css
    assert "aspect-ratio:2/3" in css

    # 2. bookshelf.js 嚴禁直接把 class='shelf-cov' 掛在 <img> 上（必須包在 <div class='shelf-cov'> 內）
    assert "<img class='shelf-cov" not in shelf_js, "bookshelf.js 禁止將 shelf-cov 直接掛在 <img>，必須以 <div class='shelf-cov'> 容器包覆！"
    assert "class='shelf-card'" in shelf_js and "class='shelf-cov" in shelf_js and "class='shelf-info'" in shelf_js
    assert "rawOv.cover_url" in shelf_js, "bookshelf.js 必須相容電腦端物件格式的 series_cover_overrides"

    # 3. 購物籃浮動列、標籤、統計卡與私密簽名卡樣式必齊備
    for required_rule in (".basket-bar.show{display:flex}", ".tag{", ".stat-val{", ".stat-lbl{", ".sig-card.priv", "--m-border:var(--m-bd)"):
        assert required_rule in css, f"mobile_src/styles.css 缺少必要契約樣式：{required_rule}"


def test_guard_rules_manifest_pipeline_end_to_end():
    """
    v5.0.14 守門 ①：強制驗證四端統一規則真相源（RuleEngine.export_manifest）端到端全鏈路閉環：
    1. export_manifest() 必含 routing / doujin / creators / series / category / affix，
       且 creators 必涵蓋「原作」「角色原案」「人設」等職稱雜訊詞；
    2. export_portable_rules() 必內嵌 rules_manifest（0 密鑰）；
    3. 電腦前端 (web/index.html + collection_hub.js)、擴充套件 (common.js)、GAS (Code.gs) 與手機端 (mobile_src/) 全數接通消費。
    """
    from core.config import export_portable_rules
    from core.rules import RuleEngine

    mf = RuleEngine.export_manifest({})
    for sec in ("routing", "doujin", "creators", "series", "category", "affix"):
        assert sec in mf, f"RuleEngine.export_manifest() 缺少規則區塊：{sec}"
    role_labels = set(mf["creators"].get("role_labels") or [])
    for tok in ("原作", "角色原案", "人設", "作者", "繪師"):
        assert tok in role_labels, f"creators.role_labels 缺少必濾職稱詞：{tok}"
    assert mf["creators"].get("role_prefix_regex")
    assert mf["category"].get("sensitive_regex")

    portable = export_portable_rules({"monthly_budget_limit": 1000})
    assert isinstance(portable.get("rules_manifest"), dict)
    assert "creators" in portable["rules_manifest"]

    # 驗證四端全部消費 rules_manifest
    html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    col_hub_js = (ROOT / "web" / "js" / "collection_hub.js").read_text(encoding="utf-8")
    ext_common = (ROOT / "browser_extension" / "common.js").read_text(encoding="utf-8")
    gas_src = (ROOT / "gas" / "Code.gs").read_text(encoding="utf-8")
    mob_state = (ROOT / "mobile_src" / "state.js").read_text(encoding="utf-8")
    mob_col = (ROOT / "mobile_src" / "views" / "collection.js").read_text(encoding="utf-8")

    assert 'api("/api/rules/manifest")' in html and "window.BT_RULES_MANIFEST" in html
    assert "refreshRulesManifest" in col_hub_js
    assert "manifest.creators" in ext_common and "_creatorRoleLabelSet" in ext_common
    assert "rules_manifest: rulesManifestMob" in gas_src and "ignored_persons: ignoredPersonsMob" in gas_src
    assert "_applyMobileRulesManifest(snap.rules_manifest, snap.ignored_persons)" in mob_state
    assert "isCreatorRoleNoiseMob" in mob_col and "isIgnoredCreatorMob" in mob_col


def test_guard_all_8_hidden_tables_wired_in_gateway():
    """
    v5.0.14 守門 ②：確保全部 8 張雲端隱藏／擴充備份表皆在 CloudWriteGateway 統一註冊與實作列建構器，
    且與 gas/Code.gs syncHiddenTable_ 的 8 張表 100% 一致。
    """
    import core.sync_engine as se_mod

    expected_8 = {
        "signatures_public",
        "signatures_private",
        "persons",
        "person_external_ids",
        "decisions",
        "series_relations",
        "source_links",
        "category_overrides",
    }
    assert set(se_mod.ALL_HIDDEN_CLOUD_TABLES) == expected_8
    se_src = (ROOT / "core" / "sync_engine.py").read_text(encoding="utf-8")
    for tname in expected_8:
        assert f'"{tname}"' in se_src, f"core/sync_engine.py 漏註冊隱藏表：{tname}"

    # 驗證 routes/series.py 與 routes/collection.py 異動點皆接上閘道
    series_src = (ROOT / "routes" / "series.py").read_text(encoding="utf-8")
    for tname in ("source_links", "series_relations", "decisions"):
        assert f'_enqueue_hidden_table("{tname}"' in series_src, f"routes/series.py 未將 {tname} 接入 CloudWriteGateway"

    col_src = (ROOT / "routes" / "collection.py").read_text(encoding="utf-8")
    assert '"person_ignore": ("decisions",)' in col_src
    assert '"person_delete_ignore": ("persons", "person_external_ids", "decisions")' in col_src


def test_guard_logger_uses_canonical_12_modules_only():
    """
    v5.0.14 / v5.1.7 守門 ③（紅線 #5）：強制 app.py、core/**/*.py、routes/**/*.py、scrapers/**/*.py
    呼叫 logger / log / _logger() 的 (info|success|warn|warning|error) 時一律使用標準 12 模組枚舉，
    嚴禁回流任何舊中文分類字串。
    """
    std12 = {
        "SYSTEM", "SYNC", "FETCH", "BOOKS", "SERIES", "DOUJIN",
        "COLLECTION", "MEDIA", "BARCODE", "EXTENSION", "MIGRATION", "RULES",
    }
    pat = re.compile(r'(?:logger|log|_logger\(\))\.(?:info|success|warn|warning|error)\(\s*(["\'])([^"\']+)\1')
    violations = []
    scan_files = (
        [ROOT / "app.py"]
        + sorted((ROOT / "core").rglob("*.py"))
        + sorted((ROOT / "routes").rglob("*.py"))
        + sorted((ROOT / "scrapers").rglob("*.py"))
    )
    for p in scan_files:
        txt = p.read_text(encoding="utf-8")
        for m in pat.finditer(txt):
            if m.group(2) not in std12:
                violations.append(f"{p.relative_to(ROOT)}:{m.group(2)}")
    assert not violations, f"偵測到未標準化之舊 LOG 模組分類（必用標準 12 模組枚舉）：{violations[:10]}"


def test_guard_mutating_gate_has_no_dangling_and_covers_cloud_writers():
    """
    v5.0.14 守門 ④（節點 C）：_SHEET_MUTATING_PATHS 嚴禁殘留不存在之死路由，
    且所有觸發雲端寫入之 POST/DELETE 端點必受 GAS 版本安全閘門納管。
    """
    app_src = (ROOT / "app.py").read_text(encoding="utf-8")
    m_gate = re.search(r"_SHEET_MUTATING_PATHS\s*=\s*\{([\s\S]*?)\}", app_src)
    assert m_gate
    gate_paths = set(re.findall(r'"([^"]+)"', m_gate.group(1)))

    flask_app = app_mod.create_app()
    registered_paths = {r.rule for r in flask_app.url_map.iter_rules()}
    dangling = sorted(p for p in gate_paths if p not in registered_paths)
    assert not dangling, f"_SHEET_MUTATING_PATHS 存在已刪除之死路由：{dangling}"

    must_cover = {
        "/api/persons",
        "/api/persons/ignored",
        "/api/persons/sync_from_library",
        "/api/persons/external_ids",
        "/api/signatures",
        "/api/signatures/sync_cloud",
        "/api/series/merge_dual",
        "/api/series/group",
        "/api/series/decide",
        "/api/series/decide/revoke",
        "/api/books/category_override",
        "/api/books/custom_categories",
        "/api/books/series_cover",
        "/api/covers/override",
        "/api/books/affix/settings",
    }
    missing = sorted(must_cover - gate_paths)
    assert not missing, f"_SHEET_MUTATING_PATHS 漏納管雲端寫入路由：{missing}"
    assert "_SHEET_MUTATING_DELETE_PREFIXES" in app_src


def test_guard_architecture_docs_no_obsolete_names_and_sync_routes():
    """
    v5.0.14 / v5.1.21 守門 ⑤（紅線 #9 ＋ #10）：確保架構四件套（01–04）與實際程式碼檔案樹、Blueprint 數量、路由、分頁名與契約 100% 同步：
    1. 03 與 04 不得殘留已更名之舊分頁名 `_人物主檔`（應為 `創作人主檔`）；
    2. 實際存在之全部 routes/*.py、core/*.py 與 scrapers/*.py 必登錄於 01，且 routes/*.py 總數與 01 註解「全部 N 支 Blueprint」一致；
    3. 實際存在之全部 routes/*.py 必登錄於 03，且 03 不得殘留過時互動說明；
    4. 04 必登錄 `rules_manifest`、`ignored_persons` 與全部 8 張 hidden_table 名稱。
    """
    d01 = (ROOT / "docs" / "architecture" / "01_目錄結構圖.md").read_text(encoding="utf-8")
    d03 = (ROOT / "docs" / "architecture" / "03_關係表總表與各目錄關係表.md").read_text(encoding="utf-8")
    d04 = (ROOT / "docs" / "architecture" / "04_資料字典表.md").read_text(encoding="utf-8")

    assert "_人物主檔" not in d03, "03_關係表總表仍殘留舊表名 _人物主檔（請改為 創作人主檔）"
    assert "同步至 `簽名收藏`／`_簽名收藏_私密`／`_人物主檔`" not in d04, "04_資料字典表仍殘留舊表名 _人物主檔"
    assert "Web App 掃碼選單" not in d03, "03_關係表總表殘留過時的 Telegram Web App 選單文案，請同步更新為原生互動選單"

    route_files = [fp for fp in sorted((ROOT / "routes").glob("*.py")) if fp.name != "__init__.py"]
    assert f"全部 {len(route_files)} 支 Blueprint" in d01, (
        f"01_目錄結構圖.md 的 Blueprint 總數註解未同步（實際為 {len(route_files)} 支）"
    )
    for fp in route_files:
        assert fp.name in d01, f"01_目錄結構圖.md 漏列實際路由檔：routes/{fp.name}"
        assert f"routes/{fp.name}" in d03, f"03_關係表總表漏列實際路由檔：routes/{fp.name}"

    for fp in sorted((ROOT / "core").glob("*.py")):
        if fp.name == "__init__.py":
            continue
        assert fp.name in d01, f"01_目錄結構圖.md 漏列實際核心模組：core/{fp.name}"

    for fp in sorted((ROOT / "scrapers").glob("*.py")):
        if fp.name.startswith("_"):
            continue
        assert fp.name in d01, f"01_目錄結構圖.md 漏列實際書源／書目模組：scrapers/{fp.name}"

    for tok in ("rules_manifest", "ignored_persons", "decisions", "series_relations", "source_links", "category_overrides", "BOOK_FLAG_FIELDS"):
        assert tok in d04, f"04_資料字典表.md 漏登錄標準契約名詞：{tok}"


def test_guard_book_flag_fields_consistency():
    """
    v5.0.15 守門（紅線 #1 ＋ 節點 A）：強制驗證全系統書籍狀態旗標統一註冊表（BOOK_FLAG_FIELDS）端到端一致：
    1. RuleEngine.export_manifest()["book_flags"] 必須輸出全部註冊欄位與簽名偵測／排除／去除正則；
    2. web/index.html 必須消費 book_flags、renderBookFlagToggleBtn、toggleNbRowSigned、toggleNbStep3Signed 與 #bv-signed-book/#bv-completed-book；
    3. app.py 全部 6 大寫入入口必須統一經由 resolve_book_flag_updates() 或 normalize_signed_flag()，不得各自手寫散落字串清單；
    4. 04_資料字典表.md 必須登錄 BOOK_FLAG_FIELDS 與每個旗標的英文 updates 鍵與中文欄名。
    """
    from core.rules import RuleEngine
    from core.rules.title import BOOK_FLAG_FIELDS

    manifest = RuleEngine.export_manifest({})
    bf = manifest.get("book_flags") or {}
    fields = bf.get("fields") or []
    assert len(fields) >= 2
    manifest_keys = {f["key"] for f in fields}
    reg_keys = {f["key"] for f in BOOK_FLAG_FIELDS}
    assert manifest_keys == reg_keys, f"book_flags 註冊表與 manifest 不一致：{reg_keys} vs {manifest_keys}"
    assert bf.get("signed_detect_regex") and bf.get("signed_exclude_regex") and bf.get("signed_strip_regex")
    assert bf.get("signed_compound_strip_regex") and bf.get("signed_bare_start_regex") and bf.get("signed_bare_end_regex")

    html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    for token in (
        "m.book_flags",
        "isSignedTitleJs",
        "extractSignedCleanupJs",
        "stripSignedMarkersJs",
        "renderBookFlagToggleBtn",
        "toggleNbRowSigned",
        "toggleNbStep3Signed",
        "nb-subtab-signed",
        "bv-signed-book",
        "bv-completed-book",
        "eb-reading-note",
        "eb-finished-date",
        "v510_ux_studio.js",
    ):
        assert token in html, f"web/index.html 缺少統一書籍旗標／v5.1.0 介面元件或函式：{token}"

    app_src = (ROOT / "app.py").read_text(encoding="utf-8")
    assert "resolve_book_flag_updates(" in app_src
    assert app_src.count("resolve_book_flag_updates(") >= 7, (
        "app.py 全 6 大寫入入口必須全面透過 resolve_book_flag_updates() 處理旗標"
    )
    assert "normalize_signed_flag(" in app_src

    d04 = (ROOT / "docs" / "architecture" / "04_資料字典表.md").read_text(encoding="utf-8")
    assert "BOOK_FLAG_FIELDS" in d04
    for f in BOOK_FLAG_FIELDS:
        assert f["key"] in d04 and f["sheet_col"] in d04, f"04_資料字典表.md 缺少旗標 {f}"


def _wcag_contrast_ratio(hex1: str, hex2: str) -> float:
    def _lum(hx: str) -> float:
        h = hx.strip().lstrip("#")
        if len(h) == 3:
            h = "".join(c * 2 for c in h)
        r, g, b = int(h[0:2], 16) / 255.0, int(h[2:4], 16) / 255.0, int(h[4:6], 16) / 255.0
        def _lin(c: float) -> float:
            return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
        return 0.2126 * _lin(r) + 0.7152 * _lin(g) + 0.0722 * _lin(b)
    l1, l2 = _lum(hex1), _lum(hex2)
    hi, lo = max(l1, l2), min(l1, l2)
    return (hi + 0.05) / (lo + 0.05)


def test_guard_no_undefined_css_vars_and_all_11_themes_wcag_contrast():
    """
    v5.1.0 / v5.1.16 設計總監對比度與唯一主題源守門：
    1. 禁止 web/index.html 使用未定義的 var(--surface) 或內聯重複寫死 html[data-style="eslite"]（必由 web/css/themes.css 統一提供）；
    2. 強制驗證 11 套旗艦風格 × 深淺雙模式（桌機 22 組於 web/css/themes.css ＋ 手機 22 組於 mobile_src/styles.css）之主字／底色、主字／卡片、按鈕字／主色對比度皆 >= 4.5:1；
    3. 驗證淺色模式 .status-pill.active-normal / vip / tracked / wishlist / purchased 皆明確設定實心背景色。
    """
    html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    themes_css = (ROOT / "web" / "css" / "themes.css").read_text(encoding="utf-8")
    mob_css = (ROOT / "mobile_src" / "styles.css").read_text(encoding="utf-8")

    assert "var(--surface)" not in html, "web/index.html 不得使用未定義變數 var(--surface)，請改用 var(--panel-solid)！"
    assert f'/static/css/themes.css?v={app_mod.APP_VERSION}' in html, "web/index.html 必須載入統一配色檔 /static/css/themes.css?v=..."
    assert 'html[data-style="eslite"] {' not in html, "web/index.html 禁止重複內聯手寫主題色票，請統一由 core/rules/themes.py 產出 web/css/themes.css！"

    for pill_cls in ("active-all", "active-vip", "active-tracked", "active-normal", "active-wishlist", "active-purchased"):
        pat = rf'html\[data-theme="light"\]\s+\.status-pill\.{pill_cls}[^{{]*\{{[^}}]*background\s*:'
        assert re.search(pat, html), f"淺色模式 .status-pill.{pill_cls} 缺少明確 background，可能造成白底白字！"

    expected_styles = (
        "eslite", "linear", "bookwalker", "gallery",
        "soft_mist", "warm_paper", "kyoto_moss", "midnight_study",
        "vintage_library", "sakura_washi", "cyber_neon",
    )

    def _extract_vars(css_text: str, selector_regex: str) -> dict:
        m = re.search(selector_regex + r"\s*\{([^}]*)\}", css_text)
        assert m, f"找不到樣式區塊：{selector_regex}"
        return dict(re.findall(r"(--[a-z0-9\-]+)\s*:\s*(#[0-9a-fA-F]{3,6})\b", m.group(1)))

    for sid in expected_styles:
        assert f'data-style-card="{sid}"' in html, f"設定頁缺少主題預覽卡：{sid}"
        assert f'value="{sid}"' in html, f"頂部風格選單缺少主題：{sid}"
        for mode_label, sel in (
            ("dark", rf'html\[data-style="{sid}"\](?!\[data-theme)'),
            ("light", rf'html\[data-style="{sid}"\]\[data-theme="light"\]'),
        ):
            v = _extract_vars(themes_css, sel)
            for req in ("--bg", "--panel-solid", "--text", "--primary", "--primary-fg"):
                assert req in v, f"桌機主題 {sid} ({mode_label}) 缺少變數 {req}"
            assert _wcag_contrast_ratio(v["--text"], v["--bg"]) >= 4.5, f"桌機 {sid}({mode_label}) text/bg 對比不足"
            assert _wcag_contrast_ratio(v["--text"], v["--panel-solid"]) >= 4.5, f"桌機 {sid}({mode_label}) text/panel 對比不足"
            assert _wcag_contrast_ratio(v["--primary-fg"], v["--primary"]) >= 4.5, f"桌機 {sid}({mode_label}) primary-fg/primary 對比不足"

        for mode_label, sel in (
            ("dark", rf"html\[data-style='{sid}'\](?!\[data-theme)"),
            ("light", rf"html\[data-style='{sid}'\]\[data-theme='light'\]"),
        ):
            mv = _extract_vars(mob_css, sel)
            for req in ("--m-bg", "--m-card", "--m-txt", "--m-pri", "--m-pfg"):
                assert req in mv, f"手機主題 {sid} ({mode_label}) 缺少變數 {req}"
            assert _wcag_contrast_ratio(mv["--m-txt"], mv["--m-bg"]) >= 4.5, f"手機 {sid}({mode_label}) txt/bg 對比不足"
            assert _wcag_contrast_ratio(mv["--m-txt"], mv["--m-card"]) >= 4.5, f"手機 {sid}({mode_label}) txt/card 對比不足"
            assert _wcag_contrast_ratio(mv["--m-pfg"], mv["--m-pri"]) >= 4.5, f"手機 {sid}({mode_label}) pfg/pri 對比不足"


def test_guard_no_dangling_getelementbyid_dereferences_and_window_state():
    """
    v5.1.0 啟動防呆守門：
    1. 確保 web/index.html 匯出 window.state = state，讓外部 web/js/*.js 模組正常存取狀態；
    2. 禁止 web/index.html 對不存在的 DOM ID 直接 .value / .checked / .textContent / .innerHTML / .style 存取（杜絕 loadConfig 崩潰導致全頁空白）。
    """
    html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    assert "window.state = state;" in html, "web/index.html 必須匯出 window.state = state 供外部模組使用！"

    dom_ids = set(re.findall(r'\bid="([^"]+)"', html))
    dom_ids |= set(re.findall(r"\bid='([^']+)'", html))
    dom_ids |= set(re.findall(r'id=\\"([^\\"]+)\\"', html))

    dangling = []
    for m in re.finditer(r'document\.getElementById\(["\']([^"\']+)["\']\)\.(value|checked|textContent|innerHTML|style|addEventListener)\b', html):
        gid = m.group(1)
        if gid not in dom_ids:
            ln = html[:m.start()].count("\n") + 1
            dangling.append(f"L{ln}: #{gid}.{m.group(2)}")
    assert not dangling, f"web/index.html 存在指向不存在 DOM ID 的無保護直接存取（將導致初始化中斷）：{dangling}"


def test_guard_gas_cover_url_map_safe_across_schema_expansion():
    """
    v5.1.6 手機封面防清空守門：
    確保 gas/Code.gs 的 readExistingCoverUrlMap_() 嚴禁寫死 `cols < MOBILE_INDEX_HEADERS.length`
    （否則日後只要擴充欄位就會把 _BookTracker手機精簡索引 的第 23 欄封面網址全數洗空！），
    必須僅檢查 `cols < 23` 並依實際 `cols` 讀取。
    """
    gs = (ROOT / "gas" / "Code.gs").read_text(encoding="utf-8")
    m = re.search(r"function readExistingCoverUrlMap_\(ss\)\s*\{([\s\S]*?)^\}", gs, re.M)
    assert m, "找不到 gas/Code.gs 的 readExistingCoverUrlMap_(ss)"
    body = m.group(1)
    assert "cols < MOBILE_INDEX_HEADERS.length" not in body, (
        "readExistingCoverUrlMap_ 不可比較 MOBILE_INDEX_HEADERS.length，擴欄時會清空既有封面網址！"
    )
    assert "cols < 23" in body, "readExistingCoverUrlMap_ 必須檢查 cols < 23（第 23 欄 cover_url）"
    assert "getRange(2, 1, sh.getLastRow() - 1, cols)" in body, "readExistingCoverUrlMap_ 必須依實際欄數 cols 讀取！"


def test_guard_unified_cloud_pull_cover_push_and_signature_lifecycle():
    """
    v5.1.6 統一路徑永久守門（防改 A 漏 B）：
    1. app.py 全檔僅允許唯一雲端狀態拉取對口 _pull_cloud_state() 呼叫 .get_state()（總計 1 處），
       並透過 _save_sheet_state_with_meta(..., from_cloud=True) 統一觸發 _auto_heal_mobile_cover_urls_if_needed()；
    2. app.py 與 routes/*.py 嚴禁直呼 .update_cover_urls()，一律走 CloudWriteGateway P4 cover_urls；
    3. 全 7 大書籍異動／刪除／退回入口皆必須呼叫 _sync_signatures_after_book_updates() 連動簽名收藏館。
    """
    app_src = (ROOT / "app.py").read_text(encoding="utf-8")
    tree = ast.parse(app_src, filename="app.py")

    # 1. app.py 僅 _pull_cloud_state() 可呼叫 .get_state()
    get_state_callers = []
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef):
            for sub in ast.walk(node):
                if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Attribute) and sub.func.attr == "get_state":
                    if node.name != "create_app":
                        get_state_callers.append(node.name)
    assert get_state_callers == ["_pull_cloud_state"], (
        f"app.py 出現繞過 _pull_cloud_state() 的散落 gas.get_state() 呼叫：{get_state_callers}"
    )

    # 確認 _save_sheet_state_with_meta 內建 from_cloud 自癒與 /api/gas/verify_version 觸發自癒
    func_map = {n.name: n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}
    save_src = ast.get_source_segment(app_src, func_map["_save_sheet_state_with_meta"]) or ""
    assert "from_cloud" in save_src and "_auto_heal_mobile_cover_urls_if_needed" in save_src, (
        "_save_sheet_state_with_meta 必須支援 from_cloud=True 並統一觸發 _auto_heal_mobile_cover_urls_if_needed()"
    )
    ver_src = ast.get_source_segment(app_src, func_map["api_gas_verify_version"]) or ""
    assert "_auto_heal_mobile_cover_urls_if_needed" in ver_src, (
        "api_gas_verify_version 解鎖時必須觸發 _auto_heal_mobile_cover_urls_if_needed()"
    )

    # 2. routes/*.py 亦零直呼 update_cover_urls()
    for fp in sorted((ROOT / "routes").glob("*.py")):
        rsrc = fp.read_text(encoding="utf-8")
        assert ".update_cover_urls(" not in rsrc, f"routes/{fp.name} 禁止直呼 update_cover_urls()"

    # 3. 7 大書籍異動入口皆須接通 _sync_signatures_after_book_updates()
    required_sig_sync_routes = (
        "api_sheet_update_book",
        "api_sheet_batch_update_books",
        "api_sheet_normalize_books",
        "api_books_affix_commit_strip",
        "api_sheet_delete_book",
        "api_sheet_revert_purchased",
        "api_doujin_purge_cancelled",
    )
    missing_hooks = []
    for fname in required_sig_sync_routes:
        fn_node = func_map.get(fname)
        if fn_node is None:
            missing_hooks.append(f"{fname}(不存在)")
            continue
        fsrc = ast.get_source_segment(app_src, fn_node) or ""
        if "_sync_signatures_after_book_updates(" not in fsrc:
            missing_hooks.append(fname)
    assert not missing_hooks, f"以下書籍異動入口漏接簽名收藏館連動 _sync_signatures_after_book_updates()：{missing_hooks}"


def test_guard_cross_platform_calendar_safemode_and_note_tags():
    """
    v5.1.6 跨端一致性與規則唯一源守門：
    1. RuleEngine.export_manifest() 必須輸出 note_tags（finished_date_regex / event_note_regex），
       且電腦端 v510_ux_studio.js 與手機端 mobile_src/state.js 皆須消費 note_tags；
    2. mobile_src/views/*.js 全站封面嚴禁出現繞過 loadCoverIntoImg() 的裸 <img src=...>；
    3. mobile_src/views/{bookshelf,wishlist,more,collection,scan}.js 全部須尊重 _mSafeMode 安全模糊遮罩；
    4. 電腦端與手機端月曆皆必須具備「點日期格展開當日完整書單」與「入手／完讀當月明細清單」，且電腦端不可再手寫創作者排除正則。
    """
    from core.rules import RuleEngine

    mf = RuleEngine.export_manifest()
    nt = mf.get("note_tags") or {}
    assert nt.get("finished_date_regex") and nt.get("event_note_regex"), "rules_manifest 缺少 note_tags 統一規則！"

    ux_js = (ROOT / "web" / "js" / "v510_ux_studio.js").read_text(encoding="utf-8")
    assert "note_tags" in ux_js, "v510_ux_studio.js 必須消費 BT_RULES_MANIFEST.note_tags！"
    assert "openCalendarDayModal" in ux_js and "bt-cal-month-list" in ux_js, "電腦端月曆缺少單日彈窗或當月明細！"
    assert "isDesktopSafeBlurActive" in ux_js and "isRowSensitiveDesktop" in ux_js, "電腦端看板／月曆缺少安全模糊遮罩！"
    assert "isCreatorExcludedByManifest" in ux_js and "原作|作者|繪師|插畫" not in ux_js, "電腦端展覽海報不可手寫重複的創作者排除正則！"

    mob_state = (ROOT / "mobile_src" / "state.js").read_text(encoding="utf-8")
    assert "note_tags" in mob_state, "mobile_src/state.js 必須消費 _rulesManifest.note_tags！"

    mob_more = (ROOT / "mobile_src" / "views" / "more.js").read_text(encoding="utf-8")
    assert "openMobileCalDaySheet" in mob_more and "本月入手書單明細" in mob_more, "手機端月曆缺少單日抽屜或當月明細！"

    for view_name in ("bookshelf.js", "wishlist.js", "more.js", "collection.js", "scan.js"):
        vsrc = (ROOT / "mobile_src" / "views" / view_name).read_text(encoding="utf-8")
        assert "_mSafeMode" in vsrc, f"mobile_src/views/{view_name} 缺少 _mSafeMode 安全模糊遮罩！"
        for idx, ln in enumerate(vsrc.splitlines(), 1):
            if "<img" in ln and "src=" in ln and "data-src" not in ln and "data-sig-src" not in ln and "data-cal-src" not in ln:
                raise AssertionError(f"mobile_src/views/{view_name}:{idx} 禁止裸 <img src=...> 繞過 loadCoverIntoImg()：{ln.strip()}")


def test_guard_five_channels_unified_and_zombie_cleaned():
    """
    v5.1.7 五大通道全面統一 ＋ 殭屍碼永久清零守門：
    1. 通知通道：core/notifier.py 僅允許唯一一處 requests.post(（位於 send_discord_webhook），禁止自寫重複 Discord HTTP 發送；
    2. 本機資料儲存通道：app.py 僅允許唯一一處 set_kv("sheet_state", ...)（位於 _save_sheet_state_with_meta），
       routes/*.py 嚴禁直接 set_kv("sheet_state", ...)；
    3. 規則通道：web/index.html 必須消費 BT_RULES_MANIFEST.book_flags 與 note_tags，禁止殘留舊硬編碼「当選者用」簽名正則與寫死 [完讀:...] 正則；
    4. 已清除之殭屍檔案、孤兒路由與歷史 GAS/手機函式不得回流。
    """
    # 1. 通知通道唯一化
    notifier_src = (ROOT / "core" / "notifier.py").read_text(encoding="utf-8")
    post_calls = re.findall(r"requests\.post\s*\(", notifier_src)
    assert len(post_calls) == 1, f"core/notifier.py 僅允許 1 處統一 requests.post(，實際：{len(post_calls)}"
    assert "def send_discord_webhook(" in notifier_src

    # 2. 本機 sheet_state 儲存唯一化
    app_src = (ROOT / "app.py").read_text(encoding="utf-8")
    ss_writes_app = re.findall(r'set_kv\(\s*["\']sheet_state["\']', app_src)
    assert len(ss_writes_app) == 1, (
        f"app.py 僅允許 _save_sheet_state_with_meta 內 1 處 set_kv('sheet_state')，實際：{len(ss_writes_app)}"
    )
    for fp in sorted((ROOT / "routes").glob("*.py")):
        rsrc = fp.read_text(encoding="utf-8")
        assert not re.search(r'set_kv\(\s*["\']sheet_state["\']', rsrc), (
            f"routes/{fp.name} 禁止直接 set_kv('sheet_state')，請統一透過 BT_CTX['save_sheet_state']！"
        )

    # 3. 規則通道：web/index.html 消費 book_flags 與 note_tags
    html_src = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    assert "_detectSignedTitleByManifestJs" in html_src, "web/index.html 缺少 _detectSignedTitleByManifestJs 統一簽名規則消費！"
    assert "サイン|直筆|簽名|親簽|当選者用" not in html_src, "web/index.html 禁止殘留舊硬編碼簽名正則（含当選者用）！"
    assert r"\[完讀:" not in html_src, "web/index.html 禁止硬編碼 [完讀:...] 正則，請一律消費 BT_RULES_MANIFEST.note_tags！"

    # 4. 殭屍代碼不可回流
    assert not (ROOT / "core" / "photo_recognizer.py").exists(), "core/photo_recognizer.py 已正式移除，禁止回流！"
    sched_src = (ROOT / "core" / "scheduler.py").read_text(encoding="utf-8")
    for dead_fn in ("register_windows_task", "remove_windows_task", "get_windows_task_status"):
        assert dead_fn not in sched_src, f"core/scheduler.py 禁止回流已移除之方案 C 函式：{dead_fn}"
    for dead_app in ("/api/discord/sync", "/api/books/clear_dismissed", "def _bg_sync_circles_sheet"):
        assert dead_app not in app_src, f"app.py 禁止回流已清理之殭屍端點／函式：{dead_app}"
    gs_src = (ROOT / "gas" / "Code.gs").read_text(encoding="utf-8")
    for dead_gs in (
        "function hasProcessedOpId_(",
        "function mobileLookupBook(",
        "function mobileMarkPurchased(",
        "function mobileQuickAddPurchased(",
        "function mobileGetFullBootstrap(",
        "function mobileRevertPurchased(",
    ):
        assert dead_gs not in gs_src, f"gas/Code.gs 禁止回流已清理之殭屍函式：{dead_gs}"


def test_guard_browser_extension_v507_unified_popup_and_concise_buttons():
    """
    v5.1.8 / 套件 v5.0.7 介面整合守門：
    1. popup.html 具備精簡 3 區架構（#btn-open-home、#btn-toggle-settings、#settings-drawer、#ctx-card、
       #btn-sync-all-nb 合併新書同步、#maint-details 折疊維護區）；
    2. popup.js 支援一鍵順序同步博客來＋BW、依分頁自動偵測情境卡與紅燈自動展開維護區；
    3. 哈密瓜與虎之穴商品頁對已收錄社團呈現「✓ 社團已收錄」淡化標記，且按鈕文案簡潔統一。
    """
    pop_html = (ROOT / "browser_extension" / "popup.html").read_text(encoding="utf-8")
    for required_id in (
        'id="btn-open-home"',
        'id="btn-toggle-settings"',
        'id="settings-drawer"',
        'id="ctx-card"',
        'id="btn-sync-all-nb"',
        'id="btn-sync-books-nb"',
        'id="btn-sync-bw-nb"',
        'id="maint-details"',
        'id="maint-badge"',
    ):
        assert required_id in pop_html, f"popup.html 缺少 v5.0.7 必要介面元素：{required_id}"

    pop_js = (ROOT / "browser_extension" / "popup.js").read_text(encoding="utf-8")
    for tok in ("detectActiveTabContext", "btn-sync-all-nb", "updateMaintBadge", "required_extension_version"):
        assert tok in pop_js, f"popup.js 缺少 v5.0.7 必要函式／標記：{tok}"

    for fname in ("content_melonbooks.js", "content_toranoana.js"):
        csrc = (ROOT / "browser_extension" / fname).read_text(encoding="utf-8")
        assert "✓ 社團已收錄" in csrc, f"{fname} 缺少已收錄社團淡化按鈕狀態！"
        assert "收錄／更新本頁社團（立即同步試算表）" not in csrc, f"{fname} 仍有未精簡之舊版超長按鈕文案！"

    # v5.1.9 套件一鍵覆蓋防呆回歸守門：確認彈窗必用獨立 bundled_version、頂部跳轉必切 connect 子分頁
    html_src = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    assert "state._extStatus.bundled_version" in html_src
    assert "setSettingsSub('connect')" in html_src
    assert "res.needs_dir_config" in html_src

    # v5.1.10 / v5.1.11 全系統 100% 統一自動展開＋內層滾動 sentinel 零回拉＋編輯原位不收縮守門
    assert "window.setupAutoLoadObserver = setupAutoLoadObserver;" in html_src
    assert "window.captureScrollAnchor = captureScrollAnchor;" in html_src
    assert "window.restoreScrollAnchor = restoreScrollAnchor;" in html_src
    # 內層滾動表格必具獨立 wrapper id 且 sentinel 位於 tbody 內，嚴禁外層 #doujin-load-more-wrap 造成滾輪回拉
    for tok in (
        'id="doujin-table-wrap"',
        'id="gaps-table-wrap"',
        'id="cover-failure-table-wrap"',
        'setupAutoLoadObserver("doujin_circles"',
        'setupAutoLoadObserver("creators_overview"',
        'setupAutoLoadObserver("gaps"',
        'setupAutoLoadObserver("cover_failures"',
        'setupAutoLoadObserver("shelf_circles"',
        'setupAutoLoadObserver("bookshelf"',
        "state._doujinEditAnchor",
        "state._gapEditAnchor",
    ):
        assert tok in html_src, f"web/index.html 缺少統一自動展開／內層滾動標記：{tok}"
    assert 'id="doujin-load-more-wrap"' not in html_src, "同人社團 sentinel 不可置於 .table-wrap 外側（會觸發滾動回拉）！"
    for banned in ("list.slice(0, 200)", "filtered.slice(0, 150)", "rows.slice(0, 200)", "entries.slice(0, 200)", "entries.slice(0, 80)"):
        assert banned not in html_src, f"web/index.html 仍殘留硬上限截斷 {banned}，必採統一自動展開！"

    col_js = (ROOT / "web" / "js" / "collection_hub.js").read_text(encoding="utf-8")
    for tok in (
        'setupAutoLoadObserver("collection_persons"',
        'setupAutoLoadObserver("collection_signatures"',
        "window.captureScrollAnchor",
        "window.restoreScrollAnchor",
        'data-row-anchor="person:',
        'data-row-anchor="sig:',
    ):
        assert tok in col_js, f"collection_hub.js 缺少統一自動展開／原位還原標記：{tok}"
    assert "const sy = window.scrollY;" not in col_js, "collection_hub.js 不可在自動展開回呼使用 window.scrollTo（會與滾輪衝突回拉）！"

    sh_js = (ROOT / "web" / "js" / "series_hub.js").read_text(encoding="utf-8")
    for tok in ('setupAutoLoadObserver("series_hub_similar"', 'setupAutoLoadObserver("series_hub_decisions"'):
        assert tok in sh_js, f"series_hub.js 缺少統一自動展開標記：{tok}"
    for banned in ("pairs.slice(0, 30)", "decisions.slice(0, 12)"):
        assert banned not in sh_js, f"series_hub.js 仍殘留硬上限截斷 {banned}！"

    ux_js = (ROOT / "web" / "js" / "v510_ux_studio.js").read_text(encoding="utf-8")
    assert 'setupAutoLoadObserver("wl_board_"' in ux_js, "v510_ux_studio.js 待購看板缺少統一自動展開！"
    assert "arr.slice(0, 60)" not in ux_js, "v510_ux_studio.js 待購看板仍殘留硬上限 arr.slice(0, 60)！"

    # 手機端（mobile_src/）全視圖統一自動展開＋同步保留滾軸守門
    m_state = (ROOT / "mobile_src" / "state.js").read_text(encoding="utf-8")
    m_shelf = (ROOT / "mobile_src" / "views" / "bookshelf.js").read_text(encoding="utf-8")
    m_wl = (ROOT / "mobile_src" / "views" / "wishlist.js").read_text(encoding="utf-8")
    m_col = (ROOT / "mobile_src" / "views" / "collection.js").read_text(encoding="utf-8")
    assert "function setupMobileAutoLoad(" in m_state
    assert "savedScrollY" in m_state
    assert "setupMobileAutoLoad(" in m_shelf
    assert "singleSlice.slice(0, 90)" not in m_shelf
    assert "setupMobileAutoLoad(" in m_wl
    assert "list.slice(0, 120)" not in m_wl and "list.slice(0, 60)" not in m_wl
    assert "setupMobileAutoLoad(" in m_col
    for banned in ("arr.slice(0, 100)", "filteredC.slice(0, 120)", "sigs.slice(0, 100)"):
        assert banned not in m_col, f"mobile_src/views/collection.js 仍殘留硬上限 {banned}！"


def test_guard_v5112_unified_rollback_isbn_creator_cards_and_storage():
    """
    v5.1.12 / GAS v5.0.15 全面收斂守門：
    1. 統一儲存路徑（data/backups/{db,sheets}、data/cache/scrapers、data/media/creators）與 media_vault 4 分區；
    2. 統一回滾核心 RollbackManager（SQLite undo_snapshots）＋ routes/rollback.py 納入 _SHEET_MUTATING_PATHS；
    3. 統一 12 大創作者平台註冊表＋3 款贊助徽章風格透過 /api/rules/manifest 單一真相源匯出；
    4. ISBN 誤植分流與精靈防誤擊（底部弱化按鈕＋8 秒反悔條＋單頁拆群彈窗）＋ 系列中心行內群組編修；
    5. 手機端 GAS v5.0.15 同步 14 欄 PERSONS_HEADERS 與海報圖卡／最愛分群／多平台贊助。
    """
    from core.media_vault import VALID_ZONES
    from core.rules import RuleEngine

    assert "creators" in VALID_ZONES
    manifest = RuleEngine.export_manifest({})
    plats = manifest["creators"]["platforms"]
    plat_keys = {p["key"] for p in plats}
    for req_p in ("pixiv", "x", "fanbox", "patreon", "fantia", "fanza", "dlsite", "booth", "skeb", "discord", "youtube", "site"):
        assert req_p in plat_keys, f"rules_manifest 缺少標準創作者平台：{req_p}"
    assert manifest["creators"]["default_sponsor_badge_style"] == "royal"

    app_src = (ROOT / "app.py").read_text(encoding="utf-8")
    assert '"/api/rollback/restore"' in app_src
    assert 'get_backups_dir("sheets")' in app_src
    assert "data\" / \"sheet_backups" not in app_src, "app.py 不可再寫入舊散落路徑 data/sheet_backups！"

    html_src = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    for tok in ("nb-subtab-isbn", "nb-ignore-undo-bar", "nb-btn-ignore-muted", "nb-split-group-modal", "lookupNbRowIsbn", "openLogsRollbackCenter"):
        assert tok in html_src, f"web/index.html 缺少 v5.1.12 必備元件：{tok}"

    logs_js = (ROOT / "web" / "js" / "logs_center.js").read_text(encoding="utf-8")
    assert "/api/rollback/list" in logs_js and "/api/rollback/restore" in logs_js

    sh_js = (ROOT / "web" / "js" / "series_hub.js").read_text(encoding="utf-8")
    assert "replace_members: true" in sh_js and "data-edit-gid" in sh_js

    col_js = (ROOT / "web" / "js" / "collection_hub.js").read_text(encoding="utf-8")
    for tok in ("btc-poster-card", "btc-sup-royal", "/api/persons/sponsor_badge_style", "/api/persons/sync_favorites_vip", "event.stopPropagation()"):
        assert tok in col_js, f"collection_hub.js 缺少海報圖卡／贊助徽章標記：{tok}"
    # v5.1.13 防回歸守門：.btc-poster-foot 嚴禁加 onclick="event.stopPropagation()"，否則卡片底部編輯／拆分／排除／刪除按鈕會完全無反應！
    assert 'class="btc-poster-foot" onclick="event.stopPropagation()' not in col_js, (
        ".btc-poster-foot 嚴禁使用 inline event.stopPropagation()，否則事件委派會攔截不到 ✏️ 編輯等按鈕點擊！"
    )

    # v5.1.13–v5.1.14 雙軌備份（雲端輕量 0 圖＋本地完整路徑含 4 區圖實體）、一鍵智慧恢復與全儲存路徑單一真相源守門
    sp_js = (ROOT / "web" / "js" / "sync_panel.js").read_text(encoding="utf-8")
    for tok in (
        "/api/backup/export", "/api/backup/inspect", "/api/backup/restore", "/api/backup/download/",
        "/api/backup/browse_dir", "backup_manifest.json", "sp-exp-portable-cfg", "sp-exp-full-cfg",
        "sp-full-dir", "sp-bak-full-cfg", "全部已下載書籍封面圖",
    ):
        assert tok in sp_js, f"web/js/sync_panel.js 缺少雙軌備份／一鍵恢復介面標記：{tok}"
    assert "書店書封快取" not in sp_js, "sync_panel.js 不得使用誤導文案「書店書封快取」，必正名為「全部已下載書籍封面圖」！"

    # v5.1.15 防回歸守門：嚴禁在 JS 範本字串內誤寫未跳脫 Markdown 反引號（如 `.zip` / `.btenc`）導致執行期 TypeError 讓整個卡片消失！
    bt_trap_re = re.compile(r"`\.(zip|btenc|db|json|webp|png|jpg|exe|gs)`")
    js_scan_targets = (
        [ROOT / "web" / "index.html"]
        + sorted((ROOT / "web" / "js").glob("*.js"))
        + sorted((ROOT / "mobile_src").rglob("*.js"))
        + sorted((ROOT / "browser_extension").glob("*.js"))
    )
    for fp in js_scan_targets:
        m_trap = bt_trap_re.search(fp.read_text(encoding="utf-8"))
        assert m_trap is None, f"{fp.relative_to(ROOT)} 偵測到未跳脫反引號 {m_trap.group(0)}，將觸發 tagged-template 執行期 TypeError！"
    exp_src = (ROOT / "core" / "export_service.py").read_text(encoding="utf-8")
    assert "booktracker_backup_bundle_v2" in exp_src and "backup_manifest.json" in exp_src
    assert "def get_backups_dir(" not in exp_src, "core/export_service.py 禁止重複定義 get_backups_dir()，必複用 core/paths.py！"
    assert "from core.paths import get_backups_dir" in exp_src

    series_src = (ROOT / "routes" / "series.py").read_text(encoding="utf-8")
    assert 'get_backups_dir("config")' in series_src, "routes/series.py 歸檔 config.legacy.json 必統一寫入 data/backups/config/！"

    mv_src = (ROOT / "core" / "media_vault.py").read_text(encoding="utf-8")
    assert '("covers", "creators", "collection_public")' in mv_src, "core/media_vault.py 公開統計與分享列表必須納入 creators 分區！"

    assert "get_exports_dir()" in app_src and "tidy_legacy_data_files()" in app_src, "app.py 必須統一使用 core/paths.py get_exports_dir() 與 tidy_legacy_data_files()！"

    gas_src = (ROOT / "gas" / "Code.gs").read_text(encoding="utf-8")
    for tok in ('"is_favorite"', '"favorite_group"', '"is_supporting"', '"support_platforms_json"', '"avatar_media"', '"banner_media"'):
        assert tok in gas_src, f"gas/Code.gs PERSONS_HEADERS 缺少擴充欄位：{tok}"
    m_col = (ROOT / "mobile_src" / "views" / "collection.js").read_text(encoding="utf-8")
    assert "mposter" in m_col and "msup-pill" in m_col and "mplat-pill" in m_col
    # v5.1.16 / GAS v5.0.16 主題適配守門：桌機與手機創作者海報圖卡必跟隨 11 套主題變數，禁止寫死深色 #141926 或 #312e81
    assert "background: #141926" not in col_js and "#312e81" not in col_js, "collection_hub.js 創作者圖卡必須跟隨網頁主題變數！"
    assert "background: var(--panel-solid);" in col_js and "html[data-theme=\"light\"] .btc-poster-scrim" in col_js
    m_css_src = (ROOT / "mobile_src" / "styles.css").read_text(encoding="utf-8")
    assert "background:#141926" not in m_css_src and "background:var(--m-card)" in m_css_src
    assert "html[data-theme='light'] .mposter-scrim" in m_css_src
    assert "#312e81" not in m_col, "mobile_src/views/collection.js 創作者圖卡必須使用主題適配 fallback 類別！"


def test_guard_v5117_rules_ssot_semantic_surfaces_and_toast_zindex():
    """
    v5.1.17 永久架構守門：
    1. 書名／集數／旗標規則統一由 core/rules/title.py 輸出至桌面 web/js/book_rules.js 與手機 mobile_src/state.js；
       簽名書顯示／篩選／計數／收容嚴格只認 Y 欄（explicit_column_only），禁止繞道偷用書名關鍵字亮徽章。
    2. core/rules/themes.py 之深／淺 4 組語意表面色槽（SURFACE_SEMANTIC_PALETTES）全部通過 WCAG >= 4.5:1 對比檢查。
    3. 永久禁止 web/index.html（HTML/JS 區）與 web/js/*.js 殘留行內寫死深色半透明底色（避免淺色主題灰底藍字）。
    4. 永久守門 #toast z-index >= 9000（確保系統提示永遠浮於一／二級彈窗霧化層之上）。
    """
    from core.rules.themes import SURFACE_SEMANTIC_PALETTES
    from core.rules.title import BOOK_FLAG_DISPLAY_POLICY

    assert BOOK_FLAG_DISPLAY_POLICY == "explicit_column_only"

    # 1. WCAG >= 4.5:1 for all 8 dark/light surface semantic slots
    def _hex_lum(h: str) -> float:
        h = h.lstrip("#")
        rgb = [int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4)]
        lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
        return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]

    def _ratio(a: str, b: str) -> float:
        la, lb = _hex_lum(a), _hex_lum(b)
        hi, lo = max(la, lb), min(la, lb)
        return (hi + 0.05) / (lo + 0.05)

    for mode in ("dark", "light"):
        pal = SURFACE_SEMANTIC_PALETTES[mode]
        for kind in ("ok", "warn", "danger", "info"):
            bg = pal[f"--surface-{kind}-bg"]
            fg = pal[f"--surface-{kind}-fg"]
            cr = _ratio(bg, fg)
            assert cr >= 4.5, f"SURFACE_SEMANTIC_PALETTES[{mode}][{kind}] 對比度不足（{cr:.2f} < 4.5）：{fg} on {bg}"

    # 2. 禁止前端 HTML/JS 行內寫死深色半透明底色
    dark_inline_re = re.compile(
        r"rgba\(\s*(?:15\s*,\s*23\s*,\s*42|2\s*,\s*6\s*,\s*23|30\s*,\s*41\s*,\s*59|"
        r"20\s*,\s*83\s*,\s*45|127\s*,\s*29\s*,\s*29|153\s*,\s*27\s*,\s*27|"
        r"180\s*,\s*83\s*,\s*9|120\s*,\s*53\s*,\s*15|30\s*,\s*58\s*,\s*138)\s*,[^)]+\)"
    )
    html_full = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    style_end = html_full.index("</style>")
    html_body = html_full[style_end:]
    bad_html = dark_inline_re.findall(html_body)
    assert not bad_html, f"web/index.html HTML/JS 區域殘留行內寫死深色底色（請改用 themes.css 語意變數）：{bad_html[:5]}"
    for js_fp in sorted((ROOT / "web" / "js").glob("*.js")):
        bad_js = dark_inline_re.findall(js_fp.read_text(encoding="utf-8"))
        assert not bad_js, f"web/js/{js_fp.name} 殘留行內寫死深色底色：{bad_js[:5]}"

    # 3. #toast z-index 必 >= 9000（高於所有一／二級 modal-backdrop）
    m_toast = re.search(r"#toast\s*\{([^}]*)\}", html_full[:style_end])
    assert m_toast, "找不到 #toast 樣式定義"
    m_z = re.search(r"z-index\s*:\s*(\d+)", m_toast.group(1))
    assert m_z and int(m_z.group(1)) >= 9000, f"#toast z-index 過低（{m_z.group(1) if m_z else 'none'}），會被彈窗霧化遮擋！"

    # 4. 全端嚴格簽名判定與規則單一真相源
    assert '/static/js/book_rules.js?v=5.1.24' in html_full
    assert "window.BTBookRules.isConfirmedSigned" in html_full
    doujin_py = (ROOT / "core" / "doujin.py").read_text(encoding="utf-8")
    assert "is_confirmed_signed_book" in doujin_py
    assert 'any(\n                k in title for k in ("サイン"' not in doujin_py
    m_state = (ROOT / "mobile_src" / "state.js").read_text(encoding="utf-8")
    assert "// === BOOK_RULES_START ===" in m_state and "return btIsConfirmedSigned(b);" in m_state


def test_guard_v5118_unified_notifier_scrapers_and_telegram():
    """
    v5.1.18 永久架構守門：
    1. 統一通知通道：除 core/notifier.py 外，嚴禁任何 app.py / routes/*.py / core/*.py 繞道直呼 Discord Webhook；
       除 core/notifier.py 與 core/telegram_bot.py 外，嚴禁任何 Python 模組直呼 api.telegram.org。
    2. 誠品舊端點歸零：全專案 scrapers/、app.py、gas/Code.gs、mobile_src/ 不得再殘留已除役之 athena.eslite.com/api/v2/search。
    3. 5 大通用書目／ISBN 查詢庫模組化：ncl_isbn / sanmin / taaze / openbd / google_books 必存在於 scrapers/ 且具 module_kind=='catalog'。
    4. Telegram 4 項敏感憑證必全部列於 core/export_service.py _CONFIG_SECRET_FIELDS["notifications"]，確保乾淨分享包與去密鑰備份 0 外洩。
    5. app.py 不得再殘留寫死之 _search_openbd / _run_ncl_isbn / _run_sanmin / _run_taaze / _run_google_books 函式。
    """
    from core.export_service import _NESTED_SECRET_CONFIG_KEYS
    from core.scraper_loader import load_external_scrapers

    # 1. 統一通知通道守門
    py_scan = [ROOT / "app.py"] + sorted((ROOT / "routes").glob("*.py")) + sorted((ROOT / "core").glob("*.py"))
    for fp in py_scan:
        src = fp.read_text(encoding="utf-8")
        if fp.name not in ("notifier.py", "config.py"):
            assert "discord.com/api/webhooks" not in src, f"{fp} 禁止繞道直呼 Discord Webhook，請走 core/notifier.py"
        if fp.name not in ("notifier.py", "telegram_bot.py"):
            assert "api.telegram.org" not in src, f"{fp} 禁止繞道直呼 Telegram API，請走 core/notifier.py 或 core/telegram_bot.py"

    # 2. 誠品舊 API 歸零
    eslite_scan = [ROOT / "app.py", ROOT / "gas" / "Code.gs", ROOT / "scrapers" / "eslite.py", ROOT / "mobile_src" / "views" / "scan.js"]
    for fp in eslite_scan:
        src = fp.read_text(encoding="utf-8")
        assert "athena.eslite.com/api/v2/search" not in src, f"{fp} 殘留已除役之誠品舊搜尋 API，請改用 holmes.eslite.com/v1/search"

    # 3. 5 大通用書目查詢庫已抽離並可由統一載入器載入
    loaded = {s.store_id: s for s in load_external_scrapers()}
    for cid in ("ncl_isbn", "sanmin", "taaze", "openbd", "google_books"):
        assert cid in loaded, f"缺少通用書目查詢模組 scrapers/{cid}.py"
        sc = loaded[cid]
        assert not sc.load_error, f"scrapers/{cid}.py 載入異常：{sc.load_error}"
        assert sc.module_kind == "catalog", f"scrapers/{cid}.py 必須標記 MODULE_KIND='catalog'"
        assert sc.supports_new_books is False and sc.supports_search is True

    # 4. Telegram 密鑰受保護
    notif_secrets = set(_NESTED_SECRET_CONFIG_KEYS.get("notifications") or ())
    for sk in ("telegram_bot_token", "telegram_chat_id", "telegram_allowed_chat_ids", "telegram_webhook_secret"):
        assert sk in notif_secrets, f"敏感欄位 notifications.{sk} 未納入 _NESTED_SECRET_CONFIG_KEYS"

    # 5. app.py 不再殘留寫死的 5 大查詢來源，且 Telegram 規則 100% 委派唯一真相源
    app_src = (ROOT / "app.py").read_text(encoding="utf-8")
    for dead_fn in ("def _search_openbd(", "def _run_ncl_isbn(", "def _run_sanmin(", "def _run_taaze(", "def _run_google_books("):
        assert dead_fn not in app_src, f"app.py 仍殘留應已抽離至 scrapers/ 的 {dead_fn}"
    assert "dispatch_scraper_health_alert(" in app_src, "app.py 書源失敗告警必須走統一 dispatch_scraper_health_alert()"
    tg_py = (ROOT / "core" / "telegram_bot.py").read_text(encoding="utf-8")
    assert "is_confirmed_signed_book(" in tg_py, "core/telegram_bot.py 簽名書計數必須委派 core.rules.title.is_confirmed_signed_book"
    assert '"books.telegram.quick_add"' in tg_py and '"barcode.telegram.decode_photo"' in tg_py
    m_tg_add = re.search(r"def _telegram_quick_add_book[\s\S]{0,2500}", app_src)
    assert m_tg_add and "resolve_book_flag_updates(" in m_tg_add.group(0), "app.py _telegram_quick_add_book 必須呼叫統一 resolve_book_flag_updates"
    gas_src = (ROOT / "gas" / "Code.gs").read_text(encoding="utf-8")
    m_tg_gas = re.search(r"function tgRenderMenuView_[\s\S]*$", gas_src)
    assert m_tg_gas and "normalizeSignedJs_(" in m_tg_gas.group(0), "gas/Code.gs Telegram 統計與簽名選單必須呼叫統一 normalizeSignedJs_"
    # 6. Telegram 掃碼 Web App 網址契約必對齊 ?page=mobile，且 inline_keyboard 禁止 web_app（確保群組 0 BUTTON_TYPE_INVALID）
    from core.telegram_bot import build_main_menu_markup, resolve_scanner_webapp_url
    u_mob = resolve_scanner_webapp_url({"gas_url": "https://script.google.com/macros/s/TEST/exec", "gas_token": "sec123"})
    assert "page=mobile" in u_mob and "token=sec123" in u_mob, f"Telegram 掃碼網址必須帶 page=mobile 與 token：{u_mob}"
    grp_mk = build_main_menu_markup(scanner_url=u_mob, chat_id="-1001234567890")
    for row in grp_mk["inline_keyboard"]:
        for btn in row:
            assert "web_app" not in btn, f"Telegram inline 按鈕禁止使用 web_app（會導致群組報 BUTTON_TYPE_INVALID）：{btn}"
    assert '"web_app"' not in tg_py, "core/telegram_bot.py 禁止於 inline 按鈕使用 web_app，請統一使用標準 url 外部開啟"
    m_tg_all = re.search(r"function tgScannerBtn_[\s\S]*$", gas_src)
    assert m_tg_all and "web_app" not in m_tg_all.group(0), "gas/Code.gs Telegram 區塊禁止使用 web_app（群組不相容）"











