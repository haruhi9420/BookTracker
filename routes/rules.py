"""統一規則引擎與外附同人爬蟲路由（routes/rules.py，v4.14.0）。"""

from __future__ import annotations

from flask import Blueprint, jsonify, request

from core.config import load_config
from core.rules import RuleEngine
from core.scraper_loader import load_doujin_scrapers

bp = Blueprint("bt_rules", __name__)


@bp.route("/api/rules/manifest", methods=["GET"])
def api_rules_manifest():
    """輸出統一規則引擎 Manifest，供前端、瀏覽器擴充套件（common.js）與手機端同步使用。"""
    cfg = load_config()
    manifest = RuleEngine.export_manifest(cfg)
    return jsonify({"ok": True, "manifest": manifest, "manifest_hash": manifest.get("manifest_hash", "")})


@bp.route("/api/rules/evaluate", methods=["POST"])
def api_rules_evaluate():
    """以統一規則引擎試算單筆書籍／同人資訊（書名解析、外傳判定、商業社判定、創作者分流、實體／電子分流）。"""
    data = request.get_json(silent=True) or {}
    cfg = load_config()
    result = RuleEngine.evaluate(data, cfg=cfg)
    return jsonify({"ok": True, "result": result})


@bp.route("/api/scrapers/doujin", methods=["GET"])
def api_list_doujin_scrapers():
    """列出外附 scrapers/doujin/*.py 同人爬蟲模組狀態與版號。"""
    force = str(request.args.get("reload") or "").strip().lower() in ("1", "true", "yes")
    items = [s.to_meta() for s in load_doujin_scrapers(force_reload=force)]
    return jsonify({"ok": True, "scrapers": items})
