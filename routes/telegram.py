"""
Telegram Bot 管理與雙軌切換路由（routes/telegram.py，v5.1.24）：
- GET  /api/telegram/status         ：查詢 Bot 設定狀態、互動模式、本機輪詢狀態與雲端 Webhook 資訊
- POST /api/telegram/test           ：驗證 Bot Token（getMe）並經由統一通知通道送出測試訊息
- POST /api/telegram/detect_chat_id ：偵測最近互動的個人／群組 Chat ID 供多選套用
- POST /api/telegram/setup_menu     ：設定 Bot 指令清單與左下角選單按鈕
- POST /api/telegram/setup_webhook  ：一鍵啟用／解除 24H GAS Webhook（含同步憑證與清單顯示規則至 Script Properties）
- POST /api/telegram/polling        ：啟停本機長輪詢（支援條碼照片離線解碼）
- POST /api/telegram/mode           ：三模式循環／指定切換（auto 自動接力／cloud_24h 固定 24H 雲端／off 關閉互動）
"""

from __future__ import annotations

import secrets
from typing import Any, Dict

from flask import Blueprint, current_app, jsonify, request

from core.config import load_config, save_config
from core.notifier import send_telegram_message_detailed
from core.telegram_bot import (
    apply_interaction_mode,
    build_main_menu_markup,
    clear_webhook,
    configure_bot_commands_and_menu,
    configure_gas_webhook,
    detect_recent_chat_ids,
    get_bot_info,
    get_telegram_display_prefs,
    get_webhook_info,
    next_interaction_mode,
    normalize_interaction_mode,
    parse_allowed_chat_ids,
    resolve_scanner_webapp_url,
)

bp = Blueprint("telegram_bp", __name__)


def _ctx() -> Dict[str, Any]:
    return current_app.config.get("BT_CTX") or {}


@bp.route("/api/telegram/status", methods=["GET"])
def api_telegram_status():
    cfg = load_config()
    ncfg = cfg.get("notifications") or {}
    tok = str(ncfg.get("telegram_bot_token") or "").strip()
    cid = str(ncfg.get("telegram_chat_id") or "").strip()
    allowed = parse_allowed_chat_ids(cfg)
    svc = _ctx().get("telegram_service")
    poll_stat = svc.status() if svc else {"running": False, "last_error": "", "processed_count": 0}
    wh_info: Dict[str, Any] = {}
    if tok and str(request.args.get("check_remote") or "") in ("1", "true"):
        wh_res = get_webhook_info(tok)
        if wh_res.get("ok"):
            wh_info = wh_res.get("result") or {}
    interaction_mode = normalize_interaction_mode(cfg)
    wh_configured = bool(wh_info.get("url")) if wh_info else bool(
        interaction_mode == "cloud_24h"
        or (str(ncfg.get("telegram_webhook_secret") or "").strip() and not poll_stat.get("running") and interaction_mode != "off")
    )
    runtime_mode = "polling" if poll_stat.get("running") else ("webhook" if wh_configured else "push_only")
    return jsonify({
        "ok": True,
        "enabled": bool(ncfg.get("telegram_enabled", False)),
        "has_token": bool(tok),
        "has_chat_id": bool(cid),
        "allowed_count": len(allowed),
        "polling_enabled": bool(ncfg.get("telegram_polling_enabled", False)),
        "polling": poll_stat,
        "interaction_mode": interaction_mode,
        "runtime_mode": runtime_mode,
        "mode": runtime_mode,
        "scanner_url": resolve_scanner_webapp_url(cfg),
        "webhook_configured": wh_configured,
        "webhook_info": wh_info,
    })


def _friendly_tg_send_hint(err_text: str) -> str:
    low = str(err_text or "").lower()
    if "chat not found" in low or "can't initiate conversation" in low:
        return f"{err_text}（請先在 Telegram 開啟您的 Bot 聊天室按「START」或傳送 /start，再點「🔍 自動抓取我的 Chat ID」確認號碼無誤！）"
    if "blocked by the user" in low:
        return f"{err_text}（您似乎封鎖了此 Bot，請先在 Telegram 解除封鎖並按 START）"
    return str(err_text or "")


