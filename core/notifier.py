"""
全系統唯一統一通知通道（core/notifier.py，v5.1.18）：
- 整合 Windows 桌面氣泡、Discord Webhook、Telegram Bot（支援文字、封面圖與互動按鈕）與條碼提示音。
- 嚴禁任何 routes/ 或其他 core/ 模組繞過本模組直接呼叫外部通知 API（由 test_architecture_guards.py 守門）。
"""

from __future__ import annotations

import html as _html
import os
import subprocess
import threading
from typing import Any, Dict, List, Optional

import requests

from core.logger import get_action_logger


def play_scan_sound(kind: str = "success") -> None:
    """在 Windows 播放清楚悅耳的條碼掃描提示音（不阻塞主執行緒）。"""
    if os.name != "nt":
        return

    def _beep():
        try:
            import winsound

            if kind == "ack":
                winsound.Beep(1450, 55)
            elif kind == "success":
                winsound.Beep(1180, 90)
                winsound.Beep(1580, 120)
            elif kind == "warn":
                winsound.Beep(620, 160)
                winsound.Beep(480, 180)
            elif kind == "vip":
                winsound.Beep(1046, 80)
                winsound.Beep(1318, 80)
                winsound.Beep(1568, 140)
            else:
                winsound.Beep(380, 240)
        except Exception:
            pass

    threading.Thread(target=_beep, daemon=True).start()


def send_windows_toast(title: str, message: str) -> bool:
    """透過 Windows 內建 PowerShell NotifyIcon 氣泡顯示桌面通知（免額外原生套件、支援所有 Windows 10/11）。"""
    if os.name != "nt":
        return False
    safe_title = str(title or "BookTracker 追書小幫手").replace("'", "''").replace("\n", " ")[:120]
    safe_msg = str(message or "").replace("'", "''").replace("\r", " ")[:240]
    ps_script = (
        "Add-Type -AssemblyName System.Windows.Forms; "
        "Add-Type -AssemblyName System.Drawing; "
        "$n = New-Object System.Windows.Forms.NotifyIcon; "
        "$n.Icon = [System.Drawing.SystemIcons]::Information; "
        "$n.BalloonTipTitle = '" + safe_title + "'; "
        "$n.BalloonTipText = '" + safe_msg + "'; "
        "$n.Visible = $true; "
        "$n.ShowBalloonTip(5000); "
        "Start-Sleep -Milliseconds 5200; "
        "$n.Dispose();"
    )

    def _run():
        try:
            subprocess.run(
                ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps_script],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=12,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except Exception:
            pass

    threading.Thread(target=_run, daemon=True).start()
    return True


def _http_post_json_detailed(url: str, payload: Dict[str, Any], timeout: int = 10) -> tuple[bool, str]:
    """全系統唯一外部通知 HTTP POST 對口（統一服務 Discord Webhook 與 Telegram Bot API，並回傳確切錯誤原因）。"""
    try:
        r = requests.post(url, json=payload, timeout=timeout)
        if 200 <= r.status_code < 300:
            return True, ""
        err_msg = f"HTTP {r.status_code}"
        try:
            body = r.json() if (r.text or "").strip().startswith("{") else {}
            desc = str(body.get("description") or body.get("message") or "").strip()
            if desc:
                err_msg = desc
        except Exception:
            pass
        return False, err_msg
    except Exception as exc:
        return False, str(exc)


def _http_post_json(url: str, payload: Dict[str, Any], timeout: int = 10) -> bool:
    ok, _ = _http_post_json_detailed(url, payload, timeout=timeout)
    return ok


def send_discord_webhook(
    webhook_url: str,
    title: str,
    description: str,
    color: int = 0xF59E0B,
    username: str = "BookTracker 追書通知",
) -> bool:
    """透過使用者自訂的 Discord Webhook 推播重要新書、發售倒數或異常警示（唯一 Discord 傳送對口）。"""
    url = (webhook_url or "").strip()
    if not url or not url.startswith("http"):
        return False
    payload = {
        "username": str(username or "BookTracker 追書通知")[:80],
        "embeds": [
            {
                "title": str(title)[:250],
                "description": str(description)[:3500],
                "color": int(color),
            }
        ],
    }
    return _http_post_json(url, payload, timeout=10)


