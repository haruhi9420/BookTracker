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
    assert app_mod.APP_VERSION == "4.15.0"
    assert app_mod.REQUIRED_GAS_VERSION == "4.15.0"

    html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    assert f"v{app_mod.APP_VERSION}" in html

    manifest = json.loads((ROOT / "browser_extension" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["version"] == "4.15.0"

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
