"""多區永久圖庫與隱私隔離存取路由（routes/media.py，v4.14.0）。"""

from __future__ import annotations

from flask import Blueprint, jsonify, request, send_file

from core.media_vault import (
    VALID_ZONES,
    get_media_vault_stats,
    resolve_media_path,
    save_media_image,
)

bp = Blueprint("bt_media", __name__)


@bp.route("/api/media/stats", methods=["GET"])
def api_media_stats():
    pub_mode = str(request.args.get("public_mode") or "").strip().lower() in ("1", "true", "yes")
    return jsonify({"ok": True, **get_media_vault_stats(include_private=not pub_mode)})


@bp.route("/api/media/<zone>/<media_key>", methods=["GET"])
def api_serve_media(zone: str, media_key: str):
    pub_mode = str(request.args.get("public_mode") or "").strip().lower() in ("1", "true", "yes")
    p = resolve_media_path(zone, media_key, public_display_mode=pub_mode)
    if p is None:
        return jsonify({"ok": False, "error": "找不到媒體圖片或公開模式已隔離私密圖區"}), 404
    return send_file(str(p), mimetype="image/webp")


@bp.route("/api/media/upload", methods=["POST"])
def api_upload_media():
    zone = str(request.form.get("zone") or "collection_public").strip().lower()
    if zone not in VALID_ZONES:
        return jsonify({"ok": False, "error": f"無效的媒體分區：{zone}"}), 400
    f = request.files.get("file")
    if not f:
        return jsonify({"ok": False, "error": "缺少上傳圖片 file"}), 400
    raw = f.read()
    if not raw or len(raw) > 20 * 1024 * 1024:
        return jsonify({"ok": False, "error": "圖片檔案為空或超過 20 MB 上限"}), 400
    try:
        res = save_media_image(zone, raw, preferred_key=str(request.form.get("media_key") or "").strip())
        return jsonify(res)
    except Exception as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
