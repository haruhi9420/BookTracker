"""應用程式設定檔管理（位於執行目錄下的 config.json）。"""

from __future__ import annotations

import json
import threading
import time
import uuid
from typing import Any, Dict

from core.paths import get_config_path

_CONFIG_IO_LOCK = threading.RLock()

DEFAULT_CONFIG: Dict[str, Any] = {
    "gas_url": "",
    "gas_token": "",
    "categories": ["輕小說", "漫畫"],
    "limit_per_category": 60,
    "store_priority": [
        "博客來",
        "誠品線上",
        "金石堂",
        "墊腳石",
        "東立官網",
        "台灣角川官網",
        "青文官網",
        "尖端官網",
        "長鴻官網",
        "台灣東販官網",
        "BOOK☆WALKER",
    ],
    "dedup_priority": ["price", "store", "completeness"],
    "enrich_weights": {
        "isbn_bonus": 18,
        "publish_date_bonus": 8,
        "edition_bonus": 15,
        "publisher_bonus": 10,
        "completeness_per_field": 2,
    },
    "default_sort_mode": "tracked_date_desc",
    "physical_publishers": ["東立"],
    "ebook_publishers": ["台灣角川", "青文", "台灣東販"],
    "default_target_sheet": "ebook",
    "series_target_overrides": {},
    "auto_inherit_series_target": True,
    "extra_sheet_roles": {},
    "series_statuses": {},
    "series_aliases": {},
    "ignored_similar_pairs": [],
    "reviewed_series": [],
    "normalized_ignored_groups": [],
    "book_category_overrides": {},
    "series_category_overrides": {},
    "custom_shelf_categories": [],
    "series_cover_overrides": {},
    "beta_photo": {
        "enabled": False,
        "lan_enabled": False,
        "access_token": "",
        "gemini_api_key": "",
        "ocr_lang": "zh-Hant",
    },
    "doujin_settings": {
        "notify_any_owned_circle_author": True,
        "notify_new_releases_discord": False,
        "new_release_window_days": 60,
        "new_release_include_upcoming": True,
        "bg_crawl_interval_days": 1,
        "keepalive_enabled": True,
        "bg_crawl_enabled": False,
        "bg_crawl_interval_sec": 90,
        "bg_crawl_idle_sec": 300,
        "hide_title_affixes_enabled": True,
        "hidden_title_prefixes": ["【サイン本】", "【当選者用】", "【サイン会応募用商品】", "【直筆サイン入り】"],
        "hidden_title_suffixes": [],
    },
    "commercial_affix_settings": {
        "hide_title_affixes_enabled": True,
        "hidden_title_prefixes": [],
        "hidden_title_suffixes": [],
    },
    "doujin_circles": [],
    "commercial_imprint_overrides": [],
    "monthly_budget_limit": 0,
    "jpy_to_twd_rate": 0.21,
    "favorite_publishers": ["東立", "台灣角川", "青文", "台灣東販"],
    "enabled_scrapers": {
        "books": True,
        "discord_books": True,
        "eslite": True,
        "kingstone": True,
        "tcsb": True,
        "tongli_official": True,
        "kadokawa_official": True,
        "chingwin_official": True,
        "spp_official": True,
        "egmanga_official": True,
        "tohan_official": True,
        "ncl_isbn": True,
        "sanmin": True,
        "taaze": True,
        "openbd": True,
        "google_books": True,
    },
    "discord_bot_token": "",
    "discord_channel_ids": [],
    "discord_lookback_days": 14,
    "discord_max_messages": 100,
    "google_books_api_key": "",
    "google_cse_api_key": "",
    "google_cse_cx": "",
    "include_legacy_missing_for_tracking": True,
    "eslite_publishers": [
        "台灣角川",
        "東立",
        "尖端",
        "青文",
        "台灣東販",
        "長鴻",
        "平心",
        "三日月",
        "四季",
        "蓋亞",
        "威向",
    ],
    "port": 8765,
    "auto_open_browser": True,
    "auto_refresh": {
        "on_startup_enabled": True,
        "on_startup_stale_hours": 12,
        "in_app_enabled": False,
        "in_app_mode": "daily",
        "in_app_daily_time": "20:00",
        "in_app_interval_hours": 6,
        "win_task_time": "20:00",
        "win_task_name": "BookTracker每日抓書",
    },
    "logging": {
        "max_entries": 2000,
        "memory_hot_limit": 2000,
        "max_file_mb": 50,
        "max_archive_total_mb": 500,
        "archive_overflow_policy": "prune_oldest",
    },
    "vip_watch": {
        "series": [],
        "authors": [],
        "illustrators": [],
        "keywords": [],
    },
    "blacklist": {
        "series": [],
        "authors": [],
        "illustrators": [],
        "keywords": [],
        "publishers": [],
        "genres": [],
    },
    "notifications": {
        "windows_toast_enabled": True,
        "notify_on_vip": True,
        "notify_on_tracked": True,
        "notify_on_scraper_fail": True,
        "discord_webhook_url": "",
        "notify_release_countdown": True,
        "release_countdown_days": 1,
        "release_discord_webhook_url": "",
        "telegram_enabled": False,
        "telegram_bot_token": "",
        "telegram_chat_id": "",
        "telegram_allowed_chat_ids": [],
        "telegram_webhook_secret": "",
        "telegram_polling_enabled": False,
        "telegram_interaction_mode": "auto",  # "auto"（預設自動接力：開機本機輪詢⇄關機切24H雲端）| "cloud_24h" | "off"
        "telegram_notify_on_release": True,
        "telegram_menu_webapp_url": "",
        "telegram_wishlist_default_filter": "phys",   # "phys" | "eb" | "rel" | "unrel" | "all"
        "telegram_wishlist_default_sort": "pub_asc",  # "pub_asc" | "pub_desc" | "added_desc" | "publisher" | "title"
        "telegram_newbooks_default_filter": "focus",  # "focus" | "vip" | "tracked" | "all"
        "telegram_newbooks_default_time": "all",      # "all" | "future" | "month" | "released"
        "telegram_newbooks_default_sort": "vip_first",  # "vip_first" | "pub_asc" | "pub_desc" | "publisher"
        "telegram_upcoming_default_days": 30,         # 7 | 14 | 30 | 60 | 365（全部未來）
        "telegram_page_size": 10,                     # 5 | 10 | 15 | 20
    },
    "github_repo": "haruhi9420/BookTracker",
    "extension_install_dir": "",
    "barcode_scanner": {
        "enabled": True,
        "auto_detect_cino": True,
        "com_port": "AUTO",
        "baudrate": 9600,
        "scan_mode": "confirm",
        "auto_transfer_on_scan": False,
        "auto_popup_verify": True,
        "play_sound": True,
    },
    "ui_prefs": {
        "selected_publishers": [],
        # v5.1.0 / v5.1.12 網站視覺風格、深淺模式與創作者贊助徽章風格（隨可攜規則同步至雲端與手機端）
        "theme_style": "eslite",
        "theme_mode": "dark",
        "sponsor_badge_style": "royal",  # "royal"（冰藍星鑽・預設）| "violet"（皇冠紫粉）| "emerald"（翠綠徽盾）
    },
    "drip_backfill": {
        "enabled": True,
        "daily_limit": 20,
        "cooldown_days": 30,
    },
    "shelf_prefs": {
        "default_mode": "series",
        "default_sort": "buy_date:desc",
        "card_size": "md",
        # v5.1.0 書架視覺風格設定（同步備份至雲端 _BookTracker設定備份，電腦＋手機雙端共用）
        "shelf_style": "grid",       # "grid"（現代卡片格線）| "wood"（🪵 實木書櫃層板）
        "card_density": "full",      # "full"（資訊完整）| "minimal"（✨ 極簡純粹書封）
        "cover_fit": "cover",        # "cover"（滿版整齊）| "fit"（📐 完整直立不裁書名）
    },
    # v5.1.0：Beta 實驗室保留擴充介面（原桌面拍照辨識已移除；未來新實驗開關一律掛載於此）
    "beta_features": {},
    "local_first": {
        "enabled": True,
        "debounce_sec": 3,
    },
    "drive_backup_password": "",
    "drive_backup": {
        "enabled": True,
        "local_keep_count": 7,
        "drive_keep_count": 30,
        "encrypt_enabled": False,
        "include_full_config": False,
        "folder_name": "BookTracker_Backups",
        "local_full_backup_dir": "",
        "local_full_keep_count": 3,
        "local_full_include_full_config": True,
        "local_full_encrypt": False,
        "last_backup_at": "",
        "last_drive_file_id": "",
        "last_drive_folder_url": "",
        "last_drive_error": "",
        "last_backup_filename": "",
        "last_local_full_at": "",
        "last_local_full_filename": "",
        "last_local_full_error": "",
    },
}