def send_telegram_message_detailed(
    bot_token: str,
    chat_id: str,
    title: str,
    message: str,
    *,
    photo_url: str = "",
    reply_markup: Optional[Dict[str, Any]] = None,
) -> tuple[bool, str]:
    """透過 Telegram Bot API 發送主動通知，並回傳 (是否成功, 失敗原始原因)。"""
    tok = str(bot_token or "").strip()
    cid = str(chat_id or "").strip()
    if not tok:
        return False, "尚未設定 Telegram Bot Token"
    if not cid:
        return False, "尚未填入 Telegram Chat ID"
    base = f"https://api.telegram.org/bot{tok}"
    safe_t = _html.escape(str(title or "BookTracker 通知")[:200])
    safe_m = _html.escape(str(message or "")[:3200])
    text_html = f"<b>{safe_t}</b>\n{safe_m}".strip()

    pu = str(photo_url or "").strip()
    if pu and pu.startswith("http"):
        payload_p: Dict[str, Any] = {
            "chat_id": cid,
            "photo": pu,
            "caption": text_html[:1000],
            "parse_mode": "HTML",
        }
        if reply_markup:
            payload_p["reply_markup"] = reply_markup
        ok_p, _ = _http_post_json_detailed(f"{base}/sendPhoto", payload_p, timeout=12)
        if ok_p:
            return True, ""
    payload: Dict[str, Any] = {
        "chat_id": cid,
        "text": text_html[:4000],
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    if reply_markup:
        payload["reply_markup"] = reply_markup
    return _http_post_json_detailed(f"{base}/sendMessage", payload, timeout=10)


def send_telegram_message(
    bot_token: str,
    chat_id: str,
    title: str,
    message: str,
    *,
    photo_url: str = "",
    reply_markup: Optional[Dict[str, Any]] = None,
) -> bool:
    """透過 Telegram Bot API 發送主動通知（唯一 Telegram 推播對口，支援封面圖與互動按鈕）。"""
    ok, _ = send_telegram_message_detailed(
        bot_token,
        chat_id,
        title,
        message,
        photo_url=photo_url,
        reply_markup=reply_markup,
    )
    return ok


def dispatch_notification(
    cfg: Dict[str, Any],
    title: str,
    message: str,
    color: int = 0x3B82F6,
    force_test: bool = False,
    *,
    photo_url: str = "",
    telegram_reply_markup: Optional[Dict[str, Any]] = None,
    category: str = "SYSTEM",
    action: str = "notify.sent",
) -> Dict[str, Any]:
    """全系統唯一統一通知分發入口：依設定同步發送 Windows 桌面通知、Discord Webhook 與 Telegram Bot。"""
    log = get_action_logger()
    ncfg = cfg.get("notifications") or {}
    toast_sent = False
    webhook_sent = False
    telegram_sent = False

    if force_test or ncfg.get("windows_toast_enabled", True):
        toast_sent = send_windows_toast(title, message)

    wh_url = (ncfg.get("discord_webhook_url") or "").strip()
    if wh_url:
        webhook_sent = send_discord_webhook(wh_url, title, message, color=color)

    tg_tok = str(ncfg.get("telegram_bot_token") or "").strip()
    tg_cid = str(ncfg.get("telegram_chat_id") or "").strip()
    if tg_tok and tg_cid and (force_test or ncfg.get("telegram_enabled", False)):
        telegram_sent = send_telegram_message(
            tg_tok,
            tg_cid,
            title,
            message,
            photo_url=photo_url,
            reply_markup=telegram_reply_markup,
        )

    if toast_sent or webhook_sent or telegram_sent:
        log.info(
            category,
            action,
            f"已發送統一通知：{title}",
            f"Windows 桌面={toast_sent}｜Discord={webhook_sent}｜Telegram={telegram_sent}\n{message[:400]}",
        )
    return {"toast": toast_sent, "webhook": webhook_sent, "telegram": telegram_sent}


def dispatch_scraper_health_alert(
    cfg: Dict[str, Any],
    broken_entries: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """
    v5.1.18：書源與通用書目查詢模組異常統一告警入口（必經 dispatch_notification）：
    附帶每個故障模組的連續失敗次數與最後一次真實失敗原因（不再僅顯示空白警告）。
    """
    if not broken_entries:
        return {"toast": False, "webhook": False, "telegram": False, "skipped": True}
    lines: List[str] = []
    for item in broken_entries[:10]:
        name = str(item.get("store_name") or item.get("store_id") or "未知書源")
        cf = int(item.get("consecutive_failures") or 0)
        lr = item.get("last_run") if isinstance(item.get("last_run"), dict) else {}
        warn_msg = str(lr.get("warning") or item.get("warning") or "").strip()
        if not warn_msg and int(lr.get("count") or 0) == 0:
            warn_msg = "回傳 0 筆（疑似端點改版或參數失效）"
        lines.append(f"• {name}（連續 {cf} 次異常）：{warn_msg[:140]}")
    body = "\n".join(lines) + "\n請至「設定 → 連線、書源與外掛 → 書源與書目查詢模組」或「紀錄 LOG」檢視詳情。"
    return dispatch_notification(
        cfg,
        f"⚠️ 書源與查書模組異常警示（{len(broken_entries)} 個站點）",
        body,
        color=0xEF4444,
        category="FETCH",
        action="notify.scraper_health_alert",
    )


def dispatch_release_countdown_notification(
    cfg: Dict[str, Any],
    title: str,
    message: str,
    color: int = 0xF59E0B,
    force_test: bool = False,
) -> Dict[str, Any]:
    """
    發售日倒數專屬主動通知：
    - Discord 嚴格只走專屬 `notifications.release_discord_webhook_url`（不混用一般頻道）。
    - 同步依設定發送 Windows 桌面通知與 Telegram Bot 提醒（`telegram_notify_on_release`）。
    """
    log = get_action_logger()
    ncfg = cfg.get("notifications") or {}
    toast_sent = False
    webhook_sent = False
    telegram_sent = False

    if force_test or ncfg.get("windows_toast_enabled", True):
        toast_sent = send_windows_toast(title, message)

    wh_url = (ncfg.get("release_discord_webhook_url") or "").strip()
    if wh_url:
        webhook_sent = send_discord_webhook(
            wh_url,
            title,
            message,
            color=color,
            username="BookTracker 發售倒數提醒",
        )

    tg_tok = str(ncfg.get("telegram_bot_token") or "").strip()
    tg_cid = str(ncfg.get("telegram_chat_id") or "").strip()
    if tg_tok and tg_cid and (force_test or (ncfg.get("telegram_enabled", False) and ncfg.get("telegram_notify_on_release", True))):
        telegram_sent = send_telegram_message(tg_tok, tg_cid, title, message)

    if toast_sent or webhook_sent or telegram_sent:
        log.info(
            "FETCH",
            "notify.release_countdown",
            f"已發送發售日倒數通知：{title}",
            f"Windows 桌面={toast_sent}｜發售倒數 Discord={webhook_sent}｜Telegram={telegram_sent}\n{message[:400]}",
        )
    return {"toast": toast_sent, "release_webhook": webhook_sent, "telegram": telegram_sent}
