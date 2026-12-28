"""統一背景任務中心路由（routes/jobs.py，v4.14.0）。"""

from __future__ import annotations

from flask import Blueprint, current_app, jsonify, request

from core.job_manager import get_job_manager

bp = Blueprint("bt_jobs", __name__)


def _jm():
    ctx = current_app.config.get("BT_CTX") or {}
    return ctx.get("job_manager") or get_job_manager()


@bp.route("/api/jobs", methods=["GET"])
def api_list_jobs():
    active_only = str(request.args.get("active_only") or "").strip().lower() in ("1", "true", "yes")
    try:
        limit = max(1, min(100, int(request.args.get("limit", "30"))))
    except Exception:
        limit = 30
    jobs = _jm().list_jobs(active_only=active_only, limit=limit)
    active_count = sum(1 for j in jobs if j.get("status") in ("queued", "running"))
    return jsonify({"ok": True, "jobs": jobs, "active_count": active_count})


@bp.route("/api/jobs/<job_id>", methods=["GET"])
def api_get_job(job_id: str):
    job = _jm().get_job(job_id)
    if not job:
        return jsonify({"ok": False, "error": f"找不到背景任務：{job_id}"}), 404
    return jsonify({"ok": True, "job": job})


@bp.route("/api/jobs/<job_id>/stop", methods=["POST"])
def api_stop_job(job_id: str):
    res = _jm().stop_job(job_id)
    return jsonify(res), (200 if res.get("ok") else 404)