_NESTED_DICT_KEYS = (
    "enabled_scrapers",
    "enrich_weights",
    "auto_refresh",
    "logging",
    "vip_watch",
    "blacklist",
    "notifications",
    "barcode_scanner",
    "ui_prefs",
    "drip_backfill",
    "shelf_prefs",
    "beta_features",
    "local_first",
    "doujin_settings",
    "commercial_affix_settings",
    "drive_backup",
)


def _merge_config_dict(base: Dict[str, Any], incoming: Dict[str, Any]) -> Dict[str, Any]:
    for k, v in incoming.items():
        if k in _NESTED_DICT_KEYS and isinstance(v, dict):
            base.setdefault(k, {})
            if isinstance(base[k], dict):
                base[k].update(v)
            else:
                base[k] = dict(v)
        else:
            base[k] = v
    return base


def _hydrate_migrated_data_from_sqlite(cfg: Dict[str, Any]) -> Dict[str, Any]:
    """自 SQLite 正規表（經 MemoryIndex 快取）回填已遷移之資料型欄位，維持 API 100% 向下相容。"""
    try:
        from core.db.repositories.circles_repo import CirclesRepository
        from core.db.repositories.decisions_repo import DecisionsRepository
        from core.db.repositories.overrides_repo import SCOPE_MAP, OverridesRepository
        from core.db.repositories.series_repo import SeriesRepository

        cfg["doujin_circles"] = CirclesRepository().get_all()
        ov_repo = OverridesRepository()
        for cfg_k, scope in SCOPE_MAP.items():
            cfg[cfg_k] = ov_repo.get_scope_dict(scope)
        ser_repo = SeriesRepository()
        cfg["series_aliases"] = ser_repo.get_aliases()
        cfg["series_statuses"] = ser_repo.get_statuses()
        cfg["reviewed_series"] = ser_repo.get_reviewed_series()
        dec_repo = DecisionsRepository()
        cfg["normalized_ignored_groups"] = dec_repo.get_normalized_ignored_groups()
        cfg["ignored_similar_pairs"] = dec_repo.get_ignored_similar_pairs()
    except Exception:
        pass
    return cfg


