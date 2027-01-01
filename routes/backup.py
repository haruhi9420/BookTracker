"""每日精簡 SQLite＋個人圖片＋設定檔備份、選擇性匯出、一鍵智慧恢復、Google Drive 備份與 500 萬格配額監控路由（routes/backup.py，v5.1.13）。"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from flask import Blueprint, current_app, jsonify, request, send_file

from core.config import get_config_path, load_config, save_config
from core.db.connection import get_db_path
from core.export_service import (
    _is_backup_filename,
    create_slim_sqlite_backup,
    inspect_backup_bytes,
    list_local_backups,
    restore_backup_bytes,
    restore_backup_to_path,
    run_daily_backup_pipeline,
)
from core.logger import get_action_logger
from core.paths import get_backups_dir

bp = Blueprint("bt_backup", __name__)


def _get_gas():
    ctx = current_app.config.get("BT_CTX") or {}
    fn = ctx.get("get_gas")
    return fn() if callable(fn) else None


def _logger():
    ctx = current_app.config.get("BT_CTX") or {}
    return ctx.get("logger") or get_action_logger()


def _parse_bool(val, default: bool = True) -> bool:
    if val is None:
        return default
    if isinstance(val, bool):
        return val
    s = str(val).strip().lower()
    if s in ("0", "false", "no", "off", ""):
        return False
    return True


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
        _logger().success("SYNC", "sync.backup.config", "已更新每日結構化快照與 Google Drive 備份設定")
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
        config_path=get_config_path(),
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
    media_total = int(((res.get("manifest") or {}).get("total_media_files")) or 0)
    media_tag = f"・含個人圖片 {media_total} 檔" if media_total else ""
    if drive_ok:
        _logger().success(
            "SYNC",
            "sync.backup.done",
            f"已完成結構化快照 {res['filename']}（{res['size_bytes'] / 1024:.1f} KB{media_tag}{enc_tag} ＋ 已上傳 Google Drive）",
            details=drive_folder_url,
        )
    elif upload_to_drive and drive_err:
        _logger().warn(
            "SYNC",
            "sync.backup.drive_warn",
            f"本機結構化快照 {res['filename']} 已完成（{res['size_bytes'] / 1024:.1f} KB{media_tag}{enc_tag}），但 Google Drive 上傳未成功",
            details=drive_err,
        )
    else:
        _logger().success(
            "SYNC",
            "sync.backup.done",
            f"已完成本機結構化快照 {res['filename']}（{res['size_bytes'] / 1024:.1f} KB{media_tag}{enc_tag}）",
        )
    return jsonify(res)


@bp.route("/api/backup/export", methods=["POST"])
def api_backup_export():
    """選擇性匯出結構化備份檔（可自由勾選資料庫、個人圖片、私密簽名照、全部書封、去密鑰純設定檔或強制加密之完整 config.json；自動內嵌 backup_manifest.json）。"""
    data = request.get_json(silent=True) or {}
    include_db = _parse_bool(data.get("include_db"), True)
    include_personal = _parse_bool(data.get("include_personal_media"), True)
    include_private = _parse_bool(data.get("include_private_media"), True)
    include_all_covers = _parse_bool(data.get("include_all_covers"), False)
    include_portable_cfg = _parse_bool(data.get("include_portable_config"), True)
    include_full_cfg = _parse_bool(data.get("include_full_config"), False)
    want_encrypt = _parse_bool(data.get("encrypt"), False) or include_full_cfg

    pwd = ""
    if want_encrypt:
        pwd = str(data.get("password") or "").strip() or str(load_config().get("drive_backup_password") or "").strip()
        if not pwd:
            return jsonify({"ok": False, "error": "已勾選加密匯出或完整設定檔，請先設定或填入備份加密密碼（.btenc）"}), 400

    res = create_slim_sqlite_backup(
        db_path=get_db_path(),
        config_path=get_config_path(),
        include_db=include_db,
        include_personal_media=include_personal,
        include_private_media=include_private,
        include_all_covers=include_all_covers,
        include_portable_config=include_portable_cfg,
        include_full_config=include_full_cfg,
        encrypt_password=pwd,
        date_tag=datetime.now().strftime("%Y-%m-%d_%H%M%S"),
        filename_prefix="BookTracker_Backup_",
        prune_old=False,
    )
    if not res.get("ok"):
        return jsonify(res), 400

    fname = res["filename"]
    m = res.get("manifest") or {}
    media_total = int(m.get("total_media_files") or 0)
    cfg_tag = "・含完整設定檔(加密)" if (m.get("contents") or {}).get("full_config") else (
        "・含純設定檔" if (m.get("contents") or {}).get("portable_config") else ""
    )
    _logger().success(
        "SYNC",
        "sync.backup.export",
        f"已產出選擇性結構化備份檔：{fname}（{res['size_bytes'] / 1024:.1f} KB・圖片 {media_total} 檔{cfg_tag}）",
    )
    return jsonify({
        **res,
        "download_url": f"/api/backup/download/{fname}",
    })


@bp.route("/api/backup/download/<filename>", methods=["GET"])
def api_backup_download(filename: str):
    """下載本機備份檔（.db.zip / .zip / .btenc）。"""
    fname = Path(str(filename or "")).name
    if not fname or fname != str(filename) or not _is_backup_filename(fname):
        return jsonify({"ok": False, "error": "無效的備份檔名"}), 400
    bpath = get_backups_dir() / fname
    if not bpath.exists() or not bpath.is_file():
        return jsonify({"ok": False, "error": f"找不到備份檔：{fname}"}), 404
    return send_file(bpath, as_attachment=True, download_name=fname)


@bp.route("/api/backup/inspect", methods=["POST"])
def api_backup_inspect():
    """預檢備份檔內容結構（支援表單上傳 .zip/.btenc 或指定本機備份檔名）。"""
    cfg = load_config()
    if "file" in request.files:
        f = request.files["file"]
        fname = Path(str(f.filename or "upload.zip")).name
        raw = f.read()
        pwd = str(request.form.get("password") or "")
        if not pwd and fname.endswith(".btenc"):
            pwd = str(cfg.get("drive_backup_password") or "")
    else:
        data = request.get_json(silent=True) or {}
        fname = Path(str(data.get("filename") or "")).name
        if not fname or not _is_backup_filename(fname):
            return jsonify({"ok": False, "error": "無效的備份檔名"}), 400
        bpath = get_backups_dir() / fname
        if not bpath.exists():
            return jsonify({"ok": False, "error": f"找不到備份檔：{fname}"}), 404
        raw = bpath.read_bytes()
        pwd = str(data.get("password") or "")
        if not pwd and fname.endswith(".btenc"):
            pwd = str(cfg.get("drive_backup_password") or "")

    try:
        res = inspect_backup_bytes(raw, filename=fname, password=pwd)
        return jsonify(res), (200 if res.get("ok") else 400)
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400


@bp.route("/api/backup/restore", methods=["POST"])
def api_backup_restore():
    """一鍵智慧恢復（支援表單上傳任意 .zip/.btenc 或從本機備份清單還原資料庫、設定檔與分區圖片；覆寫前自動備份現有 DB 與設定）。"""
    cfg = load_config()
    if "file" in request.files:
        f = request.files["file"]
        fname = Path(str(f.filename or "upload.zip")).name
        raw = f.read()
        pwd = str(request.form.get("password") or "")
        if not pwd and fname.endswith(".btenc"):
            pwd = str(cfg.get("drive_backup_password") or "")
        restore_db = _parse_bool(request.form.get("restore_db"), True)
        restore_media = _parse_bool(request.form.get("restore_media"), True)
        restore_config = _parse_bool(request.form.get("restore_config"), True)
        try:
            res = restore_backup_bytes(
                raw,
                get_db_path(),
                filename=fname,
                password=pwd,
                config_path=get_config_path(),
                restore_db=restore_db,
                restore_media=restore_media,
                restore_config=restore_config,
            )
        except ValueError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400
    else:
        data = request.get_json(silent=True) or {}
        fname = Path(str(data.get("filename") or "")).name
        if not fname or not _is_backup_filename(fname):
            return jsonify({"ok": False, "error": "無效的備份檔名"}), 400
        bpath = get_backups_dir() / fname
        if not bpath.exists():
            return jsonify({"ok": False, "error": f"找不到備份檔：{fname}"}), 404
        pwd = str(data.get("password") or "")
        if not pwd and fname.endswith(".btenc"):
            pwd = str(cfg.get("drive_backup_password") or "")
        restore_db = _parse_bool(data.get("restore_db"), True)
        restore_media = _parse_bool(data.get("restore_media"), True)
        restore_config = _parse_bool(data.get("restore_config"), True)
        try:
            res = restore_backup_to_path(
                bpath,
                get_db_path(),
                password=pwd,
                config_path=get_config_path(),
                restore_db=restore_db,
                restore_media=restore_media,
                restore_config=restore_config,
            )
        except ValueError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400

    if res.get("ok"):
        media_total = int(res.get("restored_media_total") or 0)
        cfg_mode = str(res.get("restored_config_mode") or "")
        cfg_tag = "・完整設定已還原" if cfg_mode == "full" else ("・純設定已合併" if cfg_mode == "portable" else "")
        _logger().warn(
            "SYNC",
            "sync.backup.restore",
            f"已一鍵智慧恢復備份檔：{fname}（資料庫：{'已還原' if res.get('restored_db') else '未更動'}・圖片歸位 {media_total} 檔{cfg_tag}）",
        )
        return jsonify(res)
    return jsonify(res), 400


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
