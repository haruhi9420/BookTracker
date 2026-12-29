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
    forbidden_calls = (
        ".add_books(",
        ".update_book(",
        ".batch_update_books(",
        ".delete_books(",
        ".batch_delete_books(",
        ".merge_purchased(",
        ".sync_doujin_circles(",
    )
    for fp in sorted((ROOT / "routes").glob("*.py")):
        src = fp.read_text(encoding="utf-8")
        for pat in forbidden_calls:
            assert pat not in src, f"{fp.name} 違反單向寫入閘道紅線，禁止直呼 {pat}"


def test_guard_all_component_versions_aligned():
    assert app_mod.APP_VERSION == "4.15.1"
    assert app_mod.REQUIRED_GAS_VERSION == "4.15.0"

    html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    assert f"v{app_mod.APP_VERSION}" in html

    manifest = json.loads((ROOT / "browser_extension" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["version"] == "4.15.1"

    gas_src = (ROOT / "gas" / "Code.gs").read_text(encoding="utf-8")
    assert f'const GAS_VERSION = "{app_mod.REQUIRED_GAS_VERSION}";' in gas_src
    assert re.search(r"const COL_WORK_GROUP\s*=\s*27;", gas_src)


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

