"""
Discord 官方唯讀 Bot 博客來新書速報外附模組（scrapers/discord_books.py）
========================================================================
透過 Discord 官方 REST API v10（Bot Token）讀取你伺服器內由 Webhook 推送的
「實體輕小說報報」／「漫畫報報」Embed 卡片，直接解析：
  - 書名（embed.title）
  - 博客來商品連結（embed.url）
  - 出版日期、作者、出版社、優惠價與折扣推算定價（embed.fields）
  - 封面圖片（embed.image.url）
  - 自動判斷分類（輕小說／漫畫），並標記 from_discord=True
完全無需觸碰博客來 Cloudflare 防護，網站或格式改版時可直接編輯本檔，免重包 .exe！
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import re
from typing import Any, Dict, List, Optional, Tuple
import requests

STORE_ID = "discord_books"
STORE_NAME = "博客來"
VERSION = "1.0.0"
DESCRIPTION = "透過官方 Discord 唯讀 Bot API 讀取你的 Webhook 速報頻道（輕小說／漫畫），解析 Embed 書名、博客來連結、價格與封面圖。"

DISCORD_API_BASE = "https://discord.com/api/v10"


def _normalize_date(raw: str) -> str:
    if not raw:
        return ""
    m = re.search(r"(20\d{2}|19\d{2})[-/年.](\d{1,2})[-/月.](\d{1,2})", str(raw))
    if m:
        return f"{int(m.group(1)):04d}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    return ""


def _parse_price_text(text: str) -> Tuple[Optional[int], Optional[int]]:
    """從如 '優惠價：79折213元' 或 '定價：270元 優惠價：213元' 抽出 (定價, 優惠價)。"""
    if not text:
        return None, None
    s = str(text)
    list_m = re.search(r"定價[^\d]{0,6}(\d{2,5})\s*元", s)
    # 優先匹配「XX折213元」或「優惠價／特價／售價 ... 213元」（避免誤抓 79折 的 79！）
    sale_m = (
        re.search(r"\d{1,2}\s*折\s*(\d{2,5})\s*元?", s)
        or re.search(r"(?:優惠價|特價|售價)[^\d折]{0,6}(\d{2,5})\s*元", s)
    )
    disc_m = re.search(r"(\d{2})\s*折", s)

    list_price = int(list_m.group(1)) if list_m else None
    sale_price = int(sale_m.group(1)) if sale_m else None

    if sale_price is None:
        nums = [int(n) for n in re.findall(r"(\d{2,5})\s*元", s)]
        if nums:
            sale_price = nums[-1]
            if len(nums) >= 2 and list_price is None:
                list_price = max(nums)

    if list_price is None and sale_price is not None and disc_m:
        disc = int(disc_m.group(1))
        if 50 <= disc <= 99:
            est = sale_price / (disc / 100.0)
            list_price = int(round(est))

    return list_price, sale_price


def _clean_books_url(url: str) -> str:
    if not url:
        return ""
    u = str(url).strip()
    if "books.com.tw/products/" in u:
        return u.split("?")[0]
    return u


def _detect_category(content: str, author_name: str, embed_title: str, embed_desc: str) -> str:
    combined = f"{content} {author_name} {embed_title}"
    if "漫畫" in combined or "comic" in combined.lower():
        return "漫畫"
    if "輕小說" in combined or "小說" in combined:
        return "輕小說"
    if "漫畫" in embed_desc:
        return "漫畫"
    return "輕小說"


def parse_discord_message(msg: Dict[str, Any]) -> List[Dict[str, Any]]:
    """將單則 Discord API Message（支援 Embed 卡片與純文字）解析為標準書籍清單。"""
    results: List[Dict[str, Any]] = []
    content = str(msg.get("content") or "").strip()
    author_obj = msg.get("author") or {}
    sender_name = str(author_obj.get("username") or "").strip()

    # 排除明確標示為電子書速報的訊息
    if "【電子書】" in content or "電子書速報" in content:
        return results

    embeds = msg.get("embeds") or []
    for emb in embeds:
        if not isinstance(emb, dict):
            continue
        raw_title = str(emb.get("title") or "").strip()
        if not raw_title:
            continue
        clean_title = re.sub(r"^(?:🔥|⭐|✨|📚|🆕|\s|\[關注\])+", "", raw_title).strip()
        if not clean_title or "電子書" in clean_title:
            continue

        url = _clean_books_url(str(emb.get("url") or ""))
        desc = str(emb.get("description") or "").strip()

        author = ""
        illustrator = ""
        publisher = ""
        publish_date = ""
        list_price: Optional[int] = None
        sale_price: Optional[int] = None
        isbn = ""

        for fld in emb.get("fields") or []:
            if not isinstance(fld, dict):
                continue
            fname = str(fld.get("name") or "").strip()
            fval = str(fld.get("value") or "").strip()
            if not fval:
                continue
            if "出版" in fname and "社" not in fname:
                publish_date = _normalize_date(fval) or publish_date
            elif "作者" in fname:
                author = fval
            elif any(k in fname for k in ("繪者", "繪師", "插畫", "作畫")):
                illustrator = fval
            elif "出版社" in fname:
                publisher = fval
            elif "價" in fname or "元" in fval or "折" in fval:
                lp, sp = _parse_price_text(fval)
                if lp and not list_price:
                    list_price = lp
                if sp and not sale_price:
                    sale_price = sp
            elif "isbn" in fname.lower():
                isbn = re.sub(r"[^0-9Xx]", "", fval).upper()

        # 若無 fields，嘗試從 description 解析
        if not publish_date and desc:
            m_d = re.search(r"出版日期[：:\s]*(\d{4}[-/年]\d{1,2}[-/月]\d{1,2})", desc)
            if m_d:
                publish_date = _normalize_date(m_d.group(1))
        if not author and desc:
            m_a = re.search(r"作者[：:\s]*([^\n\r|｜]{1,40})", desc)
            if m_a:
                author = m_a.group(1).strip()
        if not illustrator and desc:
            m_i = re.search(r"(?:繪者|繪師|插畫|作畫)[：:\s]*([^\n\r|｜]{1,40})", desc)
            if m_i:
                illustrator = m_i.group(1).strip()
        from core.doujin import split_commercial_author_illustrator
        author, illustrator, _ = split_commercial_author_illustrator(author, illustrator)
        if not publisher and desc:
            m_p = re.search(r"出版社[：:\s]*([^\n\r|｜]{1,30})", desc)
            if m_p:
                publisher = m_p.group(1).strip()
        if not sale_price and desc:
            lp, sp = _parse_price_text(desc)
            list_price = list_price or lp
            sale_price = sale_price or sp

        img_obj = emb.get("image") or emb.get("thumbnail") or {}
        image_url = str(img_obj.get("url") or "").strip() if isinstance(img_obj, dict) else ""

        category = _detect_category(content, sender_name, clean_title, desc)
        results.append({
            "title": clean_title,
            "author": author,
            "illustrator": illustrator,
            "publisher": publisher,
            "publish_date": publish_date,
            "list_price": list_price,
            "sale_price": sale_price,
            "store": STORE_NAME,
            "url": url,
            "image_url": image_url,
            "category": category,
            "is_ebook": False,
            "isbn": isbn,
            "from_discord": True,
            "note": f"Discord：{sender_name}" if sender_name else "Discord 速報",
        })

    return results


def _normalize_channel_ids(raw: Any) -> List[str]:
    if isinstance(raw, list):
        tokens = [str(x).strip() for x in raw]
    else:
        tokens = re.split(r"[\s,;，；]+", str(raw or ""))
    out: List[str] = []
    for t in tokens:
        digits = re.sub(r"[^0-9]", "", t)
        if len(digits) >= 15 and digits not in out:
            out.append(digits)
    return out


def _parse_iso_dt(ts: str) -> Optional[datetime]:
    if not ts:
        return None
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except Exception:
        return None


def test_connection(bot_token: str, channel_ids: Any) -> Dict[str, Any]:
    """測試 Discord Bot Token 與頻道讀取權限，回傳 Bot 名稱與各頻道可讀狀態。"""
    token = str(bot_token or "").strip()
    if token.lower().startswith("bot "):
        token = token[4:].strip()
    if not token:
        return {"ok": False, "error": "請先填入 Discord Bot Token"}

    cids = _normalize_channel_ids(channel_ids)
    if not cids:
        return {"ok": False, "error": "請至少填入一個有效的 Discord 頻道 ID（純數字）"}

    headers = {"Authorization": f"Bot {token}", "User-Agent": "BookTracker/2.3"}
    try:
        me = requests.get(f"{DISCORD_API_BASE}/users/@me", headers=headers, timeout=10)
        if me.status_code == 401:
            return {"ok": False, "error": "Discord Bot Token 無效或已過期（HTTP 401）"}
        if me.status_code != 200:
            return {"ok": False, "error": f"驗證 Bot 失敗（HTTP {me.status_code}）"}
        bot_name = me.json().get("username") or "Discord Bot"
    except Exception as exc:
        return {"ok": False, "error": f"無法連線 Discord API：{exc}"}

    channels_report: List[Dict[str, Any]] = []
    for cid in cids:
        info: Dict[str, Any] = {"channel_id": cid, "name": "", "ok": False, "sample_books": 0, "error": ""}
        try:
            ch_r = requests.get(f"{DISCORD_API_BASE}/channels/{cid}", headers=headers, timeout=10)
            if ch_r.status_code == 200:
                info["name"] = ch_r.json().get("name") or cid
            elif ch_r.status_code == 403:
                info["error"] = "無權限檢視此頻道（請確認 Bot 已加入伺服器並勾選 View Channel）"
                channels_report.append(info)
                continue
            elif ch_r.status_code == 404:
                info["error"] = "找不到此頻道 ID（HTTP 404）"
                channels_report.append(info)
                continue

            msg_r = requests.get(f"{DISCORD_API_BASE}/channels/{cid}/messages", params={"limit": 10}, headers=headers, timeout=10)
            if msg_r.status_code == 200:
                msgs = msg_r.json() or []
                parsed_cnt = sum(len(parse_discord_message(m)) for m in msgs)
                info["ok"] = True
                info["sample_books"] = parsed_cnt
            elif msg_r.status_code == 403:
                info["error"] = "無權限讀取歷史訊息（請確認 Bot 已開啟 Read Message History 權限）"
            else:
                info["error"] = f"讀取訊息失敗（HTTP {msg_r.status_code}）"
        except Exception as exc:
            info["error"] = str(exc)
        channels_report.append(info)

    all_ok = all(c["ok"] for c in channels_report)
    return {
        "ok": all_ok,
        "bot_name": bot_name,
        "channels": channels_report,
        "error": "" if all_ok else "；".join(f"{c['channel_id']}: {c['error']}" for c in channels_report if not c["ok"]),
    }


def fetch_new_books(
    categories: List[str] | None = None,
    limit_per_category: int = 60,
    config: Dict[str, Any] | None = None,
) -> Dict[str, Any]:
    """從設定的 Discord 頻道讀取近期 Webhook 新書 Embed 卡片。"""
    cfg = config or {}
    token = str(cfg.get("discord_bot_token") or "").strip()
    if token.lower().startswith("bot "):
        token = token[4:].strip()
    cids = _normalize_channel_ids(cfg.get("discord_channel_ids"))

    if not token or not cids:
        return {
            "books": [],
            "warning": "未設定 Discord Bot Token 或頻道 ID（可至「⚙️ 外附模組與系統設定」填入以自動同步博客來速報）",
        }

    wanted_cats = set(categories or ["輕小說", "漫畫"])
    lookback_days = max(1, int(cfg.get("discord_lookback_days") or 14))
    max_msgs_per_ch = max(10, min(300, int(cfg.get("discord_max_messages") or 100)))
    cutoff_dt = datetime.now(timezone.utc) - timedelta(days=lookback_days)

    headers = {"Authorization": f"Bot {token}", "User-Agent": "BookTracker/2.3"}
    collected: List[Dict[str, Any]] = []
    seen_urls: set[str] = set()
    warnings: List[str] = []

    for cid in cids:
        fetched_msgs = 0
        before_id: Optional[str] = None
        reached_cutoff = False

        while fetched_msgs < max_msgs_per_ch and not reached_cutoff:
            batch_size = min(100, max_msgs_per_ch - fetched_msgs)
            params: Dict[str, Any] = {"limit": batch_size}
            if before_id:
                params["before"] = before_id
            try:
                resp = requests.get(
                    f"{DISCORD_API_BASE}/channels/{cid}/messages",
                    params=params,
                    headers=headers,
                    timeout=12,
                )
                if resp.status_code == 401:
                    warnings.append("Discord Bot Token 無效（HTTP 401）")
                    break
                if resp.status_code == 403:
                    warnings.append(f"頻道 {cid} 權限不足（請開啟 View Channel 與 Read Message History）")
                    break
                if resp.status_code != 200:
                    warnings.append(f"頻道 {cid} 讀取異常（HTTP {resp.status_code}）")
                    break

                msgs = resp.json() or []
                if not msgs:
                    break

                for m in msgs:
                    ts = _parse_iso_dt(str(m.get("timestamp") or ""))
                    if ts and ts < cutoff_dt:
                        reached_cutoff = True
                        break
                    for b in parse_discord_message(m):
                        if b["category"] and b["category"] not in wanted_cats:
                            continue
                        dedup_id = b["url"] or b["title"]
                        if dedup_id in seen_urls:
                            continue
                        seen_urls.add(dedup_id)
                        collected.append(b)

                fetched_msgs += len(msgs)
                before_id = msgs[-1].get("id")
                if len(msgs) < batch_size:
                    break
            except Exception as exc:
                warnings.append(f"頻道 {cid} 連線錯誤：{exc}")
                break

    # 依出版日由新到舊排並限制上限
    collected.sort(key=lambda x: x.get("publish_date") or "", reverse=True)
    max_total = limit_per_category * max(len(wanted_cats), 1)
    return {
        "books": collected[:max_total],
        "warning": "；".join(warnings[:3]) if warnings else "",
    }
