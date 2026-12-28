"""LOG 中心與大小封存歸檔路由（routes/logs.py，v4.14.0）。"""

from __future__ import annotations

import os
from flask import Blueprint, current_app, jsonify, request

from core.config import save_config
from core.logger import get_action_logger
from core.paths import get_logs_dir

bp = Blueprint("bt_logs", __name__)


def _logger():
    ctx = current_app.config.get("BT_CTX") or {}
    return ctx.get("logger") or get_action_logger()


@bp.route("/api/logs", methods=["GET"])
def api_get_logs():
    level = request.args.get("level", "")
    category = request.args.get("category", "")
    module = request.args.get("module", "")
    trace_id = request.args.get("trace_id", "")
    keyword = request.args.get("keyword", "")
    try:
        limit = int(request.args.get("limit", "300"))
    except Exception:
        limit = 300
    return jsonify({
        "ok": True,
        **_logger().query(
            level=level,
            category=category,
            module=module,
            trace_id=trace_id,
            keyword=keyword,
            limit=limit,
        ),
    })


@bp.route("/api/logs/ingest", methods=["POST"])
def api_logs_ingest():
    """接收瀏覽器擴充套件或前端模組回報的結構化事件紀錄，統一納入 LOG 中心。"""
    data = request.get_json(silent=True) or {}
    items = data.get("entries") if isinstance(data.get("entries"), list) else [data]
    lg = _logger()
    written = 0
    for item in items[:50]:
        if not isinstance(item, dict):
            continue
        msg = str(item.get("message") or "").strip()
        if not msg:
            continue
        lg.log(
            str(item.get("level") or "INFO"),
            str(item.get("module") or item.get("category") or "EXTENSION"),
            str(item.get("action") or "extension.event"),
            msg,
            str(item.get("details") or ""),
            trace_id=str(item.get("trace_id") or ""),
            source=str(item.get("source") or data.get("source") or "browser_extension"),
        )
        written += 1
    return jsonify({"ok": True, "written": written})


@bp.route("/api/logs/archives", methods=["GET"])
def api_logs_archives():
    return jsonify({"ok": True, **_logger().list_archives()})


@bp.route("/api/logs/archives/<path:filename>", methods=["GET"])
def api_logs_archive_search(filename: str):
    level = request.args.get("level", "")
    category = request.args.get("category", "")
    keyword = request.args.get("keyword", "")
    trace_id = request.args.get("trace_id", "")
    try:
        limit = int(request.args.get("limit", "300"))
    except Exception:
        limit = 300
    res = _logger().search_archive(
        filename,
        level=level,
        category=category,
        keyword=keyword,
        trace_id=trace_id,
        limit=limit,
    )
    return jsonify(res), (200 if res.get("ok") else 404)


@bp.route("/api/logs/rotate_now", methods=["POST"])
def api_logs_rotate_now():
    return jsonify(_logger().rotate_now(reason="manual"))


@bp.route("/api/logs/clear", methods=["POST"])
def api_clear_logs():
    return jsonify({"ok": True, **_logger().clear()})


@bp.route("/api/logs/ack_errors", methods=["POST"])
def api_ack_log_errors():
    data = request.get_json(silent=True) or {}
    entry_id = None if data.get("all") else data.get("id")
    ack_res = _logger().ack_errors(entry_id=int(entry_id) if entry_id is not None else None)
    return jsonify({"ok": True, **ack_res})


@bp.route("/api/logs/config", methods=["GET", "POST"])
def api_logs_config():
    lg = _logger()
    if request.method == "GET":
        return jsonify({"ok": True, "config": lg.get_config(), **lg.list_archives()})
    data = request.get_json(force=True) or {}
    updated = lg.update_config(
        max_entries=data.get("max_entries"),
        memory_hot_limit=data.get("memory_hot_limit"),
        max_file_mb=data.get("max_file_mb"),
        max_archive_total_mb=data.get("max_archive_total_mb"),
        archive_overflow_policy=data.get("archive_overflow_policy"),
    )
    save_config({"logging": updated})
    lg.success(
        "SYSTEM",
        "system.logs.config",
        f"已更新 LOG 設定：熱快取 {updated['max_entries']} 筆｜單檔 {updated['max_file_mb']} MB｜封存總上限 {updated['max_archive_total_mb']} MB（{updated['archive_overflow_policy']}）",
    )
    return jsonify({"ok": True, "max_entries": updated["max_entries"], "config": updated, **lg.query(limit=200)})


@bp.route("/api/logs/open_folder", methods=["POST"])
def api_open_logs_folder():
    ctx = current_app.config.get("BT_CTX") or {}
    fn_logs_dir = ctx.get("get_logs_dir") or get_logs_dir
    d = fn_logs_dir()
    try:
        if os.name == "nt":
            os.startfile(str(d))  # type: ignore[attr-defined]
        return jsonify({"ok": True, "path": str(d)})
    except Exception as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