def _persist_migrated_keys_to_sqlite(incoming_keys: set, merged: Dict[str, Any]) -> None:
    """僅將本次實際變更的資料型欄位寫入對應 SQLite 正規表（毫秒級，不鎖 config.json）。"""
    from core.db.repositories.circles_repo import CirclesRepository
    from core.db.repositories.decisions_repo import DecisionsRepository
    from core.db.repositories.overrides_repo import SCOPE_MAP, OverridesRepository
    from core.db.repositories.series_repo import SeriesRepository

    if "doujin_circles" in incoming_keys:
        CirclesRepository().replace_all(merged.get("doujin_circles") or [])
    ov_repo = None
    for cfg_k, scope in SCOPE_MAP.items():
        if cfg_k in incoming_keys:
            if ov_repo is None:
                ov_repo = OverridesRepository()
            ov_repo.replace_scope_dict(scope, merged.get(cfg_k) or {})
    if incoming_keys & {"series_aliases", "series_statuses", "reviewed_series"}:
        ser_repo = SeriesRepository()
        if "series_aliases" in incoming_keys:
            ser_repo.replace_aliases(merged.get("series_aliases") or {})
        if "series_statuses" in incoming_keys:
            ser_repo.replace_statuses(merged.get("series_statuses") or {})
        if "reviewed_series" in incoming_keys:
            ser_repo.replace_reviewed_series(merged.get("reviewed_series") or {})
    if incoming_keys & {"normalized_ignored_groups", "ignored_similar_pairs"}:
        dec_repo = DecisionsRepository()
        if "normalized_ignored_groups" in incoming_keys:
            dec_repo.replace_normalized_ignored_groups(merged.get("normalized_ignored_groups") or [])
        if "ignored_similar_pairs" in incoming_keys:
            dec_repo.replace_ignored_similar_pairs(merged.get("ignored_similar_pairs") or {})


