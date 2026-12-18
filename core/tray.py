"""Windows 系統匣（System Tray）常駐圖示管理（pystray + Pillow）。"""

from __future__ import annotations

import os
import threading
import webbrowser
from typing import Callable, Optional


def _create_tray_image():
    from PIL import Image, ImageDraw

    img = Image.new("RGBA", (64, 64), (15, 23, 42, 255))
    draw = ImageDraw.Draw(img)
    # 藍色圓角書本外框＋金色書籤
    draw.rounded_rectangle([6, 6, 58, 58], radius=12, fill=(30, 58, 138, 255), outline=(96, 165, 250, 255), width=3)
    draw.rectangle([16, 15, 48, 49], fill=(248, 250, 252, 255))
    draw.rectangle([16, 15, 23, 49], fill=(59, 130, 246, 255))
    # 金色書籤
    draw.polygon([(38, 15), (45, 15), (45, 31), (41, 27), (38, 31)], fill=(245, 158, 11, 255))
    return img


def start_system_tray(
    base_url: str,
    on_fetch_now: Callable[[], None],
    on_quit: Callable[[], None],
    app_version: str = "3.0.0",
) -> Optional[object]:
    """在獨立背景執行緒啟動 Windows 右下角系統匣常駐圖示，失敗時優雅略過不影響主程式。"""
    if os.name != "nt":
        return None
    try:
        import pystray
    except ImportError:
        return None

    icon_holder = {"icon": None}

    def _open_home(icon, item):
        webbrowser.open(base_url)

    def _open_barcode(icon, item):
        webbrowser.open(f"{base_url}/?tab=sheet#barcode-panel")

    def _open_stats(icon, item):
        webbrowser.open(f"{base_url}/?tab=stats")

    def _open_logs(icon, item):
        webbrowser.open(f"{base_url}/?tab=logs")

    def _trigger_fetch(icon, item):
        threading.Thread(target=on_fetch_now, daemon=True).start()

    def _exit_app(icon, item):
        try:
            icon.stop()
        except Exception:
            pass
        on_quit()

    menu = pystray.Menu(
        pystray.MenuItem("🌐 開啟 BookTracker 管理介面", _open_home, default=True),
        pystray.MenuItem("🔄 立即抓取最新新書", _trigger_fetch),
        pystray.MenuItem("🔫 條碼掃描入庫／表單管理", _open_barcode),
        pystray.MenuItem("📈 統計・斷集・發售月曆", _open_stats),
        pystray.MenuItem("📋 檢視執行紀錄 LOG", _open_logs),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("❌ 結束 BookTracker", _exit_app),
    )

    icon = pystray.Icon("BookTracker", _create_tray_image(), f"BookTracker 追書小幫手 v{app_version}", menu)
    icon_holder["icon"] = icon
    threading.Thread(target=icon.run, daemon=True, name="BT-SystemTray").start()
    return icon
