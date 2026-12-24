"""
v4.0.0 RFC 5545 標準行事曆（.ics）產生器
===========================================
支援單本新書點擊一鍵加入（iOS Apple 行事曆／Android／Outlook／macOS）與縮小範圍自訂勾選批次匯出，
內建「發售前一天 10:00」主動提醒（VALARM），避免塞入不重要的書籍。
"""

from __future__ import annotations

import hashlib
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List


def _ics_escape(text: str) -> str:
    s = str(text or "")
    s = s.replace("\\", "\\\\").replace("\r\n", "\\n").replace("\n", "\\n").replace(",", "\\,").replace(";", "\\;")
    return s


def _parse_ymd(raw: str) -> str:
    m = re.match(r"^(20\d{2})[-/年](\d{1,2})[-/月](\d{1,2})", str(raw or "").strip())
    if not m:
        return ""
    return f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"


def build_books_ics(books: Iterable[Dict[str, Any]], cal_name: str = "BookTracker 新書發售日", calendar_name: str = "") -> str:
    """將一或多本書籍轉為標準 RFC 5545 iCalendar (.ics) 字串（含發售前一天提醒）。"""
    effective_name = calendar_name or cal_name
    now_utc = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lines: List[str] = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//BookTracker//Release Calendar v4.0.0//ZH",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        f"X-WR-CALNAME:{_ics_escape(effective_name)}",
        "X-WR-TIMEZONE:Asia/Taipei",
    ]

    for b in books:
        if not isinstance(b, dict):
            continue
        title = str(b.get("title") or b.get("書名") or "").strip()
        ymd = _parse_ymd(str(b.get("publish_date") or b.get("出版日") or b.get("date") or ""))
        if not title or not ymd:
            continue
        dt_start = datetime.strptime(ymd, "%Y-%m-%d")
        dt_end = dt_start + timedelta(days=1)
        uid_seed = f"{title}|{ymd}|{b.get('isbn') or b.get('ISBN') or ''}"
        uid = hashlib.sha1(uid_seed.encode("utf-8")).hexdigest()[:16] + "@booktracker.local"

        pub = str(b.get("publisher") or b.get("出版社") or "").strip()
        ed = str(b.get("edition") or b.get("版本") or "").strip()
        price = b.get("sale_price") or b.get("優惠價") or b.get("list_price") or b.get("定價") or ""
        url = str(b.get("url") or b.get("連結") or "").strip()
        src = str(b.get("source_label") or b.get("store") or "").strip()

        desc_parts = [f"書名：{title}"]
        if pub:
            desc_parts.append(f"出版社：{pub}")
        if ed and ed != "普通版":
            desc_parts.append(f"版本：{ed}")
        if price:
            desc_parts.append(f"參考價格：NT${price}")
        if src:
            desc_parts.append(f"來源：{src}")
        if url:
            desc_parts.append(f"連結：{url}")
        desc_parts.append("— 由 BookTracker 追書小幫手建立")

        lines.extend([
            "BEGIN:VEVENT",
            f"UID:{uid}",
            f"DTSTAMP:{now_utc}",
            f"DTSTART;VALUE=DATE:{dt_start.strftime('%Y%m%d')}",
            f"DTEND;VALUE=DATE:{dt_end.strftime('%Y%m%d')}",
            f"SUMMARY:{_ics_escape('📚 ' + title + ' 發售日')}",
            f"DESCRIPTION:{_ics_escape(chr(10).join(desc_parts))}",
        ])
        if url:
            lines.append(f"URL:{url}")
        lines.extend([
            "BEGIN:VALARM",
            "ACTION:DISPLAY",
            f"DESCRIPTION:{_ics_escape('📚 明天發售：' + title)}",
            "TRIGGER:-PT14H",
            "END:VALARM",
            "END:VEVENT",
        ])

    lines.append("END:VCALENDAR")
    return "\r\n".join(lines) + "\r\n"