def load_settings_only() -> Dict[str, Any]:
    """僅讀取純設定檔 config.json（約 5 KB，不含 SQLite 資料型欄位）。"""
    with _CONFIG_IO_LOCK:
        path = get_config_path()
        from core.db.legacy_migrator import MIGRATED_CONFIG_DATA_KEYS, migrate_legacy_config_to_sqlite

        migrate_legacy_config_to_sqlite(path)
        bak_path = path.with_suffix(".json.bak")
        cfg = json.loads(json.dumps(DEFAULT_CONFIG))
        loaded = False
        raw_user_cfg: Dict[str, Any] = {}
        for candidate in (path, bak_path):
            if candidate.exists():
                try:
                    user_cfg = json.loads(candidate.read_text(encoding="utf-8"))
                    if isinstance(user_cfg, dict):
                        raw_user_cfg = user_cfg
                        _merge_config_dict(cfg, {k: v for k, v in user_cfg.items() if k not in MIGRATED_CONFIG_DATA_KEYS})
                        loaded = True
                        break
                except Exception:
                    continue
        raw_bs = raw_user_cfg.get("barcode_scanner") if isinstance(raw_user_cfg, dict) else None
        bs = cfg.setdefault("barcode_scanner", {})
        if not isinstance(raw_bs, dict) or raw_bs.get("scan_mode") not in ("confirm", "auto", "test"):
            bs["scan_mode"] = "confirm"
            bs["auto_transfer_on_scan"] = False
        else:
            bs["auto_transfer_on_scan"] = (bs["scan_mode"] == "auto")
        sp = cfg.get("store_priority")
        if isinstance(sp, list):
            for st_name in DEFAULT_CONFIG["store_priority"]:
                if st_name not in sp:
                    sp.append(st_name)
        if not path.exists() and not loaded:
            save_config(cfg)
        return cfg


def load_config() -> Dict[str, Any]:
    with _CONFIG_IO_LOCK:
        cfg = load_settings_only()
        return _hydrate_migrated_data_from_sqlite(cfg)


def save_config(cfg: Dict[str, Any]) -> Dict[str, Any]:
    with _CONFIG_IO_LOCK:
        return _save_config_locked(cfg)


