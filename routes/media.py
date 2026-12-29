"""多區永久圖庫、隱私隔離存取與封面下載失敗帳本路由（routes/media.py，v5.0.3）。"""

from __future__ import annotations

from typing import Any, Dict, List

from flask import Blueprint, current_app, jsonify, request, send_file

from core.cover_vault import (
    COVER_FAILURE_LEDGER_KEY,
    record_cover_failure,
    record_cover_success,
    resolve_local_cover_path,
    save_cover_from_url_detailed,
    set_cover_permanent_skip,
    summarize_cover_failure_ledger,
)
from core.logger import get_action_logger
from core.media_vault import (
    VALID_ZONES,
    get_media_vault_stats,
    resolve_media_path,
    save_media_image,
)
from core.storage import LocalStorage

bp = Blueprint("bt_media", __name__)


def _storage() -> LocalStorage:
    ctx = current_app.config.get("BT_CTX") or {}
    return ctx.get("storage") or LocalStorage()


def _logger():
    ctx = current_app.config.get("BT_CTX") or {}
    return ctx.get("logger") or get_action_logger()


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


@bp.route("/api/media/cover_failures", methods=["GET"])
def api_get_cover_failures():
    """v5.0.3：查詢封面下載失敗與永久跳過帳本（自動清理本機已補到圖的項目）。"""
    st = _storage()
    ledger = dict(st.get_kv(COVER_FAILURE_LEDGER_KEY) or {})
    custom_keys = set(st.get_kv("custom_cover_keys") or [])
    cleaned = False
    for ck in list(ledger.keys()):
        if ck in custom_keys or resolve_local_cover_path(ck):
            ledger.pop(ck, None)
            cleaned = True
    if cleaned:
        st.set_kv(COVER_FAILURE_LEDGER_KEY, ledger)
    summary = summarize_cover_failure_ledger(ledger)
    return jsonify({"ok": True, **summary})


@bp.route("/api/media/cover_failures/skip", methods=["POST"])
def api_skip_cover_failure():
    """v5.0.3：將指定封面鍵設為「永久跳過」或「取消跳過（恢復重試）」，支援單筆或批次。"""
    data = request.get_json(silent=True) or {}
    st = _storage()
    logger = _logger()
    ledger = dict(st.get_kv(COVER_FAILURE_LEDGER_KEY) or {})
    perm_skip = bool(data.get("permanent_skip", True))
    keys_raw = data.get("cover_keys")
    if isinstance(keys_raw, list) and keys_raw:
        keys = [str(k or "").strip() for k in keys_raw if str(k or "").strip()]
    else:
        one = str(data.get("cover_key") or "").strip()
        keys = [one] if one else []
    if not keys:
        return jsonify({"ok": False, "error": "請提供 cover_key 或 cover_keys"}), 400

    updated: List[Dict[str, Any]] = []
    for ck in keys:
        ent = set_cover_permanent_skip(
            ledger,
            ck,
            perm_skip,
            title=str(data.get("title") or ""),
            store=str(data.get("store") or ""),
            isbn=str(data.get("isbn") or ""),
            url=str(data.get("url") or ""),
            reason=str(data.get("reason") or ""),
        )
        updated.append(ent)
    st.set_kv(COVER_FAILURE_LEDGER_KEY, ledger)
    act_lbl = "設為永久跳過" if perm_skip else "取消永久跳過（恢復重試）"
    titles_preview = "、".join(f"《{x.get('title') or x.get('cover_key')}》" for x in updated[:5])
    logger.info(
        "MEDIA",
        "media.cover_failures.skip",
        f"🖼️ 已將 {len(updated)} 筆封面失敗紀錄{act_lbl}：{titles_preview}" + ("…" if len(updated) > 5 else ""),
    )
    return jsonify({"ok": True, "updated": len(updated), **summarize_cover_failure_ledger(ledger)})


@bp.route("/api/media/cover_failures/retry", methods=["POST"])
def api_retry_cover_failures():
    """v5.0.3：立即手動重試指定封面或全部非永久跳過的失敗項目（上限 30 筆），回傳逐筆結果並記錄 LOG。"""
    data = request.get_json(silent=True) or {}
    st = _storage()
    logger = _logger()
    ledger = dict(st.get_kv(COVER_FAILURE_LEDGER_KEY) or {})
    custom_keys = set(st.get_kv("custom_cover_keys") or [])
    retry_all = bool(data.get("retry_all", False))
    single_key = str(data.get("cover_key") or "").strip()

    targets: List[Dict[str, Any]] = []
    if retry_all:
        for k, v in ledger.items():
            if isinstance(v, dict) and not v.get("permanent_skip"):
                targets.append(dict(v, cover_key=k))
        targets = targets[:30]
    elif single_key:
        ent = ledger.get(single_key)
        if not isinstance(ent, dict):
            return jsonify({"ok": False, "error": f"找不到失敗紀錄：{single_key}"}), 404
        targets.append(dict(ent, cover_key=single_key))
    else:
        return jsonify({"ok": False, "error": "請指定 cover_key 或設定 retry_all=true"}), 400

    succeeded: List[str] = []
    failed: List[str] = []
    for t in targets:
        ck = str(t.get("cover_key") or "").strip()
        title = str(t.get("title") or ck).strip()
        url = str(t.get("last_url") or "").strip()
        if ck in custom_keys or resolve_local_cover_path(ck):
            record_cover_success(ledger, ck)
            succeeded.append(f"・《{title}》｜本機已有封面（已除名）")
            continue
        saved_u, reason = save_cover_from_url_detailed(url, ck, overwrite=False)
        if saved_u:
            record_cover_success(ledger, ck)
            succeeded.append(f"・《{title}》｜下載成功")
        else:
            ent_u = record_cover_failure(
                ledger,
                cover_key=ck,
                title=title,
                store=str(t.get("store") or ""),
                isbn=str(t.get("isbn") or ""),
                url=url,
                reason=reason,
                source=str(t.get("source") or "manual_retry"),
            )
            failed.append(
                f"・《{title}》｜原因：{reason}｜累計失敗 {ent_u['fail_count']} 次（下次重試：{ent_u['next_retry_at']}）｜網址：{url}"
            )

    st.set_kv(COVER_FAILURE_LEDGER_KEY, ledger)
    detail_blocks: List[str] = []
    if succeeded:
        detail_blocks.append(f"【重試成功（{len(succeeded)} 筆）】\n" + "\n".join(succeeded))
    if failed:
        detail_blocks.append(f"【重試仍失敗（{len(failed)} 筆）】\n" + "\n".join(failed))
    msg = f"🔄 手動重試失敗封面完成：共 {len(targets)} 筆（成功 {len(succeeded)} 筆・仍失敗 {len(failed)} 筆）"
    if failed:
        logger.warn("MEDIA", "media.cover_failures.retry", msg, details="\n\n".join(detail_blocks))
    else:
        logger.success("MEDIA", "media.cover_failures.retry", msg, details="\n\n".join(detail_blocks))
    return jsonify({
        "ok": True,
        "retried": len(targets),
        "succeeded": len(succeeded),
        "failed": len(failed),
        "failed_details": failed,
        **summarize_cover_failure_ledger(ledger),
    })