@bp.route("/api/telegram/test", methods=["POST"])
def api_telegram_test():
    data = request.get_json(silent=True) or {}
    cfg = load_config()
    ncfg = cfg.get("notifications") or {}
    tok = str(data.get("telegram_bot_token") if "telegram_bot_token" in data else (ncfg.get("telegram_bot_token") or "")).strip()
    cid = str(data.get("telegram_chat_id") if "telegram_chat_id" in data else (ncfg.get("telegram_chat_id") or "")).strip()
    if not tok:
        return jsonify({"ok": False, "error": "請先輸入 Telegram Bot Token"}), 400
    me = get_bot_info(tok)
    if not me.get("ok"):
        return jsonify({"ok": False, "error": f"Bot Token 驗證失敗：{me.get('error', '')}"}), 400
    bot_user = (me.get("result") or {}).get("username") or ""
    sent = False
    send_error = ""
    if cid:
        scanner_url = resolve_scanner_webapp_url(cfg)
        # 統一呼叫 build_main_menu_markup（個人／群組全相容，標準 url＋原生選單按鈕，絕不觸發 BUTTON_TYPE_INVALID）
        markup = build_main_menu_markup(scanner_url=scanner_url, chat_id=cid)
        sent, raw_err = send_telegram_message_detailed(
            tok,
            cid,
            "🤖 BookTracker Telegram 通知與原生選單連線成功！",
            f"已綁定機器人 @{bot_user}（個人與群組皆相容）。\n點下方按鈕即可直接在聊天室瀏覽待購、新書、斷集、簽名書與統計！",
            reply_markup=markup,
        )
        if not sent and raw_err:
            send_error = _friendly_tg_send_hint(raw_err)
    logger = _ctx().get("logger")
    if logger:
        if cid and not sent:
            logger.warn("SYSTEM", "telegram.test.fail", f"🤖 Telegram Bot Token 有效（@{bot_user}），但推播至 Chat ID 失敗：{send_error}")
        else:
            logger.success("SYSTEM", "telegram.test.ok", f"🤖 Telegram Bot 驗證成功（@{bot_user}，推播={sent}）")
    return jsonify({
        "ok": True,
        "bot_username": bot_user,
        "sent": sent,
        "has_chat_id": bool(cid),
        "send_error": send_error,
    })


@bp.route("/api/telegram/detect_chat_id", methods=["POST"])
def api_telegram_detect_chat_id():
    """偵測最近傳訊息（/start）給 Bot 的 Chat ID，方便使用者一鍵帶入免手查。"""
    data = request.get_json(silent=True) or {}
    cfg = load_config()
    ncfg = cfg.get("notifications") or {}
    tok = str(data.get("telegram_bot_token") if "telegram_bot_token" in data else (ncfg.get("telegram_bot_token") or "")).strip()
    if not tok:
        return jsonify({"ok": False, "error": "請先輸入 Telegram Bot Token"}), 400
    svc = _ctx().get("telegram_service")
    poll_running = bool(svc and (svc.status() or {}).get("running"))
    res = detect_recent_chat_ids(tok, polling_running=poll_running)
    return jsonify(res), (200 if res.get("ok") else 400)


@bp.route("/api/telegram/setup_menu", methods=["POST"])
def api_telegram_setup_menu():
    data = request.get_json(silent=True) or {}
    cfg = load_config()
    ncfg = cfg.get("notifications") or {}
    tok = str(data.get("telegram_bot_token") if "telegram_bot_token" in data else (ncfg.get("telegram_bot_token") or "")).strip()
    custom_url = str(data.get("telegram_menu_webapp_url") or "").strip()
    scanner_url = custom_url if custom_url.startswith("https://") else resolve_scanner_webapp_url(cfg)
    if not tok:
        return jsonify({"ok": False, "error": "請先輸入並儲存 Telegram Bot Token"}), 400
    res = configure_bot_commands_and_menu(tok, scanner_url=scanner_url)
    logger = _ctx().get("logger")
    if logger:
        if res.get("ok"):
            logger.success("SYSTEM", "telegram.setup_menu.ok", f"🤖 已設定 Telegram 指令列表與掃碼選單按鈕（{scanner_url or '純指令'}）")
        else:
            logger.warn("SYSTEM", "telegram.setup_menu.fail", f"設定 Telegram 選單部分失敗：{res}")
    return jsonify(res), (200 if res.get("ok") else 400)