def _save_config_locked(cfg: Dict[str, Any]) -> Dict[str, Any]:
    from core.db.legacy_migrator import MIGRATED_CONFIG_DATA_KEYS, migrate_legacy_config_to_sqlite

    path = get_config_path()
    migrate_legacy_config_to_sqlite(path)
    bak_path = path.with_suffix(".json.bak")
    tmp_path = path.with_suffix(".json.tmp")
    migrated_key_set = set(MIGRATED_CONFIG_DATA_KEYS)
    incoming_keys = set(cfg.keys()) if isinstance(cfg, dict) else set()
    incoming_migrated_keys = incoming_keys & migrated_key_set
    has_pure_setting_updates = bool(incoming_keys - migrated_key_set)

    merged = json.loads(json.dumps(DEFAULT_CONFIG))
    if path.exists():
        try:
            existing = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(existing, dict):
                _merge_config_dict(merged, {k: v for k, v in existing.items() if k not in migrated_key_set})
        except Exception:
            pass
    _hydrate_migrated_data_from_sqlite(merged)
    _merge_config_dict(merged, cfg)

    # 保持 barcode_scanner.scan_mode 與 auto_transfer_on_scan 一致
    bs = merged.setdefault("barcode_scanner", {})
    inc_bs = cfg.get("barcode_scanner") if isinstance(cfg, dict) else None
    if isinstance(inc_bs, dict):
        if "scan_mode" in inc_bs and inc_bs["scan_mode"] in ("confirm", "auto", "test"):
            bs["scan_mode"] = inc_bs["scan_mode"]
            bs["auto_transfer_on_scan"] = (bs["scan_mode"] == "auto")
        elif "auto_transfer_on_scan" in inc_bs and "scan_mode" not in inc_bs:
            bs["scan_mode"] = "auto" if inc_bs["auto_transfer_on_scan"] else "confirm"
            bs["auto_transfer_on_scan"] = (bs["scan_mode"] == "auto")
    if bs.get("scan_mode") not in ("confirm", "auto", "test"):
        bs["scan_mode"] = "confirm"
        bs["auto_transfer_on_scan"] = False
    if merged.get("default_target_sheet") not in ("ebook", "physical"):
        merged["default_target_sheet"] = "ebook"
    # 確保 series_target_overrides 永遠為乾淨 {系列名: "physical"|"ebook"} 字典
    raw_so = merged.get("series_target_overrides")
    if isinstance(raw_so, dict):
        merged["series_target_overrides"] = {
            str(k).strip(): str(v).strip().lower()
            for k, v in raw_so.items()
            if str(k).strip() and str(v).strip().lower() in ("physical", "ebook")
        }
    else:
        merged["series_target_overrides"] = {}
    merged["auto_inherit_series_target"] = bool(merged.get("auto_inherit_series_target", True))
    # 確保 extra_sheet_roles / series_statuses / series_aliases / monthly_budget_limit 格式合法
    raw_er = merged.get("extra_sheet_roles")
    if isinstance(raw_er, dict):
        merged["extra_sheet_roles"] = {
            str(k).strip(): str(v).strip().lower()
            for k, v in raw_er.items()
            if str(k).strip() and str(v).strip().lower() in ("ignore", "tracking_only", "wishlist", "purchased")
        }
    else:
        merged["extra_sheet_roles"] = {}
    raw_ss = merged.get("series_statuses")
    if isinstance(raw_ss, dict):
        merged["series_statuses"] = {
            str(k).strip(): str(v).strip().lower()
            for k, v in raw_ss.items()
            if str(k).strip() and str(v).strip().lower() in ("ongoing", "completed", "paused", "dropped")
        }
    else:
        merged["series_statuses"] = {}
    raw_sa = merged.get("series_aliases")
    if isinstance(raw_sa, dict):
        merged["series_aliases"] = {
            str(k).strip(): str(v).strip()
            for k, v in raw_sa.items()
            if str(k).strip() and str(v).strip() and str(k).strip() != str(v).strip()
        }
    else:
        merged["series_aliases"] = {}
    raw_isp = merged.get("ignored_similar_pairs")
    clean_isp = []
    seen_isp = set()
    if isinstance(raw_isp, list):
        for pair in raw_isp:
            if isinstance(pair, (list, tuple)) and len(pair) == 2:
                a_s = str(pair[0] or "").strip()
                b_s = str(pair[1] or "").strip()
                if a_s and b_s and a_s != b_s:
                    sig = tuple(sorted((a_s.lower(), b_s.lower())))
                    if sig not in seen_isp:
                        seen_isp.add(sig)
                        clean_isp.append([a_s, b_s])
    merged["ignored_similar_pairs"] = clean_isp
    raw_csc = merged.get("custom_shelf_categories")
    clean_csc = []
    seen_csc = set()
    _valid_colors = {"indigo", "violet", "emerald", "amber", "rose", "sky", "teal", "slate"}
    if isinstance(raw_csc, list):
        for item in raw_csc:
            if not isinstance(item, dict):
                continue
            cname = str(item.get("name") or "").replace("[", "").replace("]", "").strip()[:24]
            if not cname:
                continue
            clow = cname.lower()
            if clow in ("all", "auto", "novel", "manga", "doujin", "全部", "輕小說", "小說", "漫畫", "同人本", "同人") or clow in seen_csc:
                continue
            seen_csc.add(clow)
            cicon = str(item.get("icon") or "🏷️").strip()[:6] or "🏷️"
            ccolor = str(item.get("color") or "indigo").strip().lower()
            if ccolor not in _valid_colors:
                ccolor = "indigo"
            clean_csc.append({"name": cname, "icon": cicon, "color": ccolor})
    merged["custom_shelf_categories"] = clean_csc
    raw_sco = merged.get("series_cover_overrides")
    clean_sco = {}
    if isinstance(raw_sco, dict):
        for sk, sv in raw_sco.items():
            sn = str(sk or "").strip()
            if not sn:
                continue
            if isinstance(sv, dict):
                buid = str(sv.get("book_uid") or "").strip()
                ckey = str(sv.get("cover_key") or "").strip()
                curl = str(sv.get("cover_url") or "").strip()
                if buid or ckey or curl:
                    clean_sco[sn] = {"book_uid": buid, "cover_key": ckey, "cover_url": curl}
            elif isinstance(sv, str) and sv.strip():
                clean_sco[sn] = {"book_uid": sv.strip(), "cover_key": "", "cover_url": ""}
    merged["series_cover_overrides"] = clean_sco
    raw_rev = merged.get("reviewed_series")
    clean_rev = []
    seen_rev = set()
    if isinstance(raw_rev, list):
        for s_item in raw_rev:
            ss_clean = str(s_item or "").strip()
            if ss_clean and ss_clean.lower() not in seen_rev:
                seen_rev.add(ss_clean.lower())
                clean_rev.append(ss_clean)
    merged["reviewed_series"] = clean_rev
    raw_nig = merged.get("normalized_ignored_groups")
    clean_nig = []
    seen_nig = set()
    if isinstance(raw_nig, list):
        for item in raw_nig:
            if isinstance(item, dict):
                gk = str(item.get("key") or "").strip().lower()
                lbl = str(item.get("label") or gk).strip()
                if gk and gk not in seen_nig:
                    seen_nig.add(gk)
                    clean_nig.append({
                        "key": gk,
                        "label": lbl,
                        "book_count": int(item.get("book_count") or 0),
                        "dup_count": int(item.get("dup_count") or 0),
                        "ignored_at": str(item.get("ignored_at") or "").strip(),
                    })
            elif isinstance(item, str) and item.strip():
                gk = item.strip().lower()
                if gk not in seen_nig:
                    seen_nig.add(gk)
                    clean_nig.append({"key": gk, "label": item.strip(), "book_count": 0, "dup_count": 0, "ignored_at": ""})
    merged["normalized_ignored_groups"] = clean_nig
    raw_dc = merged.get("doujin_circles")
    if not isinstance(raw_dc, list):
        merged["doujin_circles"] = []
    raw_cio = merged.get("commercial_imprint_overrides")
    clean_cio = []
    seen_cio = set()
    if isinstance(raw_cio, list):
        for item in raw_cio:
            s_c = str(item or "").strip()
            if s_c and s_c.lower() not in seen_cio:
                seen_cio.add(s_c.lower())
                clean_cio.append(s_c)
    merged["commercial_imprint_overrides"] = clean_cio
    try:
        mbl = int(merged.get("monthly_budget_limit") or 0)
        merged["monthly_budget_limit"] = max(0, min(mbl, 10000000))
    except Exception:
        merged["monthly_budget_limit"] = 0
    # 確保 vip_watch / blacklist 內新欄位永遠為 list
    vw = merged.setdefault("vip_watch", {})
    for vk in ("series", "authors", "illustrators", "keywords"):
        if not isinstance(vw.get(vk), list):
            vw[vk] = []
    bl = merged.setdefault("blacklist", {})
    for bk in ("series", "authors", "illustrators", "keywords", "publishers", "genres"):
        if not isinstance(bl.get(bk), list):
            bl[bk] = []

    # 1. 將已搬遷之資料型欄位寫入對應 SQLite 正規表（毫秒級，不碰 config.json）
    if incoming_migrated_keys:
        _persist_migrated_keys_to_sqlite(incoming_migrated_keys, merged)

    # 2. 僅在有純設定更新或 config.json 尚未建立時才寫入瘦身後的純設定檔（~5 KB）
    if has_pure_setting_updates or not path.exists():
        slim_to_disk = {k: v for k, v in merged.items() if k not in migrated_key_set}
        serialized = json.dumps(slim_to_disk, ensure_ascii=False, indent=2)
        unique_tmp = path.with_name(f"{path.name}.{uuid.uuid4().hex[:8]}.tmp")
        unique_tmp.write_text(serialized, encoding="utf-8")
        if path.exists():
            try:
                bak_path.write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
            except Exception:
                pass
        # Windows 防毒／背景執行緒短暫檔案鎖定重試（最多 8 次），若仍遭鎖定則回退安全覆寫絕不噴 500
        replaced = False
        for attempt in range(8):
            try:
                unique_tmp.replace(path)
                replaced = True
                break
            except PermissionError:
                time.sleep(0.06 * (attempt + 1))
            except OSError:
                time.sleep(0.06 * (attempt + 1))
        if not replaced:
            try:
                path.write_text(serialized, encoding="utf-8")
            finally:
                try:
                    unique_tmp.unlink(missing_ok=True)
                except Exception:
                    pass
        # 順手清理舊版殘留的固定檔名 config.json.tmp
        try:
            if tmp_path.exists():
                tmp_path.unlink(missing_ok=True)
        except Exception:
            pass
    return merged


