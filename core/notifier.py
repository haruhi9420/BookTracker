"""主動通知引擎：支援 Windows 桌面通知、Discord Webhook 反向推播與條碼掃描提示音。"""

from __future__ import annotations

import os
import subprocess
import threading
from typing import Any, Dict, Optional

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


def send_discord_webhook(webhook_url: str, title: str, description: str, color: int = 0xF59E0B) -> bool:
    """透過使用者自訂的 Discord Webhook 推播重要新書或異常警示。"""
    url = (webhook_url or "").strip()
    if not url or not url.startswith("http"):
        return False
    payload = {
        "username": "BookTracker 追書通知",
        "embeds": [
            {
                "title": str(title)[:250],
                "description": str(description)[:3500],
                "color": int(color),
            }
        ],
    }
    try:
        r = requests.post(url, json=payload, timeout=10)
        return 200 <= r.status_code < 300
    except Exception:
        return False


def dispatch_notification(
    cfg: Dict[str, Any],
    title: str,
    message: str,
    color: int = 0x3B82F6,
    force_test: bool = False,
) -> Dict[str, Any]:
    """依據設定同時發送 Windows 桌面通知與 Discord Webhook 推播。"""
    log = get_action_logger()
    ncfg = cfg.get("notifications") or {}
    toast_sent = False
    webhook_sent = False

    if force_test or ncfg.get("windows_toast_enabled", True):
        toast_sent = send_windows_toast(title, message)

    wh_url = (ncfg.get("discord_webhook_url") or "").strip()
    if wh_url:
        webhook_sent = send_discord_webhook(wh_url, title, message, color=color)

    if toast_sent or webhook_sent:
        log.info(
            "通知",
            "notify.sent",
            f"已發送主動通知：{title}",
            f"Windows 桌面通知={toast_sent}｜Discord Webhook={webhook_sent}\n{message[:400]}",
        )
    return {"toast": toast_sent, "webhook": webhook_sent}


def dispatch_release_countdown_notification(
    cfg: Dict[str, Any],
    title: str,
    message: str,
    color: int = 0xF59E0B,
    force_test: bool = False,
) -> Dict[str, Any]:
    """
    發售日倒數專屬主動通知：
    - 嚴格只走專屬的 `notifications.release_discord_webhook_url`（絕不混用一般抓書／系統通知 Webhook！）。
    - 同時依設定發送 Windows 桌面通知氣泡。
    """
    log = get_action_logger()
    ncfg = cfg.get("notifications") or {}
    toast_sent = False
    webhook_sent = False

    if force_test or ncfg.get("windows_toast_enabled", True):
        toast_sent = send_windows_toast(title, message)

    wh_url = (ncfg.get("release_discord_webhook_url") or "").strip()
    if wh_url:
        payload = {
            "username": "BookTracker 發售倒數提醒",
            "embeds": [
                {
                    "title": str(title)[:250],
                    "description": str(message)[:3500],
                    "color": int(color),
                }
            ],
        }
        try:
            r = requests.post(wh_url, json=payload, timeout=10)
            webhook_sent = 200 <= r.status_code < 300
        except Exception:
            webhook_sent = False

    if toast_sent or webhook_sent:
        log.info(
            "發售倒數",
            "notify.release_countdown",
            f"已發送發售日倒數通知：{title}",
            f"Windows 桌面通知={toast_sent}｜發售倒數專屬 Webhook={webhook_sent}\n{message[:400]}",
        )
    return {"toast": toast_sent, "release_webhook": webhook_sent}