@bp.route("/api/telegram/setup_webhook", methods=["POST"])
def api_telegram_setup_webhook():
    data = request.get_json(silent=True) or {}
    enable = bool(data.get("enable", True))
    cfg = load_config()
    ncfg = cfg.get("notifications") or {}
    tok = str(data.get("telegram_bot_token") if "telegram_bot_token" in data else (ncfg.get("telegram_bot_token") or "")).strip()
    if not tok:
        return jsonify({"ok": False, "error": "請先輸入 Telegram Bot Token"}), 400

    svc = _ctx().get("telegram_service")
    if not enable:
        res = clear_webhook(tok, drop_pending=False)
        return jsonify(res), (200 if res.get("ok") else 400)

    gas_url = str(cfg.get("gas_url") or "").strip()
    if not gas_url.startswith("https://"):
        return jsonify({"ok": False, "error": "請先於「連線、書源與外掛」設定有效的 GAS Web App 網址"}), 400
    allowed = parse_allowed_chat_ids(cfg)
    if not allowed:
        return jsonify({"ok": False, "error": "請先填入 Telegram Chat ID 或允許白名單，避免未授權操作"}), 400

    # 停用本機輪詢避免與 Webhook 衝突
    if svc:
        svc.stop()
    sec = str(ncfg.get("telegram_webhook_secret") or "").strip() or secrets.token_hex(16)
    save_config({
        "notifications": {
            "telegram_webhook_secret": sec,
            "telegram_polling_enabled": False,
        }
    })

    # 同步 Bot Token、白名單與驗證密鑰至 GAS Script Properties（讓電腦關機時 GAS 仍可 24H 驗證與回覆）
    gas_sync_ok = False
    gas_sync_err = ""
    get_gas = _ctx().get("get_gas")
    if callable(get_gas):
        try:
            gas = get_gas()
            r_gas = gas.save_telegram_settings(
                bot_token=tok,
                allowed_chat_ids=allowed,
                webhook_secret=sec,
                scanner_url=resolve_scanner_webapp_url(cfg),
                display_prefs=get_telegram_display_prefs(cfg),
            )
            gas_sync_ok = bool(r_gas.get("ok", True))
            if not gas_sync_ok:
                gas_sync_err = str(r_gas.get("error") or "GAS 未回傳成功")
        except Exception as exc:
            gas_sync_err = str(exc)

    if not gas_sync_ok:
        return jsonify({
            "ok": False,
            "error": f"同步 Telegram 憑證至 GAS Script Properties 失敗（請先更新並部署 GAS v5.0.23）：{gas_sync_err}",
        }), 400

    wh_res = configure_gas_webhook(tok, gas_url, sec)
    configure_bot_commands_and_menu(tok, scanner_url=resolve_scanner_webapp_url(cfg))
    logger = _ctx().get("logger")
    if logger:
        if wh_res.get("ok"):
            logger.success("SYSTEM", "telegram.webhook.enabled", "🤖 已啟用 Telegram 24H GAS Webhook 雲端接手模式")
        else:
            logger.error("SYSTEM", "telegram.webhook.fail", f"設定 Telegram Webhook 失敗：{wh_res.get('error', '')}")
    return jsonify(wh_res), (200 if wh_res.get("ok") else 400)


@bp.route("/api/telegram/polling", methods=["POST"])
def api_telegram_polling():
    data = request.get_json(silent=True) or {}
    enable = bool(data.get("enable", True))
    svc = _ctx().get("telegram_service")
    if not svc:
        return jsonify({"ok": False, "error": "Telegram 本機輪詢服務尚未初始化"}), 500
    save_config({"notifications": {"telegram_polling_enabled": enable}})
    res = svc.start() if enable else svc.stop()
    return jsonify(res), (200 if res.get("ok") else 400)


@bp.route("/api/telegram/mode", methods=["POST"])
def api_telegram_mode():
    """
    v5.1.22：統一 Telegram 互動模式切換端點（auto / cloud_24h / off）：
    - 傳 {"cycle": true} 依序循環切換：auto（自動接力）→ cloud_24h（固定 24H 雲端）→ off（關閉互動）→ auto
    - 或傳 {"mode": "auto" | "cloud_24h" | "off"} 直接指定模式。
    """
    data = request.get_json(silent=True) or {}
    cfg = load_config()
    cur_mode = normalize_interaction_mode(cfg)
    if data.get("cycle"):
        target = next_interaction_mode(cur_mode)
    else:
        target = str(data.get("mode") or cur_mode).strip().lower()
    svc = _ctx().get("telegram_service")
    tok_ov = str(data.get("telegram_bot_token") or "").strip()
    res = apply_interaction_mode(
        target,
        cfg=cfg,
        polling_service=svc,
        get_gas_fn=_ctx().get("get_gas"),
        save_cfg_fn=save_config,
        token_override=tok_ov,
    )
    return jsonify(res), (200 if res.get("ok") else 400)
