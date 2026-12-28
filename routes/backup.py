"""每日精簡 SQLite 備份、Google Drive 備份與 500 萬格試算表配額監控路由（routes/backup.py，v4.14.0）。"""

from __future__ import annotations

from pathlib import Path
from flask import Blueprint, current_app, jsonify, request

from core.config import load_config, save_config
from core.db.connection import get_db_path
from core.export_service import (
    get_backups_dir,
    list_local_backups,
    restore_backup_to_path,
    run_daily_backup_pipeline,
)
from core.logger import get_action_logger

bp = Blueprint("bt_backup", __name__)


def _get_gas():
    ctx = current_app.config.get("BT_CTX") or {}
    fn = ctx.get("get_gas")
    return fn() if callable(fn) else None


def _logger():
    ctx = current_app.config.get("BT_CTX") or {}
    return ctx.get("logger") or get_action_logger()


@bp.route("/api/backup/status", methods=["GET"])
def api_backup_status():
    cfg = load_config()
    db_cfg = dict(cfg.get("drive_backup") or {})
    local_list = list_local_backups()
    return jsonify({
        "ok": True,
        "config": {
            "enabled": bool(db_cfg.get("enabled", True)),
            "local_keep_count": int(db_cfg.get("local_keep_count") or 7),
            "drive_keep_count": int(db_cfg.get("drive_keep_count") or 30),
            "encrypt_enabled": bool(db_cfg.get("encrypt_enabled", False)),
            "has_password": bool(str(cfg.get("drive_backup_password") or "").strip()),
            "folder_name": str(db_cfg.get("folder_name") or "BookTracker_Backups"),
            "last_backup_at": str(db_cfg.get("last_backup_at") or ""),
            "last_drive_file_id": str(db_cfg.get("last_drive_file_id") or ""),
            "last_drive_folder_url": str(db_cfg.get("last_drive_folder_url") or ""),
            "last_drive_error": str(db_cfg.get("last_drive_error") or ""),
            "last_backup_filename": str(db_cfg.get("last_backup_filename") or ""),
        },
        "local_backups": local_list,
        "local_count": len(local_list),
        "backups_dir": str(get_backups_dir()),
    })


@bp.route("/api/backup/config", methods=["POST"])
def api_backup_config():
    data = request.get_json(silent=True) or {}
    patch_db = {}
    if "enabled" in data:
        patch_db["enabled"] = bool(data["enabled"])
    if "local_keep_count" in data:
        patch_db["local_keep_count"] = max(1, min(90, int(data["local_keep_count"] or 7)))
    if "drive_keep_count" in data:
        patch_db["drive_keep_count"] = max(1, min(365, int(data["drive_keep_count"] or 30)))
    if "encrypt_enabled" in data:
        patch_db["encrypt_enabled"] = bool(data["encrypt_enabled"])
    if "folder_name" in data and str(data["folder_name"]).strip():
        patch_db["folder_name"] = str(data["folder_name"]).strip()[:80]

    save_payload = {}
    if patch_db:
        save_payload["drive_backup"] = patch_db
    if "password" in data:
        save_payload["drive_backup_password"] = str(data.get("password") or "")
    if save_payload:
        save_config(save_payload)
        _logger().success("SYNC", "sync.backup.config", "已更新每日精簡 SQLite 與 Google Drive 備份設定")
    return api_backup_status()


@bp.route("/api/sync/backup_db_now", methods=["POST"])
def api_backup_db_now():
    data = request.get_json(silent=True) or {}
    upload_to_drive = bool(data.get("upload_to_drive", True))
    cfg = load_config()
    gas = _get_gas()
    res = run_daily_backup_pipeline(
        gas_client=gas,
        cfg=cfg,
        upload_to_drive=upload_to_drive,
    )
    if not res.get("ok"):
        _logger().error("SYNC", "sync.backup.failed", f"資料庫快照備份失敗：{res.get('error')}")
        return jsonify(res), 400

    drive_info = res.get("drive") or {}
    drive_ok = bool(drive_info.get("uploaded"))
    drive_err = "" if drive_ok else str(drive_info.get("error") or "")
    drive_folder_url = str(drive_info.get("folder_url") or "")
    patch_bak = {
        "last_backup_at": res.get("created_at", ""),
        "last_backup_filename": res.get("filename", ""),
        "last_drive_file_id": str(drive_info.get("file_id") or ""),
        "last_drive_error": drive_err,
    }
    if drive_folder_url:
        patch_bak["last_drive_folder_url"] = drive_folder_url
    save_config({"drive_backup": patch_bak})

    enc_tag = "（已加密）" if res.get("encrypted") else ""
    if drive_ok:
        _logger().success(
            "SYNC",
            "sync.backup.done",
            f"已完成精簡 DB 快照 {res['filename']}（{res['size_bytes'] / 1024:.1f} KB{enc_tag} ＋ 已上傳 Google Drive）",
            details=drive_folder_url,
        )
    elif upload_to_drive and drive_err:
        _logger().warn(
            "SYNC",
            "sync.backup.drive_warn",
            f"本機精簡快照 {res['filename']} 已完成（{res['size_bytes'] / 1024:.1f} KB{enc_tag}），但 Google Drive 上傳未成功",
            details=drive_err,
        )
    else:
        _logger().success(
            "SYNC",
            "sync.backup.done",
            f"已完成本機精簡 DB 快照 {res['filename']}（{res['size_bytes'] / 1024:.1f} KB{enc_tag}）",
        )
    return jsonify(res)


@bp.route("/api/backup/restore", methods=["POST"])
def api_backup_restore():
    """從本機備份檔（.db.zip 或 .db.zip.btenc）解密並還原資料庫（還原前自動備份現有 DB）。"""
    data = request.get_json(silent=True) or {}
    fname = Path(str(data.get("filename") or "")).name
    if not fname or not fname.startswith("BookTracker_DB_"):
        return jsonify({"ok": False, "error": "無效的備份檔名"}), 400
    bpath = get_backups_dir() / fname
    if not bpath.exists():
        return jsonify({"ok": False, "error": f"找不到備份檔：{fname}"}), 404
    pwd = str(data.get("password") or "")
    if not pwd and fname.endswith(".btenc"):
        pwd = str(load_config().get("drive_backup_password") or "")
    try:
        res = restore_backup_to_path(bpath, get_db_path(), password=pwd)
        if res.get("ok"):
            _logger().warn("SYNC", "sync.backup.restore", f"已從備份檔還原 SQLite 資料庫：{fname}")
            return jsonify(res)
        return jsonify(res), 400
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400


@bp.route("/api/sheet/quota", methods=["GET"])
def api_sheet_quota():
    """查詢 Google 試算表 500 萬儲存格配額使用率（唯讀呼叫 GAS get_sheet_quota）。"""
    gas = _get_gas()
    if gas is None or not gas.is_configured():
        return jsonify({"ok": False, "error": "尚未設定 Google Apps Script 網址"}), 400
    try:
        q = gas.get_sheet_quota()
        return jsonify({"ok": True, "quota": q})
    except Exception as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