def get_sanitized_config(cfg: Dict[str, Any] | None = None) -> Dict[str, Any]:
    """回傳已完全去識別化的設定副本（移除個人網址、Token、頻道 ID 與 Webhook）。"""
    c = json.loads(json.dumps(cfg if cfg is not None else load_config()))
    if c.get("gas_url"):
        c["gas_url"] = "https://script.google.com/macros/s/***REDACTED***/exec"
    if c.get("gas_token"):
        c["gas_token"] = "***REDACTED***"
    if c.get("discord_bot_token"):
        c["discord_bot_token"] = "***REDACTED***"
    if c.get("discord_channel_ids"):
        c["discord_channel_ids"] = [f"***CHANNEL_{i + 1}***" for i in range(len(c["discord_channel_ids"]))]
    if c.get("google_books_api_key"):
        c["google_books_api_key"] = "***REDACTED***"
    if c.get("google_cse_api_key"):
        c["google_cse_api_key"] = "***REDACTED***"
    if c.get("google_cse_cx"):
        c["google_cse_cx"] = "***REDACTED***"
    if c.get("drive_backup_password"):
        c["drive_backup_password"] = "***REDACTED***"
    notif = c.get("notifications")
    if isinstance(notif, dict):
        if notif.get("discord_webhook_url"):
            notif["discord_webhook_url"] = "https://discord.com/api/webhooks/***REDACTED***"
        if notif.get("release_discord_webhook_url"):
            notif["release_discord_webhook_url"] = "https://discord.com/api/webhooks/***REDACTED***"
        if notif.get("telegram_bot_token"):
            notif["telegram_bot_token"] = "***REDACTED***"
        if notif.get("telegram_chat_id"):
            notif["telegram_chat_id"] = "***REDACTED***"
        if notif.get("telegram_allowed_chat_ids"):
            notif["telegram_allowed_chat_ids"] = ["***REDACTED***"]
        if notif.get("telegram_webhook_secret"):
            notif["telegram_webhook_secret"] = "***REDACTED***"
    bp = c.get("beta_photo")
    if isinstance(bp, dict):
        if bp.get("gemini_api_key"):
            bp["gemini_api_key"] = "***REDACTED***"
        if bp.get("access_token"):
            bp["access_token"] = "***REDACTED***"
    return c


PORTABLE_RULE_KEYS = (
    "categories",
    "limit_per_category",
    "store_priority",
    "dedup_priority",
    "enrich_weights",
    "default_sort_mode",
    "physical_publishers",
    "ebook_publishers",
    "default_target_sheet",
    "series_target_overrides",
    "auto_inherit_series_target",
    "extra_sheet_roles",
    "series_statuses",
    "series_aliases",
    "ignored_similar_pairs",
    "reviewed_series",
    "normalized_ignored_groups",
    "book_category_overrides",
    "series_category_overrides",
    "custom_shelf_categories",
    "series_cover_overrides",
    "doujin_settings",
    "commercial_affix_settings",
    "doujin_circles",
    "commercial_imprint_overrides",
    "monthly_budget_limit",
    "favorite_publishers",
    "enabled_scrapers",
    "vip_watch",
    "blacklist",
    "barcode_scanner",
    "ui_prefs",
    "drip_backfill",
    "shelf_prefs",
    "beta_features",
    "local_first",
)


def export_portable_rules(cfg: Dict[str, Any]) -> Dict[str, Any]:
    """匯出不含任何密鑰／Token／Webhook／GAS 網址的純個人規則快照（v5.0.14：內嵌 rules_manifest 供雲端與 GAS 手機端統一消費）。"""
    out: Dict[str, Any] = {"schema": "booktracker_rules_v4"}
    for k in PORTABLE_RULE_KEYS:
        if k in cfg:
            out[k] = json.loads(json.dumps(cfg[k], ensure_ascii=False))
    try:
        from core.rules import RuleEngine

        out["rules_manifest"] = RuleEngine.export_manifest(cfg)
    except Exception:
        pass
    return out

